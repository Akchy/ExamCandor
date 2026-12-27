"""How often the check looks at the screen: the professor's choice, its estimates, and what follows from it."""

import html
import json
import re

import pytest

from examcandor import checking, flags, importer, recordings, review
from examcandor.accounts import Problem
from examcandor.worker import Worker
from test_access import new_exam
from test_checking import MOMENT, Method, check
from test_recordings import add, at_once, rows  # noqa: F401


def every(pool):
    return rows(pool, "SELECT every FROM exams")[0]["every"]


def test_the_choice_reaches_the_method_and_is_then_fixed(person, data, pool):
    prof, method = person("prof", "professor"), Method()
    exam, worker = add(prof, data), Worker(pool, recordings.Files(data), method, 2)
    assert every(pool) == 5
    assert prof.post(f"{exam}/every", data={"every": 20}).status_code == 204 and every(pool) == 20
    assert 'value="20"' in prof.get(f"{exam}/setup").text
    for wrong in (0, 1, 7, 25, -5):
        assert prof.post(f"{exam}/every", data={"every": wrong}).status_code == 400
        assert prof.post(f"{exam}/check", data={"what": "start", "every": wrong}).status_code == 400
    assert every(pool) == 20 and not rows(pool, "SELECT 1 FROM exams WHERE checking")
    assert prof.post(f"{exam}/check", data={"what": "start", "every": 15}).status_code == 303
    assert every(pool) == 15
    assert prof.post(f"{exam}/every", data={"every": 5}).status_code == 400  # set to start
    worker.one()
    assert method.seen[0][3] == 15
    check(prof, exam, "stop")
    assert prof.post(f"{exam}/every", data={"every": 5}).status_code == 400 and every(pool) == 15  # one video is done
    text = prof.get(f"{exam}/setup").text
    assert "One picture of the screen every 15 seconds" in text and 'id="often"' not in text
    check(prof, exam)
    worker.one()
    assert method.seen[-1][3] == 15


def test_it_can_change_again_if_nothing_was_checked(person, data, pool):
    prof = person("prof", "professor")
    exam = add(prof, data)
    check(prof, exam)
    check(prof, exam, "stop")
    assert prof.post(f"{exam}/every", data={"every": 10}).status_code == 204
    check(prof, exam)
    job = checking.claim(pool)
    check(prof, exam, "stop")
    assert job["every"] == 10 and prof.post(f"{exam}/every", data={"every": 5}).status_code == 400  # a worker still has a video


def test_only_its_professor_may_choose(person, data, pool):
    prof, other, rev = person("prof", "professor"), person("prof2", "professor"), person("rev", "reviewer")
    exam = add(prof, data)
    prof.post(f"{exam}/reviewers", data={"reviewer": [rev.uid]})
    assert other.post(f"{exam}/every", data={"every": 10}).status_code == 404
    assert rev.post(f"{exam}/every", data={"every": 10}).status_code in (403, 404)
    assert every(pool) == 5


def test_the_estimates():
    c = checking.compare(4795)
    assert list(c["students"]) == [50, 75, 100, 150, 200, 250, 300] and c["kept"] == {5: 100, 10: 67, 15: 50, 20: 42}
    assert c["students"][200] == {"takes": {5: "about 17 hours", 10: "about 11 hours", 15: "about 8 hours", 20: "about 7 hours"}, "fits": 10}
    assert [x["fits"] for x in c["students"].values()] == [5, 5, 5, 5, 10, 10, 15]
    assert c["exam"]["takes"][5] == "about 15 hours" and c["exam"]["fits"] == 5  # the full run took 15.5. What is said fits what is shown
    assert checking.compare(40)["exam"] == {"takes": dict.fromkeys(checking.EVERY, "about 10 minutes"), "fits": 5}
    assert checking.compare(0)["exam"] is None and checking.compare(20_000)["exam"]["fits"] is None


def sent(text):
    return json.loads(html.unescape(re.search(r'data-compare="([^"]*)"', text)[1]))


def test_the_page_counts_the_recordings(person, data):
    prof = person("prof", "professor")
    text = prof.get(f"{add(prof, data)}/setup").text
    assert "approximate guess" in text and 'type="range" id="seconds"' in text and "/static/every.js" in text and "uggested" not in text
    assert 'data-counted="3 students, 6 videos"' in text and re.search(r'id="others" hidden', text)
    assert sent(text)["exam"]["takes"]["5"] == "about 10 minutes" and sent(text)["students"]["100"]["takes"]["5"] == "about 8½ hours"


def test_without_recordings_only_other_numbers_have_a_time(person):
    prof = person("prof", "professor")
    exam = new_exam(prof)
    text = prof.get(f"{exam}/setup").text
    assert sent(text)["exam"] is None and sent(text)["students"]["50"]["fits"] == 5 and "Add the recordings first." in text
    assert prof.post(f"{exam}/every", data={"every": 10}).status_code == 204


@pytest.mark.parametrize("seconds", [5, 10, 15, 20])
def test_pictures_in_a_row_are_one_whatever_the_interval(seconds):
    video = [{"id": "v", "position": 1, "original": "a/1.mp4", "duration": 300.0}]
    its = [{**MOMENT, "video_id": "v", "t": n * seconds} for n in (0, 1, 3, 6)]  # one may be missing in between, not two
    found, _ = flags.group(video, {"v": its}, {"blocked": "", "choices": None, "every": seconds})
    assert [(p["start"], p["end"], p["duration"]) for p in found[0]["pictures"]] == [(0, 3 * seconds, 4 * seconds), (6 * seconds, 6 * seconds, seconds)]


def test_a_mark_next_to_a_flag_follows_the_interval():
    its = [{"name": "ChatGPT", "pictures": [{"start": 100, "end": 100}]}]
    assert review._covers(its, 118, 20) == "ChatGPT" and review._covers(its, 118, 5) == ""


def test_a_full_run_only_fits_an_exam_at_5_seconds(person, data, pool, tmp_path):
    prof = person("prof", "professor")
    exam = add(prof, data)
    prof.post(f"{exam}/every", data={"every": 10})
    (tmp_path / "exams/x").mkdir(parents=True)
    (tmp_path / "exams/x/exam.json").write_text('{"students": []}')
    (tmp_path / "exams/x/rules.txt").write_text("r")
    with pytest.raises(Problem, match="every 5 seconds"):
        importer.import_run(pool, exam.split("/")[-1], tmp_path)

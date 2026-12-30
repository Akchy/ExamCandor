"""The home pages, the menu, and the small pictures of flags."""

import cv2
import numpy as np

from examcandor import pictures, recordings, review
from test_access import new_exam
from test_recordings import at_once, put, rows  # noqa: F401
from test_review import answer, flags_of, moment, setup  # noqa: F401

PAGE = {"Accept": "text/html"}


def test_pictures_are_made_once_and_only_for_those_who_may_see_the_student(setup, data, pool, tmp_path):
    path = tmp_path / "v.mp4"
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 2, (640, 480))
    for i in range(40):
        out.write(np.full((480, 640, 3), 10 * (i // 4), np.uint8))
    out.release()
    path = put(pool, data, setup.v1, path.read_bytes())
    url = flags_of(setup.rev, setup.s1)[0]["pictures"][0]["url"]
    res = setup.rev.get(url)
    assert res.status_code == 200 and res.headers["content-type"] == "image/jpeg"
    assert cv2.imdecode(np.frombuffer(res.content, np.uint8), 1).shape == (240, 320, 3)
    path.unlink()  # the picture is kept, so the video is not needed again
    assert setup.prof.get(url).content == res.content
    for client in (setup.other, setup.outsider, setup.admin):
        assert client.get(url).status_code == 404
    assert setup.rev.get(f"/videos/{setup.v1}/picture?t=11").status_code == 404  # only flagged moments
    assert setup.prof.get(flags_of(setup.prof, setup.s2)[0]["pictures"][0]["url"]).status_code == 404  # a file that is not a video
    from test_deleted import remove_for_good
    remove_for_good(setup.prof, setup.admin, pool, data, setup.exam)
    assert not (data / setup.exam[1:]).exists()


def test_pictures_are_made_in_advance(setup, data, pool, monkeypatch):
    made = []
    monkeypatch.setattr(pictures, "make", lambda video, t, target: made.append((target.stem.split("-")[0], t)) or True)
    files = recordings.Files(data)
    assert pictures.all_of(pool, files) == 3 and sorted(made) == sorted([(setup.v1, 10), (setup.v1, 295), (setup.v3, 5)])
    made.clear()
    its = [{"video_id": "v", "t": t, "tag": tag, "severity": "violation", "rule": "", "explanation": "", "evidence": []} for t, tag in ((5, "email"), (10, "email"), (10, "gemini"), (60, "email"))]
    pictures.ahead(files, {"id": "e", "source": None, "blocked": "", "choices": None, "every": 5}, {"id": "v", "suffix": ".mp4", "duration": 300}, its)
    assert sorted(made) == [("v", 5), ("v", 10), ("v", 60)]


def test_the_home_pages_say_what_is_next(setup, person):
    home = lambda client: client.get("/", headers=PAGE).text  # noqa: E731
    text = home(setup.prof)
    assert "Review: 1 of 3 students done" in text and "1 exam needs something from you" in text and f"/review#{setup.s2}" in text and "Start reviewing" in text
    text = setup.prof.get(setup.exam).text
    assert "1 flag to review yourself" in text and "Waiting for you" in text and "1 of 3" in text and "3 flags still open" in text
    text = home(setup.rev)
    assert "2 flags to review." in text and "0 of 2 flags answered" in text and "1 student for you" in text and f"/review#{setup.s1}" in text and ">Start</a>" in text and "Ann One" not in text
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "dismissed")
    assert ">Continue</a>" in home(setup.rev) and "1 of 2 flags answered" in home(setup.rev)
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[1], "dismissed")
    text = home(setup.rev)
    assert "Nothing is waiting for you" in text and "Finished <span class=\"number\">1<" in text and "Networks 1</a></h2>" not in text
    text = setup.rev.get("/?done=1", headers=PAGE).text
    assert "Networks 1</a></h2>" in text and "Look back" in text and f"{setup.exam}/review?show=all" in text
    assert setup.rev.get(setup.exam).headers["location"] == f"{setup.exam}/review"  # a reviewer has no other page about an exam
    assert "No exam is assigned to you yet" in home(person("rev3", "reviewer"))
    setup.prof.post(f"{setup.exam}/reviewers", data={})
    assert "1 flag to review yourself" in setup.prof.get(setup.exam).text  # without reviewers, it is the professor's own work
    answer(setup.prof, setup.s2, flags_of(setup.prof, setup.s2)[0], "dismissed")
    assert "Nothing is waiting for you" in home(setup.prof) and "Networks 1</a></h2>" not in home(setup.prof)
    done = setup.prof.get("/?done=1", headers=PAGE).text
    assert "Networks 1</a></h2>" in done and "Nothing left to do" in done and "This exam is finished" in setup.prof.get(setup.exam).text
    for client in (setup.outsider, setup.admin):
        assert "Networks 1" not in client.get("/", headers=PAGE, follow_redirects=True).text
    new_exam(setup.outsider, "Empty")
    assert "Empty" in home(setup.outsider) and "No recordings yet" in home(setup.outsider) and "Complete setup" in home(setup.outsider)
    assert "Start with the settings of" in setup.outsider.get("/exams/new").text and setup.rev.get("/exams/new").status_code == 404


def test_the_counts_follow_every_change(setup, pool):
    exam = setup.exam.split("/")[-1]

    def now():
        with pool.connection() as c:
            return review.counts(c, exam)[setup.s1]
    assert (now()["flags"], now()["left"]) == (2, 2)
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "confirmed")
    assert (now()["left"], now()["confirmed"]) == (1, 1)
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "dismissed")
    assert (now()["confirmed"], now()["dismissed"]) == (0, 1)
    with pool.connection() as c:
        moment(c, setup.v2, 200, "aioverview")
    assert now()["apps"]["aioverview"]["name"] == "AI answer in a search"


def test_renaming_keeps_the_rules(person, visitor):
    prof = person("prof", "professor")
    exam = new_exam(prof)
    prof.post(f"{exam}/rules", data={"rules": "Mine.", "blocked": "email: gmail"})
    assert prof.post(f"{exam}/name", data={"name": "Networks 3"}).headers["location"].endswith("/setup?saved=1")
    text = prof.get(f"{exam}/setup").text
    assert "Networks 3" in text and "Mine." in text and "email: gmail" in text
    for path in ("boot.js", "ui.js", "style.css", "inter.woff2"):
        assert visitor().get(f"/static/{path}").status_code == 200
    assert visitor().get("/static/review.js").status_code == 303


def test_the_name_and_logo(visitor):
    client = visitor()
    out = client.get("/login").text
    assert "<title>Log in · ExamCandor</title>" in out and 'rel="icon" href="/static/logo.svg"' in out and 'class="brand"' in out
    logo = client.get("/static/logo.svg")
    assert logo.status_code == 200 and logo.headers["content-type"].startswith("image/svg+xml")

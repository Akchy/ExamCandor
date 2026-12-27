"""The queue, the worker and the progress page, with a stand-in for the checking method."""

import threading
import time

import pytest

from examcandor import checking, flags, recordings, review
from examcandor.method import BadVideo, NoModel, Stopped
from examcandor.worker import Worker
from test_access import new_exam
from test_recordings import add, at_once, rows  # noqa: F401  (at_once is a fixture)

MOMENT = {"t": 10, "severity": "violation", "tag": "chatgpt", "rule": "r", "explanation": "x\0\ud800<b>", "evidence": ["e\0"]}


class Method:
    up, does = True, None

    def __init__(self):
        self.seen = []

    def ready(self):
        return self.up

    def check(self, video, folder, rules, blocked, every, stopped, threads):
        self.seen.append((video, rules, blocked, every))
        if self.does:
            self.does(stopped)
        return {"duration": 300.0, "moments": [MOMENT, {**MOMENT, "t": 15, "severity": "suspicious", "tag": "email"}]}


@pytest.fixture
def method():
    return Method()


@pytest.fixture
def worker(pool, data, method):
    return Worker(pool, recordings.Files(data), method, 2)


def check(prof, exam, what="start"):
    return prof.post(f"{exam}/check", data={"what": what}).status_code


def states(pool):
    return [r["state"] for r in rows(pool, "SELECT state FROM videos v JOIN students s ON s.id = student_id ORDER BY number, position")]


def test_an_exam_is_checked_from_start_to_finish(person, data, pool, worker, method):
    prof = person("prof", "professor")
    exam = add(prof, data)
    assert not worker.one()  # nothing happens until the professor starts it
    assert check(prof, exam) == 303
    page = prof.get(f"{exam}/progress").text
    assert "0 of 6 videos checked" in page and "not running" in page
    worker.pulse()
    assert "not running" not in prof.get(f"{exam}/progress").text
    while worker.one():
        pass
    assert states(pool) == ["done"] * 6 and len(method.seen) == 6
    text = prof.get(f"{exam}/setup").text
    assert "Finished" in text and "6 of 6 videos checked" in text
    with pool.connection() as c:
        found = review.of_exam(c, exam.split("/")[-1])
    assert [[(f["app"], f["severity"], len(f["pictures"])) for f in x["flags"]] for x in found.values()] == [
        [("chatgpt", "violation", 2), ("email", "suspicious", 2)]] * 3
    f = next(iter(found.values()))["flags"][0]
    assert f["pictures"][0]["explanation"] == "x?<b>" and f["pictures"][0]["evidence"] == ["e"]


def test_students_are_checked_one_after_the_other_and_exams_take_turns(person, data, pool):
    prof = person("prof", "professor")
    one, two = add(prof, data), add(prof, data)
    check(prof, one), check(prof, two)
    jobs = [checking.claim(pool) for _ in range(6)]
    assert [f"/exams/{j['exam_id']}" for j in jobs] == [one, two] * 3
    assert states(pool).count("running") == 6


def test_three_failures_then_failed_and_try_again(person, data, pool, worker, method):
    prof = person("prof", "professor")
    exam = add(prof, data, students=("Ann One",))

    def breaks(stopped):
        raise BadVideo
    method.does = breaks
    check(prof, exam)
    for _ in range(6):
        assert worker.one()
    assert not worker.one() and states(pool) == ["failed"] * 2
    assert "2 failed: The video could not be read." in prof.get(f"{exam}/setup").text
    method.does = None
    check(prof, exam)
    assert worker.one() and worker.one() and states(pool) == ["done"] * 2


def test_no_model_does_not_count_as_a_failure_but_a_video_it_chokes_on_does(person, data, pool, worker, method):
    prof = person("prof", "professor")
    exam = add(prof, data, students=("Ann One",))
    check(prof, exam)

    def breaks(stopped):
        raise NoModel
    method.does, method.up = breaks, False
    for _ in range(5):
        worker.one()
    assert states(pool) == ["new"] * 2
    worker.pulse()
    assert "Waiting for the AI model" in prof.get(f"{exam}/progress").text
    method.up = True
    for _ in range(6):
        worker.one()
    assert states(pool) == ["failed"] * 2


def test_stop_returns_videos_and_start_carries_on(person, data, pool, worker, method):
    prof = person("prof", "professor")
    exam = add(prof, data)

    def waits(stopped):
        for _ in range(200):
            if stopped():
                raise Stopped
            time.sleep(0.02)
    method.does = waits
    check(prof, exam)
    t = threading.Thread(target=worker.one)
    t.start()
    while not worker.jobs:
        time.sleep(0.01)
    worker.pulse()
    check(prof, exam, "stop")
    worker.pulse()
    t.join(3)
    assert not t.is_alive() and states(pool) == ["new"] * 6 and not worker.one()
    assert rows(pool, "SELECT max(tries) AS n FROM videos")[0]["n"] == 0
    assert "Stopped" in prof.get(f"{exam}/setup").text or "Start checking" in prof.get(f"{exam}/setup").text
    method.does = None
    check(prof, exam)
    assert worker.one()


def test_a_dead_workers_video_comes_back_and_its_late_answer_is_ignored(person, data, pool, worker):
    prof = person("prof", "professor")
    exam = add(prof, data, students=("Ann One",))
    check(prof, exam)
    dead = checking.claim(pool)
    with pool.connection() as c:
        c.execute("UPDATE videos SET beat_at = now() - interval '4 minutes' WHERE state = 'running'")
    again = checking.claim(pool)
    assert again["id"] == dead["id"] and again["claim"] != dead["claim"]
    checking.done(pool, dead, {"duration": 1, "moments": []})
    checking.failed(pool, dead, "late")
    assert states(pool) == ["running", "new"]


def test_a_missing_file_fails_at_once(person, data, pool, worker):
    prof = person("prof", "professor")
    exam = add(prof, data, students=("Ann One",))
    for f in (data / "recordings").rglob("*.mp4"):
        f.unlink()
    check(prof, exam)
    worker.one()
    assert states(pool) == ["failed", "new"] and "missing or was changed" in prof.get(f"{exam}/setup").text


def test_new_rules_are_used_only_after_asking(person, data, pool, worker, method):
    prof = person("prof", "professor")
    exam = add(prof, data, students=("Ann One",))
    check(prof, exam)
    worker.one(), worker.one()
    assert "with the new rules" not in prof.get(f"{exam}/setup").text
    assert prof.post(f"{exam}/rules", data={"rules": "New.", "blocked": "no label"}).status_code == 400
    prof.post(f"{exam}/rules", data={"rules": "New.", "blocked": "# note\nemail: gmail"})
    assert "Check 2 videos again with the new rules" in prof.get(f"{exam}/setup").text and not worker.one()
    check(prof, exam, "again")
    assert worker.one() and method.seen[-1][1:] == ("New.", "# note\nemail: gmail", 5)
    worker.one()
    assert "with the new rules" not in prof.get(f"{exam}/setup").text
    assert rows(pool, "SELECT count(*) AS n FROM moments")[0]["n"] == 4  # replaced, not added


def test_only_the_owner_starts_and_reviewers_see_their_students(person, data, pool, worker):
    prof, other, rev = person("prof", "professor"), person("prof2", "professor"), person("rev", "reviewer")
    exam = add(prof, data)
    prof.post(f"{exam}/reviewers", data={"reviewer": [rev.uid]})
    sid = rows(pool, "SELECT id FROM students WHERE number = 2")[0]["id"]
    prof.post(f"{exam}/students", data={"student": [r["id"] for r in rows(pool, "SELECT id FROM students")], "reviewer": [""]})
    prof.post(f"{exam}/students", data={"student": [sid], "reviewer": [rev.uid]})
    for client in (other, rev):
        assert check(client, exam) == 404
    assert other.get(f"{exam}/progress").status_code == 404
    check(prof, exam)
    while worker.one():
        pass
    assert [(s["number"], s["name"], s["checked"], s["videos"], s["flags"] - s["left"]) for s in rev.get(f"{exam}/students").json()] == [(2, None, 2, 2, 0)]
    assert "0 of 2 flags answered" in rev.get("/").text and "Ann" not in rev.get("/").text
    assert "Finished" in rev.get(f"{exam}/progress").text
    empty = new_exam(prof)
    assert check(prof, empty) == 400


def test_the_worker_runs_several_at_once_and_stops(person, data, pool, worker, method):
    prof = person("prof", "professor")
    exam = add(prof, data)
    together = threading.Barrier(2, timeout=5)
    method.does = lambda stopped: together.wait()
    check(prof, exam)
    t = threading.Thread(target=worker.run)
    t.start()
    for _ in range(100):
        if states(pool) == ["done"] * 6:
            break
        time.sleep(0.1)
    worker.quit.set()
    t.join(15)
    assert states(pool) == ["done"] * 6 and not t.is_alive()


def test_flags_across_videos():
    def v(i, name, duration=None):
        return {"id": str(i), "position": i, "original": name, "duration": duration}

    def m(i, t, severity="suspicious", tag="email"):
        return {**MOMENT, "video_id": str(i), "t": t, "severity": severity, "tag": tag}
    timed = [v(1, "a/x_00_00_10_-_00_05_10.mp4"), v(2, "a/x_00_06_00_-_00_11_00.mp4")]
    assert flags.starts(timed) == [10, 360]
    assert flags.starts([v(1, "a/1.mp4", 100.0), v(2, "a/2.mp4"), v(3, "a/3.mp4")]) == [0, 100, 400]
    plain = [v(1, "a/1.mp4", 300.0), v(2, "a/2.mp4", 300.0)]
    found, hidden = flags.group(plain, {"1": [m(1, 290)], "2": [m(2, 0, "violation", "chatgpt"), m(2, 2), m(2, 15)]}, {"blocked": "", "choices": None, "every": 5})
    assert [(f["severity"], f["app"], [(p["start"], p["end"]) for p in f["pictures"]]) for f in found] == [
        ("violation", "chatgpt", [(300, 300)]), ("suspicious", "email", [(290, 302), (315, 315)])] and hidden == {}


def test_model_is_on_only_while_there_is_work(person, data, worker, method, monkeypatch):
    prof = person("prof", "professor")
    exam, asked = add(prof, data), []
    worker.switch, worker.model_ok, method.up = asked.append, False, False
    worker.pulse()
    assert asked == []  # nothing was started yet
    check(prof, exam)
    worker.pulse()
    assert asked == [True]
    method.up = True
    worker.pulse()
    assert asked == [True]
    while worker.one():
        pass
    worker.pulse()
    assert asked == [True]  # not at once: another exam may follow
    monkeypatch.setattr("examcandor.worker.IDLE", -1)
    worker.pulse()
    assert asked == [True, False]

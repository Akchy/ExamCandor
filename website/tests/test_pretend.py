"""The stand-in for the AI model. Made-up videos."""

import cv2
import numpy as np
import pytest

from examcandor import pretend, recordings
from examcandor.method import BadVideo, Stopped
from examcandor.worker import Worker
from test_checking import check, states
from test_recordings import add, at_once, put, rows  # noqa: F401


@pytest.fixture
def film(tmp_path):
    out = cv2.VideoWriter(str(tmp_path / "v.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 1, (320, 240))
    for _ in range(60):
        out.write(np.zeros((240, 320, 3), np.uint8))
    out.release()
    return tmp_path / "v.mp4"


def test_flags_say_that_they_are_made_up(person, data, pool, film, monkeypatch):
    monkeypatch.setattr(pretend, "SECONDS", (0, 0))
    monkeypatch.setattr(pretend, "FLAGGED", 1)
    prof = person("prof", "professor")
    exam = add(prof, data)
    for v in rows(pool, "SELECT id FROM videos"):
        put(pool, data, v["id"], film.read_bytes())
    worker = Worker(pool, recordings.Files(data), pretend.Pretend(), 1)
    check(prof, exam)
    while worker.one():
        pass
    assert states(pool) == ["done"] * 6
    found = rows(pool, "SELECT * FROM moments")
    assert found and {m["explanation"] for m in found} == {pretend.SAYS} and all(0 <= m["t"] < 60 and m["t"] % 5 == 0 for m in found)
    students = prof.get(f"{exam}/students").json()
    assert all(s["flags"] for s in students) and not any("other" in s["apps"] for s in students)  # words that the website knows
    assert prof.get(prof.get(f"/students/{students[0]['id']}").json()["flags"][0]["pictures"][0]["url"]).status_code == 200


def test_it_gives_the_same_answer_again_stops_when_told_and_refuses_what_is_no_video(film, monkeypatch):
    monkeypatch.setattr(pretend, "FLAGGED", 1)
    look = lambda stopped=lambda: False: pretend.Pretend().check(film, film.parent, "", "", 5, stopped, 1)  # noqa: E731
    with pytest.raises(Stopped):
        look(lambda: True)
    monkeypatch.setattr(pretend, "SECONDS", (0, 0))
    assert look() == look() and look()["duration"] == 60
    film.write_bytes(b"not a video")
    with pytest.raises(BadVideo):
        look()

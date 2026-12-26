"""Uploading from the browser, with made-up files."""

import pytest

from examcandor import checking, recordings, upload
from test_access import new_exam
from test_recordings import rows

VIDEOS = {"Bob Two/b.mp4": b"b" * 30, "Ann One/part10.mp4": b"ten", "Ann One/day 1/part2.MP4": b"two", "Ann One/zero.mp4": b""}


def begin(client, exam, videos=VIDEOS):
    return client.post(f"{exam}/upload", json={"videos": [{"path": p, "bytes": len(d)} for p, d in videos.items()]})


def put(client, vid, at, data):
    return client.put(f"/videos/{vid}/part?at={at}", content=data)


@pytest.fixture
def prof(person):
    return person("prof", "professor")


def test_an_upload_from_start_to_finish(prof, data, pool):
    exam = new_exam(prof)
    at = begin(prof, exam).json()
    assert [(v["received"], v["complete"]) for v in at] == [(0, False)] * 4
    assert "0 of 4 videos have arrived" in prof.get(exam).text and prof.post(f"{exam}/check", data={"what": "again"}).status_code == 400
    assert prof.post(f"{exam}/upload/end").status_code == 400
    for v, content in zip(at, VIDEOS.values()):
        assert put(prof, v["id"], 0, content).json() == {"received": len(content)}
    assert prof.post(f"{exam}/upload/end").json() == {"checking": False}
    found = rows(pool, "SELECT s.name, v.* FROM videos v JOIN students s ON s.id = student_id ORDER BY number, position")
    assert [(v["name"], v["original"]) for v in found] == [("Ann One", p) for p in (
        "Ann One/day 1/part2.MP4", "Ann One/part10.mp4", "Ann One/zero.mp4")] + [("Bob Two", "Bob Two/b.mp4")]
    for v in found:
        assert (data / exam[1:] / (v["id"] + v["suffix"])).read_bytes() == VIDEOS[v["original"]]
    assert len(list((data / exam[1:]).iterdir())) == 4
    assert "2 students, 4 videos" in prof.get(exam).text
    assert begin(prof, exam).status_code == 400 and put(prof, at[0]["id"], 0, b"x").status_code == 404


def test_a_broken_upload_carries_on(prof, data, pool):
    exam = new_exam(prof)
    vid = begin(prof, exam).json()[0]["id"]
    put(prof, vid, 0, b"b" * 10)
    recordings.finish_all(pool, recordings.Files(data))  # the website restarts
    at = begin(prof, exam).json()
    assert at[0] == {"id": vid, "received": 10, "complete": False}
    assert "0 of 4 videos have arrived" in prof.get(f"{exam}/setup").text
    for wrong in (0, 5, 20):  # a piece that was already received, or one too far
        res = put(prof, vid, wrong, b"b" * 5)
        assert (res.status_code, res.json()) == (409, {"received": 10})
    assert put(prof, vid, 10, b"b" * 21).status_code == 400  # more than was announced
    assert put(prof, vid, 10, b"b" * 20).json() == {"received": 30}
    assert put(prof, vid, 30, b"").status_code == 409
    assert begin(prof, exam).json()[0]["complete"]
    for other in ({**VIDEOS, "Cy/c.mp4": b"c"}, {**VIDEOS, "Bob Two/b.mp4": b"b"}, {"Bob Two/b.mp4": b"b" * 30}):
        assert "not the same folder" in begin(prof, exam, other).text


def test_only_the_owner_uploads(prof, person):
    other, rev = person("prof2", "professor"), person("rev", "reviewer")
    exam = new_exam(prof)
    vid = begin(prof, exam).json()[0]["id"]
    prof.post(f"{exam}/reviewers", data={"reviewer": [rev.uid]})
    for client in (other, rev):
        assert begin(client, exam).status_code == 404 and put(client, vid, 0, b"x").status_code == 404
        assert client.post(f"{exam}/upload/end").status_code == client.post(f"{exam}/upload/cancel").status_code == 404
    assert put(prof, vid, 0, b"b").status_code == 200


def test_bad_lists_are_refused_and_names_are_never_paths(prof, data, tmp_path):
    exam = new_exam(prof)
    for path in ("loose.mp4", "Ann/notes.txt", "/etc/x.mp4", "Ann/a\0.mp4", "Ann/" + "x" * 1000 + ".mp4", ""):
        assert begin(prof, exam, {path: b"x"}).status_code == 400
    assert begin(prof, exam, {}).status_code == 400
    assert begin(prof, exam, {"Ann/a.mp4": b"x", "Ann//a.mp4": b"x"}).status_code == 400
    at = begin(prof, exam, {"../../../up.mp4": b"x"}).json()
    put(prof, at[0]["id"], 0, b"x")
    assert [p.name for p in tmp_path.rglob("*.mp4")] == [at[0]["id"] + ".mp4"]


def test_space_counts_what_other_uploads_still_bring(prof, monkeypatch):
    one, two = new_exam(prof), new_exam(prof)
    monkeypatch.setattr(upload, "MIN_FREE", 0)
    monkeypatch.setattr(upload, "LEAST_FREE", 0)
    monkeypatch.setattr(upload.shutil, "disk_usage", lambda p: type("U", (), {"free": 60}))
    vid = begin(prof, one).json()[0]["id"]  # 36 bytes of 60
    assert "not enough space" in begin(prof, two).text
    put(prof, vid, 0, b"b" * 30)  # these are on the disk now
    assert begin(prof, two).status_code == 200


def test_cancel_and_large_pieces(prof, data, pool, monkeypatch):
    monkeypatch.setattr(upload, "PIECE", 8)
    exam = new_exam(prof)
    vid = begin(prof, exam).json()[0]["id"]
    assert put(prof, vid, 0, b"b" * 9).status_code == 413
    put(prof, vid, 0, b"b" * 8)
    prof.post(f"{exam}/upload/cancel")
    assert not (data / exam[1:]).exists() and not rows(pool, "SELECT 1 FROM videos")
    assert begin(prof, exam).status_code == 200


def test_the_check_can_start_when_the_upload_is_finished(prof, pool):
    exam = new_exam(prof)
    assert prof.post(f"{exam}/check", data={"what": "start"}).status_code == 400  # nothing is coming yet
    at = begin(prof, exam).json()
    assert "Start when the upload is finished" in prof.get(f"{exam}/setup").text
    prof.post(f"{exam}/check", data={"what": "start"})
    assert "starts by itself" in prof.get(f"{exam}/setup").text and not checking.wanted(pool) and not checking.claim(pool)
    prof.post(f"{exam}/check", data={"what": "stop"})
    assert "starts by itself" not in prof.get(f"{exam}/setup").text
    prof.post(f"{exam}/check", data={"what": "start"})
    for v, content in zip(at, VIDEOS.values()):
        put(prof, v["id"], 0, content)
    assert not checking.claim(pool)
    assert prof.post(f"{exam}/upload/end").json() == {"checking": True}
    assert checking.claim(pool) and "Nothing to do now" in prof.get(exam).text
    other = new_exam(prof)
    begin(prof, other)
    prof.post(f"{other}/check", data={"what": "start"})
    prof.post(f"{other}/upload/cancel")  # then the wish is gone too
    assert not rows(pool, "SELECT 1 FROM exams WHERE id = %s AND checking", other.split("/")[-1])

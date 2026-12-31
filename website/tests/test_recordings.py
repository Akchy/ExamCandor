"""Taking recordings in, sharing students, deleting. All files are made up."""

import os
import re

import pytest

from examcandor import recordings
from test_access import new_exam


@pytest.fixture(autouse=True)
def at_once(monkeypatch):
    monkeypatch.setattr(recordings, "QUIET_SECONDS", -1)


def copy_in(data, exam="December", students=("Ann One", "Bob Two", "Cy Three")):
    folder = data / "recordings" / exam
    for s in students:
        (folder / s).mkdir(parents=True)
        for n in (10, 2):
            (folder / s / f"{s} part{n}.mp4").write_text(f"{s} {n}")
    return folder


def allow(*professors, folder="December"):
    """What an admin does on the Recordings page"""
    with professors[0].pool.connection() as c:
        for p in professors:
            c.execute("INSERT INTO folder_professors VALUES (%s, %s, %s)", [folder, p.uid, recordings.mark(professors[0].recordings / folder)])


def add(prof, data, *others, **kw):
    """An exam of prof, and of the others, with a folder of its own"""
    folder = next(f"December{n}" for n in ("", *range(2, 9)) if not (data / f"recordings/December{n}").exists())
    copy_in(data, folder, **kw)
    allow(prof, *others, folder=folder)
    exam = new_exam(prof)
    assert prof.post(f"{exam}/recordings", data={"folder": folder}).status_code == 303
    return exam


def put(pool, data, vid, content):
    """Another file as this video, in the admin's folder"""
    v = rows(pool, "UPDATE videos v SET bytes = %s FROM students s JOIN exams e ON e.id = s.exam_id WHERE s.id = v.student_id AND v.id = %s RETURNING e.source, v.original",
             len(content), vid)[0]
    path = data / "recordings" / v["source"] / v["original"]
    path.write_bytes(content)
    return path


def rows(pool, sql, *values):
    with pool.connection() as c:
        return c.execute(sql, values).fetchall()


def everything_in(folder):
    return {str(p.relative_to(folder)): p.read_bytes() if p.is_file() else None for p in folder.rglob("*")}


def test_a_folder_is_used_where_it_is(person, data, pool):
    prof = person("prof", "professor")
    folder = copy_in(data)
    (folder / "Dee Empty").mkdir()
    (folder / "Ann One" / "notes.txt").write_text("keep")
    before, exam = everything_in(folder), new_exam(prof)
    assert "No folder is here yet" in prof.get(f"{exam}/setup").text  # not chosen for it yet
    allow(prof)
    text = prof.get(f"{exam}/setup").text
    assert "4 students, 6 videos" in text and "1 student has no videos: Dee Empty" in text
    assert prof.post(f"{exam}/recordings", data={"folder": "December"}).status_code == 303
    first = rows(pool, "SELECT v.* FROM videos v JOIN students s ON s.id = student_id WHERE number = 1 AND position = 1")[0]
    assert first["original"] == "Ann One/Ann One part2.mp4" and prof.get(f"/videos/{first['id']}").text == "Ann One 2"
    assert everything_in(folder) == before and not (data / exam[1:]).exists()  # nothing moved, nothing copied
    text = prof.get(exam).text
    assert "4 students, 6 videos" in text and "The videos stay where they are." in text and "Ann One" in prof.get(f"{exam}/students", headers={"Accept": "text/html"}).text
    assert prof.post(f"{exam}/recordings", data={"folder": "December"}).status_code == 400
    assert "December" not in prof.get("/exams/new").text  # one exam for each folder


def test_folders_are_only_for_the_chosen_professors(person, data):
    a, b = person("prof", "professor"), person("prof2", "professor")
    copy_in(data)
    allow(a)
    mine, theirs = new_exam(a), new_exam(b)
    assert "December" in a.get(f"{mine}/setup").text and "December" not in b.get(f"{theirs}/setup").text + b.get("/exams/new").text
    for folder in ("December", "../recordings/December", str(data / "recordings/December"), "", ".", ".."):
        assert b.post(f"{theirs}/recordings", data={"folder": folder}).status_code == 400
        if folder:
            assert b.post("/exams", data={"folder": folder}).status_code == 400
    assert not [e for e in rows(a.pool, "SELECT name FROM exams") if e["name"] != "Networks 1"]  # and no exam is left behind
    for path, form in (("recordings", {"folder": "December"}), ("finish", {}), ("students", {}),
                       ("delete", {"what": "exam", "name": "Networks 1"})):
        assert b.post(f"{mine}/{path}", data=form).status_code == 404
    assert (data / "recordings/December/Ann One").exists() and a.get(mine).status_code == 200


def test_links_and_hidden_files_are_left_out(person, data, tmp_path, pool):
    prof = person("prof", "professor")
    folder = copy_in(data, students=("Ann One",))
    (tmp_path / "secret.mp4").write_text("x")
    os.symlink(tmp_path / "secret.mp4", folder / "Ann One" / "link.mp4")
    os.symlink(tmp_path, folder / "Linked")
    os.symlink(tmp_path, data / "recordings/linked exam")
    (folder / "Ann One" / "._part.mp4").write_text("x")
    (folder / "loose.mp4").write_text("x")
    allow(prof), allow(prof, folder="linked exam")
    exam = new_exam(prof)
    text = prof.get(f"{exam}/setup").text
    assert "1 student, 2 videos" in text and "1 video is not inside" in text and "linked exam" not in text
    prof.post(f"{exam}/recordings", data={"folder": "December"})
    assert len(rows(pool, "SELECT 1 FROM videos")) == 2


def test_a_folder_still_being_copied_is_refused(person, data, monkeypatch):
    monkeypatch.setattr(recordings, "QUIET_SECONDS", 120)
    prof = person("prof", "professor")
    copy_in(data)
    allow(prof)
    exam = new_exam(prof)
    text = prof.get(f"{exam}/setup").text
    assert "Still being copied" in text and re.search(r'value="December"[^>]* disabled>Use this folder', text)
    assert "may still be being copied" in prof.post(f"{exam}/recordings", data={"folder": "December"}).text


def test_a_full_disk_is_refused(person, data, monkeypatch):
    monkeypatch.setattr(recordings, "MIN_FREE", 10**18)
    prof = person("prof", "professor")
    copy_in(data)
    allow(prof)
    assert "almost full" in prof.post(f"{new_exam(prof)}/recordings", data={"folder": "December"}).text


def test_reviewers_see_only_their_students_and_no_names(person, data, pool):
    prof, r1, r2 = person("prof", "professor"), person("rev1", "reviewer"), person("rev2", "reviewer")
    exam = add(prof, data)
    prof.post(f"{exam}/reviewers", data={"reviewer": [r1.uid, r2.uid]})  # they get an equal share at once
    seen = lambda client: [s["number"] for s in client.get(f"{exam}/students").json()]  # noqa: E731
    assert seen(r1) == [1, 3] and seen(r2) == [2] and "Bob Two" not in r2.get(f"{exam}/students").text + r2.get(f"{exam}/review").text + r2.get("/").text
    ids = [r["id"] for r in rows(pool, "SELECT id FROM students ORDER BY number")]
    assert prof.post(f"{exam}/students", data={"student": ids, "reviewer": [r2.uid, r2.uid, ""]}).status_code == 303
    assert seen(r2) == [1, 2] and seen(r1) == [] and "No students for you yet" in r1.get("/").text
    assert prof.post(f"{exam}/students", data={"student": ids[:1], "reviewer": [prof.uid]}).status_code == 400
    prof.post(f"{exam}/reviewers", data={"reviewer": [r1.uid]})  # the students of who is taken off go to the others, and the professor's stay
    assert r2.get(exam).status_code == 404
    assert [r["reviewer_id"] for r in rows(pool, "SELECT reviewer_id FROM students ORDER BY number")] == [r1.uid, r1.uid, None]
    prof.post(f"{exam}/reviewers", data={})
    assert not rows(pool, "SELECT 1 FROM students WHERE reviewer_id IS NOT NULL")


def test_one_professor_cannot_change_anothers_students(person, data, pool):
    a, b, r = person("prof", "professor"), person("prof2", "professor"), person("rev", "reviewer")
    add(a, data)
    sid, theirs = rows(pool, "SELECT id FROM students")[0]["id"], new_exam(b)
    b.post(f"{theirs}/reviewers", data={"reviewer": [r.uid]})
    b.post(f"{theirs}/students", data={"student": [sid], "reviewer": [r.uid]})
    assert not rows(pool, "SELECT 1 FROM students WHERE reviewer_id IS NOT NULL")


def test_deleting_removes_only_that_exam_and_lets_its_folder_go(person, data, pool):
    from test_deleted import remove_for_good
    prof, admin = person("prof", "professor"), person("boss", "admin")
    one, two = add(prof, data), add(prof, data)
    before = everything_in(data / "recordings")
    (data / one[1:] / "pictures").mkdir(parents=True)
    assert "The video recordings are not touched" in prof.get(f"{one}/delete").text
    remove_for_good(prof, admin, pool, data, one)
    assert prof.get(one).status_code == 404 and not (data / one[1:]).exists()
    assert "3 students, 6 videos" in prof.get(two).text and everything_in(data / "recordings") == before
    assert rows(pool, "SELECT 1 FROM log WHERE action = 'exam deleted' AND exam_id = %s", one.split("/")[-1])
    third = new_exam(prof)
    assert prof.post(f"{third}/recordings", data={"folder": "December"}).status_code == 303  # it can be used again

"""The folders that admins copy to the server, and exams that several professors run together. Made-up data."""

import os
import re

import pytest

from examcandor import db, deleted, recordings
from examcandor.worker import Worker
from test_access import new_exam
from test_recordings import add, allow, at_once, copy_in, everything_in, rows  # noqa: F401
from test_review import answer, flags_of, moment

PAGE = {"Accept": "text/html"}


@pytest.fixture
def two(person, data, pool):
    """An exam of two professors, with one flag about student 1. An admin, a reviewer and a professor of nothing."""
    class X:
        a, b, c = (person(n, "professor") for n in ("prof", "prof2", "prof3"))
        rev, admin = person("rev", "reviewer"), person("boss", "admin")
    X.exam = add(X.a, data, X.b)
    X.s1 = rows(pool, "SELECT id FROM students WHERE number = 1")[0]["id"]
    X.v1 = rows(pool, "SELECT id FROM videos WHERE student_id = %s AND position = 1", X.s1)[0]["id"]
    with pool.connection() as c:
        c.execute("UPDATE videos SET duration = 300, state = 'done'")
        moment(c, X.v1, 10)
    return X


def choose(admin, folder, *professors):
    return admin.post("/recordings/professors", data={"folder": folder, "professor": [p.uid for p in professors]})


def test_the_admin_chooses_who_gets_a_folder(person, data, pool):
    admin, a, b = person("boss", "admin"), person("prof", "professor"), person("prof2", "professor")
    assert "No folder is here yet" in admin.get("/recordings").text and str(data / "recordings") in admin.get("/recordings").text
    folder = copy_in(data)
    (folder / "Dee Empty").mkdir()
    text = admin.get("/recordings").text
    assert "4 students, 6 videos" in text and "1 student has no videos." in text and "nobody sees it" in text
    assert not any(n in text for n in ("Ann One", "Dee Empty"))  # the page needs no names of students
    box = admin.get("/recordings/professors?folder=December").text
    assert a.uid in box and b.uid in box and "checked" not in box.split("<dialog")[1]
    assert choose(admin, "December", a, b).status_code == 303
    assert all("December" in p.get("/exams/new").text for p in (a, b))
    assert "prof, prof2" in admin.get("/recordings").text and "December" not in choose(admin, "December", b).text + a.get("/exams/new").text
    where = b.post("/exams", data={"folder": "December"}).headers["location"]  # the exam gets the folder's name
    text = admin.get("/recordings").text
    assert "In use: exam “December”" in text and "<h1 id=\"examtitle\">December</h1>" in b.get(where).text
    assert choose(admin, "December", a, b).status_code == 303 and a.get(where).status_code == 200  # also later
    assert choose(admin, "December", a).status_code == 303 and b.get(where).status_code == 404
    res = choose(admin, "December")
    assert res.status_code == 400 and "at least one active professor" in res.text and a.get(where).status_code == 200
    assert {r["action"] for r in rows(pool, "SELECT action FROM log WHERE action LIKE 'professor%%'")} == {"professor chosen", "professor taken off"}


def test_only_admins_choose_and_only_real_professors_are_chosen(two, data):
    copy_in(data, "June")
    for p in (two.a, two.rev):
        assert p.get("/recordings").status_code == p.get("/recordings/professors?folder=June").status_code == choose(p, "June", two.a).status_code == 404
    assert choose(two.admin, "June", two.rev).status_code == choose(two.admin, "June", two.admin).status_code == 400
    for folder in ("July", "..", "../exams", ""):
        assert choose(two.admin, folder, two.a).status_code == 400
    assert two.admin.get(two.exam).status_code == 404  # an admin still opens no exam
    choose(two.admin, "June", two.c)
    (data / "recordings/June").rename(data / "recordings/July")
    two.admin.get("/recordings")
    copy_in(data, "June")
    assert "June" not in two.c.get("/exams/new").text  # another folder with the same name is not theirs


def swap(data, name="June"):
    """The admin takes a folder away and copies another exam under the same name. No page is opened in between."""
    (data / "recordings" / name).rename(data / "elsewhere")
    copy_in(data, name, students=("Noa New", "Omar New"))


def test_another_folder_with_the_same_name_is_nobodys(two, data, pool):
    copy_in(data, "June")
    choose(two.admin, "June", two.b, two.c)
    assert "June" in two.c.get("/exams/new").text
    swap(data)
    assert "June" not in two.c.get("/exams/new").text
    assert two.c.post("/exams", data={"folder": "June"}).status_code == 400 and not rows(pool, "SELECT 1 FROM students WHERE name = 'Noa New'")
    assert "checked" not in two.admin.get("/recordings/professors?folder=June").text.split("<dialog")[1]  # nobody is chosen without being seen
    assert "nobody sees it" in two.admin.get("/recordings").text
    choose(two.admin, "June", two.c)
    where = two.c.post("/exams", data={"folder": "June"}).headers["location"].removesuffix("/setup")
    assert "Noa New" in two.c.get(f"{where}/students", headers=PAGE).text and two.b.get(where).status_code == 404


def test_after_a_removal_only_the_same_folder_is_free_again(two, data, pool):
    files = recordings.Files(data)
    for other in (False, True):
        copy_in(data, "June")
        choose(two.admin, "June", two.c)
        where = two.c.post("/exams", data={"folder": "June"}).headers["location"].removesuffix("/setup")
        two.c.post(f"{where}/delete", data={"name": "June"})
        two.admin.post(f"/deleted/{where.split('/')[-1]}/remove", data={"name": "June"})
        with pool.connection() as c:
            c.execute("UPDATE exams SET removing_at = now() - interval '1 hour' WHERE id = %s", [where.split("/")[-1]])
        if other:
            swap(data)
        assert deleted.finish(pool, files, where.split("/")[-1])
        assert ("June" in two.c.get("/exams/new").text) is not other
        if not other:
            (data / "recordings/June").rename(data / "first")


def test_choices_stay_while_the_disk_is_not_there(two, data, pool):
    copy_in(data, "June")
    choose(two.admin, "June", two.c)
    (data / "recordings").rename(data / "away")
    assert "June" not in two.c.get("/exams/new").text and two.admin.get("/recordings").status_code == 200
    (data / "away").rename(data / "recordings")
    assert "June" in two.c.get("/exams/new").text


def test_all_professors_of_an_exam_can_do_the_same(two, pool):
    for me, other in ((two.a, "prof2"), (two.b, "prof")):
        assert f"Professors: you and {other}" in me.get(two.exam).text and "Networks 1" in me.get("/").text
        assert me.get(f"/students/{two.s1}").json()["name"] == "Ann One" and me.get(f"/videos/{two.v1}").status_code == 200
        assert f"{other} is also a professor of this exam and will lose it too" in me.get(f"{two.exam}/delete").text
    assert two.b.post(f"{two.exam}/reviewers", data={"reviewer": [two.rev.uid]}).status_code == 303
    assert "prof and prof2, " in two.rev.get("/").text and "Ann One" not in two.rev.get(f"/students/{two.s1}").text
    assert "rev" in [r["shown"] for r in rows(pool, "SELECT shown FROM users WHERE id IN (SELECT reviewer_id FROM students)")]
    answer(two.b, two.s1, flags_of(two.b, two.s1)[0], "unsure")
    assert "prof2 was not sure." in two.a.get(two.exam).text and "You were not sure." in two.b.get(two.exam).text
    assert two.c.get(two.exam).status_code == 404


def test_a_decision_says_whose_it_is_and_is_not_overwritten_unseen(two):
    answer(two.a, two.s1, flags_of(two.a, two.s1)[0], "confirmed")
    stamp = lambda p: re.search(r'name="stamp" value="(.*?)"', p.get(f"{two.exam}/results").text)[1]  # noqa: E731
    decide = lambda p, at, d="violation", note="x": p.post(f"/students/{two.s1}/decision", data={"decision": d, "note": note, "stamp": at})  # noqa: E731
    old = stamp(two.b)
    assert old == "none" and decide(two.a, stamp(two.a)).status_code == 303
    assert "<small>by you</small>" in two.a.get(f"{two.exam}/results").text and "<small>by prof</small>" in two.b.get(f"{two.exam}/results").text
    res = decide(two.b, old, "no_action")
    assert res.status_code == 400 and "prof has saved a decision" in res.text and 'Violation</span><small>by prof, today' in two.b.get(f"{two.exam}/results").text
    assert decide(two.b, stamp(two.b)).status_code == 303 and "<small>by prof</small>" in two.b.get(f"{two.exam}/results").text  # nothing new
    assert decide(two.b, stamp(two.b), "no_action").status_code == 303 and "<small>by prof2</small>" in two.a.get(f"{two.exam}/results").text


def test_a_shared_link_names_both_and_either_can_end_it(two, visitor):
    answer(two.a, two.s1, flags_of(two.a, two.s1)[0], "confirmed")
    two.a.post(f"/students/{two.s1}/decision", data={"decision": "violation"})
    link = lambda p: "/shared/" + re.search(r'/shared/([\w-]{40,})"', p.post(f"{two.exam}/share", data={"days": "7"}).text)[1]  # noqa: E731
    at = link(two.a)
    assert "Decided by prof and prof2." in visitor().get(at).text
    assert two.b.post(f"{two.exam}/share/stop").status_code == 303 and visitor().get(at).status_code == 404
    at = link(two.b)
    choose(two.admin, "December", two.a)
    assert visitor().get(at).status_code == 404  # who made it is no professor of this exam any more


def test_an_exam_with_another_professor_needs_nobody_to_take_over(two, data, pool):
    own = add(two.b, data)
    copy_in(data, "June")
    choose(two.admin, "June", two.b)
    box = two.admin.get(f"/accounts/{two.b.uid}/remove").text
    assert "Who takes over the exam?" in box and "2 exams" in box and "go on with their other professors" in box
    gone = lambda why, heir="": two.admin.post(f"/accounts/{two.b.uid}/remove", data={"username": "prof2", "why": why, "heir": heir})  # noqa: E731
    assert gone("erased").status_code == 400 and gone("left", two.c.uid).status_code == 303
    assert two.c.get(own).status_code == 200 and two.c.get(two.exam).status_code == 404  # only what nobody else has
    assert '<span class="removed">prof2 (left)</span>' in two.a.get(two.exam).text and not rows(pool, "SELECT 1 FROM folder_professors")
    assert gone("erased").status_code == 303 and "Former professor 1" in two.a.get(two.exam).text


def test_a_missing_or_changed_folder_is_said_and_never_shows_another_video(two, data, tmp_path):
    folder, video = data / "recordings/December", data / "recordings/December/Ann One/Ann One part2.mp4"
    watch = lambda: two.a.get(f"/videos/{two.v1}").status_code  # noqa: E731
    folder.rename(data / "recordings/other")
    assert watch() == 404 and "is missing on the server" in two.a.get(two.exam).text and "This folder is missing" in two.admin.get("/recordings").text
    (data / "recordings/other").rename(folder)
    assert watch() == 200 and "is missing" not in two.a.get(two.exam).text + two.admin.get("/recordings").text
    was = video.read_bytes()
    video.write_bytes(b"a longer video of somebody else")
    assert watch() == 404
    video.unlink()
    (tmp_path / "x").write_bytes(was)
    video.symlink_to(tmp_path / "x")
    assert watch() == 404


def test_what_the_website_may_not_read_is_said(person, data):
    prof, admin = person("prof", "professor"), person("boss", "admin")
    folder = copy_in(data)
    allow(prof)
    os.chmod(folder / "Ann One", 0)
    try:
        assert "may not read everything" in admin.get("/recordings").text and "may not read everything" in prof.get("/exams/new").text
        assert prof.post("/exams", data={"folder": "December"}).status_code == 400
    finally:
        os.chmod(folder / "Ann One", 0o700)
    os.mkdir(os.fsencode(folder) + b"/\xff")
    assert "cannot be read. Rename it" in admin.get("/recordings").text and prof.post("/exams", data={"folder": "December"}).status_code == 400
    os.mkdir(os.fsencode(data / "recordings") + b"/\xfe")
    assert admin.get("/recordings").status_code == 200


def test_the_method_sees_codes_and_never_the_same_name_twice(person, data, pool):
    prof = person("prof", "professor")
    for s in ("Ann One", "Bob Two"):
        (data / "recordings/December" / s).mkdir(parents=True)
        (data / "recordings/December" / s / "part1.mp4").write_text(s)
    allow(prof)
    before, seen = everything_in(data / "recordings"), {}

    class Method:
        ready = staticmethod(lambda: True)

        def check(self, video, folder, *_):
            seen[video.stem] = video.read_text()
            assert "part1" not in str(video) and "Ann" not in str(video)
            return {"duration": 10.0, "moments": []}
    exam = prof.post("/exams", data={"folder": "December"}).headers["location"].removesuffix("/setup")
    prof.post(f"{exam}/check", data={"what": "start"})
    worker = Worker(pool, recordings.Files(data), Method(), 1)
    while worker.one():
        pass
    assert sorted(seen.values()) == ["Ann One", "Bob Two"] and everything_in(data / "recordings") == before
    assert not list((data / exam[1:] / "work").iterdir())
    assert {r["state"] for r in rows(pool, "SELECT state FROM videos")} == {"done"}


def test_exams_from_before_keep_their_professor(pool, cluster):
    """The database of the version before this one"""
    with pool.connection() as c:
        c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public; CREATE TABLE applied (file text PRIMARY KEY)")
        for f in sorted(db.SQL.glob("*.sql")):
            if f.name < "014":
                c.execute(f.read_text())
                c.execute("INSERT INTO applied VALUES (%s)", [f.name])
        c.execute("INSERT INTO users (id, username, password_hash, role) VALUES ('u', 'prof', 'x', 'professor')")
        c.execute("INSERT INTO exams (id, name, owner_id, rules, files) VALUES ('e', 'Old', 'u', 'r', 'ready')")
    db.connect(cluster).close()
    assert rows(pool, "SELECT * FROM exam_professors") == [{"exam_id": "e", "user_id": "u"}]
    assert rows(pool, "SELECT source, files FROM exams") == [{"source": None, "files": "ready"}]  # its videos are where they were


def test_an_uploaded_exam_needs_no_folder(person):
    prof = person("prof", "professor")
    exam = new_exam(prof)
    text = prof.get(f"{exam}/setup", headers=PAGE).text
    assert "Upload from this computer instead" in text and 'id="folder"' in text and "data-refresh" in text

"""The admin's first page, what needs an admin, and the panel of an exam. Made-up data."""

import re

from examcandor import overview
from test_access import new_exam
from test_folders import choose, two  # noqa: F401
from test_recordings import at_once, copy_in, rows  # noqa: F401
from test_review import moment  # noqa: F401

PAGE = {"Accept": "text/html"}
MENU = r'class="count"[^>]*>(\d+)<'


def home(admin):
    return admin.get("/", headers=PAGE).text


def count(text):
    return int(m[1]) if (m := re.search(MENU, text)) else 0


def test_an_admin_starts_with_what_needs_them(two, data, pool):
    text = home(two.admin)
    assert "Nothing needs you." in text and not count(text) and "free" in text and "Not running" in text
    copy_in(data, "June")
    text = home(two.admin)
    assert "“June” has no professor yet" in text and "3 students, 6 videos" in text and count(text) == 1 and "1 thing needs you." in text
    assert not any(x in text for x in ("Ann One", "Bob Two", "onfirmed", two.s1))
    assert count(two.admin.get("/log", headers=PAGE).text) == 1  # the menu says it on every page
    box = two.admin.get("/recordings/professors?folder=June&back=overview").text
    assert 'name="back" value="overview"' in box
    res = two.admin.post("/recordings/professors", data={"folder": "June", "professor": [two.b.uid], "back": "overview"})
    assert res.headers["location"] == "/?saved=1" and "Nothing needs you." in home(two.admin)
    for p in (two.a, two.rev):
        text = home(p)
        assert not count(text) and "The server" not in text


def test_a_missing_folder_and_a_code_that_was_not_used(two, data, pool):
    (data / "recordings/December").rename(data / "recordings/.away")
    assert "The folder “December” is missing" in home(two.admin)
    (data / "recordings/.away").rename(data / "recordings/December")
    two.admin.post("/accounts", data={"name": "Zoe Late", "email": "zoe@example.edu", "username": "zoe.late", "role": "reviewer"})
    assert "Zoe Late" not in home(two.admin)
    with pool.connection() as c:
        c.execute("UPDATE users SET code_expires = now() - interval '1 day' WHERE username = 'zoe.late'")
    text = home(two.admin)
    assert "Zoe Late has not logged in" in text and count(text) == 1
    uid = rows(pool, "SELECT id FROM users WHERE username = 'zoe.late'")[0]["id"]
    res = two.admin.post(f"/accounts/{uid}/reset", data={"back": "overview"}, headers=PAGE)
    assert re.search(r"<code[^>]*>[A-Z2-9]{4}-[A-Z2-9]{4}</code>", res.text) and "<h1>Overview" in res.text and "Nothing needs you." in res.text


def test_a_folder_that_cannot_be_used_is_said(two, data):
    copy_in(data, "June")
    choose(two.admin, "June", two.b)
    assert not count(home(two.admin))
    (data / "recordings/Nothing").mkdir()
    choose(two.admin, "Nothing", two.b)
    text = two.admin.get("/recordings", headers=PAGE).text
    assert "No videos were found" in text and count(text) == 1 and "The folder “Nothing” cannot be used" in home(two.admin)


def test_the_checking_program_counts_only_when_videos_wait(two, pool):
    assert not count(home(two.admin))
    with pool.connection() as c:
        c.execute("UPDATE videos SET state = 'new'")
        c.execute("UPDATE exams SET checking = true")
    text = home(two.admin)
    assert "The checking program is not running" in text and count(text) == 1
    with pool.connection() as c:
        c.execute("INSERT INTO worker (seen_at, model_ok) VALUES (now(), true)")
    text = home(two.admin)
    assert "The checking program is not running" not in text and "Not running" not in text and not count(text)


def test_little_space_is_said(two, monkeypatch):
    monkeypatch.setattr(overview, "disks", lambda files: [{"name": "", "free": 10 * 10**9, "total": 2 * 10**12, "percent": 99}])
    text = home(two.admin)
    assert "The disk is almost full" in text and count(text) == 1 and "10.0 GB free" in text and "2.0 TB" in text


def test_an_uploaded_exam_gets_another_professor(two, pool):
    where = new_exam(two.c, "Uploaded")
    code = where.split("/")[2]
    panel = two.admin.get(f"/current/{code}").text
    assert "Uploaded" in panel and "prof3" in panel and f"/current/{code}/delete" in panel and "Nobody can open" not in panel
    two.admin.post(f"/accounts/{two.c.uid}/remove", data={"username": "prof3", "why": "left"})
    assert "Nobody can open “Uploaded”" in home(two.admin) and "Nobody can open it" in two.admin.get("/exams").text
    give = lambda *who, by=two.admin: by.post(f"/current/{code}/professors", data={"professor": [p.uid for p in who]})  # noqa: E731
    assert give().status_code == 400 and "at least one active professor" in give().text
    assert give(two.rev).status_code == 400 and give(two.a, by=two.a).status_code == give(two.a, by=two.rev).status_code == 404
    assert two.admin.get(f"/current/{code}/professors").status_code == 200 and two.a.get(f"/current/{code}").status_code == 404
    assert give(two.a).headers["location"] == f"/current/{code}?saved=1" and two.a.get(f"/exams/{code}").status_code == 200
    assert "Nothing needs you." in home(two.admin)
    assert {r["action"] for r in rows(pool, "SELECT action FROM log WHERE exam_id = %s AND action LIKE 'professor%%'", code)} == {"professor chosen", "professor taken off"}
    assert two.admin.get("/current/x").status_code == two.admin.post("/current/x/professors", data={"professor": [two.a.uid]}).status_code == 404


def test_a_deleted_exam_has_no_panel_and_needs_nobody(two, pool, data):
    code = two.exam.split("/")[-1]
    two.a.post(f"{two.exam}/delete", data={"name": rows(pool, "SELECT name FROM exams WHERE id = %s", code)[0]["name"]})
    (data / "recordings/December").rename(data / "recordings/.away")
    assert two.admin.get(f"/current/{code}").status_code == two.admin.post(f"/current/{code}/professors", data={"professor": [two.a.uid]}).status_code == 404
    assert "Nothing needs you." in home(two.admin)


def test_folders_are_in_groups(two, data):
    copy_in(data, "June")
    copy_in(data, "July")
    choose(two.admin, "July", two.b)
    text = two.admin.get("/recordings").text
    at = [text.index(x) for x in ("Needs you", "<b>June</b>", "Waiting for a professor", "<b>July</b>", "In use</span>", "<b>December</b>")]
    assert at == sorted(at)

"""Removing people who left, or who asked for their data to be deleted. Their work stays. Made-up data."""

import re
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import GOOD
from examcandor import accounts
from test_recordings import at_once, rows  # noqa: F401
from test_review import answer, flags_of, setup  # noqa: F401

RED = '<span class="removed">{}</span>'


def remove(admin, who, name, why="left", heir=""):
    return admin.post(f"/accounts/{who.uid}/remove", data={"username": name, "why": why, "heir": heir})


def lists(admin):
    """The two lists: current people, and former people"""
    return admin.get("/accounts").text, admin.get("/accounts?former=1").text


def user(pool, uid):
    return rows(pool, "SELECT * FROM users WHERE id = %s", uid)[0]


def test_the_username_must_be_typed(setup, pool):
    text = setup.admin.get(f"/accounts/{setup.rev.uid}/remove").text
    assert "Remove rev" in text and "1 student" in text and 'name="username"' in text
    for typed in ("", "rev2", "yes"):
        assert remove(setup.admin, setup.rev, typed).status_code == 400
    assert setup.admin.post(f"/accounts/{setup.rev.uid}/remove").status_code == 400
    assert setup.rev.get(f"{setup.exam}/review").status_code == 200
    assert remove(setup.admin, setup.rev, " Rev ").headers["location"].startswith("/accounts?")
    assert rows(pool, "SELECT subject FROM log WHERE action = 'account removed'") == [{"subject": setup.rev.uid}]


def test_a_removed_person_is_out_and_in_the_other_list(setup, visitor):
    remove(setup.admin, setup.rev, "rev")
    assert setup.rev.get("/password").headers["location"] == "/login"
    assert visitor().post("/login", data={"username": "rev", "password": GOOD}).status_code == 400
    people, gone = lists(setup.admin)
    assert setup.rev.uid not in people and setup.rev.uid in gone and setup.other.uid in people and setup.other.uid not in gone


def test_a_removed_account_can_only_be_restored(setup, pool, visitor):
    remove(setup.admin, setup.rev, "rev")
    for action in ("enable", "disable", "reset"):
        assert "Restore them first" in setup.admin.post(f"/accounts/{setup.rev.uid}/{action}").text
    assert remove(setup.admin, setup.rev, "rev").status_code == 400
    assert visitor().post("/login", data={"username": "rev", "password": GOOD}).status_code == 400
    again = setup.admin.post("/accounts", data={"username": "rev", "role": "reviewer", "name": "New Person", "email": "new@example.edu"})
    assert again.status_code == 400 and "not available" in again.text
    text = setup.admin.post(f"/accounts/{setup.rev.uid}/restore").text
    first = re.search(r"<code>(.+?)</code>", text)[1]
    assert visitor().post("/login", data={"username": "rev", "password": first}).status_code == 303
    assert setup.admin.post(f"/accounts/{setup.rev.uid}/restore").status_code == 400  # not removed any more
    assert rows(pool, "SELECT removed_at, removed_by, active FROM users WHERE username = 'rev'") == [{"removed_at": None, "removed_by": None, "active": True}]


def test_only_admins_remove_and_nobody_removes_themselves(setup, person, pool):
    for client in (setup.prof, setup.rev):
        assert client.get(f"/accounts/{setup.other.uid}/remove").status_code == 404
        assert remove(client, setup.other, "rev2").status_code == 404
        assert client.post(f"/accounts/{setup.other.uid}/restore").status_code == 404
    assert "cannot remove your own" in remove(setup.admin, setup.admin, "boss").text
    assert setup.admin.get("/accounts/nobody/remove").status_code == 404
    second = person("boss2", "admin")
    with ThreadPoolExecutor() as at_once:  # two admins remove each other at the same moment
        list(at_once.map(lambda x: remove(*x), ((setup.admin, second, "boss2"), (second, setup.admin, "boss"))))
    assert len(rows(pool, "SELECT 1 FROM users WHERE role = 'admin' AND active")) == 1


def test_an_admin_removed_meanwhile_removes_nobody(setup, person, pool):
    second = person("boss2", "admin")
    remove(setup.admin, second, "boss2")
    with pool.connection() as c, pytest.raises(accounts.Problem):
        accounts.remove(c, setup.rev.uid, second.uid, "rev")


def test_an_admin_who_is_out_changes_no_account(setup, person, pool):
    second = person("boss2", "admin")
    remove(setup.admin, second, "boss2")
    new = {"full_name": "A B", "email": "a@example.edu", "username": "new.name", "department": ""}
    before = rows(pool, "SELECT * FROM users ORDER BY id")
    for do in (lambda c: accounts.create_user(c, "third", "admin", by=second.uid), lambda c: accounts.restore(c, second.uid, second.uid),
               lambda c: accounts.reset_password(c, setup.rev.uid, second.uid), lambda c: accounts.set_active(c, setup.admin.uid, False, second.uid),
               lambda c: accounts.change_details(c, setup.rev.uid, second.uid, new)):
        with pytest.raises(accounts.Problem, match="not active any more"), pool.connection() as c:
            do(c)
    assert rows(pool, "SELECT * FROM users ORDER BY id") == before


def test_two_admins_cannot_disable_each_other(setup, person, pool):
    second = person("boss2", "admin")
    with ThreadPoolExecutor() as at_once:
        list(at_once.map(lambda x: x[0].post(f"/accounts/{x[1].uid}/disable"), ((setup.admin, second), (second, setup.admin))))
    assert len(rows(pool, "SELECT 1 FROM users WHERE role = 'admin' AND active")) == 1


def test_a_reviewers_work_stays_and_the_name_is_red(setup, pool):
    first, second = flags_of(setup.rev, setup.s1)
    answer(setup.rev, setup.s1, first, "confirmed")
    setup.rev.post(f"/students/{setup.s1}/marks", json={"video": 1, "t": 50, "severity": "violation", "note": "a phone"})
    before = rows(pool, "SELECT * FROM answers"), rows(pool, "SELECT id, reviewer_id FROM students ORDER BY id"), rows(pool, "SELECT * FROM exam_reviewers ORDER BY user_id")
    remove(setup.admin, setup.rev, "rev")
    assert before == (rows(pool, "SELECT * FROM answers"), rows(pool, "SELECT id, reviewer_id FROM students ORDER BY id"), rows(pool, "SELECT * FROM exam_reviewers ORDER BY user_id"))
    for page in ("", "/setup", "/results"):
        assert RED.format("rev (left)") in setup.prof.get(setup.exam + page).text, page
        assert RED.format("rev2 (left)") not in setup.prof.get(setup.exam + page).text
    s = setup.prof.get(f"/students/{setup.s1}").json()
    assert [(f["by"], f["by_removed"]) for f in s["flags"]] == [("rev (left)", True), ("", False)]
    assert [(m["by"], m["by_removed"]) for m in s["marks"]] == [("rev (left)", True)]
    assert '"rev (left)"' in setup.prof.get(f"{setup.exam}/flags.csv").text


def test_a_removed_reviewer_gets_no_new_students(setup, pool):
    remove(setup.admin, setup.rev, "rev")
    its = lambda: {r["id"]: r["reviewer_id"] for r in rows(pool, "SELECT id, reviewer_id FROM students")}  # noqa: E731
    give = lambda sid, uid: setup.prof.post(f"{setup.exam}/students", data={"student": [sid], "reviewer": [uid]})  # noqa: E731
    assert give(setup.s1, setup.rev.uid).status_code == 303  # as it was: saving the whole list must work
    assert give(setup.s2, setup.rev.uid).status_code == 400 and its()[setup.s2] is None
    assert setup.prof.post(f"{setup.exam}/reviewers", data={"reviewer": [setup.other.uid]}).status_code == 303
    assert its()[setup.s1] == setup.other.uid  # taken off the exam, so somebody else gets the student
    assert "rev (left)" not in setup.prof.get(f"{setup.exam}/setup").text


def test_a_professors_exams_stay_and_come_back(setup, visitor):
    assert "1 exam" in setup.admin.get(f"/accounts/{setup.prof.uid}/remove").text
    remove(setup.admin, setup.prof, "prof")
    assert RED.format("prof (left)") in setup.rev.get("/").text
    assert len(flags_of(setup.rev, setup.s1)) == 2  # the reviewer carries on
    first = re.search(r"<code>(.+?)</code>", setup.admin.post(f"/accounts/{setup.prof.uid}/restore").text)[1]
    back = visitor()
    back.post("/login", data={"username": "prof", "password": first})
    back.post("/password", data={"old": first, "new": GOOD + "2", "again": GOOD + "2"})
    assert back.get(setup.exam).status_code == 200
    assert "(left)" not in setup.rev.get("/").text


def test_deleting_somebodys_data(setup, pool, visitor):
    with pool.connection() as c:
        c.execute("UPDATE users SET full_name = 'Rita Vale', email = 'rita@example.edu', department = 'Physics' WHERE id = %s", [setup.rev.uid])
        c.execute("INSERT INTO login_failures (username) VALUES ('login:rev')")
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "confirmed")
    assert remove(setup.admin, setup.rev, "rev", "erased").status_code == 303
    everything = str([rows(pool, f"SELECT * FROM {t}") for t in ("users", "login_failures", "log", "devices", "sessions")])
    for x in ("Rita", "rita@", "Physics", "login:rev", "'rev'"):
        assert x not in everything, x
    assert RED.format("Former reviewer 1") in setup.prof.get(setup.exam).text and "(left)" not in setup.prof.get(setup.exam).text
    assert flags_of(setup.prof, setup.s1)[0]["by"] == "Former reviewer 1"
    for action in ("restore", "reset", "enable"):
        assert setup.admin.post(f"/accounts/{setup.rev.uid}/{action}").status_code == 400
    for uid in (f"{setup.rev.uid}", f"{setup.rev.uid}/remove"):
        assert setup.admin.get(f"/accounts/{uid}").status_code == 404
    with pool.connection() as c:  # the username is free again, for somebody new
        accounts.create_user(c, "rev", "reviewer")
    names = re.search(r'data-names="(.*?)"', setup.admin.get("/accounts/new").text)[1].split()
    assert names == ["boss", "prof", "prof2", "rev", "rev2"]  # all that are in use, and nothing about who was deleted
    remove(setup.admin, setup.other, "rev2")
    assert remove(setup.admin, setup.other, "rev2").status_code == 400  # has left already
    assert remove(setup.admin, setup.other, "rev2", "erased").status_code == 303  # asks for it later
    assert user(pool, setup.other.uid)["full_name"] == "Former reviewer 2"
    assert remove(setup.admin, setup.outsider, "prof2", "nonsense").status_code == 400


def test_another_professor_takes_over(setup, pool):
    gone = remove(setup.admin, setup.prof, "prof", "erased")
    assert gone.status_code == 400 and "takes over" in gone.text
    for heir in (setup.rev.uid, setup.prof.uid, "nobody"):
        assert remove(setup.admin, setup.prof, "prof", "left", heir).status_code == 400
    assert setup.prof.get(setup.exam).status_code == 200 and setup.outsider.get(setup.exam).status_code == 404
    assert remove(setup.admin, setup.prof, "prof", "left", setup.outsider.uid).status_code == 303
    text = setup.outsider.get(setup.exam).text
    assert "Ann One" in setup.outsider.get(f"{setup.exam}/students", headers={"Accept": "text/html"}).text and "Created by" in text and RED.format("prof (left)") in text
    assert setup.outsider.post(f"{setup.exam}/name", data={"name": "Networks 2"}).status_code == 303
    assert remove(setup.admin, setup.prof, "prof", "erased").status_code == 303  # no exams are left, so nobody has to take over
    assert RED.format("Former professor 1") in setup.outsider.get(setup.exam).text


def test_folders_that_wait_are_not_left_to_the_next_person(setup, pool):
    with pool.connection() as c:
        c.execute("INSERT INTO folder_professors VALUES ('June', %s)", [setup.outsider.uid])
    assert setup.admin.post(f"/accounts/{setup.outsider.uid}", data={"username": "new.name", "name": "A B", "email": "a@example.edu"}).status_code == 303
    assert rows(pool, "SELECT 1 FROM folder_professors")  # it is the person's, whatever their username is
    assert remove(setup.admin, setup.outsider, "new.name").status_code == 303 and not rows(pool, "SELECT 1 FROM folder_professors")


def test_the_students_of_somebody_who_left_go_to_others(setup, pool):
    its = lambda: {r["id"]: r["reviewer_id"] for r in rows(pool, "SELECT id, reviewer_id FROM students")}  # noqa: E731
    again = lambda client=setup.prof: client.post(f"{setup.exam}/replace", data={"reviewer": setup.rev.uid})  # noqa: E731
    assert again().status_code == 400  # still here
    remove(setup.admin, setup.rev, "rev")
    assert "Share them equally" in setup.prof.get(setup.exam).text
    assert f'href="{setup.exam}">Open the exam</a>' in setup.prof.get("/").text  # the list of exams leads there
    assert again(setup.outsider).status_code == again(setup.other).status_code == 404
    before = its()
    assert again().status_code == 303
    assert its() == {**before, setup.s1: setup.other.uid}  # the professor's own students stay the professor's
    assert "(left)" not in setup.prof.get(setup.exam).text


def test_without_another_reviewer_the_students_stay(setup, pool):
    setup.prof.post(f"{setup.exam}/reviewers", data={"reviewer": [setup.rev.uid]})
    remove(setup.admin, setup.rev, "rev")
    assert "Choose another reviewer" in setup.prof.get(setup.exam).text
    assert setup.prof.post(f"{setup.exam}/replace", data={"reviewer": setup.rev.uid}).status_code == 400
    assert rows(pool, "SELECT reviewer_id FROM students WHERE id = %s", setup.s1) == [{"reviewer_id": setup.rev.uid}]

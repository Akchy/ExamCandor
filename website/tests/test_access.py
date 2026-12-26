"""Who can reach what. The first test covers every address, including ones added later."""

import re

import psycopg
import pytest
from fastapi.routing import APIRoute

from conftest import GOOD, SITE
from examcandor import accounts


def addresses(app):
    for r in app.routes:
        if isinstance(r, APIRoute):
            for method in r.methods:
                yield method, re.sub(r"\{.*?\}", "x", r.path)


def new_exam(professor, name="Networks 1"):
    where = professor.post("/exams", data={"name": name}).headers["location"]
    assert where.endswith("/setup")
    return where.removesuffix("/setup")


def test_every_address_needs_a_login(app, visitor):
    checked, secret = 0, 0
    for method, path in addresses(app):
        if path.startswith("/shared/"):   # instead they need the secret link that a professor made. See test_share.py
            assert method == "GET" and visitor().get(path, params={"t": 1}).status_code == 404
            secret += 1
            continue
        if path in ("/", "/login", "/welcome"):   # "/" is the public first page. See test_front.py
            continue
        res = visitor().request(method, path)
        assert res.status_code == 401 or (res.status_code, res.headers.get("location")) == (303, "/login"), (method, path)
        checked += 1
    assert checked >= 10 and secret == 3  # the page, its pictures and the recordings


def test_nothing_works_before_the_first_password_is_replaced(app, pool, visitor):
    with pool.connection() as c:
        first = accounts.create_user(c, "new.person", "admin")
    client = visitor()
    client.post("/login", data={"username": "new.person", "password": first})
    for method, path in addresses(app):
        if path not in ("/login", "/welcome", "/password", "/logout") and not path.startswith("/shared/"):
            assert client.request(method, path).headers["location"] == "/password"


def test_people_see_only_their_exams(person):
    a, b = person("prof.a", "professor"), person("prof.b", "professor")
    r, other, admin = person("rev.a", "reviewer"), person("rev.b", "reviewer"), person("boss", "admin")
    exam = new_exam(a)
    assert a.post(f"{exam}/reviewers", data={"reviewer": [r.uid]}).status_code == 303
    assert a.get(exam).status_code == r.get(f"{exam}/review").status_code == 200 and r.get(exam).headers["location"] == f"{exam}/review"
    assert "Networks 1" in r.get("/").text
    for client in (b, other, admin):
        assert client.get(exam).status_code == 404
        assert "Networks 1" not in client.get("/", follow_redirects=True).text
    for client in (b, r, other, admin):
        assert client.post(f"{exam}/name", data={"name": "taken"}).status_code == 404
        assert client.post(f"{exam}/reviewers", data={"reviewer": [other.uid]}).status_code == 404
    assert "Networks 1" in a.get(exam).text
    a.post(f"{exam}/reviewers", data={})
    assert r.get(exam).status_code == 404


def test_only_professors_make_exams_and_only_admins_manage_accounts(person):
    prof, rev, admin = person("prof", "professor"), person("rev", "reviewer"), person("boss", "admin")
    for client in (rev, admin):
        assert client.post("/exams", data={"name": "x"}).status_code == 404
    for client in (prof, rev):
        assert client.get("/accounts").status_code == 404
        assert client.post("/accounts", data={"username": "friend", "role": "admin"}).status_code == 404
        for action in ("reset", "disable", "enable"):
            assert client.post(f"/accounts/{admin.uid}/{action}").status_code == 404


def test_a_disabled_account_stops_at_once(person, visitor):
    admin, prof = person("boss", "admin"), person("prof", "professor")
    assert prof.get("/").status_code == 200
    admin.post(f"/accounts/{prof.uid}/disable")
    assert prof.get("/password").headers["location"] == "/login"
    assert visitor().post("/login", data={"username": "prof", "password": GOOD}).status_code == 400
    admin.post(f"/accounts/{prof.uid}/enable")
    assert visitor().post("/login", data={"username": "prof", "password": GOOD}).status_code == 303
    assert "cannot disable your own" in admin.post(f"/accounts/{admin.uid}/disable").text


def test_a_reset_ends_sessions_and_the_new_password_works(person, visitor):
    admin, prof = person("boss", "admin"), person("prof", "professor")
    text = admin.post(f"/accounts/{prof.uid}/reset").text
    assert prof.get("/password").headers["location"] == "/login"
    first = re.search(r"<code>(.+?)</code>", text)[1]
    assert visitor().post("/login", data={"username": "PROF", "password": first}).status_code == 303


def test_wrong_passwords_are_slowed_down(person, pool, visitor):
    person("prof", "professor")
    v = visitor()
    for _ in range(5):
        assert "is wrong" in v.post("/login", data={"username": "prof", "password": "no"}).text
    assert "Too many tries" in v.post("/login", data={"username": "prof", "password": GOOD}).text
    with pool.connection() as c:
        c.execute("UPDATE login_failures SET at = at - interval '61 seconds'")
    assert v.post("/login", data={"username": "prof", "password": GOOD}).status_code == 303
    same = [v2.post("/login", data={"username": u, "password": "no"}).text.replace(u, "") for v2, u in
            ((visitor(), "prof"), (visitor(), "nobody"))]
    assert same[0] == same[1]  # a login does not tell which names exist


def test_sessions_end(person, pool):
    prof = person("prof", "professor")
    cookie = prof.cookies["__Host-examcandor_session"]
    with pool.connection() as c:
        assert cookie not in str(c.execute("SELECT * FROM sessions").fetchall())
        c.execute("UPDATE sessions SET expires_at = now()")
    assert prof.get("/password").headers["location"] == "/login"
    prof = person("prof2", "professor")
    cookie = prof.cookies["__Host-examcandor_session"]
    prof.post("/logout")
    assert prof.get("/password", headers={"Cookie": f"__Host-examcandor_session={cookie}"}).headers["location"] == "/login"


def test_other_websites_cannot_change_anything(person, app):
    prof = person("prof", "professor")
    for headers in ({"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"},
                    {"Sec-Fetch-Site": "", "Origin": "https://evil.test"}, {"Sec-Fetch-Site": ""}):
        assert prof.post("/exams", data={"name": "x"}, headers=headers).status_code == 403
    assert prof.post("/exams", data={"name": "x"}, headers={"Sec-Fetch-Site": "", "Origin": SITE}).status_code == 303
    assert prof.get("/", headers={"Host": "evil.test"}).status_code == 403


def test_text_is_shown_as_text_and_pages_are_not_kept(person):
    prof = person("prof", "professor")
    exam = new_exam(prof, "<script>alert(1)</script>")
    res = prof.get(exam)
    assert "<script>" not in res.text and "&lt;script&gt;" in res.text
    assert res.headers["cache-control"] == "no-store" and "default-src 'none'" in res.headers["content-security-policy"]
    cookie = prof.post("/password", data={"old": GOOD, "new": GOOD + "2", "again": GOOD + "2"}).headers["set-cookie"]
    assert all(x in cookie for x in ("HttpOnly", "Secure", "SameSite=lax"))


def test_rules_and_bad_input(person):
    prof = person("prof", "professor")
    exam = new_exam(prof)
    assert "NOT ALLOWED" in prof.get(f"{exam}/setup").text
    assert prof.post(f"{exam}/rules", data={"rules": "No chat."}).status_code == prof.post(f"{exam}/name", data={"name": "Networks 2"}).status_code == 303
    assert "No chat." in prof.get(f"{exam}/setup").text
    for name in ("", "x" * 101, "a\0b"):
        assert prof.post(f"{exam}/name", data={"name": name}).status_code == 400
    for data in ({}, {"rules": " "}, {"rules": "x" * 20001}, {"rules": "x", "blocked": "no label"}):
        assert prof.post(f"{exam}/rules", data=data).status_code == 400
    assert prof.post(f"{exam}/reviewers", data={"reviewer": [prof.uid]}).status_code == 400
    assert "Networks 2" in prof.get(exam).text and "No chat." in prof.get(f"{exam}/setup").text


def test_the_log_records_and_cannot_be_changed(person, pool):
    new_exam(person("prof", "professor"))
    with pool.connection() as c:
        assert {"account created", "login", "exam created"} <= {r["action"] for r in c.execute("SELECT action FROM log")}
    for sql in ("DELETE FROM log", "UPDATE log SET action = ''", "TRUNCATE log"):
        with pytest.raises(psycopg.errors.RaiseException), pool.connection() as c:
            c.execute(sql)

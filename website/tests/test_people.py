"""The admin's page: people, their details, and the emails with one-time codes. Made-up data."""

import re
import smtplib

import pytest
from fastapi.testclient import TestClient

from conftest import GOOD, SITE
from examcandor import mail
from examcandor.app import create_app
from test_recordings import rows

ZOE = {"name": "  Zoë   Marsh ", "email": "Zoe.Marsh@Example.edu", "username": "zoe.marsh", "department": "Physics", "role": "reviewer"}


class Post:
    """Stands in for the mail server."""
    def __init__(self):
        self.sent, self.broken = [], None

    def send(self, message):
        if self.broken:
            raise self.broken
        self.sent.append(message)

    def code(self):
        return re.search(r"\b[A-Z2-9]{4}-[A-Z2-9]{4}\b", self.sent[-1].get_body(("plain",)).get_content())[0]


@pytest.fixture
def post():
    return Post()


@pytest.fixture
def app(pool, data, post):
    return create_app(pool, [SITE], data, post)


def welcome(client, username, code, new=GOOD, again=None):
    return client.post("/welcome", data={"username": username, "code": code, "new": new, "again": again or new})


def uid_of(pool, username):
    return rows(pool, "SELECT id FROM users WHERE username = %s", username)[0]["id"]


def test_a_new_person_gets_an_email_and_logs_in(person, pool, visitor, post):
    admin = person("boss", "admin")
    res = admin.post("/accounts", data=ZOE)
    assert res.status_code == 303 and "Zoë Marsh was added" in admin.get(res.headers["location"]).text
    m, code = post.sent[0], post.code()
    assert m["To"].addresses[0].addr_spec == "zoe.marsh@example.edu" and "Zoë Marsh" in str(m["To"])
    for part in ("plain", "html"):
        text = m.get_body((part,)).get_content()
        assert all(x in text for x in (code, "zoe.marsh", f"{SITE}/welcome", "boss", "reviewer")), part
    assert code not in res.text and code not in admin.get("/accounts").text and code not in str(rows(pool, "SELECT * FROM users"))
    assert "Invited" in admin.get("/accounts").text
    v = visitor()
    assert welcome(v, "zoe.marsh", code, "short").status_code == 400
    assert welcome(v, "zoe.marsh", code, GOOD, "something else").status_code == 400
    assert welcome(v, "zoe.marsh", "AAAA-AAAA").status_code == 400
    assert welcome(v, " Zoe.Marsh", code.replace("-", " ").lower()).headers["location"] == "/"
    assert v.get("/").status_code == 200 and "Zoë Marsh" in v.get("/").text
    assert welcome(visitor(), "zoe.marsh", code).status_code == 400  # works once
    assert visitor().post("/login", data={"username": "zoe.marsh", "password": GOOD}).status_code == 303
    text = admin.get("/accounts").text
    assert "Invited" not in text and "Today" in text


def test_a_code_ends_after_three_days(person, pool, visitor, post):
    admin = person("boss", "admin")
    admin.post("/accounts", data=ZOE)
    uid, old = uid_of(pool, "zoe.marsh"), post.code()
    left = rows(pool, "SELECT code_expires - now() AS left FROM users WHERE id = %s", uid)[0]["left"]
    assert 2.99 < left.total_seconds() / 86400 <= 3
    with pool.connection() as c:
        c.execute("UPDATE users SET code_expires = now() WHERE id = %s", [uid])
    assert "This code is too old" in welcome(visitor(), "zoe.marsh", old).text
    assert "This code is too old" in visitor().post("/login", data={"username": "zoe.marsh", "password": old}).text
    assert "This code is too old" not in welcome(visitor(), "zoe.marsh", "AAAA-AAAA").text
    assert "Code expired" in admin.get("/accounts").text
    assert admin.post(f"/accounts/{uid}/reset").status_code == 303
    assert post.code() != old
    assert welcome(visitor(), "zoe.marsh", old).status_code == 400
    assert welcome(visitor(), "zoe.marsh", post.code()).status_code == 303


def test_a_password_does_not_work_as_a_code(person, visitor):
    person("prof", "professor")
    assert welcome(visitor(), "prof", GOOD, "Another fine password: 2").status_code == 400
    assert visitor().post("/login", data={"username": "prof", "password": GOOD}).status_code == 303


def test_codes_cannot_be_guessed_quickly(person, visitor, post):
    person("boss", "admin").post("/accounts", data=ZOE)
    v = visitor()
    for _ in range(5):
        assert welcome(v, "zoe.marsh", "AAAA-AAAA").status_code == 400
    assert "Too many tries" in welcome(v, "zoe.marsh", post.code()).text


@pytest.mark.parametrize("problem", [smtplib.SMTPRecipientsRefused({}), ConnectionRefusedError(), TimeoutError()])
def test_the_admin_gets_the_code_if_the_email_fails(person, pool, visitor, post, problem):
    admin, post.broken = person("boss", "admin"), problem
    text = admin.post("/accounts", data=ZOE).text
    assert "could not be sent" in text
    assert welcome(visitor(), "zoe.marsh", re.search(r"<code>(.+?)</code>", text)[1]).status_code == 303


def test_without_a_mail_server_the_admin_gets_the_code(person, pool, data):
    admin = person("boss", "admin")
    other = TestClient(create_app(pool, [SITE], data), base_url=SITE, follow_redirects=False, headers={"Sec-Fetch-Site": "same-origin"})
    other.cookies = admin.cookies
    assert re.search(r"<code>[A-Z2-9]{4}-[A-Z2-9]{4}</code>", other.post("/accounts", data=ZOE).text)


@pytest.mark.parametrize("change, says", [
    ({"name": " "}, "full name"), ({"name": "x" * 101}, "full name"), ({"email": "zoe"}, "email"), ({"email": "a@b.edu, c@d.edu"}, "email"),
    ({"email": "a@b.edu\nBcc: c@d.edu"}, "email"), ({"email": "BOSS2@example.edu"}, "not available"), ({"username": "boss2"}, "not available"),
    ({"username": "Zoë"}, "username needs"), ({"role": "owner"}, "role"), ({"department": "x" * 101}, "department")])
def test_wrong_details_are_refused_and_what_was_typed_stays(person, pool, post, change, says):
    admin = person("boss", "admin")
    admin.post("/accounts", data={**ZOE, "name": "Second Boss", "email": "boss2@example.edu", "username": "boss2"})
    post.sent.clear()
    res = admin.post("/accounts", data={**ZOE, **change})
    assert res.status_code == 400 and says in res.text and "<dialog" in res.text
    assert 'value="Physics"' in res.text or "department" in change
    assert not post.sent and len(rows(pool, "SELECT 1 FROM users")) == 2


def test_details_can_be_changed(person, pool, visitor, post):
    admin = person("boss", "admin")
    admin.post("/accounts", data=ZOE)
    uid = uid_of(pool, "zoe.marsh")
    text = admin.get(f"/accounts/{uid}").text
    assert all(x in text for x in ("Zoë Marsh", "zoe.marsh@example.edu", "zoe.marsh", "Physics", "Reviewer", "boss", "<dialog"))
    new = {"name": "Zoë Lund", "email": "zoe.lund@example.edu", "username": "zoe.lund", "department": ""}
    assert admin.post(f"/accounts/{uid}", data=new).status_code == 303
    r = rows(pool, "SELECT full_name, email, username, department, role FROM users WHERE id = %s", uid)[0]
    assert r == {"full_name": "Zoë Lund", "email": "zoe.lund@example.edu", "username": "zoe.lund", "department": "", "role": "reviewer"}
    bad = admin.post(f"/accounts/{uid}", data={**new, "username": "boss"})
    assert bad.status_code == 400 and "not available" in bad.text and "zoe.lund@example.edu" in bad.text
    assert welcome(visitor(), "zoe.lund", post.code()).status_code == 303
    assert admin.post("/accounts/nobody", data=new).status_code == admin.get("/accounts/nobody").status_code == 404


def test_only_admins_see_people(person, pool):
    admin, prof, rev = person("boss", "admin"), person("prof", "professor"), person("rev", "reviewer")
    for client in (prof, rev):
        for path in ("/accounts", "/accounts/new", f"/accounts/{admin.uid}", "/accounts?former=1"):
            assert client.get(path).status_code == 404
        assert client.post(f"/accounts/{rev.uid}", data={"name": "x", "email": "x@example.edu", "username": "xyz"}).status_code == 404


def test_somebody_who_comes_back_gets_a_code(person, pool, visitor, post):
    admin = person("boss", "admin")
    admin.post("/accounts", data=ZOE)
    uid = uid_of(pool, "zoe.marsh")
    admin.post(f"/accounts/{uid}/remove", data={"username": "zoe.marsh", "why": "left"})
    assert welcome(visitor(), "zoe.marsh", post.code()).status_code == 400
    assert admin.post(f"/accounts/{uid}", data=ZOE).status_code == 400  # restore first
    assert admin.post(f"/accounts/{uid}/restore").status_code == 303 and len(post.sent) == 2
    assert welcome(visitor(), "zoe.marsh", post.code()).status_code == 303


def test_names_are_shown_as_text(person, post):
    admin = person("boss", "admin")
    admin.post("/accounts", data={**ZOE, "name": "<b>Zoë</b>"})
    assert "<b>Zoë</b>" not in admin.get("/accounts").text and "<b>Zoë</b>" not in post.sent[0].get_body(("html",)).get_content()


def test_the_mail_settings(monkeypatch):
    assert mail.from_env({}) is None and mail.from_env({"SMTP_HOST": ""}) is None
    m = mail.from_env({"SMTP_HOST": "mail.example.edu", "SMTP_FROM": "exams@example.edu"})
    assert (m.port, m.security, m.sender) == (587, "starttls", "exams@example.edu") and "secret" not in repr(mail.from_env(
        {"SMTP_HOST": "h", "SMTP_FROM": "exams@example.edu", "SMTP_USER": "u", "SMTP_PASSWORD": "secret"}))
    for wrong in ({"SMTP_FROM": ""}, {"SMTP_SECURITY": "maybe"}, {"SMTP_PORT": "x"},
                  {"SMTP_SECURITY": "none", "SMTP_USER": "u", "SMTP_PASSWORD": "p"}):  # never a password without encryption
        with pytest.raises(SystemExit):
            mail.from_env({"SMTP_HOST": "h", "SMTP_FROM": "exams@example.edu", **wrong})


def test_the_welcome_page_works_before_a_login(visitor):
    text = visitor().get("/welcome").text
    for path in re.findall(r'(?:src|href)="(/static/.+?)"', text):
        assert visitor().get(path).status_code == 200, path
    assert "/static/welcome.js" in text and "/static/password.js" in text and visitor().get("/static/accounts.js").status_code == 303
    pattern = re.search(r'pattern="(.+?)"', text)[1]
    for code in ("K7QF-2MXD", "k7qf2mxd", "K7QF 2MXD"):  # without the script, too
        assert re.fullmatch(pattern, code)
    for wrong in ("K7QF-2MX", "K7QF-2MXDA", "K7QF-2MX0", "K7Q-F2MXD"):
        assert not re.fullmatch(pattern, wrong)


def test_every_password_field_has_an_eye_and_new_ones_the_rules(person, visitor):
    for client, path, fields, rules in ((visitor(), "/login", 1, 0), (visitor(), "/welcome", 2, 1), (person("prof", "professor"), "/password", 3, 1)):
        text = client.get(path).text
        assert text.count('type="password"') == text.count("data-eye=") == fields, path
        assert text.count('id="rules"') == rules and ("At least 12 characters" in text) == bool(rules), path
        assert "/static/password.js" in text
    assert "Your current password" not in visitor().get("/login").text


def test_browsers_can_save_the_username_with_the_password(person, visitor):
    for client, path in ((visitor(), "/login"), (visitor(), "/welcome"), (person("prof", "professor"), "/password")):
        form = re.search(r'<form method="post" action="%s".+?</form>' % path, client.get(path).text, re.S)[0]
        fill = re.findall(r'<input[^>]*?autocomplete="(.+?)"', form)
        assert fill[0] == "username" and fill[-1] == ("current-password" if path == "/login" else "new-password"), path
    assert 'name="username" value="prof"' in form


def test_roles_are_offered_in_this_order(person):
    text = person("boss", "admin").get("/accounts/new").text
    assert re.findall(r'name="role" value="(\w+)"( checked)?', text) == [("reviewer", " checked"), ("professor", ""), ("admin", "")]

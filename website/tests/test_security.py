"""Attacks that were tried on 16 December 2026, and the rule that every address checks whose exam it is."""

import asyncio
import json
import re
from urllib.parse import urlencode

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from conftest import GOOD, SITE
from examcandor import accounts, method, pictures, recordings, review, upload
from test_method import video  # noqa: F401
from test_recordings import at_once, rows  # noqa: F401
from test_review import answer, flags_of, mark, setup  # noqa: F401

# What each address that names an exam, student or video needs, so that only the access check can refuse it.
FORMS = {
    "/exams/{exam_id}/allowed": {}, "/exams/{exam_id}/rules": {"data": {"rules": "x"}}, "/exams/{exam_id}/every": {"data": {"every": 10}}, "/students/{student_id}/decision": {"data": {"decision": "no_action"}},
    "/exams/{exam_id}/name": {"data": {"name": "x"}},
    "/exams/{exam_id}/share": {"data": {"days": "7"}}, "/exams/{exam_id}/share/stop": {},
    "/exams/{exam_id}/reviewers": {}, "/exams/{exam_id}/students": {}, "/exams/{exam_id}/replace": {"data": {"reviewer": "x"}},
    "/exams/{exam_id}/finish": {}, "/exams/{exam_id}/recordings": {"data": {"folder": "x"}},
    "/exams/{exam_id}/delete": {"data": {"name": "Networks 1"}}, "/exams/{exam_id}/undo": {}, "/exams/{exam_id}/check": {"data": {"what": "start"}},
    "/exams/{exam_id}/upload": {"json": {"videos": [{"path": "a/b.mp4", "bytes": 1}]}}, "/exams/{exam_id}/upload/end": {},
    "/exams/{exam_id}/upload/cancel": {}, "/videos/{video_id}/part": {"params": {"at": 0}, "content": b"x"},
    "/videos/{video_id}/picture": {"params": {"t": 10}}, "/students/{student_id}/answers": {"json": {"items": []}},
    "/students/{student_id}/separate": {"json": {"app": "email", "stamp": "", "pictures": [], "name": "x"}}, "/students/{student_id}/putback": {"json": {"app": "email", "stamp": ""}},
    "/students/{student_id}/marks": {"json": {"video": 2, "t": 100, "severity": "violation", "note": "x"}},
    "/students/{student_id}/marks/{mark_id}/remove": {},
}


def test_every_address_refuses_people_from_other_exams(app, setup, pool):
    """A new address that forgets the check fails here."""
    mid = mark(setup.prof, setup.s1).json()["marks"][0]["id"]
    ids = {"exam_id": setup.exam.split("/")[-1], "student_id": setup.s1, "video_id": setup.v1, "mark_id": mid}
    before, tried = rows(pool, "SELECT * FROM exams"), 0
    for r in app.routes:
        if not isinstance(r, APIRoute) or not re.search(r"\{(exam|student|video)_id\}", r.path):
            continue
        for verb in r.methods:
            assert verb == "GET" or r.path in FORMS, f"add {r.path} to FORMS"
            form = FORMS.get(r.path, {}) if verb != "GET" or r.path in ("/videos/{video_id}/picture",) else {}
            people = [setup.outsider, setup.admin]
            if "student" in r.path.split("/")[1] or "video" in r.path.split("/")[1]:
                people.append(setup.other)  # on this exam, but with other students
            if verb != "GET" and r.path.startswith("/exams/"):
                people.append(setup.rev)  # may look, not change
            for person in people:
                res = person.request(verb, r.path.format(**ids), **form)
                assert res.status_code == 404, (verb, r.path)
                tried += 1
    assert tried > 60 and rows(pool, "SELECT * FROM exams") == before and rows(pool, "SELECT 1 FROM marks")


def test_large_requests_are_refused_before_they_are_read(visitor, setup):
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    assert visitor().post("/login", content=b"username=" + b"a" * 10_000, headers=form).status_code == 413
    assert visitor().post("/login", content=(b for b in [b"username=a"]), headers=form).status_code == 413  # no length given
    assert setup.prof.post(f"{setup.exam}/name", content=b"name=" + b"a" * 1_000_001, headers=form).status_code == 413
    assert setup.prof.put(f"/videos/{setup.v1}/part?at=0", content=b"a" * (16 * 2**20 + 1)).status_code == 413


def test_strangers_cannot_lock_somebody_out(person, visitor):
    prof = person("prof", "professor")
    prof.post("/logout")
    stranger = visitor()
    for _ in range(6):
        res = stranger.post("/login", data={"username": "prof", "password": "guess"})
    assert "Too many tries" in res.text
    assert "Too many tries" in visitor().post("/login", data={"username": "prof", "password": GOOD}).text
    assert prof.post("/login", data={"username": "prof", "password": GOOD}).status_code == 303  # a browser that is known
    prof.post("/logout")
    for _ in range(6):  # it has its own limit
        res = prof.post("/login", data={"username": "prof", "password": "guess"})
    assert "Too many tries" in res.text
    other = person("prof2", "professor")  # a known browser of one person is a stranger to another
    other.post("/logout")
    assert "Too many tries" in other.post("/login", data={"username": "prof", "password": GOOD}).text


def from_address(app, address):
    return TestClient(app, base_url=SITE, follow_redirects=False, headers={"Sec-Fetch-Site": "same-origin"}, client=(address, 50000))


def test_a_stranger_elsewhere_does_not_block_a_code_or_a_new_browser(app, person, pool):
    admin, prof = person("boss", "admin"), person("prof", "professor")
    guess = lambda name: [from_address(app, "198.51.100.7").post("/login", data={"username": name, "password": "guess"}) for _ in range(6)][-1].text  # noqa: E731
    code = lambda res: re.search(r"<code>(.+?)</code>", res.text)[1]  # noqa: E731
    use = lambda at, its: from_address(app, at).post("/welcome", data={"username": "zoe.marsh", "code": its, "new": GOOD, "again": GOOD})  # noqa: E731
    assert "Too many tries" in guess("prof")
    assert from_address(app, "203.0.113.9").post("/login", data={"username": "prof", "password": GOOD}).status_code == 303
    first = code(admin.post("/accounts", data={"username": "zoe.marsh", "role": "reviewer", "name": "Zoe Marsh", "email": "zoe@example.edu"}))
    assert "Too many tries" in guess("zoe.marsh") and "Too many tries" in use("198.51.100.7", first).text
    uid = rows(pool, "SELECT id FROM users WHERE username = 'zoe.marsh'")[0]["id"]
    second = code(admin.post(f"/accounts/{uid}/reset"))
    assert use("198.51.100.7", second).status_code == 303  # a new code works at once, also at the stranger's address
    assert "Too many tries" in guess("zoe.marsh") and code(admin.post(f"/accounts/{uid}/reset"))
    guess("zoe.marsh")
    assert use("203.0.113.9", code(admin.post(f"/accounts/{uid}/reset"))).status_code == 303
    guess("zoe.marsh")
    assert rows(pool, "SELECT 1 FROM login_failures WHERE username LIKE '%%zoe.marsh%%'")
    admin.post(f"/accounts/{uid}/remove", data={"username": "zoe.marsh", "why": "erased"})
    assert not rows(pool, "SELECT 1 FROM login_failures WHERE username LIKE '%%zoe.marsh%%'")  # it would keep who they were


def test_guesses_from_many_addresses_are_limited_together(person, pool, monkeypatch):
    person("prof", "professor")
    monkeypatch.setattr(accounts, "EVERY_TRIES", 8)
    said = []
    for n in range(12):
        with pytest.raises(accounts.Problem) as e:
            accounts.log_in(pool, "prof", "guess", source=f"198.51.100.{n}")
        said.append(str(e.value))
    assert [s.startswith("Too many tries") for s in said] == [False] * 8 + [True] * 4
    with pytest.raises(accounts.Problem, match="Too many tries"):  # nobody learns which password is right
        accounts.log_in(pool, "prof", GOOD, source="203.0.113.9")


def held_back(app, client, method, path, body, kind, meanwhile):
    """Send a request without its last byte, let something happen, and then send the end. Returns (status, text)."""
    parts, got = [(body[:-1], True), (body[-1:], False)], []

    async def receive():
        if not parts:
            await asyncio.sleep(3600)
        if len(parts) == 1:
            await asyncio.to_thread(meanwhile)
        now, more = parts.pop(0)
        return {"type": "http.request", "body": now, "more_body": more}

    async def send(message):
        got.append(message)
    path, _, query = path.partition("?")
    head = {"host": SITE.split("//")[1], "sec-fetch-site": "same-origin", "content-type": kind, "content-length": str(len(body)), "accept": "text/html",
            "cookie": "; ".join(f"{k}={v}" for k, v in client.cookies.items())}
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "https", "path": path, "raw_path": path.encode(),
             "query_string": query.encode(), "root_path": "", "headers": [(k.encode(), v.encode()) for k, v in head.items()], "client": ("testclient", 1), "server": ("exams.test", 443)}
    asyncio.run(app(scope, receive, send))
    return got[0]["status"], b"".join(m.get("body", b"") for m in got).decode()


def test_a_request_that_was_held_back_ends_with_the_access(app, setup, person, pool):
    form, old = "application/x-www-form-urlencoded", person("old.admin", "admin")
    new = urlencode({"username": "second.door", "role": "admin", "name": "Second Door", "email": "second@example.edu"}).encode()
    status, _ = held_back(app, old, "POST", "/accounts", new.replace(b"second", b"first"), form, lambda: None)
    assert status == 200 and rows(pool, "SELECT 1 FROM users WHERE username = 'first.door'")  # one that is only slow still works
    remove = lambda: setup.admin.post(f"/accounts/{old.uid}/remove", data={"username": "old.admin", "why": "left"})  # noqa: E731
    status, text = held_back(app, old, "POST", "/accounts", new, form, remove)
    assert status == 401 and "<code>" not in text and not rows(pool, "SELECT 1 FROM users WHERE username = 'second.door'")
    assert rows(pool, "SELECT removed_at FROM users WHERE id = %s", old.uid)[0]["removed_at"]

    f = flags_of(setup.rev, setup.s1)[0]
    body = json.dumps({"items": [{"app": f["app"], "answers": {f["pictures"][0]["id"]: "dismissed"}, "note": "", "stamp": f["stamp"]}]}).encode()
    status, text = held_back(app, setup.rev, "POST", f"/students/{setup.s1}/answers", body, "application/json", lambda: setup.rev.post("/logout"))
    assert status == 401 and "flags" not in text and not rows(pool, "SELECT 1 FROM answers")


def test_requests_that_read_the_body_themselves_check_again(app, setup, pool, data):
    off = lambda p: lambda: setup.admin.post(f"/accounts/{p.uid}/disable")  # noqa: E731
    before = rows(pool, "SELECT choices FROM exams")
    assert held_back(app, setup.prof, "POST", f"{setup.exam}/allowed", b"ai=allowed&chat=allowed&email=allowed&docs=allowed&word=allowed&own=x", "application/x-www-form-urlencoded", off(setup.prof))[0] == 401
    assert rows(pool, "SELECT choices FROM exams") == before
    exam = setup.outsider.post("/exams", data={"name": "Networks 2"}).headers["location"].removesuffix("/setup")
    vid = setup.outsider.post(f"{exam}/upload", json={"videos": [{"path": "Exam/Ann One/a.mp4", "bytes": 10}]}).json()[0]["id"]
    assert held_back(app, setup.outsider, "PUT", f"/videos/{vid}/part?at=0", b"b" * 10, "application/octet-stream", off(setup.outsider))[0] == 401
    assert not [p for p in (data / exam[1:]).rglob("*") if p.is_file() and p.stat().st_size]


def test_the_old_password_cannot_be_guessed_in_a_stolen_session(person):
    prof, new = person("prof", "professor"), "Another long password: 3"
    for _ in range(6):
        res = prof.post("/password", data={"old": "guess", "new": new, "again": new})
    assert "Too many tries" in res.text
    for weak, says in (("Short: 1234", "at least 12"), ("no capital: 1", "capital"), ("NO SMALL: 123", "capital"), ("No number: here", "number"),
                       ("NoSymbolHere12", "symbol"), ("My Prof password 1", "username"), ("Aa1!Aa1!Aa1!", "different"), (GOOD, "old"),
                       ("Too long: 1" + "x" * 200, "200")):
        res = prof.post("/password", data={"old": GOOD, "new": weak, "again": weak})
        assert res.status_code == 400 and says in re.search(r'role="alert">(.+?)<', res.text)[1], weak


def test_odd_characters_and_errors_keep_the_protection(setup, monkeypatch, capsys):
    f = flags_of(setup.rev, setup.s1)[0]
    head = {"Content-Type": "application/json", "Accept": "application/json"}
    body = '{"items":[{"app":"email","answers":{"%s":"confirmed"},"note":"\\ud800","stamp":"%s"}]}' % (f["pictures"][0]["id"], f["stamp"])
    res = setup.rev.post(f"/students/{setup.s1}/answers", content=body, headers=head)
    assert res.status_code == 400 and "content-security-policy" in res.headers

    secret = " ".join(["Ann", "One"])

    def breaks(*a):
        raise RuntimeError(secret)
    monkeypatch.setattr(recordings, "students", breaks)
    res = setup.prof.get(setup.exam)
    assert res.status_code == 500 and "content-security-policy" in res.headers and secret not in res.text
    printed = capsys.readouterr()
    assert "RuntimeError" in printed.out and secret not in printed.out + printed.err
    assert "strict-transport-security" in res.headers and SITE.startswith("https")


@pytest.mark.parametrize("ext", [".mp4", ".mkv", ".avi"])
def test_text_dressed_up_as_a_video_is_not_opened(tmp_path, ext):
    for text in ("ffconcat version 1.0\nfile 'other.mp4'\n", "#EXTM3U\nother.mp4\n", ""):
        f = tmp_path / f"a{ext}"
        f.write_text(text)
        assert not pictures.make(f, 1, tmp_path / "p" / "a.jpg")
        with pytest.raises(method.BadVideo):
            method.Method().check(f, tmp_path / "w", "r", "", 5, lambda: False, 1)


def test_the_model_must_run_under_this_account(monkeypatch):
    import http.server
    import threading
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{s.server_address[1]}"
    assert method.ours(url)
    monkeypatch.setattr(method.os, "getuid", lambda: 1)
    assert not method.ours(url) and not method.ours("http://127.0.0.1:9")
    s.shutdown()


def test_opening_a_student_is_logged(setup, pool):
    for _ in range(3):
        flags_of(setup.rev, setup.s1)
    assert len(rows(pool, "SELECT 1 FROM log WHERE action = 'student opened' AND user_id = %s", setup.rev.uid)) == 1


# Found by the audit of 16 December 2026 with Cloudflare's security-audit skill

def test_a_made_up_login_name_cannot_block_a_password_change(person, visitor):
    prof, stranger, new = person("prof", "professor"), visitor(), "Another fine password: 2"
    for name in (f"change:{prof.uid}", "prof change", "known:x", "from:testclient"):
        for _ in range(7):
            assert "is wrong" in stranger.post("/login", data={"username": name, "password": "x"}).text
    assert prof.post("/password", data={"old": GOOD, "new": new, "again": new}).status_code == 303


def test_a_new_password_forgets_known_browsers(person, visitor, pool):
    prof, admin, new = person("prof", "professor"), person("boss", "admin"), "Another fine password: 2"
    old_browser = visitor()
    old_browser.post("/login", data={"username": "prof", "password": GOOD})
    assert len(rows(pool, "SELECT 1 FROM devices WHERE user_id = %s", prof.uid)) == 2
    prof.post("/password", data={"old": GOOD, "new": new, "again": new})
    assert len(rows(pool, "SELECT 1 FROM devices WHERE user_id = %s", prof.uid)) == 1
    admin.post(f"/accounts/{prof.uid}/reset")
    assert not rows(pool, "SELECT 1 FROM devices WHERE user_id = %s", prof.uid)


@pytest.mark.parametrize("what", ["login", "change"])
def test_a_reset_wins_over_a_login_or_change_in_progress(person, pool, monkeypatch, what):
    prof, admin = person("prof", "professor"), person("boss", "admin")
    real, new = accounts._matches, "Another fine password: 2"

    def slow(stored, password):  # the admin resets the password while it is being checked
        right = real(stored, password)
        monkeypatch.setattr(accounts, "_matches", real)
        admin.post(f"/accounts/{prof.uid}/reset")
        return right
    monkeypatch.setattr(accounts, "_matches", slow)
    res = prof.post("/login", data={"username": "prof", "password": GOOD}) if what == "login" else \
        prof.post("/password", data={"old": GOOD, "new": new, "again": new})
    assert res.status_code == 400 and not rows(pool, "SELECT 1 FROM sessions WHERE user_id = %s", prof.uid)
    assert rows(pool, "SELECT must_change FROM users WHERE id = %s", prof.uid)[0]["must_change"]


def test_one_address_cannot_try_for_ever_or_take_every_place(person, visitor, monkeypatch):
    prof = person("prof", "professor")
    monkeypatch.setattr(accounts, "SOURCE_TRIES", 3)
    for n in range(3):
        visitor().post("/login", data={"username": f"nobody{n}", "password": "x"})
    assert "your network" in visitor().post("/login", data={"username": "prof", "password": GOOD}).text
    assert prof.post("/login", data={"username": "prof", "password": GOOD}).status_code == 303  # a known browser
    with accounts._checking("a", 2, False), accounts._checking("a", 2, False):
        with pytest.raises(accounts.Problem), accounts._checking("a", 2, False):
            pass
        with accounts._checking("b", 2, False), accounts._checking("user:prof", 1, True):
            with pytest.raises(accounts.Problem), accounts._checking("user:prof", 1, True):
                pass
    assert not accounts._now


def test_a_try_that_finds_no_place_is_not_a_wrong_password(person, pool):
    prof = person("prof", "professor")
    with accounts._checking("user:prof", 1, True):
        for _ in range(8):
            assert "Many people" in prof.post("/login", data={"username": "prof", "password": GOOD}).text
    assert not rows(pool, "SELECT 1 FROM login_failures")
    assert prof.post("/login", data={"username": "prof", "password": GOOD}).status_code == 303


def test_the_path_is_read_once(visitor, setup):
    for path in ("/static/style.css%3F/%2e%2e/review.js", "/login%3F/../accounts", "/static/boot.js%23/%2e%2e/review.js"):
        assert visitor().get(path).status_code == 303
    res = setup.rev.post("/students/part%3F/answers", content=b" " * 1_000_001)
    assert res.status_code == 413 and setup.rev.post("/students/x/part", content=b" " * 1_000_001).status_code == 413


def test_every_request_to_the_model_checks_who_listens_and_sends_the_key(monkeypatch):
    import http.server
    import threading
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            seen.append(self.headers.get("Authorization"))
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"choices":[{"message":{"content":"ok"}}]}')
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("MODEL_KEY", "secret")
    client = method.engine.client(f"http://127.0.0.1:{s.server_address[1]}", 5)
    ask = {"model": "m", "messages": [], "format": {}, "options": {"num_predict": 1}}
    assert client.chat(**ask)["message"]["content"] == "ok" and seen == ["Bearer secret"]
    monkeypatch.setattr(method, "ours", lambda host: False)
    with pytest.raises(method.httpx.ConnectError):
        client.chat(**ask)
    assert len(seen) == 1
    s.shutdown()


def test_a_video_that_claims_to_be_too_long_is_refused(video, tmp_path, monkeypatch):
    monkeypatch.setattr(method, "LONGEST", 10)  # it lasts 20 seconds
    with pytest.raises(method.BadVideo):
        method.Method().check(video, tmp_path / "w", "r", "", 5, lambda: False, 1)
    assert not (tmp_path / "w").exists()


def test_text_that_names_a_video_part_is_still_text(tmp_path):
    for text in ("<!--free--><MPD></MPD>", "#---free\nffconcat version 1.0\n", "#EXTfree\n#EXTM3U\n", "abcdftypisom"):
        (tmp_path / "a.mp4").write_text(text)
        assert not recordings.is_video(tmp_path / "a.mp4")


def test_formulas_are_made_safe_wherever_a_cell_can_begin():
    for text in ("=1", " =1", "a;=1", "a; \n=1", "a\n=1;+2", "\t@x", "a;b;-1", 'a;"=1+1;', '"=1', "'=1"):
        out = review._plain(text)
        assert ";" not in out and "\n" not in out and out.lstrip("\"' ")[:1] not in tuple("=+-@") or out.startswith("'"), text
    assert review._plain("a - b = c, fine") == "a - b = c, fine" and review._plain(5) == 5


def test_uploads_cannot_reserve_space_for_ever_or_fill_the_disk(person, data, monkeypatch):
    from test_access import new_exam
    from test_upload import begin, put
    prof, other = person("prof", "professor"), person("prof2", "professor")
    monkeypatch.setattr(upload, "MIN_FREE", 0)
    monkeypatch.setattr(upload, "LEAST_FREE", 0)
    monkeypatch.setattr(upload.shutil, "disk_usage", lambda p: type("U", (), {"free": 60}))
    one, two = new_exam(prof), new_exam(other)
    vid = begin(prof, one).json()[0]["id"]
    assert "not enough space" in begin(other, two).text
    monkeypatch.setattr(upload, "QUIET", -1)
    assert begin(other, two).status_code == 200
    monkeypatch.setattr(upload.shutil, "disk_usage", lambda p: type("U", (), {"free": 30}))
    assert "rest of these recordings" in begin(prof, one).text  # it was quiet, and its 36 bytes no longer fit
    monkeypatch.setattr(upload, "LEAST_FREE", 100)
    assert "almost full" in put(prof, vid, 0, b"b").text

"""The admin's log. Made-up data."""

import ast
import re
import sys
import tracemalloc
from datetime import datetime, timedelta, timezone

from examcandor import __main__ as main
from examcandor import db, logbook, recordings
from examcandor.pretend import Pretend
from examcandor.worker import Worker
from test_recordings import add, at_once, copy_in, rows  # noqa: F401
from test_review import answer, flags_of, mark, moment, setup  # noqa: F401


def said(admin, **filters):
    """[(who, what, exam)], the newest first"""
    text = admin.get("/log", params=filters).text
    plain = lambda x: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x)).strip()  # noqa: E731
    out = []
    for e in text.split('<div class="entry">')[1:]:
        who, what, exam = re.match(r'.*?</time><div>(.*?)</div>\s*<div>(.*?)</div><div>(.*?)</div></div>', e, re.S).groups()
        out.append((plain(re.search(r"<b>(.*?)</b>", who)[1]), plain(what), plain(exam)))
    return out


def test_every_action_has_words():
    """A new action without words fails here."""
    used = set()
    for p in db.SQL.parent.glob("*.py"):
        for x in ast.walk(ast.parse(p.read_text())):
            which = {"log": 2, "looked": 3}.get(getattr(x.func, "id", getattr(x.func, "attr", ""))) if isinstance(x, ast.Call) else None
            if which and len(x.args) > which:
                used |= {n.value.split(":")[0] for n in ast.walk(x.args[which]) if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.strip(", ")}
    used -= {"start", "stop", "again", "left", "not decided", " deleted"}  # parts of the code around them
    assert len(used) > 35 and used <= set(logbook.WORDS), used - set(logbook.WORDS)
    assert {k for k, _ in logbook.WORDS.values()} == set(logbook.KINDS)


def test_only_admins_see_it_and_it_names_no_student_and_no_outcome(setup):
    for p in (setup.prof, setup.rev):
        assert p.get("/log").status_code == 404
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "confirmed", "a note about Ann")
    setup.prof.post(f"/students/{setup.s1}/decision", data={"decision": "violation", "note": "secret"})
    mark(setup.prof, setup.s1)
    text = setup.admin.get("/log").text.split('<div class="stack" id="log">')[1]
    for x in ("Ann One", "Bob Two", "secret", "a note", "confirmed", "iolation", "mail", "emini", setup.s1):
        assert x not in text, x
    got = said(setup.admin)
    assert ("rev", "Answered 1 flag of student 1", "Networks 1") in got and ("prof", "Decided about student 1", "Networks 1") in got
    assert ("prof", "Marked something in a video of student 1", "Networks 1") in got and ("boss", "Added rev as a reviewer", "") not in got
    assert ("prof", "Added rev as a reviewer", "Networks 1") in got and ("The website", "Added rev as a reviewer", "") in got
    assert ("prof", "Chose the folder “December”: 3 students, 6 videos", "Networks 1") in got and ("prof", "Made the exam", "Networks 1") in got


def test_the_developer_can_read_everything(setup, pool, data, monkeypatch, capsys, person):
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "confirmed")
    setup.prof.post(f"/students/{setup.s1}/decision", data={"decision": "violation", "note": "x"})
    setup.prof.get(f"/videos/{setup.v2}")
    mark(setup.prof, setup.s1)
    setup.prof.post(f"{setup.exam}/name", data={"name": "Net\x1b[2Jworks"})
    monkeypatch.setattr(sys, "argv", ["examcandor", "log"])
    monkeypatch.setattr(main.db, "connect", lambda url: pool)
    monkeypatch.setattr(main.localdb, "start", lambda folder: "")
    monkeypatch.setattr(pool, "close", lambda: None)
    main.main()
    out = capsys.readouterr().out
    n = len(out.splitlines())
    assert n == rows(pool, "SELECT count(*) AS n FROM log")[0]["n"] and "\x1b" not in out
    for x in ("rev (rev, reviewer) | flag answered: 1 confirmed", "prof (prof, professor) | decision", "student 1 “Ann One” video 2", "| missed moment marked", "account created"):
        assert x in out, x
    assert "violation" in next(line for line in out.splitlines() if "| decision" in line)
    monkeypatch.undo()


def test_the_same_thing_again_and_again_is_one_line(setup, pool):
    for f in flags_of(setup.prof, setup.s1):
        answer(setup.prof, setup.s1, f, "dismissed")
    answer(setup.prof, setup.s2, flags_of(setup.prof, setup.s2)[0], "dismissed")
    for v in (setup.v1, setup.v2):
        setup.prof.get(f"/videos/{v}")
    got = said(setup.admin, who=setup.prof.uid)
    assert got[0][1] == "Opened 2 students and watched 2 videos " + got[0][1].split("videos ", 1)[1]
    assert re.search(r"\d\d:\d\d Student 1, videos 1, 2", got[0][1]) and re.search(r"Answered 3 flags \d\d:\d\d Student 2: 1 flag \d\d:\d\d Student 1: 2 flags$", got[1][1])
    with pool.connection() as c:  # two hours later is another time
        db.log(c, setup.prof.uid, "flag answered: 1 dismissed", setup.exam.split("/")[-1], f"{setup.s2} email", at=datetime.now().astimezone() + timedelta(hours=2), student=2)
    assert [e[1] for e in said(setup.admin, who=setup.prof.uid, to="") if e[1].startswith("Answered")][0] == "Answered 1 flag of student 2"


def test_answers_that_ask_for_nothing_fill_no_log(setup, pool):
    f = flags_of(setup.rev, setup.s1)[0]
    item = {"app": f["app"], "answers": {}, "note": f["note"], "stamp": f["stamp"]}
    send = lambda *items: setup.rev.post(f"/students/{setup.s1}/answers", json={"items": items})  # noqa: E731
    lines = lambda: len(rows(pool, "SELECT 1 FROM log WHERE action LIKE 'flag answered%%'"))  # noqa: E731
    assert send(*[item] * 40).status_code == 400 and send(item).status_code == 200 and not lines()
    twice = {**item, "answers": {f["pictures"][0]["id"]: "confirmed"}}
    assert send(twice, twice).status_code == 400 and not rows(pool, "SELECT 1 FROM answers")
    assert send({**item, "note": "x"}).json()["changed"] == 0 and lines() == 1


def test_a_page_keeps_no_entries_and_reads_only_so_many(setup, pool, monkeypatch):
    def more(n):
        with pool.connection() as c:
            for _ in range(n):
                db.log(c, setup.rev.uid, "flag answered: only a note", setup.exam.split("/")[-1], f"{setup.s1} email", student=1)

    def page(before=""):
        with pool.connection() as c:
            tracemalloc.start()
            got = logbook.read(c, logbook.asked({"who": setup.rev.uid, "kind": "review", "before": before}))
            size = tracemalloc.get_traced_memory()[0]
            tracemalloc.stop()
        return got, size
    more(100)
    small = page()[1]
    more(1900)
    got, size = page()
    assert [e["text"] for e in got["entries"]] == ["Answered 1 flag of student 1"] and size < small + 50_000
    monkeypatch.setattr(logbook, "MOST", 1000)
    pages = [page()[0]]
    while pages[-1]["next"]:
        pages.append(page(pages[-1]["next"])[0])
    assert 2 <= len(pages) <= 3 and all(len(p["entries"]) <= 1 for p in pages)


def test_filters_and_search_work_together(setup, pool):
    admin, eid = setup.admin, setup.exam.split("/")[-1]
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "confirmed")
    assert {e[0] for e in said(admin, who=setup.rev.uid)} == {"rev"} and {e[2] for e in said(admin, exam=eid)} == {"Networks 1"}
    assert [e[1] for e in said(admin, who=setup.rev.uid, kind="review")] == ["Answered 1 flag of student 1", "Opened student 1"]
    assert [e[1] for e in said(admin, who=setup.rev.uid, kind="review", q="ANSWERED networks")] == ["Answered 1 flag of student 1"]
    assert said(admin, q="student 1", who=setup.rev.uid) and not said(admin, q="student 11") and not said(admin, q="nothing like this")
    old = (datetime.now() - timedelta(days=30)).date()
    with pool.connection() as c:
        db.log(c, setup.other.uid, "login", at=datetime(old.year, old.month, old.day, 23, 30).astimezone())
    assert not said(admin, q="logged", who=setup.other.uid, to=str(old))  # the first page is about the last week
    for f in ({"from": str(old), "to": str(old)}, {"from": "", "to": str(old)}):
        assert said(admin, **f) == [("rev2", "Logged in", "")]
    for bad in ({"from": "x"}, {"from": "0001-01-01"}, {"to": "9999-12-31"}, {"before": "x/y"}, {"kind": "x"}, {"who": "x' OR 1=1"}, {"q": "%_\\"}, {"who": "\0"}):
        assert admin.get("/log", params=bad).status_code == 200
    page = admin.get("/log", params={"q": '"><script>x'}).text
    assert "<script>x" not in page and "Clear the filters" in page and "Clear the filters" not in admin.get("/log").text


def test_older_pages_lose_nothing_and_repeat_nothing(setup, pool):
    with pool.connection() as c:
        for i in range(250):
            db.log(c, setup.other.uid, "exam renamed", None, at=datetime.now().astimezone() - timedelta(seconds=i // 3), before="a", name=f"n{i}")
    seen, where = [], {"who": setup.other.uid, "kind": "exam", "from": "", "to": ""}
    for _ in range(5):
        text = setup.admin.get("/log", params=where).text
        seen += re.findall(r"to “(n\d+)”", text)
        more = re.search(r"before=([^&\"]+)\"", text)
        if not more:
            break
        assert "The newest 100 entries" in text or "Older entries" in text
        where["before"] = more[1].replace("%3A", ":").replace("%2B", "+").replace("%2F", "/")
    assert len(seen) == 250 and set(seen) == {f"n{i}" for i in range(250)}
    assert "No other entries" in text and 'id="older"' not in text


def test_each_part_says_its_days_so_that_the_page_can_join_them(setup, pool):
    """log.js leaves out the first day of a part if the list already ends with it."""
    noon = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=3)
    with pool.connection() as c:
        for i in range(150):
            db.log(c, setup.other.uid, "exam renamed", None, at=noon - timedelta(minutes=i), before="a", name=f"n{i}")
    where = {"who": setup.other.uid, "kind": "exam"}
    first = setup.admin.get("/log", params=where).text
    older = re.search(r'id="older" href="([^"]+)"', first)[1].replace("&amp;", "&")
    second = setup.admin.get(older).text
    days = lambda text: re.findall(r'class="logday" data-day="([^"]+)"', text)  # noqa: E731
    assert days(first) == days(second) == [str(noon.date())]
    assert first.count('<div class="entry">') == 100 and second.count('<div class="entry">') == 50


def test_the_analysis_begins_stops_and_ends(person, data, pool):
    prof, admin = person("prof", "professor"), person("boss", "admin")
    exam = add(prof, data)
    prof.post(f"{exam}/check", data={"what": "start"})
    prof.post(f"{exam}/check", data={"what": "stop"})
    prof.post(f"{exam}/check", data={"what": "start"})
    worker = Worker(pool, recordings.Files(data), Pretend(), 1)
    worker.pulse()
    assert not said(admin, q="complete")
    while worker.one():  # these made-up files are no videos, so each fails three times
        pass
    worker.pulse(), worker.pulse()
    assert [(e[0], e[1]) for e in said(admin, kind="video")][:4] == [
        ("The website", "Analysis complete: 6 videos in 1 min. 6 videos could not be analysed"), ("prof", "Started analysing 6 videos"),
        ("prof", "Stopped the analysis after 0 of 6 videos"), ("prof", "Started analysing 6 videos")]
    assert len(said(admin, who="website", q="complete")) == 1  # once for each start
    prof.post(f"{exam}/check", data={"what": "start"})
    while worker.one():
        pass
    worker.pulse()
    assert len(said(admin, who="website", q="complete")) == 2


def test_what_was_not_recorded_before(setup, data, pool):
    setup.prof.post(f"{setup.exam}/name", data={"name": "Networks 1"})  # nothing changed
    setup.prof.post(f"{setup.exam}/name", data={"name": "Networks 2"})
    usual = {"ai": "violation", "chat": "violation", "email": "suspicious", "docs": "violation", "word": "allowed", "own": ""}
    for _ in range(2):
        setup.prof.post(f"{setup.exam}/allowed", data=usual)
    setup.prof.post(f"{setup.exam}/reviewers", data={"reviewer": [setup.other.uid]})
    setup.prof.post(f"{setup.exam}/delete", data={"what": "exam", "name": "Networks 2"})
    setup.prof.post("/logout")
    copy_in(data, "June")
    setup.admin.post("/recordings/professors", data={"folder": "June", "professor": [setup.outsider.uid]})
    got = [e[1:] for e in said(setup.admin)]
    gone = "Networks 2 (deleted)"
    for x in (("Renamed the exam from “Networks 1” to “Networks 2”", gone), ("Changed what is allowed: Email now suspicious", gone), ("Took rev off as a reviewer", gone),
              ("Deleted the exam", gone), ("Logged out", ""), ("Chose prof2 for the folder “June”", "")):
        assert got.count(x) == 1, x
    assert f">{gone}</option>" in setup.admin.get("/log").text


def test_entries_from_before_are_shown_too(setup, pool):
    eid = setup.exam.split("/")[-1]
    with pool.connection() as c:
        for action, subject in (("flag answered: 1 confirmed", f"{setup.s1} email"), ("video watched", setup.v3), ("choices changed: ai violation", None),
                                ("results shared", "14 days"), ("reviewers set", None), ("student opened", "gone"), ("something new", None)):
            c.execute("INSERT INTO log (user_id, action, exam_id, subject) VALUES (%s, %s, %s, %s)", [setup.other.uid, action, eid, subject])
    got = [e[1] for e in said(setup.admin, who=setup.other.uid)]
    for x in ("Answered 1 flag of student 1", "Watched 1 video of student 2", "Changed what is allowed", "Shared the results with a link", "Opened a deleted student", "Something new"):
        assert x in got, x


def test_the_period(setup, pool):
    with pool.connection() as c:
        db.log(c, setup.admin.uid, "account changed", subject=setup.rev.uid, at=datetime.now(timezone.utc) - timedelta(days=20))
    says = lambda **f: setup.admin.get("/log", params=f).text  # noqa: E731
    old = "Changed the details of rev"
    assert old not in says() and "in the last 7 days" in says() and "Search all dates" in says()
    assert old in says(period="30") and "in the last 30 days" in says(period="30")
    text = says(period="all")
    assert old in text and "Search all dates" not in text and "Clear the filters" in text
    day = str((datetime.now() - timedelta(days=20)).date())
    assert old in says(period="dates", **{"from": day, "to": day}) and old in says(**{"from": day, "to": day})  # an address from before
    assert old not in says(period="7", **{"from": day, "to": day})  # what is chosen counts, not the hidden dates
    assert old not in says(period="x")

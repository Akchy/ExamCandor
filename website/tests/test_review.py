"""Answering flags: who may, what is kept, and what happens when flags change. Made-up data."""

import csv
import io
import pathlib
import re

import pytest
from psycopg.types.json import Jsonb

from examcandor import review
from test_recordings import add, at_once, rows  # noqa: F401


def moment(c, video, t, tag="email", severity="violation", explanation="x"):
    c.execute("INSERT INTO moments VALUES (%s, %s, %s, %s, 'r', %s, %s)", [video, t, severity, tag, explanation, Jsonb([])])


@pytest.fixture
def setup(person, data, pool):
    """One exam: student 1 (rev's) has an email flag at 0:10 and one that ends video 1; student 2 (nobody's) has one."""
    class X:
        prof, rev, other = person("prof", "professor"), person("rev", "reviewer"), person("rev2", "reviewer")
        outsider, admin = person("prof2", "professor"), person("boss", "admin")
    X.exam = add(X.prof, data)
    X.prof.post(f"{X.exam}/reviewers", data={"reviewer": [X.rev.uid, X.other.uid]})
    X.s1, X.s2 = (r["id"] for r in rows(pool, "SELECT id FROM students WHERE number < 3 ORDER BY number"))
    X.prof.post(f"{X.exam}/students", data={"student": [r["id"] for r in rows(pool, "SELECT id FROM students")], "reviewer": [""]})
    X.prof.post(f"{X.exam}/students", data={"student": [X.s1], "reviewer": [X.rev.uid]})
    X.v1, X.v2 = (r["id"] for r in rows(pool, "SELECT id FROM videos WHERE student_id = %s ORDER BY position", X.s1))
    X.v3 = rows(pool, "SELECT id FROM videos WHERE student_id = %s ORDER BY position", X.s2)[0]["id"]
    with pool.connection() as c:
        c.execute("UPDATE videos SET duration = 300, state = 'done'")
        moment(c, X.v1, 10), moment(c, X.v1, 295, "gemini"), moment(c, X.v3, 5, explanation="=1+1")
    return X


def flags_of(client, sid):
    return client.get(f"/students/{sid}").json()["flags"]


def answer(client, sid, flag, value, note="", out=(), **kw):
    """out: numbers of the pictures that are left out"""
    answers = {p["id"]: "dismissed" if value and n in out else value for n, p in enumerate(flag["pictures"])}
    return client.post(f"/students/{sid}/answers", json={"items": [{"app": flag["app"], "answers": answers, "note": note, "stamp": flag["stamp"], **kw}]})


def test_a_flag_is_one_student_and_one_app(setup, pool):
    with pool.connection() as c:
        for t, tag in ((15, "email"), (20, "gemini"), (25, "email"), (200, "Email"), (210, "ai_tool"), (220, "ai-assistant"), (240, "blah"), (250, "flagged")):
            moment(c, setup.v1, t, tag)
        moment(c, setup.v2, 0, "gemini"), moment(c, setup.v2, 100, "email", "suspicious")
    got = {f["app"]: [(p["start"], p["duration"], p["severity"]) for p in f["pictures"]] for f in flags_of(setup.rev, setup.s1)}
    v = "violation"
    assert got == {"email": [(10, 20, v), (200, 5, v), (400, 5, "suspicious")],  # 10, 15 and 25 are together although gemini is between
                   "gemini": [(20, 5, v), (295, 10, v)],  # the second runs on into the next video
                   "ai": [(210, 15, v)], "other": [(240, 15, v)]}  # other words for the same thing, and words that nobody knows
    listed = setup.rev.get(f"{setup.exam}/students").json()[0]
    assert (listed["flags"], listed["left"], listed["apps"]["email"]) == (4, 4, {"name": "Email", "answer": "", "pictures": 3, "sure": 0, "severity": v})


def test_the_totals_on_the_review_screen_have_their_numbers(setup):
    """"NaN dismissed" (26 December): the script added up a number that the server did not send."""
    first, second = flags_of(setup.rev, setup.s1)
    answer(setup.rev, setup.s1, first, "confirmed")
    answer(setup.rev, setup.s1, second, "dismissed")
    listed = setup.rev.get(f"{setup.exam}/students").json()
    assert [(s["left"], s["confirmed"], s["dismissed"], s["unsure"]) for s in listed] == [(0, 1, 1, 0)]
    script = (pathlib.Path(review.__file__).parent / "static/review.js").read_text()
    added = set(re.findall(r'sum\("(\w+)"\)', script))
    assert "dismissed" in added and all(type(listed[0][k]) is int for k in added)


def test_an_answer_is_saved_with_who_gave_it(setup, pool):
    f = flags_of(setup.rev, setup.s1)[0]
    assert answer(setup.rev, setup.s1, f, "confirmed", " clear ").json()["changed"] == 0
    f = flags_of(setup.prof, setup.s1)[0]
    assert (f["answer"], f["note"], f["by"]) == ("confirmed", "clear", "rev")
    listed = setup.rev.get(f"{setup.exam}/students").json()
    assert [(s["number"], s["flags"], s["left"], s["confirmed"], s["name"]) for s in listed] == [(1, 2, 1, 1, None)]
    assert "2 flags still open" in setup.prof.get(setup.exam).text and "1 confirmed, 0 dismissed, 1 to review" in setup.prof.get(setup.exam).text
    assert rows(pool, "SELECT 1 FROM log WHERE action = 'flag answered: 1 confirmed' AND user_id = %s AND subject = %s", setup.rev.uid, f"{setup.s1} email")
    answer(setup.prof, setup.s1, f, "")
    assert flags_of(setup.rev, setup.s1)[0]["answer"] == "" and not rows(pool, "SELECT 1 FROM answers UNION ALL SELECT 1 FROM notes")


def test_pictures_can_be_left_out_and_a_doubt_goes_to_the_professor(setup, pool):
    with pool.connection() as c:
        moment(c, setup.v1, 100), moment(c, setup.v1, 105), moment(c, setup.v1, 200)
    f = flags_of(setup.rev, setup.s1)[0]
    f = answer(setup.rev, setup.s1, f, "confirmed", out=(1,)).json()["student"]["flags"][0]
    assert f["answer"] == "confirmed" and [p["answer"] for p in f["pictures"]] == ["confirmed", "dismissed", "confirmed"]
    assert len(rows(pool, "SELECT 1 FROM answers WHERE answer = 'dismissed' AND app = 'email'")) == 2  # kept with every moment
    f = answer(setup.rev, setup.s1, f, "unsure", out=(1,)).json()["student"]["flags"][0]
    assert f["answer"] == "unsure"
    text = setup.prof.get(setup.exam).text
    assert "1 flag needs your view" in text and f"{setup.exam}/review?show=unsure" in text and "1 exam needs something from you" in setup.prof.get("/").text
    assert "needs your view" not in setup.rev.get("/").text
    answer(setup.prof, setup.s1, f, "dismissed")
    assert "needs your view" not in setup.prof.get("/").text


def test_only_the_owner_and_the_students_reviewer_get_in(setup, data):
    assert setup.rev.get(f"/videos/{setup.v1}").text.startswith("Ann One")
    for client, sid, vid in ((setup.rev, setup.s2, setup.v3), (setup.other, setup.s1, setup.v1),
                             (setup.outsider, setup.s1, setup.v1), (setup.admin, setup.s1, setup.v1)):
        assert client.get(f"/students/{sid}").status_code == 404
        assert client.get(f"/videos/{vid}").status_code == 404
        assert client.post(f"/students/{sid}/answers", json={"items": []}).status_code == 404
    for client in (setup.outsider, setup.admin):
        for page in ("review", "students", "flags.csv"):
            assert client.get(f"{setup.exam}/{page}").status_code == 404
    assert setup.other.get(f"{setup.exam}/students").json() == []
    setup.prof.post(f"{setup.exam}/reviewers", data={"reviewer": [setup.other.uid]})
    assert setup.rev.get(f"/videos/{setup.v1}").status_code == 404
    assert "Bob Two" not in setup.rev.get(f"/students/{setup.s1}").text


def test_videos_can_be_sought_and_watching_is_logged_once(setup, pool):
    for _ in range(3):
        res = setup.rev.get(f"/videos/{setup.v1}", headers={"Range": "bytes=4-6"})
    assert (res.status_code, res.text, res.headers["content-type"]) == (206, "One", "video/mp4")
    assert res.headers["cache-control"] == "no-store"
    assert len(rows(pool, "SELECT 1 FROM log WHERE action = 'video watched'")) == 1


def test_two_people_do_not_overwrite_each_other_unseen(setup):
    f = flags_of(setup.rev, setup.s1)[0]
    answer(setup.prof, setup.s1, f, "confirmed")
    res = answer(setup.rev, setup.s1, f, "dismissed").json()
    assert res["changed"] == 1 and res["student"]["flags"][0]["answer"] == "confirmed"
    f = res["student"]["flags"][0]
    assert answer(setup.rev, setup.s1, f, "dismissed").json()["student"]["flags"][0]["answer"] == "dismissed"
    f = flags_of(setup.rev, setup.s1)[0]
    only_a_note = {"items": [{"app": "email", "answers": {}, "note": "look again", "stamp": f["stamp"]}]}
    assert setup.prof.post(f"/students/{setup.s1}/answers", json=only_a_note).json()["changed"] == 0
    assert answer(setup.rev, setup.s1, f, "confirmed").json()["changed"] == 1  # a note is also news
    assert flags_of(setup.rev, setup.s1)[0]["answer"] == "dismissed"


def test_new_pictures_ask_again_and_old_answers_stay(setup, pool):
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "dismissed", "staff")
    with pool.connection() as c:
        moment(c, setup.v2, 100)
    f = flags_of(setup.rev, setup.s1)[0]
    assert (f["answer"], f["new"], f["note"], [p["answer"] for p in f["pictures"]]) == ("", 1, "staff", ["dismissed", ""])
    answer(setup.rev, setup.s1, f, "confirmed", out=(0,))
    with pool.connection() as c:
        c.execute("UPDATE moments SET tag = 'telegram' WHERE video_id = %s AND t = 10", [setup.v1])  # checked again: it was something else
    found = {f["app"]: f for f in flags_of(setup.rev, setup.s1)}
    assert (found["telegram"]["answer"], found["telegram"]["new"], found["email"]["answer"]) == ("", 0, "confirmed")


def test_export(setup, pool):
    with pool.connection() as c:
        moment(c, setup.v1, 100)
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "confirmed", "=HYPERLINK(1)", out=(1,))
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[1], "dismissed")
    with pool.connection() as c:
        c.execute("DELETE FROM moments WHERE tag = 'gemini'")
    setup.prof.post(f"/students/{setup.s1}/decision", data={"decision": "violation"})
    res = setup.prof.get(f"{setup.exam}/flags.csv")
    assert "Ann" not in res.headers["content-disposition"]
    found = list(csv.DictReader(io.StringIO(res.text.lstrip("\ufeff"))))
    assert [(r["name"], r["app"], r["answer"], r["times seen"], r["left out"], r["seen at"]) for r in found] == [
        ("Ann One", "Email", "Confirmed", "2", "1", "0:00:10"), ("Ann One", "Gemini", "Dismissed", "", "", ""), ("Bob Two", "Email", "", "1", "0", "0:00:05")]
    assert found[0]["note"] == "'=HYPERLINK(1)" and found[2]["explanation"] == "'=1+1" and found[0]["answered by"] == "rev"
    assert found[0]["professor's decision"] == "Violation" and "did not find this" in found[1]["remark"]
    mine = setup.rev.get(f"{setup.exam}/flags.csv").text
    assert "Ann One" not in mine and "Bob Two" not in mine and "decision" not in mine and mine.count("\n") == 3


def mark(client, sid, video=2, t=100.0, severity="violation", note="WhatsApp open"):
    return client.post(f"/students/{sid}/marks", json={"video": video, "t": t, "severity": severity, "note": note})


def test_marking_what_the_tool_missed(setup, pool):
    res = mark(setup.rev, setup.s1, note="=WhatsApp")
    m = res.json()["marks"][0]
    assert (m["video"], m["t"], m["start"], m["by"], m["flagged"]) == (2, 100, 400, "rev", False)
    assert "1 marked by people" in setup.prof.get(f"{setup.exam}/students", headers={"Accept": "text/html"}).text
    assert setup.rev.get(f"{setup.exam}/students").json()[0]["marked"] == 1
    row = [r for r in csv.DictReader(io.StringIO(setup.prof.get(f"{setup.exam}/flags.csv").text.lstrip("\ufeff")))
           if r["found by"] == "person"]
    assert [(r["times seen"], r["seen at"], r["answer"], r["note"], r["remark"]) for r in row] == [
        ("1", "0:06:40", "Confirmed", "'=WhatsApp", "The AI missed this.")]
    with pool.connection() as c:
        moment(c, setup.v2, 100)  # checked again with better rules
    assert setup.rev.get(f"/students/{setup.s1}").json()["marks"][0]["flagged"] is True


def test_bad_marks_and_ones_already_flagged_are_refused(setup, pool):
    assert "already flagged" in mark(setup.rev, setup.s1, video=1, t=13).text
    for bad in ({"video": 3}, {"video": 0}, {"t": -1}, {"t": 1e9}, {"severity": "x"}, {"note": " "}, {"note": "x" * 501}):
        assert mark(setup.rev, setup.s1, **bad).status_code == 400
    assert not rows(pool, "SELECT 1 FROM marks")


def test_who_may_mark_and_remove(setup, pool):
    for client in (setup.other, setup.outsider, setup.admin):
        assert mark(client, setup.s1).status_code == 404
    mark(setup.prof, setup.s1)
    mid = mark(setup.rev, setup.s1, t=200).json()["marks"][1]["id"]
    first = setup.rev.get(f"/students/{setup.s1}").json()["marks"][0]["id"]
    assert setup.rev.post(f"/students/{setup.s1}/marks/{first}/remove").status_code == 400
    assert setup.outsider.post(f"/students/{setup.s1}/marks/{mid}/remove").status_code == 404
    setup.prof.post(f"/students/{setup.s2}/marks/{mid}/remove")  # not this student's
    assert len(rows(pool, "SELECT 1 FROM marks")) == 2
    setup.prof.post(f"/students/{setup.s1}/marks/{mid}/remove")
    assert setup.prof.post(f"/students/{setup.s1}/marks/{first}/remove").json()["marks"] == []


def test_bad_answers_are_refused(setup):
    f = flags_of(setup.rev, setup.s1)[0]
    assert answer(setup.rev, setup.s1, f, "maybe").status_code == answer(setup.rev, setup.s1, f, "confirmed", "x" * 501).status_code == 400
    res = setup.rev.post(f"/students/{setup.s1}/answers", json={"items": [{"id": 1}]}, headers={"Accept": "application/json"})
    assert res.status_code == 400 and "error" in res.json()
    assert answer(setup.rev, setup.s1, {**f, "app": "nothing"}, "confirmed").json()["changed"] == 1
    other = flags_of(setup.prof, setup.s2)[0]["pictures"][0]["id"]
    assert answer(setup.rev, setup.s1, f, "", answers={other: "confirmed"}).json()["changed"] == 1  # another student's picture
    assert answer(setup.rev, setup.s1, f, "confirmed", "a\0b").status_code == 400
    assert flags_of(setup.rev, setup.s1)[0]["answer"] == flags_of(setup.prof, setup.s2)[0]["answer"] == ""


def test_the_professor_decides_and_nobody_else(setup, pool):
    page = f"{setup.exam}/results"
    assert "No confirmed flags yet" in setup.prof.get(page).text
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "confirmed", "<b>typed")
    text = setup.prof.get(page).text
    assert "1 of 1" in text and "Ann One" in text and "Bob Two" not in text and "1 flag still open" in text
    assert "&lt;b&gt;typed" in text and "Not decided" in text and ">0:00:10</button>" in text
    assert "to decide about" not in setup.prof.get(setup.exam).text and "Results</a>" in text  # not reviewed yet
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[1], "dismissed")
    text = setup.prof.get(setup.exam).text
    assert "1 student to decide about" in text and 'aria-label="1 to decide">1</span></a>' in text and "0 of 1" in text
    url = f"/students/{setup.s1}/decision"
    for client in (setup.rev, setup.other, setup.outsider, setup.admin):
        assert client.post(url, data={"decision": "no_action"}).status_code == 404
    assert setup.rev.get(page).status_code == 404 and not rows(pool, "SELECT 1 FROM decisions")
    assert setup.prof.post(url, data={"decision": "guilty"}).status_code == 400
    assert setup.prof.post(url, data={"decision": "follow_up"}).status_code == 400  # the old word
    assert setup.prof.post(url, data={"decision": "violation", "note": "Talk first."}).status_code == 303
    text = setup.prof.get(f"{page}?student={setup.s1}").text
    assert '<span class="pill red">Violation</span>' in text and "Talk first." in text and "to decide about" not in setup.prof.get(setup.exam).text
    assert "Talk first" not in setup.rev.get(setup.exam).text + setup.rev.get(f"/students/{setup.s1}").text
    assert rows(pool, "SELECT 1 FROM log WHERE action = 'decision: violation' AND subject = %s", setup.s1)


def choose(client, exam, own="", **kw):
    return client.post(f"{exam}/allowed", data={"ai": "violation", "chat": "violation", "email": "violation", "docs": "violation", "word": "allowed", "own": own, **kw})


def test_what_is_allowed_changes_the_review_at_once(setup, pool):
    before = rows(pool, "SELECT rules, blocked FROM exams")[0]
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "confirmed")
    assert choose(setup.prof, setup.exam, email="allowed", ai="suspicious", own="The course site is fine.").status_code == 303
    assert [(f["app"], f["severity"]) for f in flags_of(setup.rev, setup.s1)] == [("gemini", "suspicious")]
    text = setup.prof.get(setup.exam).text
    assert "Email (2 flags)" in text and "1 flag still open" in text
    assert 'data-kind="Email" data-flags="2"' in setup.prof.get(f"{setup.exam}/setup").text  # so the page can say what a change does
    now = rows(pool, "SELECT rules, blocked FROM exams")[0]
    assert "Email, such as" in now["rules"].split("SUSPICIOUS")[0] and "The course site is fine." in now["rules"]
    assert "mail.google.com" not in now["blocked"] and "aistudio" not in now["blocked"] and "whatsapp" in now["blocked"]
    assert mark(setup.rev, setup.s1, video=1, t=10).status_code == 200  # what is hidden can still be marked
    choose(setup.prof, setup.exam)
    assert rows(pool, "SELECT rules, blocked FROM exams")[0] == before
    assert flags_of(setup.rev, setup.s1)[0]["answer"] == "confirmed"  # it was only hidden
    for bad in ({"email": "maybe"}, {"own": "x" * 5001}):
        assert choose(setup.prof, setup.exam, **bad).status_code == 400
    assert setup.prof.post(f"{setup.exam}/allowed", data={"ai": "allowed"}).status_code == 400
    setup.prof.post(f"{setup.exam}/rules", data={"rules": "My own.", "blocked": "email: gmail"})
    assert "were written as text" in setup.prof.get(f"{setup.exam}/setup").text and len(flags_of(setup.rev, setup.s1)) == 2


def test_advice_when_nearly_everything_is_dismissed(setup):
    row = lambda n, w: [{"apps": {"email": {"name": "Email", "answer": w, "pictures": 1}}}] * n  # noqa: E731
    exam = {"choices": {"email": "violation"}}
    said = review.advice(review.by_app(row(19, "dismissed") + row(1, "confirmed") + row(4, "")), exam)
    assert (said["name"], said["dismissed"], said["decided"], said["left"]) == ("Email", 19, 20, 4)
    for few in (row(9, "dismissed") + row(4, ""), row(20, "dismissed"), row(8, "dismissed") + row(2, "confirmed") + row(4, "")):
        assert not review.advice(review.by_app(few), exam)


def separate(client, sid, flag, out, name="Yahoo, sending", **kw):
    """out: numbers of the pictures that get their own flag"""
    return client.post(f"/students/{sid}/separate", json={"app": flag["app"], "stamp": flag["stamp"], "pictures": [flag["pictures"][n]["id"] for n in out], "name": name, **kw})


def put_back(client, sid, flag):
    return client.post(f"/students/{sid}/putback", json={"app": flag["app"], "stamp": flag["stamp"]})


@pytest.fixture
def mails(setup, pool):
    """Student 1 has 4 times of email"""
    with pool.connection() as c:
        for t in (60, 100, 105, 200):
            moment(c, setup.v1, t)
    return setup


def test_a_note_about_one_time(mails, pool):
    f = flags_of(mails.rev, mails.s1)[0]
    ids = [p["id"] for p in f["pictures"]]
    f = answer(mails.rev, mails.s1, f, "unsure", "all", notes={ids[1]: " first ", ids[2]: "<b>second"}).json()["student"]["flags"][0]
    assert f["note"] == "all" and [p["note"] for p in f["pictures"]] == ["", "first", "<b>second", ""]
    only = lambda client, f, notes: client.post(f"/students/{mails.s1}/answers", json={"items": [{"app": "email", "answers": {}, "note": f["note"], "notes": notes, "stamp": f["stamp"]}]})  # noqa: E731
    new = only(mails.prof, f, {ids[1]: ""}).json()["student"]["flags"][0]
    assert [p["note"] for p in new["pictures"]] == ["", "", "<b>second", ""] and new["answer"] == "unsure" and new["by"] == "rev"  # still the reviewer's answer
    assert only(mails.rev, f, {ids[1]: "x"}).json()["changed"] == 1  # a note that was taken away is also news
    assert only(mails.rev, new, {"nothing": "x"}).json()["changed"] == 1 and only(mails.rev, new, {ids[1]: "x" * 501}).status_code == 400
    with pool.connection() as c:
        moment(c, mails.v1, 95)  # checked again: the picture begins earlier now
    assert flags_of(mails.rev, mails.s1)[0]["pictures"][2]["note"] == "<b>second"
    answer(mails.rev, mails.s1, flags_of(mails.rev, mails.s1)[0], "confirmed", "all")
    text = mails.prof.get(f"{mails.exam}/results").text
    assert "0:01:35 “&lt;b&gt;second”" in text and "0:01:35 “&lt;b&gt;second”" in mails.prof.get(f"{mails.exam}/students/{mails.s1}").text
    assert "all / 0:01:35 <b>second" in mails.prof.get(f"{mails.exam}/flags.csv").text


def test_a_separate_flag_has_its_own_answer_and_note(mails, pool):
    f = flags_of(mails.rev, mails.s1)[0]
    answer(mails.rev, mails.s1, f, "confirmed", "reads", out=(0,))
    f = flags_of(mails.rev, mails.s1)[0]
    got = separate(mails.rev, mails.s1, f, (0, 2), " Yahoo,  sending ").json()
    home, own = got["student"]["flags"][:2]
    assert got["app"] == own["app"] != "email" and (own["name"], own["kind"], own["of"], own["answer"], own["note"]) == ("Email: Yahoo, sending", "email", "Email", "", "")
    assert [p["start"] for p in own["pictures"]] == [10, 100] and [p["start"] for p in home["pictures"]] == [60, 200]
    assert (home["app"], home["answer"], home["note"], home["new"], own["new"]) == ("email", "confirmed", "reads", 0, 0)
    answer(mails.rev, mails.s1, own, "confirmed", "sends")
    listed = mails.rev.get(f"{mails.exam}/students").json()[0]
    assert (listed["flags"], listed["confirmed"], set(listed["apps"])) == (3, 2, {"email", own["app"], "gemini"})
    text = mails.prof.get(f"{mails.exam}/results").text
    assert "“reads”" in text and "“sends”" in text and "Email: Yahoo, sending" in text
    assert "2 confirmed, 0 dismissed, 1 to review" in mails.prof.get(mails.exam).text  # one line per app, and both flags count
    made = [r for r in csv.DictReader(io.StringIO(mails.prof.get(f"{mails.exam}/flags.csv").text.lstrip("\ufeff"))) if r["student"] == "1"]
    assert [(r["app"], r["note"]) for r in made] == [("Email", "reads"), ("Email: Yahoo, sending", "sends"), ("Gemini", "")]
    with pool.connection() as c:
        moment(c, mails.v2, 100)  # checked again: a new email. Nobody knows which set it belongs to
    home, own = flags_of(mails.rev, mails.s1)[:2]
    assert (home["answer"], home["new"], own["answer"], own["new"]) == ("", 1, "confirmed", 0)
    choose(mails.prof, mails.exam, email="allowed")
    assert [f["app"] for f in flags_of(mails.rev, mails.s1)] == ["gemini"]
    choose(mails.prof, mails.exam)
    with pool.connection() as c:
        c.execute("UPDATE moments SET tag = 'telegram' WHERE video_id = %s AND t = 10", [mails.v1])  # it was something else
    assert [p["start"] for p in next(f for f in flags_of(mails.rev, mails.s1) if f["set"])["pictures"]] == [100]
    assert not rows(pool, "SELECT 1 FROM log WHERE subject LIKE '%%Yahoo%%'")  # the log cannot be changed, so no typed text in it


def test_putting_a_separate_flag_back(mails, pool):
    def split(first, second, note=""):
        answer(mails.rev, mails.s1, flags_of(mails.rev, mails.s1)[0], first, "reads")
        own = separate(mails.rev, mails.s1, flags_of(mails.rev, mails.s1)[0], (0,)).json()["student"]["flags"][1]
        return answer(mails.rev, mails.s1, own, second, note).json()["student"]["flags"][1]
    old = split("confirmed", "confirmed", "sends")
    got = put_back(mails.rev, mails.s1, old).json()
    f = got["student"]["flags"][0]
    assert got["app"] == "email" and (f["answer"], f["note"], len(f["pictures"]), len(got["student"]["flags"])) == ("confirmed", "reads / sends", 4, 2)
    assert put_back(mails.rev, mails.s1, old).json()["app"] == ""  # it is gone already
    f = put_back(mails.rev, mails.s1, split("confirmed", "dismissed")).json()["student"]["flags"][0]
    assert (f["answer"], f["new"], f["note"]) == ("", 0, "reads")  # two answers, so the flag is asked again
    own = split("confirmed", "confirmed", "x" * 495)
    assert put_back(mails.rev, mails.s1, own).status_code == 400 and len(flags_of(mails.rev, mails.s1)) == 3
    own = flags_of(mails.rev, mails.s1)[1]
    app = separate(mails.rev, mails.s1, flags_of(mails.rev, mails.s1)[0], (0,), "third").json()["app"]
    assert app and [f["name"] for f in flags_of(mails.rev, mails.s1)] == ["Email", "Email: Yahoo, sending", "Email: third", "Gemini"]
    answer(mails.rev, mails.s1, own, "confirmed")
    assert len(rows(pool, "SELECT 1 FROM sets")) == 2


def test_who_may_separate_and_what_is_refused(mails, pool, data):
    f = flags_of(mails.rev, mails.s1)[0]
    for client in (mails.other, mails.outsider, mails.admin):
        assert separate(client, mails.s1, f, (0,)).status_code == put_back(client, mails.s1, f).status_code == 404
    for out, name in (((), "x"), ((0, 1, 2, 3), "x"), ((0,), "  "), ((0,), "x" * 61), ((0,), "a\0b")):
        assert separate(mails.rev, mails.s1, f, out, name).status_code == 400
    other = flags_of(mails.prof, mails.s2)[0]["pictures"][0]["id"]
    for bad in ({"stamp": "old"}, {"app": "nothing"}, {"pictures": [other]}):
        assert separate(mails.rev, mails.s1, f, (0,), **bad).json()["app"] == ""
    assert put_back(mails.rev, mails.s1, f).json()["app"] == ""  # not a separate flag
    assert not rows(pool, "SELECT 1 FROM sets") and len(flags_of(mails.rev, mails.s1)) == 2
    own = separate(mails.rev, mails.s1, f, (0,)).json()["app"]
    assert put_back(mails.prof, mails.s2, {"app": own, "stamp": ""}).json()["app"] == ""  # another student's
    from test_deleted import remove_for_good
    remove_for_good(mails.prof, mails.admin, pool, data, mails.exam)
    assert not rows(pool, "SELECT 1 FROM sets UNION ALL SELECT 1 FROM set_moments")


def test_the_review_page_says_what_is_allowed(setup):
    choose(setup.prof, setup.exam, email="suspicious", own="The <b>course site is fine.")
    text = setup.rev.get(f"{setup.exam}/review").text
    assert "From the professor: “The &lt;b&gt;course site is fine.”" in text and '<span class="pill amber">Suspicious</span>' in text and "Ask the professor" in text
    assert "Keep it for later" in setup.prof.get(f"{setup.exam}/review").text
    setup.prof.post(f"{setup.exam}/rules", data={"rules": "My own.", "blocked": "email: gmail"})
    assert "<pre>My own.</pre>" in setup.rev.get(f"{setup.exam}/review").text
    mark(setup.prof, setup.s1)
    assert [m["mine"] for c in (setup.rev, setup.prof) for m in c.get(f"/students/{setup.s1}").json()["marks"]] == [False, True]


def test_the_review_screen_has_the_approved_layout(setup):
    """From mockups/review-simple.html (26 December): flags across the top, and a list with buttons and an order."""
    for client, search in ((setup.rev, "Search number"), (setup.prof, "Search name or number")):
        text = client.get(f"{setup.exam}/review").text
        assert re.findall(r'data-show="(\w+)" aria-pressed="(\w+)">([^<]+)<', text) == [("all", "false", "All"), ("left", "true", "To review"), ("found", "false", "Has incidents")]
        assert re.findall(r"<option value=\"(\w+)\">([^<]+)<", text.split('id="order"')[1].split("</select>")[0]) == [("az", "A–Z"), ("review", "Most to review"), ("incidents", "Most incidents")]
        assert text.index('id="strip"') < text.index('id="player"') < text.index('id="mark"') < text.index('id="side"')
        assert f'placeholder="{search}"' in text and "Flags of this student</h2>" not in text and 'id="which"' not in text and 'id="app"' not in text


def test_everything_the_review_script_looks_for_is_on_the_page(setup):
    text = setup.prof.get(f"{setup.exam}/review").text
    script = (pathlib.Path(review.__file__).parent / "static/review.js").read_text()
    used = set(re.findall(r'(?:\$|show)\("([\w-]+)"', script))
    assert len(used) > 50 and not used - set(re.findall(r'id="([\w-]+)"', text))
    listed = setup.prof.get(f"{setup.exam}/students").json()[0]
    assert {"severity", "answer", "name"} <= set(next(iter(listed["apps"].values()))) and {"marked", "unsure", "left", "number"} <= set(listed)

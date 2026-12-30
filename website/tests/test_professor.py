"""The professor's pages: choosing reviewers, a new exam, students, results and settings. Made-up data."""

import csv
import html
import io
import json
import pathlib
import re

from examcandor import db, review
from test_access import new_exam
from test_recordings import add, at_once, rows  # noqa: F401
from test_review import answer, flags_of, mark, moment, setup  # noqa: F401

PAGE = {"Accept": "text/html"}


def named(pool, person, username, name, email, department="Physics"):
    client = person(username, "reviewer")
    with pool.connection() as c:
        c.execute("UPDATE users SET full_name = %s, email = %s, department = %s WHERE id = %s", [name, email, department, client.uid])
    return client


def given(pool):
    return [r["reviewer_id"] for r in rows(pool, "SELECT reviewer_id FROM students ORDER BY exam_id, number")]


def test_reviewers_are_found_by_name_or_whole_email_and_never_listed(person, pool):
    prof, boss = person("prof", "professor"), person("boss", "admin")
    nora = named(pool, person, "nora", "Nora Lindgren", "n.lindgren@example.edu")
    for i in range(7):
        named(pool, person, f"mar{i}", f"Marek {i}_Zed", f"m{i}@example.edu")
    exam = new_exam(prof)
    find = lambda q: prof.get(f"{exam}/reviewers/find", params={"q": q}).json()  # noqa: E731
    everything = prof.get(f"{exam}/setup").text + prof.get("/exams/new").text
    assert "Lindgren" not in everything and "Marek" not in everything
    for q in ("nor", "NORA  lind", "lind", "n.lindgren@example.edu", " N.Lindgren@example.edu "):
        assert find(q) == {"people": [{"id": nora.uid, "name": "Nora Lindgren", "department": "Physics"}], "more": False}, q
    for q in ("", "n", "%", "%%", "__", "ora", "n.lind", "n.lindgren@", "@example.edu", "%@example.edu", "prof", "boss", "zz", "\\\\"):
        assert find(q) == {"people": [], "more": False}, q
    assert (len(find("mar")["people"]), find("mar")["more"]) == (5, True)
    boss.post(f"/accounts/{nora.uid}/disable")
    assert not find("nora")["people"]
    assert prof.post(f"{exam}/reviewers", data={"reviewer": [nora.uid]}).status_code == 400


def test_recent_reviewers_are_the_professors_own(person, pool, data):
    prof, other = person("prof", "professor"), person("prof2", "professor")
    nora, sam = named(pool, person, "nora", "Nora Lindgren", "n@example.edu"), named(pool, person, "sam", "Sam Whitlock", "s@example.edu")
    first, second = new_exam(prof, "First"), new_exam(prof, "Second")
    prof.post(f"{first}/reviewers", data={"reviewer": [nora.uid]})
    prof.post(f"{second}/reviewers", data={"reviewer": [nora.uid]})
    other.post(f"{new_exam(other)}/reviewers", data={"reviewer": [sam.uid]})
    text = prof.get(f"{new_exam(prof)}/setup").text
    assert "Nora Lindgren" in text and "Last: Second" in text and "Last: First" not in text and "Sam Whitlock" not in text


def test_students_are_shared_equally_and_stay_where_they_are(person, data, pool, setup):
    prof, exam = setup.prof, setup.exam
    a, b, third = setup.rev.uid, setup.other.uid, person("rev3", "reviewer").uid
    assert given(pool) == [a, None, None]
    prof.post(f"{exam}/reviewers", data={"reviewer": [a, b]})  # nobody new, so the professor keeps two
    assert given(pool) == [a, None, None]
    answer(setup.prof, setup.s2, flags_of(setup.prof, setup.s2)[0], "dismissed")
    prof.post(f"{exam}/reviewers", data={"reviewer": [a, b, third]})
    now = given(pool)
    assert now[0] == a and now[1] is None and now[2] in (b, third)  # what the professor has begun stays with the professor
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "confirmed")
    prof.post(f"{exam}/reviewers", data={"reviewer": [b]})
    assert given(pool) == [b, None, b] and flags_of(setup.prof, setup.s1)[0]["by"] == "rev"  # the answers stay


def test_reviewers_chosen_before_the_recordings_get_the_students_when_they_arrive(person, data, pool):
    prof, r1, r2 = person("prof", "professor"), person("rev1", "reviewer"), person("rev2", "reviewer")
    exam = new_exam(prof)
    prof.post(f"{exam}/reviewers", data={"reviewer": [r1.uid, r2.uid]})
    prof.post(f"{exam}/upload", json={"videos": [{"path": f"S{i}/a.mp4", "bytes": 1} for i in range(6)]})
    assert sorted(map(given(pool).count, (r1.uid, r2.uid))) == [3, 3]
    late = person("rev3", "reviewer")
    prof.post(f"{exam}/reviewers", data={"reviewer": [r1.uid, r2.uid, late.uid]})
    assert [given(pool).count(r.uid) for r in (r1, r2, late)] == [2, 2, 2]


def test_a_new_exam_can_start_with_earlier_settings(person, pool):
    prof, other, admin = person("prof", "professor"), person("prof2", "professor"), person("boss", "admin")
    rev, gone = person("rev", "reviewer"), person("rev2", "reviewer")
    old = new_exam(prof, "Old")
    kinds = {"ai": "violation", "chat": "violation", "email": "allowed", "docs": "suspicious", "word": "allowed", "own": "The course site."}
    prof.post(f"{old}/allowed", data=kinds)
    prof.post(f"{old}/reviewers", data={"reviewer": [rev.uid, gone.uid]})
    admin.post(f"/accounts/{gone.uid}/remove", data={"username": "rev2", "why": "left"})
    where = prof.post("/exams", data={"name": "New", "like": old.split("/")[-1]}).headers["location"]
    same = rows(pool, "SELECT choices, own_words, rules, blocked FROM exams ORDER BY created_at")
    assert same[0] == same[1] and same[1]["choices"]["email"] == "allowed"
    assert [r["user_id"] for r in rows(pool, "SELECT user_id FROM exam_reviewers WHERE exam_id = %s", where.split("/")[2])] == [rev.uid]
    assert "Also allowed: Email, Microsoft Word, and a note in your own words" in prof.get(where).text
    prof.post(f"{old}/rules", data={"rules": "Mine.", "blocked": ""})
    where = prof.post("/exams", data={"name": "Newer", "like": old.split("/")[-1]}).headers["location"]
    assert "Written as text" in prof.get(where).text and "Mine." in prof.get(where).text
    assert other.post("/exams", data={"name": "x", "like": old.split("/")[-1]}).status_code == 400
    assert "Old" not in other.get("/exams/new").text


def test_a_new_exam_has_steps_and_a_started_one_has_settings(person, data):
    prof = person("prof", "professor")
    exam = add(prof, data)
    text = prof.get(f"{exam}/setup").text
    assert "Look it over and start" in text and "Start checking" in text and "3 students, 6 videos" in text and "Recordings and check" not in text
    assert "Look it over and start" in prof.get(exam).text  # also by the exam's own address
    prof.post(f"{exam}/check", data={"what": "start"})
    text = prof.get(f"{exam}/setup").text
    assert "Recordings and check" in text and "Look it over and start" not in text
    assert "Checked by the AI model" in prof.get(exam).text and "0 of 6 videos" in prof.get(f"{exam}/progress?stages=1").text


def test_the_page_of_students_is_only_for_the_professor(setup, pool):
    text = setup.prof.get(f"{setup.exam}/students", headers=PAGE).text
    assert "Ann One" in text and "Give to this reviewer" in text
    assert setup.rev.get(f"{setup.exam}/students", headers=PAGE).json()[0]["name"] is None
    box = f"{setup.exam}/students/{setup.s1}"
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "confirmed", "<b>seen")
    text = setup.prof.get(box).text
    assert "&lt;b&gt;seen" in text and "first at 0:00:10" in text and "Not decided" in text and "<dialog" in text
    for client in (setup.rev, setup.other, setup.outsider, setup.admin):
        assert client.get(box).status_code == 404
    second = setup.prof.post("/exams", data={"name": "Second"}).headers["location"].removesuffix("/setup")
    assert setup.prof.get(f"{second}/students/{setup.s1}").status_code == 404  # another exam's address
    everyone = [r["id"] for r in rows(pool, "SELECT id FROM students")]
    assert setup.prof.post(f"{setup.exam}/students", data={"student": everyone, "reviewer": [setup.other.uid]}).headers["location"].endswith("/students?saved=1")
    assert given(pool) == [setup.other.uid] * 3
    assert setup.prof.post(f"{setup.exam}/students", data={"student": everyone, "reviewer": [setup.other.uid, ""]}).status_code == 400


def test_results_go_from_one_student_to_the_next(setup, pool):
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "confirmed")
    answer(setup.prof, setup.s2, flags_of(setup.prof, setup.s2)[0], "confirmed")
    page = f"{setup.exam}/results"
    text = setup.prof.get(page).text
    assert "1 of 2" in text and f'name="following" value="{setup.s2}"' in text and "Not decided (2)" in text and "Print" not in text
    res = setup.prof.post(f"/students/{setup.s1}/decision", data={"decision": "violation", "show": "undecided", "following": setup.s2})
    text = setup.prof.get(res.headers["location"]).text
    assert "Saved for Ann One: Violation." in text and "Not decided (1)" in text and "Violation (1)" in text and '<h2 class="large">Bob Two' in text and "following" not in text and "Everybody" not in text
    res = setup.prof.post(f"/students/{setup.s2}/decision", data={"decision": "no_action", "note": "=1+1", "show": "undecided"})
    text = setup.prof.get(res.headers["location"]).text
    assert "Saved for Bob Two: No action. Everybody is decided." in text and "All (2)" in text and '<h2 class="large">Bob Two' in text
    assert '<h2 class="large">Ann One' in setup.prof.get(f"{page}?show=violation").text and "Bob Two" not in setup.prof.get(f"{page}?show=violation").text
    assert setup.prof.get(f"{page}?show=nonsense&student=x&done=x").status_code == 200
    found = list(csv.DictReader(io.StringIO(setup.prof.get(f"{page}.csv").text.lstrip("\ufeff"))))
    assert [(r["name"], r["confirmed"], r["decision"], r["note"]) for r in found] == [("Ann One", "Email", "Violation", ""), ("Bob Two", "Email", "No action", "'=1+1")]
    for client in (setup.rev, setup.outsider, setup.admin):
        assert client.get(f"{page}.csv").status_code == 404


def test_results_play_the_recording(setup, pool):
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[1], "confirmed")
    page = lambda sid=setup.s1: setup.prof.get(f"{setup.exam}/results?student={sid}").text  # noqa: E731
    text = page()
    videos = json.loads(html.unescape(re.search(r'data-videos="(.*?)"', text)[1]))
    assert videos == [{"id": setup.v1, "start": 0, "length": 300}, {"id": setup.v2, "start": 300, "length": 300}]
    assert 'data-at="295' in text and f'poster="/videos/{setup.v1}/picture?t=295"' in text and 'preload="none"' in text and "style=" not in text
    assert f"/review?show=all#{setup.s1}" in text and "/static/results.js" in text
    with pool.connection() as c:
        for t in range(20, 290, 20):
            moment(c, setup.v1, t)
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "confirmed")
    assert "<summary>2 more</summary>" in page() and "Email (14)" in page()  # 0:10 and 0:20 are one
    assert not rows(pool, "SELECT 1 FROM log WHERE action = 'video watched'")  # only when it is played


def test_deleting_asks_first(setup):
    assert "Delete this exam?" in setup.prof.get(f"{setup.exam}/delete").text and "Delete the recordings" not in setup.prof.get(f"{setup.exam}/setup").text
    assert setup.rev.get(f"{setup.exam}/delete").status_code == 404
    assert setup.prof.get(setup.exam).status_code == 200


def test_old_follow_ups_are_open_again_and_keep_their_note(setup, pool):
    with pool.connection() as c:
        c.execute("ALTER TABLE decisions DROP CONSTRAINT decisions_decision_check")
        c.execute("INSERT INTO decisions (student_id, decision, note, user_id) VALUES (%s, 'follow_up', 'Talk first.', %s), (%s, 'no_action', '', %s)",
                  [setup.s1, setup.prof.uid, setup.s2, setup.prof.uid])
        c.execute("ALTER TABLE decisions ADD CONSTRAINT decisions_decision_check CHECK (true)")
        c.execute((db.SQL / "011_violation.sql").read_text())
    assert rows(pool, "SELECT decision, note FROM decisions ORDER BY note") == [{"decision": "no_action", "note": ""}, {"decision": "", "note": "Talk first."}]


def test_the_list_of_exams_says_what_each_one_needs(setup):
    setup.prof.post("/exams", data={"name": "Unfinished"})
    text = setup.prof.get("/").text
    at = [text.index(x) for x in ('Needs you</span><span class="number amber">2<', ">Networks 1</a></h2>", ">Unfinished</a></h2>", "The new exam is not finished")]
    assert at == sorted(at) and "Going on without you" not in text and 'In progress <span class="number">2<' in text
    assert "1 flag to review yourself</p>" in text and text.count('class="button main"') == 1
    answer(setup.prof, setup.s2, flags_of(setup.prof, setup.s2)[0], "dismissed")
    assert 'Going on without you</span><span class="number">1<' in setup.prof.get("/").text  # rev still has two flags


def test_each_student_has_one_state_in_words(setup, pool):
    def states():
        text = setup.prof.get(f"{setup.exam}/students", headers={"Accept": "text/html"}).text
        return [re.findall(r'class="pill ?(\w*)">([^<]*)<', x) for x in re.findall(r'class="states">(.*?)</td>', text, re.S)]
    none = [("", "No flags")]
    assert states() == [[("blue", "2 to review")], [("blue", "1 to review")], none]
    first, second = flags_of(setup.rev, setup.s1)
    answer(setup.rev, setup.s1, first, "confirmed"), answer(setup.rev, setup.s1, second, "unsure")
    answer(setup.prof, setup.s2, flags_of(setup.prof, setup.s2)[0], "dismissed")
    assert states() == [[("amber", "1 not sure")], [("green", "Nothing confirmed")], none]
    answer(setup.prof, setup.s1, flags_of(setup.prof, setup.s1)[1], "dismissed")
    assert states()[0] == [("amber", "To decide")]
    setup.prof.post(f"/students/{setup.s1}/decision", data={"decision": "violation"})
    assert states()[0] == [("red", "Violation")]
    answer(setup.prof, setup.s1, flags_of(setup.prof, setup.s1)[1], "")
    assert states()[0] == [("blue", "1 to review"), ("red", "Violation")]  # decided, and a flag is open again
    with pool.connection() as c:
        c.execute("UPDATE videos SET state = 'new' WHERE student_id = %s", [setup.s2])
        c.execute("DELETE FROM moments WHERE video_id = %s", [setup.v3])
    assert states()[1] == [("", "Being checked")]


def test_a_decision_opens_the_next_undecided_student_and_can_be_taken_back(setup, pool):
    for sid in (setup.s1, setup.s2):
        answer(setup.prof, sid, flags_of(setup.prof, sid)[0], "confirmed")
    page = lambda sid: setup.prof.get(f"{setup.exam}/results?show=all&student={sid}").text  # noqa: E731
    post = lambda sid, **d: setup.prof.post(f"/students/{sid}/decision", data={"show": "all", **d}).headers["location"]  # noqa: E731
    assert f'name="following" value="{setup.s1}"' in page(setup.s2)  # after the last one, from the top again
    assert post(setup.s1, decision="", note="Ask first", following=setup.s2).endswith(f"student={setup.s1}&show=all")  # only a note: it stays here
    assert "Ask first" in page(setup.s1) and "Take it back" not in page(setup.s1)
    assert post(setup.s1, decision="violation", note="Ask first", following=setup.s2).endswith(f"student={setup.s2}&show=all")
    assert "Take it back" in page(setup.s1) and 'name="following"' not in page(setup.s1)  # a decision that is changed stays here too
    assert 'name="following"' not in page(setup.s2)  # nobody else is undecided
    post(setup.s1, decision="", note="Ask first")
    assert rows(pool, "SELECT decision, note FROM decisions") == [{"decision": "", "note": "Ask first"}]


def test_one_button_is_black_and_the_stages_have_their_own_style(setup):
    tab = lambda at: setup.prof.get(f"{setup.exam}{at}", headers={"Accept": "text/html"}).text  # noqa: E731
    black = lambda at: re.findall(r'class="button main"[^>]*>([^<]*)<', tab(at))  # noqa: E731
    assert black("") == black("/students") == ["Review 3 flags"] and black("/results") == []
    for who, sid in ((setup.rev, setup.s1), (setup.rev, setup.s1), (setup.prof, setup.s2)):
        answer(who, sid, next(f for f in flags_of(who, sid) if not f["answer"]), "confirmed")
    assert black("") == black("/results") == []  # two students to decide about
    for sid in (setup.s1, setup.s2):
        setup.prof.post(f"/students/{sid}/decision", data={"decision": "violation"})
    assert black("") == black("/students") == black("/results") == ["Share"]
    static = pathlib.Path(review.__file__).parent / "static"
    assert len(re.findall(r"^\.path \{", (static / "style.css").read_text(), re.M)) == 1  # a second one made the stages a grey block
    assert " compact" in tab("") and " compact" not in setup.prof.get(f"{setup.exam}/review").text and " compact" in setup.rev.get("/").text and " compact" not in setup.rev.get(f"{setup.exam}/review").text

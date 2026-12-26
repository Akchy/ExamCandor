"""The same facts on every page: what a reviewer leaves out, doubts, marks and a stopped check. Made-up data."""

import re

from test_recordings import at_once, rows  # noqa: F401
from test_review import answer, flags_of, mails, mark, moment, separate, setup  # noqa: F401

PAGE = {"Accept": "text/html"}


def box(x, sid):
    return x.prof.get(f"{x.exam}/students/{sid}").text.split("<dialog")[1]


def test_what_is_left_out_is_said_everywhere_and_is_no_evidence(mails):
    f = flags_of(mails.rev, mails.s1)[0]
    ids = [p["id"] for p in f["pictures"]]
    answer(mails.rev, mails.s1, f, "confirmed", "reads", out=(1,), notes={ids[1]: "has not looked", ids[2]: "typing"})
    report = mails.prof.get(f"{mails.exam}/results").text
    assert "has not looked" not in report and "0:01:40 “typing”" in report and "“reads”" in report
    assert "Seen 4 times, 1 left out. Confirmed by rev." in report and re.findall(r'data-at="([\d.]+)"', report) == ["10.0", "100.0", "200.0"]  # not the one left out
    assert "Email (3)" in report
    assert "reads / 0:01:00, left out: has not looked / 0:01:40 typing" in mails.prof.get(f"{mails.exam}/flags.csv").text
    text = box(mails, mails.s1)
    assert "Seen 4 times, 1 left out, first at 0:00:10" in text and "0:01:00, left out: “has not looked”" in text and "0:01:40 “typing”" in text
    assert "Seen 1 time, first at 0:04:55" in text
    answer(mails.rev, mails.s1, flags_of(mails.rev, mails.s1)[0], "dismissed", "reads")
    assert "left out" not in box(mails, mails.s1)  # all of it is dismissed, so nothing is left out of the answer


def test_doubts_say_whose_they_are_and_the_button_leads_to_them(mails):
    page = lambda: mails.prof.get(mails.exam).text  # noqa: E731
    f = flags_of(mails.rev, mails.s1)
    answer(mails.rev, mails.s1, f[0], "unsure", "allowed?")
    assert ">Review flags</a>" in page() and "rev was not sure." in page()  # something is still to review
    answer(mails.rev, mails.s1, f[1], "dismissed")
    answer(mails.prof, mails.s2, flags_of(mails.prof, mails.s2)[0], "unsure")
    text = page()
    assert "2 flags need your view" in text and "rev was not sure about 1. You kept 1 for later." in text
    assert f'href="{mails.exam}/review?show=unsure">Look at 2 not sure</a>' in text and ">Review flags</a>" not in text
    answer(mails.prof, mails.s1, flags_of(mails.prof, mails.s1)[0], "confirmed")
    text = page()
    assert "1 flag you kept for later" in text and "You were not sure." in text and "rev was not sure" not in text
    answer(mails.prof, mails.s2, flags_of(mails.prof, mails.s2)[0], "dismissed")
    assert ">Open the review</a>" in page() and "not sure." not in page()
    assert "doubts" not in mails.rev.get(f"{mails.exam}/students").json()[0]


def test_marks_are_in_the_box_and_say_how_serious(setup, pool):
    with pool.connection() as c:
        c.execute("DELETE FROM moments WHERE video_id = %s", [setup.v3])
    assert "No flags. That does not prove" in box(setup, setup.s2) and "Marked by people" not in box(setup, setup.s2)
    assert mark(setup.prof, setup.s2, 1, 50, "suspicious", "<b>Phone").status_code == 200
    text = box(setup, setup.s2)
    assert "The AI model flagged nothing." in text and "Marked by people" in text and "“&lt;b&gt;Phone”" in text and "At 0:00:50, by prof" in text
    assert '<span class="pill amber">Suspicious</span>' in text
    text = setup.prof.get(f"{setup.exam}/results").text
    assert '<span class="pill amber">Suspicious</span>' in text and "Marked by a person" in text and 'class="mark"' in text


def test_the_review_page_hears_that_the_check_is_stopped(setup, pool):
    said = lambda: [s["stopped"] for s in setup.rev.get(f"{setup.exam}/students").json()]  # noqa: E731
    assert said() == [False]
    with pool.connection() as c:
        c.execute("UPDATE videos SET state = 'new' WHERE id = %s", [setup.v2])
        c.execute("UPDATE exams SET checking = false")
    assert said() == [True] and "the check is stopped" in setup.rev.get("/", headers=PAGE).text
    with pool.connection() as c:
        c.execute("UPDATE exams SET checking = true")
    assert said() == [False]


def test_unanswered_flags_have_one_name(setup):
    text = setup.prof.get(setup.exam).text
    assert '<span class="left">To review</span>' in text and "0 confirmed, 0 dismissed, 2 to review" in text
    assert '<option value="left">To review</option>' in setup.prof.get(f"{setup.exam}/students", headers=PAGE).text
    assert '<span class="pill blue">To review</span>' in box(setup, setup.s1)


def test_a_reviewed_student_with_something_confirmed_is_red(setup, pool):
    def bars():
        text = setup.prof.get(f"{setup.exam}/students", headers=PAGE).text
        return re.findall(r'class="bar (\w+)"', text[text.index('id="rows"'):])

    def decide(sid, what):
        assert setup.prof.post(f"/students/{sid}/decision", data={"decision": what}).status_code == 303
    first, second = flags_of(setup.rev, setup.s1)
    answer(setup.rev, setup.s1, first, "confirmed")
    assert bars() == ["blue", "blue"]  # the review is not finished
    answer(setup.rev, setup.s1, second, "unsure")
    assert bars() == ["blue", "blue"]
    answer(setup.prof, setup.s1, flags_of(setup.prof, setup.s1)[1], "dismissed")
    answer(setup.prof, setup.s2, flags_of(setup.prof, setup.s2)[0], "dismissed")
    assert bars() == ["red", "green"]
    decide(setup.s1, "no_action")
    text = setup.prof.get(f"{setup.exam}/students", headers=PAGE).text
    assert bars() == ["green", "green"] and "Your decision: No action" in text and "Red means that a person confirmed" in text
    decide(setup.s1, "violation")
    assert bars() == ["red", "green"] and "Your decision: Violation" in setup.prof.get(f"{setup.exam}/students", headers=PAGE).text
    with pool.connection() as c:
        c.execute("DELETE FROM moments WHERE video_id = %s", [setup.v3])
    assert bars() == ["red"]  # no flags, so no bar
    mark(setup.prof, setup.s2, 1, 50)
    assert bars() == ["red", "red"]  # a person saw something that the AI model missed

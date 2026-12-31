"""The page for superiors: a secret link that shows an exam's violations, and nothing else. Made-up data."""

import json
import re

import pytest

from conftest import SITE
from examcandor import logbook, pictures
from test_recordings import add, at_once, rows  # noqa: F401
from test_review import answer, flags_of, mark, moment, setup  # noqa: F401


def decide(x, sid, decision="violation", note=""):
    assert x.prof.post(f"/students/{sid}/decision", data={"decision": decision, "note": note}).status_code == 303


def link_of(x, days="14"):
    res = x.prof.post(f"{x.exam}/share", data={"days": days})
    assert res.status_code == 200
    return re.search(rf'value="{SITE}(/shared/[\w-]{{32,}})"', res.text)[1]


def shown(text):
    """What the page's script gets"""
    return json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', text, re.S)[1])


@pytest.fixture
def guilty(setup, pool):
    """Student 1 is a violation, with a left-out time and a note. Student 2 has something confirmed, and no action."""
    with pool.connection() as c:
        moment(c, setup.v1, 60, explanation="only a tab")
    f = flags_of(setup.rev, setup.s1)
    answer(setup.rev, setup.s1, f[0], "confirmed", "reviewers words", out=(1,), notes={f[0]["pictures"][1]["id"]: "has not looked"})
    answer(setup.rev, setup.s1, f[1], "dismissed")
    answer(setup.prof, setup.s2, flags_of(setup.prof, setup.s2)[0], "confirmed")
    decide(setup, setup.s1, note="<b>Spoke with the student.")
    decide(setup, setup.s2, "no_action", "secret note")
    return setup


def test_the_link_shows_the_violations_and_nothing_else(guilty, visitor):
    mark(guilty.rev, guilty.s1, note="Phone <i>on screen")
    res = visitor().get(link_of(guilty))
    text = res.text
    assert res.status_code == 200 and "Networks 1: violations" in text and "1 of 3 students" in text and "Decided by prof" in text
    assert "<b>Spoke" not in text and "<i>on" not in text  # what people typed cannot become part of the page
    [one] = shown(text)["students"]
    assert set(one) == {"number", "name", "note", "its", "videos"} and (one["number"], one["name"], one["note"]) == (1, "Ann One", "<b>Spoke with the student.")
    assert [(x["what"], x["at"], x["text"], x["marked"], bool(x["picture"])) for x in one["its"]] == [
        ("Email", 10, "x", False, True), ("Marked by a person", 400, "“Phone <i>on screen”", True, False)]
    assert one["videos"] == [{"id": guilty.v1, "start": 0, "length": 300}, {"id": guilty.v2, "start": 300, "length": 300}]
    for hidden in ("Bob Two", "Cy Three", "secret note", "Gemini", "has not looked", "only a tab", "reviewers words", ">rev<", "by rev", "<form", "/review", "/students", 'id="menu"'):
        assert hidden not in text, hidden
    for file in re.findall(r'(?:src|href)="(/static/[^"]+)"', text):  # without a login
        assert visitor().get(file).status_code == 200, file
    assert res.headers["x-robots-tag"] == "noindex, nofollow" and res.headers["cache-control"] == "no-store" and res.headers["referrer-policy"] == "no-referrer"


def test_the_page_follows_the_decisions(guilty, visitor):
    link = link_of(guilty)
    decide(guilty, guilty.s2)
    assert "2 of 3 students" in visitor().get(link).text and "Bob Two" in visitor().get(link).text
    decide(guilty, guilty.s1, "no_action")
    assert "Ann One" not in visitor().get(link).text


def test_only_the_pictures_on_the_page_can_be_seen(guilty, visitor, monkeypatch):
    def make(video, t, target):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"picture")
        return True
    monkeypatch.setattr(pictures, "make", make)
    link, client = link_of(guilty), visitor()
    page = shown(client.get(link).text)
    src = page["base"] + page["students"][0]["its"][0]["picture"]
    assert src.startswith(link) and client.get(src).content == b"picture"
    for v, t in ((guilty.v1, 60), (guilty.v1, 295), (guilty.v1, 11), (guilty.v3, 5), ("nothing", 10)):  # left out, dismissed, no flag, another student
        assert client.get(f"{link}/videos/{v}/picture?t={t}").status_code == 404
    assert client.get(src.replace(link, "/shared/" + "x" * 32)).status_code == 404
    for path in (f"/videos/{guilty.v1}", f"/videos/{guilty.v1}/picture?t=10", guilty.exam):  # the link opens nothing else
        res = client.get(path)
        assert res.status_code in (303, 404) and b"picture" not in res.content
    decide(guilty, guilty.s1, "no_action")
    assert client.get(src).status_code == 404


def test_only_the_recordings_of_these_students_can_be_watched(guilty, visitor, pool):
    link, client = link_of(guilty), visitor()
    for v in (guilty.v1, guilty.v2):  # the whole recording, also a video with nothing in it
        at = f"{link}/videos/{v}"
        res = client.get(at, headers={"range": "bytes=0-3"})
        assert res.status_code == 206 and res.content == guilty.prof.get(f"/videos/{v}").content[:4] and res.headers["cache-control"] == "no-store"
    for v in (guilty.v3, "nothing"):
        assert client.get(f"{link}/videos/{v}").status_code == 404
    assert client.get(f"/shared/{'x' * 43}/videos/{guilty.v1}").status_code == 404 and client.get(f"/videos/{guilty.v1}").status_code == 303
    got = rows(pool, "SELECT user_id, detail FROM log WHERE action = 'shared recording watched'")
    assert got == [{"user_id": None, "detail": {"student": 1}}]  # once an hour for a student
    decide(guilty, guilty.s2)
    client.get(link), client.get(f"{link}/videos/{guilty.v3}")
    with pool.connection() as c:
        assert any("somebody with the link | shared recording watched" in x and "student 2 “Bob Two”" in x for x in logbook.full(c))
    text = guilty.admin.get("/log", params={"who": "link"}).text
    assert text.count("Watched a shared recording") == 1 and not re.search("tudent [12]", text.split('id="log"')[1]) and "Logged in" not in text.split('id="log"')[1] and "Ann One" not in text
    assert "Watched a shared" not in guilty.admin.get("/log", params={"who": "link", "q": "student 1"}).text
    decide(guilty, guilty.s1, "no_action")
    assert client.get(at).status_code == 404
    decide(guilty, guilty.s1)
    assert client.get(at).status_code == 200
    guilty.prof.post(f"{guilty.exam}/share/stop")
    assert client.get(at).status_code == 404


def test_a_link_ends(guilty, visitor, pool, person):
    works = lambda link: visitor().get(link).status_code == 200  # noqa: E731
    first = link_of(guilty)
    second = link_of(guilty, "7")
    assert not works(first) and works(second)  # a new link ends the old one
    res = visitor().get(first)
    assert res.status_code == 404 and "This link no longer works" in res.text and "Networks" not in res.text
    with pool.connection() as c:
        c.execute("UPDATE shares SET until = now() - interval '1 second'")
    assert not works(second) and "Shared until" not in guilty.prof.get(f"{guilty.exam}/results").text
    third = link_of(guilty)
    assert guilty.prof.post(f"{guilty.exam}/share/stop").status_code == 303 and not works(third)
    link = link_of(guilty)
    with pool.connection() as c:
        c.execute("UPDATE users SET active = false WHERE id = %s", [guilty.prof.uid])
    assert not works(link)  # whoever shared it has no account any more
    with pool.connection() as c:
        c.execute("UPDATE users SET active = true WHERE id = %s", [guilty.prof.uid])
        c.execute("UPDATE exam_professors SET user_id = %s", [guilty.outsider.uid])
    assert not works(link)  # another professor took the exam over, and has not shared it
    with pool.connection() as c:
        c.execute("UPDATE exam_professors SET user_id = %s", [guilty.prof.uid])
    assert works(link)
    guilty.prof.post(f"{guilty.exam}/delete", data={"name": "Networks 1"})
    assert not works(link)
    guilty.prof.post(f"{guilty.exam}/undo")
    assert works(link)
    guilty.prof.post(f"{guilty.exam}/delete", data={"name": "Networks 1"})
    guilty.admin.post(f"/deleted/{guilty.exam.split('/')[-1]}/back")
    assert not works(link) and not rows(pool, "SELECT 1 FROM shares") and guilty.prof.get(guilty.exam).status_code == 200


def test_deleting_the_exam_stops_all_that_is_behind_the_link(guilty, visitor, monkeypatch):
    """The page, and the recordings and pictures of a page that is still open. The same if an admin deletes it"""
    def make(video, t, target):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"picture")
        return True
    monkeypatch.setattr(pictures, "make", make)
    eid = guilty.exam.split("/")[-1]
    for who, delete, undo in ((guilty.prof, f"{guilty.exam}/delete", f"{guilty.exam}/undo"), (guilty.admin, f"/current/{eid}/delete", f"/deleted/{eid}/undo")):
        link = link_of(guilty)
        page = shown(visitor().get(link).text)
        its = (link, f"{link}/videos/{guilty.v1}", page["base"] + page["students"][0]["its"][0]["picture"])
        assert [visitor().get(at).status_code for at in its] == [200] * 3
        assert who.post(delete, data={"name": "Networks 1"}).status_code == 303
        assert [visitor().get(at).status_code for at in its] == [404] * 3
        assert "This link no longer works" in visitor().get(link).text
        who.post(undo)
        assert visitor().get(link).status_code == 200


def test_nothing_can_be_changed_with_the_link(guilty, visitor):
    link = link_of(guilty)
    for verb in ("POST", "PUT", "DELETE", "PATCH"):
        assert visitor().request(verb, link).status_code in (401, 403, 405)


def test_who_may_share_and_what_is_kept(guilty, visitor, pool):
    page = lambda: guilty.prof.get(f"{guilty.exam}/results").text  # noqa: E731
    assert "Share the results" in page() and "Shared until" not in page()
    for client in (guilty.rev, guilty.other, guilty.outsider, guilty.admin):
        assert client.get(f"{guilty.exam}/share").status_code == client.get(f"{guilty.exam}/shared").status_code == 404
        assert client.post(f"{guilty.exam}/share", data={"days": "7"}).status_code == client.post(f"{guilty.exam}/share/stop").status_code == 404
    for bad in ("0", "8", "365", "-1", "x"):
        assert guilty.prof.post(f"{guilty.exam}/share", data={"days": bad}).status_code == 400
    assert not rows(pool, "SELECT 1 FROM shares")
    text = guilty.prof.get(f"{guilty.exam}/share").text
    assert "with the 1 student you decided is a violation" in text and "not decided yet" not in text
    link = link_of(guilty)
    token = link.split("/")[-1]
    assert token not in str(rows(pool, "SELECT * FROM shares") + rows(pool, "SELECT * FROM log"))  # a copy of the database opens nothing
    layer = lambda: guilty.prof.get(f"{guilty.exam}/share").text  # noqa: E731
    assert token not in page() + layer() and "Shared until" in page() and "Not opened yet" in layer()
    preview = guilty.prof.get(f"{guilty.exam}/shared").text
    assert "Ann One" in preview and "Bob Two" not in preview and "Back to the results" in preview and "Not opened yet" in layer()
    visitor().get(link), visitor().get(link)
    assert "Opened 2 times" in layer()
    assert len(rows(pool, "SELECT 1 FROM log WHERE action = 'shared results opened'")) == 1  # once an hour
    assert rows(pool, "SELECT 1 FROM log WHERE action = 'results shared' AND user_id = %s", guilty.prof.uid)


def test_sharing_warns_and_needs_a_violation(setup):
    answer(setup.rev, setup.s1, flags_of(setup.rev, setup.s1)[0], "confirmed")
    assert "Share the results" not in setup.prof.get(f"{setup.exam}/results").text
    assert setup.prof.post(f"{setup.exam}/share", data={"days": "7"}).status_code == 400
    answer(setup.prof, setup.s2, flags_of(setup.prof, setup.s2)[0], "confirmed")
    decide(setup, setup.s1)
    assert "1 student is not decided yet" in setup.prof.get(f"{setup.exam}/share").text


def test_every_tab_but_settings_can_share(guilty):
    tab = lambda at: guilty.prof.get(f"{guilty.exam}{at}", headers={"Accept": "text/html"}).text  # noqa: E731
    button = lambda at: re.search(r'<a [^>]*id="sharing"[^>]*>([^<]*)</a>', tab(at))  # noqa: E731
    for at in ("", "/students", "/results"):
        assert button(at)[1] == "Share" and "data-box" in button(at)[0]
    link_of(guilty)
    for at in ("", "/students", "/results"):
        assert button(at)[1].startswith("Shared until ") and "main" not in button(at)[0] and "Stop sharing" not in tab(at)
    assert not button("/setup")
    decide(guilty, guilty.s1, "no_action")
    assert button("")[1].startswith("Shared until ")  # the link still opens, so it can still be stopped
    guilty.prof.post(f"{guilty.exam}/share/stop")
    assert not any(map(button, ("", "/students", "/results")))


def test_the_layer_shows_the_link_that_works_now(guilty):
    layer = lambda more="": guilty.prof.get(f"{guilty.exam}/share{more}").text.split("<dialog")[1]  # noqa: E731
    assert "They see" in layer() and "They see" in layer("?new=1")
    link_of(guilty)
    assert "Stop sharing" in layer() and "Not opened yet" in layer() and "See what they see" in layer() and "Make a new link?" not in layer()
    assert "Make a new link?" in layer("?new=1") and "Stop sharing" not in layer("?new=1")
    decide(guilty, guilty.s1, "no_action")
    assert "Stop sharing" in layer() and "?new=1" not in layer()  # nothing to make a new link for

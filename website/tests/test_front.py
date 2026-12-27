"""The public first page: the only page that everybody can open."""

import html
import json
import re

import pytest

from examcandor import mail
from examcandor.app import HERE, create_app
from fastapi.testclient import TestClient
from conftest import SITE
from test_recordings import at_once  # noqa: F401
from test_review import setup  # noqa: F401


def test_a_visitor_sees_it_with_everything_it_needs(visitor):
    client = visitor()
    res = client.get("/")
    assert res.status_code == 200 and "watch 400 hours." in res.text and 'href="/login"' in res.text
    style = (HERE / "static" / "front.css").read_text()
    needs = set(re.findall(r'(?:src|href)="(/static/[^"]+)"', res.text)) | {f"/static/{x}" for x in re.findall(r"url\(([\w.]+)\)", style)}
    assert {"/static/front.js", "/static/front.css", "/static/display.woff2", "/static/inter.woff2"} <= needs
    assert all(client.get(x).status_code == 200 for x in needs)


def test_it_keeps_the_rules_against_foreign_code(visitor):
    """The browser refuses styles and scripts inside the page, and anything from another website."""
    res = visitor().get("/")
    script = (HERE / "static" / "front.js").read_text()
    assert "style-src 'self'; img-src 'self'" in res.headers["content-security-policy"]
    assert " style=" not in res.text + script and "<style" not in res.text and "<script>" not in res.text
    assert "http://" not in res.text + script and "https://" not in res.text + script and "data:" not in script


def test_a_phone_gets_the_short_texts_and_a_place_for_the_owl(visitor):
    """On a phone front.js puts the owl over the edge of these two pictures, and the styles keep room for it there."""
    page = visitor().get("/").text
    script, style = [(HERE / "static" / f"front.{x}").read_text() for x in ("js", "css")]
    phone = style[style.index("@media (max-width:860px)"):]
    assert page.count('class="more"') == 4 and ".more { display:none; }" in phone
    assert 'class="wipe"' in page and 'id="scene"' in page and ".wipe, #scene { margin-top:" in phone
    assert '$(".wipe")' in script and '$("#scene")' in script and "innerWidth > 860" in script


def test_the_sliders_say_how_long_a_check_takes(visitor):
    page = visitor().get("/").text
    hours = json.loads(html.unescape(re.search(r'data-hours="([^"]*)"', page)[1]))
    assert list(hours) == ["50", "75", "100", "150", "200", "250", "300"] and hours["200"] == {"5": "17", "10": "11", "15": "8", "20": "7"}
    assert hours["100"]["5"] == "8.5" and '<span id="hours">17</span>' in page and "approximate guess" in page
    assert all(re.fullmatch(r"\d+(\.5)?", h) for x in hours.values() for h in x.values())  # the large letters have only digits and a point
    assert "67%" not in page  # how many flags are still found: nobody has reviewed those


def test_it_shows_nothing_of_the_exams(setup, visitor):  # noqa: F811
    before = visitor().get("/").text
    assert "Networks 1" not in before and "Ann One" not in before
    assert "Networks 1" in setup.prof.get("/").text and "watch 400 hours." not in setup.prof.get("/").text


def test_who_is_logged_in_never_gets_it(visitor, pool):
    from examcandor import accounts
    with pool.connection() as c:
        first = accounts.create_user(c, "new.person", "professor")
    client = visitor()
    client.post("/login", data={"username": "new.person", "password": first})
    assert client.get("/").headers["location"] == "/password"
    client.post("/logout")
    assert client.get("/").status_code == 200 and visitor().post("/").status_code == 401


def test_the_demo_button_needs_an_address(pool, data, visitor):
    assert "mailto:" not in visitor().get("/").text and "Tell us about your exam." not in visitor().get("/").text
    client = TestClient(create_app(pool, [SITE], data, demo="demo@example.edu"), base_url=SITE)
    assert client.get("/").text.count('href="mailto:demo@example.edu?') == 3 and "Tell us about your exam." in client.get("/").text
    assert mail.demo_address({}) == "" and mail.demo_address({"DEMO_EMAIL": " Demo@Example.edu "}) == "demo@example.edu"
    with pytest.raises(SystemExit):
        mail.demo_address({"DEMO_EMAIL": 'x" onclick="y'})

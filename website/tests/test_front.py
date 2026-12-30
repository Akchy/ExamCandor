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
    assert "mailto:" not in visitor().get("/").text and "Or write to" not in visitor().get("/").text
    client = TestClient(create_app(pool, [SITE], data, demo="demo@example.edu"), base_url=SITE)
    assert client.get("/").text.count('href="mailto:demo@example.edu?') == 3 and 'id="mail">demo@example.edu<' in client.get("/").text
    assert client.get("/").text.count("&amp;body=Number%20of%20students") == 3
    assert mail.demo_address({}) == "" and mail.demo_address({"DEMO_EMAIL": " Demo@Example.edu "}) == "demo@example.edu"
    with pytest.raises(SystemExit):
        mail.demo_address({"DEMO_EMAIL": 'x" onclick="y'})


def test_browsers_keep_the_public_files_and_nothing_else(visitor, person):
    client = visitor()
    for name, rule in (("front.js", "no-cache"), ("front.css", "no-cache"), ("display.woff2", "public, max-age=2592000"), ("owl.webp", "public, max-age=2592000")):
        res = client.get(f"/static/{name}")
        assert res.status_code == 200 and res.headers["cache-control"] == rule
        assert client.get(f"/static/{name}", headers={"If-None-Match": res.headers["etag"]}).status_code == 304
    assert client.get("/static/front.js").headers["content-encoding"] == "gzip"
    prof = person("prof", "professor")
    for res in (client.get("/"), client.get("/login"), client.get("/static/review.js"), prof.get("/"), prof.get("/static/review.js")):
        assert res.headers["cache-control"] == "no-store"
    assert "content-encoding" not in prof.get("/").headers  # pages with data are never compressed


def test_a_slow_device_gets_a_picture_of_the_owl(visitor):
    """Only then is it loaded, so the page itself does not name it."""
    script = (HERE / "static" / "front.js").read_text()
    assert '"/static/owl.webp"' in script and "owl.webp" not in visitor().get("/").text
    assert "if (!paint) freeze();" in script and "crawl >= 5 || heavy" in script


def test_it_says_where_the_recordings_are_and_answers_plainly(visitor):
    page = visitor().get("/").text
    assert "The recordings stay home." in page and "outside AI service" in page and "No. It can miss a moment" in page
    assert page.count("<details") == 3 and "cost?" not in page


def test_the_button_in_the_header_does_not_move_over_log_in():
    assert 'leaning = $$(".part .btn")' in (HERE / "static" / "front.js").read_text()

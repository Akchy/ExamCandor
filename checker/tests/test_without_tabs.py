"""Leaving out moments flagged only for a name in a background tab."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import without_tabs as w  # noqa: E402

NAMES = w.parse_blocklist("button: ask gemini\nemail: gmail\nchatgpt: chatgpt")


def frame(t, rule=w.BY_NAME, **seen):
    return {"t": t, "analysis": seen, "decision": {"classification": "violation", "rule": rule, "tag": "email"}}


def test_only_a_background_tab_is_left_out():
    assert w.only_a_tab(frame(0, browser_tabs=["Gmail"], windows=[{"app": "Firefox", "title": "Docs"}]), NAMES)
    assert not w.only_a_tab(frame(0, browser_tabs=["Gmail"], windows=[{"app": "Chrome", "title": "Gmail"}]), NAMES)
    assert not w.only_a_tab(frame(0, browser_tabs=["Gmail"], urls=["chatgpt.com"]), NAMES)
    assert not w.only_a_tab(frame(0, rule="3", browser_tabs=["Gmail"]), NAMES)  # the judging model decided
    assert not w.only_a_tab(frame(0), NAMES)  # flagged for something other than a name, such as an AI Overview


def test_the_rest_of_the_flag_stays():
    report = {"chunks": [{"file": "a", "index": 0, "offset": 0.0, "status": "done"},
                         {"file": "b", "index": 1, "offset": 300.0, "status": "pending"}]}
    results = {"a": {"frames": [frame(0, browser_tabs=["Gmail"]), frame(5, urls=["gmail"]), frame(100, browser_tabs=["Gmail"])]}}
    assert [(f["start"], f["frame_count"]) for f in w.flags(report, results, NAMES, 5, 2, tabs=True)] == [(0, 2), (100, 1)]
    assert [(f["start"], f["frame_count"]) for f in w.flags(report, results, NAMES, 5, 2, tabs=False)] == [(5, 1)]

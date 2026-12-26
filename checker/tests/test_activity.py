"""The activity log file."""

import logging

from examreview.activity import ActivityLog


def _actions(entries):
    return [e["action"] for e in entries]


def test_newest_first_and_filtered(tmp_path):
    log = ActivityLog(tmp_path / "activity.jsonl")
    assert log.entries() == []
    log.add("A", exam_id="e1", exam_name="Midterm", student="Alice", detail="d", note="new", old_note="old")
    log.add("B", exam_id="e2")
    assert _actions(log.entries()) == ["B", "A"]
    (entry,) = log.entries("e1")
    assert entry.pop("at").endswith("+00:00")
    assert entry == {"action": "A", "exam_id": "e1", "exam_name": "Midterm", "student": "Alice",
                     "detail": "d", "note": "new", "old_note": "old"}


def test_torn_and_damaged_lines(tmp_path):
    path = tmp_path / "activity.jsonl"
    path.write_bytes(b'not json\n[1]\n\xff\xfe\n{"act')
    log = ActivityLog(path)
    log.add("A")
    assert _actions(log.entries()) == ["A"]


def test_write_failure_is_swallowed(tmp_path, caplog):
    log = ActivityLog(tmp_path)  # a folder: can't be written or read
    with caplog.at_level(logging.ERROR):
        log.add("A")
    assert log.entries() == []
    assert any(r.levelno == logging.ERROR for r in caplog.records)

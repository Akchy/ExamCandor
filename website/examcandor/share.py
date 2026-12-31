"""Sharing an exam's violations with superiors: a page that can only be read, behind a secret link that ends.

Whoever has the link needs no login, so everything it gives out is chosen here: the students the professor decided are a violation,
what was confirmed about them with pictures, their whole recordings (the user, 26 December 2026), and the professor's note. No reviewers and no
other students."""

import secrets

from . import exams, review
from .accounts import Problem, _hash
from .db import log

DAYS = (7, 14, 30)
WORKS = ("FROM shares x JOIN exams e ON e.id = x.exam_id JOIN users u ON u.id = x.user_id "
         "WHERE x.until > now() AND u.active AND EXISTS (SELECT 1 FROM exam_professors p WHERE p.exam_id = e.id AND p.user_id = x.user_id) AND e.files = 'ready' AND e.deleted_at IS NULL")


def make(c, user: dict, exam: dict, days: int) -> str:
    """The secret part of a new link. The old link ends."""
    if days not in DAYS:
        raise Problem("Choose how long the link works.")
    if not _guilty(c, exam["id"]):
        raise Problem("There is nothing to share: no student is decided to be a violation.")
    token = secrets.token_urlsafe(32)
    c.execute("DELETE FROM shares WHERE exam_id = %s", [exam["id"]])
    c.execute("INSERT INTO shares (exam_id, token_hash, user_id, until) VALUES (%s, %s, %s, now() + make_interval(days => %s))",
              [exam["id"], _hash(token), user["id"], days])
    log(c, user["id"], "results shared", exam["id"], days=days)
    return token


def stop(c, user: dict, exam_id: str) -> None:
    if c.execute("DELETE FROM shares WHERE exam_id = %s", [exam_id]).rowcount:
        log(c, user["id"], "sharing stopped", exam_id)


def current(c, exam_id: str) -> dict | None:
    """{until, opened, opened_at} of the link that works now"""
    return c.execute(f"SELECT x.until, x.opened, x.opened_at {WORKS} AND e.id = %s", [exam_id]).fetchone()


def behind(c, token: str) -> dict | None:
    """The exam that this link shows, with until. None if the link ended or never was one."""
    return c.execute(f"SELECT e.*, {exams.PROFESSORS}, x.until {WORKS} AND x.token_hash = %s", [_hash(token)]).fetchone()


def opened(c, exam_id: str) -> None:
    before = c.execute("SELECT opened_at > now() - interval '1 hour' AS lately FROM shares WHERE exam_id = %s FOR UPDATE", [exam_id]).fetchone()
    if not before:
        return   # it was stopped at this moment
    c.execute("UPDATE shares SET opened = opened + 1, opened_at = now() WHERE exam_id = %s", [exam_id])
    if not before["lately"]:
        log(c, None, "shared results opened", exam_id)


def watched(c, exam_id: str, s: dict) -> None:
    """The player asks for a video in many parts, so it is logged at most once an hour for each student. The admin's page leaves out whose it was."""
    if not c.execute("SELECT 1 FROM log WHERE subject = %s AND user_id IS NULL AND action = 'shared recording watched' AND at > now() - interval '1 hour'",
                     [s["id"]]).fetchone():
        log(c, None, "shared recording watched", exam_id, s["id"], student=s["number"])


def _guilty(c, exam_id: str) -> list[dict]:
    """The students who are a violation"""
    return c.execute("SELECT s.id, s.number, s.name, d.note FROM students s JOIN decisions d ON d.student_id = s.id "
                     "WHERE s.exam_id = %s AND d.decision = 'violation' ORDER BY s.number", [exam_id]).fetchall()


def whose(c, exam_id: str, video_id: str) -> dict | None:
    """The student in this video, if people with the link may watch it: a violation, like everybody on the page"""
    owner = c.execute("SELECT student_id FROM videos WHERE id = %s", [video_id]).fetchone()
    return next((s for s in _guilty(c, exam_id) if owner and s["id"] == owner["student_id"]), None)


def _seen(c, exam: dict, s: dict) -> dict:
    """One student: the videos, and every time something was confirmed or marked. Times are in seconds of the exam."""
    found = review.report(c, exam, s)
    its = [{"what": f["name"], "at": p["start"], "length": p["duration"], "text": p["explanation"], "marked": False, "picture": review.picture_url(p)}
           for f in found["flags"] for p in f["sure"]]
    its += [{"what": "Marked by a person", "at": m["start"], "length": 0, "text": f"“{m['note']}”", "marked": True, "picture": ""} for m in found["marks"]]
    return {"number": s["number"], "name": s["name"], "note": s["note"], "its": sorted(its, key=lambda x: x["at"]),
            "videos": review.timeline(c, exam["id"], s["id"])}


def results(c, exam: dict) -> dict:
    """All that the page shows"""
    return {"students": [_seen(c, exam, s) for s in _guilty(c, exam["id"])],
            "total": c.execute("SELECT count(*) AS n FROM students WHERE exam_id = %s", [exam["id"]]).fetchone()["n"]}


def may_see(c, exam: dict, video_id: str, t: float) -> bool:
    """Is this one of the pictures on the page?"""
    s = whose(c, exam["id"], video_id)
    return bool(s) and any(x["picture"] == review.url(video_id, t) for x in _seen(c, exam, s)["its"])

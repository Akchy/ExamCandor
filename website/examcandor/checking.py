"""Starting and stopping the check of an exam, and the queue the worker takes videos from."""

import hashlib
import secrets

from psycopg.types.json import Jsonb

from .accounts import Problem
from .db import log

TRIES = 3
A_MINUTE = 5.2  # videos checked per minute on two GPUs, from the full run of December 2026
# One picture every this many seconds: how much of the time that takes, and the percentage of the flags that still have a picture, both against
# one every 5. Calculated from the pictures and flags of the full run of 26-27 December 2026, not measured. See "How often to look" in docs/results.md.
EVERY = {5: (1, 100), 10: (0.64, 67), 15: (0.48, 50), 20: (0.40, 42)}
A_STUDENT = 4795 / 183  # videos, in the same run: about 2 hours of recording
LIMIT = 15  # hours: the goal for one exam (the user)
STUDENTS = (50, 75, 100, 150, 200, 250, 300)  # what the professor can compare
LOST = "3 minutes"  # a worker that has been silent this long is gone


def rules_key(rules: str, blocked: str) -> str:
    return hashlib.sha256(f"{rules.strip()}\0{blocked.strip()}".encode()).hexdigest()[:16]


# For the professor

def order(c, user: dict, exam: dict, what: str) -> None:
    if exam["files"] != "ready" and not (exam["files"] == "uploading" and what in ("start", "stop")):
        raise Problem("Add recordings first.")  # during the upload, "start" means: when it is finished. claim() waits for that
    if what not in ("start", "stop", "again"):
        raise Problem("Choose what to do.")
    if what == "stop":
        c.execute("UPDATE exams SET checking = false WHERE id = %s", [exam["id"]])
    else:
        states = ["failed"] if what == "start" else ["failed", "done"]
        c.execute("UPDATE videos v SET state = 'new', tries = 0, error = NULL FROM students s WHERE s.id = v.student_id AND "
                  "s.exam_id = %s AND v.state = ANY(%s) AND (v.state = 'failed' OR v.rules_key <> %s)",
                  [exam["id"], states, rules_key(exam["rules"], exam["blocked"])])
        c.execute("UPDATE exams SET checking = true, started_at = now() WHERE id = %s", [exam["id"]])
    n = c.execute("SELECT count(*) AS videos, count(*) FILTER (WHERE v.state = 'new') AS left, count(*) FILTER (WHERE v.state = 'done') AS done "
                  "FROM videos v JOIN students s ON s.id = v.student_id WHERE s.exam_id = %s", [exam["id"]]).fetchone()
    about = {"waits": True} if exam["files"] != "ready" else {"done": n["done"], "videos": n["videos"]} if what == "stop" else {"videos": n["left"]}
    log(c, user["id"], {"start": "checking started", "stop": "checking stopped", "again": "checking again"}[what], exam["id"], **about)


def _note_finished(c) -> None:
    """Put exams whose check has come to its end into the log, once for each start, with the time of the last video."""
    for e in c.execute("SELECT e.id, e.started_at, count(*) AS videos, count(*) FILTER (WHERE v.state = 'failed') AS failed, "
                       "greatest(coalesce(max(v.finished_at), now()), e.started_at) AS at FROM exams e JOIN students s ON s.exam_id = e.id "
                       "JOIN videos v ON v.student_id = s.id WHERE e.checking AND e.deleted_at IS NULL AND e.files = 'ready' AND e.started_at IS NOT NULL AND NOT EXISTS "
                       "(SELECT 1 FROM log l WHERE l.exam_id = e.id AND l.action = 'checking finished' AND l.at >= e.started_at) "
                       "GROUP BY e.id HAVING bool_and(v.state IN ('done', 'failed'))").fetchall():
        log(c, None, "checking finished", e["id"], at=e["at"], videos=e["videos"], failed=e["failed"],
            minutes=round((e["at"] - e["started_at"]).total_seconds() / 60))


def progress(c, exam: dict) -> dict:
    p = c.execute(
        "SELECT count(*) AS total, count(*) FILTER (WHERE v.state = 'new') AS waiting, "
        "count(*) FILTER (WHERE v.state = 'running') AS running, count(*) FILTER (WHERE v.state = 'done') AS done, "
        "count(*) FILTER (WHERE v.state = 'failed') AS failed, "
        "count(*) FILTER (WHERE v.state = 'done' AND v.rules_key <> %s) AS old_rules, "
        "count(*) FILTER (WHERE v.finished_at > greatest(e.started_at, now() - interval '15 minutes')) AS recent, "
        "extract(epoch FROM least(now() - min(e.started_at), interval '15 minutes'))::float AS recent_s "
        "FROM videos v JOIN students s ON s.id = v.student_id JOIN exams e ON e.id = s.exam_id WHERE e.id = %s",
        [rules_key(exam["rules"], exam["blocked"]), exam["id"]]).fetchone()
    w = c.execute("SELECT seen_at > now() - interval '1 minute' AS here, model_ok FROM worker").fetchone()
    p["worker"] = "gone" if not w or not w["here"] else "ok" if w["model_ok"] else "no model"
    left = p["waiting"] + p["running"]
    p["state"] = ("stopping" if p["running"] else "stopped" if left else "finished") if not exam["checking"] else \
        "checking" if left else "finished"
    if p["state"] == "stopped" and not (p["done"] or p["failed"]):
        p["state"] = "not started"
    p["minutes_left"] = round(left * p["recent_s"] / p["recent"] / 60) if p["recent"] >= 5 and p["state"] == "checking" else None
    p["errors"] = c.execute("SELECT v.error, count(*) AS n FROM videos v JOIN students s ON s.id = v.student_id "
                            "WHERE s.exam_id = %s AND v.state = 'failed' GROUP BY 1 ORDER BY 2 DESC", [exam["id"]]).fetchall()
    return p


def _hours(h: float) -> str:
    """Halves below 10. More would look exact."""
    half = round(h * 2)
    return f"{h:.0f}" if h >= 10 else f"{half // 2 or ''}{'½' if half % 2 else ''}"


def _minutes(videos: float, every: int) -> float:
    return videos / A_MINUTE * EVERY[every][0] + 5  # the model needs a moment to start


def estimate(videos: float, every: int = 5) -> str:
    minutes = _minutes(videos, every)
    return f"about {_hours(minutes / 60)} hours" if minutes >= 150 else "about 1 to 2 hours" if minutes >= 70 else f"about {max(10, round(minutes, -1)):.0f} minutes"


def _choices(videos: float) -> dict:
    """takes: {seconds: how long}. fits: the most thorough choice that takes at most LIMIT hours, rounded as people see them"""
    return {"takes": {s: estimate(videos, s) for s in EVERY}, "fits": next((s for s in EVERY if round(_minutes(videos, s) / 60) <= LIMIT), None)}


def compare(videos: int) -> dict:
    """What the sliders of a new exam show. exam: for its own videos, if it has any. students: for other numbers of students"""
    return {"kept": {s: kept for s, (_, kept) in EVERY.items()}, "limit": LIMIT, "exam": _choices(videos) if videos else None,
            "students": {n: _choices(n * A_STUDENT) for n in STUDENTS}}


def public() -> dict:
    """{students: {seconds: hours}} for the sliders on the public first page. Its large letters have no ½"""
    return {n: {s: _hours(_minutes(n * A_STUDENT, s) / 60).replace("½", ".5") for s in EVERY} for n in STUDENTS}


def busy(c, exam_id: str) -> bool:
    """Is a worker still using this exam's files?"""
    return bool(c.execute("SELECT 1 FROM videos v JOIN students s ON s.id = v.student_id WHERE s.exam_id = %s AND "
                          "v.state = 'running' AND v.beat_at > now() - %s::interval LIMIT 1", [exam_id, LOST]).fetchone())


# For the worker

def claim(pool) -> dict | None:
    """Take the next video. The exam with the fewest videos being checked goes first, so exams take turns."""
    with pool.connection() as c:
        c.execute("SELECT pg_advisory_xact_lock(4)")
        c.execute("UPDATE videos SET state = CASE WHEN tries >= %s THEN 'failed' ELSE 'new' END, claim = NULL, "
                  "error = 'The checking program stopped while it was working on this video.' "
                  "WHERE state = 'running' AND beat_at < now() - %s::interval", [TRIES, LOST])
        exam = c.execute(
            "SELECT e.id, e.source, e.rules, e.blocked, e.every FROM exams e JOIN students s ON s.exam_id = e.id JOIN videos v ON v.student_id = s.id "
            "WHERE e.checking AND e.deleted_at IS NULL AND e.files = 'ready' GROUP BY e.id HAVING count(*) FILTER (WHERE v.state = 'new') > 0 "
            "ORDER BY count(*) FILTER (WHERE v.state = 'running'), e.started_at LIMIT 1").fetchone()
        if not exam:
            return None
        job = c.execute("SELECT v.id, v.suffix, v.original, v.bytes FROM videos v JOIN students s ON s.id = v.student_id WHERE s.exam_id = %s "
                        "AND v.state = 'new' ORDER BY s.number, v.position LIMIT 1", [exam["id"]]).fetchone()
        token = secrets.token_hex(8)
        c.execute("UPDATE videos SET state = 'running', tries = tries + 1, claim = %s, beat_at = now() WHERE id = %s",
                  [token, job["id"]])
        return {**job, "claim": token, "exam_id": exam["id"], "source": exam["source"], "rules": exam["rules"], "blocked": exam["blocked"], "every": exam["every"]}


def wanted(pool) -> bool:
    """Is there anything to check, or being checked?"""
    with pool.connection() as c:
        return bool(c.execute("SELECT 1 FROM videos v JOIN students s ON s.id = v.student_id JOIN exams e ON e.id = s.exam_id "
                              "WHERE v.state = 'running' OR (v.state = 'new' AND e.checking AND e.deleted_at IS NULL AND e.files = 'ready') LIMIT 1").fetchone())


def beat(pool, claims: list[str], model_ok: bool) -> set[str]:
    """Say that these are still being worked on. Returns those that may go on; the rest were stopped."""
    with pool.connection() as c:
        c.execute("INSERT INTO worker (seen_at, model_ok) VALUES (now(), %(ok)s) ON CONFLICT (one) DO UPDATE SET "
                  "seen_at = now(), model_ok = %(ok)s", {"ok": model_ok})
        _note_finished(c)
        return {r["claim"] for r in c.execute(
            "UPDATE videos v SET beat_at = now() FROM students s JOIN exams e ON e.id = s.exam_id WHERE s.id = v.student_id "
            "AND v.claim = ANY(%s) AND v.state = 'running' RETURNING v.claim, e.checking AND e.deleted_at IS NULL AS checking", [claims]) if r["checking"]}


def text(value) -> str:
    """Text from the model, without the few characters the database cannot store."""
    return str(value if value is not None else "").encode("utf-8", "replace").decode().replace("\0", "")


def save(c, video_id: str, result: dict, key: str, finished_at=None) -> None:
    """result: {"duration": seconds, "moments": [{t, severity, tag, rule, explanation, evidence}]}"""
    c.execute("DELETE FROM moments WHERE video_id = %s", [video_id])
    with c.cursor() as cur:
        cur.executemany("INSERT INTO moments VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING", [
            [video_id, m["t"], m["severity"], text(m["tag"])[:40] or "flagged", text(m["rule"]), text(m["explanation"]),
             Jsonb([text(e) for e in m["evidence"]])] for m in result["moments"]])
    c.execute("UPDATE videos SET state = 'done', claim = NULL, error = NULL, duration = %s, rules_key = %s, "
              "finished_at = coalesce(%s, now()) WHERE id = %s", [result["duration"], key, finished_at, video_id])


def done(pool, job: dict, result: dict) -> None:
    with pool.connection() as c:
        if c.execute("SELECT 1 FROM videos WHERE id = %s AND claim = %s FOR UPDATE", [job["id"], job["claim"]]).fetchone():
            save(c, job["id"], result, rules_key(job["rules"], job["blocked"]))


def give_back(pool, job: dict) -> None:
    """Not the video's fault, so this try does not count."""
    with pool.connection() as c:
        c.execute("UPDATE videos SET state = 'new', tries = tries - 1, claim = NULL WHERE id = %s AND claim = %s",
                  [job["id"], job["claim"]])


def failed(pool, job: dict, why: str, final: bool = False) -> None:
    with pool.connection() as c:
        c.execute("UPDATE videos SET state = CASE WHEN tries >= %s OR %s THEN 'failed' ELSE 'new' END, claim = NULL, "
                  "error = %s WHERE id = %s AND claim = %s", [TRIES, final, why, job["id"], job["claim"]])

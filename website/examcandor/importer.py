"""Bring the results of a full run made with checker/ into an exam, so it need not be checked again. Prints counts only."""

import json
from pathlib import Path

from . import checking
from .accounts import Problem
from .db import log

EVERY = 5  # seconds between two pictures in a full run


def import_run(pool, exam_id: str, run: Path) -> dict:
    from .method import moments
    found = sorted((run / "exams").glob("*/exam.json"))
    if len(found) != 1:
        raise Problem(f"Expected one exam in {run / 'exams'}, found {len(found)}.")
    folder = found[0].parent
    names = {s["id"]: s["name"] for s in json.loads(found[0].read_text())["students"]}
    key = checking.rules_key((folder / "rules.txt").read_text(), (Path(__file__).parents[2] / "checker/blocklist.txt").read_text())
    with pool.connection() as c:
        exam = c.execute("SELECT * FROM exams WHERE id = %s AND files = 'ready' AND deleted_at IS NULL FOR UPDATE", [exam_id]).fetchone()
        if not exam:
            raise Problem("No exam with that ID has recordings. The ID is the last part of the exam page's address.")
        if exam["every"] != EVERY:
            raise Problem(f"The run took one picture every {EVERY} seconds, and this exam is set to one every {exam['every']}.")
        videos = {(v["name"], v["original"]): v for v in c.execute(
            "SELECT v.id, v.state, v.original, s.name FROM videos v JOIN students s ON s.id = v.student_id WHERE s.exam_id = %s",
            [exam_id])}
        count = {"videos": len(videos), "imported": 0, "already_there": 0, "not_in_this_exam": 0, "failed_in_the_run": 0}
        for f in (folder / "students").glob("*/chunks/*.json"):
            try:
                r = json.loads(f.read_text())
            except (FileNotFoundError, ValueError):
                continue  # the run may be writing it right now
            if "chunk" not in r:
                continue  # a video the run has not finished
            name = names.get(f.parts[-3])
            v = videos.get((name, f"{name}/{r['chunk']}"))
            if not v:
                count["not_in_this_exam"] += 1
            elif r.get("error"):
                count["failed_in_the_run"] += 1
            elif v["state"] != "new":
                count["already_there"] += 1
            else:
                checking.save(c, v["id"], {"duration": r["duration"], "moments": moments(r["frames"])}, key, r["processed_at"])
                count["imported"] += 1
        count["same_rules"] = key == checking.rules_key(exam["rules"], exam["blocked"])
        log(c, None, "results imported", exam_id)
    return count

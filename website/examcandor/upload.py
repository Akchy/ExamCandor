"""Uploading an exam's recordings from the browser, in pieces, so that a broken upload carries on where it stopped.

First the browser sends the list of videos, which become rows. Then it sends each file, piece by piece, to
exams/<exam id>/<video id>.part, which gets its final name when it is complete. How much has arrived is simply the size
of the file. Names from the browser are stored but never used as a path.
"""

import os
import shutil
import time
from pathlib import PurePosixPath

from . import recordings
from .accounts import Problem
from .db import log
from .recordings import MIN_FREE, VIDEOS, Files, natural

PIECE = 16 * 2**20
MAX_VIDEOS = 20_000
QUIET = 3600  # an upload that has sent nothing for this long no longer reserves space
LEAST_FREE = 5 * 10**9  # pieces are refused below this, so that the disk never fills up


class Conflict(Exception):
    """The piece does not fit on what is there. The browser carries on from this size."""

    def __init__(self, received: int):
        self.received = received


def _part(files: Files, exam_id: str, video: dict):
    return files.of(exam_id) / f"{video['id']}.part"


def _received(files: Files, exam_id: str, video: dict) -> int:
    for path in (files.own(exam_id, video), _part(files, exam_id, video)):
        try:
            return path.stat().st_size
        except FileNotFoundError:
            pass
    return 0


def _videos(c, exam_id: str) -> list[dict]:
    return c.execute("SELECT v.id, v.suffix, v.original, v.bytes FROM videos v JOIN students s ON s.id = v.student_id "
                     "WHERE s.exam_id = %s", [exam_id]).fetchall()


def progress(c, files: Files, exam_id: str) -> dict:
    videos = _videos(c, exam_id)
    return {"videos": len(videos), "bytes": sum(v["bytes"] for v in videos),
            "done": sum(files.own(exam_id, v).exists() for v in videos),
            "received": sum(_received(files, exam_id, v) for v in videos)}


def _last_sign(files: Files, exam_id: str) -> float:
    folder = files.of(exam_id)
    return max((p.stat().st_mtime for p in (folder, *folder.glob("*.part")) if p.exists()), default=0)


def _space(c, files: Files, exam_id: str) -> int:
    """Bytes free, less what the other uploads still have to bring."""
    files.exams.mkdir(parents=True, exist_ok=True)
    others = [e for e in c.execute("SELECT id FROM exams WHERE files = 'uploading' AND id <> %s", [exam_id])
              if time.time() - _last_sign(files, e["id"]) < QUIET]
    coming = sum(p["bytes"] - p["received"] for p in (progress(c, files, e["id"]) for e in others))
    return shutil.disk_usage(files.exams).free - coming


def begin(c, files: Files, user: dict, exam_id: str, sent: list[dict]) -> list[dict]:
    """sent: [{path: "Student/.../file.mp4", bytes}]. Start the upload, or find where it stopped.
    Returns [{id, received, complete}] in the same order."""
    if not 1 <= len(sent) <= MAX_VIDEOS:
        raise Problem(f"Choose a folder with between 1 and {MAX_VIDEOS} videos.")
    students: dict[str, list[tuple[str, int]]] = {}
    for f in sent:
        path = PurePosixPath(f["path"])
        if len(path.parts) < 2 or path.is_absolute() or path.suffix.lower() not in VIDEOS or len(f["path"]) > 1000 \
                or "\0" in f["path"] or not 0 <= f["bytes"] < 10**12:
            raise Problem("One of the files is not a video in a student's folder.")
        students.setdefault(path.parts[0], []).append((str(path), f["bytes"]))
    paths = {str(PurePosixPath(f["path"])): f["bytes"] for f in sent}
    if len(paths) != len(sent):
        raise Problem("Two of the files have the same name.")
    # First the exam, then the lock that everybody shares, so that nobody waits for one exam while holding it.
    state = c.execute("SELECT files FROM exams WHERE id = %s FOR UPDATE", [exam_id]).fetchone()["files"]
    c.execute("SELECT pg_advisory_xact_lock(3)")  # uploads that start together are counted one after the other
    if state == "none":
        if _space(c, files, exam_id) < sum(paths.values()) + MIN_FREE:
            raise Problem("There is not enough space on the server for these recordings. Ask the admin to make space.")
        for videos in students.values():
            videos.sort(key=lambda v: natural(v[0]))
        recordings.register(c, user, exam_id, sorted(students.items(), key=lambda s: natural(s[0])))
        files.of(exam_id).mkdir(parents=True, exist_ok=True)
        c.execute("UPDATE exams SET files = 'uploading' WHERE id = %s", [exam_id])
        log(c, user["id"], "upload started", exam_id, videos=len(paths))
    elif state != "uploading":
        raise Problem("This exam already has recordings.")
    elif time.time() - _last_sign(files, exam_id) >= QUIET:  # its space may have been given to somebody else
        p = progress(c, files, exam_id)
        if _space(c, files, exam_id) < p["bytes"] - p["received"] + MIN_FREE:
            raise Problem("There is not enough space on the server for the rest of these recordings. Ask the admin to make space.")
    known = {v["original"]: v for v in _videos(c, exam_id)}
    if {p: v["bytes"] for p, v in known.items()} != paths:
        raise Problem("This is not the same folder as before: its files or their sizes are different. Choose the folder "
                      "you started with, or cancel the upload and start again.")
    return [{"id": v["id"], "received": _received(files, exam_id, v), "complete": files.own(exam_id, v).exists()}
            for v in (known[str(PurePosixPath(f["path"]))] for f in sent)]


def piece(c, files: Files, user: dict, video_id: str, at: int, data: bytes) -> int | None:
    """Add a piece to a video. Returns how much has arrived, or None if this person is not uploading that video."""
    # The locks make deleting wait for this piece, and two browser tabs take turns.
    v = c.execute("SELECT v.*, s.exam_id FROM videos v JOIN students s ON s.id = v.student_id JOIN exams e ON e.id = s.exam_id "
                  "WHERE v.id = %s AND EXISTS (SELECT 1 FROM exam_professors p WHERE p.exam_id = e.id AND p.user_id = %s) AND e.files = 'uploading' AND e.deleted_at IS NULL FOR UPDATE OF v FOR SHARE OF e",
                  [video_id, user["id"]]).fetchone()
    if not v:
        return None
    now = _received(files, v["exam_id"], v)
    if files.own(v["exam_id"], v).exists() or at != now:
        raise Conflict(now)
    if now + len(data) > v["bytes"]:
        raise Problem("This file is larger than it was when the upload started.")
    if shutil.disk_usage(files.exams).free < LEAST_FREE:
        raise Problem("The server's disk is almost full, so the upload has stopped. What has arrived is kept.")
    part = _part(files, v["exam_id"], v)
    with open(part, "ab") as f:
        try:
            f.write(data)
            f.flush()
            if now + len(data) == v["bytes"]:
                os.fsync(f.fileno())
        except OSError:  # such as a full disk: leave no half piece
            os.truncate(part, now)
            raise
    if now + len(data) == v["bytes"]:
        os.rename(part, files.own(v["exam_id"], v))
    return now + len(data)


def end(c, files: Files, user: dict, exam_id: str) -> None:
    """The check begins now if the professor asked for that during the upload."""
    if c.execute("SELECT files FROM exams WHERE id = %s FOR UPDATE", [exam_id]).fetchone()["files"] != "uploading":
        return  # another tab was first
    p = progress(c, files, exam_id)
    if p["done"] < p["videos"]:
        raise Problem(f"{p['videos'] - p['done']} videos have not arrived completely.")
    c.execute("UPDATE exams SET files = 'ready', started_at = CASE WHEN checking THEN now() END WHERE id = %s", [exam_id])
    log(c, user["id"], "upload finished", exam_id, videos=p["videos"])

"""Deleted exams. An exam that a professor deletes, or an admin for them, disappears for its professors and reviewers, but everything in it stays until an admin
gives it back or removes it for good. Both have a few seconds to undo a mistake. The video recordings are never deleted here: in a folder
of the admins nothing is touched, and uploaded videos stay in the exam's own folder until an admin deletes that by hand."""

import shutil
import threading
from pathlib import Path

from . import checking, exams
from .accounts import Problem
from .db import log
from .recordings import Files

UNDO = 5  # seconds that the page offers to undo
SLACK = 2  # more, for a click at the last moment and a slow connection
AGAIN = 10  # seconds until the next try, if a video of the exam is still being checked


def delete(c, user: dict, exam: dict, typed: str) -> None:
    """By one of its professors, or an admin. Checking stops, and shared links do not work."""
    if " ".join(typed.split()) != exam["name"]:
        raise Problem("Nothing was deleted: the name you typed is not the name of this exam.")
    now = c.execute("SELECT files, deleted_at FROM exams WHERE id = %s FOR UPDATE", [exam["id"]]).fetchone()
    if not now or now["deleted_at"]:
        raise Problem("This exam was deleted already.")
    if now["files"] == "clearing":
        raise Problem("The recordings are being deleted. Try again in a moment.")
    c.execute("UPDATE exams SET deleted_at = now(), deleted_by = %s WHERE id = %s", [user["id"], exam["id"]])
    log(c, user["id"], "exam deleted", exam["id"], name=exam["name"])


def undo(c, user: dict, exam_id: str) -> bool | None:
    """Whoever deleted it takes that back, and everything is as before. None if this person did not delete it"""
    e = c.execute("SELECT removing_at, deleted_at > now() - make_interval(secs => %s) AS soon FROM exams WHERE id = %s AND deleted_by = %s "
                  "AND deleted_at IS NOT NULL FOR UPDATE", [UNDO + SLACK, exam_id, user["id"]]).fetchone()
    if not e:
        return None
    if e["removing_at"] or not e["soon"]:
        raise Problem("It is too late to undo this. " + ("Give the exam back on the page Deleted." if user["role"] == "admin" else "Ask the admin to give the exam back."))
    c.execute("UPDATE exams SET deleted_at = NULL, deleted_by = NULL WHERE id = %s", [exam_id])
    log(c, user["id"], "exam deletion undone", exam_id)
    return True


def just_deleted(c, user: dict, exam_id: str) -> dict | None:
    """{id, name} while this person can still undo it"""
    return c.execute("SELECT id, name FROM exams WHERE id = %s AND deleted_by = %s AND removing_at IS NULL AND deleted_at > now() - make_interval(secs => %s)",
                     [exam_id, user["id"], UNDO]).fetchone()


# For the admins

def every(c) -> list[dict]:
    """All exams, but only what they are called, whose they are and how large. Nothing about the students or what was found."""
    return c.execute(
        f"SELECT e.id, e.name, e.created_at, e.files, e.source, e.deleted_at, d.shown AS deleted_by, d.role = 'admin' AS by_admin, d.removed_at IS NOT NULL AS deleter_removed, {exams.PROFESSORS}, "
        "count(DISTINCT s.id) AS students, count(v.id) AS videos, coalesce(sum(v.bytes), 0)::bigint AS bytes FROM exams e LEFT JOIN users d ON d.id = e.deleted_by "
        "LEFT JOIN students s ON s.exam_id = e.id LEFT JOIN videos v ON v.student_id = s.id WHERE e.removing_at IS NULL "
        "GROUP BY e.id, d.id ORDER BY e.deleted_at DESC, e.created_at DESC").fetchall()


def give_back(c, admin: dict, exam_id: str) -> bool | None:
    """Links that were shared stay off, and checking waits until a professor starts it."""
    if not c.execute("UPDATE exams SET deleted_at = NULL, deleted_by = NULL, checking = false WHERE id = %s AND deleted_at IS NOT NULL AND removing_at IS NULL RETURNING id",
                     [exam_id]).fetchone():
        return None
    c.execute("DELETE FROM shares WHERE exam_id = %s", [exam_id])
    log(c, admin["id"], "exam given back", exam_id)
    return True


def remove(c, admin: dict, exam_id: str, typed: str) -> bool | None:
    """Remove it for good, a few seconds from now. The caller then calls later()."""
    e = c.execute("SELECT name, source FROM exams WHERE id = %s AND deleted_at IS NOT NULL AND removing_at IS NULL FOR UPDATE", [exam_id]).fetchone()
    if not e:
        return None
    if " ".join(typed.split()) != e["name"]:
        raise Problem("Nothing was removed: the name you typed is not the name of this exam.")
    c.execute("UPDATE exams SET removing_at = now() WHERE id = %s", [exam_id])
    log(c, admin["id"], "exam removed", exam_id, name=e["name"], **({"folder": e["source"]} if e["source"] else {}))
    return True


def keep(c, admin: dict, exam_id: str) -> None:
    """Undo remove."""
    if not c.execute("UPDATE exams SET removing_at = NULL WHERE id = %s AND removing_at > now() - make_interval(secs => %s) RETURNING id",
                     [exam_id, UNDO + SLACK]).fetchone():
        raise Problem("It is too late to undo this. The exam was removed for good.")
    log(c, admin["id"], "exam removal undone", exam_id)


def being_removed(c, exam_id: str) -> dict | None:
    """{id, name} while an admin can still undo it"""
    return c.execute("SELECT id, name FROM exams WHERE id = %s AND removing_at > now() - make_interval(secs => %s)", [exam_id, UNDO]).fetchone()


def removed(c, exam_id: str) -> dict | None:
    """{name, folder} of an exam that is gone"""
    e = c.execute("SELECT detail FROM log WHERE exam_id = %s AND action = 'exam removed' AND NOT EXISTS (SELECT 1 FROM exams WHERE id = %s) ORDER BY id DESC LIMIT 1",
                  [exam_id, exam_id]).fetchone()
    return e and {"name": e["detail"]["name"], "folder": e["detail"].get("folder")}


# The removing itself, which nobody waits for

def later(pool, files: Files, exam_id: str, seconds: float | None = None) -> None:
    t = threading.Timer(UNDO + SLACK if seconds is None else seconds, _try, [pool, files, exam_id])
    t.daemon = True  # what a stop of the website leaves is done at the next start
    t.start()


def _try(pool, files: Files, exam_id: str) -> None:
    try:
        if not finish(pool, files, exam_id):
            later(pool, files, exam_id, AGAIN)
    except Exception as exc:  # no message: it could contain a path
        print(f"exam {exam_id}: not removed yet, {type(exc).__name__}", flush=True)


def resume(pool, files: Files) -> None:
    """At the start: go on with what was being removed."""
    with pool.connection() as c:
        left = c.execute("SELECT id FROM exams WHERE removing_at IS NOT NULL").fetchall()
    for e in left:
        later(pool, files, e["id"])


def finish(pool, files: Files, exam_id: str) -> bool:
    """Remove it now, if the time to undo is over. Safe to repeat. Returns whether nothing is left to do."""
    with pool.connection() as c:
        e = c.execute("SELECT id, source, source_mark FROM exams WHERE id = %s AND removing_at <= now() - make_interval(secs => %s) FOR UPDATE", [exam_id, UNDO + SLACK]).fetchone()
        if not e:
            return True
        if checking.busy(c, exam_id):  # nothing new can begin: claim() leaves out deleted exams
            return False
        videos = set() if e["source"] else {v["id"] + v["suffix"] for v in c.execute(
            "SELECT v.id, v.suffix FROM videos v JOIN students s ON s.id = v.student_id WHERE s.exam_id = %s", [exam_id])}
        _clean(files.of(exam_id), videos)
        if e["source"]:  # its professors can use the folder again, if it is still the same one
            c.execute("INSERT INTO folder_professors SELECT %s, p.user_id, %s FROM exam_professors p JOIN users u ON u.id = p.user_id "
                      "WHERE p.exam_id = %s AND u.removed_at IS NULL ON CONFLICT DO NOTHING", [e["source"], e["source_mark"], exam_id])
        c.execute("DELETE FROM exams WHERE id = %s", [exam_id])
    return True


def _clean(folder: Path, videos: set[str]) -> None:
    """Delete the small pictures, what the checking kept and half uploads. videos: the names of the files that stay"""
    if not folder.exists():
        return
    for x in folder.iterdir():
        if x.is_dir() and not x.is_symlink():
            shutil.rmtree(x)
        elif x.name not in videos:
            x.unlink()
    if not any(folder.iterdir()):
        folder.rmdir()


def left_over(c, files: Files) -> list[dict]:
    """Uploaded videos of exams that were removed for good: [{name, path, videos, bytes}]"""
    try:
        there = {d.name: d for d in files.exams.iterdir() if d.is_dir() and not d.is_symlink()}
    except OSError:
        return []
    known = {e["id"] for e in c.execute("SELECT id FROM exams WHERE id = ANY(%s)", [list(there)])}
    names = {r["exam_id"]: r["detail"].get("name") for r in c.execute(
        "SELECT exam_id, detail FROM log WHERE action = 'exam removed' AND exam_id = ANY(%s) ORDER BY id", [list(there)])}
    out = []
    for eid in names:  # a folder of an exam that this page did not remove is not listed
        if eid not in known and (sizes := [f.stat().st_size for f in there[eid].iterdir() if f.is_file()]):
            out.append({"name": names[eid], "path": f"{files.kept}/{eid}", "videos": len(sizes), "bytes": sum(sizes)})
    return sorted(out, key=lambda x: x["name"].lower())

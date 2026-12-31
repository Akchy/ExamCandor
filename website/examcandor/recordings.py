"""Recordings: the folders on the server, and sharing an exam's students among reviewers. For deleting see deleted.py.

An admin copies each exam into the recordings folder, as one folder with one folder per student in it, and chooses its professors.
These folders are only ever read: nothing in them is moved, renamed or deleted. The database says which exam uses which folder, and
which file each video is. Videos that a professor uploads instead are kept in the exam's own folder, under codes.
"""

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import exams, review
from .accounts import Problem, new_id
from .db import log

VIDEOS = {".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi"}
QUIET_SECONDS = 120  # a folder that changed more recently may still be being copied
MIN_FREE = 20 * 10**9


def natural(text: str) -> list:
    """Sort part2 before part10."""
    return [int(t) if t.isdecimal() else t.lower() for t in re.split(r"(\d+)", text)]


def is_video(path: Path) -> bool:
    """Does the file begin like a video? The video library also accepts text files that point to other files."""
    with open(path, "rb") as f:
        head = f.read(12)
    # An MP4 begins with the length of its first part. A zero byte there rules out every kind of text file.
    return head[:1] == b"\0" and head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip") or head[:4] == b"\x1aE\xdf\xa3" \
        or head[:4] == b"RIFF" and head[8:12] == b"AVI "


class Files:
    def __init__(self, data: Path, recordings: Path | None = None, shown: str = "", kept: str = ""):
        """recordings: where the admins copy exams to. shown: how they know that folder, if it has another name for this program (Docker).
        kept: the same for the folder with the uploaded videos"""
        self.exams = data / "exams"
        self.recordings = (recordings or data / "recordings").absolute()
        self.shown = os.path.normpath(shown or self.recordings)
        self.kept = os.path.normpath(kept or self.exams.absolute())

    def of(self, exam_id: str) -> Path:
        """The website's own folder for an exam: uploaded videos, small pictures, and what the checking keeps"""
        return self.exams / exam_id

    def own(self, exam_id: str, video: dict) -> Path:
        """Where an uploaded video is"""
        return self.of(exam_id) / (video["id"] + video["suffix"])

    def video(self, exam: dict, video: dict) -> Path | None:
        """The video's file, or None if it is missing. exam: with id and source. A file in an admin's folder must still be the one that
        was there when the folder was chosen: the same size, and no link to another place."""
        try:
            if not exam["source"]:
                path = self.own(exam["id"], video)
                return path if path.is_file() else None
            path, folder = self.recordings / exam["source"] / video["original"], self.recordings.resolve() / exam["source"]
            return path if path.is_file() and path.stat().st_size == video["bytes"] and path.resolve().is_relative_to(folder) else None
        except OSError:
            return None

    def lost(self, exam: dict) -> bool:
        """Is the folder that this exam uses gone?"""
        try:
            return bool(exam["source"]) and not (self.recordings / exam["source"]).is_dir()
        except OSError:
            return True


# The folders on the server

def _walk(folder: Path, refused: list):
    """Every visible file and folder. Links are left out, so nothing outside the folder can be taken in. refused: gets what may not be read"""
    for root, dirs, names in os.walk(folder, onerror=refused.append):
        dirs[:] = [d for d in dirs if not d.startswith(".") and not os.path.islink(os.path.join(root, d))]
        yield Path(root), [n for n in names if not os.path.islink(os.path.join(root, n))]


def _readable(text: str) -> str:
    """A file name can hold bytes that are no text. Pages and the database cannot take those."""
    return text.encode("utf-8", "replace").decode()


def _scan(folder: Path) -> dict | None:
    """What is in an exam's folder. None if it changed while we looked.
    {name, students: [(name, [(path in folder, bytes)])], videos, bytes, empty: [name], loose, copying, locked, odd, ok}"""
    students, loose, newest, refused = {}, 0, 0.0, []
    try:
        for root, names in _walk(folder, refused):
            newest = max(newest, root.stat().st_ctime)
            if root.parent == folder:
                students[root.name] = []
            for n in names:
                s = (root / n).stat()
                newest = max(newest, s.st_ctime)  # also counts the hidden files that copying tools write to first
                if n.startswith(".") or Path(n).suffix.lower() not in VIDEOS:
                    continue
                if not os.access(root / n, os.R_OK):
                    refused.append(n)
                path = (root / n).relative_to(folder)
                if len(path.parts) == 1:
                    loose += 1
                else:
                    students[path.parts[0]].append((str(path), s.st_size))
    except FileNotFoundError:
        return None
    except PermissionError as exc:
        refused.append(exc)
    if any(isinstance(x, FileNotFoundError) for x in refused):
        return None
    for videos in students.values():
        videos.sort(key=lambda v: natural(v[0]))
    f = {"name": _readable(folder.name), "students": sorted(students.items(), key=lambda s: natural(s[0])), "loose": loose,
         "videos": sum(map(len, students.values())), "bytes": sum(b for v in students.values() for _, b in v),
         "empty": [_readable(n) for n in sorted(students, key=natural) if not students[n]], "copying": time.time() - newest < QUIET_SECONDS,
         "locked": bool(refused), "odd": any(t != _readable(t) for n, v in [(folder.name, []), *students.items()] for t in (n, *(p for p, _ in v)))}
    return {**f, "ok": bool(f["videos"]) and not (f["copying"] or f["locked"] or f["odd"])}


def _there(files: Files) -> list[Path]:
    return sorted((d for d in files.recordings.iterdir() if d.is_dir() and not d.is_symlink() and not d.name.startswith(".")), key=lambda d: natural(d.name))


def folders(files: Files) -> list[Path]:
    try:
        return _there(files)
    except OSError:
        return []


def mark(folder: Path) -> str | None:
    """Which folder this is, whatever its name: its number on the disk and when it was made. The number alone is soon used again. Python does not
    give the time."""
    done = subprocess.run(["stat", "-c", "%i %W", "--", str(folder)], capture_output=True, text=True)
    return done.stdout.strip() or None


def forget(c, files: Files) -> None:
    """Somebody chosen for a folder that is gone must not get the next folder with the same name."""
    try:
        there = {d.name: d for d in _there(files)}
    except OSError:
        return  # the disk is not there now, which says nothing about the folders
    for r in c.execute("SELECT DISTINCT folder, mark FROM folder_professors").fetchall():
        if not r["mark"] or r["folder"] not in there or mark(there[r["folder"]]) != r["mark"]:
            c.execute("DELETE FROM folder_professors WHERE folder = %s AND mark IS NOT DISTINCT FROM %s", [r["folder"], r["mark"]])


def waiting(c, files: Files, user: dict) -> list[dict]:
    """The folders that this professor may use for a new exam"""
    its = {r["folder"]: r["mark"] for r in c.execute("SELECT folder, mark FROM folder_professors p WHERE user_id = %s AND NOT EXISTS "
                                          "(SELECT 1 FROM exams WHERE source = p.folder)", [user["id"]])}
    return [f for d in folders(files) if its.get(d.name) and mark(d) == its[d.name] and (f := _scan(d))]


def used(c) -> list[dict]:
    """The folders that an exam uses, also a deleted one"""
    return c.execute(
        f"SELECT e.source AS name, e.name AS exam, e.deleted_at IS NOT NULL AS deleted, {exams.PROFESSORS}, count(DISTINCT s.id) AS students, count(v.id) AS videos, coalesce(sum(v.bytes), 0)::bigint AS bytes "
        "FROM exams e LEFT JOIN students s ON s.exam_id = e.id LEFT JOIN videos v ON v.student_id = s.id WHERE e.source IS NOT NULL GROUP BY e.id").fetchall()


def everything(c, files: Files) -> list[dict]:
    """All folders, for the admins: what waiting gives, with professors, and exam if one uses it. gone: an exam uses it, but it is missing.
    Names of students are left out."""
    there = folders(files)
    forget(c, files)
    its = {e["name"]: e for e in used(c)}
    free = [{**f, "students": len(f["students"]), "empty": len(f["empty"]), "professors": professors(c, f["name"])}
            for d in there if d.name not in its and (f := _scan(d))]
    names = {d.name for d in there}
    return sorted([*free, *({**e, "professors": e["professors"] or [], "gone": e["name"] not in names} for e in its.values())], key=lambda f: natural(f["name"]))


def professors(c, folder: str) -> list[dict]:
    """The professors of this folder, or of the exam that uses it: [{id, shown, department, removed}]"""
    return c.execute("SELECT u.id, u.shown, u.department, u.removed_at IS NOT NULL AS removed FROM users u WHERE u.id IN (SELECT user_id FROM folder_professors WHERE folder = %s "
                     "UNION SELECT p.user_id FROM exam_professors p JOIN exams e ON e.id = p.exam_id WHERE e.source = %s) ORDER BY u.shown", [folder, folder]).fetchall()


def of_exam(c, exam_id: str) -> list[dict]:
    """The same for an exam, which may have uploaded videos instead of a folder"""
    return c.execute("SELECT u.id, u.shown, u.department, u.removed_at IS NOT NULL AS removed FROM exam_professors p JOIN users u ON u.id = p.user_id "
                     "WHERE p.exam_id = %s ORDER BY u.shown", [exam_id]).fetchall()


def possible(c) -> list[dict]:
    """The professors an admin can choose from"""
    return c.execute("SELECT id, shown, department FROM users WHERE role = 'professor' AND active ORDER BY shown").fetchall()


def choose_professors(c, files: Files, admin: dict, folder: str, chosen: list[str]) -> None:
    """Set who may use this folder, or who the professors are of the exam that uses it."""
    using = lambda: c.execute("SELECT id FROM exams WHERE source = %s FOR UPDATE", [folder]).fetchone()  # noqa: E731
    exam = using()
    c.execute("SELECT pg_advisory_xact_lock(3)")  # after the exam, in the same order as take
    if not exam and using():
        raise Problem("A professor has just used this folder. Try again.")
    if not exam and folder not in {d.name for d in folders(files)}:
        raise Problem("That folder is no longer there.")
    if exam:
        return _set_professors(c, admin, exam["id"], "", chosen)
    forget(c, files)
    _set_professors(c, admin, None, folder, chosen)
    c.execute("UPDATE folder_professors SET mark = %s WHERE folder = %s", [mark(files.recordings / folder), folder])


def choose_for_exam(c, admin: dict, exam_id: str, chosen: list[str]) -> bool | None:
    """The same for one exam, also one with uploaded videos. None if there is no such exam, or it was deleted"""
    if not c.execute("SELECT 1 FROM exams WHERE id = %s AND deleted_at IS NULL FOR UPDATE", [exam_id]).fetchone():
        return None
    _set_professors(c, admin, exam_id, "", chosen)
    return True


def _set_professors(c, admin: dict, exam_id: str | None, folder: str, chosen: list[str]) -> None:
    """Of an exam, or of a folder that no exam uses"""
    table, column, its = ("exam_professors", "exam_id", exam_id) if exam_id else ("folder_professors", "folder", folder)
    before, chosen = {r["user_id"] for r in c.execute(f"SELECT user_id FROM {table} WHERE {column} = %s", [its])}, set(chosen)
    active = {u["id"] for u in c.execute("SELECT id FROM users WHERE role = 'professor' AND active")}
    if not chosen <= active | before:
        raise Problem("One of those professors no longer exists.")
    if exam_id and not chosen & active:
        raise Problem("Choose at least one active professor. Otherwise nobody could open the exam.")
    about = {} if exam_id else {"folder": folder}
    for uid in before - chosen:
        c.execute(f"DELETE FROM {table} WHERE {column} = %s AND user_id = %s", [its, uid])
        log(c, admin["id"], "professor taken off", exam_id, uid, **about)
    for uid in chosen - before:
        c.execute(f"INSERT INTO {table} VALUES (%s, %s)", [its, uid])
        log(c, admin["id"], "professor chosen", exam_id, uid, **about)


def take(c, files: Files, user: dict, exam_id: str, name: str) -> None:
    """Let the exam use this folder. All professors of the folder become the exam's."""
    if c.execute("SELECT files FROM exams WHERE id = %s FOR UPDATE", [exam_id]).fetchone()["files"] != "none":
        raise Problem("This exam already has recordings.")
    c.execute("SELECT pg_advisory_xact_lock(3)")  # after the exam, in the same order as upload.begin
    forget(c, files)
    folder = next((f for f in waiting(c, files, user) if f["name"] == name), None)
    if not folder:
        raise Problem("That folder is no longer there, or another exam uses it. Refresh the list and choose again.")
    if folder["copying"]:
        raise Problem("That folder changed in the last two minutes, so it may still be being copied. Try again soon.")
    if folder["locked"] or folder["odd"]:
        raise Problem("Some files in that folder cannot be read. Ask the admin to look at it.")
    if not folder["videos"]:
        raise Problem("No videos were found inside student folders.")
    files.exams.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(files.exams).free < MIN_FREE:  # for the pictures, and what the checking keeps
        raise Problem("The disk is almost full. Ask the admin to make space.")
    register(c, user, exam_id, folder["students"])
    c.execute("INSERT INTO exam_professors SELECT %s, user_id FROM folder_professors WHERE folder = %s ON CONFLICT DO NOTHING", [exam_id, name])
    c.execute("UPDATE exams SET files = 'ready', source = %s, source_mark = (SELECT max(mark) FROM folder_professors WHERE folder = %s) WHERE id = %s", [name, name, exam_id])
    c.execute("DELETE FROM folder_professors WHERE folder = %s", [name])
    log(c, user["id"], "recordings added", exam_id, folder=name, students=len(folder["students"]), videos=folder["videos"])


def register(c, user: dict, exam_id: str, found: list[tuple[str, list[tuple[str, int]]]]) -> None:
    """Make the rows for an exam's students and videos, and share the students among the reviewers that are chosen already.
    found: [(student, [(path, bytes)])], in order"""
    for number, (student_name, videos) in enumerate(found, 1):
        sid = new_id()
        c.execute("INSERT INTO students (id, exam_id, number, name) VALUES (%s, %s, %s, %s)",
                  [sid, exam_id, number, student_name])
        with c.cursor() as cur:
            cur.executemany("INSERT INTO videos (id, student_id, position, original, suffix, bytes) "
                            "VALUES (%s, %s, %s, %s, %s, %s)",
                            [[new_id(), sid, i, p, Path(p).suffix.lower(), n] for i, (p, n) in enumerate(videos, 1)])
    share(c, user, exam_id, everybody=True)


def finish_all(pool, files: Files) -> None:
    """At the start: finish what a break left. One exam with a problem must not stop the website."""
    with pool.connection() as c:
        left = c.execute("SELECT id FROM exams WHERE files = 'clearing'").fetchall()
    for e in left:
        try:
            finish(pool, files, e["id"])
        except OSError as exc:
            print(f"exam {e['id']}: files not finished, {type(exc).__name__}", flush=True)


def finish(pool, files: Files, exam_id: str) -> None:
    """Delete what has arrived of an upload that was cancelled. Safe to repeat."""
    with pool.connection() as c:
        if not c.execute("SELECT 1 FROM exams WHERE id = %s AND files = 'clearing' FOR UPDATE", [exam_id]).fetchone():
            return
        if files.of(exam_id).exists():
            shutil.rmtree(files.of(exam_id))
        c.execute("DELETE FROM students WHERE exam_id = %s", [exam_id])
        c.execute("UPDATE exams SET files = 'none' WHERE id = %s", [exam_id])


def cancel_upload(pool, files: Files, user: dict, exam_id: str) -> None:
    with pool.connection() as c:  # nothing of it is being checked: that waits for the end of the upload
        if not c.execute("UPDATE exams SET files = 'clearing', checking = false WHERE id = %s AND files = 'uploading' RETURNING id", [exam_id]).fetchone():
            return
        log(c, user["id"], "upload cancelled", exam_id)
    finish(pool, files, exam_id)


def students(c, user: dict, exam: dict) -> list[dict]:
    """The owner gets every student. A reviewer gets only their own, and no names."""
    rows = c.execute("SELECT s.id, s.number, s.name, s.reviewer_id, count(v.id) AS videos, "
                     "coalesce(sum(v.bytes), 0)::bigint AS bytes, count(*) FILTER (WHERE v.state = 'done') AS checked, "
                     "count(*) FILTER (WHERE v.state = 'failed') AS failed FROM students s LEFT JOIN videos v ON v.student_id = s.id "
                     "WHERE s.exam_id = %s GROUP BY s.id ORDER BY s.number", [exam["id"]]).fetchall()
    found = review.counts(c, exam["id"])
    rows = [{**r, **found.get(r["id"], review.NOTHING)} for r in rows]
    if exam["runs"]:
        return rows
    return [{**r, "name": None} for r in rows if r["reviewer_id"] == user["id"]]


def student(c, user: dict, student_id: str) -> tuple[dict, dict] | None:
    """(the student, their exam) if this person may see them: a professor of the exam, or the reviewer they were given to."""
    s = c.execute("SELECT * FROM students WHERE id = %s", [student_id]).fetchone()
    exam = s and exams.get(c, user, s["exam_id"])
    return (s, exam) if exam and (exam["runs"] or s["reviewer_id"] == user["id"]) else None


def give(c, user: dict, exam_id: str, choices: dict[str, str]) -> None:
    """choices: {student id: reviewer id, or "" for nobody}"""
    known = {r["user_id"] for r in c.execute("SELECT user_id FROM exam_reviewers WHERE exam_id = %s", [exam_id])} | {""}
    if not set(choices.values()) <= known:
        raise Problem("One of those reviewers is not on this exam any more.")
    now = {r["id"]: r["reviewer_id"] for r in c.execute("SELECT id, reviewer_id FROM students WHERE exam_id = %s", [exam_id])}
    gone = {r["id"] for r in c.execute("SELECT id FROM users WHERE removed_at IS NOT NULL AND id = ANY(%s)", [list(known)])}
    if any(uid in gone and now.get(sid) != uid for sid, uid in choices.items()):
        raise Problem("One of those reviewers was removed. Choose somebody else.")
    for sid, uid in choices.items():
        c.execute("UPDATE students SET reviewer_id = %s WHERE id = %s AND exam_id = %s", [uid or None, sid, exam_id])
    if moved := sum(sid in now and now[sid] != (uid or None) for sid, uid in choices.items()):
        log(c, user["id"], "students assigned", exam_id, students=moved)


def share(c, user: dict, exam_id: str, everybody: bool) -> None:
    """Give the students of reviewers who are not on this exam any more to the others.
    everybody: also share out, equally, the students whose review has not begun, the professor's own included."""
    its = c.execute("SELECT s.id, s.reviewer_id, r.user_id IS NOT NULL AS known, EXISTS (SELECT 1 FROM videos v WHERE v.student_id = s.id AND "
                    "(EXISTS (SELECT 1 FROM answers a WHERE a.video_id = v.id) OR EXISTS (SELECT 1 FROM marks m WHERE m.video_id = v.id) "
                    "OR EXISTS (SELECT 1 FROM set_moments x WHERE x.video_id = v.id))) AS begun "
                    "FROM students s LEFT JOIN exam_reviewers r ON r.exam_id = s.exam_id AND r.user_id = s.reviewer_id "
                    "WHERE s.exam_id = %s ORDER BY s.number", [exam_id]).fetchall()
    active = [r["id"] for r in exams.reviewers(c, exam_id) if r["active"]]
    now = {s["id"]: s["reviewer_id"] if s["known"] else None for s in its}
    if active:
        load = {uid: sum(r == uid for r in now.values()) for uid in active}
        for s in its:
            if not now[s["id"]] and (s["reviewer_id"] or everybody and not s["begun"]):
                now[s["id"]] = uid = min(load, key=load.get)
                load[uid] += 1
        # Then from those with the most to those with the fewest. Students stay where they are if they can.
        for s in reversed(its) if everybody else ():
            uid, least = now[s["id"]], min(load, key=load.get)
            if uid in load and not s["begun"] and load[uid] - load[least] > 1:
                now[s["id"]] = least
                load[uid] -= 1
                load[least] += 1
    changed = [(now[s["id"]], s["id"]) for s in its if now[s["id"]] != s["reviewer_id"]]
    if changed:
        with c.cursor() as cur:
            cur.executemany("UPDATE students SET reviewer_id = %s WHERE id = %s", changed)
        log(c, user["id"], "students assigned", exam_id, students=len(changed))


def replace(c, user: dict, exam_id: str, uid: str) -> None:
    """Give the students of a reviewer who was removed to the others, and take that reviewer off the exam. The answers stay."""
    if not c.execute("SELECT 1 FROM exam_reviewers r JOIN users u ON u.id = r.user_id WHERE r.exam_id = %s AND u.id = %s AND u.removed_at IS NOT NULL",
                     [exam_id, uid]).fetchone():
        raise Problem("This reviewer is still here, or is not on this exam.")
    if not any(r["active"] for r in exams.reviewers(c, exam_id)):
        raise Problem("Choose another reviewer first.")
    c.execute("DELETE FROM exam_reviewers WHERE exam_id = %s AND user_id = %s", [exam_id, uid])
    log(c, user["id"], "reviewer taken off", exam_id, uid)
    share(c, user, exam_id, everybody=False)

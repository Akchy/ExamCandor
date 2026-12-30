"""The admin's first page: what needs an admin, and how the server is doing. Never what is in an exam."""

import shutil
import time

from . import deleted, recordings

KEEP = 60  # seconds that the menu uses what was last seen in the folders, because looking into all of them takes a moment


def _problem(f: dict) -> str:
    """Why a folder that no exam uses yet cannot be used"""
    return "" if f["copying"] else "The website may not read everything in it." if f["locked"] else "It has a name in it that cannot be read." if f["odd"] \
        else "No videos were found inside student folders." if not f["videos"] else ""


def todo(f: dict) -> bool:
    """Does this folder, from recordings.everything, need an admin?"""
    if "exam" in f:
        return not f["deleted"] and (f["gone"] or not f["professors"])
    return not f["professors"] or bool(_problem(f))


def locked(exam: dict) -> bool:
    """Can none of its professors log in? exam: from deleted.every"""
    return not any(p["active"] for p in exam["professors"] or [])


def disks(files: recordings.Files) -> list[dict]:
    """[{name, free, total, percent}]: the disk of the website, and the one with the recordings if that is another"""
    out, seen = [], set()
    for name, path in (("", files.exams), ("Recordings", files.recordings)):
        while not path.exists() and path != path.parent:  # nothing was kept yet
            path = path.parent
        try:
            disk, d = path.stat().st_dev, shutil.disk_usage(path)
        except OSError:
            continue
        if disk not in seen and d.total:
            seen.add(disk)
            out.append({"name": name, "free": d.free, "total": d.total, "percent": round(100 * (d.total - d.free) / d.total)})
    return out


def full(its: list[dict]) -> bool:
    return bool(its) and not its[0]["name"] and its[0]["free"] < recordings.MIN_FREE


def server(c, files: recordings.Files) -> dict:
    w = c.execute("SELECT seen_at > now() - interval '1 minute' AS here, model_ok FROM worker").fetchone()
    its = disks(files)
    each = c.execute("SELECT sum(v.bytes) / count(DISTINCT v.student_id) AS each FROM videos v").fetchone()["each"]
    return {"worker": bool(w and w["here"]), "model": bool(w and w["here"] and w["model_ok"]), "disks": its, "full": full(its),
            "more": int(its[-1]["free"] / (200 * each)) if its and each else None}  # exams of 200 students, as large as those so far


class Needs:
    """Everything that waits for an admin: [{title, text, button, to, box, post}]. post: the button changes something at once"""

    def __init__(self, files: recordings.Files):
        self.files, self._seen, self._at = files, [], 0.0

    def look(self, c) -> list[dict]:
        """All folders, as they are now"""
        self._seen, self._at = recordings.everything(c, self.files), time.monotonic()
        return self._seen

    def _folders(self, c, fresh: bool) -> list[dict]:
        """What was seen a moment ago, but who the professors are and what is missing always as it is now"""
        if fresh or not self._at or time.monotonic() - self._at > KEEP:
            return self.look(c)
        used = {e["name"]: e for e in recordings.used(c)}
        there = {d.name for d in recordings.folders(self.files)}
        if {f["name"] for f in self._seen if not f.get("gone")} != there or {f["name"] for f in self._seen if "exam" in f} != set(used):
            return self.look(c)
        return [{**f, **used.get(f["name"], {}), "professors": recordings.professors(c, f["name"])} for f in self._seen]

    def all(self, c, fresh: bool = False) -> list[dict]:
        out = []

        def add(title: str, text: str, button: str, to: str, box: bool = False, post: bool = False) -> None:
            out.append({"title": title, "text": text, "button": button, "to": to, "box": box, "post": post})
        w = c.execute("SELECT 1 FROM worker WHERE seen_at > now() - interval '1 minute'").fetchone()
        if not w and c.execute("SELECT 1 FROM videos v JOIN students s ON s.id = v.student_id JOIN exams e ON e.id = s.exam_id WHERE e.checking "
                               "AND e.deleted_at IS NULL AND e.files = 'ready' AND v.state IN ('new', 'running') LIMIT 1").fetchone():
            add("The checking program is not running", "Videos are waiting to be checked. Start it on the server.", "", "")
        if full(disks(self.files)):
            add("The disk is almost full", "Professors can no longer add recordings. Make space on the server.", "", "")
        folders = [f for f in self._folders(c, fresh) if todo(f)]
        for f in folders:
            if f.get("gone"):
                add(f"The folder “{f['name']}” is missing", f"The videos of the exam “{f['exam']}” cannot be played or checked. Put the folder back under the same name.",
                    "See the folder", "/recordings")
        for e in deleted.every(c):
            if not e["deleted_at"] and locked(e):
                its = ", ".join(p["shown"] for p in e["professors"] or [])
                add(f"Nobody can open “{e['name']}”", f"Its professors cannot log in any more: {its}." if its else "It has no professor.",
                    "Choose a professor", f"/current/{e['id']}/professors?back=overview", box=True)
        for f in folders:
            if "exam" not in f and (why := _problem(f)):
                add(f"The folder “{f['name']}” cannot be used", why, "See the folder", "/recordings")
            elif "exam" not in f:
                many = lambda n, word: f"{n:,} {word}{'' if n == 1 else 's'}"  # noqa: E731
                add(f"“{f['name']}” has no professor yet", ("Still being copied. " if f["copying"] else f"{many(f['students'], 'student')}, {many(f['videos'], 'video')}. ") +
                    "Nobody sees it until you choose one.", "Choose professors", "/recordings/professors", box=True)
                out[-1]["folder"] = f["name"]
        for p in c.execute("SELECT id, shown FROM users WHERE active AND must_change AND code_expires <= now() ORDER BY shown"):
            add(f"{p['shown']} has not logged in", "The one-time code was not used in time.", "Make a new code", f"/accounts/{p['id']}/reset", post=True)
        return out

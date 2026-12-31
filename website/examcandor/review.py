"""People's answers to flags. The tool never decides that a student cheated: a person answers every flag, and the
professor decides what happens next.

confirmed: the student did use this. dismissed: the flag is wrong or does not matter. unsure: somebody should look again.
"""

import csv
import io
import math
import re
from collections import Counter

from . import choices, flags
from .accounts import Problem, new_id
from .db import log

WORDS = {"confirmed": "Confirmed", "dismissed": "Dismissed", "unsure": "Not sure"}
DECISIONS = {"": "Not decided", "violation": "Violation", "no_action": "No action"}


def of_exam(c, exam_id: str, student_id: str | None = None) -> dict[str, dict]:
    """{student id: {flags: with their answers, hidden: {allowed app: pictures}, gone: answers whose flag is gone}}"""
    exam = c.execute("SELECT choices, blocked, every FROM exams WHERE id = %s", [exam_id]).fetchone()
    who = [exam_id, student_id, student_id]
    videos, moments = flags.load(c, exam_id, student_id)
    answers: dict[str, dict] = {}
    for a in c.execute("SELECT a.*, v.student_id, u.shown AS username, u.removed_at IS NOT NULL AS removed FROM answers a JOIN videos v ON v.id = a.video_id "
                       "JOIN students s ON s.id = v.student_id JOIN users u ON u.id = a.user_id "
                       "WHERE s.exam_id = %s AND (%s::text IS NULL OR s.id = %s)", who):
        answers.setdefault(a["student_id"], {})[a["video_id"], a["t"]] = a
    notes: dict[str, dict] = {}
    for n in c.execute("SELECT n.*, u.shown AS username, u.removed_at IS NOT NULL AS removed FROM notes n JOIN students s ON s.id = n.student_id JOIN users u ON u.id = n.user_id "
                       "WHERE s.exam_id = %s AND (%s::text IS NULL OR s.id = %s)", who):
        notes.setdefault(n["student_id"], {})[n["app"]] = n
    single: dict[str, dict] = {}
    for n in c.execute("SELECT n.*, v.student_id FROM picture_notes n JOIN videos v ON v.id = n.video_id JOIN students s ON s.id = v.student_id "
                       "WHERE s.exam_id = %s AND (%s::text IS NULL OR s.id = %s) ORDER BY n.at", who):
        single.setdefault(n["student_id"], {})[n["video_id"], n["t"]] = n
    out = {}
    for sid, vs in videos.items():
        its, hidden = flags.group(vs, moments, exam)
        left = answers.get(sid, {})
        for f in its:
            _answered(f, left, notes.get(sid, {}).pop(f["app"], None), single.get(sid, {}))
        gone = {a["app"]: a for a in sorted(left.values(), key=lambda a: a["at"]) if a["app"] not in hidden}
        out[sid] = {"flags": its, "hidden": hidden, "gone": gone}
    return out


def _answered(flag: dict, answers: dict, note: dict | None, single: dict) -> None:
    """Add the answer and the notes to a flag and its pictures. Takes the answers it uses out of answers. single: the notes about one picture"""
    used, about = [], []
    for p in flag["pictures"]:
        its = []
        for m in p["moments"]:
            a = answers.get((m["video_id"], m["t"]))
            if a and a["app"] == flag["kind"]:
                its.append(answers.pop((m["video_id"], m["t"])))
        used += its
        said = [x for m in p["moments"] if (x := single.get((m["video_id"], m["t"]))) and x["app"] == flag["kind"]]
        about += said
        p["note"] = " / ".join(x["note"] for x in said)
        words = {a["answer"] for a in its}
        # With a moment that nobody has answered, the picture is new: what it shows may have changed.
        p["answer"] = "" if len(its) < len(p["moments"]) else words.pop() if len(words) == 1 else "confirmed"
    new, words = sum(not p["answer"] for p in flag["pictures"]), {p["answer"] for p in flag["pictures"]}
    noted = [note] if note else []
    last = max(used or noted, key=lambda a: a["at"], default=None)   # who answered. Somebody else may add a note later
    newest = max((a["at"] for a in (*used, *noted, *about)), default=None)
    flag.update(answer="" if new else next(w for w in ("unsure", "confirmed", "dismissed") if w in words), new=new if used else 0,
                note=note["note"] if note else "", by=last["username"] if last else "", by_removed=bool(last) and last["removed"],
                by_id=last["user_id"] if last else None, out=sum(p["answer"] == "dismissed" for p in flag["pictures"]) if words != {"dismissed"} else 0,
                answered_at=last["at"] if last else None,
                stamp=f"{sum(len(p['moments']) for p in flag['pictures'])}/{len(about)}/{newest.isoformat() if newest else ''}")


def marks(c, exam_id: str, found: dict[str, dict], student_id: str | None = None) -> dict[str, list[dict]]:
    """{student id: what people marked, in order}. found: from of_exam, to see whether the tool flags them by now."""
    start = {v["id"]: s for vs in flags.load(c, exam_id, student_id)[0].values() for v, s in zip(vs, flags.starts(vs))}
    every, out = _every(c, exam_id), {}
    for m in c.execute("SELECT m.*, v.student_id, v.position AS video, u.shown AS by, u.removed_at IS NOT NULL AS by_removed FROM marks m "
                       "JOIN videos v ON v.id = m.video_id JOIN students s ON s.id = v.student_id "
                       "JOIN users u ON u.id = m.user_id WHERE s.exam_id = %s AND (%s::text IS NULL OR s.id = %s) "
                       "ORDER BY v.position, m.t", [exam_id, student_id, student_id]):
        m["start"] = round(start[m["video_id"]] + m["t"], 2)
        m["flagged"] = bool(_covers(found.get(m["student_id"], {"flags": []})["flags"], m["start"], every))
        out.setdefault(m["student_id"], []).append(m)
    return out


def _every(c, exam_id: str) -> int:
    return c.execute("SELECT every FROM exams WHERE id = %s", [exam_id]).fetchone()["every"]


def _covers(its_flags: list[dict], at: float, every: int) -> str:
    """The name of the app that is flagged here. The tool looks every few seconds, so a picture reaches a little further."""
    return next((f["name"] for f in its_flags for p in f["pictures"] if p["start"] - every <= at <= p["end"] + every), "")


def mark(c, user: dict, s: dict, position: int, t: float, severity: str, note: str) -> None:
    note = note.strip()
    videos = flags.load(c, s["exam_id"], s["id"])[0].get(s["id"], [])
    if not 1 <= position <= len(videos) or not math.isfinite(t) or not 0 <= t < 86400 or \
            severity not in ("violation", "suspicious"):
        raise Problem("That place in the video is not valid.")
    if not 1 <= len(note) <= 500:
        raise Problem("Write what you saw, in at most 500 characters.")
    if app := _covers(of_exam(c, s["exam_id"], s["id"])[s["id"]]["flags"], flags.starts(videos)[position - 1] + t, _every(c, s["exam_id"])):
        raise Problem(f"The AI already flagged this, under “{app}”. Answer that flag instead.")
    mark_id = new_id()
    c.execute("INSERT INTO marks (id, video_id, t, severity, note, user_id) VALUES (%s, %s, %s, %s, %s, %s)",
              [mark_id, videos[position - 1]["id"], t, severity, note, user["id"]])
    log(c, user["id"], "missed moment marked", s["exam_id"], mark_id, student=s["number"])


def unmark(c, user: dict, s: dict, exam: dict, mark_id: str) -> None:
    m = c.execute("SELECT m.user_id FROM marks m JOIN videos v ON v.id = m.video_id WHERE m.id = %s AND v.student_id = %s",
                  [mark_id, s["id"]]).fetchone()
    if not m:
        return  # somebody else removed it
    if user["id"] != m["user_id"] and not exam["runs"]:
        raise Problem("Only the person who marked this, or the professor, can remove it.")
    c.execute("DELETE FROM marks WHERE id = %s", [mark_id])
    log(c, user["id"], "missed moment removed", s["exam_id"], mark_id, student=s["number"])


_kept: dict[str, tuple] = {}  # {exam id: (what the counts were made from, the counts)}


def counts(c, exam_id: str) -> dict[str, dict]:
    """{student id: numbers about their flags}. Kept until something about the exam's flags or answers changes, because
    the pages ask for it often."""
    stamp = c.execute(
        "WITH v AS (SELECT v.id, v.state, v.finished_at, v.duration FROM videos v JOIN students s ON s.id = v.student_id "
        "WHERE s.exam_id = %s) SELECT (SELECT md5(coalesce(choices::text, '') || coalesce(blocked, '')) FROM exams WHERE id = %s) AS rules, "
        "(SELECT count(*) || '/' || count(*) FILTER (WHERE state = 'done') || '/' || "
        "coalesce(max(finished_at)::text, '') || '/' || coalesce(sum(duration), 0) FROM v) AS videos, "
        "(SELECT count(*) FROM moments WHERE video_id IN (SELECT id FROM v)) AS moments, "
        "(SELECT count(*) || '/' || coalesce(max(at)::text, '') FROM answers WHERE video_id IN (SELECT id FROM v)) AS answers, "
        "(SELECT count(*) || '/' || coalesce(max(at)::text, '') FROM marks WHERE video_id IN (SELECT id FROM v)) AS marks, "
        "(SELECT count(*) || '/' || coalesce(max(g.at)::text, '') FROM sets g JOIN students s ON s.id = g.student_id WHERE s.exam_id = %s) AS sets",
        [exam_id, exam_id, exam_id]).fetchone()
    kept = _kept.get(exam_id)
    if kept and kept[0] == stamp:
        return kept[1]
    found = of_exam(c, exam_id)
    marked = marks(c, exam_id, found)
    out = {}
    for sid, x in found.items():
        its, mine = x["flags"], marked.get(sid, [])
        given = Counter(f["answer"] for f in its)
        out[sid] = {"flags": len(its), "left": given[""], **{w: given[w] for w in WORDS}, "marked": len(mine),
                    "missed": sum(not m["flagged"] for m in mine), "hidden": x["hidden"],
                    "doubts": Counter(f["by_id"] for f in its if f["answer"] == "unsure"),   # {who was not sure: flags}
                    "apps": {f["app"]: {"name": f["name"], "answer": f["answer"], "pictures": len(f["pictures"]), "sure": sum(p["answer"] == "confirmed" for p in f["pictures"]),
                                      "severity": f["severity"]}
                             for f in its}}
    _kept[exam_id] = (stamp, out)
    return out


NOTHING = {"flags": 0, "left": 0, **dict.fromkeys(WORDS, 0), "marked": 0, "missed": 0, "hidden": {}, "doubts": {}, "apps": {}}


def by_app(rows: list[dict]) -> list[dict]:
    """The flags of these students per app, the one with the most work first. rows: students with their counts"""
    out: dict[str, dict] = {}
    for s in rows:
        for app in {app.split("/")[0] for app in s["apps"]}:
            out.setdefault(app, {"app": app, "name": flags.name(app), "group": choices.group_of(app), "students": 0, "pictures": 0, "left": 0,
                                 **dict.fromkeys(WORDS, 0)})["students"] += 1
        for app, f in s["apps"].items():   # separate flags of one app count one by one
            a = out[app.split("/")[0]]
            a["pictures"] += f["pictures"]
            a[f["answer"] or "left"] += 1
    return sorted(out.values(), key=lambda a: (a["app"] in ("other", "unreadable"), -a["left"], -a["students"], a["name"]))


def advice(apps: list[dict], exam: dict) -> dict | None:
    """A kind of app that people nearly always dismiss. The rule may be wrong for this exam: only the professor knows."""
    best = None
    for g, x in choices.GROUPS.items():
        its = [a for a in apps if a["group"] == g]
        n = {k: sum(a[k] for a in its) for k in ("left", *WORDS)}
        decided = n["confirmed"] + n["dismissed"]
        if exam["choices"] and n["left"] and decided >= 10 and n["dismissed"] >= 0.9 * decided and (not best or n["left"] > best["left"]):
            best = {"name": x["name"], "group": g, "decided": decided, **n}
    return best


def student(c, user: dict, s: dict, exam: dict) -> dict:
    """Everything the review page needs about one student. Only the exam's professors get the name."""
    owner = exam["runs"]
    found = of_exam(c, s["exam_id"], s["id"])
    rows = c.execute("SELECT id, state, original, duration FROM videos WHERE student_id = %s ORDER BY position",
                     [s["id"]]).fetchall()
    videos = [{"id": v["id"], "state": v["state"], "start": start, "duration": v["duration"] or flags.USUAL}
              for v, start in zip(rows, flags.starts(rows))]
    marked = marks(c, s["exam_id"], found, s["id"]).get(s["id"], [])
    return {"id": s["id"], "number": s["number"], "name": s["name"] if owner else None, "videos": videos,
            "marks": [{**{k: m[k] for k in ("id", "video", "t", "start", "severity", "note", "by", "by_removed", "flagged")},
                       "mine": owner or m["user_id"] == user["id"]} for m in marked],
            "flags": [{**{k: f[k] for k in ("app", "kind", "set", "of", "name", "severity", "answer", "new", "note", "by", "by_removed", "stamp")},
                       "pictures": [{**{k: p[k] for k in ("id", "start", "end", "duration", "severity", "rule", "explanation", "evidence", "answer", "note")},
                                     "video": p["moments"][0]["video"], "t": p["moments"][0]["t"], "last": p["moments"][-1]["video"],
                                     "url": picture_url(p)} for p in f["pictures"]]}
                      for f in found.get(s["id"], {"flags": []})["flags"]]}


def picture_url(picture: dict) -> str:
    return url(picture["moments"][0]["video_id"], picture["moments"][0]["t"])


def url(video_id: str, t: float) -> str:
    return f"/videos/{video_id}/picture?t={t:g}"


def save(c, user: dict, s: dict, items: list[dict]) -> int:
    """Save answers. Returns how many were left alone because the flag, or somebody else's answer, changed meanwhile.

    items: [{app, stamp, note, answers: {picture id: answer, or "" for none}, notes: {picture id: note about only that one}}].
    stamp: from when the flag was shown."""
    if len({i["app"] for i in items}) < len(items):
        raise Problem("Each flag can be answered only once at a time.")
    now, changed = _now(c, s), 0
    for i in items:
        note, single = i["note"].strip(), {pid: x.strip() for pid, x in i["notes"].items()}
        if not set(i["answers"].values()) <= {"", *WORDS} or max(map(len, (note, *single.values()))) > 500:
            raise Problem("That answer is not valid.")
        f = now.get(i["app"])
        pictures = {p["id"]: p for p in f["pictures"]} if f else {}
        if not f or f["stamp"] != i["stamp"] or not {*i["answers"], *single} <= set(pictures):
            changed += 1
            continue
        if not i["answers"] and not single and note == f["note"]:
            continue  # it asks for nothing, so there is nothing to log
        for pid, answer in i["answers"].items():
            for m in pictures[pid]["moments"]:
                c.execute("DELETE FROM answers WHERE video_id = %s AND t = %s", [m["video_id"], m["t"]])
                if answer:
                    c.execute("INSERT INTO answers (video_id, t, app, answer, user_id) VALUES (%s, %s, %s, %s, %s)",
                              [m["video_id"], m["t"], f["kind"], answer, user["id"]])
        for pid, text in single.items():
            ms = pictures[pid]["moments"]
            for m in ms:
                c.execute("DELETE FROM picture_notes WHERE video_id = %s AND t = %s", [m["video_id"], m["t"]])
            if text:
                c.execute("INSERT INTO picture_notes (video_id, t, app, note, user_id) VALUES (%s, %s, %s, %s, %s)",
                          [ms[0]["video_id"], ms[0]["t"], f["kind"], text, user["id"]])
        if note != f["note"]:
            _note(c, user, s, f["app"], note)
        given = Counter(i["answers"].values())
        what = ", ".join(f"{given[w]} {w}" for w in (*WORDS, "") if given[w] and w) or ("nothing" if given else "only a note")
        log(c, user["id"], f"flag answered: {what}", s["exam_id"], f"{s['id']} {f['app']}", student=s["number"])
    return changed


def _note(c, user: dict, s: dict, app: str, note: str) -> None:
    c.execute("DELETE FROM notes WHERE student_id = %s AND app = %s", [s["id"], app])
    if note:
        c.execute("INSERT INTO notes (student_id, app, note, user_id) VALUES (%s, %s, %s, %s)", [s["id"], app, note, user["id"]])


def _open_again(c, pictures: list[dict]) -> None:
    for p in pictures:
        for m in p["moments"]:
            c.execute("DELETE FROM answers WHERE video_id = %s AND t = %s", [m["video_id"], m["t"]])


def _now(c, s: dict) -> dict[str, dict]:
    c.execute("SELECT 1 FROM students WHERE id = %s FOR UPDATE", [s["id"]])
    return {f["app"]: f for f in of_exam(c, s["exam_id"], s["id"]).get(s["id"], {"flags": []})["flags"]}


def separate(c, user: dict, s: dict, app: str, stamp: str, chosen: list[str], name: str) -> str:
    """Make a separate flag of some of a flag's pictures. Returns its app, or "" if the flag changed meanwhile. It has no answer yet."""
    name, f = " ".join(name.split()), _now(c, s).get(app)
    if not 1 <= len(name) <= 60:
        raise Problem("Give the separate flag a name of at most 60 characters.")
    its = [p for p in f["pictures"] if p["id"] in chosen] if f else []
    if not f or f["stamp"] != stamp or len(its) != len(set(chosen)):
        return ""
    if not 0 < len(its) < len(f["pictures"]):
        raise Problem("Choose at least one time, but not all of them.")
    set_id = new_id()
    c.execute("INSERT INTO sets (id, student_id, app, name, user_id) VALUES (%s, %s, %s, %s, %s)", [set_id, s["id"], f["kind"], name, user["id"]])
    for p in its:
        for m in p["moments"]:
            c.execute("INSERT INTO set_moments VALUES (%s, %s, %s) ON CONFLICT (video_id, t) DO UPDATE SET set_id = excluded.set_id", [m["video_id"], m["t"], set_id])
    _open_again(c, its)
    log(c, user["id"], "separate flag made", s["exam_id"], f"{s['id']} {f['kind']}/{set_id}", student=s["number"])
    return f"{f['kind']}/{set_id}"


def put_back(c, user: dict, s: dict, app: str, stamp: str) -> bool:
    """Undo separate(). If the two flags have different answers, the flag must be answered again. Returns whether it was done."""
    now = _now(c, s)
    f, home = now.get(app), now.get(app.split("/")[0])
    if not f or not f["set"] or f["stamp"] != stamp:
        return False
    if home and home["answer"] != f["answer"]:
        _open_again(c, f["pictures"] + home["pictures"])
    note = " / ".join(x["note"] for x in (home, f) if x and x["note"])
    if len(note) > 500:
        raise Problem("The two notes together are longer than 500 characters. Shorten one of them first.")
    _note(c, user, s, app, "")
    if not home or note != home["note"]:
        _note(c, user, s, f["kind"], note)
    c.execute("DELETE FROM sets WHERE id = %s", [f["set"]])
    log(c, user["id"], "separate flag put back", s["exam_id"], f"{s['id']} {app}", student=s["number"])
    return True


# What the professor decides

def results(c, exam: dict, rows: list[dict]) -> list[dict]:
    """The students with something that a person confirmed or marked. rows: students with their counts"""
    made = {d["student_id"]: d for d in c.execute("SELECT d.*, u.shown AS by, u.removed_at IS NOT NULL AS by_removed FROM decisions d JOIN students s ON s.id = d.student_id "
                                                  "JOIN users u ON u.id = d.user_id WHERE s.exam_id = %s",
                                                  [exam["id"]])}
    none = {"decision": "", "note": "", "by": "", "user_id": None, "by_removed": False, "at": None}
    return [{**s, "decision": (d := made.get(s["id"], none))["decision"], "decision_note": d["note"], "decided_by": d["by"], "decided_by_id": d["user_id"], "decided_by_removed": d["by_removed"],
             "decided_at": d["at"], "decision_stamp": str(d["at"] or "none"),
             "what": [f["name"] for f in s["apps"].values() if f["answer"] == "confirmed"],
             "often": [f["name"] + (f" ({f['sure']})" if f["sure"] > 1 else "") for f in s["apps"].values() if f["answer"] == "confirmed"]}
            for s in rows if s["confirmed"] or s["marked"] or s["id"] in made and made[s["id"]]["decision"]]


def report(c, exam: dict, s: dict) -> dict:
    """What people found about one student, with the best picture of each."""
    found = of_exam(c, exam["id"], s["id"])
    its = [f for f in found.get(s["id"], {"flags": []})["flags"] if f["answer"] == "confirmed"]
    for f in its:
        sure = [p for p in f["pictures"] if p["answer"] == "confirmed"]
        longest = max(sure, key=lambda p: p["duration"])
        f.update(sure=sure, url=picture_url(longest), explanation=longest["explanation"], times=[(_clock(p["start"]), p) for p in sure],
                 notes=[(at, x) for at, x, out in _notes(f) if not out])   # a note about a time that is left out is no evidence
    return {"flags": its, "marks": _marked(c, exam, s, found)}


def timeline(c, exam_id: str, student_id: str) -> list[dict]:
    """One student's videos, for a player: where each begins in the exam and how long it is, in seconds"""
    videos = flags.load(c, exam_id, student_id)[0].get(student_id, [])
    return [{"id": v["id"], "start": at, "length": v["duration"] or flags.USUAL} for v, at in zip(videos, flags.starts(videos))]


def _marked(c, exam: dict, s: dict, found: dict[str, dict]) -> list[dict]:
    return [{**m, "clock": _clock(m["start"])} for m in marks(c, exam["id"], found, s["id"]).get(s["id"], [])]


def _notes(f: dict) -> list[tuple[str, str, bool]]:
    """The notes about single pictures: (when, note, is the picture left out of the answer?)"""
    return [(_clock(p["start"]), p["note"], bool(f["out"]) and p["answer"] == "dismissed") for p in f["pictures"] if p["note"]]


def glance(c, exam: dict, s: dict) -> dict:
    """One student's flags and marks, short"""
    found = of_exam(c, exam["id"], s["id"])
    return {"flags": [{"name": f["name"], "answer": f["answer"], "note": f["note"], "notes": _notes(f), "times": len(f["pictures"]), "out": f["out"],
                       "first": _clock(f["pictures"][0]["start"])} for f in found.get(s["id"], {"flags": []})["flags"]],
            "marks": _marked(c, exam, s, found)}


def decide(c, user: dict, s: dict, decision: str, note: str, stamp: str | None = None) -> None:
    """stamp: the decision_stamp of what this professor was looking at. Another professor may have decided since.
    "none": nobody had decided. An empty field of a form would count as no stamp at all."""
    note = note.strip()
    if decision not in DECISIONS or len(note) > 2000:
        raise Problem("Choose one of the decisions, with a note of at most 2000 characters.")
    c.execute("SELECT 1 FROM students WHERE id = %s FOR UPDATE", [s["id"]])
    now = c.execute("SELECT d.*, u.shown FROM decisions d JOIN users u ON u.id = d.user_id WHERE d.student_id = %s", [s["id"]]).fetchone()
    if now and stamp is not None and now["user_id"] != user["id"] and stamp != str(now["at"]):
        raise Problem(f"{now['shown']} has saved a decision about this student meanwhile. Open the student again to see it, and then decide.")
    if now and (now["decision"], now["note"]) == (decision, note):
        return  # nothing new, so it stays the decision of who made it
    c.execute("INSERT INTO decisions (student_id, decision, note, user_id) VALUES (%(s)s, %(d)s, %(n)s, %(u)s) ON CONFLICT (student_id) "
              "DO UPDATE SET decision = %(d)s, note = %(n)s, user_id = %(u)s, at = clock_timestamp()",
              {"s": s["id"], "d": decision, "n": note, "u": user["id"]})
    log(c, user["id"], f"decision: {decision or 'not decided'}", s["exam_id"], s["id"], student=s["number"])


def looked(c, user: dict, exam_id: str, what: str, subject: str, **detail) -> None:
    """The review page asks for the same thing again and again, so it is logged at most once an hour."""
    if not c.execute("SELECT 1 FROM log WHERE subject = %s AND user_id = %s AND action = %s "
                     "AND at > now() - interval '1 hour'", [subject, user["id"], what]).fetchone():
        log(c, user["id"], what, exam_id, subject, **detail)


def _plain(cell):
    """Stop a spreadsheet from running text as a formula. Some split cells at semicolons, so there are none."""
    return re.sub(r"""^([\s"']*)(?=[=+@-])""", r"'\1", " ".join(cell.split()).replace(";", ",")) if isinstance(cell, str) else cell


def _clock(s: float) -> str:
    return f"{int(s) // 3600}:{int(s) // 60 % 60:02d}:{int(s) % 60:02d}"


def export(c, user: dict, exam: dict, students: list[dict]) -> str:
    """All flags of these students as CSV. Only a professor's has names and decisions."""
    found = of_exam(c, exam["id"])
    marked = marks(c, exam["id"], found)
    owner = exam["runs"]
    made = {s["id"]: DECISIONS[s["decision"]] for s in results(c, exam, students)} if owner else {}
    when = lambda at: at.astimezone().strftime("%Y-%m-%d %H:%M") if at else ""  # noqa: E731
    rows = []
    for s in students:
        who = [s["number"], *([s["name"], made.get(s["id"], "")] if owner else [])]
        x = found.get(s["id"], {"flags": [], "gone": {}})
        for f in x["flags"]:
            sure = [p for p in f["pictures"] if p["answer"] != "dismissed"] if f["answer"] != "dismissed" else f["pictures"]
            rows.append([*who, "AI", f["name"], len(f["pictures"]), len(f["pictures"]) - len(sure), " ".join(_clock(p["start"]) for p in sure),
                         round(sum(p["duration"] for p in sure)), f["severity"], sure[0]["explanation"], WORDS.get(f["answer"], ""), " / ".join([*filter(None, [f["note"]]), *(f"{at}{', left out:' if out else ''} {x}" for at, x, out in _notes(f))]),
                         f["by"], when(f["answered_at"]), f"{f['new']} new pictures since the last answer." if f["new"] else ""])
        for app, a in x["gone"].items():
            rows.append([*who, "AI", flags.name(app), "", "", "", "", "", "", WORDS[a["answer"]], "", a["username"], when(a["at"]),
                         "Checking again did not find this any more."])
        for m in marked.get(s["id"], []):
            rows.append([*who, "person", "", 1, 0, _clock(m["start"]), "", m["severity"], "", "Confirmed", m["note"], m["by"], when(m["at"]),
                         "The AI flags this by now." if m["flagged"] else "The AI missed this."])
    names = ["student", *(["name", "professor's decision"] if owner else []), "found by", "app", "times seen", "left out", "seen at", "seconds",
             "severity", "explanation", "answer", "note", "answered by", "answered at", "remark"]
    log(c, user["id"], "flags exported", exam["id"])
    return _table(names, rows)


def export_decisions(c, user: dict, exam: dict, students: list[dict]) -> str:
    """The students with confirmed flags and what the professor decided, as CSV. Only for professors."""
    log(c, user["id"], "decisions exported", exam["id"])
    return _table(["student", "name", "confirmed", "marked by people", "flags still open", "decision", "note"],
                  [[s["number"], s["name"], ", ".join(s["what"]), s["marked"], s["left"] + s["unsure"], DECISIONS[s["decision"]], s["decision_note"]]
                   for s in results(c, exam, students)])


def _table(names: list[str], rows: list[list]) -> str:
    out = io.StringIO()
    csv.writer(out, quoting=csv.QUOTE_ALL).writerows([names, *([_plain(x) for x in r] for r in rows)])
    return "﻿" + out.getvalue()

"""The admin's log: what people did, in words. Students appear only as numbers. What the AI model found, and what people answered or
decided, is left out. The entries themselves have more: `python -m examcandor log` prints them in full, for the developer on the server."""

import json
import re
from datetime import date, datetime, timedelta

from . import choices

KINDS = {"login": "Logins and passwords", "people": "People", "exam": "Exams and settings", "video": "Recordings and analysis",
         "review": "Reviewing", "result": "Decisions and sharing"}
SITE, LINK = "website", "link"  # who did it, if it was no account
PAGE = 100
MOST = 20_000  # entries read for one page. Many can be one line, or not be what is searched for
PERIODS = {"7": "Last 7 days", "30": "Last 30 days", "all": "All dates", "dates": "Choose dates…"}
IN = {"7": "in the last 7 days", "30": "in the last 30 days", "all": "in all dates", "dates": "in these dates"}
APART = timedelta(hours=1)  # the same thing done again after a longer break is another line


def many(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _took(minutes: int) -> str:
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{max(1, minutes)} min"


def _chose(d: dict) -> str:
    said = {"violation": "a violation"}
    its = [f"{choices.GROUPS[g]['name']} now {said.get(w, w)}" for g, w in d.get("now", {}).items() if g in choices.GROUPS]
    return "Changed what is allowed" + (": " if its or d.get("own") else "") + ", ".join(its + ["the note in own words"] * bool(d.get("own")))


# {action: (kind, text)}. The text gets who it was about, and the details. Older entries have no details.
WORDS = {
    "login": ("login", lambda who, d: "Logged in"),
    "login failed": ("login", lambda who, d: "Tried to log in with a wrong password"),
    "logout": ("login", lambda who, d: "Logged out"),
    "password changed": ("login", lambda who, d: "Changed their password"),
    "account created": ("people", lambda who, d: f"Added {who}" + (f" as {'an' if d['role'] == 'admin' else 'a'} {d['role']}" if "role" in d else "")),
    "account changed": ("people", lambda who, d: f"Changed the details of {who}"),
    "password reset": ("people", lambda who, d: f"Made a new code for {who}"),
    "account enabled": ("people", lambda who, d: f"Enabled {who}"),
    "account disabled": ("people", lambda who, d: f"Disabled {who}"),
    "account removed": ("people", lambda who, d: f"Removed {who}"),
    "account restored": ("people", lambda who, d: f"Restored {who}"),
    "account data deleted": ("people", lambda who, d: f"Deleted the personal details of {who}"),
    "exam handed over": ("people", lambda who, d: f"Gave the exam to {who}"),
    "exam created": ("exam", lambda who, d: "Made the exam"),
    "exam renamed": ("exam", lambda who, d: "Renamed the exam" + (f" from “{d['before']}” to “{d['name']}”" if "name" in d else "")),
    "choices changed": ("exam", lambda who, d: _chose(d)),
    "exam changed": ("exam", lambda who, d: "Changed the rules as text"),
    "interval changed": ("exam", lambda who, d: f"Set the check to one picture every {d['every']} seconds"),
    "exam deleted": ("exam", lambda who, d: "Deleted the exam"),
    "exam deletion undone": ("exam", lambda who, d: "Undid deleting the exam"),
    "exam given back": ("exam", lambda who, d: "Gave the deleted exam back to its professors"),
    "exam removed": ("exam", lambda who, d: "Removed the deleted exam for good"),
    "exam removal undone": ("exam", lambda who, d: "Undid removing the deleted exam"),
    "upload started": ("video", lambda who, d: "Started uploading" + (f" {many(d['videos'], 'video')}" if "videos" in d else "")),
    "upload finished": ("video", lambda who, d: "Finished uploading" + (f" {many(d['videos'], 'video')}" if "videos" in d else "")),
    "upload cancelled": ("video", lambda who, d: "Cancelled the upload"),
    "recordings added": ("video", lambda who, d: f"Chose the folder “{d['folder']}”: {many(d['students'], 'student')}, {many(d['videos'], 'video')}" if "folder" in d else "Added the recordings"),
    "recordings deleted": ("video", lambda who, d: "Deleted the recordings"),
    "professor chosen": ("video", lambda who, d: f"Chose {who} " + (f"for the folder “{d['folder']}”" if "folder" in d else "as a professor")),
    "professor taken off": ("video", lambda who, d: f"Took {who} off " + (f"the folder “{d['folder']}”" if "folder" in d else "the exam")),
    "checking started": ("video", lambda who, d: "Asked to start the analysis when the upload is finished" if d.get("waits") else
                         "Started analysing " + (many(d["videos"], "video") if "videos" in d else "the videos")),
    "checking again": ("video", lambda who, d: "Started analysing " + (many(d["videos"], "video") if "videos" in d else "the videos") + " again"),
    "checking stopped": ("video", lambda who, d: "Stopped the analysis" + (f" after {d['done']:,} of {many(d['videos'], 'video')}" if "videos" in d else "")),
    "checking finished": ("video", lambda who, d: f"Analysis complete: {many(d['videos'], 'video')} in {_took(d['minutes'])}" +
                          (f". {many(d['failed'], 'video')} could not be analysed" if d["failed"] else "")),
    "results imported": ("video", lambda who, d: "Brought in the results of an earlier analysis"),
    "reviewer assigned": ("review", lambda who, d: f"Added {who} as a reviewer"),
    "reviewer taken off": ("review", lambda who, d: f"Took {who} off as a reviewer"),
    "reviewers set": ("review", lambda who, d: "Saved the reviewers"),
    "students assigned": ("review", lambda who, d: "Shared out " + (many(d["students"], "student") if "students" in d else "the students")),
    "flag answered": ("review", lambda who, d: "Answered flags"),
    "student opened": ("review", lambda who, d: "Opened students"),
    "video watched": ("review", lambda who, d: "Watched videos"),
    "missed moment marked": ("review", lambda who, d: "Marked something in a video" + _of(d)),
    "missed moment removed": ("review", lambda who, d: "Removed a mark in a video" + _of(d)),
    "separate flag made": ("review", lambda who, d: "Made a separate flag" + _of(d)),
    "separate flag put back": ("review", lambda who, d: "Put a separate flag back" + _of(d)),
    "flags exported": ("review", lambda who, d: "Downloaded the flags as a CSV file"),
    "decision": ("result", lambda who, d: "Decided about students"),
    "decisions exported": ("result", lambda who, d: "Downloaded the decisions as a CSV file"),
    "results shared": ("result", lambda who, d: "Shared the results with a link" + (f" for {d['days']} days" if "days" in d else "")),
    "sharing stopped": ("result", lambda who, d: "Stopped sharing the results"),
    "shared results opened": ("result", lambda who, d: "Opened the shared results"),
    "shared recording watched": ("result", lambda who, d: "Watched a shared recording"),
}
GROUPS = {"flag answered": "answer", "student opened": "look", "video watched": "look", "decision": "decide",
          "shared recording watched": "shared"}  # many of these are one line


def _of(d: dict) -> str:
    return f" of student {d['student']}" if "student" in d else ""


def _numbers(c, rows: list[dict]) -> None:
    """Older entries have the student or video only as a code. Put their numbers into the details, if they still exist."""
    old = [r for r in rows if "student" not in r["detail"] and r["subject"] and (r["base"] in GROUPS or r["base"].startswith(("missed", "separate")))]
    codes = [r["subject"].split()[0] for r in old]
    if not codes:
        return
    its = {r["id"]: {"student": r["number"]} for r in c.execute("SELECT id, number FROM students WHERE id = ANY(%s)", [codes])}
    its |= {r["id"]: {"student": r["number"], "video": r["position"]} for r in c.execute(
        "SELECT v.id, v.position, s.number FROM videos v JOIN students s ON s.id = v.student_id WHERE v.id = ANY(%s)", [codes])}
    its |= {r["id"]: {"student": r["number"]} for r in c.execute(
        "SELECT m.id, s.number FROM marks m JOIN videos v ON v.id = m.video_id JOIN students s ON s.id = v.student_id WHERE m.id = ANY(%s)", [codes])}
    for r, code in zip(old, codes):
        r["detail"] = {**r["detail"], **its.get(code, {})}


def people(c) -> dict[str, dict]:
    return {u["id"]: u for u in c.execute("SELECT id, shown, role, removed_at IS NOT NULL AS removed FROM users ORDER BY shown")}


def exam_names(c) -> dict[str, str]:
    """Every exam in the log, also those that are deleted"""
    gone = {r["exam_id"]: r["name"] for r in c.execute("SELECT exam_id, detail->>'name' AS name FROM log WHERE action = 'exam deleted' ORDER BY id")}
    now = {e["id"]: e["name"] for e in c.execute("SELECT id, name FROM exams WHERE deleted_at IS NULL")}
    seen = [r["exam_id"] for r in c.execute("SELECT DISTINCT exam_id FROM log WHERE exam_id IS NOT NULL")]
    return dict(sorted(((e, now.get(e) or f"{gone.get(e) or 'Exam without a name'} (deleted)") for e in seen), key=lambda x: x[1].lower()))


def _day(text: str | None, usual: date | None) -> date | None:
    """text: from the address. None: not given. Empty: no limit"""
    try:
        its = date.fromisoformat(text) if text else None
    except ValueError:
        return usual
    return usual if text is None or its and not 2000 <= its.year <= 2100 else its


def asked(params) -> dict:
    """The filters, from the page's address"""
    today = datetime.now().date()
    f = {k: str(params.get(k, "")).replace("\0", "").strip()[:200] for k in ("q", "who", "kind", "exam", "before")}
    period = params.get("period") or ("dates" if "from" in params or "to" in params else "7")  # an address from before has only dates
    f["period"] = period = period if period in PERIODS else "7"
    if period == "dates":
        f |= {"from": _day(params.get("from"), today - timedelta(days=6)), "to": _day(params.get("to"), today)}
    else:
        f |= {"from": None if period == "all" else today - timedelta(days=int(period) - 1), "to": None if period == "all" else today}
    f["any"] = any(f[k] for k in ("q", "who", "kind", "exam")) or period != "7"
    f["in"] = IN[period]
    return f


def _query(f: dict) -> tuple[str, dict]:
    where, v = ["true"], {}

    def start(d: date) -> datetime:
        return datetime(d.year, d.month, d.day).astimezone()
    if f["from"]:
        where, v["from"] = [*where, "at >= %(from)s"], start(f["from"])
    if f["to"]:
        where, v["to"] = [*where, "at < %(to)s"], start(f["to"] + timedelta(days=1))
    if f["who"] in (SITE, LINK):
        where.append(f"user_id IS NULL AND action {'' if f['who'] == LINK else 'NOT '}LIKE 'shared %%'")
    elif f["who"]:
        where, v["who"] = [*where, "user_id = %(who)s"], f["who"]
    if f["exam"]:
        where, v["exam"] = [*where, "exam_id = %(exam)s"], f["exam"]
    if f["kind"] in KINDS:
        where, v["actions"] = [*where, "split_part(action, ':', 1) = ANY(%(actions)s)"], [a for a, (k, _) in WORDS.items() if k == f["kind"]]
    return " AND ".join(where), v


def _matcher(q: str):
    """Every word must be in the entry. A number must be the whole number, so that 1 does not find student 14."""
    words = q.lower().split()
    numbers = [w.replace(",", "") for w in words if re.fullmatch(r"\d[\d,]*", w)]
    words = [w for w in words if not re.fullmatch(r"\d[\d,]*", w)]

    def matches(text: str) -> bool:
        text = text.lower()
        return all(w in text for w in words) and (not numbers or set(numbers) <= {n.replace(",", "") for n in re.findall(r"\d[\d,]*", text)})
    return matches


def _entry(r: dict, who: dict[str, dict], exams: dict[str, str]) -> dict:
    kind, text = WORDS.get(r["base"], ("exam", lambda w, d: r["base"].capitalize()))
    by = who.get(r["user_id"]) or ({"shown": "Somebody with the link", "role": "No login"} if r["base"].startswith("shared ") else
                                   {"shown": "Somebody unknown", "role": ""} if r["user_id"] else {"shown": "The website", "role": "By itself"})
    d = r["detail"]
    return {"at": r["at"].astimezone(), "who": by["shown"], "removed": by.get("removed", False), "role": by["role"].capitalize() if r["user_id"] else by["role"],
            "kind": kind, "text": text(who.get(r["subject"], {}).get("shown", "somebody"), d), "exam": exams.get(r["exam_id"], ""),
            # Only a violation can be watched with the link, so the number would tell the decision. How many there were would hint at it.
            "group": GROUPS.get(r["base"]), "student": None if r["base"].startswith("shared ") else d.get("student"), "its": {}, "last": None}


def _add(e: dict, r: dict, at: datetime) -> None:
    """Put an entry into the line e. Only what the line says is kept, because there can be very many: its = {student: {at, flags, videos, opened}}"""
    e["last"], d = at, r["detail"]
    x = e["its"].setdefault(d.get("student"), {"at": at, "flags": set(), "videos": set(), "opened": False})
    if r["base"] == "flag answered":
        x["flags"].add(r["subject"])
    elif r["base"] == "video watched":
        x["videos"].add((r["subject"], d.get("video")))
    elif r["base"] == "student opened":
        x["opened"] = True


def _said(e: dict) -> None:
    """Say a group in one line, with the students in it if there are several."""
    if e["group"] in (None, "shared"):
        return
    its = e["its"]
    name = lambda n: f"student {n}" if n else "a deleted student"  # noqa: E731
    one = name(next(iter(its))) if len(its) == 1 else ""
    if e["group"] == "answer":
        e["text"] = f"Answered {many(sum(len(x['flags']) for x in its.values()), 'flag')}" + (f" of {one}" if one else "")
        parts = [(n, x, f": {many(len(x['flags']), 'flag')}") for n, x in its.items()]
    elif e["group"] == "decide":
        e["text"] = f"Decided about {one or many(len(its), 'student')}"
        parts = [(n, x, "") for n, x in its.items()]
    else:
        opened, videos = sum(x["opened"] for x in its.values()), sum(len(x["videos"]) for x in its.values())
        e["text"] = " and ".join(filter(None, [f"opened {one or many(opened, 'student')}" if opened else "", f"watched {many(videos, 'video')}" + (f" of {one}" if one and not opened else "") if videos else ""]))
        e["text"] = e["text"][0].upper() + e["text"][1:]
        parts = [(n, x, "") for n, x in its.items()]
        for i, (n, x, _) in enumerate(parts):
            which = sorted(p for _, p in x["videos"] if p)
            parts[i] = (n, x, f", video{'s' if len(which) > 1 else ''} {', '.join(map(str, which))}" if which else "")
    e["more"] = [f"{x['at']:%H:%M} {name(n).capitalize()}{after}" for n, x, after in parts] if not one else []


def read(c, f: dict) -> dict:
    """One page of the log, the newest first: {entries, next: where the next page begins, or ""}"""
    where, values = _query(f)
    who, exams, matches = people(c), exam_names(c), _matcher(f["q"])
    at, _, number = f["before"].partition("/")
    try:
        last = (datetime.fromisoformat(at), int(number)) if number else None
    except ValueError:
        last = None
    out, open_, seen = [], {}, 0

    def part(next_: str) -> dict:
        for x in out:
            _said(x)
        return {"entries": out, "next": next_}
    after = " AND (at, id) < (%(at)s, %(id)s)" if last else ""
    with c.cursor(name="log") as cur:  # read in parts, because a page is mostly full after the first
        cur.execute(f"SELECT *, split_part(action, ':', 1) AS base FROM log WHERE {where}{after} ORDER BY at DESC, id DESC",
                    {**values, **({"at": last[0], "id": last[1]} if last else {})})
        while rows := cur.fetchmany(1000):
            if seen >= MOST:
                return part(f"{last[0].isoformat()}/{last[1]}")
            seen += len(rows)
            _numbers(c, rows)
            for r in rows:
                e = _entry(r, who, exams)
                before, last = last, (r["at"], r["id"])
                if not matches(f"{e['who']} {e['role']} {e['text']} {e['exam']}" + (f" student {e['student']}" if e["student"] else "")):
                    continue
                key = (r["user_id"], r["exam_id"], e["group"], e["at"].date())
                home = open_.get(key) if e["group"] else None
                if home and home["last"] - e["at"] > APART:
                    home = None
                if not home:
                    if len(out) == PAGE:
                        return part(f"{before[0].isoformat()}/{before[1]}")
                    out.append(e)
                    if e["group"]:
                        open_[key] = home = e
                    else:  # what this person did before something else is a line of its own
                        open_ = {k: x for k, x in open_.items() if k[0] != r["user_id"] or k[2] == "shared"}
                if e["group"]:
                    _add(home, r, e["at"])
    return part("")


def full(c):
    """Every entry with everything that is known about it, the oldest first, one line each: when | who | action | exam | whom | details. With names of students and what
    was decided, so never for a page. The names are looked up now: an entry has only codes, because it cannot be deleted and a person's data can."""
    clean = lambda x: "".join(ch if ch.isprintable() else "?" for ch in str(x))  # noqa: E731  a name could steer the terminal
    with c.cursor(name="full") as cur:
        cur.execute("""SELECT l.*, u.username, u.shown, u.role, e.name AS exam, t.username AS other, t.shown AS other_shown, s.number, s.name AS student, v.position
            FROM log l LEFT JOIN users u ON u.id = l.user_id LEFT JOIN exams e ON e.id = l.exam_id LEFT JOIN users t ON t.id = l.subject
            LEFT JOIN marks m ON m.id = split_part(l.subject, ' ', 1) LEFT JOIN videos v ON v.id = coalesce(m.video_id, split_part(l.subject, ' ', 1))
            LEFT JOIN students s ON s.id = coalesce(v.student_id, split_part(l.subject, ' ', 1)) ORDER BY l.at, l.id""")
        for r in cur:
            who = f"{r['shown']} ({r['username']}, {r['role']})" if r["username"] else r["user_id"] or ("somebody with the link" if r["action"].startswith("shared ") else "the website")
            about = [f"student {r['number']} “{r['student']}”" if r["number"] else "", f"video {r['position']}" if r["position"] else "", f"{r['other_shown']} ({r['other']})" if r["other"] else "",
                     f"[{r['subject']}]" if r["subject"] else ""]
            exam = f"exam “{r['exam']}” [{r['exam_id']}]" if r["exam"] else f"deleted exam [{r['exam_id']}]" if r["exam_id"] else ""
            yield clean(" | ".join([f"{r['at'].astimezone():%Y-%m-%d %H:%M:%S}", who, r["action"], exam, " ".join(filter(None, about)), json.dumps(r["detail"], ensure_ascii=False) if r["detail"] else ""]))

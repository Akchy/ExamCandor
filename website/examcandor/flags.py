"""Flags: one student and one app each, with a picture for every time it was seen.

The method looks at a student's screen every few seconds and reports moments. Moments of the same app close together are
one picture. All of a student's pictures of one app are one flag, which a person answers as a whole. A person can make a
separate flag of some of them: its app is then "email/3f2a", with the set's id."""

import re
from pathlib import PurePath

from . import choices

TOGETHER = 2.5  # moments at most this many times the exam's interval apart are one picture: 12.5 seconds at one every 5
USUAL = 300.0    # a video that is not checked yet counts as 5 minutes

# The AI model does not always use the same word for the same thing.
SAME = {"aitool": "ai", "aiassistant": "ai", "suspiciousai": "ai", "chatbot": "ai", "googleaioverview": "aioverview", "googlechat": "googlechat",
        "shareddocs": "shareddoc", "shareddocument": "shareddoc", "googledocs": "gdocs", "gmail": "email", "outlook": "email", "mail": "email",
        "msword": "word", "microsoftteams": "teams", "googlemeet": "meet", "anydesk": "remote", "teamviewer": "remote"}
NAMES = {"aioverview": "AI answer in a search", "aimode": "Google AI Mode", "chatgpt": "ChatGPT", "gdocs": "Google Docs", "ai": "Other AI tool",
         "wechat": "WeChat", "whatsapp": "WhatsApp", "deepseek": "DeepSeek", "metaai": "Meta AI", "rocketchat": "Rocket.Chat",
         "googlechat": "Google Chat", "chat": "Other chat", "teams": "Microsoft Teams", "meet": "Google Meet", "remote": "Remote control",
         "office": "Office online", "word": "Microsoft Word", "hackmd": "HackMD", "shareddoc": "Shared document", "gist": "GitHub Gist",
         "unreadable": "Unclear to the AI", "other": "Something else"}


def app_of(tag: str, known: set[str]) -> str:
    """The app a moment is about. Words that only the AI model thought of go together, or each would be its own flag."""
    tag = re.sub(r"[^\w]|_", "", tag.lower())
    tag = SAME.get(tag, tag)
    return tag if tag in choices.OF or tag in known or tag == "unreadable" else "other"


def name(app: str) -> str:
    app = app.split("/")[0]
    return NAMES.get(app) or app[:1].upper() + app[1:]


# The recorder puts the exam time in the file name, such as ..._00_20_10_-_00_25_10.mp4
TIMES = re.compile(r"(\d{1,2})_(\d{2})_(\d{2})_-_(\d{1,2})_(\d{2})_(\d{2})$")


def starts(videos: list[dict]) -> list[float]:
    """When each of a student's videos starts, in seconds of exam time."""
    found = []
    for v in videos:
        m = TIMES.search(PurePath(v["original"]).stem)
        h1, m1, s1, h2, m2, s2 = map(int, m.groups()) if m else (0,) * 6
        start, end = h1 * 3600 + m1 * 60 + s1, h2 * 3600 + m2 * 60 + s2
        if not m or end < start:  # without a time in every name, the videos are laid end to end
            at, found = 0.0, []
            for w in videos:
                found.append(round(at, 2))
                at += w["duration"] or USUAL
            return found
        found.append(float(start))
    return found


def key(video_id: str, t: float) -> str:
    return f"{video_id}-{t:g}"


def group(videos: list[dict], moments: dict[str, list[dict]], exam: dict) -> tuple[list[dict], dict[str, int]]:
    """(one student's flags, {app the professor allows: pictures that are hidden}). videos: in order.
    moments: {video id: its moments}. exam: its choices, list of names and interval."""
    known, chosen = choices.labels(exam["blocked"]), exam["choices"] or {}
    apps: dict[str, list[dict]] = {}
    for v, start in zip(videos, starts(videos)):
        for m in moments.get(v["id"], []):
            apps.setdefault(app_of(m["tag"], known), []).append({**m, "video": v["position"], "at": round(start + m["t"], 2)})
    flags, hidden = [], {}
    for app, its in apps.items():
        pictures: list[dict] = []
        choice = chosen.get(choices.group_of(app))
        for m in sorted(its, key=lambda m: m["at"]):
            if choice == "suspicious":
                m["severity"] = "suspicious"
            if pictures and m["at"] - pictures[-1]["moments"][-1]["at"] <= TOGETHER * exam["every"]:
                pictures[-1]["moments"].append(m)
            else:
                pictures.append({"moments": [m]})
        if choice == "allowed":
            hidden[app] = len(pictures)
            continue
        for p in pictures:
            ms = p["moments"]
            worst = next((m for m in ms if m["severity"] == "violation"), ms[0])
            p.update(id=key(ms[0]["video_id"], ms[0]["t"]), severity=worst["severity"], start=ms[0]["at"], end=ms[-1]["at"],
                     duration=round(ms[-1]["at"] - ms[0]["at"] + exam["every"], 2), rule=worst["rule"], explanation=worst["explanation"],
                     evidence=list(dict.fromkeys(e for m in ms for e in m["evidence"]))[:8])
        worst = min(p["severity"] != "violation" for p in pictures)
        order, sets = (app in ("other", "unreadable"), worst, -len(pictures), app), {}
        for p in pictures:
            m = next((m for m in p["moments"] if m.get("set_app") == app), None)
            sets.setdefault((m["set_id"], m["set_name"]) if m else ("", ""), []).append(p)
        for (sid, said), its in sets.items():   # what is in no set comes first, then each set
            flags.append({"app": f"{app}/{sid}" if sid else app, "kind": app, "set": sid, "of": name(app), "name": f"{name(app)}: {said}" if sid else name(app), "pictures": its,
                          "severity": "violation" if any(p["severity"] == "violation" for p in its) else "suspicious",
                          "order": (*order, sid != "", its[0]["start"])})
    return sorted(flags, key=lambda f: f.pop("order")), hidden


def load(c, exam_id: str, student_id: str | None = None) -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
    """({student id: videos in order}, {video id: moments}), for an exam or one of its students"""
    who = [exam_id, student_id, student_id]
    videos: dict[str, list[dict]] = {}
    for v in c.execute("SELECT v.id, v.student_id, v.position, v.original, v.duration FROM videos v JOIN students s "
                       "ON s.id = v.student_id WHERE s.exam_id = %s AND (%s::text IS NULL OR s.id = %s) "
                       "ORDER BY v.student_id, v.position", who):
        videos.setdefault(v["student_id"], []).append(v)
    moments: dict[str, list[dict]] = {}
    for m in c.execute("SELECT m.*, x.set_id, g.name AS set_name, g.app AS set_app FROM moments m JOIN videos v ON v.id = m.video_id JOIN students s ON s.id = v.student_id "
                       "LEFT JOIN set_moments x ON x.video_id = m.video_id AND x.t = m.t LEFT JOIN sets g ON g.id = x.set_id "
                       "WHERE s.exam_id = %s AND (%s::text IS NULL OR s.id = %s)", who):
        moments.setdefault(m["video_id"], []).append(m)
    return videos, moments

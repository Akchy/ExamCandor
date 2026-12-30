"""Where an exam is, and what waits for whom. For the first page and the exam's overview."""

from collections import Counter

from . import checking, recordings, review, share


def reviewed(s: dict) -> bool:
    """Is everything about this student looked at, with no doubt left?"""
    return bool(s["videos"]) and s["checked"] + s["failed"] >= s["videos"] and not s["left"] and not s["unsure"]


def many(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def next_student(rows: list[dict]) -> dict | None:
    """One that was begun but not finished, or else the one with the most flags left."""
    return max((s for s in rows if s["left"]), key=lambda s: (s["flags"] > s["left"], s["left"]), default=None)


def facts(c, user: dict, exam: dict) -> dict:
    """The students this person sees, how the check is going, and the counts that the pages show"""
    rows = recordings.students(c, user, exam)
    p = checking.progress(c, exam)
    results = review.results(c, exam, rows) if exam["runs"] else []
    doubts = sum((Counter(s["doubts"]) for s in rows), Counter())
    shown = {u["id"]: u["shown"] for u in c.execute("SELECT id, shown FROM users WHERE id = ANY(%s) ORDER BY shown", [list(doubts)])} if doubts else {}
    return {"doubts": [(name, doubts[uid]) for uid, name in shown.items() if uid != user["id"]], "kept": doubts[user["id"]],   # who was not sure, and how often
            "students": rows, "p": p, "results": results, "reviewed": sum(map(reviewed, rows)),
            **{k: sum(s[k] for s in rows) for k in ("videos", "bytes", "flags", "left", "unsure")},
            "decided": sum(bool(s["decision"]) for s in results), "undecided": sum(reviewed(s) and not s["decision"] for s in results),
            "violations": sum(s["decision"] == "violation" for s in results), "shared": share.current(c, exam["id"]),   # the link that works now
            "begun": exam["files"] == "ready" and p["state"] != "not started"}


def stage(exam: dict, f: dict) -> tuple[int, str]:
    """(1 recordings, 2 checking, 3 review, 4 decisions or 5 finished, that in words)"""
    p = f["p"]
    if exam["files"] != "ready":
        return 1, {"none": "No recordings yet", "uploading": "The upload is not finished"}.get(exam["files"], "The recordings are being deleted")
    if p["state"] == "not started":
        return 1, "Ready to start"
    if p["state"] != "finished":
        word, m = {"checking": "Checking", "stopping": "Stopping", "stopped": "Stopped"}[p["state"]], p["minutes_left"]
        return 2, f"{word}: {p['done']:,} of {p['total']:,} videos" + ("" if not m else f". About {m / 60:.0f} h left" if m >= 90 else f". About {m} min left")
    if f["left"] or f["unsure"]:
        return 3, f"Review: {f['reviewed']} of {many(len(f['students']), 'student')} done"
    open_ = len(f["results"]) - f["decided"]
    return (4, f"Decisions: {f['decided']} of {len(f['results'])} made") if open_ else (5, "Finished")


def todos(exam: dict, f: dict, reviewers: list[dict]) -> list[dict]:
    """What waits for the professor, the most important first: {icon, title, text, button, href, or fields to post to it}"""
    at, p, out = f"/exams/{exam['id']}", f["p"], []

    def add(icon, title, text, button, href, **post):
        out.append({"icon": icon, "title": title, "text": text, "button": button, "href": href, "post": post})
    if not f["begun"]:
        if exam["files"] in ("none", "uploading", "ready"):
            add("folder", "The new exam is not finished", "", "Complete setup", f"{at}/setup")
        return out
    if p["state"] == "stopped":
        add("gear", "The check is stopped", f"{p['done']:,} of {p['total']:,} videos are checked.", "Carry on checking", f"{at}/check", what="start")
    active = any(r["active"] for r in reviewers)
    for r in reviewers:
        its = sum(s["reviewer_id"] == r["id"] for s in f["students"])
        if r["removed"] and its:
            name = r["shown"].removesuffix(" (left)")
            title = f"{many(its, 'student')} {'has' if its == 1 else 'have'} no active reviewer"
            text = f"{name} {'has left' if name != r['shown'] else 'was removed'}. The answers given so far stay."
            if active:
                add("people", title, text, "Share them equally", f"{at}/replace", reviewer=r["id"])
            else:
                add("people", title, text, "Choose another reviewer", f"{at}/setup#reviewers")
    if f["unsure"]:
        only = len(f["doubts"]) + bool(f["kept"]) == 1
        text = " ".join([f"{name} was not sure{'' if only else f' about {k}'}." for name, k in f["doubts"]] +
                        ([("You were not sure." if only else f"You kept {f['kept']} for later.")] if f["kept"] else []))
        title = f"{many(f['unsure'], 'flag')} need{'s' if f['unsure'] == 1 else ''} your view" if f["doubts"] else f"{many(f['unsure'], 'flag')} you kept for later"
        add("ask", title, text, "Look at it" if f["unsure"] == 1 else "Look at them", f"{at}/review?show=unsure")
    mine = [s for s in f["students"] if not s["reviewer_id"]]  # without a reviewer, a student is the professor's own work
    if own := sum(s["left"] for s in mine):
        add("flag", f"{many(own, 'flag')} to review yourself", "These students have no reviewer.",
            "Continue reviewing" if any(x["flags"] > x["left"] for x in mine) else "Start reviewing", f"{at}/review#{next_student(mine)['id']}")
    if f["undecided"]:
        n = f["undecided"]
        add("flag", f"{many(n, 'student')} to decide about", f"{'This student has' if n == 1 else 'They have'} something confirmed or marked, and the review is finished.", "Decide", f"{at}/results")
    if a := review.advice(review.by_app(f["students"]), exam):
        add("alert", f"Is this really forbidden: {a['name']}?", f"People dismissed {a['dismissed']} of the {a['decided']} flags about it. If it is allowed, the "
            f"{many(a['left'], 'flag')} left need{'s' if a['left'] == 1 else ''} no answer.", "Change what is allowed", f"{at}/setup#allowed")
    if p["failed"] and p["state"] == "finished":
        add("alert", f"{many(p['failed'], 'video')} could not be checked", "The file may be damaged. Try again, or watch " + ("it" if p["failed"] == 1 else "them") + " yourself.",
            "Try again", f"{at}/check", what="start")
    return out


def owner_card(c, user: dict, exam: dict, reviewers: list[dict]) -> dict:
    f = facts(c, user, exam)
    n, line = stage(exam, f)
    return {**exam, "students": len(f["students"]), "stage": n, "line": line, "waiting": todos(exam, f, reviewers)}


def reviewer_card(c, user: dict, exam: dict) -> dict:
    """The same for a reviewer: their own students and flags. over: nothing is left for them. href: where the button goes"""
    f = facts(c, user, exam)
    rows, p = f["students"], f["p"]
    being = sum(s["checked"] + s["failed"] < s["videos"] for s in rows) if f["begun"] else 0
    following, at = next_student(rows), f"/exams/{exam['id']}/review"
    return {**exam, "students": len(rows), "flags": f["flags"], "left": f["left"], "being": being, "begun": f["begun"], "stopped": p["state"] == "stopped",
            "over": f["begun"] and not f["left"] and not being, "href": f"{at}#{following['id']}" if following else f"{at}?show=all"}

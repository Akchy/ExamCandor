"""Exams, and who may open them."""

import re

from psycopg.types.json import Jsonb

from . import checking, choices
from .accounts import Problem, new_id
from .db import log

MAX_RULES = 20_000


def fill_blocked(c) -> None:
    """Exams made before each exam had its own list of names, or the choices that the rules are written from."""
    c.execute("UPDATE exams SET blocked = %s WHERE blocked IS NULL", [choices.NAMES])
    rules, names = choices.write(choices.USUAL, "")
    c.execute("UPDATE exams SET choices = %s WHERE choices IS NULL AND trim(E' \\n' FROM rules) = %s AND trim(E' \\n' FROM blocked) = %s",
              [Jsonb(choices.USUAL), rules, names])


# {id, shown, removed, active} of each professor of the exam e
PROFESSORS = ("(SELECT json_agg(json_build_object('id', u.id, 'shown', u.shown, 'removed', u.removed_at IS NOT NULL, 'active', u.active) ORDER BY u.shown) "
              "FROM exam_professors p JOIN users u ON u.id = p.user_id WHERE p.exam_id = e.id) AS professors")


def mine(c, user: dict) -> list[dict]:
    """The only exams this person may know about. Admins only get names and sizes, from deleted.every.
    runs: is this person one of its professors? others: its other professors. maker: who made it, if that is none of them"""
    its = c.execute(
        f"SELECT e.*, {PROFESSORS}, m.shown AS maker, m.removed_at IS NOT NULL AS maker_removed, %(role)s = 'professor' AS runs FROM exams e "
        "LEFT JOIN users m ON m.id = e.created_by AND NOT EXISTS (SELECT 1 FROM exam_professors p WHERE p.exam_id = e.id AND p.user_id = m.id) "
        "WHERE e.deleted_at IS NULL AND ((%(role)s = 'professor' AND EXISTS (SELECT 1 FROM exam_professors p WHERE p.exam_id = e.id AND p.user_id = %(id)s)) "
        "OR (%(role)s = 'reviewer' AND EXISTS (SELECT 1 FROM exam_reviewers r WHERE r.exam_id = e.id AND r.user_id = %(id)s))) ORDER BY e.created_at DESC",
        user).fetchall()
    return [{**e, "others": [p for p in e["professors"] or [] if p["id"] != user["id"]]} for e in its]


def recent(c, user: dict) -> list[dict]:
    """Names for the menu"""
    return [{"id": e["id"], "name": e["name"]} for e in mine(c, user)[:8]]


def get(c, user: dict, exam_id: str, owner: bool = False) -> dict | None:
    """The exam if this person may open it, or with owner=True, change it."""
    exam = next((e for e in mine(c, user) if e["id"] == exam_id), None)
    return exam if exam and (not owner or exam["runs"]) else None


def _name(name: str) -> str:
    name = " ".join(name.split())
    if not 1 <= len(name) <= 100:
        raise Problem("Give the exam a name of at most 100 characters.")
    return name


def create(c, user: dict, name: str, like: str = "") -> str:
    """like: an earlier exam of this professor, whose settings and reviewers the new one starts with"""
    exam_id, old = new_id(), get(c, user, like, owner=True) if like else None
    if like and not old:
        raise Problem("That earlier exam no longer exists. Choose again.")
    rules, blocked = choices.write(choices.USUAL, "")
    old = old or {"choices": choices.USUAL, "own_words": "", "rules": rules, "blocked": blocked}
    c.execute("INSERT INTO exams (id, name, created_by, choices, own_words, rules, blocked) VALUES (%s, %s, %s, %s, %s, %s, %s)",
              [exam_id, _name(name), user["id"], Jsonb(old["choices"]) if old["choices"] is not None else None, old["own_words"],
               old["rules"], old["blocked"]])
    c.execute("INSERT INTO exam_professors VALUES (%s, %s)", [exam_id, user["id"]])
    if like:
        c.execute("INSERT INTO exam_reviewers SELECT %s, r.user_id FROM exam_reviewers r JOIN users u ON u.id = r.user_id "
                  "WHERE r.exam_id = %s AND u.active", [exam_id, like])
    log(c, user["id"], "exam created", exam_id)
    return exam_id


def rename(c, user: dict, exam_id: str, name: str) -> None:
    before, name = c.execute("SELECT name FROM exams WHERE id = %s FOR UPDATE", [exam_id]).fetchone()["name"], _name(name)
    if name != before:  # the steps of a new exam are saved again and again
        c.execute("UPDATE exams SET name = %s WHERE id = %s", [name, exam_id])
        log(c, user["id"], "exam renamed", exam_id, before=before, name=name)


def look_every(c, user: dict, exam_id: str, seconds: int) -> None:
    """Take one picture every so many seconds. Fixed once the check has begun, so that one exam never mixes two."""
    if seconds not in checking.EVERY:
        raise Problem("Choose one picture every 5, 10, 15 or 20 seconds.")
    c.execute("SELECT pg_advisory_xact_lock(4)")  # the one of checking.claim: no video is taken meanwhile
    e = c.execute("SELECT every, checking OR EXISTS (SELECT 1 FROM videos v JOIN students s ON s.id = v.student_id WHERE s.exam_id = e.id AND v.state <> 'new') "
                  "AS begun FROM exams e WHERE id = %s FOR UPDATE", [exam_id]).fetchone()
    if seconds == e["every"]:
        return
    if e["begun"]:
        raise Problem("The check has begun, so the time between pictures can no longer be changed.")
    c.execute("UPDATE exams SET every = %s WHERE id = %s", [seconds, exam_id])
    log(c, user["id"], "interval changed", exam_id, every=seconds)


def choose(c, user: dict, exam_id: str, chosen: dict[str, str], own: str) -> None:
    """Set what is allowed. Flags that were already found follow it at once; the AI model uses it for the next check."""
    own = own.replace("\r\n", "\n").strip()
    if set(chosen) != set(choices.GROUPS) or not set(chosen.values()) <= set(choices.WORDS):
        raise Problem("Choose for every kind of app.")
    if len(own) > 5000:
        raise Problem("Your own words cannot be longer than 5000 characters.")
    old = c.execute("SELECT choices, own_words FROM exams WHERE id = %s FOR UPDATE", [exam_id]).fetchone()
    c.execute("UPDATE exams SET choices = %s, own_words = %s, rules = %s, blocked = %s WHERE id = %s",
              [Jsonb(chosen), own, *choices.write(chosen, own), exam_id])
    now = {g: w for g, w in chosen.items() if w != (old["choices"] or {}).get(g)}
    if now or own != old["own_words"]:
        log(c, user["id"], "choices changed: " + ", ".join(f"{g} {w}" for g, w in chosen.items()), exam_id, now=now, own=own != old["own_words"])


def update(c, user: dict, exam_id: str, rules: str, blocked: str) -> None:
    """Set the rules as text. From then on nothing is written from the choices."""
    rules, blocked = (x.replace("\r\n", "\n").strip() for x in (rules, blocked))
    if not rules or len(rules) > MAX_RULES:
        raise Problem(f"The rules cannot be empty or longer than {MAX_RULES} characters.")
    if len(blocked) > MAX_RULES:
        raise Problem(f"The list of names cannot be longer than {MAX_RULES} characters.")
    for line in (x.split("#", 1)[0].strip() for x in blocked.splitlines()):
        if line and (":" not in line or not line.split(":", 1)[0].strip()):
            raise Problem(f"In the list of names, this line needs a label, such as “email: gmail”: {line[:80]}")
    done = c.execute("UPDATE exams SET rules = %s, blocked = %s, choices = NULL WHERE id = %s AND (rules <> %s OR blocked <> %s)",
              [rules, blocked, exam_id, rules, blocked])
    if done.rowcount:
        log(c, user["id"], "exam changed", exam_id)


def reviewers(c, exam_id: str) -> list[dict]:
    """The reviewers of this exam, also those who left. Nobody gets a list of all reviewers: see find and worked_with."""
    return c.execute("SELECT u.id, u.username, u.shown, u.department, u.active, u.removed_at IS NOT NULL AS removed FROM users u "
                     "JOIN exam_reviewers r ON r.user_id = u.id WHERE r.exam_id = %s ORDER BY u.shown", [exam_id]).fetchall()


def worked_with(c, user: dict) -> list[dict]:
    """Active reviewers of this professor's exams, the latest first, with the name of the last exam"""
    return c.execute("SELECT u.id, u.shown, u.department, l.name AS last FROM users u JOIN LATERAL (SELECT e.name, e.created_at FROM exam_reviewers r "
                     "JOIN exams e ON e.id = r.exam_id JOIN exam_professors p ON p.exam_id = e.id WHERE r.user_id = u.id AND p.user_id = %s AND e.deleted_at IS NULL "
                     "ORDER BY e.created_at DESC LIMIT 1) l ON true WHERE u.active ORDER BY l.created_at DESC, u.shown LIMIT 10", [user["id"]]).fetchall()


FOUND = 5  # people shown for a search


def find(c, text: str) -> dict:
    """Active reviewers with a name that begins like this, or with exactly this email address. Never the whole list."""
    text = " ".join(text.lower().split())
    if len(text) < 2:
        return {"people": [], "more": False}
    if "@" in text:
        where, values = "email = %s", [text]
    else:
        begins = re.sub(r"([\\%_])", r"\\\1", text) + "%"
        where, values = "(lower(shown) LIKE %s OR lower(shown) LIKE %s)", [begins, "% " + begins]
    its = c.execute(f"SELECT id, shown AS name, department FROM users WHERE role = 'reviewer' AND active AND {where} ORDER BY shown LIMIT %s",
                    [*values, FOUND + 1]).fetchall()
    return {"people": its[:FOUND], "more": len(its) > FOUND}


def assign(c, user: dict, exam_id: str, chosen: list[str]) -> bool:
    """Set the exam's reviewers. Returns whether somebody was added."""
    c.execute("SELECT 1 FROM exams WHERE id = %s FOR UPDATE", [exam_id])
    before, chosen = {r["id"] for r in reviewers(c, exam_id)}, set(chosen)
    known = {r["id"] for r in c.execute("SELECT id FROM users WHERE role = 'reviewer' AND active AND id = ANY(%s)", [list(chosen)])}
    if not chosen <= known | before:
        raise Problem("One of those reviewers no longer exists.")
    c.execute("DELETE FROM exam_reviewers WHERE exam_id = %s AND user_id <> ALL(%s)", [exam_id, list(chosen)])
    for uid in chosen - before:
        c.execute("INSERT INTO exam_reviewers VALUES (%s, %s)", [exam_id, uid])
        log(c, user["id"], "reviewer assigned", exam_id, uid)
    for uid in before - chosen:
        log(c, user["id"], "reviewer taken off", exam_id, uid)
    return bool(chosen - before)

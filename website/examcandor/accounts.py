"""Passwords, logins and accounts."""

import hashlib
import re
import secrets
import threading
from collections import Counter
from contextlib import contextmanager

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from psycopg.errors import UniqueViolation

from .db import log
from .mail import ADDRESS

SESSION_HOURS = 8
FREE_TRIES = 5
DEVICE_DAYS = 90
SOURCE_TRIES = 60
EVERY_TRIES = 120  # wrong passwords for one username in an hour, from all new browsers. One address alone cannot reach it.
USERNAME = r"[a-z0-9][a-z0-9._-]{2,39}"
USERNAME_RULE = "A username needs 3 to 40 letters, numbers, dots, dashes or underscores."
ROLES = ("professor", "reviewer", "admin")
SHORTEST = 12  # characters in a password
CODE_LETTERS, CODE_DAYS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789", 3
PERSON = ("u.id, u.username, u.full_name, u.shown, u.email, u.department, u.role, u.active, u.must_change, u.last_login, u.removed_at, u.erased, "
          "u.code_expires, u.code_expires <= now() AS too_old")
hasher = PasswordHasher()  # Argon2id
NOBODY = hasher.hash(secrets.token_hex(16))
# Passwords checked at the same time: from new browsers, and from known ones, so that a flood of strangers cannot block
# the people who work here.
_lock, _now = threading.Lock(), Counter()
_checks = {False: threading.BoundedSemaphore(4), True: threading.BoundedSemaphore(4)}


class Problem(Exception):
    """Something the person can put right. The text is shown to them."""


def new_id() -> str:
    return secrets.token_hex(8)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _matches(stored: str, password: str) -> bool:
    try:
        return hasher.verify(stored, password)
    except (Argon2Error, InvalidHashError):
        return False


def _code() -> str:
    """A one-time code that is easy to type: no 0, O, 1 or I. With the slowing down of wrong tries it cannot be guessed in time."""
    code = "".join(secrets.choice(CODE_LETTERS) for _ in range(8))
    return f"{code[:4]}-{code[4:]}"


def _tidy(code: str) -> str:
    """A code as people type it. Other first passwords stay as they are."""
    plain = re.sub(r"[\s-]", "", code).upper()
    return f"{plain[:4]}-{plain[4:]}" if re.fullmatch(f"[{CODE_LETTERS}]{{8}}", plain) else code.strip()


def details(name: str, email: str, username: str, department: str) -> dict:
    """What the admin typed about a person, checked."""
    name, department = " ".join(name.split()), " ".join(department.split())
    email, username = email.strip().lower(), username.strip().lower()
    if not 1 <= len(name) <= 100 or not name.isprintable():
        raise Problem("Give the full name, with at most 100 characters.")
    if len(email) > 254 or not re.fullmatch(ADDRESS, email):
        raise Problem("Give one email address, such as name@example.edu.")
    if not re.fullmatch(USERNAME, username):
        raise Problem(USERNAME_RULE)
    if len(department) > 100 or not department.isprintable():
        raise Problem("The department can have at most 100 characters.")
    return {"full_name": name, "email": email, "username": username, "department": department}


@contextmanager
def _unique(c):
    try:
        with c.transaction():
            yield
    except UniqueViolation as exc:
        if exc.diag.constraint_name == "users_email_key":
            raise Problem("That email address is not available.") from None
        raise Problem("That username is not available.") from None


def _acting(c, by: str) -> None:
    """The admins take turns, and one who was disabled or removed meanwhile does nothing more. Two could remove each other at the same moment."""
    admins = c.execute("SELECT id, active FROM users WHERE role = 'admin' ORDER BY id FOR UPDATE").fetchall()
    if not any(a["id"] == by and a["active"] for a in admins):
        raise Problem("Your own account is not active any more.")


def create_user(c, username: str, role: str, by: str | None = None, full_name: str = "", email: str | None = None, department: str = "") -> str:
    """Make an account and return its first password, which must be replaced: a code that ends, or from the command line, one
    that does not."""
    if by:
        _acting(c, by)
    username = username.strip().lower()
    if not re.fullmatch(USERNAME, username):
        raise Problem(USERNAME_RULE)
    if role not in ROLES:
        raise Problem("Choose a role.")
    password, uid = _code() if by else secrets.token_urlsafe(12), new_id()
    with _unique(c):
        c.execute("INSERT INTO users (id, username, password_hash, role, full_name, email, department, created_by, code_expires) "
                  "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now() + make_interval(days => %s))",
                  [uid, username, hasher.hash(password), role, full_name, email, department, by, CODE_DAYS if by else None])
    log(c, by, "account created", subject=uid, role=role)
    return password


def change_details(c, uid: str, by: str, new: dict) -> None:
    """new: from details"""
    _acting(c, by)
    _not_removed(c, uid)
    with _unique(c):
        c.execute("UPDATE users SET full_name = %s, email = %s, username = %s, department = %s WHERE id = %s",
                  [new["full_name"], new["email"], new["username"], new["department"], uid])
    log(c, by, "account changed", subject=uid)


def _not_removed(c, uid: str) -> None:
    """Lock the row, too."""
    if c.execute("SELECT removed_at FROM users WHERE id = %s FOR UPDATE", [uid]).fetchone()["removed_at"]:
        raise Problem("This person was removed. Restore them first.")


def reset_password(c, uid: str, by: str) -> str:
    _acting(c, by)
    _not_removed(c, uid)
    password = _code()
    c.execute("UPDATE users SET password_hash = %s, must_change = true, code_expires = now() + make_interval(days => %s) WHERE id = %s",
              [hasher.hash(password), CODE_DAYS, uid])
    _forget(c, uid)
    _forget_tries(c, uid)  # so that the new code works at once
    log(c, by, "password reset", subject=uid)
    return password


def set_active(c, uid: str, active: bool, by: str) -> None:
    if uid == by:
        raise Problem("You cannot disable your own account.")
    _acting(c, by)
    _not_removed(c, uid)
    c.execute("UPDATE users SET active = %s WHERE id = %s", [active, uid])
    if not active:
        _forget(c, uid)
    log(c, by, "account enabled" if active else "account disabled", subject=uid)


def everybody(c, former: bool) -> list[dict]:
    return c.execute(f"SELECT {PERSON} FROM users u WHERE (u.removed_at IS NOT NULL) = %s ORDER BY lower(coalesce(nullif(u.full_name, ''), u.username))",
                     [former]).fetchall()


# The exams of a professor that no other active professor could go on with, also deleted ones: an admin can still give those back
ALONE = ("SELECT e.id FROM exams e JOIN exam_professors p ON p.exam_id = e.id WHERE p.user_id = {} AND NOT EXISTS "
         "(SELECT 1 FROM exam_professors o JOIN users a ON a.id = o.user_id WHERE o.exam_id = e.id AND o.user_id <> p.user_id AND a.active)")


def person(c, uid: str) -> dict | None:
    """Somebody whose details are not deleted, with how much points to them."""
    return c.execute(
        f"SELECT {PERSON}, u.created_at, b.shown AS by, (SELECT count(*) FROM exams e WHERE (EXISTS (SELECT 1 FROM exam_professors p WHERE p.exam_id = e.id AND p.user_id = u.id) OR EXISTS "
        "(SELECT 1 FROM exam_reviewers r WHERE r.exam_id = e.id AND r.user_id = u.id))) AS exams, "
        f"(SELECT count(*) FROM ({ALONE.format('u.id')}) x) AS alone, "
        "(SELECT count(*) FROM students s WHERE s.reviewer_id = u.id) AS students, "
        "(SELECT count(DISTINCT (v.student_id, a.app)) FROM answers a JOIN videos v ON v.id = a.video_id WHERE a.user_id = u.id) AS answers "
        "FROM users u LEFT JOIN users b ON b.id = u.created_by WHERE u.id = %s AND NOT u.erased", [uid]).fetchone()


def heirs(c, uid: str) -> list[dict]:
    """The professors who can take over this person's exams"""
    return c.execute("SELECT id, shown, username FROM users WHERE role = 'professor' AND active AND id <> %s ORDER BY shown", [uid]).fetchall()


def remove(c, uid: str, by: str, typed: str, why: str = "left", heir: str = "") -> None:
    """why: "left" (the name stays, and restore undoes it) or "erased" (who they were is deleted for good). Their work always stays.
    heir: the professor who takes over the exams that have no other active professor."""
    if uid == by:
        raise Problem("You cannot remove your own account.")
    if why not in ("left", "erased"):
        raise Problem("Choose why this person is removed.")
    _acting(c, by)
    p = c.execute("SELECT username, role, removed_at, erased FROM users WHERE id = %s FOR UPDATE", [uid]).fetchone()
    if p["erased"] or p["removed_at"] and why == "left":
        raise Problem("This person was removed already.")
    if typed.strip().lower() != p["username"]:
        raise Problem("Nothing was removed: what you typed is not this person's username.")
    its = c.execute(ALONE.format("%s") + " ORDER BY e.id FOR UPDATE OF e", [uid]).fetchall()
    if heir:
        if heir not in {h["id"] for h in heirs(c, uid)}:
            raise Problem("Choose an active professor who takes over the exams.")
        for e in its:
            c.execute("DELETE FROM exam_professors WHERE exam_id = %s AND user_id IN (%s, %s)", [e["id"], uid, heir])
            c.execute("INSERT INTO exam_professors VALUES (%s, %s)", [e["id"], heir])
            log(c, by, "exam handed over", e["id"], heir)
    elif why == "erased" and its:
        raise Problem("Choose who takes over the exams. A deleted person cannot be restored, so the exams would stay locked.")
    c.execute("DELETE FROM folder_professors WHERE user_id = %s", [uid])
    if why == "erased":
        _forget_tries(c, uid)  # they contain the username
        c.execute("DELETE FROM login_failures WHERE username = %s", [f"change:{uid}"])
        number = c.execute("SELECT count(*) + 1 AS n FROM users WHERE erased AND role = %s", [p["role"]]).fetchone()["n"]
        # "~" cannot be in a username, so nobody can have this one, and the old one is free again.
        c.execute("UPDATE users SET erased = true, active = false, removed_at = coalesce(removed_at, now()), full_name = %s, username = %s, email = NULL, "
                  "department = '', last_login = NULL, password_hash = '' WHERE id = %s", [f"Former {p['role']} {number}", f"~{uid}", uid])
    c.execute("UPDATE users SET active = false, removed_at = coalesce(removed_at, now()), removed_by = %s WHERE id = %s", [by, uid])
    _forget(c, uid)
    log(c, by, "account removed" if why == "left" else "account data deleted", subject=uid)


def restore(c, uid: str, by: str) -> str:
    """Bring back somebody who left, with a new code."""
    _acting(c, by)
    if not c.execute("UPDATE users SET active = true, removed_at = NULL, removed_by = NULL WHERE id = %s AND removed_at IS NOT NULL AND NOT erased "
                     "RETURNING id", [uid]).fetchone():
        raise Problem("This person cannot be restored.")
    log(c, by, "account restored", subject=uid)
    return reset_password(c, uid, by)


def _forget(c, uid: str) -> None:
    """End this person's sessions, and treat every browser as new again."""
    c.execute("DELETE FROM sessions WHERE user_id = %s", [uid])
    c.execute("DELETE FROM devices WHERE user_id = %s", [uid])


def _forget_tries(c, uid: str) -> None:
    """Forget the wrong passwords of new browsers for this person."""
    name = c.execute("SELECT username FROM users WHERE id = %s", [uid]).fetchone()["username"]
    c.execute("DELETE FROM login_failures WHERE username = %s OR starts_with(username, %s)", [f"login:{name}", f"login:{name}:"])


def _still(c, uid: str, checked: str) -> bool:
    """Is the password that was just checked still the right one? Checking is slow, and an admin may have reset it in the
    meantime. The row stays locked until the caller is done."""
    now = c.execute("SELECT password_hash, active FROM users WHERE id = %s FOR UPDATE", [uid]).fetchone()
    return bool(now) and now["active"] and now["password_hash"] == checked


def _good(username: str, old: str, new: str) -> None:
    """The same rules as the list on the page (password.js), and two more."""
    for wrong, says in (
            (len(new) < SHORTEST, f"needs at least {SHORTEST} characters"), (len(new) > 200, "can have at most 200 characters"),
            (not (any(x.isupper() for x in new) and any(x.islower() for x in new)), "needs a capital letter and a small letter"),
            (not re.search("[0-9]", new), "needs a number"), (all(x.isalnum() for x in new), "needs a symbol, such as ! ? - or a space"),
            (username in new.lower(), "cannot have your username in it"), (new == old, "cannot be the old one"),
            (len(set(new)) < 5, "needs more different characters")):
        if wrong:
            raise Problem(f"The new password {says}.")


def first_login(pool, username: str, code: str, new: str, source: str = "") -> tuple[str, str]:
    """Use a one-time code and choose a password, in one step."""
    username, code = username.strip().lower()[:100], _tidy(code[:201])
    if username:
        _good(username, code, new)
    session, _ = log_in(pool, username, code, source=source, code=True)
    with pool.connection() as c:
        user = user_of(c, session)
    if not user:
        raise Problem("The username or code is wrong.")
    return change_password(pool, user, code, new)


def change_password(pool, user: dict, old: str, new: str) -> tuple[str, str]:
    """Change it, end every session of this person, and return a new session and a token for this browser."""
    _good(user["username"], old, new)
    key = f"change:{user['id']}"
    with pool.connection() as c:
        _wait_turn(c, key)
        stored = c.execute("SELECT password_hash FROM users WHERE id = %s", [user["id"]]).fetchone()["password_hash"]
    right, fresh = len(old) <= 200 and _matches(stored, old), hasher.hash(new)
    with pool.connection() as c:
        if not (right and _still(c, user["id"], stored)):
            raise Problem("The current password is wrong.")
        c.execute("DELETE FROM login_failures WHERE username = %s", [key])
        c.execute("UPDATE users SET password_hash = %s, must_change = false, code_expires = NULL WHERE id = %s", [fresh, user["id"]])
        _forget(c, user["id"])
        log(c, user["id"], "password changed")
        return _new_session(c, user["id"]), _new_device(c, user["id"])


def _new_device(c, uid: str) -> str:
    token = secrets.token_urlsafe(32)
    c.execute("DELETE FROM devices WHERE expires_at < now()")
    c.execute("INSERT INTO devices VALUES (%s, %s, now() + make_interval(days => %s))", [_hash(token), uid, DEVICE_DAYS])
    return token


def _new_session(c, uid: str) -> str:
    token = secrets.token_urlsafe(32)
    c.execute("DELETE FROM sessions WHERE expires_at < now()")
    c.execute("INSERT INTO sessions VALUES (%s, %s, now() + make_interval(hours => %s))",
              [_hash(token), uid, SESSION_HOURS])
    return token


def _wait_turn(c, key: str, free: int = FREE_TRIES) -> None:
    """Count a try. After `free` wrong ones each needs a longer wait, up to a minute."""
    # Tries with one key take turns, and each counts as a failure until it turns out right.
    c.execute("SELECT pg_advisory_xact_lock(2, hashtext(%s))", [key])
    c.execute("DELETE FROM login_failures WHERE at < now() - interval '1 hour'")
    f = c.execute("SELECT count(*) AS n, extract(epoch FROM now() - max(at)) AS ago FROM login_failures "
                  "WHERE username = %s", [key]).fetchone()
    if f["n"] >= free and f["ago"] < (wait := min(60, 2 ** (f["n"] - free + 1))):
        raise Problem(f"Too many tries. Wait {int(wait - f['ago']) + 1} seconds.")
    c.execute("INSERT INTO login_failures (username) VALUES (%s)", [key])


@contextmanager
def _checking(who: str, most: int, known: bool):
    """Checking a password is slow on purpose, so only a few are checked at once, and only `most` of them for one person or
    address. Nobody can take every place."""
    busy = Problem("Many people are logging in right now. Try again in a few seconds.")
    with _lock:
        if _now[who] >= most or not _checks[known].acquire(blocking=False):
            raise busy
        _now[who] += 1
    try:
        yield
    finally:
        _checks[known].release()
        with _lock:
            _now[who] -= 1
            if not _now[who]:
                del _now[who]


def log_in(pool, username: str, password: str, device: str | None = None, source: str = "", code: bool = False) -> tuple[str, str]:
    """Return a new session, and a token that marks this browser as known to this person. source: the network address.
    code: only a first password will do."""
    wrong = f"The username or {'code' if code else 'password'} is wrong."
    username = username.strip().lower()[:100]
    if not re.fullmatch(USERNAME, username):
        raise Problem(wrong)
    with pool.connection() as c:
        known = bool(device) and c.execute(
            "SELECT 1 FROM devices d JOIN users u ON u.id = d.user_id WHERE d.token_hash = %s AND u.username = %s "
            "AND u.active AND d.expires_at > now()", [_hash(device), username]).fetchone() is not None
        # A whole building can share one address, so the limit for an address is high.
        if not known and c.execute("SELECT count(*) AS n FROM login_failures WHERE username = %s AND at > now() - interval "
                                   "'10 minutes'", [f"from:{source}"]).fetchone()["n"] >= SOURCE_TRIES:
            raise Problem("Too many wrong passwords came from your network. Try again in 10 minutes.")
    # Tries of new browsers count for the username and the address together, so that a stranger elsewhere blocks nobody. All addresses together have a
    # higher limit, for passwords only: a one-time code is random and ends soon, and somebody who gets one has no known browser yet.
    key = f"known:{_hash(device)}" if known else f"login:{username}:{source}"
    # The place comes first: a try that finds none is not counted as a wrong password.
    with _checking(f"user:{username}" if known else f"from:{source}", 1 if known else 2, known):
        with pool.connection() as c:
            _wait_turn(c, key)
            if not known and not code:
                _wait_turn(c, f"login:{username}", EVERY_TRIES)
            user = c.execute("SELECT id, password_hash, active, must_change, code_expires <= now() AS too_old FROM users WHERE username = %s", [username]).fetchone()
        right = _matches(user["password_hash"] if user else NOBODY, password[:201])
    with pool.connection() as c:
        if right and user and (user["must_change"] or not code) and _still(c, user["id"], user["password_hash"]):
            c.execute("DELETE FROM login_failures WHERE username = ANY(%s)", [[key] if known or code else [key, f"login:{username}"]])
            if user["too_old"]:
                raise Problem("This code is too old. Ask the administrator for a new one.")
            c.execute("UPDATE users SET last_login = now() WHERE id = %s", [user["id"]])
            log(c, user["id"], "login")
            return _new_session(c, user["id"]), device if known else _new_device(c, user["id"])
        c.execute("INSERT INTO login_failures (username) VALUES (%s)", [f"from:{source}"])
        if user:
            log(c, user["id"], "login failed")
    raise Problem(wrong)


def user_of(c, token: str) -> dict | None:
    return c.execute("SELECT u.id, u.username, u.shown, u.role, u.must_change FROM sessions s JOIN users u ON u.id = s.user_id "
                     "WHERE s.token_hash = %s AND s.expires_at > now() AND u.active", [_hash(token)]).fetchone()


def log_out(c, token: str) -> None:
    gone = c.execute("DELETE FROM sessions WHERE token_hash = %s RETURNING user_id", [_hash(token)]).fetchone()
    if gone:
        log(c, gone["user_id"], "logout")

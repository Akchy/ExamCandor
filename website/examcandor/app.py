"""The website. Every page needs a login unless it is in PUBLIC, or behind a secret link (see share.py).
The address / is the public first page for visitors, and the home page for people who are logged in."""

import asyncio
import re
import smtplib
import traceback
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from psycopg import DataError
from pydantic import BaseModel
from starlette.exceptions import HTTPException as AnyHTTPException
from starlette.middleware.gzip import GZipMiddleware

from . import accounts, checking, choices, deleted, exams, home, logbook, mail, overview, pictures, recordings, review, share, upload
from .accounts import Problem

HERE = Path(__file__).parent
PUBLIC = {"/login", "/welcome", "/static/shared.css", "/static/shared.js", "/static/style.css", "/static/boot.js", "/static/ui.js", "/static/welcome.js", "/static/password.js", "/static/inter.woff2", "/static/logo.svg",
          "/static/front.css", "/static/front.js", "/static/display.woff2", "/static/owl.webp"}
BEFORE_PASSWORD = {"/password", "/logout"}  # all that works until the first password is replaced
HEADERS = {
    "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "same-origin", "Cross-Origin-Opener-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; "
                               "media-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; "
                               "base-uri 'none'",
}


def most_bytes(path: str) -> int:
    """The largest request each address accepts. Without a limit, anyone could fill the memory."""
    if path in ("/login", "/welcome"):
        return 10_000
    if re.fullmatch(r"/videos/[0-9a-f]+/part", path):
        return upload.PIECE
    return 8_000_000 if re.fullmatch(r"/exams/[0-9a-f]+/upload", path) else 1_000_000


KINDS = {".webm": "video/webm", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo"}  # the rest play as MP4


class Answer(BaseModel):
    app: str
    answers: dict[str, str]  # {picture: answer}
    note: str
    stamp: str
    notes: dict[str, str] = {}  # {picture: a note about only that one}


class Separate(BaseModel):
    app: str
    stamp: str
    pictures: list[str]
    name: str


class PutBack(BaseModel):
    app: str
    stamp: str


class Mark(BaseModel):
    video: int
    t: float
    severity: str
    note: str


class Sent(BaseModel):
    path: str
    bytes: int


class Folder(BaseModel):
    videos: list[Sent]


class Answers(BaseModel):
    items: list[Answer]


def size(n: int) -> str:
    return f"{n / 1e12:.1f} TB" if n >= 1e12 else f"{n / 1e9:.1f} GB" if n >= 1e8 else f"{n / 1e6:.1f} MB"


def date(at) -> str:
    return at.astimezone().strftime("%-d %B" if at.astimezone().year == datetime.now().year else "%-d %B %Y")


def day(at) -> str:
    if not at:
        return "Never"
    return {0: "Today", 1: "Yesterday"}.get((datetime.now().date() - at.astimezone().date()).days, date(at))


BACK = {"overview": "/"}  # where an admin's box was opened, if not on the page that it belongs to
DID = {"added": "{} was added, and the email was sent.", "sent": "A new code was sent to {}.", "restored": "{} is back, and a new code was sent.",
       "saved": "The details of {} are saved.", "disabled": "{} is disabled.", "enabled": "{} is enabled.", "left": "{} was removed.",
       "erased": "The person was removed, and their details were deleted."}


def create_app(pool, origins: list[str], data: Path, post: mail.Mail | None = None, files: recordings.Files | None = None, demo: str = "") -> FastAPI:
    """demo: the email address on the public first page. post: the mail server for one-time codes. Without one, the admin gets each code to pass on.
    origins: the addresses people use, such as https://exams.example.edu. data: the folder for what the website keeps. files: if the folder that the admins copy to is not in there."""
    files = files or recordings.Files(data)
    try:
        files.recordings.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass  # it may be read-only, or on a disk that is not there yet
    recordings.finish_all(pool, files)
    deleted.resume(pool, files)
    with pool.connection() as c:
        exams.fill_blocked(c)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", GZipMiddleware(StaticFiles(directory=HERE / "static")), name="static")  # only these files are compressed, nothing with data in it
    pages = Jinja2Templates(directory=HERE / "templates")  # escapes everything it shows
    pages.env.filters.update(size=size, day=day, date=date)
    pages.env.globals["shortest"] = accounts.SHORTEST
    pages.env.filters.update(estimate=checking.estimate, allowed=choices.said)
    pages.env.globals.update(is_reviewed=home.reviewed, groups=choices.GROUPS, words=choices.WORDS, usual=choices.USUAL, compare=checking.compare, sizes=checking.STUDENTS)
    hosts = {urlsplit(o).netloc for o in origins}
    https = all(o.startswith("https:") for o in origins)
    # With __Host- the browser does not let another website under the same domain set the session.
    session_cookie = "__Host-examcandor_session" if https else "examcandor_session"
    device_cookie = "__Secure-examcandor_device" if https else "examcandor_device"
    secure = {"Strict-Transport-Security": "max-age=31536000"} if https else {}

    def page(request: Request, name: str, status: int = 200, **values) -> Response:
        if name == "message.html" and request.headers.get("accept") == "application/json":
            return JSONResponse({"error": values["text"]}, status)
        user = getattr(request.state, "user", None)
        return pages.TemplateResponse(request, name, {"user": user, "recent": getattr(request.state, "recent", []), **values}, status_code=status)

    needs = overview.Needs(files)

    def admin_page(request: Request, name: str, status: int = 200, **values) -> Response:
        """An admin's page: the menu says how much waits for them."""
        if "needs" not in values:
            with pool.connection() as c:
                values["needs"] = needs.all(c)
        return page(request, name, status, waiting=len(values["needs"]), **values)

    def go(where: str) -> RedirectResponse:
        return RedirectResponse(where, status_code=303)

    def with_session(tokens: tuple[str, str]) -> RedirectResponse:
        session, device = tokens
        res = go("/")
        res.set_cookie(session_cookie, session, max_age=accounts.SESSION_HOURS * 3600, httponly=True, secure=True,
                       samesite="lax")
        res.set_cookie(device_cookie, device, max_age=accounts.DEVICE_DAYS * 86400, path="/login", httponly=True, secure=True,
                       samesite="lax")
        return res

    def find_user(token: str | None, for_page: bool) -> tuple[dict | None, list[dict]]:
        """The person, and for a page the exams in its menu."""
        if not token:
            return None, []
        with pool.connection() as c:
            user = accounts.user_of(c, token)
            return user, exams.recent(c, user) if user and for_page else []

    def still_in(request: Request) -> dict:
        """The body can arrive long after the headers. Is this person still logged in?"""
        request.state.user, _ = find_user(request.cookies.get(session_cookie), False)
        if not request.state.user:
            raise HTTPException(401)
        return request.state.user

    def after_body(request: Request) -> None:
        """Runs when the form or JSON is there. An address that reads the body itself must call still_in after that."""
        if request.method not in ("GET", "HEAD") and request.scope["path"] not in PUBLIC:
            still_in(request)

    app.router.dependencies.append(Depends(after_body))  # before the addresses are added, so that each of them gets it

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.scope["path"]
        try:
            res = await checked(request, call_next)
        except Exception as exc:
            # Only the place in the code is printed. The message could contain a name or text from a student's screen.
            print(f"error: {type(exc).__name__}\n" + "".join(traceback.format_tb(exc.__traceback__)[-4:]), flush=True)
            res = page(request, "message.html", 500, title="Something went wrong", text="Try again, or ask the admin.")
        for k, v in (HEADERS | secure).items():
            res.headers[k] = v
        if path in PUBLIC and path.startswith("/static/") and res.status_code in (200, 304):  # browsers may keep these. They ask whether code and styles changed
            res.headers["Cache-Control"] = "public, max-age=2592000" if path.endswith((".woff2", ".webp")) else "no-cache"
        return res

    async def checked(request: Request, call_next):
        path = request.scope["path"]  # what the router uses; request.url could be read differently
        if request.headers.get("host") not in hosts:
            return HTMLResponse("Not allowed.", 403)
        if request.method not in ("GET", "HEAD"):  # only our own pages may change anything
            site = request.headers.get("sec-fetch-site")
            if site != "same-origin" if site else request.headers.get("origin") not in origins:
                return HTMLResponse("Not allowed.", 403)
            length = request.headers.get("content-length", "0")
            if "transfer-encoding" in request.headers or not length.isdecimal() or int(length) > most_bytes(path):
                return HTMLResponse("This is too large.", 413)
        user, request.state.recent = await run_in_threadpool(find_user, request.cookies.get(session_cookie),
                                                             "text/html" in request.headers.get("accept", ""))
        request.state.user = user
        if path not in PUBLIC and not (path.startswith("/shared/") and request.method == "GET"):
            if not user and not (path == "/" and request.method == "GET"):
                return go("/login") if request.method == "GET" else HTMLResponse("Log in first.", 401)
            if user and user["must_change"] and path not in BEFORE_PASSWORD:
                return go("/password")
        return await call_next(request)

    @app.exception_handler(AnyHTTPException)
    async def failed(request: Request, exc: AnyHTTPException):
        return page(request, "message.html", exc.status_code, title="Not found" if exc.status_code == 404 else "Not possible",
                    text="This page does not exist, or you do not have access to it." if exc.status_code == 404
                    else "That did not work.")

    @app.exception_handler(RequestValidationError)
    async def incomplete(request: Request, exc: RequestValidationError):
        return page(request, "message.html", 400, title="Not possible", text="Part of the form was missing.")

    @app.exception_handler(DataError)  # such as a character that the database cannot store
    @app.exception_handler(UnicodeError)
    async def unusable(request: Request, exc: Exception):
        return page(request, "message.html", 400, title="Not possible", text="Part of the form could not be used.")

    @app.exception_handler(OSError)
    async def disk(request: Request, exc: OSError):
        print("file problem:", type(exc).__name__, exc.errno, flush=True)  # no path: it can contain a name
        return page(request, "message.html", 500, title="The files could not be used",
                    text="Nothing is lost. Ask the admin to check the disk and the folder's permissions.")

    @app.exception_handler(Problem)
    async def problem(request: Request, exc: Problem):
        return page(request, "message.html", 400, title="Not saved", text=str(exc))

    def user_is(*roles: str):
        def check(request: Request) -> dict:
            if request.state.user["role"] not in roles:
                raise HTTPException(404)
            return request.state.user
        return Depends(check)

    def found(value):
        if value is None:
            raise HTTPException(404)
        return value

    # Logging in

    @app.get("/login")
    def login_page(request: Request):
        return go("/") if request.state.user else page(request, "login.html")

    @app.post("/login")
    def login(request: Request, username: str = Form(), password: str = Form()):
        try:
            return with_session(accounts.log_in(pool, username, password, request.cookies.get(device_cookie),
                                                request.client.host if request.client else ""))
        except Problem as exc:
            return page(request, "login.html", 400, error=str(exc), username=username)

    @app.get("/welcome")
    def welcome_page(request: Request):
        return go("/") if request.state.user else page(request, "welcome.html")

    @app.post("/welcome")
    def welcome(request: Request, username: str = Form(), code: str = Form(), new: str = Form(), again: str = Form()):
        try:
            if new != again:
                raise Problem("The two new passwords are not the same.")
            return with_session(accounts.first_login(pool, username, code, new, request.client.host if request.client else ""))
        except Problem as exc:
            return page(request, "welcome.html", 400, error=str(exc), username=username)

    @app.post("/logout")
    def logout(request: Request):
        with pool.connection() as c:
            accounts.log_out(c, request.cookies[session_cookie])
        res = go("/login")
        res.delete_cookie(session_cookie, secure=True, httponly=True, samesite="lax")
        return res

    @app.get("/password")
    def password_page(request: Request):
        return (admin_page if request.state.user["role"] == "admin" else page)(request, "password.html")

    @app.post("/password")
    def password(request: Request, old: str = Form(), new: str = Form(), again: str = Form()):
        try:
            if new != again:
                raise Problem("The two new passwords are not the same.")
            return with_session(accounts.change_password(pool, request.state.user, old, new))
        except Problem as exc:
            return page(request, "password.html", 400, error=str(exc))

    # Exams

    @app.get("/")
    def first_page(request: Request, done: bool = False, deleted_: str = Query("", alias="deleted"), back: str = "", did: str = "", who: str = "", saved: bool = False):
        """deleted: the exam that was just deleted. back: the one whose deletion was just undone"""
        user = request.state.user
        if not user:
            return page(request, "front.html", demo=demo, hours=checking.public())
        if user["role"] == "admin":
            return overview_page(request, saved=saved, did=did_to(did, who))
        with pool.connection() as c:
            if user["role"] == "professor":
                cards = [home.owner_card(c, user, e, exams.reviewers(c, e["id"])) for e in exams.mine(c, user)]
                cards.sort(key=lambda e: e["stage"] == 1)  # an exam that is still being made comes after the others
                gone, again = deleted.just_deleted(c, user, deleted_), exams.get(c, user, back)
                return page(request, "exams.html", cards=cards, done=done, did=f"“{again['name']}” is back." if again else "",
                            undo={"text": f"“{gone['name']}” was deleted.", "to": f"/exams/{gone['id']}/undo"} if gone else None)
            cards = [home.reviewer_card(c, user, e) for e in exams.mine(c, user)]
        cards.sort(key=lambda e: 0 if 0 < e["left"] < e["flags"] else 1 if e["left"] else 2)  # what was begun, then what can begin
        return page(request, "home.html", cards=cards, done=done)

    @app.get("/exams/new")
    def new_exam(request: Request, user: dict = user_is("professor")):
        draft = {"id": "", "name": "", "files": "none", "choices": choices.USUAL, "own_words": "", "checking": False}
        with pool.connection() as c:
            return page(request, "setup.html", exam=draft, students=[], earlier=exams.mine(c, user), folders=recordings.waiting(c, files, user))

    @app.post("/exams")
    def create_exam(name: str = Form(""), like: str = Form(""), folder: str = Form(""), user: dict = user_is("professor")):
        """folder: use this one on the server. An exam without a name gets the folder's."""
        with pool.connection() as c:
            exam_id = exams.create(c, user, name if name.strip() or not folder else folder[:100], like)
            if folder:
                recordings.take(c, files, user, exam_id, folder)
        return go(f"/exams/{exam_id}/setup")

    def owners_page(request: Request, name: str, exam: dict, f: dict, status: int = 200, **values):
        """One of the pages about an exam that only its professor sees. They all show the same heading and tabs."""
        return page(request, name, status, exam={**exam, "lost": files.lost(exam)}, owner=True, **{**f, **values})

    @app.get("/exams/{exam_id}")
    def exam_page(request: Request, exam_id: str, saved: bool = False):
        user = request.state.user
        with pool.connection() as c:
            exam = found(exams.get(c, user, exam_id))
            if not exam["runs"]:
                return go(f"/exams/{exam_id}/review")
            f, reviewers = home.facts(c, user, exam), exams.reviewers(c, exam_id)
        if not f["begun"]:
            return manage(request, user, exam_id, saved=saved)
        hidden = {}
        for s in f["students"]:
            for app_ in s["hidden"]:
                name = choices.GROUPS[choices.group_of(app_)]["name"]
                hidden[name] = hidden.get(name, 0) + 1
        values = {"saved": saved, "apps": review.by_app(f["students"]), "hidden": hidden}
        return owners_page(request, "overview.html", exam, f, here="overview", stage=home.stage(exam, f)[0], reviewers=reviewers,
                           todos=home.todos(exam, f, reviewers), **values)

    def manage(request: Request, user: dict, exam_id: str, status: int = 200, box: str = "", **values):
        """The steps of a new exam, or the settings of one whose check has begun. box: a template to show over it"""
        with pool.connection() as c:
            exam = found(exams.get(c, user, exam_id, owner=True))
            f = home.facts(c, user, exam)
            seen = {}  # {kind of app: flags found, also those that are hidden now}
            for s in f["students"]:
                for app_ in (*s["apps"], *s["hidden"]):
                    seen[choices.group_of(app_)] = seen.get(choices.group_of(app_), 0) + 1
            return owners_page(request, "settings.html" if f["begun"] else "setup.html", exam, f, status, here="settings", box=box, seen=seen,
                               reviewers=exams.reviewers(c, exam_id), known=exams.worked_with(c, user),
                               folders=recordings.waiting(c, files, user) if exam["files"] == "none" else [],
                               arrived=upload.progress(c, files, exam_id) if exam["files"] == "uploading" else None, **values)

    @app.get("/exams/{exam_id}/setup")
    def setup_page(request: Request, exam_id: str, saved: bool = False, user: dict = user_is("professor")):
        return manage(request, user, exam_id, saved=saved)

    @app.post("/exams/{exam_id}/allowed")
    async def choose(request: Request, exam_id: str, user: dict = user_is("professor")):
        form = await request.form()
        user = await run_in_threadpool(still_in, request)

        def save():
            with pool.connection() as c:
                found(exams.get(c, user, exam_id, owner=True))
                exams.choose(c, user, exam_id, {g: str(form.get(g, "")) for g in choices.GROUPS}, str(form.get("own", "")))
        await run_in_threadpool(save)
        return go(f"/exams/{exam_id}/setup?saved=1")

    @app.post("/exams/{exam_id}/rules")
    def change_rules(exam_id: str, rules: str = Form(), blocked: str = Form(""), user: dict = user_is("professor")):
        with pool.connection() as c:
            found(exams.get(c, user, exam_id, owner=True))
            exams.update(c, user, exam_id, rules, blocked)
        return go(f"/exams/{exam_id}/setup?saved=1")

    @app.post("/exams/{exam_id}/name")
    def rename_exam(exam_id: str, name: str = Form(), user: dict = user_is("professor")):
        with pool.connection() as c:
            found(exams.get(c, user, exam_id, owner=True))
            exams.rename(c, user, exam_id, name)
        return go(f"/exams/{exam_id}/setup?saved=1")

    # What the professor decides

    @app.get("/exams/{exam_id}/results")
    def results_page(request: Request, exam_id: str, student: str = "", show: str = "", done: str = "", user: dict = user_is("professor")):
        """show: undecided, one of the decisions, or all. done: the student whose decision was just saved"""
        return results(request, user, exam_id, student, show, done)

    def results(request: Request, user: dict, exam_id: str, student: str = "", show: str = "", done: str = "", **values):
        """values: with box, a template to show over the page"""
        with pool.connection() as c:
            exam = found(exams.get(c, user, exam_id, owner=True))
            f = home.facts(c, user, exam)
            its = {w: [s for s in f["results"] if w == "all" or s["decision"] == ("" if w == "undecided" else w)]
                   for w in ("undecided", *filter(None, review.DECISIONS), "all")}
            if not its.get(show):
                show = "undecided" if its["undecided"] and not student else "all"
            if student in [s["id"] for s in its["all"]] and student not in [s["id"] for s in its[show]]:
                show = "all"
            listed = its[show]
            at = next((i for i, s in enumerate(listed) if s["id"] == student), 0)
            chosen = listed[at] if listed else None
            waiting = [x["id"] for x in listed[at + 1:] + listed[:at] if not x["decision"]]  # the next one in the list, from the top again after the last
            return owners_page(request, "results.html", exam, f, here="results", show=show, counts={w: len(x) for w, x in its.items()}, listed=listed, place=at,
                               chosen=chosen, report=review.report(c, exam, chosen) if chosen else None, videos=review.timeline(c, exam["id"], chosen["id"]) if chosen else [],
                               decisions=review.DECISIONS,
                               following=waiting[0] if waiting and not chosen["decision"] else "", done=next((s for s in f["results"] if s["id"] == done), None), **values)

    # Sharing the violations with superiors

    @app.get("/exams/{exam_id}/share")
    def share_page(request: Request, exam_id: str, new: bool = False, user: dict = user_is("professor")):
        """new: make a new link, although one works"""
        return results(request, user, exam_id, box="share.html", new=new)

    @app.post("/exams/{exam_id}/share")
    def share_results(request: Request, exam_id: str, days: int = Form(), user: dict = user_is("professor")):
        with pool.connection() as c:
            token = share.make(c, user, found(exams.get(c, user, exam_id, owner=True)), days)
        return results(request, user, exam_id, box="share.html", link=f"{origins[0]}/shared/{token}",
                       only_here=urlsplit(origins[0]).hostname in ("localhost", "127.0.0.1"))

    @app.post("/exams/{exam_id}/share/stop")
    def stop_sharing(exam_id: str, user: dict = user_is("professor")):
        with pool.connection() as c:
            found(exams.get(c, user, exam_id, owner=True))
            share.stop(c, user, exam_id)
        return go(f"/exams/{exam_id}/results")

    def shared_page(request: Request, exam: dict | None, status: int = 200, **values) -> Response:
        """Without the menu, also for somebody who is logged in"""
        res = page(request, "shared.html", status, exam=exam, **{"user": None, "recent": [], **values})
        res.headers["X-Robots-Tag"] = "noindex, nofollow"
        return res

    @app.get("/exams/{exam_id}/shared")
    def preview(request: Request, exam_id: str, user: dict = user_is("professor")):
        with pool.connection() as c:
            exam = found(exams.get(c, user, exam_id, owner=True))
            return shared_page(request, {**exam, "until": (share.current(c, exam_id) or {}).get("until")}, preview=True, base="", **share.results(c, exam))

    @app.get("/shared/{token}")
    def shared(request: Request, token: str):
        with pool.connection() as c:
            exam = share.behind(c, token)
            if not exam:
                return shared_page(request, None, 404)
            share.opened(c, exam["id"])
            return shared_page(request, exam, base=f"/shared/{token}", **share.results(c, exam))

    @app.get("/shared/{token}/videos/{vid}")
    def shared_video(token: str, vid: str):
        with pool.connection() as c:
            exam = found(share.behind(c, token))
            s = found(share.whose(c, exam["id"], vid))
            v = c.execute("SELECT * FROM videos WHERE id = %s", [vid]).fetchone()
            path = found(files.video(exam, v))
            share.watched(c, exam["id"], s)
        return FileResponse(path, media_type=KINDS.get(v["suffix"], "video/mp4"))

    @app.get("/shared/{token}/videos/{vid}/picture")
    async def shared_picture(token: str, vid: str, t: float):
        def find() -> tuple[Path, Path]:
            with pool.connection() as c:
                exam = found(share.behind(c, token))
                if not share.may_see(c, exam, vid, t):
                    raise HTTPException(404)
                v = c.execute("SELECT * FROM videos WHERE id = %s", [vid]).fetchone()
                return files.video(exam, v), pictures.path_for(files, exam["id"], v, t)
        return await picture_file(*await run_in_threadpool(find), t)

    @app.get("/exams/{exam_id}/results.csv")
    def export_results(exam_id: str, user: dict = user_is("professor")):
        with pool.connection() as c:
            exam = found(exams.get(c, user, exam_id, owner=True))
            return table("decisions", exam_id, review.export_decisions(c, user, exam, recordings.students(c, user, exam)))

    @app.post("/students/{student_id}/decision")
    def decide(request: Request, student_id: str, decision: str = Form(""), note: str = Form(""), show: str = Form(""), following: str = Form(""),
               stamp: str | None = Form(None)):
        """show: what the list was showing. following: the student to open after a decision. stamp: see review.decide"""
        with pool.connection() as c:
            s, exam = student_of(c, request, student_id)
            if not exam["runs"]:  # a reviewer may look at the student, not decide
                raise HTTPException(404)
            review.decide(c, request.state.user, s, decision, note, stamp)
        return go(f"/exams/{exam['id']}/results?" + urlencode({"done": student_id, "student": following if decision and following else student_id, "show": show}))

    @app.post("/exams/{exam_id}/reviewers")
    def assign(exam_id: str, reviewer: list[str] = Form([]), user: dict = user_is("professor")):
        with pool.connection() as c:
            found(exams.get(c, user, exam_id, owner=True))
            recordings.share(c, user, exam_id, everybody=exams.assign(c, user, exam_id, reviewer))
        return go(f"/exams/{exam_id}/setup?saved=1")

    @app.get("/exams/{exam_id}/reviewers/find")
    def find_reviewers(exam_id: str, q: str = "", user: dict = user_is("professor")):
        with pool.connection() as c:
            found(exams.get(c, user, exam_id, owner=True))
            return exams.find(c, q)

    # Recordings

    def own(user: dict, exam_id: str) -> dict:
        with pool.connection() as c:
            return found(exams.get(c, user, exam_id, owner=True))

    @app.post("/exams/{exam_id}/upload")
    def begin_upload(exam_id: str, folder: Folder, user: dict = user_is("professor")):
        own(user, exam_id)
        with pool.connection() as c:
            return upload.begin(c, files, user, exam_id, [v.model_dump() for v in folder.videos])

    @app.put("/videos/{video_id}/part")
    async def upload_part(request: Request, video_id: str, at: int, user: dict = user_is("professor")):
        data = bytearray()
        async for some in request.stream():
            data += some
            if len(data) > upload.PIECE:
                raise HTTPException(413)
        user = await run_in_threadpool(still_in, request)

        def save() -> int | None:
            with pool.connection() as c:
                return upload.piece(c, files, user, video_id, at, bytes(data))
        try:
            return {"received": found(await run_in_threadpool(save))}
        except upload.Conflict as exc:
            return JSONResponse({"received": exc.received}, 409)

    @app.post("/exams/{exam_id}/upload/end")
    def end_upload(exam_id: str, user: dict = user_is("professor")):
        own(user, exam_id)
        with pool.connection() as c:
            upload.end(c, files, user, exam_id)
        return {"checking": own(user, exam_id)["checking"]}

    @app.post("/exams/{exam_id}/upload/cancel")
    def cancel_upload(exam_id: str, user: dict = user_is("professor")):
        own(user, exam_id)
        recordings.cancel_upload(pool, files, user, exam_id)
        return go(f"/exams/{exam_id}/setup")

    @app.post("/exams/{exam_id}/recordings")
    def use_folder(exam_id: str, folder: str = Form(), name: str = Form(""), user: dict = user_is("professor")):
        """name: what is typed as the exam's name now, so that it is not lost"""
        exam = own(user, exam_id)
        with pool.connection() as c:
            recordings.take(c, files, user, exam_id, folder)
            if name.strip() and name != exam["name"]:
                exams.rename(c, user, exam_id, name)
        return go(f"/exams/{exam_id}/setup?saved=1")

    @app.post("/exams/{exam_id}/finish")
    def finish(exam_id: str, user: dict = user_is("professor")):
        own(user, exam_id)
        recordings.finish(pool, files, exam_id)
        return go(f"/exams/{exam_id}/setup")

    @app.post("/exams/{exam_id}/students")
    def give_students(exam_id: str, student: list[str] = Form([]), reviewer: list[str] = Form([]),
                      user: dict = user_is("professor")):
        """One reviewer for all these students, or one for each. An empty reviewer is the professor."""
        own(user, exam_id)
        if len(reviewer) == 1:
            reviewer *= len(student)
        if len(student) != len(reviewer):
            raise Problem("Part of the form was missing.")
        with pool.connection() as c:
            recordings.give(c, user, exam_id, dict(zip(student, reviewer)))
        return go(f"/exams/{exam_id}/students?saved=1")

    @app.post("/exams/{exam_id}/replace")
    def replace_reviewer(exam_id: str, reviewer: str = Form(), user: dict = user_is("professor")):
        own(user, exam_id)
        with pool.connection() as c:
            recordings.replace(c, user, exam_id, reviewer)
        return go(f"/exams/{exam_id}?saved=1")

    @app.get("/exams/{exam_id}/delete")
    def delete_page(request: Request, exam_id: str, user: dict = user_is("professor")):
        return manage(request, user, exam_id, box="exam_delete.html")

    @app.post("/exams/{exam_id}/delete")
    def delete(exam_id: str, name: str = Form(""), what: str = Form("exam"), user: dict = user_is("professor")):
        """what: a page from before this version can still ask to delete only the recordings"""
        exam = own(user, exam_id)
        if what != "exam":
            raise Problem("Only the whole exam can be deleted. Reload the page.")
        with pool.connection() as c:
            deleted.delete(c, user, exam, name)
        return go(f"/?deleted={exam_id}")

    @app.post("/exams/{exam_id}/undo")
    def undo_delete(exam_id: str, user: dict = user_is("professor")):
        with pool.connection() as c:
            found(deleted.undo(c, user, exam_id))
        return go(f"/?back={exam_id}")

    # The admin's first page

    def overview_page(request: Request, **values):
        with pool.connection() as c:
            return admin_page(request, "overview_admin.html", needs=needs.all(c, fresh=True), server=overview.server(c, files), least=recordings.MIN_FREE,
                              can_mail=post is not None, site=origins[0], **values)

    # All exams, for the admins: that they exist, and what happens to deleted ones. An admin can open none of them.

    def every_exam(request: Request, gone: bool, status: int = 200, removing: str = "", just: str = "", **values):
        """gone: the deleted ones. removing: the exam that was just removed for good. just: the one that was just deleted"""
        undo = None
        with pool.connection() as c:
            its = deleted.every(c)
            if now := deleted.being_removed(c, removing):
                undo = {"text": f"Removing “{now['name']}” for good.", "to": f"/deleted/{now['id']}/keep", "then": f"/exams?deleted=1&did=removed&exam={now['id']}",
                        "wait": deleted.UNDO + deleted.SLACK + 1}
            elif now := deleted.just_deleted(c, request.state.user, just):
                undo = {"text": f"“{now['name']}” was deleted.", "to": f"/deleted/{now['id']}/undo"}
            left = deleted.left_over(c, files) if gone else []
        return admin_page(request, "all_exams.html", status, locked=overview.locked, exams=[e for e in its if bool(e["deleted_at"]) == gone], gone=gone, left=left,
                    count={"now": sum(not e["deleted_at"] for e in its), "gone": sum(bool(e["deleted_at"]) for e in its)},
                    undo=undo, **values)

    @app.get("/exams")
    def all_exams(request: Request, gone: bool = Query(False, alias="deleted"), removing: str = "", just: str = "", did: str = "", exam: str = "",
                  user: dict = user_is("admin")):
        """did: what was just done with exam, to say so"""
        said = ""
        with pool.connection() as c:
            if did == "removed" and (e := deleted.removed(c, exam)):
                said = f"“{e['name']}” was removed for good." + (f" You can now delete the folder “{e['folder']}” on the server." if e["folder"] else "")
            elif e := next((e for e in deleted.every(c) if e["id"] == exam), None):
                names = " and ".join(p["shown"] for p in e["professors"] or [])
                said = {"back": f"“{e['name']}” is back with {names or 'nobody'}. Links that were shared before stay off.", "kept": f"“{e['name']}” was not removed.",
                        "undone": f"“{e['name']}” is back."}.get(did, "")
        return every_exam(request, gone, removing=removing, just=just, did=said)

    def box_over(request: Request, which: str, gone: bool, box: str, status: int = 200, **values):
        """A box about one exam, over the list that it is in"""
        with pool.connection() as c:
            exam = found(next((e for e in deleted.every(c) if e["id"] == which and bool(e["deleted_at"]) == gone), None))
        return every_exam(request, gone, status, box=box, exam=exam, **values)

    @app.get("/current/{which}")
    def about_exam(request: Request, which: str, saved: bool = False, user: dict = user_is("admin")):
        return box_over(request, which, False, "exam_about.html", saved=saved)

    @app.get("/current/{which}/professors")
    def exam_professors_page(request: Request, which: str, back: str = "", user: dict = user_is("admin")):
        return exam_professors(request, which, back)

    def exam_professors(request: Request, which: str, back: str, status: int = 200, **values):
        with pool.connection() as c:
            exam = found(next((e for e in deleted.every(c) if e["id"] == which and not e["deleted_at"]), None))
            now, others = recordings.of_exam(c, which), recordings.possible(c)
        return every_exam(request, False, status, box="professors.html", about=exam["name"], to=f"/current/{which}/professors", now=now, folder="",
                          others=[p for p in others if p["id"] not in {x["id"] for x in now}], back=back if back in BACK else "exam", home=BACK.get(back) or f"/current/{which}", **values)

    @app.post("/current/{which}/professors")
    def choose_exam_professors(request: Request, which: str, professor: list[str] = Form([]), back: str = Form(""), user: dict = user_is("admin")):
        try:
            with pool.connection() as c:
                found(recordings.choose_for_exam(c, user, which, professor))
        except Problem as exc:
            return exam_professors(request, which, back, 400, error=str(exc))
        return go(f"{BACK.get(back) or f'/current/{which}'}?saved=1")

    @app.get("/current/{which}/delete")
    def delete_for_page(request: Request, which: str, user: dict = user_is("admin")):
        return box_over(request, which, False, "exam_delete_for.html")

    @app.post("/current/{which}/delete")
    def delete_for(request: Request, which: str, name: str = Form(""), user: dict = user_is("admin")):
        """When a professor asks the admin to delete an exam"""
        try:
            with pool.connection() as c:
                deleted.delete(c, user, found(next((e for e in deleted.every(c) if e["id"] == which and not e["deleted_at"]), None)), name)
        except Problem as exc:
            return box_over(request, which, False, "exam_delete_for.html", 400, error=str(exc))
        return go(f"/exams?just={which}")

    @app.post("/deleted/{gone}/undo")
    def undo_delete_for(gone: str, user: dict = user_is("admin")):
        with pool.connection() as c:
            found(deleted.undo(c, user, gone))
        return go(f"/exams?did=undone&exam={gone}")

    @app.post("/deleted/{gone}/back")
    def give_back(gone: str, user: dict = user_is("admin")):
        with pool.connection() as c:
            found(deleted.give_back(c, user, gone))
        return go(f"/exams?deleted=1&did=back&exam={gone}")

    @app.get("/deleted/{gone}/remove")
    def remove_exam_page(request: Request, gone: str, user: dict = user_is("admin")):
        return box_over(request, gone, True, "exam_remove.html")

    @app.post("/deleted/{gone}/remove")
    def remove_exam(request: Request, gone: str, name: str = Form(""), user: dict = user_is("admin")):
        try:
            with pool.connection() as c:
                found(deleted.remove(c, user, gone, name))
        except Problem as exc:
            return box_over(request, gone, True, "exam_remove.html", 400, error=str(exc))
        deleted.later(pool, files, gone)
        return go(f"/exams?deleted=1&removing={gone}")

    @app.post("/deleted/{gone}/keep")
    def keep_exam(gone: str, user: dict = user_is("admin")):
        with pool.connection() as c:
            deleted.keep(c, user, gone)
        return go(f"/exams?deleted=1&did=kept&exam={gone}")

    # Checking

    @app.get("/exams/{exam_id}/progress")
    def progress(request: Request, exam_id: str, stages: bool = False):
        """stages: the four stages on the professor's overview, instead of only the check"""
        with pool.connection() as c:
            exam = found(exams.get(c, request.state.user, exam_id))
            if stages and exam["runs"]:
                f = home.facts(c, request.state.user, exam)
                return page(request, "stages.html", exam=exam, stage=home.stage(exam, f)[0], **f)
            return page(request, "progress.html", exam=exam, p=checking.progress(c, exam))

    @app.post("/exams/{exam_id}/check")
    def check(exam_id: str, what: str = Form(), every: int | None = Form(None), user: dict = user_is("professor")):
        with pool.connection() as c:
            exam = found(exams.get(c, user, exam_id, owner=True))
            if every is not None:
                exams.look_every(c, user, exam_id, every)
            checking.order(c, user, exam, what)
        return go(f"/exams/{exam_id}")

    @app.post("/exams/{exam_id}/every")
    def look_every(exam_id: str, every: int = Form(), user: dict = user_is("professor")):
        """Saved as soon as the slider is moved: the page may be left open for hours while the recordings arrive"""
        with pool.connection() as c:
            found(exams.get(c, user, exam_id, owner=True))
            exams.look_every(c, user, exam_id, every)
        return Response(status_code=204)

    # Reviewing

    def student_of(c, request: Request, student_id: str) -> tuple[dict, dict]:
        return found(recordings.student(c, request.state.user, student_id))

    def student_view(c, request: Request, s: dict, exam: dict) -> dict:
        return review.student(c, request.state.user, s, exam)

    @app.get("/exams/{exam_id}/review")
    def review_page(request: Request, exam_id: str):
        with pool.connection() as c:
            exam = found(exams.get(c, request.state.user, exam_id))
            return page(request, "review.html", here="review", exam=exam, owner=exam["runs"])

    def students_page(request: Request, exam: dict, box: str = "", **values):
        with pool.connection() as c:
            return owners_page(request, "students.html", exam, home.facts(c, request.state.user, exam), here="students", box=box,
                               reviewers=exams.reviewers(c, exam["id"]), **values)

    @app.get("/exams/{exam_id}/students")
    def students(request: Request, exam_id: str, saved: bool = False):
        """The professor's page of students. The review page asks the same address for the numbers."""
        with pool.connection() as c:
            exam = found(exams.get(c, request.state.user, exam_id))
            if not exam["runs"] or "text/html" not in request.headers.get("accept", ""):
                stopped = checking.progress(c, exam)["state"] == "stopped"
                return [{"stopped": stopped, **{k: s[k] for k in ("id", "number", "name", "videos", "checked", "failed", "flags", "left", "unsure", "confirmed", "dismissed", "marked",
                                           "apps")}} for s in recordings.students(c, request.state.user, exam)]
        return students_page(request, exam, saved=saved)

    @app.get("/exams/{exam_id}/students/{student_id}")
    def student_box(request: Request, exam_id: str, student_id: str, user: dict = user_is("professor")):
        with pool.connection() as c:
            s, exam = student_of(c, request, student_id)
            if exam["id"] != exam_id:
                raise HTTPException(404)
            its = review.glance(c, exam, s)
        return students_page(request, exam, box="student.html", open_id=student_id, glance=its)

    @app.get("/students/{student_id}")
    def student(request: Request, student_id: str):
        with pool.connection() as c:
            s, exam = student_of(c, request, student_id)
            review.looked(c, request.state.user, exam["id"], "student opened", student_id, student=s["number"])
            return student_view(c, request, s, exam)

    @app.post("/students/{student_id}/answers")
    def answer(request: Request, student_id: str, answers: Answers):
        with pool.connection() as c:
            s, exam = student_of(c, request, student_id)
            changed = review.save(c, request.state.user, s, [i.model_dump() for i in answers.items])
            return {"student": student_view(c, request, s, exam), "changed": changed}

    @app.post("/students/{student_id}/separate")
    def separate(request: Request, student_id: str, x: Separate):
        """app in what it returns: the new flag, or "" if nothing was done because the flag changed meanwhile"""
        with pool.connection() as c:
            s, exam = student_of(c, request, student_id)
            made = review.separate(c, request.state.user, s, x.app, x.stamp, x.pictures, x.name)
            return {"student": student_view(c, request, s, exam), "app": made}

    @app.post("/students/{student_id}/putback")
    def put_back(request: Request, student_id: str, x: PutBack):
        with pool.connection() as c:
            s, exam = student_of(c, request, student_id)
            done = review.put_back(c, request.state.user, s, x.app, x.stamp)
            return {"student": student_view(c, request, s, exam), "app": x.app.split("/")[0] if done else ""}

    @app.post("/students/{student_id}/marks")
    def mark(request: Request, student_id: str, m: Mark):
        with pool.connection() as c:
            s, exam = student_of(c, request, student_id)
            review.mark(c, request.state.user, s, m.video, m.t, m.severity, m.note)
            return student_view(c, request, s, exam)

    @app.post("/students/{student_id}/marks/{mark_id}/remove")
    def unmark(request: Request, student_id: str, mark_id: str):
        with pool.connection() as c:
            s, exam = student_of(c, request, student_id)
            review.unmark(c, request.state.user, s, exam, mark_id)
            return student_view(c, request, s, exam)

    @app.get("/videos/{video_id}")
    def video(request: Request, video_id: str):
        with pool.connection() as c:
            v = found(c.execute("SELECT * FROM videos WHERE id = %s", [video_id]).fetchone())
            s, exam = student_of(c, request, v["student_id"])
            path = found(files.video(exam, v))
            review.looked(c, request.state.user, exam["id"], "video watched", video_id, student=s["number"], video=v["position"])
        return FileResponse(path, media_type=KINDS.get(v["suffix"], "video/mp4"))

    @app.get("/videos/{video_id}/picture")
    async def picture(request: Request, video_id: str, t: float):
        def find() -> tuple[Path, Path]:
            with pool.connection() as c:
                v = found(c.execute("SELECT v.* FROM videos v JOIN moments m ON m.video_id = v.id WHERE v.id = %s "
                                    "AND m.t = %s::real", [video_id, t]).fetchone())  # only of flagged moments
                _, exam = student_of(c, request, v["student_id"])
                return files.video(exam, v), pictures.path_for(files, exam["id"], v, t)
        return await picture_file(*await run_in_threadpool(find), t)

    async def picture_file(video: Path | None, target: Path, t: float) -> Response:
        """A picture that is made already is shown also without its video."""
        if not await asyncio.get_running_loop().run_in_executor(
                pictures.makers, pictures.make, video, t, target):
            raise HTTPException(404)
        return FileResponse(target, media_type="image/jpeg")

    @app.get("/exams/{exam_id}/flags.csv")
    def export(request: Request, exam_id: str):
        with pool.connection() as c:
            user = request.state.user
            exam = found(exams.get(c, user, exam_id))
            return table("flags", exam_id, review.export(c, user, exam, recordings.students(c, user, exam)))

    def table(what: str, exam_id: str, text: str) -> Response:
        return Response(text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{what}-{exam_id}.csv"'})

    # The folders on the server, for the admins

    def folders_page(request: Request, status: int = 200, **values):
        with pool.connection() as c:
            return admin_page(request, "recordings.html", status, folders=[{**f, "todo": overview.todo(f)} for f in needs.look(c)], where=files.shown, needs=needs.all(c), **values)

    @app.get("/recordings")
    def all_folders(request: Request, saved: bool = False, user: dict = user_is("admin")):
        return folders_page(request, saved=saved)

    @app.get("/recordings/professors")
    def professors_page(request: Request, folder: str, back: str = "", user: dict = user_is("admin")):
        return professors_box(request, folder, back)

    def professors_box(request: Request, folder: str, back: str, status: int = 200, **values):
        with pool.connection() as c:
            recordings.forget(c, files)
            now = recordings.professors(c, folder)
            others = [p for p in recordings.possible(c) if p["id"] not in {x["id"] for x in now}]
        return folders_page(request, status, box="professors.html", folder=folder, about=folder, to="/recordings/professors", now=now, others=others,
                            back=back if back in BACK else "", home=BACK.get(back) or "/recordings", **values)

    @app.post("/recordings/professors")
    def choose_professors(request: Request, folder: str = Form(), professor: list[str] = Form([]), back: str = Form(""), user: dict = user_is("admin")):
        try:
            with pool.connection() as c:
                recordings.choose_professors(c, files, user, folder, professor)
        except Problem as exc:
            return professors_box(request, folder, back, 400, error=str(exc))
        return go(f"{BACK.get(back) or '/recordings'}?saved=1")

    @app.get("/log")
    def log_page(request: Request, user: dict = user_is("admin")):
        f = logbook.asked(request.query_params)
        with pool.connection() as c:
            return admin_page(request, "log.html", f=f, periods=logbook.PERIODS, kinds=logbook.KINDS, people=logbook.people(c), exams=logbook.exam_names(c), **logbook.read(c, f))

    # People

    def people(request: Request, status: int = 200, former: bool = False, box: str = "", **values):
        """The list, with a box over it: account_new, account or account_remove."""
        with pool.connection() as c:
            count = c.execute("SELECT count(*) FILTER (WHERE removed_at IS NULL) AS current, count(removed_at) AS former FROM users").fetchone()
            its = accounts.everybody(c, former)
            names = [r["username"] for r in c.execute("SELECT username FROM users WHERE NOT erased ORDER BY username")]
        return admin_page(request, "accounts.html", status, people=its, usernames=names, count=count, former=former, box=box and f"{box}.html", can_mail=post is not None,
                    site=origins[0], **{"typed": {}, **values})

    def someone(uid: str) -> dict:
        with pool.connection() as c:
            return found(accounts.person(c, uid))

    def pass_on(request: Request, uid: str, code: str, did: str, back: str = ""):
        """Send the code by email. If that is not possible, show it to the admin, once."""
        person, why = someone(uid), "Sending emails is not set up yet."
        if post and not person["email"]:
            why = "This person has no email address yet."
        elif post:
            try:
                post.send(mail.with_code(person, code, request.state.user["shown"], origins[0], accounts.CODE_DAYS))
                return go(f"{BACK.get(back) or '/accounts'}?did={did}&who={uid}")
            except (OSError, smtplib.SMTPException) as exc:
                print("email problem:", type(exc).__name__, flush=True)  # no address
                why = "The email could not be sent."
        return (overview_page if back in BACK else people)(request, code=code, code_for=person["shown"], code_why=why)

    def did_to(did: str, who: str) -> str:
        """What was just done with this person, to say so"""
        with pool.connection() as c:
            its = c.execute("SELECT coalesce(nullif(full_name, ''), username) AS name FROM users WHERE id = %s", [who]).fetchone() if did in DID else None
        return DID[did].format(its["name"]) if its else ""

    @app.get("/accounts")
    def accounts_page(request: Request, former: bool = False, did: str = "", who: str = "", user: dict = user_is("admin")):
        return people(request, former=former, did=did_to(did, who))

    @app.get("/accounts/new")
    def new_account(request: Request, user: dict = user_is("admin")):
        return people(request, box="account_new")

    @app.post("/accounts")
    def create_account(request: Request, username: str = Form(), role: str = Form(), name: str = Form(""), email: str = Form(""),
                       department: str = Form(""), user: dict = user_is("admin")):
        try:
            its = accounts.details(name, email, username, department)
            with pool.connection() as c:
                code = accounts.create_user(c, by=user["id"], role=role, **its)
                uid = c.execute("SELECT id FROM users WHERE username = %s", [its["username"]]).fetchone()["id"]
        except Problem as exc:
            return people(request, 400, box="account_new", error=str(exc), typed={"name": name, "email": email, "username": username,
                                                                                  "department": department, "role": role})
        return pass_on(request, uid, code, "added")

    @app.get("/accounts/{uid}")
    def account_page(request: Request, uid: str, user: dict = user_is("admin")):
        person = someone(uid)
        return go("/accounts?former=1") if person["removed_at"] else people(request, box="account", person=person)

    @app.post("/accounts/{uid}")
    def save_account(request: Request, uid: str, username: str = Form(), name: str = Form(""), email: str = Form(""), department: str = Form(""),
                     user: dict = user_is("admin")):
        person = someone(uid)
        try:
            new = accounts.details(name, email, username, department)
            with pool.connection() as c:
                accounts.change_details(c, uid, user["id"], new)
        except Problem as exc:
            if person["removed_at"]:
                return people(request, 400, former=True, error=str(exc))
            return people(request, 400, box="account", person=person, error=str(exc),
                          typed={"name": name, "email": email, "username": username, "department": department})
        return go(f"/accounts?did=saved&who={uid}")

    @app.get("/accounts/{uid}/remove")
    def remove_page(request: Request, uid: str, user: dict = user_is("admin")):
        return go("/accounts") if uid == user["id"] else remove_box(request, uid)

    def remove_box(request: Request, uid: str, status: int = 200, **values):
        person = someone(uid)
        with pool.connection() as c:
            heirs = accounts.heirs(c, uid)
        return people(request, status, former=bool(person["removed_at"]), box="account_remove", person=person, heirs=heirs, **values)

    @app.post("/accounts/{uid}/remove")
    def remove_account(request: Request, uid: str, username: str = Form(), why: str = Form("left"), heir: str = Form(""), user: dict = user_is("admin")):
        person = someone(uid)
        try:
            with pool.connection() as c:
                accounts.remove(c, uid, user["id"], username, why, heir)
        except Problem as exc:
            if uid == user["id"]:
                return people(request, 400, error=str(exc))
            return remove_box(request, uid, 400, error=str(exc), typed={"why": why, "heir": heir})
        return go(f"/accounts?did={why}&who={uid}")

    @app.post("/accounts/{uid}/{action}")
    def change_account(request: Request, uid: str, action: str, back: str = Form(""), user: dict = user_is("admin")):
        try:
            with pool.connection() as c:
                found(c.execute("SELECT 1 FROM users WHERE id = %s", [uid]).fetchone())
                if action == "reset":
                    code = accounts.reset_password(c, uid, user["id"])
                elif action == "restore":
                    code = accounts.restore(c, uid, user["id"])
                elif action in ("enable", "disable"):
                    accounts.set_active(c, uid, action == "enable", user["id"])
                else:
                    raise HTTPException(404)
        except Problem as exc:
            return people(request, 400, error=str(exc))
        if action in ("reset", "restore"):
            return pass_on(request, uid, code, "sent" if action == "reset" else "restored", back)
        return go(f"/accounts?did={action}d&who={uid}")

    return app

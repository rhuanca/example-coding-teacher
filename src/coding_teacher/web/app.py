"""The web app: one page set for the parent, one for the kid.

Server-rendered HTML. No signup route: users come only from `teacher add-user`.
"""

import asyncio
import logging
import sqlite3
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.datastructures import FormData, UploadFile
from starlette.middleware.sessions import SessionMiddleware

from coding_teacher import db, service
from coding_teacher.config import Config
from coding_teacher.core import MAX_ROUNDS, InvalidTransition, Status, is_final_submission
from coding_teacher.passwords import hash_password, verify_password
from coding_teacher.web.auth import (
    LoginThrottle,
    checked_form,
    csrf_token,
    log_in,
    require_role,
)

log = logging.getLogger(__name__)
HERE = Path(__file__).parent
SESSION_DAYS = 30

# Role check first, then the form: strangers never get their upload parsed.
kid_only = Depends(require_role("kid"))
parent_only = Depends(require_role("parent"))
form_dep = Depends(checked_form)
kid_post = [kid_only, form_dep]
parent_post = [parent_only, form_dep]

# What the parent sees for each step, on every page.
LABELS = {
    Status.ASSIGNED: "Waiting for the kid's code",
    Status.REVIEWING: "AI is reviewing",
    Status.REVIEW_FAILED: "Review failed",
    Status.AWAITING_PARENT: "Ready for you",
    Status.FEEDBACK_SENT: "Kid is fixing",
    Status.DONE: "Done",
}

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}

# Checked when a username does not exist, so a wrong name takes as long as a wrong
# password and does not reveal which names exist.
_DUMMY_HASH = hash_password("not-a-real-password")


def when(utc_text: str | None) -> str:
    """'today 11:58' or '6 Dec, 11:58' in local time, from SQLite's UTC text."""
    if not utc_text:
        return ""
    moment = datetime.fromisoformat(utc_text).replace(tzinfo=UTC).astimezone()
    if moment.date() == datetime.now().astimezone().date():
        return moment.strftime("today %H:%M")
    return f"{moment.day} {moment:%b, %H:%M}"


def create_app(config: Config, conn: sqlite3.Connection, review_fn: service.ReviewFn) -> FastAPI:
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.globals.update(labels=LABELS, Status=Status, MAX_ROUNDS=MAX_ROUNDS,
                                 parent_name=config.parent_name)
    templates.env.filters["when"] = when
    throttle = LoginThrottle()
    tasks: set[asyncio.Task] = set()

    def start_review(exercise_id: int) -> None:
        task = asyncio.create_task(
            service.run_review(
                conn, review_fn, exercise_id, config.review_model, config.daily_llm_cap
            )
        )
        tasks.add(task)
        task.add_done_callback(_finished(tasks))

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        for exercise_id in service.exercises_needing_review(conn):
            start_review(exercise_id)
        yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        SessionMiddleware,
        secret_key=config.session_secret,
        max_age=SESSION_DAYS * 24 * 3600,
        same_site="lax",
        https_only=config.secure_cookies,
    )
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    def render(request: Request, name: str, status_code: int = 200, **context) -> HTMLResponse:
        context.setdefault("flash", request.session.pop("flash", None))
        context.update(csrf=csrf_token(request), role=request.session.get("role"))
        return templates.TemplateResponse(request, name, context, status_code=status_code)

    def redirect(url: str, request: Request | None = None, text: str = "", kind: str = "ok"):
        """Redirect, optionally showing `text` once on the next page.

        kind is "ok" or "problem"; problems are announced to screen readers.
        """
        if text and request is not None:
            request.session["flash"] = {"kind": kind, "text": text}
        return RedirectResponse(url, status_code=303)

    def exercise_or_404(exercise_id: int) -> service.Exercise:
        try:
            return service.get_exercise(conn, exercise_id)
        except service.NotFound:
            raise HTTPException(status_code=404, detail="There is no such exercise.") from None

    # ---------- login ----------

    @app.get("/")
    async def home(request: Request):
        role = request.session.get("role")
        return redirect({"kid": "/kid", "parent": "/parent"}.get(role, "/login"))

    @app.get("/login")
    async def login_page(request: Request):
        return render(request, "login.html")

    @app.post("/login")
    async def login(request: Request, form: FormData = form_dep):
        username = str(form.get("username", "")).strip()
        password = str(form.get("password", ""))
        # Keyed by username only. Someone could keep a name locked, but strangers
        # cannot reach this page: Cloudflare Access stands in front of the app.
        if throttle.is_locked(username):
            return redirect("/login", request, f"Too many tries. Wait 15 minutes, then try "
                            f"again. Or ask {config.parent_name} to help you log in.", "problem")
        user = db.get_user(conn, username)
        valid = verify_password(password, user.password_hash if user else _DUMMY_HASH)
        if user is None or not valid:
            throttle.record_failure(username)
            return redirect("/login", request,
                            "That name or password is not right. Try again.", "problem")
        throttle.reset(username)
        log_in(request, user.id, user.role)
        return redirect("/")

    @app.post("/logout", dependencies=[form_dep])
    async def logout(request: Request):
        request.session.clear()
        return redirect("/login")

    # ---------- kid ----------

    @app.get("/kid")
    async def kid_today(request: Request, _: int = kid_only):
        return render(request, "kid/today.html", exercises=service.kid_today(conn),
                      is_final=is_final_submission)

    @app.get("/kid/badge")
    async def kid_badge(_: int = kid_only):
        count = service.unseen_feedback_count(conn)
        text = "" if count == 0 else ("1 new message" if count == 1 else f"{count} new messages")
        return PlainTextResponse(text)

    def kid_exercise_page(request: Request, exercise: service.Exercise, problem: str = "",
                          code: str = "", status_code: int = 200) -> HTMLResponse:
        feedback = service.feedback_for(conn, exercise.id)
        service.mark_feedback_seen(conn, exercise.id)
        submissions = service.submissions_for(conn, exercise.id)
        return render(
            request,
            "kid/exercise.html",
            status_code=status_code,
            exercise=exercise,
            latest=feedback[-1] if feedback else None,
            earlier=feedback[:-1],
            last_code=submissions[-1].code if submissions else "",
            final=is_final_submission(exercise.status, exercise.round),
            problem=problem,
            code=code,
        )

    @app.get("/kid/exercise/{exercise_id}")
    async def kid_exercise(request: Request, exercise_id: int, _: int = kid_only):
        return kid_exercise_page(request, exercise_or_404(exercise_id))

    @app.post("/kid/exercise/{exercise_id}/submit", dependencies=[kid_only])
    async def kid_submit(request: Request, exercise_id: int, form: FormData = form_dep):
        here = f"/kid/exercise/{exercise_id}"
        exercise = exercise_or_404(exercise_id)
        code, filename, problem = await _read_code(form, config.max_code_bytes,
                                                   config.parent_name)
        if problem:
            # Show the page again with the kid's text kept, and the problem next to the button.
            pasted = str(form.get("code", ""))[: config.max_code_bytes]
            return kid_exercise_page(request, exercise, problem, pasted, status_code=400)
        try:
            needs_review = service.kid_submit(conn, exercise_id, code, filename)
        except InvalidTransition:
            return redirect(here, request, f"Your code is already sent. {config.parent_name} "
                            "is looking at it. You do not need to send it again.")
        if needs_review:
            start_review(exercise_id)
            return redirect(here, request, f"Thank you. Your code was sent to "
                            f"{config.parent_name}.")
        return redirect(here, request, "Thank you. You finished this exercise.")

    # ---------- parent ----------

    @app.get("/parent")
    async def parent_home(request: Request, _: int = parent_only):
        exercises = service.list_exercises(conn)
        return render(
            request, "parent/home.html",
            exercises=exercises,
            needs_you=[e for e in exercises
                       if e.status in (Status.AWAITING_PARENT, Status.REVIEW_FAILED)],
            reviewing=any(e.status is Status.REVIEWING for e in exercises),
            calls_today=service.llm_calls_today(conn),
            cap=config.daily_llm_cap,
        )

    @app.post("/parent/exercises", dependencies=[parent_only])
    async def parent_add_exercise(request: Request, form: FormData = form_dep):
        title = str(form.get("title", "")).strip()
        body = str(form.get("body", "")).strip()
        if not title or not body:
            return redirect("/parent", request, "Write a title and the task text.", "problem")
        service.create_exercise(conn, title, body)
        return redirect("/parent", request, f'Added "{title}". The kid can see it now.')

    @app.get("/parent/exercise/{exercise_id}")
    async def parent_exercise(request: Request, exercise_id: int, _: int = parent_only):
        exercise = exercise_or_404(exercise_id)
        return render(
            request,
            "parent/exercise.html",
            exercise=exercise,
            submissions=service.submissions_for(conn, exercise_id),
            review=service.latest_review(conn, exercise_id),
            feedback=service.feedback_for(conn, exercise_id),
            calls_today=service.llm_calls_today(conn),
            cap=config.daily_llm_cap,
        )

    @app.post("/parent/exercise/{exercise_id}/send", dependencies=[parent_only])
    async def parent_send(request: Request, exercise_id: int, form: FormData = form_dep):
        here = f"/parent/exercise/{exercise_id}"
        exercise_or_404(exercise_id)
        changes = [str(c) for c in form.getlist("change")]
        try:
            service.send_feedback(conn, exercise_id, changes)
        except ValueError as e:
            return redirect(here, request, str(e), "problem")
        except InvalidTransition:
            return redirect(here, request, "A message cannot be sent at this step.", "problem")
        return redirect(here, request, "Sent to the kid.")

    @app.post("/parent/exercise/{exercise_id}/review-again", dependencies=parent_post)
    async def parent_review_again(request: Request, exercise_id: int):
        here = f"/parent/exercise/{exercise_id}"
        exercise_or_404(exercise_id)
        try:
            service.request_review_again(conn, exercise_id)
        except InvalidTransition:
            return redirect(here, request, "A new review cannot start at this step.", "problem")
        start_review(exercise_id)
        return redirect(here, request, "A new review has started.")

    @app.post("/parent/exercise/{exercise_id}/done", dependencies=parent_post)
    async def parent_done(request: Request, exercise_id: int):
        here = f"/parent/exercise/{exercise_id}"
        exercise_or_404(exercise_id)
        try:
            service.mark_done(conn, exercise_id)
        except InvalidTransition:
            return redirect(here, request, "This exercise cannot be marked done at this step.",
                            "problem")
        return redirect(here, request, "Marked as done.")

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        if exc.status_code == 303:
            return RedirectResponse(exc.headers["Location"], status_code=303)
        return render(request, "error.html", status_code=exc.status_code, message=exc.detail)

    return app


async def _read_code(form: FormData, max_bytes: int,
                     parent_name: str) -> tuple[str, str | None, str | None]:
    """The code from the upload (if any) or the text box. Returns (code, filename, problem)."""
    upload = form.get("file")
    if isinstance(upload, UploadFile) and upload.filename:
        raw = await upload.read(max_bytes + 1)
        if len(raw) > max_bytes:
            return "", None, f"This file is too big to send. Ask {parent_name} for help."
        try:
            code = raw.decode("utf-8-sig")  # -sig: Windows editors may add a BOM
        except UnicodeDecodeError:
            return "", None, "This file is not a Python text file. Choose your .py file."
        filename = Path(upload.filename).name
    else:
        code = str(form.get("code", ""))
        if len(code.encode()) > max_bytes:
            return "", None, f"This code is too long to send. Ask {parent_name} for help."
        filename = None
    if not code.strip():
        return "", None, "There is no code yet. Paste your code or choose your .py file."
    return code, filename, None


def _finished(tasks: set[asyncio.Task]):
    def callback(task: asyncio.Task) -> None:
        tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("review task failed", exc_info=task.exception())

    return callback

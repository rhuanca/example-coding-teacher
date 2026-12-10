"""The web app: one page set for the parent, one for the kid.

Server-rendered HTML. No signup route: users come only from `teacher add-user`.
"""

import sqlite3
from contextlib import AbstractAsyncContextManager, asynccontextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    PlainTextResponse,
    RedirectResponse,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData, UploadFile
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from coding_teacher import curriculum, db, service, visuals
from coding_teacher.config import Config
from coding_teacher.core import (
    MAX_ROUNDS,
    InvalidTransition,
    Status,
    is_final_submission,
)
from coding_teacher.generator import Idea, kind_problem
from coding_teacher.passwords import hash_password, verify_password
from coding_teacher.reviewer import AIFailed
from coding_teacher.runner import ReviewRunner
from coding_teacher.web.access import HEADER as ACCESS_HEADER
from coding_teacher.web.access import AccessDenied, AccessVerifier
from coding_teacher.web.auth import (
    LoginThrottle,
    checked_form,
    csrf_token,
    log_in,
    require_role,
)

HERE = Path(__file__).parent
SESSION_DAYS = 30

# Role check first, then the form: strangers never get their upload parsed.
kid_only = Depends(require_role("kid"))
parent_only = Depends(require_role("parent"))
form_dep = Depends(checked_form)
kid_post = [kid_only, form_dep]
parent_post = [parent_only, form_dep]

SECURITY_HEADERS = {
    # Python runs in the kid's browser (Pyodide: WebAssembly in a worker); nothing
    # loads from another site.
    "Content-Security-Policy": ("default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; "
                                "worker-src 'self'; frame-ancestors 'none'"),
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


SKILL_LABELS = {
    curriculum.Status.KNOWN: "Knows it (you marked it)",
    curriculum.Status.CAN_DO: "Can do it",
    curriculum.Status.IN_PROGRESS: "Working on it",
    curriculum.Status.NOT_STARTED: "Not started",
}

CATEGORY_LABELS = {
    "logic": "logic (the code did not work)",
    "structure": "structure",
    "naming": "naming",
    "formatting": "formatting",
    "efficiency": "efficiency",
}

MARKS = {"known": "known", "skip_to_make": "skip_to_make", "none": None}
PROJECT_PREFIX = "project:"  # a plan mark for a level's project: "project:L2"


def create_app(
    config: Config,
    conn: sqlite3.Connection,
    runner: ReviewRunner,
    suggest: service.Suggest,
    ladder: curriculum.Ladder,
    bot: AbstractAsyncContextManager | None = None,
    access: AccessVerifier | None = None,
) -> FastAPI:
    """`bot`, if given, runs (Telegram polling) for as long as the app runs.

    With the Cloudflare Access pair in `config`, every request must carry a valid
    Access assertion. `access` replaces the default verifier (tests only).
    """
    if config.access_team_domain and access is None:
        access = AccessVerifier(config.access_team_domain, config.access_audience)
    if access is not None and not config.access_team_domain:
        raise ValueError("an Access verifier needs the Access settings")
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.globals.update(labels=service.PARENT_LABELS, Status=Status, MAX_ROUNDS=MAX_ROUNDS,
                                 parent_name=config.parent_name, ladder=ladder,
                                 kind_labels=curriculum.KIND_LABELS,
                                 SkillStatus=curriculum.Status, skill_labels=SKILL_LABELS,
                                 category_labels=CATEGORY_LABELS,
                                 waiting_text=config.kid_waiting_text)
    templates.env.filters["step_label"] = lambda item: curriculum.step_label(
        ladder, item.skill_id, item.kind, item.is_review, item.project_level, item.milestone)
    templates.env.filters["when"] = when
    throttle = LoginThrottle()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with bot or nullcontext():
            runner.resume_unfinished()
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

    if access is not None:
        @app.middleware("http")
        async def access_check(request: Request, call_next):
            try:
                await run_in_threadpool(access.verify, request.headers.get(ACCESS_HEADER))
            except AccessDenied:
                return PlainTextResponse(
                    "Sign in through Cloudflare Access to use this site.", status_code=403)
            return await call_next(request)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    if config.allowed_hosts:
        # Outermost: a request for any other host name is refused first.
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=config.allowed_hosts)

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

    def coming_next() -> curriculum.Skill | None:
        """A skill he has not started that the next exercise will practise."""
        try:
            step, _ = service.plan_target(conn, ladder)
        except ValueError:
            return None
        if step.skill_id is None:  # a project milestone: no new words
            return None
        states = service.skill_states(conn, ladder)
        if states[step.skill_id].status is curriculum.Status.NOT_STARTED:
            return ladder.skill(step.skill_id)
        return None

    @app.get("/kid")
    async def kid_today(request: Request, _: int = kid_only):
        exercises = service.kid_today(conn)
        return render(request, "kid/today.html", exercises=exercises,
                      is_final=is_final_submission, coming=coming_next(),
                      today=service.local_today(),  # the date on the timetable
                      todo=service.to_do_first(exercises))

    @app.get("/sw.js", include_in_schema=False)
    async def service_worker():
        # At the root, so it can carry input() answers for every kid page.
        return FileResponse(HERE / "static" / "sw.js", media_type="text/javascript",
                            headers={"Cache-Control": "no-cache"})

    @app.get("/kid/words")
    async def kid_words_page(request: Request, _: int = kid_only):
        open_skills = frozenset(e.skill_id for e in service.list_exercises(conn)
                                if e.skill_id and e.status is not Status.DONE)
        return render(request, "kid/words.html",
                      groups=curriculum.started_skills(
                          ladder, service.skill_states(conn, ladder), open_skills),
                      level_number={lv.id: n for n, lv in enumerate(ladder.levels, 1)})

    @app.get("/kid/path")
    async def kid_path(request: Request, _: int = kid_only):
        states = service.skill_states(conn, ladder)
        projects = service.project_progress(conn, ladder)
        current = curriculum.current_level(ladder, states, projects)
        return render(request, "kid/path.html", current=current,
                      groups=curriculum.can_do_groups(ladder, states, service.local_today()),
                      made=service.portfolio(conn, ladder),
                      level_number={lv.id: n for n, lv in enumerate(ladder.levels, 1)},
                      number=ladder.levels.index(current) + 1 if current else 0,
                      stations=curriculum.path_stations(ladder, states, projects),
                      rows=curriculum.path_rows(current, states, projects) if current else [],
                      project_name=curriculum.project_name(current.capstone) if current else "",
                      milestone_name=curriculum.milestone_name,
                      to_learn_text=curriculum.to_learn_text, states=states,
                      kind_labels=curriculum.KIND_LABELS)

    @app.post("/kid/exercise/{exercise_id}/not-today", dependencies=kid_post)
    async def kid_not_today(request: Request, exercise_id: int):
        exercise = exercise_or_404(exercise_id)
        try:
            service.postpone(conn, exercise_id)
        except InvalidTransition:
            return redirect("/kid", request, "This exercise cannot move now.")
        runner.note(f"{exercise.title}: the kid moved it to tomorrow (Not today).")
        return redirect("/kid", request, f'"{exercise.title}" is moved to tomorrow. That is OK.')

    @app.post("/kid/one-today", dependencies=kid_post)
    async def kid_one_today(request: Request):
        moved = service.keep_one_today(conn)
        if moved:
            runner.note(f"The kid chose one exercise today. Moved to tomorrow: "
                        f"{', '.join(e.title for e in moved)}.")
        return redirect("/kid", request, "OK. Today there is one exercise. The others are "
                        "for tomorrow.")

    @app.post("/kid/exercise/{exercise_id}/predict", dependencies=[kid_only])
    async def kid_predict(request: Request, exercise_id: int, form: FormData = form_dep):
        here = f"/kid/exercise/{exercise_id}"
        exercise_or_404(exercise_id)
        try:
            service.submit_prediction(conn, exercise_id, str(form.get("prediction", "")))
        except ValueError as e:
            return redirect(here, request, str(e), "problem")
        except InvalidTransition:
            return redirect(here, request, "You already answered this one.")
        runner.changed(exercise_id)
        return redirect(f"{here}#result", request)

    @app.post("/kid/exercise/{exercise_id}/ran", dependencies=[kid_only])
    async def kid_ran(request: Request, exercise_id: int, form: FormData = form_dep):
        here = f"/kid/exercise/{exercise_id}"
        exercise = exercise_or_404(exercise_id)
        same = str(form.get("same", ""))
        if same not in ("yes", "no"):
            return redirect(here, request, "Choose yes or no.", "problem")
        try:
            service.set_ran_same(conn, exercise_id, same == "yes")
        except InvalidTransition:
            return redirect(here, request, "Write your answer first.", "problem")
        if same == "no":
            runner.note(f"{exercise.title}: the kid says his computer printed something "
                        "different from the answer stored for this exercise. Check the answer "
                        "on the exercise page.")
        return redirect(f"{here}#result", request, "Thank you." if same == "yes" else
                        f"Thank you. {config.parent_name} will look at it.")

    @app.post("/kid/exercise/{exercise_id}/order", dependencies=[kid_only])
    async def kid_order(request: Request, exercise_id: int, form: FormData = form_dep):
        here = f"/kid/exercise/{exercise_id}"
        exercise_or_404(exercise_id)
        try:
            chosen = [int(str(v)) for v in form.getlist("place")]
            result = service.check_order(conn, exercise_id, chosen)
        except ValueError:
            return redirect(here, request, "Choose a line for every place.", "problem")
        except InvalidTransition:
            return redirect(here, request, "This exercise is finished.")
        if result.solved or result.shown:
            runner.changed(exercise_id)
        return redirect(f"{here}#result", request)

    @app.get("/kid/badge")
    async def kid_badge(_: int = kid_only):
        count = service.unseen_feedback_count(conn)
        text = "" if count == 0 else ("1 new message" if count == 1 else f"{count} new messages")
        return PlainTextResponse(text)

    def kid_words(current: str | None = None) -> list[tuple[str, str]] | None:
        """The words Ctrl+Space offers him, or None when the parent switched it off."""
        if not service.completion_on(conn):
            return None
        return curriculum.taught_words(ladder, service.skill_states(conn, ladder), current)

    def kid_exercise_page(request: Request, exercise: service.Exercise, problem: str = "",
                          code: str = "", status_code: int = 200) -> HTMLResponse:
        feedback = service.feedback_for(conn, exercise.id)
        service.mark_feedback_seen(conn, exercise.id)
        submissions = service.submissions_for(conn, exercise.id)
        skill = ladder.skill(exercise.skill_id) if exercise.skill_id else None
        states = service.skill_states(conn, ladder) if skill else {}
        project = ladder.level(exercise.project_level) if exercise.project_level else None
        return render(
            request,
            "kid/exercise.html",
            status_code=status_code,
            exercise=exercise,
            skill=skill,
            project=project,
            project_name=curriculum.project_name(project.capstone) if project else "",
            milestones=curriculum.milestones(project.capstone) if project else [],
            level=ladder.level(skill.level_id) if skill else None,
            level_number={lv.id: n for n, lv in enumerate(ladder.levels, 1)},
            steps_done=states[skill.id].steps_done if skill else frozenset(),
            comparison=service.prediction_result(exercise) if exercise.kind == "predict" else None,
            puzzle=service.puzzle(exercise) if exercise.kind == "parsons" else None,

            latest=feedback[-1] if feedback else None,
            earlier=feedback[:-1],
            last_code=submissions[-1].code if submissions else "",
            codes={s.round: s.code for s in submissions},  # for marked lines in pictures
            final=is_final_submission(exercise.status, exercise.round),
            problem=problem,
            code=code,
            words=kid_words(exercise.skill_id),
            earlier_version=(service.earlier_version(conn, ladder, exercise.project_level)
                             if exercise.project_level else None),
            today=service.local_today(),  # the date on the worksheet
            task=visuals.task_parts(exercise.body_md),
            # Not on Order the lines (it would give the order away), Make (no program) or
            # Predict (its worksheet shows the program and, after he answers, the values).
            boxes=(visuals.variable_boxes(exercise.code)
                   if exercise.kind in ("fix", "modify") else []),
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
                            "will look at it. You do not need to send it again.")
        if needs_review:
            runner.start(exercise_id)
            return redirect(here, request, f"Thank you. Your code was sent to "
                            f"{config.parent_name}.")
        runner.changed(exercise_id)  # tell the parent the final version arrived
        return redirect(here, request, "Thank you. You finished this exercise.")

    # ---------- parent ----------

    @app.get("/parent")
    async def parent_home(request: Request, _: int = parent_only):
        exercises = service.list_exercises(conn)
        return render(
            request, "parent/home.html",
            exercises=[e for e in exercises if e.status is not Status.DONE],
            ask_on_own=service.waiting_for_on_own(conn),
            needs_you=[e for e in exercises
                       if e.status in (Status.AWAITING_PARENT, Status.REVIEW_FAILED)],
            reviewing=any(e.status is Status.REVIEWING for e in exercises),
            calls_today=service.llm_calls_today(conn),
            cap=config.daily_llm_cap,
            drafts=service.open_drafts(conn),
            next_step=next_step_text(),
        )

    def next_step_text() -> str:
        """What "Suggest" would practise, for the parent to see before asking."""
        try:
            step, _ = service.plan_target(conn, ladder)
        except ValueError as e:
            return str(e)
        return curriculum.step_label(ladder, step.skill_id, step.kind, step.review,
                                     step.project_level, step.milestone)

    @app.post("/parent/drafts", dependencies=[parent_only])
    async def parent_suggest(request: Request, form: FormData = form_dep):
        try:
            drafts = await suggest(str(form.get("topic", "")).strip(),
                                   skill_id=str(form.get("skill_id", "")) or None,
                                   kind=str(form.get("kind", "")) or None)
        except AIFailed as e:
            return redirect("/parent#notice", request, str(e), "problem")
        return redirect("/parent#notice", request,
                        f"The AI suggested {len(drafts)} exercises. Read them below.")

    @app.post("/parent/drafts/{draft_id}/add", dependencies=[parent_only])
    async def parent_add_draft(request: Request, draft_id: int, form: FormData = form_dep):
        title = str(form.get("title", "")).strip()
        body = str(form.get("body", "")).strip()
        if not title or not body:
            return redirect("/parent#notice", request,
                            "Write a title and the task text.", "problem")
        code = form.get("code")
        answer = form.get("answer")
        try:
            service.add_draft(conn, draft_id, title, body,
                              None if code is None else str(code),
                              None if answer is None else str(answer),
                              keep_trace=not form.get("trace_shown") or bool(form.get("keep_trace")))
        except service.NotFound:
            return redirect("/parent#notice", request, "That suggestion was already added or discarded.",
                            "problem")
        return redirect("/parent#notice", request, f'Added "{title}". The kid can see it now.')

    @app.post("/parent/drafts/add-all", dependencies=parent_post)
    async def parent_add_all_drafts(request: Request):
        added = service.add_all_drafts(conn)
        return redirect("/parent#notice", request,
                        f"Added {len(added)} exercises. The kid can see them now.")

    @app.post("/parent/drafts/{draft_id}/discard", dependencies=parent_post)
    async def parent_discard_draft(request: Request, draft_id: int):
        try:
            draft = service.discard_draft(conn, draft_id)
        except service.NotFound:
            return redirect("/parent#notice", request, "That suggestion was already added or discarded.",
                            "problem")
        return redirect("/parent#notice", request, f'Discarded "{draft.title}".')

    @app.post("/parent/exercises", dependencies=[parent_only])
    async def parent_add_exercise(request: Request, form: FormData = form_dep):
        title = str(form.get("title", "")).strip()
        body = str(form.get("body", "")).strip()
        skill_id = str(form.get("skill_id", "")) or None
        kind = str(form.get("kind", "")) or "make"
        code = str(form.get("code", ""))
        answer = str(form.get("answer", ""))
        if not title or not body:
            return redirect("/parent", request, "Write a title and the task text.", "problem")
        if (skill_id and ladder.skill(skill_id) is None) or kind not in curriculum.KINDS:
            return redirect("/parent", request, "Choose a skill and a kind from the lists.",
                            "problem")
        problem = kind_problem(kind, Idea(title, body, "", code, answer))
        if problem:
            return redirect("/parent", request,
                            f"A {curriculum.KIND_LABELS[kind]} exercise is not complete: "
                            f"{problem}.", "problem")
        service.create_exercise(conn, title, body, skill_id=skill_id, kind=kind, code=code,
                                answer=answer)
        return redirect("/parent", request, f'Added "{title}". The kid can see it now.')

    @app.get("/parent/exercise/{exercise_id}")
    async def parent_exercise(request: Request, exercise_id: int, _: int = parent_only):
        exercise = exercise_or_404(exercise_id)
        asks = service.asks_on_own(exercise)
        return render(
            request,
            "parent/exercise.html",
            exercise=exercise,
            asks_on_own=asks,
            comparison=service.prediction_result(exercise) if exercise.kind == "predict" else None,
            puzzle=service.puzzle(exercise) if exercise.kind == "parsons" else None,
            # The radio buttons show his saved answer, or the guess before there is one.
            on_own_guess=asks and (service.on_own_guess(conn, exercise)
                                   if exercise.on_own is None else exercise.on_own),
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
        kept = {str(v) for v in form.getlist("picture")}
        pictures = [str(i) in kept for i in range(len(changes))]
        try:
            service.send_feedback(conn, exercise_id, changes, str(form.get("praise", "")),
                                  pictures)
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
        runner.start(exercise_id)
        return redirect(here, request, "A new review has started.")

    @app.post("/parent/exercise/{exercise_id}/done", dependencies=[parent_only])
    async def parent_done(request: Request, exercise_id: int, form: FormData = form_dep):
        here = f"/parent/exercise/{exercise_id}"
        exercise = exercise_or_404(exercise_id)
        on_own = str(form.get("on_own", ""))
        if service.asks_on_own(exercise) and on_own not in ("yes", "no"):
            return redirect(here, request, "Choose whether he solved it on his own.", "problem")
        try:
            service.mark_done(conn, exercise_id)
        except InvalidTransition:
            return redirect(here, request, "This exercise cannot be marked done at this step.",
                            "problem")
        if service.asks_on_own(exercise):
            service.set_on_own(conn, exercise_id, on_own == "yes")
        return redirect(here, request, "Marked as done.")

    @app.post("/parent/exercise/{exercise_id}/on-own", dependencies=[parent_only])
    async def parent_on_own(request: Request, exercise_id: int, form: FormData = form_dep):
        here = f"/parent/exercise/{exercise_id}"
        exercise_or_404(exercise_id)
        answer = str(form.get("on_own", ""))
        if answer not in ("yes", "no"):
            return redirect(here, request, "Choose yes or no.", "problem")
        try:
            service.set_on_own(conn, exercise_id, answer == "yes")
        except ValueError as e:
            return redirect(here, request, str(e), "problem")
        return redirect(here, request, "Saved: solved on his own." if answer == "yes"
                        else "Saved: solved with help.")

    # ---------- parent: plan, history, progress ----------

    @app.get("/parent/plan")
    async def parent_plan(request: Request, _: int = parent_only):
        states = service.skill_states(conn, ladder)
        known, skip = service.skill_marks(conn)
        projects = service.project_progress(conn, ladder)
        current = curriculum.current_level(ladder, states, projects)
        return render(request, "parent/plan.html", states=states, known=known, skip=skip,
                      current=current, next_step=next_step_text(), projects=projects,
                      skipped_projects=service.project_marks(conn),
                      milestones=curriculum.milestones,
                      completion=service.completion_on(conn))

    @app.post("/parent/plan/completion", dependencies=[parent_only])
    async def parent_completion(request: Request, form: FormData = form_dep):
        on = str(form.get("completion", "")) == "on"
        service.set_completion(conn, on)
        return redirect("/parent/plan#editor", request,
                        "Ctrl+Space now offers words." if on
                        else "Ctrl+Space now offers nothing.")

    @app.post("/parent/plan/mark", dependencies=[parent_only])
    async def parent_mark(request: Request, form: FormData = form_dep):
        given = str(form.get("id", ""))
        mark = str(form.get("mark", ""))
        if given.startswith(PROJECT_PREFIX):
            level_id = given.removeprefix(PROJECT_PREFIX)
            try:
                service.mark_project(conn, ladder, level_id, skip=mark == "known")
            except KeyError:
                return redirect("/parent/plan", request, "Choose a project on the plan.",
                                "problem")
            text = "not needed" if mark == "known" else "needed again"
            return redirect(f"/parent/plan#{level_id}", request,
                            f"The project of {level_id} is marked {text}.")
        level = ladder.level(given)
        skill_ids = [s.id for s in level.skills] if level else [given]
        if mark not in MARKS or (level is None and ladder.skill(given) is None):
            return redirect("/parent/plan", request, "Choose a skill or level on the plan.",
                            "problem")
        service.mark_skills(conn, ladder, skill_ids, MARKS[mark])
        name = f"{level.id} {level.title}" if level else ladder.skill(given).title
        text = {"known": f"Marked {name} as known.",
                "skip_to_make": f"{name}: the next exercise is Make it.",
                "none": f"Removed the mark on {name}."}[mark]
        return redirect(f"/parent/plan#{given}", request, text)

    @app.get("/parent/history")
    async def parent_history(request: Request, _: int = parent_only):
        return render(request, "parent/history.html", rows=service.history(conn))

    @app.get("/parent/progress")
    async def parent_progress(request: Request, _: int = parent_only):
        return render(request, "parent/progress.html", progress=service.progress(conn, ladder),
                      portfolio=service.portfolio(conn, ladder))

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
        return "", None, "There is no code yet. Write your code in the box, or choose your .py file."
    return code, filename, None


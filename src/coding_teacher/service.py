"""What the parent and the kid can do, on top of the database.

Every change of exercise status goes through core.next_state, so the rules live
in one place. Used by the web app now and the Telegram bot later.
"""

import json
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from importlib.resources import files

from coding_teacher import answers, core, curriculum
from coding_teacher.core import Event, InvalidTransition, Status
from coding_teacher.generator import Generated, Milestone, Target
from coding_teacher.reviewer import AIFailed, Review, ReviewFailed

# (exercise text, code, round, earlier messages to the kid, child level) -> Review
ReviewFn = Callable[[str, str, int, list[str], str], Awaitable[Review]]
# (target, past exercise titles, recent messages to the kid, topic) -> Generated
GenerateFn = Callable[[Target, list[str], list[str], str], Awaitable[Generated]]

# suggest_exercises with the connection, ladder, AI and cap filled in (web and
# bot share it): suggest(topic, skill_id=None, kind=None) -> drafts
Suggest = Callable[..., Awaitable[list["Draft"]]]

MAX_TOPIC = 2000  # the parent's wish; a longer one is refused, never cut
BUSY_MESSAGE = "The AI is already writing suggestions. Wait a moment, then reload."
_suggesting = False  # one suggestion request at a time (a second one would cost a call)

PAST_TITLES = 30  # how much history the AI sees when it suggests exercises
RECENT_MESSAGES = 8

# What the parent sees for each step, on the web pages and in Telegram.
PARENT_LABELS = {
    Status.ASSIGNED: "Waiting for the kid's code",
    Status.REVIEWING: "AI is reviewing",
    Status.REVIEW_FAILED: "Review failed",
    Status.AWAITING_PARENT: "Ready for you",
    Status.FEEDBACK_SENT: "Kid is fixing",
    Status.DONE: "Done",
}

DAILY_CAP_MESSAGE = "The daily limit of AI reviews is reached. Try again tomorrow."
SUGGEST_CAP_MESSAGE = "The daily limit of AI calls is reached. Try again tomorrow."


class NotFound(Exception):
    pass


ANSWERED_KINDS = ("predict", "parsons")


@dataclass(frozen=True)
class Exercise:
    id: int
    title: str
    body_md: str
    status: Status
    round: int
    assigned_on: str
    skill_id: str | None = None  # None: not on the ladder (older exercises)
    kind: str = "make"
    is_review: bool = False
    note: str = ""  # for the parent
    code: str = ""  # the program that comes with it (predict, parsons, fix, modify)
    answer: str = ""  # what it prints (predict), or the bug (fix): never shown to the kid
    on_own: bool | None = None  # the parent's "solved on his own?" (None: not asked/answered)
    done_at: str | None = None  # UTC text, as SQLite stores it
    kid_answer: dict | None = None  # Predict / Order the lines: see schema_5.sql
    trace: dict | None = None  # how the values change (Predict, Fix): shown after answering
    project_level: str | None = None  # a project milestone: the level of the project
    milestone: int = 0

    @property
    def answered(self) -> bool:
        """Predict and Order the lines: the kid answers on the page, no code is sent."""
        return self.kind in ANSWERED_KINDS


@dataclass(frozen=True)
class Feedback:
    round: int
    changes: list[str]  # one text per requested change, as the parent approved it
    sent_at: str
    seen: bool
    praise: str = ""  # the opening line, as the parent approved it ("" for none)
    visuals: list = field(default_factory=list)  # one picture (or None) per change


@dataclass(frozen=True)
class StoredReview:
    id: int
    status: str  # pending | ready | failed
    parent_summary: str | None
    suggestions: list[dict]  # 0 to 2 changes
    error: str | None
    praise: str = ""


@dataclass(frozen=True)
class Draft:
    """An exercise the AI suggested. The parent adds it (maybe edited) or discards it."""

    id: int
    title: str
    body_md: str
    note: str
    skill_id: str | None = None
    kind: str = "make"
    is_review: bool = False
    code: str = ""
    answer: str = ""
    trace: dict | None = None
    project_level: str | None = None
    milestone: int = 0


@dataclass(frozen=True)
class Submission:
    round: int
    code: str
    filename: str | None
    created_at: str


# ---------- reading ----------


def load_ladder() -> curriculum.Ladder:
    """The ladder in the package's curriculum.toml. Raises curriculum.LadderError."""
    return curriculum.parse_ladder(files("coding_teacher").joinpath("curriculum.toml").read_text())


_EXERCISE_COLUMNS = ("id, title, body_md, status, round, assigned_on, skill_id, kind, "
                     "is_review, note, task_json, on_own, done_at, kid_answer, project_level, "
                     "milestone")


def get_exercise(conn: sqlite3.Connection, exercise_id: int) -> Exercise:
    row = conn.execute(
        f"SELECT {_EXERCISE_COLUMNS} FROM exercises WHERE id = ?",  # noqa: S608 (fixed text)
        (exercise_id,),
    ).fetchone()
    if row is None:
        raise NotFound(exercise_id)
    return _exercise(row)


def list_exercises(conn: sqlite3.Connection) -> list[Exercise]:
    """Every exercise, newest first (parent view)."""
    rows = conn.execute(
        f"SELECT {_EXERCISE_COLUMNS} FROM exercises ORDER BY id DESC"  # noqa: S608 (fixed text)
    ).fetchall()
    return [_exercise(r) for r in rows]


def kid_today(conn: sqlite3.Connection) -> list[Exercise]:
    """Unfinished exercises, plus those finished today, oldest first."""
    rows = conn.execute(
        f"SELECT {_EXERCISE_COLUMNS} FROM exercises "  # noqa: S608 (fixed text)
        "WHERE assigned_on <= date('now', 'localtime') AND (status != 'done' "
        "OR date(done_at, 'localtime') = date('now', 'localtime')) ORDER BY id"
    ).fetchall()
    return [_exercise(r) for r in rows]


def feedback_for(conn: sqlite3.Connection, exercise_id: int) -> list[Feedback]:
    rows = conn.execute(
        "SELECT round, message_to_kid, sent_at, seen_by_kid_at, praise, visuals FROM feedback "
        "WHERE exercise_id = ? ORDER BY id",
        (exercise_id,),
    ).fetchall()
    return [
        Feedback(r["round"], json.loads(r["message_to_kid"]), r["sent_at"], r[3] is not None,
                 r["praise"], json.loads(r["visuals"]) if r["visuals"] else [])
        for r in rows
    ]


def submissions_for(conn: sqlite3.Connection, exercise_id: int) -> list[Submission]:
    rows = conn.execute(
        "SELECT round, code, filename, created_at FROM submissions "
        "WHERE exercise_id = ? ORDER BY round",
        (exercise_id,),
    ).fetchall()
    return [Submission(**r) for r in rows]


def latest_review(conn: sqlite3.Connection, exercise_id: int) -> StoredReview | None:
    row = conn.execute(
        "SELECT r.id, r.status, r.parent_summary, r.s1_json, r.s2_json, r.error, r.praise "
        "FROM reviews r JOIN submissions s ON s.id = r.submission_id "
        "WHERE s.exercise_id = ? ORDER BY r.id DESC LIMIT 1",
        (exercise_id,),
    ).fetchone()
    if row is None:
        return None
    suggestions = [json.loads(s) for s in (row["s1_json"], row["s2_json"]) if s]
    return StoredReview(row["id"], row["status"], row["parent_summary"], suggestions, row["error"],
                        row["praise"] or "")


def unseen_feedback_count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT count(*) FROM feedback WHERE seen_by_kid_at IS NULL").fetchone()[0]


def llm_calls_today(conn: sqlite3.Connection) -> int:
    return conn.execute(
        "SELECT count(*) FROM llm_calls WHERE day = date('now', 'localtime')"
    ).fetchone()[0]


def local_today() -> date:
    """The family's date (the server's local time zone), as SQL's date('now', 'localtime')."""
    return datetime.now().astimezone().date()


def skill_marks(conn: sqlite3.Connection) -> tuple[set[str], set[str]]:
    """(skills marked known, skills marked skip-to-Make)."""
    marks = {"known": set(), "skip_to_make": set()}
    for skill_id, mark in conn.execute("SELECT skill_id, mark FROM skill_marks"):
        marks[mark].add(skill_id)
    return marks["known"], marks["skip_to_make"]


def done_records(conn: sqlite3.Connection) -> list[curriculum.Done]:
    """Finished exercises on the ladder, for curriculum.skill_states."""
    rows = conn.execute(
        "SELECT skill_id, kind, date(done_at, 'localtime') AS day, on_own, is_review FROM exercises "
        "WHERE status = 'done' AND skill_id IS NOT NULL AND done_at IS NOT NULL"
    ).fetchall()
    return [curriculum.Done(r["skill_id"], r["kind"], date.fromisoformat(r["day"]),
                            None if r["on_own"] is None else bool(r["on_own"]),
                            bool(r["is_review"])) for r in rows]


def skill_states(conn: sqlite3.Connection,
                 ladder: curriculum.Ladder) -> dict[str, curriculum.SkillState]:
    known, skip = skill_marks(conn)
    return curriculum.skill_states(ladder, done_records(conn), known, skip)


def mark_skills(conn: sqlite3.Connection, ladder: curriculum.Ladder, skill_ids: list[str],
                mark: str | None) -> None:
    """Mark skills known or skip-to-Make; None removes the mark. Unknown ids raise KeyError."""
    for skill_id in skill_ids:
        if ladder.skill(skill_id) is None:
            raise KeyError(skill_id)
    with conn:
        for skill_id in skill_ids:
            if mark is None:
                conn.execute("DELETE FROM skill_marks WHERE skill_id = ?", (skill_id,))
            else:
                conn.execute(
                    "INSERT INTO skill_marks (skill_id, mark) VALUES (?, ?) ON CONFLICT (skill_id) "
                    "DO UPDATE SET mark = excluded.mark, marked_at = datetime('now')",
                    (skill_id, mark),
                )


def review_given_today(conn: sqlite3.Connection) -> bool:
    """A spaced review was added today, or is waiting as a suggestion (one a day)."""
    return conn.execute(
        "SELECT EXISTS (SELECT 1 FROM exercises WHERE is_review = 1 "
        "AND assigned_on = date('now', 'localtime')) OR EXISTS (SELECT 1 FROM exercise_drafts "
        "WHERE is_review = 1 AND status = 'open')"
    ).fetchone()[0] == 1


def child_level(conn: sqlite3.Connection, ladder: curriculum.Ladder,
                exercise: "Exercise | None" = None) -> str:
    """What the kid knows, for the AI; with the exercise's skill and kind if it has one."""
    text = curriculum.level_text(ladder, skill_states(conn, ladder))
    skill = ladder.skill(exercise.skill_id) if exercise and exercise.skill_id else None
    if skill is not None:
        text += (f"\nThis exercise practises: {skill.title} ({skill.can_do}) "
                 f"Kind: {curriculum.KIND_LABELS[exercise.kind]}.")
    level = ladder.level(exercise.project_level) if exercise and exercise.project_level else None
    if level is not None:
        text += (f"\nThis exercise is milestone {exercise.milestone} of the level's project: "
                 f"{curriculum.project_intro(level.capstone)} Earlier milestones are already "
                 "in his program.")
    return text


def plan_target(conn: sqlite3.Connection, ladder: curriculum.Ladder, skill_id: str | None = None,
                kind: str | None = None) -> tuple[curriculum.Step, Target]:
    """What the next suggestions practise: the next step on the ladder, or the skill
    (and kind) the parent picked. Raises ValueError with a message for the parent."""
    states = skill_states(conn, ladder)
    if skill_id:
        if ladder.skill(skill_id) is None:
            raise ValueError("That skill is not on the ladder.")
        step = curriculum.step_for(ladder, states, skill_id)
    else:
        step = curriculum.next_step(ladder, states, local_today(),
                                    allow_review=not review_given_today(conn),
                                    projects=project_progress(conn, ladder))
        if step is None:
            raise ValueError("Every skill and project on the ladder is done. "
                             "Pick a skill to practise.")
    if step.project_level:  # a milestone is always Make it: a chosen kind does not apply
        return step, project_target(conn, ladder, states, step)
    if kind:
        if kind not in curriculum.KINDS:
            raise ValueError("That kind of exercise does not exist.")
        step = curriculum.Step(step.skill_id, kind, step.review)
    skill = ladder.skill(step.skill_id)
    level = ladder.level(skill.level_id)
    target = Target(
        level_title=f"{level.id} {level.title}", skill_title=skill.title, can_do=skill.can_do,
        keywords=skill.keywords, kind=step.kind, review=step.review,
        level_text=curriculum.level_text(ladder, states), theme=ladder.theme,
        max_lines=level.max_lines,
        functions=curriculum.functions_allowed(ladder, states, skill.id),
    )
    return step, target


# ---------- projects ----------

PLAN_HELP = "skeleton"  # levels 1-5: a skeleton with comment lines and empty functions
NAMES_HELP = "names"  # levels 6-9: the functions to write, by name
NO_HELP = "none"  # level 10 on: only what the milestone must do


def project_help(level_number: int) -> str:
    """Help fades as he climbs: how much a milestone exercise gives him."""
    return PLAN_HELP if level_number <= 5 else NAMES_HELP if level_number <= 9 else NO_HELP


def completion_on(conn: sqlite3.Connection) -> bool:
    """Whether Ctrl+Space offers words in the kid's editor (on unless the parent
    switched it off)."""
    row = conn.execute("SELECT value FROM settings WHERE key = 'completion'").fetchone()
    return row is None or row[0] == "on"


def set_completion(conn: sqlite3.Connection, on: bool) -> None:
    with conn:
        conn.execute("INSERT INTO settings (key, value) VALUES ('completion', ?) "
                     "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                     ("on" if on else "off",))


def project_marks(conn: sqlite3.Connection) -> set[str]:
    """Levels whose project the parent marked as not needed."""
    return {level_id for (level_id,) in conn.execute("SELECT level_id FROM project_marks")}


def mark_project(conn: sqlite3.Connection, ladder: curriculum.Ladder, level_id: str,
                 skip: bool) -> None:
    """Mark a level's project as not needed (skip=True), or needed again."""
    level = ladder.level(level_id)
    if level is None or not curriculum.milestones(level.capstone):
        raise KeyError(level_id)
    with conn:
        if skip:
            conn.execute("INSERT OR IGNORE INTO project_marks (level_id) VALUES (?)", (level_id,))
        else:
            conn.execute("DELETE FROM project_marks WHERE level_id = ?", (level_id,))


def project_progress(conn: sqlite3.Connection, ladder: curriculum.Ladder) -> dict[str, int]:
    """Milestones finished per level: the highest milestone done, or all of them
    when the parent marked the project as not needed."""
    progress = dict(conn.execute(
        "SELECT project_level, MAX(milestone) FROM exercises "
        "WHERE status = 'done' AND project_level IS NOT NULL GROUP BY project_level"
    ).fetchall())
    for level_id in project_marks(conn):
        level = ladder.level(level_id)
        if level is not None:
            progress[level_id] = len(curriculum.milestones(level.capstone))
    return progress


def _final_code(conn: sqlite3.Connection, level_id: str) -> str:
    """His last version of a level's project: the last code sent for its latest
    finished milestone, or ""."""
    row = conn.execute(
        "SELECT s.code FROM submissions s JOIN exercises e ON e.id = s.exercise_id "
        "WHERE e.project_level = ? AND e.status = 'done' "
        "ORDER BY e.milestone DESC, e.id DESC, s.round DESC, s.id DESC LIMIT 1",
        (level_id,),
    ).fetchone()
    return row[0] if row else ""


def previous_version(conn: sqlite3.Connection, ladder: curriculum.Ladder, level_id: str) -> str:
    """The program a milestone starts from: his version from the last milestone of
    this project; for the first milestone of a new version ("My game, version 2"),
    the final version of the previous level's project. "" when there is none."""
    code = _final_code(conn, level_id)
    if code:
        return code
    level = ladder.level(level_id)
    earlier = [lv for lv in ladder.levels[:ladder.levels.index(level)] if lv.capstone]
    if earlier and curriculum.continues(earlier[-1], level):
        return _final_code(conn, earlier[-1].id)
    return ""


def earlier_version(conn: sqlite3.Connection, ladder: curriculum.Ladder,
                    level_id: str) -> tuple[str, str] | None:
    """The finished version this level's project carries on ("My game, version 1"
    for version 2): its name and his final code, for him to read beside the new
    one. None when the project starts fresh or the earlier one has no code."""
    level = ladder.level(level_id)
    if level is None:
        return None
    earlier = [lv for lv in ladder.levels[:ladder.levels.index(level)] if lv.capstone]
    if not earlier or not curriculum.continues(earlier[-1], level):
        return None
    code = _final_code(conn, earlier[-1].id)
    return (curriculum.project_name(earlier[-1].capstone), code) if code else None


@dataclass(frozen=True)
class ProjectCard:
    """A finished project, for the parent's portfolio."""

    level: curriculum.Level
    name: str
    code: str  # his final version

    @property
    def lines(self) -> int:
        return sum(1 for line in self.code.splitlines() if line.strip())


def portfolio(conn: sqlite3.Connection, ladder: curriculum.Ladder) -> list[ProjectCard]:
    """His finished projects, in ladder order (projects marked not needed have no code)."""
    progress = project_progress(conn, ladder)
    skipped = project_marks(conn)
    return [ProjectCard(lv, curriculum.project_name(lv.capstone), _final_code(conn, lv.id))
            for lv in ladder.levels
            if lv.id not in skipped and curriculum.milestones(lv.capstone)
            and progress.get(lv.id, 0) >= len(curriculum.milestones(lv.capstone))]


def project_target(conn: sqlite3.Connection, ladder: curriculum.Ladder,
                   states: dict[str, curriculum.SkillState], step: curriculum.Step) -> Target:
    level = ladder.level(step.project_level)
    number = ladder.levels.index(level) + 1
    steps = curriculum.milestones(level.capstone)
    milestone = Milestone(
        project=curriculum.project_intro(level.capstone), number=step.milestone,
        count=len(steps), text=steps[step.milestone - 1],
        previous_code=previous_version(conn, ladder, level.id), help=project_help(number))
    return Target(
        level_title=f"{level.id} {level.title}",
        skill_title=f"Project: {curriculum.project_name(level.capstone)}", can_do="",
        keywords=tuple(k for s in level.skills for k in s.keywords), kind="make", review=False,
        level_text=curriculum.level_text(ladder, states), theme=ladder.theme,
        max_lines=level.max_lines,
        functions=curriculum.functions_allowed(ladder, states, level.skills[-1].id),
        milestone=milestone,
    )


# ---------- parent actions ----------


def create_exercise(conn: sqlite3.Connection, title: str, body: str, source: str = "pasted", *,
                    skill_id: str | None = None, kind: str = "make", is_review: bool = False,
                    note: str = "", code: str = "", answer: str = "",
                    project_level: str | None = None, milestone: int = 0) -> int:
    with conn:
        return _insert_exercise(conn, title, body, source, skill_id, kind, is_review, note,
                                code, answer, None, project_level, milestone)


def _insert_exercise(conn: sqlite3.Connection, title: str, body: str, source: str,
                     skill_id: str | None, kind: str, is_review: bool, note: str, code: str,
                     answer: str, trace: dict | None = None, project_level: str | None = None,
                     milestone: int = 0) -> int:
    """Call inside a transaction."""
    return conn.execute(
        # The local date: kid_today compares with the family's day, not UTC's.
        "INSERT INTO exercises (title, body_md, source, assigned_on, skill_id, kind, is_review, "
        "note, task_json, project_level, milestone) "
        "VALUES (?, ?, ?, date('now', 'localtime'), ?, ?, ?, ?, ?, ?, ?)",
        (title.strip(), body.strip(), source, skill_id or None, kind, int(is_review),
         note.strip(), _task_json(code, answer, trace), project_level or None,
         milestone or None),
    ).lastrowid


def _task_json(code: str, answer: str, trace: dict | None = None) -> str | None:
    code, answer = code.rstrip(), answer.strip()
    if not (code or answer or trace):
        return None
    task = {"code": code, "answer": answer}
    if trace:
        task["trace"] = trace
    return json.dumps(task)


def send_feedback(conn: sqlite3.Connection, exercise_id: int, changes: list[str],
                  praise: str = "", pictures: list[bool] | None = None) -> None:
    """Send the parent's message to the kid: the praise line, then the changes.

    `pictures[i]` says whether change slot i keeps its picture (None: all keep it).

    `changes` are in the order of the review's suggestions (one slot each, "" for a
    dropped one), so each sent change keeps its category. Empty changes are
    dropped; a message may be only praise."""
    review = latest_review(conn, exercise_id)
    suggestions = review.suggestions if review else []
    categories = [suggestions[i]["category"] if i < len(suggestions) else "own"
                  for i, c in enumerate(changes) if c.strip()]
    # The picture of each sent change, unless the parent unchecked it (None: keep all).
    visuals = [suggestions[i].get("aid")
               if i < len(suggestions) and (pictures is None or (i < len(pictures) and pictures[i]))
               else None
               for i, c in enumerate(changes) if c.strip()]
    changes = [c.strip() for c in changes if c.strip()]
    praise = praise.strip()
    if not changes and not praise:
        raise ValueError("Write the first line or at least one change for the kid.")
    exercise = get_exercise(conn, exercise_id)
    drafts = [s["draft_for_kid"].strip() for s in suggestions]
    ai_praise = review.praise.strip() if review else ""
    if changes == drafts and praise == ai_praise:
        action = "approved"
    elif any(c in drafts for c in changes) or (praise and praise == ai_praise):
        action = "edited"
    else:
        action = "own_text"
    with conn:
        _move(conn, exercise, Event.PARENT_SEND_FEEDBACK)
        conn.execute(
            "INSERT INTO feedback (exercise_id, review_id, round, message_to_kid, parent_action, "
            "praise, categories, visuals) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (exercise_id, review.id if review else None, exercise.round, json.dumps(changes), action,
             praise, json.dumps(categories), json.dumps(visuals)),
        )


def mark_done(conn: sqlite3.Connection, exercise_id: int) -> None:
    with conn:
        _move(conn, get_exercise(conn, exercise_id), Event.PARENT_MARK_DONE)


def request_review_again(conn: sqlite3.Connection, exercise_id: int) -> None:
    """Parent asks the AI again (after a review) or retries (after a failure).

    The review itself is started separately with run_review.
    """
    exercise = get_exercise(conn, exercise_id)
    event = Event.PARENT_RETRY if exercise.status is Status.REVIEW_FAILED else Event.PARENT_RE_REVIEW
    with conn:
        _move(conn, exercise, event)


# ---------- kid actions ----------


def kid_submit(conn: sqlite3.Connection, exercise_id: int, code: str, filename: str | None) -> bool:
    """Store the kid's code. Returns True if it needs a review (False: final version)."""
    exercise = get_exercise(conn, exercise_id)
    if exercise.answered:
        raise InvalidTransition(f"a {exercise.kind} exercise is answered on the page")
    new_status, new_round = core.next_state(exercise.status, exercise.round, Event.KID_SUBMIT)
    with conn:
        _move(conn, exercise, Event.KID_SUBMIT)
        conn.execute(
            "INSERT INTO submissions (exercise_id, round, code, filename) VALUES (?, ?, ?, ?)",
            (exercise_id, new_round, code, filename),
        )
    return new_status is Status.REVIEWING


def mark_feedback_seen(conn: sqlite3.Connection, exercise_id: int) -> None:
    with conn:
        conn.execute(
            "UPDATE feedback SET seen_by_kid_at = datetime('now') "
            "WHERE exercise_id = ? AND seen_by_kid_at IS NULL",
            (exercise_id,),
        )


# ---------- the review ----------


async def run_review(
    conn: sqlite3.Connection, review_fn: ReviewFn, exercise_id: int, model: str, daily_cap: int,
    ladder: curriculum.Ladder,
) -> None:
    """Review the latest submission of an exercise that is in `reviewing`.

    Ends in awaiting_parent (success) or review_failed (any failure, including
    the daily cap). Never raises for an expected failure.
    """
    exercise = get_exercise(conn, exercise_id)
    if exercise.status is not Status.REVIEWING:
        return
    submission = conn.execute(
        "SELECT id, code FROM submissions WHERE exercise_id = ? ORDER BY round DESC LIMIT 1",
        (exercise_id,),
    ).fetchone()
    with conn:
        review_id = conn.execute(
            "INSERT INTO reviews (submission_id, model) VALUES (?, ?)", (submission["id"], model)
        ).lastrowid

    if not core.can_call_llm(llm_calls_today(conn), daily_cap):
        _fail(conn, exercise_id, review_id, DAILY_CAP_MESSAGE)
        return
    # Count the call before making it, so reviews running at the same time
    # cannot all slip under the cap. Tokens are filled in afterwards.
    with conn:
        call_id = conn.execute(
            "INSERT INTO llm_calls (review_id, kind, model) VALUES (?, 'review', ?)",
            (review_id, model),
        ).lastrowid

    earlier = [
        "\n".join(f"Change {i} of {len(f.changes)}: {c}" for i, c in enumerate(f.changes, 1))
        for f in feedback_for(conn, exercise_id) if f.changes
    ]
    task = exercise.body_md
    if exercise.code:
        task += f"\n\nThe program that came with the exercise:\n{exercise.code}"
    try:
        review = await review_fn(task, submission["code"], exercise.round, earlier,
                                 child_level(conn, ladder, exercise))
    except ReviewFailed as e:
        _fail(conn, exercise_id, review_id, str(e))
        return
    except Exception:
        # A bug, not an expected failure: free the exercise, then let it be logged.
        _fail(conn, exercise_id, review_id, "Unexpected error. See the server log.")
        raise

    with conn:
        conn.execute(
            "UPDATE llm_calls SET model = ?, input_tokens = ?, output_tokens = ? WHERE id = ?",
            (review.model, review.input_tokens, review.output_tokens, call_id),
        )
        conn.execute(
            "UPDATE reviews SET status = 'ready', model = ?, parent_summary = ?, praise = ?, "
            "s1_json = ?, s2_json = ? WHERE id = ?",
            (
                review.model,
                review.parent_summary,
                review.praise,
                *(json.dumps(asdict(c)) if c else None
                  for c in (*review.changes, None, None)[:2]),
                review_id,
            ),
        )
        _move(conn, get_exercise(conn, exercise_id), Event.REVIEW_READY)


# ---------- AI suggestions for new exercises ----------


_DRAFT_COLUMNS = ("id, title, body_md, note, skill_id, kind, is_review, task_json, project_level, "
                  "milestone")


def open_drafts(conn: sqlite3.Connection) -> list[Draft]:
    rows = conn.execute(
        f"SELECT {_DRAFT_COLUMNS} FROM exercise_drafts "  # noqa: S608 (fixed text)
        "WHERE status = 'open' ORDER BY id"
    ).fetchall()
    return [_draft(r) for r in rows]


def get_open_draft(conn: sqlite3.Connection, draft_id: int) -> Draft:
    row = conn.execute(
        f"SELECT {_DRAFT_COLUMNS} FROM exercise_drafts "  # noqa: S608 (fixed text)
        "WHERE id = ? AND status = 'open'",
        (draft_id,),
    ).fetchone()
    if row is None:
        raise NotFound(draft_id)
    return _draft(row)


def suggestion_inputs(conn: sqlite3.Connection) -> tuple[list[str], list[str]]:
    """What the AI sees: recent exercise titles and recent changes asked of the kid."""
    titles = [r[0] for r in conn.execute(
        "SELECT title FROM exercises ORDER BY id DESC LIMIT ?", (PAST_TITLES,))]
    messages = []
    for (texts,) in conn.execute("SELECT message_to_kid FROM feedback ORDER BY id DESC LIMIT ?",
                                 (RECENT_MESSAGES,)):
        messages.extend(json.loads(texts))
    return titles, messages[:RECENT_MESSAGES]


async def suggest_exercises(conn: sqlite3.Connection, ladder: curriculum.Ladder,
                            generate_fn: GenerateFn, model: str, daily_cap: int, topic: str = "",
                            skill_id: str | None = None, kind: str | None = None) -> list[Draft]:
    """Ask the AI for two exercises for the next step on the ladder (or the skill and
    kind the parent picked) and keep them as open drafts. Raises AIFailed."""
    global _suggesting
    # No await between the checks and the flag, so two requests cannot both pass.
    if _suggesting:
        raise AIFailed(BUSY_MESSAGE)
    if not core.can_call_llm(llm_calls_today(conn), daily_cap):
        raise AIFailed(SUGGEST_CAP_MESSAGE)
    topic = topic.strip()
    if len(topic) > MAX_TOPIC:
        raise AIFailed(f"Your wish is {len(topic)} characters long. Make it shorter than "
                       f"{MAX_TOPIC}, then ask again. No AI call was used.")
    try:
        step, target = plan_target(conn, ladder, skill_id, kind)
    except ValueError as e:
        raise AIFailed(str(e)) from e
    titles, messages = suggestion_inputs(conn)
    with conn:  # counted before the call, like reviews
        call_id = conn.execute(
            "INSERT INTO llm_calls (kind, model) VALUES ('generate', ?)", (model,)
        ).lastrowid
    _suggesting = True
    try:
        generated = await generate_fn(target, titles, messages, topic)
    finally:
        _suggesting = False
    with conn:
        conn.execute(
            "UPDATE llm_calls SET model = ?, input_tokens = ?, output_tokens = ? WHERE id = ?",
            (generated.model, generated.input_tokens, generated.output_tokens, call_id),
        )
        # A milestone starts from his program so far, if the AI left the code empty.
        start = target.milestone.previous_code if target.milestone else ""
        ids = [
            conn.execute(
                "INSERT INTO exercise_drafts (title, body_md, note, model, skill_id, kind, "
                "is_review, task_json, project_level, milestone) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (d.title.strip(), d.body.strip(), d.note.strip(), generated.model, step.skill_id,
                 step.kind, int(step.review), _task_json(d.code or start, d.answer, d.trace),
                 step.project_level, step.milestone or None),
            ).lastrowid
            for d in (generated.first, generated.second)
        ]
    return [get_open_draft(conn, i) for i in ids]


def add_draft(conn: sqlite3.Connection, draft_id: int, title: str | None = None,
              body: str | None = None, code: str | None = None,
              answer: str | None = None, keep_trace: bool = True) -> int:
    """Turn an open draft into an exercise for the kid, with the parent's edits if any.
    The draft's skill, kind, note and value table (unless dropped) go with it."""
    draft = get_open_draft(conn, draft_id)
    with conn:  # one transaction: a draft becomes exactly one exercise
        exercise_id = _insert_exercise(
            conn, title or draft.title, body or draft.body_md, "ai", draft.skill_id, draft.kind,
            draft.is_review, draft.note, draft.code if code is None else code,
            draft.answer if answer is None else answer, draft.trace if keep_trace else None,
            draft.project_level, draft.milestone)
        conn.execute("UPDATE exercise_drafts SET status = 'added', exercise_id = ? WHERE id = ?",
                     (exercise_id, draft_id))
    return exercise_id


def add_all_drafts(conn: sqlite3.Connection) -> list[int]:
    """Add every open draft as it is (the parent's "Add all")."""
    return [add_draft(conn, d.id) for d in open_drafts(conn)]


def discard_draft(conn: sqlite3.Connection, draft_id: int) -> Draft:
    draft = get_open_draft(conn, draft_id)
    with conn:
        conn.execute("UPDATE exercise_drafts SET status = 'discarded' WHERE id = ?", (draft_id,))
    return draft


def exercises_needing_review(conn: sqlite3.Connection) -> list[int]:
    """Exercises left in `reviewing`, e.g. after a restart."""
    return [r[0] for r in conn.execute("SELECT id FROM exercises WHERE status = 'reviewing'")]


# ---------- kid: Predict and Order the lines (checked here, no AI) ----------


def _answerable(conn: sqlite3.Connection, exercise_id: int, kind: str) -> Exercise:
    exercise = get_exercise(conn, exercise_id)
    if exercise.kind != kind:
        raise InvalidTransition(f"not a {kind} exercise")
    return exercise


def _save_answer(conn: sqlite3.Connection, exercise: Exercise, answer: dict,
                 finished: bool) -> None:
    with conn:
        conn.execute("UPDATE exercises SET kid_answer = ? WHERE id = ?",
                     (json.dumps(answer), exercise.id))
        if finished:
            _move(conn, exercise, Event.KID_ANSWER)


def submit_prediction(conn: sqlite3.Connection, exercise_id: int, prediction: str) -> None:
    """The kid's prediction finishes a Predict exercise. Raises ValueError if it is
    empty, InvalidTransition if it was already answered."""
    exercise = _answerable(conn, exercise_id, "predict")
    if not prediction.strip():
        raise ValueError("Write what you think the program prints.")
    core.next_state(exercise.status, exercise.round, Event.KID_ANSWER)  # raises if answered
    _save_answer(conn, exercise, {"prediction": prediction, "ran_same": None}, finished=True)


def prediction_result(exercise: Exercise) -> answers.Comparison | None:
    """His prediction next to what Python prints, once he has answered."""
    if not exercise.kid_answer:
        return None
    return answers.compare(exercise.kid_answer["prediction"], exercise.answer)


def set_ran_same(conn: sqlite3.Connection, exercise_id: int, same: bool) -> None:
    """His answer to "Press Run. Did it print the same?" """
    exercise = _answerable(conn, exercise_id, "predict")
    if exercise.kid_answer is None:
        raise InvalidTransition("no prediction yet")
    _save_answer(conn, exercise, {**exercise.kid_answer, "ran_same": same}, finished=False)


@dataclass(frozen=True)
class Puzzle:
    """An Order-the-lines exercise as the kid sees it."""

    lines: list[str]  # the program's lines, in the right order
    mixed: list[int]  # the order they are shown in (indexes into `lines`)
    tries: list[list[int]]  # his checks so far
    shown: bool  # the right order was shown after the last try

    @property
    def last(self) -> list[int] | None:
        return self.tries[-1] if self.tries else None

    @property
    def in_place(self) -> int:
        return answers.lines_in_place(self.last, self.lines) if self.last else 0

    @property
    def solved(self) -> bool:
        return self.last is not None and self.in_place == len(self.lines)

    @property
    def tries_left(self) -> int:
        return max(answers.PARSONS_TRIES - len(self.tries), 0)


def puzzle(exercise: Exercise) -> Puzzle:
    lines = answers.program_lines(exercise.code)
    answer = exercise.kid_answer or {}
    # Mixed once and for good: the same order every time the page is opened.
    return Puzzle(lines, answers.shuffled_order(len(lines), exercise.id),
                  answer.get("tries", []), answer.get("shown", False))


def check_order(conn: sqlite3.Connection, exercise_id: int, chosen: list[int]) -> Puzzle:
    """One check of his order. All lines in place, or the last try, finishes it (the
    last try shows the right order). Raises ValueError for an incomplete choice."""
    exercise = _answerable(conn, exercise_id, "parsons")
    core.next_state(exercise.status, exercise.round, Event.KID_ANSWER)  # raises if finished
    before = puzzle(exercise)
    if len(chosen) != len(before.lines) or not all(0 <= i < len(before.lines) for i in chosen):
        raise ValueError("Choose a line for every place.")
    tries = [*before.tries, chosen]
    solved = answers.lines_in_place(chosen, before.lines) == len(before.lines)
    finished = solved or len(tries) >= answers.PARSONS_TRIES
    _save_answer(conn, exercise, {"tries": tries, "shown": finished and not solved},
                 finished=finished)
    return puzzle(get_exercise(conn, exercise_id))


# ---------- kid: "not today" ----------


def postpone(conn: sqlite3.Connection, exercise_id: int) -> None:
    """Move an exercise to tomorrow, with no penalty. Only when it is the kid's turn."""
    exercise = get_exercise(conn, exercise_id)
    if exercise.status not in (Status.ASSIGNED, Status.FEEDBACK_SENT):
        raise InvalidTransition("not the kid's turn")
    tomorrow = local_today() + timedelta(days=1)
    with conn:
        conn.execute("UPDATE exercises SET assigned_on = ? WHERE id = ?",
                     (tomorrow.isoformat(), exercise_id))


def to_do_first(exercises: list[Exercise]) -> list[Exercise]:
    """The lessons he can work on now, in Today's order: Dad's messages first, then new ones."""
    return ([e for e in exercises if e.status is Status.FEEDBACK_SENT]
            + [e for e in exercises if e.status is Status.ASSIGNED])


def keep_one_today(conn: sqlite3.Connection) -> list[Exercise]:
    """A hard day: keep only lesson 1 of Today; move the other lessons to tomorrow.
    Returns the moved ones."""
    moved = to_do_first(kid_today(conn))[1:]
    for e in moved:
        postpone(conn, e.id)
    return moved


# ---------- "solved on his own?", history and progress (parent pages) ----------

RECENT_DAYS = 30  # "recurring mistakes": the last 30 days against earlier
RECURRING = 3  # a kind of change sent this often recently is flagged
WEEKS_SHOWN = 8


def asks_on_own(exercise: Exercise) -> bool:
    """Does finishing this exercise ask "solved on his own?" Makes and code reviews
    on the ladder do: the answer decides can-do and the next review. A Predict or
    Order-the-lines review never does: it never counts against him."""
    return exercise.skill_id is not None and (
        exercise.kind == "make" or (exercise.is_review and not exercise.answered))


def sent_categories(conn: sqlite3.Connection, exercise_id: int) -> list[str]:
    """The kinds of change sent to the kid for this exercise, in order."""
    rows = conn.execute("SELECT categories FROM feedback WHERE exercise_id = ? ORDER BY id",
                        (exercise_id,))
    return [c for (text,) in rows if text for c in json.loads(text)]


def reviewed_rounds(exercise: Exercise) -> int:
    """How many of his versions were reviewed (the final version is not)."""
    return min(exercise.round, core.MAX_ROUNDS)


def on_own_guess(conn: sqlite3.Connection, exercise: Exercise) -> bool:
    """The pre-filled answer: yes if it needed at most one review round and no
    change about logic (code that did not work) was sent."""
    return reviewed_rounds(exercise) <= 1 and "logic" not in sent_categories(conn, exercise.id)


def set_on_own(conn: sqlite3.Connection, exercise_id: int, on_own: bool) -> None:
    """The parent's answer (it can be changed later). Raises ValueError if the
    exercise is not finished or does not ask."""
    exercise = get_exercise(conn, exercise_id)
    if exercise.status is not Status.DONE or not asks_on_own(exercise):
        raise ValueError("This exercise does not ask whether he solved it on his own.")
    with conn:
        conn.execute("UPDATE exercises SET on_own = ? WHERE id = ?", (int(on_own), exercise_id))


def waiting_for_on_own(conn: sqlite3.Connection) -> list[Exercise]:
    """Finished exercises whose "solved on his own?" is not answered yet, oldest first."""
    rows = conn.execute(
        f"SELECT {_EXERCISE_COLUMNS} FROM exercises "  # noqa: S608 (fixed text)
        "WHERE status = 'done' AND on_own IS NULL AND skill_id IS NOT NULL "
        "ORDER BY done_at, id"
    ).fetchall()
    return [e for e in map(_exercise, rows) if asks_on_own(e)]


def _local_day(utc_text: str) -> date:
    return datetime.fromisoformat(utc_text).replace(tzinfo=UTC).astimezone().date()


@dataclass(frozen=True)
class HistoryRow:
    exercise: Exercise
    done_on: date
    rounds: int  # reviewed rounds
    categories: list[str]  # kinds of change sent


def history(conn: sqlite3.Connection) -> list[HistoryRow]:
    """Finished exercises, newest first."""
    rows = conn.execute(
        f"SELECT {_EXERCISE_COLUMNS} FROM exercises "  # noqa: S608 (fixed text)
        "WHERE status = 'done' AND done_at IS NOT NULL ORDER BY done_at DESC, id DESC"
    ).fetchall()
    exercises = [_exercise(r) for r in rows]
    return [HistoryRow(e, _local_day(e.done_at), reviewed_rounds(e), sent_categories(conn, e.id))
            for e in exercises]


@dataclass(frozen=True)
class LevelGrowth:
    """Make exercises in one level (reviews not counted)."""

    level: curriculum.Level
    makes: int
    answered: int  # with a "solved on his own?" answer
    on_own: int
    rounds: int  # reviewed rounds, all makes together

    @property
    def average_rounds(self) -> float:
        return self.rounds / self.makes


@dataclass(frozen=True)
class MistakeCount:
    category: str
    recent: int  # in the last RECENT_DAYS days
    earlier: int

    @property
    def recurring(self) -> bool:
        return self.recent >= RECURRING


@dataclass(frozen=True)
class Progress:
    growth: list[LevelGrowth]  # ladder order, levels with makes only
    mistakes: list[MistakeCount]  # most recent first
    reviews: list[HistoryRow]  # spaced reviews, newest first
    weeks: list[tuple[date, int]]  # (Monday, exercises finished), oldest first


def progress(conn: sqlite3.Connection, ladder: curriculum.Ladder,
             today: date | None = None) -> Progress:
    today = today or local_today()
    done = history(conn)

    growth = []
    for level in ladder.levels:
        ids = {s.id for s in level.skills}
        makes = [h for h in done if h.exercise.skill_id in ids and h.exercise.kind == "make"
                 and not h.exercise.is_review]
        if makes:
            growth.append(LevelGrowth(
                level, len(makes), sum(h.exercise.on_own is not None for h in makes),
                sum(h.exercise.on_own is True for h in makes), sum(h.rounds for h in makes)))

    since = today - timedelta(days=RECENT_DAYS)
    counts: dict[str, list[int]] = {}
    for sent_at, text in conn.execute(
            "SELECT sent_at, categories FROM feedback WHERE categories IS NOT NULL"):
        recent = _local_day(sent_at) > since
        for category in json.loads(text):
            if category != "own":
                counts.setdefault(category, [0, 0])[0 if recent else 1] += 1
    mistakes = sorted((MistakeCount(c, r, e) for c, (r, e) in counts.items()),
                      key=lambda m: (-m.recent, -m.earlier, m.category))

    this_monday = today - timedelta(days=today.weekday())
    mondays = [this_monday - timedelta(weeks=n) for n in range(WEEKS_SHOWN - 1, -1, -1)]
    weeks = [(monday, sum(monday <= h.done_on < monday + timedelta(weeks=1) for h in done))
             for monday in mondays]
    reviews = [h for h in done if h.exercise.is_review]
    return Progress(growth, mistakes, reviews, weeks)


# ---------- helpers ----------


def _fail(conn: sqlite3.Connection, exercise_id: int, review_id: int, error: str) -> None:
    with conn:
        conn.execute(
            "UPDATE reviews SET status = 'failed', error = ? WHERE id = ?", (error, review_id)
        )
        _move(conn, get_exercise(conn, exercise_id), Event.REVIEW_FAILED)


def _move(conn: sqlite3.Connection, exercise: Exercise, event: Event) -> None:
    """Apply a state change. Call inside a transaction."""
    status, round_ = core.next_state(exercise.status, exercise.round, event)
    conn.execute(
        "UPDATE exercises SET status = ?, round = ?, "
        "done_at = CASE WHEN ? = 'done' THEN datetime('now') ELSE done_at END WHERE id = ?",
        (status, round_, status, exercise.id),
    )


def _task(row: sqlite3.Row) -> tuple[str, str]:
    task = json.loads(row["task_json"]) if row["task_json"] else {}
    return task.get("code", ""), task.get("answer", "")


def _trace(row: sqlite3.Row) -> dict | None:
    return json.loads(row["task_json"]).get("trace") if row["task_json"] else None


def _exercise(row: sqlite3.Row) -> Exercise:
    return Exercise(
        row["id"], row["title"], row["body_md"], Status(row["status"]), row["round"],
        row["assigned_on"], row["skill_id"], row["kind"], bool(row["is_review"]), row["note"],
        *_task(row), None if row["on_own"] is None else bool(row["on_own"]), row["done_at"],
        json.loads(row["kid_answer"]) if row["kid_answer"] else None, _trace(row),
        row["project_level"], row["milestone"] or 0,
    )


def _draft(row: sqlite3.Row) -> Draft:
    return Draft(row["id"], row["title"], row["body_md"], row["note"], row["skill_id"],
                 row["kind"], bool(row["is_review"]), *_task(row), _trace(row),
                 row["project_level"], row["milestone"] or 0)

"""What the parent and the kid can do, on top of the database.

Every change of exercise status goes through core.next_state, so the rules live
in one place. Used by the web app now and the Telegram bot later.
"""

import json
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from importlib.resources import files

from coding_teacher import core, curriculum
from coding_teacher.core import Event, Status
from coding_teacher.generator import Generated
from coding_teacher.reviewer import AIFailed, Review, ReviewFailed

# (exercise text, code, round, earlier messages to the kid) -> Review
ReviewFn = Callable[[str, str, int, list[str]], Awaitable[Review]]
# (past exercise titles, recent messages to the kid, topic) -> Generated
GenerateFn = Callable[[list[str], list[str], str], Awaitable[Generated]]

# suggest_exercises with everything but the topic filled in (web and bot share it)
Suggest = Callable[[str], Awaitable[list["Draft"]]]

MAX_TOPIC = 300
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


@dataclass(frozen=True)
class Exercise:
    id: int
    title: str
    body_md: str
    status: Status
    round: int
    assigned_on: str


@dataclass(frozen=True)
class Feedback:
    round: int
    changes: list[str]  # one text per requested change, as the parent approved it
    sent_at: str
    seen: bool


@dataclass(frozen=True)
class StoredReview:
    id: int
    status: str  # pending | ready | failed
    parent_summary: str | None
    suggestions: list[dict]
    error: str | None


@dataclass(frozen=True)
class Draft:
    """An exercise the AI suggested. The parent adds it (maybe edited) or discards it."""

    id: int
    title: str
    body_md: str
    note: str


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


def get_exercise(conn: sqlite3.Connection, exercise_id: int) -> Exercise:
    row = conn.execute(
        "SELECT id, title, body_md, status, round, assigned_on FROM exercises WHERE id = ?",
        (exercise_id,),
    ).fetchone()
    if row is None:
        raise NotFound(exercise_id)
    return _exercise(row)


def list_exercises(conn: sqlite3.Connection) -> list[Exercise]:
    """Every exercise, newest first (parent view)."""
    rows = conn.execute(
        "SELECT id, title, body_md, status, round, assigned_on FROM exercises ORDER BY id DESC"
    ).fetchall()
    return [_exercise(r) for r in rows]


def kid_today(conn: sqlite3.Connection) -> list[Exercise]:
    """Unfinished exercises, plus those finished today, oldest first."""
    rows = conn.execute(
        "SELECT id, title, body_md, status, round, assigned_on FROM exercises "
        "WHERE assigned_on <= date('now', 'localtime') AND (status != 'done' "
        "OR date(done_at, 'localtime') = date('now', 'localtime')) ORDER BY id"
    ).fetchall()
    return [_exercise(r) for r in rows]


def feedback_for(conn: sqlite3.Connection, exercise_id: int) -> list[Feedback]:
    rows = conn.execute(
        "SELECT round, message_to_kid, sent_at, seen_by_kid_at FROM feedback "
        "WHERE exercise_id = ? ORDER BY id",
        (exercise_id,),
    ).fetchall()
    return [
        Feedback(r["round"], json.loads(r["message_to_kid"]), r["sent_at"], r[3] is not None)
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
        "SELECT r.id, r.status, r.parent_summary, r.s1_json, r.s2_json, r.error "
        "FROM reviews r JOIN submissions s ON s.id = r.submission_id "
        "WHERE s.exercise_id = ? ORDER BY r.id DESC LIMIT 1",
        (exercise_id,),
    ).fetchone()
    if row is None:
        return None
    suggestions = [json.loads(s) for s in (row["s1_json"], row["s2_json"]) if s]
    return StoredReview(row["id"], row["status"], row["parent_summary"], suggestions, row["error"])


def unseen_feedback_count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT count(*) FROM feedback WHERE seen_by_kid_at IS NULL").fetchone()[0]


def llm_calls_today(conn: sqlite3.Connection) -> int:
    return conn.execute(
        "SELECT count(*) FROM llm_calls WHERE day = date('now', 'localtime')"
    ).fetchone()[0]


# ---------- parent actions ----------


def create_exercise(conn: sqlite3.Connection, title: str, body: str, source: str = "pasted") -> int:
    with conn:
        cur = conn.execute(
            # The local date: kid_today compares with the family's day, not UTC's.
            "INSERT INTO exercises (title, body_md, source, assigned_on) "
            "VALUES (?, ?, ?, date('now', 'localtime'))",
            (title.strip(), body.strip(), source),
        )
    return cur.lastrowid


def send_feedback(conn: sqlite3.Connection, exercise_id: int, changes: list[str]) -> None:
    """Send the parent's message to the kid. Empty changes are dropped."""
    changes = [c.strip() for c in changes if c.strip()]
    if not changes:
        raise ValueError("Write at least one change for the kid.")
    exercise = get_exercise(conn, exercise_id)
    review = latest_review(conn, exercise_id)
    drafts = [s["draft_for_kid"].strip() for s in review.suggestions] if review else []
    if changes == drafts:
        action = "approved"
    elif any(c in drafts for c in changes):
        action = "edited"
    else:
        action = "own_text"
    with conn:
        _move(conn, exercise, Event.PARENT_SEND_FEEDBACK)
        conn.execute(
            "INSERT INTO feedback (exercise_id, review_id, round, message_to_kid, parent_action) "
            "VALUES (?, ?, ?, ?, ?)",
            (exercise_id, review.id if review else None, exercise.round, json.dumps(changes), action),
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
    conn: sqlite3.Connection, review_fn: ReviewFn, exercise_id: int, model: str, daily_cap: int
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
        for f in feedback_for(conn, exercise_id)
    ]
    try:
        review = await review_fn(exercise.body_md, submission["code"], exercise.round, earlier)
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
            "UPDATE reviews SET status = 'ready', model = ?, parent_summary = ?, "
            "s1_json = ?, s2_json = ? WHERE id = ?",
            (
                review.model,
                review.parent_summary,
                json.dumps(asdict(review.first)),
                json.dumps(asdict(review.second)),
                review_id,
            ),
        )
        _move(conn, get_exercise(conn, exercise_id), Event.REVIEW_READY)


# ---------- AI suggestions for new exercises ----------


def open_drafts(conn: sqlite3.Connection) -> list[Draft]:
    rows = conn.execute(
        "SELECT id, title, body_md, note FROM exercise_drafts WHERE status = 'open' ORDER BY id"
    ).fetchall()
    return [Draft(**r) for r in rows]


def get_open_draft(conn: sqlite3.Connection, draft_id: int) -> Draft:
    row = conn.execute(
        "SELECT id, title, body_md, note FROM exercise_drafts WHERE id = ? AND status = 'open'",
        (draft_id,),
    ).fetchone()
    if row is None:
        raise NotFound(draft_id)
    return Draft(**row)


def suggestion_inputs(conn: sqlite3.Connection) -> tuple[list[str], list[str]]:
    """What the AI sees: recent exercise titles and recent changes asked of the kid."""
    titles = [r[0] for r in conn.execute(
        "SELECT title FROM exercises ORDER BY id DESC LIMIT ?", (PAST_TITLES,))]
    messages = []
    for (texts,) in conn.execute("SELECT message_to_kid FROM feedback ORDER BY id DESC LIMIT ?",
                                 (RECENT_MESSAGES,)):
        messages.extend(json.loads(texts))
    return titles, messages[:RECENT_MESSAGES]


async def suggest_exercises(conn: sqlite3.Connection, generate_fn: GenerateFn, model: str,
                            daily_cap: int, topic: str = "") -> list[Draft]:
    """Ask the AI for two exercises and keep them as open drafts. Raises AIFailed."""
    global _suggesting
    # No await between the checks and the flag, so two requests cannot both pass.
    if _suggesting:
        raise AIFailed(BUSY_MESSAGE)
    if not core.can_call_llm(llm_calls_today(conn), daily_cap):
        raise AIFailed(SUGGEST_CAP_MESSAGE)
    titles, messages = suggestion_inputs(conn)
    with conn:  # counted before the call, like reviews
        call_id = conn.execute(
            "INSERT INTO llm_calls (kind, model) VALUES ('generate', ?)", (model,)
        ).lastrowid
    _suggesting = True
    try:
        generated = await generate_fn(titles, messages, topic.strip()[:MAX_TOPIC])
    finally:
        _suggesting = False
    with conn:
        conn.execute(
            "UPDATE llm_calls SET model = ?, input_tokens = ?, output_tokens = ? WHERE id = ?",
            (generated.model, generated.input_tokens, generated.output_tokens, call_id),
        )
        ids = [
            conn.execute(
                "INSERT INTO exercise_drafts (title, body_md, note, model) VALUES (?, ?, ?, ?)",
                (d.title.strip(), d.body.strip(), d.note.strip(), generated.model),
            ).lastrowid
            for d in (generated.first, generated.second)
        ]
    return [get_open_draft(conn, i) for i in ids]


def add_draft(conn: sqlite3.Connection, draft_id: int, title: str | None = None,
              body: str | None = None) -> int:
    """Turn an open draft into an exercise for the kid, with the parent's edits if any."""
    draft = get_open_draft(conn, draft_id)
    with conn:  # one transaction: a draft becomes exactly one exercise
        exercise_id = conn.execute(
            "INSERT INTO exercises (title, body_md, source, assigned_on) "
            "VALUES (?, ?, 'ai', date('now', 'localtime'))",
            ((title or draft.title).strip(), (body or draft.body_md).strip()),
        ).lastrowid
        conn.execute("UPDATE exercise_drafts SET status = 'added', exercise_id = ? WHERE id = ?",
                     (exercise_id, draft_id))
    return exercise_id


def discard_draft(conn: sqlite3.Connection, draft_id: int) -> Draft:
    draft = get_open_draft(conn, draft_id)
    with conn:
        conn.execute("UPDATE exercise_drafts SET status = 'discarded' WHERE id = ?", (draft_id,))
    return draft


def exercises_needing_review(conn: sqlite3.Connection) -> list[int]:
    """Exercises left in `reviewing`, e.g. after a restart."""
    return [r[0] for r in conn.execute("SELECT id FROM exercises WHERE status = 'reviewing'")]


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


def _exercise(row: sqlite3.Row) -> Exercise:
    return Exercise(
        row["id"], row["title"], row["body_md"], Status(row["status"]), row["round"],
        row["assigned_on"],
    )

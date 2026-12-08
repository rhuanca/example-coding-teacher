"""The exercise life cycle, as pure functions.

No I/O, no web, no LLM: this module only decides which moves are allowed.

    assigned --kid submits--> reviewing --review ready--> awaiting_parent
    reviewing --review fails--> review_failed --parent retries--> reviewing
    awaiting_parent --parent asks the AI again--> reviewing
    awaiting_parent --parent sends a message--> feedback_sent
    feedback_sent --kid submits, round < MAX_ROUNDS--> reviewing (next round)
    feedback_sent --kid submits, round == MAX_ROUNDS--> done (final version, no review)
    review_failed / awaiting_parent / feedback_sent --parent marks done--> done
    assigned --kid answers (Predict, Order the lines)--> done (no review, no parent step)

`round` is the number of the kid's latest submission: 0 before the first,
MAX_ROUNDS + 1 for the final, unreviewed version.
"""

from enum import StrEnum

MAX_ROUNDS = 2


class Status(StrEnum):
    ASSIGNED = "assigned"
    REVIEWING = "reviewing"
    REVIEW_FAILED = "review_failed"
    AWAITING_PARENT = "awaiting_parent"
    FEEDBACK_SENT = "feedback_sent"
    DONE = "done"


class Event(StrEnum):
    KID_SUBMIT = "kid_submit"
    KID_ANSWER = "kid_answer"  # Predict and Order the lines: checked on the server
    REVIEW_READY = "review_ready"
    REVIEW_FAILED = "review_failed"
    PARENT_RETRY = "parent_retry"
    PARENT_RE_REVIEW = "parent_re_review"
    PARENT_SEND_FEEDBACK = "parent_send_feedback"
    PARENT_MARK_DONE = "parent_mark_done"


class InvalidTransition(Exception):
    """The event is not allowed in the exercise's current status."""


# Moves that do not depend on the round number.
_SIMPLE_MOVES = {
    (Status.ASSIGNED, Event.KID_ANSWER): Status.DONE,
    (Status.REVIEWING, Event.REVIEW_READY): Status.AWAITING_PARENT,
    (Status.REVIEWING, Event.REVIEW_FAILED): Status.REVIEW_FAILED,
    (Status.REVIEW_FAILED, Event.PARENT_RETRY): Status.REVIEWING,
    (Status.REVIEW_FAILED, Event.PARENT_MARK_DONE): Status.DONE,
    (Status.AWAITING_PARENT, Event.PARENT_RE_REVIEW): Status.REVIEWING,
    (Status.AWAITING_PARENT, Event.PARENT_SEND_FEEDBACK): Status.FEEDBACK_SENT,
    (Status.AWAITING_PARENT, Event.PARENT_MARK_DONE): Status.DONE,
    (Status.FEEDBACK_SENT, Event.PARENT_MARK_DONE): Status.DONE,
}


def next_state(status: Status, round_: int, event: Event) -> tuple[Status, int]:
    """Return the (status, round) after `event`, or raise InvalidTransition.

    `round_` is the number of the latest submission (see module docstring).
    Plain strings (as stored in SQLite) are accepted; unknown values raise ValueError.
    """
    status, event = Status(status), Event(event)
    if event is Event.KID_SUBMIT:
        if status is Status.ASSIGNED:
            return Status.REVIEWING, 1
        if status is Status.FEEDBACK_SENT:
            if is_final_submission(status, round_):
                return Status.DONE, round_ + 1
            return Status.REVIEWING, round_ + 1
        raise InvalidTransition(f"kid cannot submit while {status}")

    new_status = _SIMPLE_MOVES.get((status, event))
    if new_status is None:
        raise InvalidTransition(f"{event} is not allowed while {status}")
    return new_status, round_


def is_final_submission(status: Status, round_: int) -> bool:
    """True when the kid's next submission is the last one, stored without review."""
    return Status(status) is Status.FEEDBACK_SENT and round_ >= MAX_ROUNDS


def can_call_llm(calls_today: int, daily_cap: int) -> bool:
    """True while today's LLM calls are under the daily cap."""
    return calls_today < daily_cap

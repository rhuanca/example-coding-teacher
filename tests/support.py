"""Shared test helpers: an in-memory database, a fake reviewer and a fake generator."""

import functools

from coding_teacher import db, service
from coding_teacher.generator import Generated, Idea
from coding_teacher.reviewer import AIFailed, Review, ReviewFailed, Suggestion


def memory_db():
    conn = db.connect(":memory:")
    db.init_db(conn)
    return conn


def make_review(n: int = 1) -> Review:
    return Review(
        parent_summary=f"Summary {n}",
        first=Suggestion("structure", "line 1", f"why 1 ({n})", f"Put lines 1-3 in a function ({n})."),
        second=Suggestion("naming", "line 2", f"why 2 ({n})", f"Rename x to total on line 2 ({n})."),
        model="fake-model",
        input_tokens=100,
        output_tokens=50,
    )


class FakeReviewer:
    """Async stand-in for reviewer.review_code. Records every call."""

    def __init__(self, fail_with: Exception | None = None):
        self.calls: list[tuple] = []
        self.fail_with = fail_with

    async def __call__(self, exercise, code, round_, earlier):
        self.calls.append((exercise, code, round_, earlier))
        if self.fail_with is not None:
            raise self.fail_with
        return make_review(len(self.calls))


class FakeGenerator:
    """Async stand-in for generator.generate_exercises. Records every call."""

    def __init__(self, fail_with: Exception | None = None):
        self.calls: list[tuple] = []
        self.fail_with = fail_with

    async def __call__(self, past_titles, recent_messages, topic):
        self.calls.append((past_titles, recent_messages, topic))
        if self.fail_with is not None:
            raise self.fail_with
        n = len(self.calls)
        return Generated(
            Idea(f"Count evens {n}", f"Write a function called count_even ({n}).",
                  f"Practises loops ({n})."),
            Idea(f"Longest word {n}", f"Write a function called longest ({n}).",
                  f"Practises lists ({n})."),
            "fake-sonnet", 300, 200,
        )


def make_suggest(conn, generator, daily_cap: int = 12):
    """What cli.py builds: suggest(topic) -> drafts."""
    return functools.partial(service.suggest_exercises, conn, generator, "m", daily_cap)


__all__ = ["AIFailed", "FakeGenerator", "FakeReviewer", "ReviewFailed", "make_review",
           "make_suggest", "memory_db"]

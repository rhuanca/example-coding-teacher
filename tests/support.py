"""Shared test helpers: an in-memory database, a fake reviewer and a fake generator."""

import functools

from coding_teacher import db, service
from coding_teacher.generator import Generated, Idea
from coding_teacher.reviewer import AIFailed, Review, ReviewFailed, Suggestion

LADDER = service.load_ladder()  # the shipped ladder, parsed once


def memory_db():
    conn = db.connect(":memory:")
    db.init_db(conn)
    return conn


HIGHLIGHT = {"kind": "highlight", "lines": [1]}


def make_review(n: int = 1, changes: int = 2, aid: dict | None = None) -> Review:
    """`aid`: a picture on the first change."""
    both = (
        Suggestion("structure", "line 1", f"why 1 ({n})", f"Put lines 1-3 in a function ({n}).",
                   aid),
        Suggestion("naming", "line 2", f"why 2 ({n})", f"Rename x to total on line 2 ({n})."),
    )
    return Review(
        parent_summary=f"Summary {n}",
        praise=f"Line 3 adds the numbers correctly ({n}).",
        changes=both[:changes],
        model="fake-model",
        input_tokens=100,
        output_tokens=50,
    )


class FakeReviewer:
    """Async stand-in for reviewer.review_code. Records every call."""

    def __init__(self, fail_with: Exception | None = None, changes: int = 2,
                 aid: dict | None = None):
        self.calls: list[tuple] = []
        self.fail_with = fail_with
        self.changes = changes
        self.aid = aid

    async def __call__(self, exercise, code, round_, earlier, child_level):
        self.calls.append((exercise, code, round_, earlier, child_level))
        if self.fail_with is not None:
            raise self.fail_with
        return make_review(len(self.calls), self.changes, self.aid)


class FakeGenerator:
    """Async stand-in for generator.generate_exercises. Records every call
    (`calls`: past titles, messages, topic; `targets`: what it was asked for)."""

    def __init__(self, fail_with: Exception | None = None):
        self.calls: list[tuple] = []
        self.targets: list = []
        self.fail_with = fail_with

    async def __call__(self, target, past_titles, recent_messages, topic):
        self.calls.append((past_titles, recent_messages, topic))
        self.targets.append(target)
        if self.fail_with is not None:
            raise self.fail_with
        n = len(self.calls)
        code = "" if target.kind == "make" else f"total = 0\nfor n in [1, 2]:\n    total += n  # {n}\nprint(total)"
        answer = "3" if target.kind in ("predict", "fix") else ""
        return Generated(
            Idea(f"Count evens {n}", f"Write a program that counts even numbers ({n}).",
                 f"Practises loops ({n}).", code, answer),
            Idea(f"Longest word {n}", f"Write a program that finds the longest word ({n}).",
                 f"Practises lists ({n}).", code, answer),
            "fake-sonnet", 300, 200,
        )


def make_suggest(conn, generator, daily_cap: int = 12):
    """What cli.py builds: suggest(topic, skill_id=None, kind=None) -> drafts."""
    return functools.partial(service.suggest_exercises, conn, LADDER, generator, "m", daily_cap)


__all__ = ["HIGHLIGHT", "LADDER", "AIFailed", "FakeGenerator", "FakeReviewer", "ReviewFailed", "make_review",
           "make_suggest", "memory_db"]

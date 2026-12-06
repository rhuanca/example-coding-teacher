"""Shared test helpers: an in-memory database and a fake reviewer."""

from coding_teacher import db
from coding_teacher.reviewer import Review, ReviewFailed, Suggestion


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


__all__ = ["FakeReviewer", "ReviewFailed", "make_review", "memory_db"]

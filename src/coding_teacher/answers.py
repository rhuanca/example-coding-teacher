"""Checking the kid's answers to Predict and Order-the-lines exercises, as pure functions.

No I/O and no code is run: a Predict answer is compared with the output the
exercise stores (written by the AI, checked by the parent), and an order of
lines with the program's own lines. The wording never says "wrong": it says
where the first difference is.
"""

import random
from dataclasses import dataclass

PARSONS_TRIES = 3  # after this many checks the right order is shown


def output_lines(text: str) -> list[str]:
    """Lines as they compare: no trailing spaces, no empty lines at the end."""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    return lines


@dataclass(frozen=True)
class Comparison:
    yours: list[str]
    python: list[str]
    line: int | None  # the first line that is different (1-based); None when the same
    column: int  # where that line starts to be different (0-based)
    hint: str

    @property
    def same(self) -> bool:
        return self.line is None

    @property
    def lines_same(self) -> int:
        """How many of his lines are the same as Python's line at the same place."""
        return sum(1 for mine, theirs in zip(self.yours, self.python, strict=False) if mine == theirs)

    def rows(self) -> list[tuple[int, str, str, bool]]:
        """(line number, yours, Python's, is the first difference), for a side-by-side view."""
        count = max(len(self.yours), len(self.python))
        return [(n, _at(self.yours, n), _at(self.python, n), n == self.line)
                for n in range(1, count + 1)]


def _at(lines: list[str], n: int) -> str:
    return lines[n - 1] if n <= len(lines) else ""


def compare(prediction: str, expected: str) -> Comparison:
    yours, python = output_lines(prediction), output_lines(expected)
    for n in range(1, max(len(yours), len(python)) + 1):
        mine, theirs = _at(yours, n), _at(python, n)
        if mine != theirs:
            column = next((i for i, (a, b) in enumerate(zip(mine, theirs, strict=False))
                           if a != b), min(len(mine), len(theirs)))
            return Comparison(yours, python, n, column, _hint(yours, python, n))
    return Comparison(yours, python, None, 0,
                      "Your answer is the same as what Python prints.")


def _hint(yours: list[str], python: list[str], n: int) -> str:
    if len(yours) != len(python):
        lines = f"Python prints {_count(len(python))}. You wrote {_count(len(yours))}."
        if n > min(len(yours), len(python)):
            return lines
        return f"{lines} The first difference is on line {n}."
    return f"The first difference is on line {n}."


def _count(n: int) -> str:
    return "1 line" if n == 1 else f"{n} lines"


def program_lines(code: str) -> list[str]:
    """The lines of an Order-the-lines program: every non-empty line, indentation kept."""
    return [line.rstrip() for line in code.replace("\r\n", "\n").split("\n") if line.strip()]


def shuffled_order(count: int, seed: int) -> list[int]:
    """A fixed mixed-up order of `count` lines (the same every time for one seed),
    never the right order when there are at least 2 lines."""
    order = list(range(count))
    random.Random(seed).shuffle(order)  # noqa: S311 (a puzzle, not security)
    if count > 1 and order == list(range(count)):
        order = order[1:] + order[:1]
    return order


def lines_in_place(chosen: list[int], lines: list[str]) -> int:
    """How many positions hold the right line. `chosen[k]` is the index of the line
    put at position k; two lines with the same text are both right in either place."""
    return sum(1 for k, index in enumerate(chosen)
               if k < len(lines) and 0 <= index < len(lines) and lines[index] == lines[k])

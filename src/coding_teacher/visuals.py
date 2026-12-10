"""Pictures that make a change or an exercise clearer, as pure functions.

A picture is drawn on the page from data (never by running code): marked lines
of his code, a before/after of a few lines, a table of how values change, or a
grid. The AI proposes one; these functions check it and trim it to what a page
can show calmly. Anything that does not fit becomes None: no picture is better
than a wrong one.

The task text is cut into parts too (task_parts), so the page can show its
numbered steps as a list instead of lines of text.
"""

import re
from dataclasses import dataclass, field

KINDS = ("highlight", "before_after", "trace", "grid")
LABELS = {
    "highlight": "lines marked",
    "before_after": "before and after",
    "trace": "value table",
    "grid": "grid",
}

MAX_MARKED_LINES = 10
BEFORE_AFTER_CATEGORIES = ("naming", "formatting")  # never corrected logic
MAX_BEFORE_AFTER_LINES = 6
MAX_TRACE_COLUMNS = 5
MAX_TRACE_ROWS = 12
TRACE_ROWS_SHOWN = 5  # the rest is folded
MAX_CELL = 30
MAX_GRID = 10
MAX_GRID_CELL = 6

_EMPTY = {"kind": "none", "lines": [], "before": "", "after": "", "columns": [], "rows": []}


def empty_aid() -> dict:
    """What the AI sends for "no picture" (the schema needs every field)."""
    return dict(_EMPTY)


def clean_aid(aid, category: str, code_lines: int) -> dict | None:
    """A picture for one change, checked and trimmed, or None.

    `code_lines` is the number of lines of the kid's code, for marked lines."""
    if not isinstance(aid, dict):
        return None
    kind = aid.get("kind")
    if kind == "highlight":
        lines = sorted({n for n in _list(aid.get("lines"))
                        if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= code_lines})
        return {"kind": kind, "lines": lines[:MAX_MARKED_LINES]} if lines else None
    if kind == "before_after":
        if category not in BEFORE_AFTER_CATEGORIES:
            return None
        before, after = _block(aid.get("before")), _block(aid.get("after"))
        if not before or not after or before == after:
            return None
        return {"kind": kind, "before": before, "after": after}
    if kind == "trace":
        trace = clean_trace(aid)
        return {"kind": kind, **trace} if trace else None
    if kind == "grid":
        rows = [[_cell(c, MAX_GRID_CELL) for c in _list(row)[:MAX_GRID]]
                for row in _list(aid.get("rows"))[:MAX_GRID]]
        rows = [r for r in rows if r]
        return {"kind": kind, "rows": rows} if rows else None
    return None


def clean_trace(trace) -> dict | None:
    """A table of how values change: {"columns": [...], "rows": [[...], ...]}, or None."""
    if not isinstance(trace, dict):
        return None
    columns = [_cell(c, MAX_CELL) for c in _list(trace.get("columns"))[:MAX_TRACE_COLUMNS]]
    if not columns or not all(columns):
        return None
    rows = []
    for row in _list(trace.get("rows"))[:MAX_TRACE_ROWS]:
        cells = [_cell(c, MAX_CELL) for c in _list(row)[:len(columns)]]
        if any(cells):
            rows.append(cells + [""] * (len(columns) - len(cells)))
    return {"columns": columns, "rows": rows} if rows else None


def marked_lines(pictures: list) -> list[int]:
    """The lines of his code that a message marks (its "highlight" pictures), in order."""
    return sorted({n for p in pictures if p and p.get("kind") == "highlight" for n in p["lines"]})


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _cell(value, limit: int) -> str:
    text = value if isinstance(value, str) else ("" if value is None else str(value))
    return " ".join(text.split())[:limit]


def _block(value) -> str:
    if not isinstance(value, str):
        return ""
    lines = [line.rstrip() for line in value.replace("\r\n", "\n").split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    while lines and not lines[0]:
        lines.pop(0)
    return "\n".join(lines[:MAX_BEFORE_AFTER_LINES])


# The task as a numbered list of steps. The generator writes a task as: what to make,
# then "1." steps (one action each, starting with a verb), with "Help:" lines and
# 4-space lines (code or output) under a step, then maybe "When it works..." lines.

_STEP = re.compile(r"(\d+)\.\s+(\S.*)")


@dataclass(frozen=True)
class TaskItem:
    kind: str  # "text", "code" (4-space line: code or output) or "help"
    text: str


@dataclass
class TaskStep:
    number: int
    text: str
    items: list[TaskItem] = field(default_factory=list)


@dataclass
class TaskParts:
    intro: list[TaskItem]
    steps: list[TaskStep]
    after: list[TaskItem]

    @property
    def help_lines(self) -> list[str]:
        """The Help lines, in order (a worksheet shows them in its margin)."""
        items = self.intro + [i for s in self.steps for i in s.items] + self.after
        return [i.text for i in items if i.kind == "help"]


def task_parts(body: str) -> TaskParts | None:
    """The task cut into intro, numbered steps and what comes after them,
    or None when it has no numbered steps (the page then shows it line by line)."""
    lines = body.replace("\r\n", "\n").split("\n")
    numbered = [i for i, line in enumerate(lines) if _STEP.fullmatch(line.rstrip())]
    if not numbered:
        return None
    parts = TaskParts([], [], [])
    for i, line in enumerate(lines):
        line = line.rstrip()
        if not line.strip():
            continue
        step = _STEP.fullmatch(line)
        if step:
            parts.steps.append(TaskStep(int(step[1]), step[2]))
            continue
        item = _task_item(line)
        if not parts.steps:
            _add(parts.intro, item)
        elif parts.after or (i > numbered[-1] and item.kind == "text"):
            _add(parts.after, item)  # after the last step: "When it works..." and its output
        else:
            _add(parts.steps[-1].items, item)
    return parts


def _add(items: list[TaskItem], item: TaskItem) -> None:
    """Code lines one after another are one block of code."""
    if item.kind == "code" and items and items[-1].kind == "code":
        items[-1] = TaskItem("code", items[-1].text + "\n" + item.text)
    else:
        items.append(item)


def _task_item(line: str) -> TaskItem:
    if line.strip().startswith("Help:"):
        return TaskItem("help", line.strip()[len("Help:"):].strip())
    if line.startswith("    "):
        return TaskItem("code", line[4:])
    return TaskItem("text", line)

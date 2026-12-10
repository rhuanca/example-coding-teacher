"""Pictures that make a change or an exercise clearer, as pure functions.

A picture is drawn on the page from data (never by running code): marked lines
of his code, a before/after of a few lines, a table of how values change, or a
grid. The AI proposes one; these functions check it and trim it to what a page
can show calmly. Anything that does not fit becomes None: no picture is better
than a wrong one.

The task text is cut into parts too (task_parts), so the page can show its
numbered steps as cards instead of lines of text, and the first value of each
variable of a program is read without running it (variable_boxes).
"""

import ast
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


# The task as numbered step cards. The generator writes a task as: what to make,
# then "1." steps (one action each, starting with a verb), with "Help:" lines and
# 4-space lines (code or output) under a step, then maybe "When it works..." lines.

_STEP = re.compile(r"(\d+)\.\s+(\S.*)")
VERB_ICONS = {
    "read": "eye", "look": "eye",
    "write": "pencil", "make": "pencil", "add": "pencil", "type": "pencil",
    "run": "play", "press": "play",
    "compare": "compare", "check": "compare",
    "change": "wrench", "fix": "wrench", "remove": "wrench", "move": "wrench",
    "send": "envelope",
}


@dataclass(frozen=True)
class TaskItem:
    kind: str  # "text", "code" (4-space line: code or output) or "help"
    text: str


@dataclass
class TaskStep:
    number: int
    text: str
    icon: str | None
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
            parts.steps.append(TaskStep(int(step[1]), step[2], step_icon(step[2])))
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


def step_icon(text: str) -> str | None:
    """The icon of a step's first verb; "Under Step 2: make ..." looks after the colon."""
    if text.lower().startswith("under ") and ":" in text:
        text = text.split(":", 1)[1]
    words = re.findall(r"[A-Za-z]+", text)
    return VERB_ICONS.get(words[0].lower()) if words else None


def _task_item(line: str) -> TaskItem:
    if line.strip().startswith("Help:"):
        return TaskItem("help", line.strip()[len("Help:"):].strip())
    if line.startswith("    "):
        return TaskItem("code", line[4:])
    return TaskItem("text", line)


# Variables as labelled boxes: the value each name gets first, read from the
# program's text with ast. Nothing is run.

MAX_BOXES = 8
MAX_BOX_VALUE = 20
_PLAIN = (int, float, str, bool)


def variable_boxes(code: str) -> list[tuple[str, str]]:
    """(name, value as Python writes it) for each top-level `name = <plain value>`,
    in order, with the first value of each name. A name whose first value is not a
    plain value (input(), a sum, an f-string) gets no box: its start is not known
    without running the program. Broken code gives no boxes."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return []
    boxes, seen = [], set()
    for node in tree.body:
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)):
            continue
        name = node.targets[0].id
        if name in seen:
            continue
        seen.add(name)
        text = _value_text(node.value)
        if text is not None and len(text) <= MAX_BOX_VALUE:
            boxes.append((name, text))
    return boxes[:MAX_BOXES]


def _value_text(node: ast.expr) -> str | None:
    try:
        value = ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return None
    if isinstance(value, _PLAIN):
        return _plain_text(value)
    if isinstance(value, (list, tuple)) and all(isinstance(v, _PLAIN) for v in value):
        inner = ", ".join(_plain_text(v) for v in value)
        if isinstance(value, list):
            return f"[{inner}]"
        return f"({inner},)" if len(value) == 1 else f"({inner})"
    return None


def _plain_text(value) -> str:
    """As he writes it: strings in double quotes when they have none inside."""
    if isinstance(value, str) and '"' not in value and "\\" not in value and value.isprintable():
        return f'"{value}"'
    return repr(value)

"""Pictures that make a change or an exercise clearer, as pure functions.

A picture is drawn on the page from data (never by running code): marked lines
of his code, a before/after of a few lines, a table of how values change, or a
grid. The AI proposes one; these functions check it and trim it to what a page
can show calmly. Anything that does not fit becomes None: no picture is better
than a wrong one.
"""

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

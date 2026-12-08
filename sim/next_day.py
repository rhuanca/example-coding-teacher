"""Move the test run to the next day: every stored date and time in sim/sim.db
goes one day back, so "today" in the app is the next day. Nothing in the app
changes. Also counts the day in sim/day.txt.

    uv run python sim/next_day.py
"""

import contextlib
import sqlite3
from pathlib import Path

HERE = Path(__file__).resolve().parent
D = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"
SHAPES = (("date", D), ("datetime", D + " [0-9][0-9]:[0-9][0-9]:[0-9][0-9]"))


def main() -> None:
    moved = 0
    with contextlib.closing(sqlite3.connect(HERE / "sim.db")) as conn, conn:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        for table in tables:
            for column in [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]:
                for fn, pattern in SHAPES:
                    # One statement per column: every value moves exactly once.
                    moved += conn.execute(
                        f"UPDATE {table} SET {column} = {fn}({column}, '-1 day') "  # noqa: S608
                        f"WHERE typeof({column}) = 'text' AND {column} GLOB ?",
                        (pattern,)).rowcount
    day_file = HERE / "day.txt"
    day = int(day_file.read_text()) + 1 if day_file.exists() else 2
    day_file.write_text(f"{day}\n")
    print(f"Day {day}: moved {moved} stored dates one day back.")


if __name__ == "__main__":
    main()

"""SQLite access through the stdlib sqlite3 module."""

import contextlib
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from importlib.resources import files
from pathlib import Path

# One file per schema version, applied in order. Each sets PRAGMA user_version.
SCHEMA_FILES = ["schema.sql", "schema_2.sql", "schema_3.sql", "schema_4.sql", "schema_5.sql",
                "schema_6.sql", "schema_7.sql", "schema_8.sql"]
SCHEMA_VERSION = len(SCHEMA_FILES)


@dataclass(frozen=True)
class User:
    id: int
    username: str
    role: str
    password_hash: str


def connect(path: str) -> sqlite3.Connection:
    # One connection is shared by the app; all use happens on the event loop thread
    # (tests drive it from a helper thread), so the same-thread check is off.
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if path != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create the tables, or bring an older database up to date. Safe to repeat."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise RuntimeError(f"unknown schema version {version}")
    for name in SCHEMA_FILES[version:]:
        # Each file runs in its own transaction and sets user_version itself.
        conn.executescript(files("coding_teacher").joinpath(name).read_text())


def add_user(conn: sqlite3.Connection, username: str, role: str, password_hash: str) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO users (username, role, password_hash) VALUES (?, ?, ?)",
            (username, role, password_hash),
        )
    return cur.lastrowid


def set_password(conn: sqlite3.Connection, username: str, password_hash: str) -> bool:
    """False if there is no such user."""
    with conn:
        cur = conn.execute(
            "UPDATE users SET password_hash = ? WHERE username = ?", (password_hash, username)
        )
    return cur.rowcount == 1


def get_user(conn: sqlite3.Connection, username: str) -> User | None:
    row = conn.execute(
        "SELECT id, username, role, password_hash FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    return User(**row) if row else None


def backup(conn: sqlite3.Connection, folder: Path, keep: int) -> Path:
    """Copy the database to folder/teacher-YYYY-MM-DD.db (local date) and keep
    only the newest `keep` copies. Safe while the app is running: SQLite's
    online backup copies a consistent snapshot."""
    if keep < 1:
        raise ValueError("keep must be at least 1")
    day = datetime.now().astimezone().date().isoformat()
    target = copy_to(conn, folder / f"teacher-{day}.db")
    for old in sorted(folder.glob("teacher-????-??-??.db"))[:-keep]:  # date order
        old.unlink()
    return target


def copy_to(conn: sqlite3.Connection, target: Path) -> Path:
    """Copy the database to `target` (its folder is made if needed)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".db.partial")
    with contextlib.closing(sqlite3.connect(partial)) as copy:
        conn.backup(copy)
    os.replace(partial, target)  # a half-written copy never has the final name
    return target


# What the kid did and what was said about it: `teacher reset` empties these.
# Children before parents, for the foreign keys.
PROGRESS_TABLES = ["llm_calls", "feedback", "reviews", "submissions",
                   "exercise_drafts", "exercises", "skill_marks", "project_marks"]
# Who can log in and the parent's settings: a reset keeps these.
KEPT_TABLES = ["users", "settings"]


def progress_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """Rows per progress table."""
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in PROGRESS_TABLES}


def reset_progress(conn: sqlite3.Connection) -> dict[str, int]:
    """Delete all progress in one transaction; keep users and settings.
    Returns the rows deleted per table."""
    with conn:
        return {t: conn.execute(f"DELETE FROM {t}").rowcount
                for t in PROGRESS_TABLES}

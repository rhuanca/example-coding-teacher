"""SQLite access through the stdlib sqlite3 module."""

import sqlite3
from dataclasses import dataclass
from importlib.resources import files

SCHEMA_VERSION = 1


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
    """Create the tables on an empty database. Does nothing if they exist."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == SCHEMA_VERSION:
        return
    if version != 0:
        raise RuntimeError(f"unknown schema version {version}")
    # schema.sql runs in its own transaction and sets user_version itself.
    conn.executescript(files("coding_teacher").joinpath("schema.sql").read_text())


def add_user(conn: sqlite3.Connection, username: str, role: str, password_hash: str) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO users (username, role, password_hash) VALUES (?, ?, ?)",
            (username, role, password_hash),
        )
    return cur.lastrowid


def get_user(conn: sqlite3.Connection, username: str) -> User | None:
    row = conn.execute(
        "SELECT id, username, role, password_hash FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    return User(**row) if row else None

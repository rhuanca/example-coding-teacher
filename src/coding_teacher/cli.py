"""Command line: `teacher init-db`, `teacher add-user` and `teacher serve`.

There is no signup page; users exist only if they are added here.
"""

import argparse
import contextlib
import getpass
import os
import sqlite3
import sys

from coding_teacher import db
from coding_teacher.passwords import hash_password

MIN_PASSWORD_LENGTH = 8


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="teacher")
    parser.add_argument(
        "--db", default=os.environ.get("TEACHER_DB", "teacher.db"), help="SQLite file (env TEACHER_DB)"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db", help="create the database tables")
    add = sub.add_parser("add-user", help="add the parent or the kid")
    add.add_argument("username")
    add.add_argument("--role", choices=["parent", "kid"], required=True)
    serve = sub.add_parser("serve", help="run the web app")
    serve.add_argument("--host", default="127.0.0.1", help="default: only this machine")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    if args.command == "serve":
        return _serve(args)

    if args.command == "add-user":
        if not os.path.exists(args.db):
            print(f"No database at {args.db}. Run `teacher init-db` first.", file=sys.stderr)
            return 1
        args.username = args.username.strip()
        if not args.username:
            print("Username cannot be empty.", file=sys.stderr)
            return 1

    with contextlib.closing(db.connect(args.db)) as conn:
        return _run(args, conn)


def _run(args: argparse.Namespace, conn: sqlite3.Connection) -> int:
    db.init_db(conn)
    if args.command == "init-db":
        print(f"Database ready: {args.db}")
        return 0

    password = getpass.getpass("Password: ")
    if len(password) < MIN_PASSWORD_LENGTH:
        print(f"Password must have at least {MIN_PASSWORD_LENGTH} characters.", file=sys.stderr)
        return 1
    if password != getpass.getpass("Repeat password: "):
        print("Passwords do not match.", file=sys.stderr)
        return 1
    try:
        db.add_user(conn, args.username, args.role, hash_password(password))
    except sqlite3.IntegrityError:
        print(f"User {args.username!r} already exists.", file=sys.stderr)
        return 1
    print(f"Added {args.role} {args.username!r}.")
    return 0


def _serve(args: argparse.Namespace) -> int:
    """Run the app in one process (one worker: reviews run as tasks in it)."""
    import dataclasses

    import uvicorn

    from coding_teacher.config import Config, ConfigError
    from coding_teacher.reviewer import make_review_fn
    from coding_teacher.web.app import create_app

    if not os.path.exists(args.db):
        print(f"No database at {args.db}. Run `teacher init-db` first.", file=sys.stderr)
        return 1
    try:
        config = dataclasses.replace(Config.from_env(), db_path=args.db)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 1
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY must be set: reviews need it.", file=sys.stderr)
        return 1
    conn = db.connect(config.db_path)
    db.init_db(conn)
    review_fn = make_review_fn(config.review_model)
    app = create_app(config, conn, review_fn)
    uvicorn.run(app, host=args.host, port=args.port, proxy_headers=True)
    conn.close()
    return 0

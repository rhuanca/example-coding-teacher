"""Command line: `teacher init-db`, `add-user`, `set-password`, `serve`,
`backup`, `reset`, `check-curriculum`, `mark-known` and `telegram-chat-id`.

There is no signup page; users exist only if they are added here.
"""

import argparse
import contextlib
import functools
import getpass
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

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
    setpw = sub.add_parser("set-password", help="change a user's password")
    setpw.add_argument("username")
    serve = sub.add_parser("serve", help="run the web app")
    serve.add_argument("--host", default="127.0.0.1", help="default: only this machine")
    serve.add_argument("--port", type=int, default=8000)
    sub.add_parser("telegram-chat-id", help="show the chat id of who wrote to the bot")
    backup = sub.add_parser("backup", help="copy the database into a folder, keep the newest")
    backup.add_argument("--dir", required=True, type=Path, help="folder for the copies")
    backup.add_argument("--keep", type=int, default=14, help="copies to keep (default 14)")
    sub.add_parser("check-curriculum", help="check curriculum.toml and show the levels")
    sub.add_parser("fetch-vendor", help="download Pyodide for the kid's Run button (once)")
    mark = sub.add_parser("mark-known", help="mark levels or skills he already knows")
    mark.add_argument("ids", nargs="+", help="level ids (L1) or skill ids (elif)")
    mark.add_argument("--undo", action="store_true", help="remove the mark instead")
    reset = sub.add_parser("reset", help="delete all exercises and progress; keep users and settings")
    reset.add_argument("--backup-dir", required=True, type=Path,
                       help="folder for a copy of the database, made first")
    reset.add_argument("--yes", action="store_true", help="really delete (without it: only show)")
    args = parser.parse_args(argv)

    if args.command == "check-curriculum":
        return _check_curriculum()
    if args.command == "fetch-vendor":
        return _fetch_vendor()
    if args.command == "serve":
        return _serve(args)
    if args.command == "telegram-chat-id":
        return _telegram_chat_id()

    if (args.command in ("add-user", "set-password", "backup", "mark-known", "reset")
            and not os.path.exists(args.db)):
        print(f"No database at {args.db}. Run `teacher init-db` first.", file=sys.stderr)
        return 1
    if args.command in ("add-user", "set-password"):
        args.username = args.username.strip()
        if not args.username:
            print("Username cannot be empty.", file=sys.stderr)
            return 1

    with contextlib.closing(db.connect(args.db)) as conn:
        return _run(args, conn)


def _fetch_vendor() -> int:
    from coding_teacher import vendor

    try:
        fetched = vendor.fetch_pyodide()
    except (vendor.VendorError, OSError) as e:
        print(f"Could not fetch Pyodide: {e}", file=sys.stderr)
        return 1
    print(f"Pyodide {vendor.PYODIDE_VERSION} "
          f"{'downloaded and checked' if fetched else 'is already there'}: {vendor.PYODIDE_DIR}")
    return 0


def _run(args: argparse.Namespace, conn: sqlite3.Connection) -> int:
    if args.command == "backup":  # an exact copy: before any schema upgrade
        try:
            print(f"Backup: {db.backup(conn, args.dir, args.keep)}")
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
        return 0
    db.init_db(conn)
    if args.command == "init-db":
        print(f"Database ready: {args.db}")
        return 0
    if args.command == "mark-known":
        return _mark_known(conn, args.ids, args.undo)
    if args.command == "reset":
        return _reset(conn, args.backup_dir, args.yes)

    if args.command == "set-password":
        if db.get_user(conn, args.username) is None:
            print(f"No user {args.username!r}.", file=sys.stderr)
            return 1
        password = _ask_password()
        if password is None:
            return 1
        db.set_password(conn, args.username, hash_password(password))
        print(f"Password changed for {args.username!r}.")
        return 0

    password = _ask_password()
    if password is None:
        return 1
    try:
        db.add_user(conn, args.username, args.role, hash_password(password))
    except sqlite3.IntegrityError:
        print(f"User {args.username!r} already exists.", file=sys.stderr)
        return 1
    print(f"Added {args.role} {args.username!r}.")
    return 0


def _ask_password() -> str | None:
    """Ask twice. None (and the reason on stderr) if it is too short or differs."""
    password = getpass.getpass("Password: ")
    if len(password) < MIN_PASSWORD_LENGTH:
        print(f"Password must have at least {MIN_PASSWORD_LENGTH} characters.", file=sys.stderr)
        return None
    if password != getpass.getpass("Repeat password: "):
        print("Passwords do not match.", file=sys.stderr)
        return None
    return password


def _mark_known(conn: sqlite3.Connection, ids: list[str], undo: bool) -> int:
    from coding_teacher import curriculum, service

    try:
        ladder = service.load_ladder()
    except curriculum.LadderError as e:
        print(f"curriculum.toml: {e}", file=sys.stderr)
        return 1
    skill_ids = []
    for given in ids:
        level = ladder.level(given)
        if level is not None:
            skill_ids += [s.id for s in level.skills]
        elif ladder.skill(given) is not None:
            skill_ids.append(given)
        else:
            print(f"{given!r} is not a level or skill id. See `teacher check-curriculum`.",
                  file=sys.stderr)
            return 1
    service.mark_skills(conn, ladder, skill_ids, None if undo else "known")
    titles = ", ".join(ladder.skill(i).title for i in skill_ids)
    print(f"{'No longer marked' if undo else 'Marked known'}: {titles}.")
    return 0


def _reset(conn: sqlite3.Connection, backup_dir: Path, yes: bool) -> int:
    """Start the kid's progress again. Users and settings stay.

    Without `yes` it only shows what would go. With it, a copy of the
    database is made first, under its own name (the nightly backups'
    pruning never removes it). Stop the app first: it keeps some state in
    memory."""
    counts = ", ".join(f"{t} {n}" for t, n in db.progress_counts(conn).items())
    if not yes:
        print(f"Would delete: {counts}.\nUsers and settings stay. "
              "Stop the app, then run again with --yes.")
        return 1
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d-%H%M%S")
    copy = db.copy_to(conn, backup_dir / f"teacher-before-reset-{stamp}.db")
    print(f"Backup: {copy}")
    db.reset_progress(conn)
    print(f"Deleted: {counts}.\nUsers and settings kept. Start the app again.")
    return 0


def _check_curriculum() -> int:
    from coding_teacher import curriculum, service

    try:
        ladder = service.load_ladder()
    except curriculum.LadderError as e:
        print(f"curriculum.toml: {e}", file=sys.stderr)
        return 1
    for level in ladder.levels:
        print(f"{level.id} {level.title}: {', '.join(s.title for s in level.skills)}")
        for n, text in enumerate(curriculum.milestones(level.capstone), 1):
            print(f"    Project milestone {n}: {text}")
    print(f"OK: {len(ladder.levels)} levels, {len(ladder.skills)} skills"
          f"{f', theme {ladder.theme!r}' if ladder.theme else ', no theme'}.")
    return 0


def _serve(args: argparse.Namespace) -> int:
    """Run the app in one process (one worker: reviews run as tasks in it)."""
    import dataclasses

    import uvicorn

    from coding_teacher import curriculum, service
    from coding_teacher.bot import ParentBot
    from coding_teacher.config import Config, ConfigError
    from coding_teacher.generator import make_generate_fn
    from coding_teacher.reviewer import make_review_fn
    from coding_teacher.runner import ReviewRunner
    from coding_teacher.web.app import create_app

    if not os.path.exists(args.db):
        print(f"No database at {args.db}. Run `teacher init-db` first.", file=sys.stderr)
        return 1
    try:
        config = dataclasses.replace(Config.from_env(), db_path=args.db)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 1
    try:
        ladder = service.load_ladder()
    except curriculum.LadderError as e:
        print(f"curriculum.toml: {e} (check with `teacher check-curriculum`)", file=sys.stderr)
        return 1
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY must be set: reviews need it.", file=sys.stderr)
        return 1
    conn = db.connect(config.db_path)
    db.init_db(conn)
    runner = ReviewRunner(conn, make_review_fn(config.review_model), config.review_model,
                          config.daily_llm_cap, ladder)
    suggest = functools.partial(service.suggest_exercises, conn, ladder,
                                make_generate_fn(config.generate_model), config.generate_model,
                                config.daily_llm_cap)
    bot = None
    if config.telegram_token:
        bot = ParentBot.create(config, conn, runner, suggest)
        runner.on_change = bot.exercise_changed
        runner.on_note = bot.note
        print("Telegram bot: configured (the log says if it could not start)")
    else:
        print("Telegram bot: off (TELEGRAM_BOT_TOKEN not set)")
    if config.access_team_domain:
        print(f"Cloudflare Access check: on ({config.access_team_domain})")
    elif config.public_url:
        print("WARNING: TEACHER_PUBLIC_URL is set but the Cloudflare Access check is off. "
              "Set TEACHER_ACCESS_TEAM_DOMAIN and TEACHER_ACCESS_AUD.", file=sys.stderr)
    else:
        print("Cloudflare Access check: off (local use)")
    app = create_app(config, conn, runner, suggest, ladder,
                     bot=bot.running() if bot else None)
    uvicorn.run(app, host=args.host, port=args.port, proxy_headers=True)
    conn.close()
    return 0


def _telegram_chat_id() -> int:
    """Print the chats that wrote to the bot, to find TELEGRAM_PARENT_CHAT_ID.

    Send the bot any message first. Run this while `teacher serve` is stopped:
    Telegram gives the messages to only one reader.
    """
    import asyncio

    from coding_teacher.bot import recent_chats

    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        print("TELEGRAM_BOT_TOKEN must be set.", file=sys.stderr)
        return 1
    chats = asyncio.run(recent_chats(token))
    if not chats:
        print("No messages yet. Send the bot a message in Telegram, then run this again.")
        return 0
    for chat_id, name in chats:
        print(f"{chat_id}  {name}")
    print("Put your chat id in TELEGRAM_PARENT_CHAT_ID.")
    return 0

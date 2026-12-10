import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock

from coding_teacher import cli, db
from coding_teacher.passwords import verify_password


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "t.db")

    def tearDown(self):
        self.tmp.cleanup()

    def user(self, username):
        with contextlib.closing(db.connect(self.path)) as conn:
            return db.get_user(conn, username)

    def run_cli(self, *args, passwords=()):
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch("getpass.getpass", side_effect=list(passwords)),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = cli.main(["--db", self.path, *args])
        return code, out.getvalue(), err.getvalue()

    def test_init_db(self):
        code, out, _ = self.run_cli("init-db")
        self.assertEqual(code, 0)
        self.assertIn("Database ready", out)

    def test_add_user_needs_existing_database(self):
        code, _, err = self.run_cli("add-user", "kid", "--role", "kid")
        self.assertEqual(code, 1)
        self.assertIn("init-db", err)
        self.assertFalse(os.path.exists(self.path))

    def test_blank_username_rejected(self):
        self.run_cli("init-db")
        code, _, err = self.run_cli("add-user", "  ", "--role", "kid")
        self.assertEqual(code, 1)
        self.assertIn("empty", err)

    def test_add_user_stores_hashed_password(self):
        self.run_cli("init-db")
        code, _, _ = self.run_cli(
            "add-user", "kid", "--role", "kid", passwords=["dummy-pass", "dummy-pass"]
        )
        self.assertEqual(code, 0)
        user = self.user("kid")
        self.assertEqual(user.role, "kid")
        self.assertTrue(verify_password("dummy-pass", user.password_hash))

    def test_mismatched_passwords_add_nothing(self):
        self.run_cli("init-db")
        code, _, err = self.run_cli(
            "add-user", "kid", "--role", "kid", passwords=["dummy-pass", "other-pass"]
        )
        self.assertEqual(code, 1)
        self.assertIn("do not match", err)
        self.assertIsNone(self.user("kid"))

    def test_short_password_rejected(self):
        self.run_cli("init-db")
        code, _, err = self.run_cli("add-user", "kid", "--role", "kid", passwords=["short"])
        self.assertEqual(code, 1)
        self.assertIn("at least", err)

    def test_duplicate_user_reported(self):
        self.run_cli("init-db")
        self.run_cli("add-user", "dad", "--role", "parent", passwords=["dummy-pass"] * 2)
        code, _, err = self.run_cli(
            "add-user", "dad", "--role", "parent", passwords=["dummy-pass"] * 2
        )
        self.assertEqual(code, 1)
        self.assertIn("already exists", err)


class SetPasswordCliTest(unittest.TestCase):
    tearDown, user, run_cli = CliTest.tearDown, CliTest.user, CliTest.run_cli

    def setUp(self):
        CliTest.setUp(self)
        self.run_cli("init-db")
        self.run_cli("add-user", "kid", "--role", "kid", passwords=["dummy-old1"] * 2)
        self.run_cli("add-user", "dad", "--role", "parent", passwords=["dummy-dad1"] * 2)

    def test_changes_only_that_user(self):
        code, out, _ = self.run_cli("set-password", " kid ", passwords=["dummy-new1"] * 2)
        self.assertEqual(code, 0)
        self.assertIn("changed", out)
        self.assertTrue(verify_password("dummy-new1", self.user("kid").password_hash))
        self.assertFalse(verify_password("dummy-old1", self.user("kid").password_hash))
        self.assertTrue(verify_password("dummy-dad1", self.user("dad").password_hash))

    def test_unknown_user_asks_nothing(self):
        code, _, err = self.run_cli("set-password", "nobody")  # no passwords queued
        self.assertEqual(code, 1)
        self.assertIn("No user", err)

    def test_mismatch_keeps_the_old_password(self):
        code, _, err = self.run_cli("set-password", "kid", passwords=["dummy-new1", "dummy-new2"])
        self.assertEqual(code, 1)
        self.assertIn("do not match", err)
        self.assertTrue(verify_password("dummy-old1", self.user("kid").password_hash))

    def test_short_password_keeps_the_old_one(self):
        code, _, err = self.run_cli("set-password", "kid", passwords=["short"])
        self.assertEqual(code, 1)
        self.assertIn("at least", err)
        self.assertTrue(verify_password("dummy-old1", self.user("kid").password_hash))

    def test_needs_existing_database(self):
        os.remove(self.path)
        code, _, err = self.run_cli("set-password", "kid")
        self.assertEqual(code, 1)
        self.assertIn("init-db", err)



class CheckCurriculumCliTest(unittest.TestCase):
    def run_cli(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["check-curriculum"])
        return code, out.getvalue(), err.getvalue()

    def test_shipped_ladder_is_ok(self):
        code, out, _ = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("L2 Decisions:", out)
        self.assertIn("OK: 10 levels", out)

    def test_a_bad_ladder_is_reported(self):
        from coding_teacher import curriculum, service

        bad = curriculum.LadderError("level L2: max_lines must be a whole number above 0")
        with mock.patch.object(service, "load_ladder", side_effect=bad):
            code, out, err = self.run_cli()
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("curriculum.toml: level L2: max_lines", err)


class BackupCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "t.db")
        self.folder = os.path.join(self.tmp.name, "backups")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--db", self.path, *args])
        return code, out.getvalue(), err.getvalue()

    def test_needs_an_existing_database(self):
        code, _, err = self.run_cli("backup", "--dir", self.folder)
        self.assertEqual(code, 1)
        self.assertIn("init-db", err)

    def test_copies_without_upgrading_the_schema(self):
        from importlib.resources import files

        with contextlib.closing(db.connect(self.path)) as conn:  # an old (v1) database
            conn.executescript(files("coding_teacher").joinpath("schema.sql").read_text())
        code, out, _ = self.run_cli("backup", "--dir", self.folder)
        self.assertEqual(code, 0)
        copy = out.split("Backup: ")[1].strip()
        for path in (self.path, copy):
            with contextlib.closing(db.connect(path)) as conn:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 1, path)

    def test_bad_keep(self):
        self.run_cli("init-db")
        code, _, err = self.run_cli("backup", "--dir", self.folder, "--keep", "0")
        self.assertEqual(code, 1)
        self.assertIn("keep", err)


class MarkKnownCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "t.db")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--db", self.path, *args])
        return code, out.getvalue(), err.getvalue()

    def marks(self):
        from coding_teacher import service

        with contextlib.closing(db.connect(self.path)) as conn:
            return service.skill_marks(conn)[0]

    def test_a_level_and_a_skill(self):
        self.run_cli("init-db")
        code, out, _ = self.run_cli("mark-known", "L1", "elif")
        self.assertEqual(code, 0)
        self.assertIn("Marked known: print and input, variables,", out)
        self.assertEqual(self.marks(), {"print_input", "variables", "for_range", "if_else",
                                        "simple_and", "basic_lists", "elif"})

    def test_undo(self):
        self.run_cli("init-db")
        self.run_cli("mark-known", "L1")
        code, out, _ = self.run_cli("mark-known", "--undo", "variables")
        self.assertEqual(code, 0)
        self.assertIn("No longer marked: variables.", out)
        self.assertNotIn("variables", self.marks())

    def test_an_unknown_id_marks_nothing(self):
        self.run_cli("init-db")
        code, _, err = self.run_cli("mark-known", "L1", "nine")
        self.assertEqual(code, 1)
        self.assertIn("'nine' is not a level or skill id", err)
        self.assertEqual(self.marks(), set())

    def test_needs_an_existing_database(self):
        code, _, err = self.run_cli("mark-known", "L1")
        self.assertEqual(code, 1)
        self.assertIn("init-db", err)


class ResetCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "t.db")
        self.folder = os.path.join(self.tmp.name, "backups")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--db", self.path, *args])
        return code, out.getvalue(), err.getvalue()

    def fill(self):
        """Two users, a setting, and some progress."""
        self.run_cli("init-db")
        with contextlib.closing(db.connect(self.path)) as conn:
            db.add_user(conn, "dad", "parent", "dummy-hash")
            db.add_user(conn, "kid", "kid", "dummy-hash")
            with conn:
                conn.execute("INSERT INTO settings (key, value) VALUES ('words', 'off')")
                conn.execute("INSERT INTO exercises (id, title, body_md, source) "
                             "VALUES (1, 'Hello', 'Say hello.', 'pasted')")
                conn.execute("INSERT INTO submissions (exercise_id, round, code) "
                             "VALUES (1, 1, 'print(1)')")
                conn.execute("INSERT INTO skill_marks (skill_id, mark) VALUES ('elif', 'known')")
                conn.execute("INSERT INTO project_marks (level_id) VALUES ('L1')")

    def rows(self, path=None):
        with contextlib.closing(db.connect(path or self.path)) as conn:
            return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                    for t in db.PROGRESS_TABLES + db.KEPT_TABLES}

    def test_needs_an_existing_database(self):
        code, _, err = self.run_cli("reset", "--backup-dir", self.folder, "--yes")
        self.assertEqual(code, 1)
        self.assertIn("init-db", err)

    def test_without_yes_it_only_shows_what_would_go(self):
        self.fill()
        before = self.rows()
        code, out, _ = self.run_cli("reset", "--backup-dir", self.folder)
        self.assertEqual(code, 1)
        self.assertIn("exercises 1", out)
        self.assertEqual(self.rows(), before)
        self.assertFalse(os.path.exists(self.folder))

    def test_deletes_the_progress_keeps_users_and_settings_after_a_copy(self):
        self.fill()
        before = self.rows()
        code, out, _ = self.run_cli("reset", "--backup-dir", self.folder, "--yes")
        self.assertEqual(code, 0)
        after = self.rows()
        self.assertEqual({t: after[t] for t in db.PROGRESS_TABLES},
                         dict.fromkeys(db.PROGRESS_TABLES, 0))
        self.assertEqual(after["users"], 2)
        self.assertEqual(after["settings"], 1)
        copy = out.split("Backup: ")[1].splitlines()[0]
        self.assertIn("teacher-before-reset-", copy)
        self.assertEqual(self.rows(copy), before)

    def test_every_table_is_either_progress_or_kept(self):
        """A new table must be sorted into one list, or a reset would skip it."""
        self.run_cli("init-db")
        with contextlib.closing(db.connect(self.path)) as conn:
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%'")}
        self.assertEqual(tables, set(db.PROGRESS_TABLES) | set(db.KEPT_TABLES))


class ServeCliTest(unittest.TestCase):
    """`teacher serve` wires the app; uvicorn itself is not started."""

    def test_the_app_gets_the_ladder(self):
        from coding_teacher import curriculum
        from coding_teacher.web import app as web_app

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "t.db")
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["--db", path, "init-db"])
        env = {"TEACHER_SESSION_SECRET": "s" * 40, "ANTHROPIC_API_KEY": "dummy-key-for-tests"}
        with (mock.patch.dict(os.environ, env, clear=True),
              mock.patch("uvicorn.run") as run,
              mock.patch.object(web_app, "create_app", wraps=web_app.create_app) as create,
              contextlib.redirect_stdout(io.StringIO())):
            code = cli.main(["--db", path, "serve"])
        self.assertEqual(code, 0)
        self.assertIsInstance(create.call_args.args[4], curriculum.Ladder)
        self.assertIsNone(create.call_args.kwargs["bot"])
        run.assert_called_once()


if __name__ == "__main__":
    unittest.main()

import contextlib
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from coding_teacher import db


class InitDbTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)

    def test_creates_all_tables(self):
        db.init_db(self.conn)
        names = {
            r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        self.assertEqual(
            names, {"users", "exercises", "submissions", "reviews", "feedback", "llm_calls",
                    "exercise_drafts", "skill_marks", "project_marks", "settings"}
        )

    def test_upgrades_a_version_1_database_and_keeps_its_data(self):
        from importlib.resources import files

        self.conn.executescript(files("coding_teacher").joinpath("schema.sql").read_text())
        self.conn.execute("INSERT INTO exercises (title, body_md, source) VALUES ('T', 'B', 'pasted')")
        self.conn.commit()
        db.init_db(self.conn)
        self.assertEqual(self.conn.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION)
        self.assertEqual(self.conn.execute("SELECT title FROM exercises").fetchone()[0], "T")
        self.conn.execute("SELECT * FROM exercise_drafts").fetchall()

    def test_upgrades_a_version_2_database_and_keeps_its_data(self):
        from importlib.resources import files

        for name in ("schema.sql", "schema_2.sql"):
            self.conn.executescript(files("coding_teacher").joinpath(name).read_text())
        self.conn.execute("INSERT INTO exercises (title, body_md, source, status) "
                          "VALUES ('Old', 'B', 'ai', 'done')")
        self.conn.execute("INSERT INTO exercise_drafts (title, body_md, note, model) "
                          "VALUES ('D', 'B', 'N', 'm')")
        self.conn.commit()
        db.init_db(self.conn)
        self.assertEqual(self.conn.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION)
        old = self.conn.execute("SELECT title, status, skill_id, kind, is_review, note, task_json, "
                                "on_own FROM exercises").fetchone()
        self.assertEqual(tuple(old), ("Old", "done", None, "make", 0, "", None, None))
        draft = self.conn.execute("SELECT note, kind, skill_id FROM exercise_drafts").fetchone()
        self.assertEqual(tuple(draft), ("N", "make", None))

    def test_upgrades_a_version_3_database_and_keeps_its_messages(self):
        from importlib.resources import files

        for name in ("schema.sql", "schema_2.sql", "schema_3.sql"):
            self.conn.executescript(files("coding_teacher").joinpath(name).read_text())
        self.conn.execute("INSERT INTO exercises (title, body_md, source) VALUES ('T', 'B', 'ai')")
        self.conn.execute("INSERT INTO feedback (exercise_id, round, message_to_kid, parent_action) "
                          "VALUES (1, 1, '[\"Rename x.\"]', 'approved')")
        self.conn.commit()
        db.init_db(self.conn)
        self.assertEqual(self.conn.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION)
        row = self.conn.execute("SELECT message_to_kid, categories FROM feedback").fetchone()
        self.assertEqual(tuple(row), ('["Rename x."]', None))

    def test_version_5_adds_the_kids_answers(self):
        db.init_db(self.conn)
        self.assertGreaterEqual(db.SCHEMA_VERSION, 5)
        self.conn.execute("INSERT INTO exercises (title, body_md, source, kid_answer) "
                          "VALUES ('t', 'b', 'ai', '{}')")

    def test_version_6_keeps_old_messages_without_pictures(self):
        from importlib.resources import files

        for name in db.SCHEMA_FILES[:5]:
            self.conn.executescript(files("coding_teacher").joinpath(name).read_text())
        self.conn.execute("INSERT INTO exercises (title, body_md, source) VALUES ('T', 'B', 'ai')")
        self.conn.execute("INSERT INTO feedback (exercise_id, round, message_to_kid, parent_action) "
                          "VALUES (1, 1, '[\"a\"]', 'approved')")
        self.conn.commit()
        db.init_db(self.conn)
        self.assertGreaterEqual(self.conn.execute("PRAGMA user_version").fetchone()[0], 6)
        self.assertIsNone(self.conn.execute("SELECT visuals FROM feedback").fetchone()[0])

    def test_kind_and_marks_are_checked(self):
        db.init_db(self.conn)
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO exercises (title, body_md, source, kind) "
                              "VALUES ('t', 'b', 'pasted', 'guess')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO skill_marks (skill_id, mark) VALUES ('elif', 'maybe')")

    def test_is_safe_to_run_twice(self):
        db.init_db(self.conn)
        db.init_db(self.conn)
        self.assertEqual(
            self.conn.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION
        )

    def test_round_is_unique_per_exercise(self):
        db.init_db(self.conn)
        self.conn.execute(
            "INSERT INTO exercises (id, title, body_md, source) VALUES (1, 't', 'b', 'pasted')"
        )
        self.conn.execute("INSERT INTO submissions (exercise_id, round, code) VALUES (1, 1, 'a')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO submissions (exercise_id, round, code) VALUES (1, 1, 'b')"
            )

    def test_refuses_unknown_version(self):
        self.conn.execute("PRAGMA user_version = 99")
        with self.assertRaises(RuntimeError):
            db.init_db(self.conn)

    def test_foreign_keys_are_enforced(self):
        db.init_db(self.conn)
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO submissions (exercise_id, round, code) VALUES (999, 1, 'x')"
            )

    def test_exercise_status_is_checked(self):
        db.init_db(self.conn)
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO exercises (title, body_md, source, status) "
                "VALUES ('t', 'b', 'pasted', 'bogus')"
            )

    def test_file_database_uses_wal(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "t.db"))
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            conn.close()
        self.assertEqual(mode, "wal")


class UsersTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        db.init_db(self.conn)

    def test_add_and_get(self):
        db.add_user(self.conn, "dad", "parent", "hash")
        user = db.get_user(self.conn, "dad")
        self.assertEqual((user.username, user.role, user.password_hash), ("dad", "parent", "hash"))

    def test_missing_user_is_none(self):
        self.assertIsNone(db.get_user(self.conn, "nobody"))

    def test_duplicate_username_rejected(self):
        db.add_user(self.conn, "kid", "kid", "h")
        with self.assertRaises(sqlite3.IntegrityError):
            db.add_user(self.conn, "kid", "kid", "h")

    def test_set_password(self):
        db.add_user(self.conn, "dad", "parent", "old")
        db.add_user(self.conn, "kid", "kid", "kid-hash")
        self.assertTrue(db.set_password(self.conn, "dad", "new"))
        self.assertEqual(db.get_user(self.conn, "dad").password_hash, "new")
        self.assertEqual(db.get_user(self.conn, "kid").password_hash, "kid-hash")

    def test_set_password_unknown_user(self):
        self.assertFalse(db.set_password(self.conn, "nobody", "new"))

    def test_unknown_role_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            db.add_user(self.conn, "x", "admin", "h")



class BackupTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        db.init_db(self.conn)
        db.add_user(self.conn, "dad", "parent", "hash")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "backups"

    def test_copy_has_the_data(self):
        target = db.backup(self.conn, self.folder, keep=14)
        self.assertRegex(target.name, r"^teacher-\d{4}-\d{2}-\d{2}\.db$")
        with contextlib.closing(sqlite3.connect(target)) as copy:
            self.assertEqual(copy.execute("SELECT username FROM users").fetchone()[0], "dad")
        self.assertEqual([p.name for p in self.folder.iterdir()], [target.name])

    def test_keeps_only_the_newest(self):
        self.folder.mkdir()
        for day in ["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04"]:
            (self.folder / f"teacher-{day}.db").write_bytes(b"old")
        (self.folder / "notes.txt").write_text("not a backup")
        target = db.backup(self.conn, self.folder, keep=2)
        names = sorted(p.name for p in self.folder.iterdir())
        self.assertEqual(names, sorted(["notes.txt", "teacher-2026-11-04.db", target.name]))

    def test_same_day_replaces(self):
        first = db.backup(self.conn, self.folder, keep=3)
        second = db.backup(self.conn, self.folder, keep=3)
        self.assertEqual(first, second)
        self.assertEqual(len(list(self.folder.iterdir())), 1)


if __name__ == "__main__":
    unittest.main()

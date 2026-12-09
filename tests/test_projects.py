"""Phase F: a level's project, one milestone at a time, carrying his program."""

import asyncio
import io
import re
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import date
from importlib.resources import files

from coding_teacher import cli, curriculum, db, service
from coding_teacher.curriculum import Status, milestones, next_step
from coding_teacher.generator import Milestone, build_user_message
from tests.support import LADDER, FakeGenerator, make_suggest, memory_db
from tests.test_web import WebTestCase

TODAY = date(2026, 12, 8)
GAME_V1 = "secret = 7\nguess = int(input())\nwhile guess != secret:\n    guess = int(input())"


def all_known(ladder, *level_ids):
    return {s.id: curriculum.SkillState(Status.KNOWN if s.level_id in level_ids
                                        else Status.NOT_STARTED)
            for s in ladder.skills}


def finish(conn, ex, code="print(1)"):
    """The kid's last version is in, and the exercise is done."""
    with conn:
        conn.execute("INSERT INTO submissions (exercise_id, round, code) VALUES (?, 1, ?)",
                     (ex, code))
        conn.execute("UPDATE exercises SET status = 'done', done_at = datetime('now') WHERE id = ?",
                     (ex,))


def milestone_exercise(conn, level, number, code=None):
    ex = service.create_exercise(conn, f"{level} m{number}", "Build it.", project_level=level,
                                 milestone=number)
    if code is not None:
        finish(conn, ex, code)
    return ex


class MilestoneTextTest(unittest.TestCase):
    def test_split_on_milestone_numbers(self):
        text = "Quiz. Milestone 1: ask. Milestone 2: score it. Or, if he chooses: My game."
        self.assertEqual(milestones(text), ["ask.", "score it."])
        self.assertEqual(curriculum.project_intro(text), "Quiz.")

    def test_no_capstone_no_milestones(self):
        self.assertEqual(milestones(""), [])
        self.assertEqual(milestones("A project with no milestones."), [])

    def test_every_project_on_the_shipped_ladder_has_milestones(self):
        for level in LADDER.levels:
            if level.capstone:
                with self.subTest(level.id):
                    self.assertGreaterEqual(len(milestones(level.capstone)), 3)
                    self.assertNotIn("Or, if he chooses", milestones(level.capstone)[-1])

    def test_which_projects_carry_on_the_program(self):
        levels = {lv.id: lv for lv in LADDER.levels}
        self.assertFalse(curriculum.continues(levels["L2"], levels["L3"]), "a new program")
        self.assertTrue(curriculum.continues(levels["L3"], levels["L4"]), "My game, version 2")
        self.assertTrue(curriculum.continues(levels["L5"], levels["L6"]))
        self.assertFalse(curriculum.continues(levels["L6"], levels["L7"]), "Word quiz")


class NextStepTest(unittest.TestCase):
    def test_the_project_comes_after_the_skills_of_its_level(self):
        states = all_known(LADDER, "L1", "L2")
        step = next_step(LADDER, states, TODAY)
        self.assertEqual((step.skill_id, step.kind, step.project_level, step.milestone),
                         (None, "make", "L2", 1))
        step = next_step(LADDER, states, TODAY, projects={"L2": 2})
        self.assertEqual((step.project_level, step.milestone), ("L2", 3))

    def test_the_next_level_starts_when_the_project_is_finished(self):
        states = all_known(LADDER, "L1", "L2")
        step = next_step(LADDER, states, TODAY, projects={"L2": 4})
        self.assertEqual(LADDER.skill(step.skill_id).level_id, "L3")

    def test_a_level_without_a_project_needs_none(self):
        step = next_step(LADDER, all_known(LADDER, "L1"), TODAY)
        self.assertEqual(LADDER.skill(step.skill_id).level_id, "L2")

    def test_current_level_counts_the_project(self):
        states = all_known(LADDER, "L1", "L2")
        self.assertEqual(curriculum.current_level(LADDER, states).id, "L2")
        self.assertEqual(curriculum.current_level(LADDER, states, {"L2": 4}).id, "L3")

    def test_label(self):
        self.assertEqual(curriculum.step_label(LADDER, None, "make", False, "L3", 2),
                         "L3 Repeat until · Project · Milestone 2 of 3")


class ProjectServiceTest(unittest.TestCase):
    def setUp(self):
        self.conn = memory_db()
        self.addCleanup(self.conn.close)

    def test_progress_from_finished_milestones_and_marks(self):
        milestone_exercise(self.conn, "L2", 1, "a")
        milestone_exercise(self.conn, "L2", 2)  # not finished
        self.assertEqual(service.project_progress(self.conn, LADDER), {"L2": 1})
        service.mark_project(self.conn, LADDER, "L3", skip=True)
        self.assertEqual(service.project_progress(self.conn, LADDER), {"L2": 1, "L3": 3})
        service.mark_project(self.conn, LADDER, "L3", skip=False)
        self.assertNotIn("L3", service.project_progress(self.conn, LADDER))
        with self.assertRaises(KeyError):
            service.mark_project(self.conn, LADDER, "L1", skip=True)  # L1 has no project

    def test_previous_version_within_a_project(self):
        self.assertEqual(service.previous_version(self.conn, LADDER, "L3"), "")
        milestone_exercise(self.conn, "L3", 1, "v1 m1")
        milestone_exercise(self.conn, "L3", 2, GAME_V1)
        self.assertEqual(service.previous_version(self.conn, LADDER, "L3"), GAME_V1)

    def test_previous_version_carries_into_the_next_version_only(self):
        milestone_exercise(self.conn, "L2", 4, "ticket = 5")
        self.assertEqual(service.previous_version(self.conn, LADDER, "L3"), "",
                         "My game is a new program, not the ticket calculator")
        milestone_exercise(self.conn, "L3", 3, GAME_V1)
        self.assertEqual(service.previous_version(self.conn, LADDER, "L4"), GAME_V1)

    def test_earlier_version_to_read_beside_the_new_one(self):
        self.assertIsNone(service.earlier_version(self.conn, LADDER, "L4"), "no version 1 yet")
        milestone_exercise(self.conn, "L2", 4, "ticket = 5")
        self.assertIsNone(service.earlier_version(self.conn, LADDER, "L3"),
                          "My game is a new program, not the ticket calculator")
        milestone_exercise(self.conn, "L3", 3, GAME_V1)
        self.assertEqual(service.earlier_version(self.conn, LADDER, "L4"),
                         ("My game, version 1", GAME_V1))
        self.assertIsNone(service.earlier_version(self.conn, LADDER, "nope"))

    def test_the_last_version_he_sent_is_carried(self):
        ex = milestone_exercise(self.conn, "L3", 1)
        with self.conn:
            for n, code in ((1, "first"), (2, "second"), (3, "final")):
                self.conn.execute("INSERT INTO submissions (exercise_id, round, code) "
                                  "VALUES (?, ?, ?)", (ex, n, code))
        finish_without_code = "UPDATE exercises SET status = 'done', done_at = datetime('now')"
        self.conn.execute(finish_without_code)
        self.conn.commit()
        self.assertEqual(service.previous_version(self.conn, LADDER, "L3"), "final")

    def test_a_milestone_never_asks_on_his_own(self):
        ex = milestone_exercise(self.conn, "L3", 1, GAME_V1)
        exercise = service.get_exercise(self.conn, ex)
        self.assertFalse(service.asks_on_own(exercise))
        self.assertEqual(service.done_records(self.conn), [], "not a skill's step")

    def test_portfolio(self):
        for n in (1, 2, 3):
            milestone_exercise(self.conn, "L3", n, f"game {n}\nline two")
        service.mark_project(self.conn, LADDER, "L2", skip=True)
        cards = service.portfolio(self.conn, LADDER)
        self.assertEqual([(c.level.id, c.name, c.code, c.lines) for c in cards],
                         [("L3", "My game, version 1", "game 3\nline two", 2)])


class ProjectSuggestionTest(unittest.TestCase):
    def setUp(self):
        self.conn = memory_db()
        self.addCleanup(self.conn.close)
        service.mark_skills(self.conn, LADDER, [s.id for lv in LADDER.levels[:3]
                                                for s in lv.skills], "known")
        service.mark_project(self.conn, LADDER, "L2", skip=True)
        milestone_exercise(self.conn, "L3", 1, "v1")
        milestone_exercise(self.conn, "L3", 2, "v2")

    def test_the_target_is_the_next_milestone_with_his_program(self):
        step, target = service.plan_target(self.conn, LADDER)
        self.assertEqual((step.project_level, step.milestone), ("L3", 3))
        self.assertEqual(target.milestone.text, "count the guesses and stop after 7 with break.")
        self.assertEqual((target.milestone.number, target.milestone.count), (3, 3))
        self.assertEqual(target.milestone.previous_code, "v2")
        self.assertEqual(target.milestone.help, "skeleton")
        self.assertEqual(target.kind, "make")

    def test_a_chosen_kind_does_not_change_a_milestone(self):
        step, _ = service.plan_target(self.conn, LADDER, kind="predict")
        self.assertEqual((step.kind, step.milestone), ("make", 3))

    def test_help_fades_by_level(self):
        self.assertEqual([service.project_help(n) for n in (2, 5, 6, 9, 10)],
                         ["skeleton", "skeleton", "names", "names", "none"])

    def test_drafts_and_exercise_keep_the_milestone_and_start_from_his_program(self):
        asyncio.run(make_suggest(self.conn, FakeGenerator())(""))
        first, second = service.open_drafts(self.conn)
        self.assertEqual((first.project_level, first.milestone, first.code), ("L3", 3, "v2"))
        ex = service.get_exercise(self.conn, service.add_draft(self.conn, second.id))
        self.assertEqual((ex.project_level, ex.milestone, ex.code), ("L3", 3, "v2"))

    def test_the_reviewer_is_told_it_is_a_milestone(self):
        ex = service.get_exercise(self.conn, milestone_exercise(self.conn, "L3", 3))
        self.assertIn("milestone 3 of the level's project", service.child_level(self.conn, LADDER, ex))


class ProjectPromptTest(unittest.TestCase):
    def target(self, help_level="skeleton", code=GAME_V1):
        conn = memory_db()
        self.addCleanup(conn.close)
        _, base = service.plan_target(conn, LADDER, skill_id="elif")
        return replace(base, milestone=Milestone("My game, version 1.", 2, 3,
                                                 "the computer picks it with random.", code,
                                                 help_level))

    def test_the_prompt_has_the_milestone_his_program_and_the_help(self):
        text = build_user_message(self.target(), [], [], "")
        self.assertIn("This is milestone 2 of 3.", text)
        self.assertIn("<milestone>\nthe computer picks it with random.\n</milestone>", text)
        self.assertIn(f"<his_program>\n{GAME_V1}\n</his_program>", text)
        self.assertIn('Help for "first": give a skeleton', text)
        self.assertNotIn("The child will say:", text)

    def test_more_help_for_the_second(self):
        text = build_user_message(self.target("none", ""), [], [], "")
        self.assertIn('Help for "first": say only what the milestone must do', text)
        self.assertIn("more help: name the functions", text)
        self.assertIn("<his_program>\n(empty)\n</his_program>", text)


class ProjectWebTest(WebTestCase):
    def setUp(self):
        super().setUp()
        service.mark_skills(self.conn, LADDER, [s.id for lv in LADDER.levels[:3]
                                                for s in lv.skills], "known")
        service.mark_project(self.conn, LADDER, "L2", skip=True)
        self.dad, self.kid = self.login("dad"), self.login("kid")

    def test_project_drafts_hide_add_all(self):
        self.post(self.dad, "/parent/drafts", "/parent", topic="")
        page = self.dad.get("/parent").text
        self.assertIn("L3 Repeat until · Project · Milestone 1 of 3", page)
        self.assertIn("the second with more help. Add one.", page)
        self.assertNotIn("/parent/drafts/add-all", page)

    def test_the_kid_page_shows_the_milestone_and_his_program(self):
        milestone_exercise(self.conn, "L3", 1, GAME_V1)
        ex = service.create_exercise(self.conn, "Random secret", "Use random.", project_level="L3",
                                     milestone=2, code=GAME_V1)
        page = self.kid.get(f"/kid/exercise/{ex}").text
        self.assertIn("Project: My game, version 1 · Milestone 2 of 3", page)
        self.assertIn("Milestone 1 (done)", page)
        self.assertIn("Your program so far", page)
        self.assertIn("A project takes several days.", page)

    def test_my_path_shows_the_project_as_a_checklist(self):
        milestone_exercise(self.conn, "L3", 1, GAME_V1)
        page = self.kid.get("/kid/path").text
        self.assertIn("Project: My game, version 1", page)
        rows = re.findall(r'<span class="word">(\w+)</span>\s*<span class="what">(Milestone[^\n<]*)',
                          page)
        self.assertEqual([(w, t.split(":")[0]) for w, t in rows],
                         [("Done", "Milestone 1"), ("Now", "Milestone 2"), ("Later", "Milestone 3")])
        self.assertIn("Milestone 2: The computer picks the number and says higher or lower", page)
        self.assertIn("Milestone 3: Count the guesses, and stop after 7", page,
                      "later milestones show their kid name too")
        self.assertNotIn("Things I made", page, "the project is not finished")

    def test_my_path_lists_the_finished_project_under_things_i_made(self):
        for n in (1, 2, 3):
            milestone_exercise(self.conn, "L3", n, GAME_V1)
        page = self.kid.get("/kid/path").text
        self.assertIn("<h2>Things I made</h2>", page)
        self.assertIn(f"My game, version 1 <span class=\"made-meta\">· Level 3 · "
                      f"{len(GAME_V1.splitlines())} lines", page)
        self.assertIn("See my program", page)

    def test_the_plan_marks_a_project_not_needed(self):
        page = self.dad.get("/parent/plan").text
        self.assertIn("[now] Milestone 1: the player guesses", page)
        r = self.post(self.dad, "/parent/plan/mark", "/parent/plan", id="project:L3", mark="known")
        self.assertEqual(r.status_code, 303)
        self.assertIn("L3", service.project_marks(self.conn))
        self.assertIn("Project — not needed", self.dad.get("/parent/plan").text)
        self.post(self.dad, "/parent/plan/mark", "/parent/plan", id="project:L1", mark="known")
        self.assertEqual(service.project_marks(self.conn), {"L2", "L3"}, "L1 has no project")

    def test_the_portfolio(self):
        for n in (1, 2, 3):
            milestone_exercise(self.conn, "L3", n, GAME_V1)
        page = self.dad.get("/parent/progress").text
        self.assertIn("L3 · My game, version 1 · 4 lines", page)
        self.assertIn("while guess != secret:", page)


class ProjectDbAndCliTest(unittest.TestCase):
    def test_version_7_upgrade(self):
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        for name in db.SCHEMA_FILES[:6]:
            conn.executescript(files("coding_teacher").joinpath(name).read_text())
        conn.execute("INSERT INTO exercises (title, body_md, source) VALUES ('T', 'B', 'ai')")
        conn.commit()
        db.init_db(conn)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION)
        exercise = service.list_exercises(conn)[0]
        self.assertEqual((exercise.project_level, exercise.milestone), (None, 0))

    def test_check_curriculum_lists_the_milestones(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(["check-curriculum"]), 0)
        self.assertIn("    Project milestone 3: count the guesses and stop after 7 with break.",
                      out.getvalue())


if __name__ == "__main__":
    unittest.main()


class EarlierVersionPageTest(WebTestCase):
    def test_version_2_shows_version_1_to_read(self):
        milestone_exercise(self.conn, "L3", 3, GAME_V1)
        ex = milestone_exercise(self.conn, "L4", 1)
        page = self.login("kid").get(f"/kid/exercise/{ex}").text
        self.assertIn("My game, version 1: your finished program (to read, not to change)", page)
        self.assertIn("guess = int(input())", page)

    def test_his_program_so_far_is_in_the_box(self):
        ex = service.create_exercise(self.conn, "m2", "Build it.", project_level="L4",
                                     milestone=2, code="def pick_secret():\n    return 7")
        page = self.login("kid").get(f"/kid/exercise/{ex}").text
        self.assertIn("It is also in the box below. Add the new part there.", page)
        self.assertNotIn("Copy it into your file", page)

    def test_a_fresh_project_shows_no_earlier_version(self):
        milestone_exercise(self.conn, "L2", 4, "ticket = 5")
        ex = milestone_exercise(self.conn, "L3", 1)
        page = self.login("kid").get(f"/kid/exercise/{ex}").text
        self.assertNotIn("your finished program", page)

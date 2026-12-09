"""Service: exercises on the learning ladder (Phase B): the next step, the parent's
marks and overrides, drafts that carry their skill and program, praise-only messages."""

import asyncio
import unittest

from coding_teacher import curriculum, service
from coding_teacher.core import Status
from tests.support import (
    LADDER,
    AIFailed,
    FakeGenerator,
    FakeReviewer,
    make_suggest,
    memory_db,
)

L1 = [s.id for s in LADDER.levels[0].skills]


class LadderServiceTestCase(unittest.TestCase):
    def setUp(self):
        self.conn = memory_db()
        self.addCleanup(self.conn.close)
        self.generator = FakeGenerator()

    def suggest(self, topic="", **override):
        return asyncio.run(make_suggest(self.conn, self.generator)(topic, **override))

    def finish(self, skill_id, kind, on_own=None):
        """An exercise on the ladder that the kid finished today."""
        ex = service.create_exercise(self.conn, "T", "B", skill_id=skill_id, kind=kind,
                                     code="" if kind == "make" else "print(1)")
        self.conn.execute("UPDATE exercises SET status = 'done', done_at = datetime('now'), "
                          "on_own = ? WHERE id = ?", (on_own, ex))
        self.conn.commit()
        return ex


class PlanTargetTest(LadderServiceTestCase):
    def test_a_new_kid_starts_at_the_first_skill(self):
        step, target = service.plan_target(self.conn, LADDER)
        self.assertEqual((step.skill_id, step.kind, step.review), ("print_input", "predict", False))
        self.assertEqual(target.level_title, "L1 Basics")
        self.assertFalse(target.functions)

    def test_after_marking_l1_known_it_starts_at_l2(self):
        service.mark_skills(self.conn, LADDER, L1, "known")
        step, target = service.plan_target(self.conn, LADDER)
        self.assertEqual((step.skill_id, step.kind), ("f_strings", "predict"))
        self.assertIn("variables", target.level_text)

    def test_finished_steps_move_it_on(self):
        service.mark_skills(self.conn, LADDER, L1, "known")
        self.finish("f_strings", "predict")
        step, _ = service.plan_target(self.conn, LADDER)
        self.assertEqual((step.skill_id, step.kind), ("f_strings", "modify"))

    def test_the_parent_picks_a_skill_and_a_kind(self):
        step, target = service.plan_target(self.conn, LADDER, "elif")
        self.assertEqual((step.skill_id, step.kind), ("elif", "predict"))
        step, target = service.plan_target(self.conn, LADDER, "elif", "fix")
        self.assertEqual((step.kind, target.kind, target.skill_title), ("fix", "fix", "elif"))

    def test_functions_only_from_l4(self):
        self.assertFalse(service.plan_target(self.conn, LADDER, "elif")[1].functions)
        self.assertTrue(service.plan_target(self.conn, LADDER, "def_basic")[1].functions)

    def test_bad_choices_have_a_message_for_the_parent(self):
        with self.assertRaisesRegex(ValueError, "not on the ladder"):
            service.plan_target(self.conn, LADDER, "nine")
        with self.assertRaisesRegex(ValueError, "does not exist"):
            service.plan_target(self.conn, LADDER, "elif", "guess")

    def test_whole_ladder_done(self):
        service.mark_skills(self.conn, LADDER, [s.id for s in LADDER.skills], "known")
        for level in LADDER.levels:
            if curriculum.milestones(level.capstone):
                service.mark_project(self.conn, LADDER, level.id, skip=True)
        with self.assertRaisesRegex(ValueError, "Every skill and project"):
            service.plan_target(self.conn, LADDER)


class MarksTest(LadderServiceTestCase):
    def test_mark_and_unmark(self):
        service.mark_skills(self.conn, LADDER, ["elif"], "known")
        service.mark_skills(self.conn, LADDER, ["for_range"], "skip_to_make")
        self.assertEqual(service.skill_marks(self.conn), ({"elif"}, {"for_range"}))
        service.mark_skills(self.conn, LADDER, ["elif"], None)
        self.assertEqual(service.skill_marks(self.conn), (set(), {"for_range"}))

    def test_unknown_skill_marks_nothing(self):
        with self.assertRaises(KeyError):
            service.mark_skills(self.conn, LADDER, ["elif", "nine"], "known")
        self.assertEqual(service.skill_marks(self.conn), (set(), set()))

    def test_done_records_come_from_finished_exercises(self):
        self.finish("elif", "make", on_own=1)
        service.create_exercise(self.conn, "Open", "B", skill_id="elif")  # not done
        records = service.done_records(self.conn)
        self.assertEqual([(r.skill_id, r.kind, r.on_own) for r in records],
                         [("elif", "make", True)])
        self.assertEqual(records[0].day, service.local_today())
        self.assertFalse(records[0].review)

    def test_done_records_say_which_were_spaced_reviews(self):
        ex = self.finish("elif", "predict")
        self.conn.execute("UPDATE exercises SET is_review = 1 WHERE id = ?", (ex,))
        self.conn.commit()
        self.assertTrue(service.done_records(self.conn)[0].review)


class ReviewTodayTest(LadderServiceTestCase):
    def test_one_review_a_day(self):
        self.assertFalse(service.review_given_today(self.conn))
        service.create_exercise(self.conn, "R", "B", skill_id="elif", kind="predict",
                                is_review=True, code="print(1)")
        self.assertTrue(service.review_given_today(self.conn))

    def test_an_open_review_draft_counts(self):
        service.mark_skills(self.conn, LADDER, ["print_input"], "known")
        self.suggest(skill_id="print_input")  # a skill he can do: a review
        self.assertTrue(service.open_drafts(self.conn)[0].is_review)
        self.assertTrue(service.review_given_today(self.conn))


class LadderSuggestTest(LadderServiceTestCase):
    def test_drafts_carry_the_step_and_the_program(self):
        drafts = self.suggest()
        target = self.generator.targets[0]
        self.assertEqual((target.skill_title, target.kind), ("print and input", "predict"))
        for d in drafts:
            self.assertEqual((d.skill_id, d.kind, d.is_review), ("print_input", "predict", False))
            self.assertIn("total = 0", d.code)
            self.assertEqual(d.answer, "3")

    def test_the_parents_choice_and_wish_reach_the_ai(self):
        self.suggest("trains", skill_id="elif", kind="modify")
        target = self.generator.targets[0]
        self.assertEqual((target.skill_title, target.kind), ("elif", "modify"))
        self.assertEqual(self.generator.calls[0][2], "trains")

    def test_a_bad_choice_is_refused_before_any_call(self):
        with self.assertRaisesRegex(AIFailed, "not on the ladder"):
            self.suggest(skill_id="nine")
        self.assertEqual((self.generator.calls, service.llm_calls_today(self.conn)), ([], 0))

    def test_adding_a_draft_keeps_skill_kind_note_and_program(self):
        draft = self.suggest()[0]
        ex = service.get_exercise(self.conn, service.add_draft(self.conn, draft.id))
        self.assertEqual((ex.skill_id, ex.kind, ex.note, ex.code, ex.answer),
                         (draft.skill_id, draft.kind, draft.note, draft.code, draft.answer))

    def test_the_parent_can_correct_the_program_and_answer(self):
        draft = self.suggest()[0]
        ex_id = service.add_draft(self.conn, draft.id, code="print(2)", answer="2")
        ex = service.get_exercise(self.conn, ex_id)
        self.assertEqual((ex.code, ex.answer), ("print(2)", "2"))

    def test_add_all(self):
        drafts = self.suggest()
        ids = service.add_all_drafts(self.conn)
        self.assertEqual([service.get_exercise(self.conn, i).title for i in ids],
                         [d.title for d in drafts])
        self.assertEqual(service.open_drafts(self.conn), [])
        self.assertEqual(service.add_all_drafts(self.conn), [])


class PraiseAndReviewTest(LadderServiceTestCase):
    def setUp(self):
        super().setUp()
        self.ex = service.create_exercise(self.conn, "Grades", "Change the program.",
                                          skill_id="elif", kind="modify", code="x = 1\nprint(x)")
        service.kid_submit(self.conn, self.ex, "x = 2\nprint(x)", None)

    def review(self, reviewer):
        asyncio.run(service.run_review(self.conn, reviewer, self.ex, "m", 5, LADDER))
        return service.latest_review(self.conn, self.ex)

    def test_the_ai_sees_the_level_the_skill_and_the_given_program(self):
        reviewer = FakeReviewer()
        self.review(reviewer)
        task, _code, _round, _earlier, level = reviewer.calls[0]
        self.assertIn("The program that came with the exercise:\nx = 1\nprint(x)", task)
        self.assertIn("This exercise practises: elif", level)
        self.assertIn("Kind: Change it.", level)
        self.assertIn("Not learned yet", level)

    def test_praise_and_no_change_are_stored(self):
        review = self.review(FakeReviewer(changes=0))
        self.assertEqual((review.praise, review.suggestions),
                         ("Line 3 adds the numbers correctly (1).", []))
        self.assertEqual(service.get_exercise(self.conn, self.ex).status, Status.AWAITING_PARENT)

    def test_one_change(self):
        review = self.review(FakeReviewer(changes=1))
        self.assertEqual(len(review.suggestions), 1)

    def test_praise_only_message(self):
        review = self.review(FakeReviewer(changes=0))
        service.send_feedback(self.conn, self.ex, [], review.praise)
        feedback = service.feedback_for(self.conn, self.ex)[0]
        self.assertEqual((feedback.praise, feedback.changes), (review.praise, []))
        action = self.conn.execute("SELECT parent_action FROM feedback").fetchone()[0]
        self.assertEqual(action, "approved")

    def test_a_message_needs_something(self):
        self.review(FakeReviewer(changes=0))
        with self.assertRaisesRegex(ValueError, "first line or at least one change"):
            service.send_feedback(self.conn, self.ex, ["  "], " ")

    def test_round_two_hears_only_messages_with_changes(self):
        review = self.review(FakeReviewer(changes=0))
        service.send_feedback(self.conn, self.ex, [], review.praise)
        service.kid_submit(self.conn, self.ex, "x = 3", None)
        reviewer = FakeReviewer()
        self.review(reviewer)
        self.assertEqual(reviewer.calls[0][3], [])


if __name__ == "__main__":
    unittest.main()

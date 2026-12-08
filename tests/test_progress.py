"""Service: "solved on his own?", the kinds of change sent, history and progress (Phase C)."""

import asyncio
import unittest
from datetime import date, timedelta

from coding_teacher import curriculum, service
from coding_teacher.core import Status
from coding_teacher.reviewer import Review, Suggestion
from tests.support import LADDER, FakeReviewer, memory_db


class LogicReviewer(FakeReviewer):
    """A review whose only change is about logic (the code did not work)."""

    async def __call__(self, *args):
        self.calls.append(args)
        return Review("Summary", "Line 1 works.",
                      (Suggestion("logic", "line 2", "why", "Line 2 adds instead of counts."),),
                      "fake-model", 1, 1)


class ProgressTestCase(unittest.TestCase):
    def setUp(self):
        self.conn = memory_db()
        self.addCleanup(self.conn.close)

    def exercise(self, skill_id="elif", kind="make", is_review=False):
        code = "" if kind == "make" else "print(1)"
        return service.create_exercise(self.conn, f"{skill_id} {kind}", "B", skill_id=skill_id,
                                       kind=kind, is_review=is_review, code=code)

    def review(self, ex, reviewer=None):
        asyncio.run(service.run_review(self.conn, reviewer or FakeReviewer(), ex, "m", 50, LADDER))

    def one_round(self, ex, changes=None, reviewer=None):
        """The kid sends code, the AI reviews, the parent sends the review's changes."""
        service.kid_submit(self.conn, ex, "x = 1", None)
        self.review(ex, reviewer)
        review = service.latest_review(self.conn, ex)
        drafts = [s["draft_for_kid"] for s in review.suggestions]
        service.send_feedback(self.conn, ex, drafts if changes is None else changes, review.praise)

    def finish(self, ex, on_own=None, days_ago=0):
        """Finish (a code exercise after one reviewed round, a Predict by answering it),
        on a day `days_ago` before today."""
        exercise = service.get_exercise(self.conn, ex)
        if exercise.kind == "predict":
            service.submit_prediction(self.conn, ex, "1")
        else:
            if exercise.status is Status.ASSIGNED:
                service.kid_submit(self.conn, ex, "x = 1", None)
                self.review(ex)
            service.mark_done(self.conn, ex)
        self.conn.execute("UPDATE exercises SET done_at = datetime('now', ?) WHERE id = ?",
                          (f"-{days_ago} days", ex))
        self.conn.commit()
        if on_own is not None:
            service.set_on_own(self.conn, ex, on_own)


class AsksOnOwnTest(ProgressTestCase):
    def test_makes_and_reviews_on_the_ladder_ask(self):
        cases = {self.exercise(): True,
                 self.exercise(kind="predict"): False,
                 self.exercise(kind="predict", is_review=True): False,  # never counts against
                 self.exercise(kind="modify", is_review=True): True,
                 service.create_exercise(self.conn, "Pasted", "B"): False}
        for ex, asks in cases.items():
            with self.subTest(ex=ex):
                self.assertEqual(service.asks_on_own(service.get_exercise(self.conn, ex)), asks)


class GuessTest(ProgressTestCase):
    def guess(self, ex):
        return service.on_own_guess(self.conn, service.get_exercise(self.conn, ex))

    def test_one_round_without_logic_is_yes(self):
        ex = self.exercise()
        self.one_round(ex)
        self.assertTrue(self.guess(ex))

    def test_a_logic_change_is_no(self):
        ex = self.exercise()
        self.one_round(ex, reviewer=LogicReviewer())
        self.assertFalse(self.guess(ex))

    def test_a_dropped_logic_change_does_not_count(self):
        ex = self.exercise()
        self.one_round(ex, changes=[""], reviewer=LogicReviewer())
        self.assertTrue(self.guess(ex))

    def test_two_rounds_is_no(self):
        ex = self.exercise()
        self.one_round(ex)
        service.kid_submit(self.conn, ex, "x = 2", None)
        self.review(ex)
        self.assertFalse(self.guess(ex))


class SetOnOwnTest(ProgressTestCase):
    def test_answer_is_stored_and_can_change(self):
        ex = self.exercise()
        self.finish(ex, on_own=True)
        self.assertTrue(service.get_exercise(self.conn, ex).on_own)
        service.set_on_own(self.conn, ex, False)
        self.assertFalse(service.get_exercise(self.conn, ex).on_own)

    def test_refused_before_done_or_where_not_asked(self):
        open_make = self.exercise()
        predict = self.exercise(kind="predict")
        self.finish(predict)
        for ex in (open_make, predict):
            with self.subTest(ex=ex), self.assertRaises(ValueError):
                service.set_on_own(self.conn, ex, True)

    def test_waiting_list(self):
        answered, waiting, predict = self.exercise(), self.exercise(), self.exercise(kind="predict")
        self.finish(answered, on_own=True)
        self.finish(waiting)
        self.finish(predict)
        self.assertEqual([e.id for e in service.waiting_for_on_own(self.conn)], [waiting])

    def test_two_makes_on_his_own_on_different_days_make_can_do(self):
        first, second = self.exercise(), self.exercise()
        self.finish(first, on_own=True, days_ago=1)
        self.finish(second, on_own=False)
        states = service.skill_states(self.conn, LADDER)
        self.assertIs(states["elif"].status, curriculum.Status.IN_PROGRESS)
        service.set_on_own(self.conn, second, True)
        states = service.skill_states(self.conn, LADDER)
        self.assertIs(states["elif"].status, curriculum.Status.CAN_DO)


class CategoriesTest(ProgressTestCase):
    def test_each_sent_change_keeps_its_slot_category(self):
        ex = self.exercise()
        service.kid_submit(self.conn, ex, "x", None)
        self.review(ex)  # structure, naming
        service.send_feedback(self.conn, ex, ["", "My words about names."])
        self.assertEqual(service.sent_categories(self.conn, ex), ["naming"])

    def test_text_without_a_suggestion_is_own(self):
        ex = self.exercise()
        service.kid_submit(self.conn, ex, "x", None)
        self.review(ex, FakeReviewer(changes=0))
        service.send_feedback(self.conn, ex, ["Extra."])
        self.assertEqual(service.sent_categories(self.conn, ex), ["own"])


class HistoryTest(ProgressTestCase):
    def test_finished_newest_first_with_rounds_and_changes(self):
        old, new, still_open = self.exercise(), self.exercise("for_range"), self.exercise()
        self.one_round(old)
        self.finish(old, days_ago=3)
        self.finish(new)
        rows = service.history(self.conn)
        self.assertEqual([r.exercise.id for r in rows], [new, old])
        self.assertEqual(rows[1].categories, ["structure", "naming"])
        self.assertEqual(rows[1].rounds, 1)
        self.assertEqual(rows[1].done_on, service.local_today() - timedelta(days=3))
        self.assertNotIn(still_open, [r.exercise.id for r in rows])


class ProgressPageTest(ProgressTestCase):
    def test_growth_per_level(self):
        for skill, on_own in (("elif", True), ("elif", False), ("nested_if", None),
                              ("while_loop", True)):
            self.finish(self.exercise(skill), on_own=on_own)
        self.finish(self.exercise("elif", kind="predict"))  # not a make
        growth = service.progress(self.conn, LADDER).growth
        self.assertEqual([(g.level.id, g.makes, g.answered, g.on_own) for g in growth],
                         [("L2", 3, 2, 1), ("L3", 1, 1, 1)])
        self.assertEqual(growth[0].average_rounds, 1.0)

    def test_recurring_changes_are_flagged(self):
        for _ in range(3):
            ex = self.exercise()
            self.one_round(ex, reviewer=LogicReviewer())
        ex = self.exercise()
        self.one_round(ex)  # structure, naming: sent long ago
        self.conn.execute("UPDATE feedback SET sent_at = datetime('now', '-40 days') "
                          "WHERE exercise_id = ?", (ex,))
        self.conn.commit()
        mistakes = {m.category: m for m in service.progress(self.conn, LADDER).mistakes}
        self.assertEqual((mistakes["logic"].recent, mistakes["logic"].earlier), (3, 0))
        self.assertTrue(mistakes["logic"].recurring)
        self.assertEqual((mistakes["naming"].recent, mistakes["naming"].earlier), (0, 1))
        self.assertFalse(mistakes["naming"].recurring)
        self.assertEqual(service.progress(self.conn, LADDER).mistakes[0].category, "logic")

    def test_reviews_and_weeks(self):
        self.finish(self.exercise(kind="modify", is_review=True), on_own=False)
        self.finish(self.exercise(), days_ago=7)
        today = service.local_today()
        result = service.progress(self.conn, LADDER, today)
        self.assertEqual([r.exercise.on_own for r in result.reviews], [False])
        self.assertEqual(len(result.weeks), service.WEEKS_SHOWN)
        monday = today - timedelta(days=today.weekday())
        self.assertEqual(result.weeks[-1], (monday, 1))
        self.assertEqual(result.weeks[-2], (monday - timedelta(weeks=1), 1))
        self.assertIsInstance(result.weeks[0][0], date)


if __name__ == "__main__":
    unittest.main()

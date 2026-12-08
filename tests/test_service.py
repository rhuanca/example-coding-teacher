import asyncio
import unittest

from coding_teacher import service
from coding_teacher.core import InvalidTransition, Status
from tests.support import LADDER, FakeReviewer, ReviewFailed, memory_db

CAP = 5


class ServiceTestCase(unittest.TestCase):
    def setUp(self):
        self.conn = memory_db()
        self.addCleanup(self.conn.close)
        self.reviewer = FakeReviewer()
        self.ex = service.create_exercise(self.conn, " Sum ", " Add the numbers. ")

    def review(self, reviewer=None, cap=CAP):
        asyncio.run(
            service.run_review(self.conn, reviewer or self.reviewer, self.ex, "m", cap, LADDER)
        )

    def status(self):
        return service.get_exercise(self.conn, self.ex).status

    def drafts(self):
        return [s["draft_for_kid"] for s in service.latest_review(self.conn, self.ex).suggestions]


class FullFlowTest(ServiceTestCase):
    def test_two_rounds_then_final_version(self):
        self.assertTrue(service.kid_submit(self.conn, self.ex, "x = 1", None))
        self.review()
        self.assertEqual(self.status(), Status.AWAITING_PARENT)
        service.send_feedback(self.conn, self.ex, self.drafts())

        self.assertTrue(service.kid_submit(self.conn, self.ex, "total = 1", None))
        self.review()
        service.send_feedback(self.conn, self.ex, self.drafts())

        self.assertFalse(service.kid_submit(self.conn, self.ex, "final", "sum.py"))
        exercise = service.get_exercise(self.conn, self.ex)
        self.assertEqual((exercise.status, exercise.round), (Status.DONE, 3))
        self.assertEqual([s.round for s in service.submissions_for(self.conn, self.ex)], [1, 2, 3])
        self.assertEqual(len(self.reviewer.calls), 2, "final version is not reviewed")

    def test_round_two_review_gets_round_one_feedback(self):
        service.kid_submit(self.conn, self.ex, "x = 1", None)
        self.review()
        service.send_feedback(self.conn, self.ex, ["Rename x."])
        service.kid_submit(self.conn, self.ex, "total = 1", None)
        self.review()
        exercise, code, round_, earlier, _level = self.reviewer.calls[1]
        self.assertEqual((exercise, code, round_), ("Add the numbers.", "total = 1", 2))
        self.assertEqual(earlier, ["Change 1 of 1: Rename x."])

    def test_create_strips_text(self):
        exercise = service.get_exercise(self.conn, self.ex)
        self.assertEqual((exercise.title, exercise.body_md), ("Sum", "Add the numbers."))


class ParentChoicesTest(ServiceTestCase):
    def setUp(self):
        super().setUp()
        service.kid_submit(self.conn, self.ex, "x = 1", None)
        self.review()

    def last_action(self):
        return self.conn.execute(
            "SELECT parent_action FROM feedback ORDER BY id DESC LIMIT 1"
        ).fetchone()[0]

    def test_approve_unchanged(self):
        praise = service.latest_review(self.conn, self.ex).praise
        service.send_feedback(self.conn, self.ex, self.drafts(), praise)
        self.assertEqual(self.last_action(), "approved")

    def test_dropping_the_praise_is_an_edit(self):
        service.send_feedback(self.conn, self.ex, self.drafts())
        self.assertEqual(self.last_action(), "edited")

    def test_edit_one(self):
        service.send_feedback(self.conn, self.ex, [self.drafts()[0], "My own words."])
        self.assertEqual(self.last_action(), "edited")

    def test_own_text(self):
        service.send_feedback(self.conn, self.ex, ["Only this.", ""])
        self.assertEqual(self.last_action(), "own_text")
        self.assertEqual(service.feedback_for(self.conn, self.ex)[0].changes, ["Only this."])

    def test_empty_message_refused(self):
        with self.assertRaises(ValueError):
            service.send_feedback(self.conn, self.ex, ["  ", ""])
        self.assertEqual(self.status(), Status.AWAITING_PARENT)

    def test_ask_ai_again_keeps_round(self):
        service.request_review_again(self.conn, self.ex)
        self.review()
        exercise = service.get_exercise(self.conn, self.ex)
        self.assertEqual((exercise.status, exercise.round), (Status.AWAITING_PARENT, 1))
        self.assertIn("(2)", self.drafts()[0], "latest review is the new one")

    def test_mark_done(self):
        service.mark_done(self.conn, self.ex)
        self.assertEqual(self.status(), Status.DONE)
        with self.assertRaises(InvalidTransition):
            service.kid_submit(self.conn, self.ex, "more", None)


class FailureTest(ServiceTestCase):
    def test_review_failure_then_retry(self):
        service.kid_submit(self.conn, self.ex, "x = 1", None)
        self.review(FakeReviewer(fail_with=ReviewFailed("AI is busy.")))
        self.assertEqual(self.status(), Status.REVIEW_FAILED)
        self.assertEqual(service.latest_review(self.conn, self.ex).error, "AI is busy.")

        service.request_review_again(self.conn, self.ex)
        self.review()
        self.assertEqual(self.status(), Status.AWAITING_PARENT)

    def test_unexpected_error_frees_exercise_and_raises(self):
        service.kid_submit(self.conn, self.ex, "x = 1", None)
        with self.assertRaises(ZeroDivisionError):
            self.review(FakeReviewer(fail_with=ZeroDivisionError()))
        self.assertEqual(self.status(), Status.REVIEW_FAILED)

    def test_daily_cap_stops_calls(self):
        service.kid_submit(self.conn, self.ex, "x = 1", None)
        self.review(cap=0)
        self.assertEqual(self.status(), Status.REVIEW_FAILED)
        self.assertEqual(self.reviewer.calls, [])
        self.assertEqual(service.latest_review(self.conn, self.ex).error, service.DAILY_CAP_MESSAGE)

    def test_call_is_counted_before_it_is_made(self):
        counted = []

        async def reviewer(*_):
            counted.append(service.llm_calls_today(self.conn))
            raise ReviewFailed("x")

        service.kid_submit(self.conn, self.ex, "x = 1", None)
        self.review(reviewer)
        self.assertEqual(counted, [1])

    def test_calls_are_counted_even_when_they_fail(self):
        service.kid_submit(self.conn, self.ex, "x = 1", None)
        self.review(FakeReviewer(fail_with=ReviewFailed("x")))
        self.assertEqual(service.llm_calls_today(self.conn), 1)

    def test_review_skipped_when_not_reviewing(self):
        self.review()
        self.assertEqual(self.reviewer.calls, [])

    def test_stuck_reviews_are_found(self):
        service.kid_submit(self.conn, self.ex, "x = 1", None)
        self.assertEqual(service.exercises_needing_review(self.conn), [self.ex])


class KidViewTest(ServiceTestCase):
    def test_unseen_feedback_badge(self):
        service.kid_submit(self.conn, self.ex, "x = 1", None)
        self.review()
        self.assertEqual(service.unseen_feedback_count(self.conn), 0)
        service.send_feedback(self.conn, self.ex, self.drafts())
        self.assertEqual(service.unseen_feedback_count(self.conn), 1)
        service.mark_feedback_seen(self.conn, self.ex)
        self.assertEqual(service.unseen_feedback_count(self.conn), 0)
        self.assertTrue(service.feedback_for(self.conn, self.ex)[0].seen)

    def test_today_hides_old_finished_exercises(self):
        old = service.create_exercise(self.conn, "Old", "x")
        self.conn.execute(
            "UPDATE exercises SET status = 'done', done_at = datetime('now', '-2 days') "
            "WHERE id = ?",
            (old,),
        )
        today = [e.id for e in service.kid_today(self.conn)]
        self.assertEqual(today, [self.ex])

    def test_missing_exercise(self):
        with self.assertRaises(service.NotFound):
            service.get_exercise(self.conn, 999)


if __name__ == "__main__":
    unittest.main()

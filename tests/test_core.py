import itertools
import unittest

from coding_teacher.core import (
    MAX_ROUNDS,
    Event,
    InvalidTransition,
    Status,
    can_call_llm,
    is_final_submission,
    next_state,
)


class HappyPathTest(unittest.TestCase):
    def test_two_rounds_then_final_submission_is_done(self):
        state = (Status.ASSIGNED, 0)
        for event in [
            Event.KID_SUBMIT,  # round 1
            Event.REVIEW_READY,
            Event.PARENT_SEND_FEEDBACK,
            Event.KID_SUBMIT,  # round 2
            Event.REVIEW_READY,
            Event.PARENT_SEND_FEEDBACK,
            Event.KID_SUBMIT,  # final version, no review
        ]:
            state = next_state(*state, event)
        self.assertEqual(state, (Status.DONE, MAX_ROUNDS + 1))

    def test_first_submission_starts_round_one(self):
        self.assertEqual(next_state(Status.ASSIGNED, 0, Event.KID_SUBMIT), (Status.REVIEWING, 1))

    def test_resubmission_after_round_one_starts_round_two(self):
        self.assertEqual(
            next_state(Status.FEEDBACK_SENT, 1, Event.KID_SUBMIT), (Status.REVIEWING, 2)
        )


class ParentChoicesTest(unittest.TestCase):
    def test_ask_ai_again_keeps_the_round(self):
        self.assertEqual(
            next_state(Status.AWAITING_PARENT, 1, Event.PARENT_RE_REVIEW), (Status.REVIEWING, 1)
        )

    def test_mark_done_from_awaiting_parent(self):
        self.assertEqual(
            next_state(Status.AWAITING_PARENT, 1, Event.PARENT_MARK_DONE), (Status.DONE, 1)
        )

    def test_mark_done_from_feedback_sent(self):
        self.assertEqual(
            next_state(Status.FEEDBACK_SENT, 2, Event.PARENT_MARK_DONE), (Status.DONE, 2)
        )

    def test_mark_done_after_failed_review(self):
        self.assertEqual(
            next_state(Status.REVIEW_FAILED, 1, Event.PARENT_MARK_DONE), (Status.DONE, 1)
        )

    def test_failed_review_can_be_retried(self):
        state = next_state(Status.REVIEWING, 1, Event.REVIEW_FAILED)
        self.assertEqual(state, (Status.REVIEW_FAILED, 1))
        self.assertEqual(next_state(*state, Event.PARENT_RETRY), (Status.REVIEWING, 1))


class ForbiddenMovesTest(unittest.TestCase):
    ALLOWED = {
        (Status.ASSIGNED, Event.KID_SUBMIT),
        (Status.ASSIGNED, Event.KID_ANSWER),
        (Status.FEEDBACK_SENT, Event.KID_SUBMIT),
        (Status.REVIEWING, Event.REVIEW_READY),
        (Status.REVIEWING, Event.REVIEW_FAILED),
        (Status.REVIEW_FAILED, Event.PARENT_RETRY),
        (Status.REVIEW_FAILED, Event.PARENT_MARK_DONE),
        (Status.AWAITING_PARENT, Event.PARENT_RE_REVIEW),
        (Status.AWAITING_PARENT, Event.PARENT_SEND_FEEDBACK),
        (Status.AWAITING_PARENT, Event.PARENT_MARK_DONE),
        (Status.FEEDBACK_SENT, Event.PARENT_MARK_DONE),
    }

    def test_an_answer_finishes_at_once(self):
        self.assertEqual(next_state(Status.ASSIGNED, 0, Event.KID_ANSWER), (Status.DONE, 0))

    def test_every_other_move_is_rejected(self):
        for status, event in itertools.product(Status, Event):
            if (status, event) in self.ALLOWED:
                continue
            with self.subTest(status=status, event=event), self.assertRaises(InvalidTransition):
                next_state(status, 1, event)

    def test_kid_cannot_submit_while_waiting(self):
        for status in (Status.REVIEWING, Status.AWAITING_PARENT, Status.DONE):
            with self.subTest(status=status), self.assertRaises(InvalidTransition):
                next_state(status, 1, Event.KID_SUBMIT)


class PlainStringsTest(unittest.TestCase):
    """Statuses come back from SQLite as plain str, not enum members."""

    def test_plain_strings_work(self):
        self.assertEqual(next_state("assigned", 0, "kid_submit"), (Status.REVIEWING, 1))
        self.assertEqual(next_state("feedback_sent", 2, "kid_submit"), (Status.DONE, 3))
        self.assertTrue(is_final_submission("feedback_sent", MAX_ROUNDS))

    def test_unknown_values_rejected(self):
        with self.assertRaises(ValueError):
            next_state("bogus", 0, Event.KID_SUBMIT)
        with self.assertRaises(ValueError):
            next_state(Status.ASSIGNED, 0, "bogus")


class FinalSubmissionTest(unittest.TestCase):
    def test_only_after_last_round_feedback(self):
        self.assertTrue(is_final_submission(Status.FEEDBACK_SENT, MAX_ROUNDS))
        self.assertFalse(is_final_submission(Status.FEEDBACK_SENT, MAX_ROUNDS - 1))
        self.assertFalse(is_final_submission(Status.ASSIGNED, 0))


class DailyCapTest(unittest.TestCase):
    def test_under_cap_allowed(self):
        self.assertTrue(can_call_llm(calls_today=11, daily_cap=12))

    def test_at_cap_refused(self):
        self.assertFalse(can_call_llm(calls_today=12, daily_cap=12))


if __name__ == "__main__":
    unittest.main()

"""Service: Predict and Order-the-lines answers, and "Not today" (Phase D)."""

import unittest
from datetime import timedelta

from coding_teacher import curriculum, service
from coding_teacher.core import InvalidTransition, Status
from tests.support import LADDER, memory_db

PROGRAM = "total = 0\nfor n in [1, 2]:\n    total += n\nprint(total)"


class KidAnswerTestCase(unittest.TestCase):
    def setUp(self):
        self.conn = memory_db()
        self.addCleanup(self.conn.close)

    def predict(self, answer="3"):
        return service.create_exercise(self.conn, "Guess", "Read it.", skill_id="elif",
                                       kind="predict", code=PROGRAM, answer=answer)

    def parsons(self):
        return service.create_exercise(self.conn, "Order", "Put it in order.", skill_id="elif",
                                       kind="parsons", code=PROGRAM, answer="3")

    def get(self, ex):
        return service.get_exercise(self.conn, ex)


class PredictTest(KidAnswerTestCase):
    def test_an_answer_finishes_it_and_counts_as_the_step(self):
        ex = self.predict()
        service.submit_prediction(self.conn, ex, "4\n")
        exercise = self.get(ex)
        self.assertEqual(exercise.status, Status.DONE)
        self.assertEqual(exercise.kid_answer, {"prediction": "4\n", "ran_same": None})
        self.assertEqual(service.prediction_result(exercise).line, 1)
        states = service.skill_states(self.conn, LADDER)
        self.assertEqual(states["elif"].steps_done, frozenset({"predict"}))
        self.assertIs(states["elif"].status, curriculum.Status.IN_PROGRESS)

    def test_empty_and_second_answers_are_refused(self):
        ex = self.predict()
        with self.assertRaisesRegex(ValueError, "Write what you think"):
            service.submit_prediction(self.conn, ex, "  \n")
        self.assertEqual(self.get(ex).status, Status.ASSIGNED)
        service.submit_prediction(self.conn, ex, "3")
        with self.assertRaises(InvalidTransition):
            service.submit_prediction(self.conn, ex, "4")
        self.assertEqual(self.get(ex).kid_answer["prediction"], "3")

    def test_code_is_not_sent_to_answered_kinds(self):
        for ex in (self.predict(), self.parsons()):
            with self.subTest(ex=ex), self.assertRaises(InvalidTransition):
                service.kid_submit(self.conn, ex, "x = 1", None)

    def test_ran_it_on_his_computer(self):
        ex = self.predict()
        with self.assertRaises(InvalidTransition):
            service.set_ran_same(self.conn, ex, True)
        service.submit_prediction(self.conn, ex, "3")
        service.set_ran_same(self.conn, ex, False)
        self.assertEqual(self.get(ex).kid_answer, {"prediction": "3", "ran_same": False})

    def test_wrong_kind(self):
        make = service.create_exercise(self.conn, "Make", "B", skill_id="elif")
        with self.assertRaises(InvalidTransition):
            service.submit_prediction(self.conn, make, "3")

    def test_a_predict_review_never_asks_on_his_own(self):
        ex = service.create_exercise(self.conn, "R", "B", skill_id="elif", kind="predict",
                                     is_review=True, code=PROGRAM, answer="3")
        service.submit_prediction(self.conn, ex, "4")
        self.assertFalse(service.asks_on_own(self.get(ex)))
        self.assertEqual(service.waiting_for_on_own(self.conn), [])


class OrderTest(KidAnswerTestCase):
    def test_the_mixed_order_stays_the_same(self):
        ex = self.parsons()
        first = service.puzzle(self.get(ex))
        self.assertEqual(first.lines, PROGRAM.splitlines())
        self.assertEqual(service.puzzle(self.get(ex)).mixed, first.mixed)
        self.assertNotEqual(first.mixed, [0, 1, 2, 3])

    def test_a_partial_order_then_the_right_one(self):
        ex = self.parsons()
        result = service.check_order(self.conn, ex, [1, 0, 2, 3])
        self.assertEqual((result.in_place, result.solved, result.tries_left), (2, False, 2))
        self.assertEqual(self.get(ex).status, Status.ASSIGNED)
        result = service.check_order(self.conn, ex, [0, 1, 2, 3])
        self.assertTrue(result.solved)
        self.assertFalse(result.shown)
        self.assertEqual(self.get(ex).status, Status.DONE)

    def test_the_third_try_shows_the_order(self):
        ex = self.parsons()
        for _ in range(3):
            result = service.check_order(self.conn, ex, [3, 2, 1, 0])
        self.assertTrue(result.shown)
        self.assertEqual(self.get(ex).status, Status.DONE)
        with self.assertRaises(InvalidTransition):
            service.check_order(self.conn, ex, [0, 1, 2, 3])

    def test_an_incomplete_choice_is_refused_and_not_counted(self):
        ex = self.parsons()
        for chosen in ([0, 1, 2], [0, 1, 2, 9], [0, 1, 2, -1]):
            with self.subTest(chosen=chosen), self.assertRaises(ValueError):
                service.check_order(self.conn, ex, chosen)
        self.assertEqual(service.puzzle(self.get(ex)).tries, [])


class NotTodayTest(KidAnswerTestCase):
    def test_moved_to_tomorrow(self):
        ex = self.predict()
        service.postpone(self.conn, ex)
        self.assertEqual(self.get(ex).assigned_on,
                         (service.local_today() + timedelta(days=1)).isoformat())
        self.assertEqual(service.kid_today(self.conn), [])

    def test_only_on_his_turn(self):
        ex = self.predict()
        service.submit_prediction(self.conn, ex, "3")
        with self.assertRaises(InvalidTransition):
            service.postpone(self.conn, ex)

    def test_keep_one_today(self):
        first, second, third = self.predict(), self.parsons(), self.predict()
        moved = service.keep_one_today(self.conn)
        self.assertEqual([e.id for e in moved], [second, third])
        self.assertEqual([e.id for e in service.kid_today(self.conn)], [first])
        self.assertEqual(service.keep_one_today(self.conn), [])

    def test_keep_one_today_keeps_a_message_from_dad_first(self):
        new, message = self.predict(), self.predict()
        self.conn.execute("UPDATE exercises SET status = 'feedback_sent' WHERE id = ?", (message,))
        self.conn.commit()
        self.assertEqual([e.id for e in service.keep_one_today(self.conn)], [new])


if __name__ == "__main__":
    unittest.main()

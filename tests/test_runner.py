import asyncio
import unittest

from coding_teacher import service
from coding_teacher.core import Status
from coding_teacher.runner import ReviewRunner
from tests.support import LADDER, FakeReviewer, ReviewFailed, memory_db


class RunnerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.conn = memory_db()
        self.addCleanup(self.conn.close)
        self.ex = service.create_exercise(self.conn, "T", "B")
        self.notified: list[int] = []

    def runner(self, reviewer=None) -> ReviewRunner:
        runner = ReviewRunner(self.conn, reviewer or FakeReviewer(), "m", daily_cap=5, ladder=LADDER)

        async def on_change(exercise_id):
            self.notified.append(exercise_id)

        runner.on_change = on_change
        return runner

    async def drain(self, runner: ReviewRunner):
        while runner._tasks:
            await asyncio.gather(*list(runner._tasks), return_exceptions=True)

    async def test_notifies_after_a_review(self):
        runner = self.runner()
        service.kid_submit(self.conn, self.ex, "x = 1", None)
        runner.start(self.ex)
        await self.drain(runner)
        self.assertEqual(service.get_exercise(self.conn, self.ex).status, Status.AWAITING_PARENT)
        self.assertEqual(self.notified, [self.ex])

    async def test_notifies_after_a_failed_review(self):
        runner = self.runner(FakeReviewer(fail_with=ReviewFailed("busy")))
        service.kid_submit(self.conn, self.ex, "x = 1", None)
        runner.start(self.ex)
        await self.drain(runner)
        self.assertEqual(self.notified, [self.ex])

    async def test_notifies_even_after_an_unexpected_error(self):
        runner = self.runner(FakeReviewer(fail_with=ZeroDivisionError()))
        service.kid_submit(self.conn, self.ex, "x = 1", None)
        with self.assertLogs("coding_teacher.runner", "ERROR"):
            runner.start(self.ex)
            await self.drain(runner)
        self.assertEqual(self.notified, [self.ex])

    async def test_notification_is_retried(self):
        runner = self.runner()
        runner.retry_seconds = 0
        calls = []

        async def flaky(exercise_id):
            calls.append(exercise_id)
            if len(calls) < 3:
                raise RuntimeError("telegram hiccup")

        runner.on_change = flaky
        with self.assertLogs("coding_teacher.runner", "WARNING"):
            runner.changed(self.ex)
            await self.drain(runner)
        self.assertEqual(calls, [self.ex] * 3)

    async def test_a_failing_notification_does_not_break_the_review(self):
        runner = self.runner()
        runner.retry_seconds = 0

        async def broken(_):
            raise RuntimeError("telegram is down")

        runner.on_change = broken
        service.kid_submit(self.conn, self.ex, "x = 1", None)
        with self.assertLogs("coding_teacher.runner", "ERROR"):
            runner.start(self.ex)
            await self.drain(runner)
        self.assertEqual(service.get_exercise(self.conn, self.ex).status, Status.AWAITING_PARENT)

    async def test_changed_notifies(self):
        runner = self.runner()
        runner.changed(self.ex)
        await self.drain(runner)
        self.assertEqual(self.notified, [self.ex])

    async def test_no_channel_is_fine(self):
        runner = ReviewRunner(self.conn, FakeReviewer(), "m", daily_cap=5, ladder=LADDER)
        runner.changed(self.ex)
        await self.drain(runner)

    async def test_resume_unfinished(self):
        reviewer = FakeReviewer()
        runner = self.runner(reviewer)
        service.kid_submit(self.conn, self.ex, "x = 1", None)
        runner.resume_unfinished()
        await self.drain(runner)
        self.assertEqual(len(reviewer.calls), 1)


class NoteTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.conn = memory_db()
        self.addCleanup(self.conn.close)
        self.runner = ReviewRunner(self.conn, FakeReviewer(), "m", daily_cap=5, ladder=LADDER)

    async def drain(self):
        while self.runner._tasks:
            await asyncio.gather(*list(self.runner._tasks), return_exceptions=True)

    async def test_note_reaches_the_parent(self):
        notes = []

        async def on_note(text):
            notes.append(text)

        self.runner.on_note = on_note
        self.runner.note("hello")
        await self.drain()
        self.assertEqual(notes, ["hello"])

    async def test_without_telegram_a_note_does_nothing(self):
        self.runner.note("hello")
        self.assertEqual(self.runner._tasks, set())

    async def test_a_failing_note_is_only_logged(self):
        async def broken(_text):
            raise RuntimeError("network down")

        self.runner.on_note = broken
        with self.assertLogs("coding_teacher.runner", "ERROR"):
            self.runner.note("hello")
            await self.drain()


if __name__ == "__main__":
    unittest.main()

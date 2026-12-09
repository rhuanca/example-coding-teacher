"""Service: AI suggestions for new exercises."""

import asyncio
import unittest

from coding_teacher import service
from tests.support import AIFailed, FakeGenerator, make_suggest, memory_db


class SuggestTest(unittest.TestCase):
    def setUp(self):
        self.conn = memory_db()
        self.addCleanup(self.conn.close)
        self.generator = FakeGenerator()

    def suggest(self, topic="", cap=12, generator=None):
        return asyncio.run(make_suggest(self.conn, generator or self.generator, cap)(topic))

    def test_two_open_drafts_are_kept(self):
        drafts = self.suggest("lists")
        self.assertEqual([d.title for d in drafts], ["Count evens 1", "Longest word 1"])
        self.assertEqual(service.open_drafts(self.conn), drafts)
        self.assertEqual(self.generator.calls[0][2], "lists")

    def test_the_call_is_counted_with_its_tokens(self):
        self.suggest()
        row = self.conn.execute("SELECT kind, model, input_tokens FROM llm_calls").fetchone()
        self.assertEqual(tuple(row), ("generate", "fake-sonnet", 300))
        self.assertEqual(service.llm_calls_today(self.conn), 1)

    def test_cap(self):
        with self.assertRaisesRegex(AIFailed, "daily limit"):
            self.suggest(cap=0)
        self.assertEqual(self.generator.calls, [])

    def test_failure_keeps_no_drafts_but_counts_the_call(self):
        with self.assertRaisesRegex(AIFailed, "busy"):
            self.suggest(generator=FakeGenerator(fail_with=AIFailed("busy")))
        self.assertEqual(service.open_drafts(self.conn), [])
        self.assertEqual(service.llm_calls_today(self.conn), 1)

    def test_the_ai_sees_past_titles_and_recent_messages(self):
        ex = service.create_exercise(self.conn, "Sum a list", "b")
        service.kid_submit(self.conn, ex, "x = 1", None)
        self.conn.execute("UPDATE exercises SET status = 'awaiting_parent' WHERE id = ?", (ex,))
        service.send_feedback(self.conn, ex, ["Rename x.", "Use a function."])
        self.suggest()
        titles, messages, _ = self.generator.calls[0]
        self.assertEqual(titles, ["Sum a list"])
        self.assertEqual(messages, ["Rename x.", "Use a function."])

    def test_one_request_at_a_time(self):
        started = asyncio.Event()
        release = asyncio.Event()

        class SlowGenerator(FakeGenerator):
            async def __call__(self, *args):
                started.set()
                await release.wait()
                return await super().__call__(*args)

        suggest = make_suggest(self.conn, SlowGenerator())

        async def both():
            first = asyncio.create_task(suggest(""))
            await started.wait()
            with self.assertRaisesRegex(AIFailed, "already writing"):
                await suggest("")
            release.set()
            return await first

        self.assertEqual(len(asyncio.run(both())), 2)
        self.assertEqual(service.llm_calls_today(self.conn), 1)
        self.assertEqual(len(service.open_drafts(self.conn)), 2)
        self.assertEqual(len(self.suggest()), 2, "free again afterwards")

    def test_guard_is_released_after_a_failure(self):
        with self.assertRaises(AIFailed):
            self.suggest(generator=FakeGenerator(fail_with=AIFailed("busy")))
        self.assertEqual(len(self.suggest()), 2)

    def test_a_long_wish_reaches_the_ai_whole(self):
        wish = "Trains. " * 140  # 1,120 characters, like the test run's longest
        self.suggest(wish)
        self.assertEqual(self.generator.calls[0][2], wish.strip())

    def test_a_too_long_wish_is_refused_before_any_ai_call(self):
        with self.assertRaises(AIFailed) as e:
            self.suggest("x" * (service.MAX_TOPIC + 1))
        self.assertIn("shorter than", str(e.exception))
        self.assertEqual(self.generator.calls, [])
        self.assertEqual(service.llm_calls_today(self.conn), 0)

    def test_add_as_written(self):
        draft = self.suggest()[0]
        exercise_id = service.add_draft(self.conn, draft.id)
        exercise = service.get_exercise(self.conn, exercise_id)
        self.assertEqual((exercise.title, exercise.body_md), (draft.title, draft.body_md))
        source = self.conn.execute("SELECT source FROM exercises WHERE id = ?",
                                   (exercise_id,)).fetchone()[0]
        self.assertEqual(source, "ai")
        self.assertEqual([d.id for d in service.open_drafts(self.conn)], [draft.id + 1])

    def test_add_with_the_parents_edits(self):
        draft = self.suggest()[0]
        exercise_id = service.add_draft(self.conn, draft.id, " New title ", "New task")
        exercise = service.get_exercise(self.conn, exercise_id)
        self.assertEqual((exercise.title, exercise.body_md), ("New title", "New task"))

    def test_a_draft_is_used_once(self):
        first, second = self.suggest()
        service.add_draft(self.conn, first.id)
        service.discard_draft(self.conn, second.id)
        for action in (service.add_draft, service.discard_draft):
            for draft in (first, second):
                with self.subTest(action=action.__name__, draft=draft.id), \
                        self.assertRaises(service.NotFound):
                    action(self.conn, draft.id)
        self.assertEqual(len(service.list_exercises(self.conn)), 1)


if __name__ == "__main__":
    unittest.main()

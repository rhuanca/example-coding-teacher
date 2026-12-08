import asyncio
import itertools
import unittest
from types import SimpleNamespace

from coding_teacher import bot as botmod
from coding_teacher import service
from coding_teacher.bot import (
    TELEGRAM_API,
    ParentBot,
    Press,
    review_text,
    telegram_bot,
    typing,
)
from coding_teacher.config import Config
from coding_teacher.core import Status
from coding_teacher.runner import ReviewRunner
from tests.support import (
    LADDER,
    AIFailed,
    FakeGenerator,
    FakeReviewer,
    ReviewFailed,
    make_suggest,
    memory_db,
)

PARENT = 1001
STRANGER = 666
DUMMY_TOKEN = "123456:dummy-token-for-tests"


class FakeTelegram:
    """Records what the bot would send to Telegram."""

    def __init__(self, typing_fails: bool = False, typing_hangs: bool = False):
        self.sent: list[tuple] = []
        self.typing_fails = typing_fails
        self.typing_hangs = typing_hangs
        self.ids = itertools.count(1)
        self.last_review_text = ""

    async def send_message(self, chat_id, text, reply_markup=None, disable_notification=False):
        self.sent.append(("message", chat_id, text, reply_markup))
        self.quiet = disable_notification
        if text.startswith("Review ready"):
            self.last_review_text = text
        return SimpleNamespace(message_id=next(self.ids), text=text)

    async def send_document(self, chat_id, document, filename, caption):
        self.sent.append(("document", chat_id, document, filename, caption))

    async def send_chat_action(self, chat_id, action):
        self.sent.append(("typing", chat_id, action))
        if self.typing_hangs:
            await asyncio.Event().wait()
        if self.typing_fails:
            raise RuntimeError("network down")

    def kinds(self):
        return [s[0] for s in self.sent]

    def messages(self):
        return [s[2] for s in self.sent if s[0] == "message"]

    def last_markup(self):
        return next(s[3] for s in reversed(self.sent) if s[0] == "message" and s[3] is not None)


class FakeQuery:
    def __init__(self, data, shown_text, telegram):
        self.data = data
        self.message = SimpleNamespace(text=shown_text)
        self.telegram = telegram
        self.answers: list[str | None] = []
        self.alerts: list[bool] = []
        self.markup_removed = False
        self.edited_text = None
        self.edited_markup = None

    async def answer(self, text=None, show_alert=False):
        self.answers.append(text)
        self.alerts.append(show_alert)

    async def edit_message_reply_markup(self, markup):
        self.markup_removed = markup is None

    async def edit_message_text(self, text, reply_markup=None):
        self.edited_text, self.edited_markup = text, reply_markup
        self.telegram.last_review_text = text


class FakeMessage:
    def __init__(self, text="", reply_to=None):
        self.text = text
        self.reply_to_message = SimpleNamespace(message_id=reply_to) if reply_to else None
        self.replies: list[str] = []

    async def reply_text(self, text):
        self.replies.append(text)


def update(chat_id=PARENT, user_id=None, query=None, message=None):
    return SimpleNamespace(
        effective_chat=SimpleNamespace(id=chat_id),
        effective_user=SimpleNamespace(id=chat_id if user_id is None else user_id),
        callback_query=query,
        message=message,
    )


def labels(markup):
    return [b.text for row in markup.inline_keyboard for b in row]


class BotTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.conn = memory_db()
        self.addCleanup(self.conn.close)
        self.reviewer = FakeReviewer()
        self.runner = ReviewRunner(self.conn, self.reviewer, "m", daily_cap=5, ladder=LADDER)
        self.runner.retry_seconds = 0
        self.telegram = FakeTelegram()
        self.generator = FakeGenerator()
        self.bot = ParentBot(self.conn, self.runner, self.telegram, PARENT, "Dad",
                             public_url="https://teacher.example",
                             suggest=make_suggest(self.conn, self.generator, daily_cap=5))
        self.runner.on_change = self.bot.exercise_changed
        self.ex = service.create_exercise(self.conn, "Sum", "Add numbers.")

    async def drain(self):
        while self.runner._tasks:
            await asyncio.gather(*list(self.runner._tasks), return_exceptions=True)

    async def kid_sends(self, code="x = 1"):
        service.kid_submit(self.conn, self.ex, code, None)
        self.runner.start(self.ex)
        await self.drain()

    def review_id(self):
        return service.latest_review(self.conn, self.ex).id

    async def press(self, action, n=0, chat_id=PARENT, user_id=None, shown=None,
                    review_id=None):
        """Press a button on the review message as the parent currently sees it."""
        data = Press(action, self.ex, review_id or self.review_id(), n).data()
        query = FakeQuery(data, self.telegram.last_review_text if shown is None else shown,
                          self.telegram)
        await self.bot.on_button(update(chat_id, user_id, query=query), None)
        return query

    async def reply_to_prompt(self, text):
        prompt_id = max(self.bot.pending_edits) if self.bot.pending_edits else 999
        message = FakeMessage(text, reply_to=prompt_id)
        await self.bot.on_text(update(message=message), None)
        return message

    def status(self):
        return service.get_exercise(self.conn, self.ex).status


class NotificationTest(BotTestCase):
    async def test_review_ready_sends_code_then_review_with_buttons(self):
        await self.kid_sends("total = 1 + 2\n")
        document = next(s for s in self.telegram.sent if s[0] == "document")
        self.assertEqual(document[2], b"total = 1 + 2\n")
        self.assertTrue(document[3].endswith(".py"))
        text = self.telegram.messages()[-1]
        self.assertIn("Review ready: Sum (round 1 of 2)", text)
        self.assertIn("Kid reads: Put lines 1-3 in a function (1).", text)
        self.assertIn("Kid reads: Rename x to total on line 2 (1).", text)
        self.assertIn("First line (what works well)\nKid reads: Line 3 adds the numbers correctly (1).",
                      text)
        markup = self.telegram.last_markup()
        self.assertEqual(labels(markup), ["Send 2 changes to the kid",
                                          "Edit first line", "Drop first line",
                                          "Edit 1", "Drop 1",
                                          "Edit 2", "Drop 2", "Ask the AI again",
                                          "Mark as done…", "Open in web"])
        self.assertEqual(markup.inline_keyboard[-1][1].url,
                         f"https://teacher.example/parent/exercise/{self.ex}")

    async def test_a_review_with_no_change(self):
        self.runner._review_fn = FakeReviewer(changes=0)
        await self.kid_sends()
        text = self.telegram.messages()[-1]
        self.assertIn("No change: the AI says the code does what the task asks.", text)
        self.assertEqual(labels(self.telegram.last_markup())[:3],
                         ["Send the first line only to the kid", "Edit first line",
                          "Drop first line"])

    async def test_the_step_on_the_path_is_shown(self):
        self.ex = service.create_exercise(self.conn, "Grades", "B", skill_id="elif",
                                          kind="modify", code="print(1)")
        await self.kid_sends()
        self.assertIn("Review ready: Grades (round 1 of 2)\nL2 Decisions · elif",
                      self.telegram.messages()[-1])

    async def test_typing_is_shown_before_sending(self):
        await self.kid_sends()
        self.assertEqual(self.telegram.kinds()[0], "typing")

    async def test_failed_review_message(self):
        self.runner._review_fn = FakeReviewer(fail_with=ReviewFailed("AI is busy."))
        await self.kid_sends()
        self.assertIn("did not work: AI is busy.", self.telegram.messages()[-1])

    async def test_final_version_message(self):
        await self.kid_sends()
        service.send_feedback(self.conn, self.ex, ["a"])
        await self.kid_sends("round 2")
        service.send_feedback(self.conn, self.ex, ["b"])
        service.kid_submit(self.conn, self.ex, "final code", "../final")
        self.runner.changed(self.ex)
        await self.drain()
        self.assertIn("sent the final version", self.telegram.messages()[-1])
        document = [s for s in self.telegram.sent if s[0] == "document"][-1]
        self.assertEqual((document[2], document[3]), (b"final code", "../final.py"))

    async def test_last_round_is_announced(self):
        await self.kid_sends()
        self.assertNotIn("last round", self.telegram.messages()[-1])
        service.send_feedback(self.conn, self.ex, ["a"])
        await self.kid_sends("round 2")
        self.assertIn("(round 2 of 2, last round)", self.telegram.messages()[-1])
        self.assertEqual(labels(self.telegram.last_markup())[0], "Send 2 changes (last round)")


class TypingTest(unittest.IsolatedAsyncioTestCase):
    async def test_typing_failure_never_breaks_the_work(self):
        telegram = FakeTelegram(typing_fails=True)
        async with typing(telegram, PARENT):
            done = True
        self.assertTrue(done)
        self.assertEqual(telegram.kinds(), ["typing"])

    async def test_a_hanging_typing_call_never_blocks_the_work(self):
        telegram = FakeTelegram(typing_hangs=True)

        async def work():
            async with typing(telegram, PARENT):
                await telegram.send_message(PARENT, "the real reply")

        await asyncio.wait_for(work(), timeout=1)
        self.assertEqual(telegram.messages(), ["the real reply"])

    async def test_typing_repeats_during_long_work(self):
        telegram = FakeTelegram()
        original = botmod.TYPING_EVERY_SECONDS
        botmod.TYPING_EVERY_SECONDS = 0.01
        self.addCleanup(setattr, botmod, "TYPING_EVERY_SECONDS", original)
        async with typing(telegram, PARENT):
            await asyncio.sleep(0.05)
        self.assertGreaterEqual(telegram.kinds().count("typing"), 2)


class PictureLabelTest(BotTestCase):
    async def test_the_review_says_which_change_has_a_picture(self):
        self.reviewer.aid = {"kind": "trace", "columns": ["n"], "rows": [["1"]]}
        await self.kid_sends()
        text = self.telegram.last_review_text
        self.assertEqual(text.count("With a picture: value table"), 1)
        await self.press("drop", n=1)
        self.assertNotIn("With a picture", self.telegram.last_review_text,
                         "a dropped change sends no picture")


class ButtonTest(BotTestCase):
    async def asyncSetUp(self):
        await self.kid_sends()

    async def test_send_as_drafted(self):
        query = await self.press("send")
        self.assertEqual(self.status(), Status.FEEDBACK_SENT)
        self.assertTrue(query.markup_removed)
        feedback = service.feedback_for(self.conn, self.ex)[0]
        self.assertEqual(feedback.changes, ["Put lines 1-3 in a function (1).",
                                            "Rename x to total on line 2 (1)."])
        self.assertIn("Sent to the kid", self.telegram.messages()[-1])

    async def test_edit_then_send(self):
        query = await self.press("edit", n=2)
        self.assertTrue(query.markup_removed, "the old message loses its buttons")
        self.assertIn("Now the kid reads: Rename x to total", self.telegram.messages()[-1])
        await self.reply_to_prompt("  On line 2, call x total.  ")
        self.assertEqual(self.bot.pending_edits, {})
        self.assertIn("Kid reads: On line 2, call x total.", self.telegram.last_review_text)
        await self.press("send")
        changes = service.feedback_for(self.conn, self.ex)[0].changes
        self.assertEqual(changes[1], "On line 2, call x total.")
        action = self.conn.execute("SELECT parent_action FROM feedback").fetchone()[0]
        self.assertEqual(action, "edited")

    async def test_cancel_keeps_the_text(self):
        await self.press("edit", n=1)
        message = FakeMessage("/cancel")
        await self.bot.on_cancel(update(message=message), None)
        self.assertEqual(message.replies, ["Kept as it was."])
        self.assertEqual(self.bot.pending_edits, {})
        self.assertIn("Kid reads: Put lines 1-3 in a function (1).",
                      self.telegram.last_review_text)

    async def test_text_that_is_not_a_reply_is_not_an_edit(self):
        await self.press("edit", n=1)
        message = FakeMessage("just chatting")  # not a reply to the prompt
        await self.bot.on_text(update(message=message), None)
        self.assertIn("press an Edit button", message.replies[0])
        self.assertEqual(len(self.bot.pending_edits), 1)

    async def test_each_prompt_edits_its_own_exercise(self):
        other = service.create_exercise(self.conn, "Other", "B")
        service.kid_submit(self.conn, other, "y = 2", None)
        self.runner.start(other)
        await self.drain()
        other_review_text = self.telegram.last_review_text
        # Edit 1 on "Sum" first, then Edit 2 on "Other".
        sum_text = self.telegram.messages()[0]  # Sum's review, before Other's
        await self.press("edit", n=1, shown=sum_text)
        sum_prompt = max(self.bot.pending_edits)
        query = FakeQuery(Press("edit", other, service.latest_review(self.conn, other).id,
                                2).data(), other_review_text, self.telegram)
        await self.bot.on_button(update(query=query), None)
        # Answering the first prompt changes Sum's change 1, not Other's change 2.
        await self.bot.on_text(update(message=FakeMessage("for sum", reply_to=sum_prompt)), None)
        self.assertEqual(self.bot.drafts[self.review_id()][1], "for sum")
        other_drafts = self.bot.drafts[service.latest_review(self.conn, other).id]
        self.assertNotIn("for sum", other_drafts)

    async def test_drop_and_bring_back(self):
        query = await self.press("drop", n=1)
        self.assertIn("Kid reads: (dropped, was: Put lines 1-3", query.edited_text)
        self.assertEqual(labels(query.edited_markup)[3:5], ["Edit 1", "Bring back 1"])
        self.assertEqual(labels(query.edited_markup)[0], "Send 1 change to the kid")
        query = await self.press("drop", n=1)
        self.assertIn("Kid reads: Put lines 1-3 in a function (1).", query.edited_text)

    async def test_drop_one_then_send(self):
        await self.press("drop", n=1)
        await self.press("send")
        self.assertEqual(service.feedback_for(self.conn, self.ex)[0].changes,
                         ["Rename x to total on line 2 (1)."])

    async def test_drop_both_changes_sends_the_first_line_only(self):
        await self.press("drop", n=1)
        query = await self.press("drop", n=2)
        self.assertEqual(labels(query.edited_markup)[0], "Send the first line only to the kid")
        await self.press("send")
        feedback = service.feedback_for(self.conn, self.ex)[0]
        self.assertEqual((feedback.praise, feedback.changes),
                         ("Line 3 adds the numbers correctly (1).", []))

    async def test_drop_everything_hides_send(self):
        for n in (0, 1, 2):
            query = await self.press("drop", n=n)
        self.assertNotIn("Send", " ".join(labels(query.edited_markup)))

    async def test_edit_the_first_line_then_send(self):
        await self.press("edit", n=0)
        self.assertIn("Send the new text for the first line", self.telegram.messages()[-1])
        await self.reply_to_prompt("Line 3 works.")
        self.assertIn("Kid reads: Line 3 works.", self.telegram.last_review_text)
        await self.press("send")
        self.assertEqual(service.feedback_for(self.conn, self.ex)[0].praise, "Line 3 works.")
        self.assertTrue(self.telegram.messages()[-1].startswith(
            "Sent to the kid (Sum):\nLine 3 works.\nChange 1 of 2:"))

    async def test_drop_and_bring_back_the_first_line(self):
        query = await self.press("drop", n=0)
        self.assertIn("Kid reads: (dropped, was: Line 3 adds", query.edited_text)
        query = await self.press("drop", n=0)
        self.assertIn("Kid reads: Line 3 adds the numbers correctly (1).", query.edited_text)

    async def test_out_of_date_message_never_sends(self):
        # The parent edited change 2; the old message (with the old text) is pressed.
        old_text = self.telegram.last_review_text
        await self.press("edit", n=2)
        await self.reply_to_prompt("new words")
        query = await self.press("send", shown=old_text)
        self.assertIn("out of date", query.answers[-1])
        self.assertEqual(self.status(), Status.AWAITING_PARENT)
        self.assertIn("Kid reads: new words", self.telegram.last_review_text)

    async def test_after_a_restart_an_edited_message_cannot_send(self):
        await self.press("drop", n=1)
        shown = self.telegram.last_review_text  # says change 1 is dropped
        self.bot.drafts.clear()  # what a restart does
        query = await self.press("send", shown=shown)
        self.assertIn("out of date", query.answers[-1])
        self.assertEqual(service.feedback_for(self.conn, self.ex), [])

    async def test_ask_again_starts_a_new_review(self):
        old = self.review_id()
        query = await self.press("again")
        self.assertTrue(query.markup_removed)
        self.assertIn("(2 of 5 AI reviews used today)", self.telegram.messages()[-1])
        await self.drain()
        self.assertEqual(len(self.reviewer.calls), 2)
        self.assertNotEqual(self.review_id(), old)
        self.assertIn("Review ready", self.telegram.messages()[-1])

    async def test_ask_again_refused_at_the_cap(self):
        self.runner.daily_cap = 1  # the first review used it
        query = await self.press("again")
        self.assertEqual(query.answers, ["No AI reviews left today (1 of 1 used)."])
        self.assertEqual(self.status(), Status.AWAITING_PARENT)

    async def test_mark_done_needs_confirmation(self):
        await self.press("done")
        self.assertEqual(self.status(), Status.AWAITING_PARENT, "not done before confirming")
        self.assertIn("cannot be undone", self.telegram.messages()[-1])
        await self.press("done_yes")
        self.assertEqual(self.status(), Status.DONE)

    async def test_old_buttons_explain_and_disappear(self):
        service.send_feedback(self.conn, self.ex, ["sent from the web"])
        for action in ["send", "edit", "drop", "again"]:
            with self.subTest(action=action):
                query = await self.press(action, n=1)
                self.assertEqual(query.answers[-1], "Already sent to the kid.")
                self.assertTrue(query.markup_removed)
        self.assertEqual(len(service.feedback_for(self.conn, self.ex)), 1)
        self.assertEqual(self.status(), Status.FEEDBACK_SENT)

    async def test_newer_review_explained(self):
        old = self.review_id()
        await self.press("again")
        await self.drain()
        query = await self.press("send", review_id=old)
        self.assertEqual(query.answers[-1],
                         "A newer review replaced this one. See the latest message.")

    async def test_edit_reply_after_review_closed(self):
        await self.press("edit", n=1)
        service.mark_done(self.conn, self.ex)
        message = await self.reply_to_prompt("late text")
        self.assertEqual(message.replies[-1], "This exercise is finished.")

    async def test_bad_change_number(self):
        query = await self.press("drop", n=3)
        self.assertIn("does not work", query.answers[-1])

    async def test_garbage_button(self):
        query = FakeQuery("nonsense", "", self.telegram)
        await self.bot.on_button(update(query=query), None)
        self.assertIn("does not work", query.answers[-1])


class OnOwnTest(BotTestCase):
    """Phase C: finishing a Make-it asks "solved on his own?"."""

    def setUp(self):
        super().setUp()
        self.ex = service.create_exercise(self.conn, "Grades", "Write it.", skill_id="elif")

    async def test_mark_done_asks_with_the_guess_marked(self):
        await self.kid_sends()
        await self.press("done")
        self.assertIn("Did he solve it on his own?", self.telegram.messages()[-1])
        self.assertEqual(labels(self.telegram.last_markup()),
                         ["Done: on his own (suggested)", "Done: he needed help"])
        query = await self.press("done_own", n=0)
        exercise = service.get_exercise(self.conn, self.ex)
        self.assertEqual((exercise.status, exercise.on_own), (Status.DONE, False))
        self.assertEqual(query.edited_text, "Marked as done: Grades (he needed help)")

    async def test_the_plain_done_button_does_not_skip_the_question(self):
        await self.kid_sends()
        query = await self.press("done_yes")
        self.assertIn("does not work", query.answers[-1])
        self.assertEqual(self.status(), Status.AWAITING_PARENT)

    async def test_final_version_asks(self):
        await self.kid_sends()
        service.send_feedback(self.conn, self.ex, ["a"])
        await self.kid_sends("round 2")
        service.send_feedback(self.conn, self.ex, ["b"])
        service.kid_submit(self.conn, self.ex, "final", None)
        self.runner.changed(self.ex)
        await self.drain()
        self.assertIn("Did he solve it on his own?", self.telegram.messages()[-1])
        self.assertEqual(labels(self.telegram.last_markup()),
                         ["On his own", "He needed help (suggested)"])
        query = FakeQuery(Press("own", self.ex, 0, 1).data(), "", self.telegram)
        await self.bot.on_button(update(query=query), None)
        self.assertTrue(service.get_exercise(self.conn, self.ex).on_own)
        self.assertIn("solved on his own", query.edited_text)

    async def test_own_button_on_an_open_exercise_does_nothing(self):
        query = FakeQuery(Press("own", self.ex, 0, 1).data(), "", self.telegram)
        await self.bot.on_button(update(query=query), None)
        self.assertIn("does not work", query.answers[-1])
        self.assertIsNone(service.get_exercise(self.conn, self.ex).on_own)


class AnsweredKindsTest(BotTestCase):
    """Phase D: the parent hears quietly how a Predict or Order-the-lines went."""

    PROGRAM = "a = 1\nb = 2\nprint(a + b)"

    async def answered(self, kind, act):
        self.ex = service.create_exercise(self.conn, "Puzzle", "B", skill_id="elif", kind=kind,
                                          code=self.PROGRAM, answer="3")
        act()
        self.runner.changed(self.ex)
        await self.drain()
        return self.telegram.messages()[-1]

    async def test_predict_same(self):
        text = await self.answered(
            "predict", lambda: service.submit_prediction(self.conn, self.ex, "3"))
        self.assertEqual(text, "Puzzle (Predict): the kid's answer is the same as what Python prints")
        self.assertTrue(self.telegram.quiet)
        self.assertNotIn("document", self.telegram.kinds())

    async def test_predict_different(self):
        text = await self.answered(
            "predict", lambda: service.submit_prediction(self.conn, self.ex, "4"))
        self.assertIn("different from what Python prints. The first difference is on line 1.",
                      text)

    async def test_order_solved(self):
        text = await self.answered(
            "parsons", lambda: service.check_order(self.conn, self.ex, [0, 1, 2]))
        self.assertEqual(text, "Puzzle (Order the lines): all lines in place after 1 try.")

    async def test_order_shown(self):
        def three_tries():
            for _ in range(3):
                service.check_order(self.conn, self.ex, [2, 1, 0])
        text = await self.answered("parsons", three_tries)
        self.assertEqual(text, "Puzzle (Order the lines): 1 of 3 lines in place after 3 tries; "
                               "the page then showed him the order.")

    async def test_note_is_quiet(self):
        await self.bot.note("Moved to tomorrow.")
        self.assertEqual(self.telegram.messages()[-1], "Moved to tomorrow.")
        self.assertTrue(self.telegram.quiet)


class StrangerTest(BotTestCase):
    async def asyncSetUp(self):
        await self.kid_sends()

    async def assert_ignored(self, chat_id, user_id):
        before = len(self.telegram.sent)
        query = await self.press("send", chat_id=chat_id, user_id=user_id)
        self.assertEqual(query.answers, [])
        self.assertEqual(self.status(), Status.AWAITING_PARENT)
        message = FakeMessage("/today")
        for handler in (self.bot.on_today, self.bot.on_text, self.bot.on_help,
                        self.bot.on_cancel):
            await handler(update(chat_id, user_id, message=message), None)
        self.assertEqual(message.replies, [])
        self.assertEqual(len(self.telegram.sent), before)

    async def test_strangers_are_ignored(self):
        await self.assert_ignored(STRANGER, STRANGER)

    async def test_someone_else_in_the_parents_chat_is_ignored(self):
        await self.assert_ignored(PARENT, STRANGER)

    async def test_the_parent_in_another_chat_is_ignored(self):
        await self.assert_ignored(-100555, PARENT)


class TodayTest(BotTestCase):
    async def test_today_lists_steps_and_brings_back_open_reviews(self):
        await self.kid_sends()
        sent = service.create_exercise(self.conn, "Vowels", "Count vowels.")
        service.kid_submit(self.conn, sent, "v = 1", None)
        self.runner.start(sent)
        await self.drain()
        service.send_feedback(self.conn, sent, ["Rename v."])
        before = len(self.telegram.messages())
        message = FakeMessage()
        await self.bot.on_today(update(message=message), None)
        self.assertEqual(message.replies[0],
                         "- Sum: Ready for you · round 1 of 2\n"
                         "- Vowels: Kid is fixing · round 1 of 2 · sent, not seen yet")
        self.assertEqual(len(self.telegram.messages()), before + 1)
        self.assertIn("Review ready: Sum", self.telegram.messages()[-1])


class SuggestionTest(BotTestCase):
    async def new(self, text="/new"):
        message = FakeMessage(text)
        await self.bot.on_new(update(message=message), None)
        return message

    async def press_draft(self, action, draft_id, chat_id=PARENT):
        query = FakeQuery(Press(action, draft_id, 0).data(), "", self.telegram)
        await self.bot.on_button(update(chat_id, query=query), None)
        return query

    async def test_new_shows_typing_then_two_suggestions(self):
        await self.new("/new loops with if")
        self.assertEqual(self.generator.calls[0][2], "loops with if")
        self.assertEqual(self.telegram.kinds()[0], "typing")
        texts = self.telegram.messages()
        self.assertTrue(texts[0].startswith("Suggestion 1 of 2: Count evens 1"))
        self.assertIn("Why (only you see this): Practises loops (1).", texts[0])
        self.assertEqual(labels(self.telegram.last_markup()),
                         ["Add for the kid", "Discard", "Edit in web"])

    async def test_a_suggestion_shows_its_step_program_and_answer(self):
        await self.new()
        text = self.telegram.messages()[0]
        self.assertIn("Count evens 1\nL1 Basics · print and input · Predict\n", text)
        self.assertIn("The program that comes with it:\ntotal = 0", text)
        self.assertIn("What it prints (only you see this):\n3", text)

    async def test_failure_is_told(self):
        self.generator.fail_with = AIFailed("The AI service is busy.")
        message = await self.new()
        self.assertEqual(message.replies, ["The AI service is busy."])

    async def test_add_and_discard(self):
        await self.new()
        first, second = service.open_drafts(self.conn)
        query = await self.press_draft("draft_add", first.id)
        self.assertEqual(query.answers, ["Added."])
        self.assertTrue(query.markup_removed)
        self.assertEqual(service.list_exercises(self.conn)[0].title, "Count evens 1")
        query = await self.press_draft("draft_drop", second.id)
        self.assertEqual(query.edited_text, "Discarded: Longest word 1")
        self.assertEqual(service.open_drafts(self.conn), [])

    async def test_used_suggestion_does_nothing(self):
        await self.new()
        draft = service.open_drafts(self.conn)[0]
        service.add_draft(self.conn, draft.id, "Edited on the web", "text")
        for action in ("draft_add", "draft_drop"):
            query = await self.press_draft(action, draft.id)
            self.assertEqual(query.answers, ["This suggestion was already added or discarded."])
        titles = [e.title for e in service.list_exercises(self.conn)]
        self.assertEqual(titles, ["Edited on the web", "Sum"], "added once, from the web")

    async def test_strangers_cannot_ask_or_add(self):
        message = FakeMessage("/new")
        await self.bot.on_new(update(STRANGER, message=message), None)
        self.assertEqual((message.replies, self.generator.calls), ([], []))
        await self.new()
        draft = service.open_drafts(self.conn)[0]
        query = await self.press_draft("draft_add", draft.id, chat_id=STRANGER)
        self.assertEqual(query.answers, [])
        self.assertEqual([e.title for e in service.list_exercises(self.conn)], ["Sum"])

    async def test_today_mentions_and_resends_waiting_suggestions(self):
        await self.new()
        before = len(self.telegram.messages())
        message = FakeMessage("/today")
        await self.bot.on_today(update(message=message), None)
        self.assertIn("AI suggestions waiting for you: 2", message.replies[0])
        self.assertEqual(len(self.telegram.messages()), before + 2)


class StartupTest(unittest.IsolatedAsyncioTestCase):
    async def test_web_app_keeps_running_when_telegram_fails(self):
        class BrokenApplication:
            updater = SimpleNamespace(running=False)
            running = False

            async def initialize(self):
                raise RuntimeError("wrong token")

            async def shutdown(self):
                pass

        conn = memory_db()
        self.addCleanup(conn.close)
        parent_bot = ParentBot(conn, ReviewRunner(conn, FakeReviewer(), "m", 5, LADDER),
                               FakeTelegram(), PARENT, "Dad")
        parent_bot.application = BrokenApplication()
        with self.assertLogs("coding_teacher.bot", "ERROR"):
            async with parent_bot.running():
                ran = True
        self.assertTrue(ran)


class PressTest(unittest.TestCase):
    def test_round_trip(self):
        press = Press("done_yes", 123456, 7890123, 2)
        self.assertEqual(Press.parse(press.data()), press)
        self.assertLessEqual(len(press.data().encode()), 64, "Telegram's callback data limit")

    def test_garbage(self):
        for data in [None, "", "a:b:c:d", "send:1:2"]:
            self.assertIsNone(Press.parse(data))


class TextTest(unittest.TestCase):
    def test_long_text_is_cut_to_telegram_limit(self):
        exercise = service.Exercise(1, "T", "B", Status.AWAITING_PARENT, 1, "2026-12-06")
        suggestion = {"category": "logic", "line_hint": "1", "why_for_parent": "w" * 3000,
                      "draft_for_kid": "d"}
        review = service.StoredReview(1, "ready", "s" * 3000, [suggestion, suggestion], None,
                                      praise="p")
        self.assertLessEqual(len(review_text(exercise, review, ["p", "a", "b"])), 4096)


class CredentialTest(unittest.TestCase):
    """The bot token may only go to Telegram's API."""

    def test_the_one_client_factory_is_pinned(self):
        self.assertEqual(telegram_bot(DUMMY_TOKEN).base_url, TELEGRAM_API + DUMMY_TOKEN)
        self.assertEqual(TELEGRAM_API, "https://api.telegram.org/bot")

    def test_the_running_bot_uses_it(self):
        config = Config(db_path=":memory:", session_secret="s" * 40,
                        telegram_token=DUMMY_TOKEN, telegram_parent_chat_id=PARENT)
        conn = memory_db()
        self.addCleanup(conn.close)
        parent_bot = ParentBot.create(config, conn, ReviewRunner(conn, FakeReviewer(), "m", 5, LADDER),
                                      make_suggest(conn, FakeGenerator()))
        self.assertEqual(parent_bot.application.bot.base_url, TELEGRAM_API + DUMMY_TOKEN)

    def test_setup_command_uses_it(self):
        made_with = []

        class FakeClient:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def get_updates(self, timeout):
                return []

        def fake_factory(token):
            made_with.append(token)
            return FakeClient()

        original = botmod.telegram_bot
        botmod.telegram_bot = fake_factory
        self.addCleanup(setattr, botmod, "telegram_bot", original)
        self.assertEqual(asyncio.run(botmod.recent_chats(DUMMY_TOKEN)), [])
        self.assertEqual(made_with, [DUMMY_TOKEN])


if __name__ == "__main__":
    unittest.main()

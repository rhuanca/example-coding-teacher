"""Telegram bot for the parent.

Pushes "review ready" messages (the kid's code as a .py file, then the AI's
first line and up to two changes, with buttons), lets the parent send, edit,
drop, ask again or mark done, answers /today, and /new asks the AI for two new exercises. It talks only to the parent; everything else is
ignored. Messages are plain text: no Markdown, so code and AI text need no
escaping.

Safety rule: what the parent sees is what the kid gets. A Send, Edit or Drop
press acts only if the message it was pressed on still shows the current text;
otherwise nothing happens and the current version is sent again.
"""

import asyncio
import contextlib
import logging
import sqlite3
from dataclasses import dataclass

from telegram import ForceReply, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ExtBot,
    MessageHandler,
    filters,
)

from coding_teacher import core, curriculum, service, visuals
from coding_teacher.config import Config
from coding_teacher.core import MAX_ROUNDS, Status
from coding_teacher.reviewer import AIFailed
from coding_teacher.runner import ReviewRunner

log = logging.getLogger(__name__)

# The token goes only here. Pinned, so nothing in the environment can redirect it.
TELEGRAM_API = "https://api.telegram.org/bot"
MAX_TEXT = 4000  # Telegram's limit is 4096 characters
TYPING_EVERY_SECONDS = 4  # "typing…" disappears after about 5 seconds
WAS_LENGTH = 60

HELP = (
    "I send you each AI review when it is ready: first the kid's code as a file, then "
    "the AI's first line (what works well) and up to two changes.\n\n"
    '"Why" is only for you. "Kid reads" is exactly what the kid sees, under "Message from '
    '{parent_name}". Edit or drop any part, then press Send.\n\n'
    "/today lists today's exercises.\n/cancel stops an edit and keeps the text.\n"
    "/new asks the AI for 2 new exercises. Add a topic if you like: /new lists"
)


def telegram_bot(token: str) -> ExtBot:
    """The only place a Telegram client is made, so the token's destination is fixed."""
    return ExtBot(token, base_url=TELEGRAM_API)


@dataclass(frozen=True)
class Press:
    """What a button press asks for. Encoded in the button's callback data."""

    action: str  # send | edit | drop | again | done | done_yes | done_own | own |
    #              draft_add | draft_drop
    exercise_id: int  # for draft_add and draft_drop: the draft's id
    review_id: int
    n: int = 0  # edit and drop: 0 the first line, 1 or 2 a change; done_own and own: 1 yes, 0 no

    def data(self) -> str:
        return f"{self.action}:{self.exercise_id}:{self.review_id}:{self.n}"

    @classmethod
    def parse(cls, data: str | None) -> "Press | None":
        try:
            action, exercise_id, review_id, n = (data or "").split(":")
            return cls(action, int(exercise_id), int(review_id), int(n))
        except ValueError:
            return None


@contextlib.asynccontextmanager
async def typing(bot, chat_id: int):
    """Show "typing…" while the block runs.

    It runs beside the work and never blocks it, and its own failures are
    ignored: it is only a sign that the bot is busy.
    """

    async def keep_typing():
        while True:
            with contextlib.suppress(Exception):
                await bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
            await asyncio.sleep(TYPING_EVERY_SECONDS)

    task = asyncio.create_task(keep_typing())
    await asyncio.sleep(0)  # let the first "typing…" start before the work does
    try:
        yield
    finally:
        task.cancel()


def answer_summary(exercise: service.Exercise) -> str:
    """What the parent reads when the kid finished a Predict or Order-the-lines exercise."""
    if exercise.kind == "predict":
        result = service.prediction_result(exercise)
        if result is None:
            return f"{exercise.title}: the kid answered."
        if result.same:
            how = "the same as what Python prints"
        else:
            how = f"different from what Python prints. {result.hint}"
        return f"{exercise.title} (Predict): the kid's answer is {how}"
    puzzle = service.puzzle(exercise)
    tries = len(puzzle.tries)
    if puzzle.solved:
        return (f"{exercise.title} (Order the lines): all lines in place after "
                f"{tries} {'try' if tries == 1 else 'tries'}.")
    return (f"{exercise.title} (Order the lines): {puzzle.in_place} of {len(puzzle.lines)} "
            f"lines in place after {tries} tries; the page then showed him the order.")


def review_text(exercise: service.Exercise, review: service.StoredReview,
                drafts: list[str], label: str = "") -> str:
    """`drafts`: what the kid will read: [first line, change 1, change 2...]."""
    last = exercise.round >= MAX_ROUNDS
    round_text = f"round {exercise.round} of {MAX_ROUNDS}" + (", last round" if last else "")
    lines = [f"Review ready: {exercise.title} ({round_text})"]
    if label:
        lines.append(label)
    lines += ["", review.parent_summary or "", "", "First line (what works well)"]
    if drafts[0]:
        lines.append(f"Kid reads: {drafts[0]}")
    else:
        lines.append(f"Kid reads: (dropped, was: {_short(review.praise)})")
    if not review.suggestions:
        lines += ["", "No change: the AI says the code does what the task asks."]
    for i, (suggestion, draft) in enumerate(zip(review.suggestions, drafts[1:], strict=True), 1):
        if draft:
            reads = f"Kid reads: {draft}"
        else:
            reads = f"Kid reads: (dropped, was: {_short(suggestion['draft_for_kid'])})"
        lines += [
            "",
            f"Change {i} · {suggestion['category']} · {suggestion['line_hint']}",
            f"Why: {suggestion['why_for_parent']}",
            reads,
        ]
        if suggestion.get("aid") and draft:
            lines.append(f"With a picture: {visuals.LABELS[suggestion['aid']['kind']]} "
                         "(to leave it out, send from the web page)")
    lines.append("")
    if last:
        lines.append("After this, the kid's next code finishes the exercise. "
                     "It will not be reviewed.")
    lines.append("Ask the AI again uses one of today's AI reviews and replaces your edits.")
    return _fit("\n".join(lines))


def review_buttons(exercise: service.Exercise, review_id: int, drafts: list[str],
                   public_url: str | None) -> InlineKeyboardMarkup:
    def button(label: str, action: str, n: int = 0) -> InlineKeyboardButton:
        return InlineKeyboardButton(label, callback_data=Press(action, exercise.id, review_id,
                                                               n).data())

    rows = []
    count = sum(1 for d in drafts[1:] if d)
    if count or drafts[0]:
        label = (f"Send {count} change{'s' if count > 1 else ''}" if count
                 else "Send the first line only")
        label += " (last round)" if exercise.round >= MAX_ROUNDS else " to the kid"
        rows.append([button(label, "send")])
    for n, draft in enumerate(drafts):
        name = "first line" if n == 0 else str(n)
        rows.append([button(f"Edit {name}", "edit", n),
                     button(f"Drop {name}" if draft else f"Bring back {name}", "drop", n)])
    rows.append([button("Ask the AI again", "again")])
    last_row = [button("Mark as done…", "done")]
    if public_url:
        last_row.append(InlineKeyboardButton(
            "Open in web", url=f"{public_url}/parent/exercise/{exercise.id}"))
    rows.append(last_row)
    return InlineKeyboardMarkup(rows)


class ParentBot:
    def __init__(self, conn: sqlite3.Connection, runner: ReviewRunner, bot, chat_id: int,
                 parent_name: str, public_url: str | None = None,
                 suggest: service.Suggest | None = None):
        self.conn = conn
        self.suggest = suggest
        self.runner = runner
        self.bot = bot
        self.chat_id = chat_id
        self.parent_name = parent_name
        self.public_url = public_url
        # The texts for the kid while the parent edits them, by review id. Kept in
        # memory: after a restart they start again from the AI's drafts, and the
        # "what you see is what you send" check stops any old message from sending.
        self.drafts: dict[int, list[str]] = {}
        # Edit prompts waiting for an answer: prompt message id -> (exercise, review, n).
        self.pending_edits: dict[int, tuple[int, int, int]] = {}
        self.application = None

    @classmethod
    def create(cls, config: Config, conn: sqlite3.Connection, runner: ReviewRunner,
               suggest: service.Suggest) -> "ParentBot":
        application = ApplicationBuilder().bot(telegram_bot(config.telegram_token)).build()
        self = cls(conn, runner, application.bot, config.telegram_parent_chat_id,
                   config.parent_name, config.public_url, suggest)
        self.application = application
        only_parent = filters.Chat(chat_id=self.chat_id) & filters.User(user_id=self.chat_id)
        application.add_handler(CommandHandler(["start", "help"], self.on_help,
                                               filters=only_parent))
        application.add_handler(CommandHandler("today", self.on_today, filters=only_parent))
        application.add_handler(CommandHandler("cancel", self.on_cancel, filters=only_parent))
        application.add_handler(CommandHandler("new", self.on_new, filters=only_parent))
        application.add_handler(CallbackQueryHandler(self.on_button))  # checked inside
        application.add_handler(MessageHandler(only_parent & filters.TEXT & ~filters.COMMAND,
                                               self.on_text))
        application.add_error_handler(self.on_error)
        return self

    @contextlib.asynccontextmanager
    async def running(self):
        """Poll Telegram while the web app runs.

        If Telegram cannot be reached or the token is wrong, the web app still
        runs: only the Telegram messages are missing.
        """
        app = self.application
        started = False
        try:
            await app.initialize()
            await app.start()
            await app.updater.start_polling(
                drop_pending_updates=True, allowed_updates=["message", "callback_query"]
            )
            started = True
            log.info("Telegram bot is running")
        except Exception:
            log.exception("Telegram bot could not start. The web app runs without it.")
            await self._stop_quietly()
        try:
            yield
        finally:
            if started:
                await self._stop_quietly()

    async def _stop_quietly(self) -> None:
        app = self.application
        if app.updater and app.updater.running:
            with contextlib.suppress(Exception):
                await app.updater.stop()
        if app.running:
            with contextlib.suppress(Exception):
                await app.stop()
        with contextlib.suppress(Exception):
            await app.shutdown()

    # ---------- messages the bot sends by itself ----------

    async def exercise_changed(self, exercise_id: int) -> None:
        """Called by the review runner: tell the parent what happened."""
        exercise = service.get_exercise(self.conn, exercise_id)
        if exercise.status is Status.AWAITING_PARENT:
            await self.send_review(exercise, with_code=True)
        elif exercise.status is Status.REVIEW_FAILED:
            review = service.latest_review(self.conn, exercise_id)
            markup = InlineKeyboardMarkup([[
                InlineKeyboardButton("Try the review again", callback_data=Press(
                    "again", exercise_id, review.id).data()),
                InlineKeyboardButton("Mark as done…", callback_data=Press(
                    "done", exercise_id, review.id).data()),
            ]])
            await self.bot.send_message(
                self.chat_id, f"The review of {exercise.title} did not work: {review.error}",
                reply_markup=markup)
        elif exercise.status is Status.DONE and exercise.answered:
            await self.bot.send_message(self.chat_id, answer_summary(exercise),
                                        disable_notification=True)
        elif exercise.status is Status.DONE:
            async with typing(self.bot, self.chat_id):
                await self._send_code(exercise, "Final code")
                text = f"{exercise.title}: the kid sent the final version. The exercise is finished."
                markup = None
                if service.asks_on_own(exercise):
                    text += "\n\nDid he solve it on his own?"
                    markup = self._on_own_buttons(exercise, "own", 0)
                await self.bot.send_message(self.chat_id, text, reply_markup=markup)

    async def note(self, text: str) -> None:
        """A message that needs no action: sent without a sound."""
        await self.bot.send_message(self.chat_id, _fit(text), disable_notification=True)

    def _on_own_buttons(self, exercise: service.Exercise, action: str,
                        review_id: int) -> InlineKeyboardMarkup:
        """Yes / No, with the pre-filled answer marked "(suggested)"."""
        guess = service.on_own_guess(self.conn, exercise)
        prefix = "Done: " if action == "done_own" else ""
        yes = f"{prefix}on his own" + (" (suggested)" if guess else "")
        no = f"{prefix}he needed help" + ("" if guess else " (suggested)")
        return InlineKeyboardMarkup([[
            InlineKeyboardButton(yes[0].upper() + yes[1:], callback_data=Press(
                action, exercise.id, review_id, 1).data()),
            InlineKeyboardButton(no[0].upper() + no[1:], callback_data=Press(
                action, exercise.id, review_id, 0).data()),
        ]])

    def _label(self, item) -> str:
        return curriculum.step_label(self.runner.ladder, item.skill_id, item.kind,
                                     item.is_review, item.project_level, item.milestone)

    async def send_review(self, exercise: service.Exercise, with_code: bool) -> None:
        review = service.latest_review(self.conn, exercise.id)
        drafts = self._drafts(review)
        async with typing(self.bot, self.chat_id):
            if with_code:
                await self._send_code(exercise, f"Code, round {exercise.round} of {MAX_ROUNDS}")
            await self.bot.send_message(
                self.chat_id,
                review_text(exercise, review, drafts, self._label(exercise)),
                reply_markup=review_buttons(exercise, review.id, drafts, self.public_url),
            )

    # ---------- commands and text ----------

    async def on_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if self._from_parent(update):
            await update.message.reply_text(HELP.format(parent_name=self.parent_name))

    async def on_today(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._from_parent(update):
            return
        exercises = service.kid_today(self.conn)
        drafts = service.open_drafts(self.conn)
        lines = [] if exercises else ["No exercises today. /new asks the AI for some."]
        for e in exercises:
            step = service.PARENT_LABELS[e.status]
            if 0 < e.round <= MAX_ROUNDS:
                step += f" · round {e.round} of {MAX_ROUNDS}"
            if e.status is Status.FEEDBACK_SENT:
                feedback = service.feedback_for(self.conn, e.id)
                step += " · sent, seen" if feedback and feedback[-1].seen else " · sent, not seen yet"
            label = self._label(e)
            lines.append(f"- {e.title}{f' [{label}]' if label else ''}: {step}")
        if drafts:
            lines.append(f"- AI suggestions waiting for you: {len(drafts)}")
        await update.message.reply_text(_fit("\n".join(lines)))
        for e in exercises:  # bring back the reviews that wait for the parent
            if e.status is Status.AWAITING_PARENT:
                await self.send_review(e, with_code=False)
        for i, d in enumerate(drafts, 1):
            await self.send_draft(d, i, len(drafts))

    async def on_new(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._from_parent(update):
            return
        if self.suggest is None:
            await update.message.reply_text("Suggestions are not set up.")
            return
        topic = (update.message.text or "").partition(" ")[2].strip()
        async with typing(self.bot, self.chat_id):  # the AI can take up to a minute
            try:
                drafts = await self.suggest(topic)
            except AIFailed as e:
                await update.message.reply_text(str(e))
                return
        for i, d in enumerate(drafts, 1):
            await self.send_draft(d, i, len(drafts))

    async def send_draft(self, draft: service.Draft, n: int, count: int) -> None:
        label = self._label(draft)
        text = f"Suggestion {n} of {count}: {draft.title}\n"
        if label:
            text += f"{label}\n"
        text += f"\n{draft.body_md}\n\n"
        if draft.code:
            text += f"The program that comes with it:\n{draft.code}\n\n"
        if draft.answer:
            what = "The bug" if draft.kind == "fix" else "What it prints"
            text += f"{what} (only you see this):\n{draft.answer}\n\n"
        text += f"Why (only you see this): {draft.note}"
        row = [
            InlineKeyboardButton("Add for the kid", callback_data=Press("draft_add", draft.id,
                                                                        0).data()),
            InlineKeyboardButton("Discard", callback_data=Press("draft_drop", draft.id, 0).data()),
        ]
        rows = [row]
        if self.public_url:
            rows.append([InlineKeyboardButton("Edit in web", url=f"{self.public_url}/parent#suggestions")])
        await self.bot.send_message(self.chat_id, _fit(text), reply_markup=InlineKeyboardMarkup(rows))

    async def on_cancel(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._from_parent(update):
            return
        if not self.pending_edits:
            await update.message.reply_text("Nothing to cancel.")
            return
        pending = list(self.pending_edits.values())
        self.pending_edits.clear()
        await update.message.reply_text("Kept as it was.")
        for exercise_id, review_id in {(e, r) for e, r, _ in pending}:
            exercise = self._open_review(exercise_id, review_id)
            if exercise:
                await self.send_review(exercise, with_code=False)

    async def on_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._from_parent(update):
            return
        replied_to = update.message.reply_to_message
        key = replied_to.message_id if replied_to else None
        if key not in self.pending_edits:
            await update.message.reply_text(
                "To change what the kid reads, press an Edit button under the review first. "
                "/today lists today's exercises.")
            return
        exercise_id, review_id, n = self.pending_edits.pop(key)
        exercise = self._open_review(exercise_id, review_id)
        if exercise is None:
            await update.message.reply_text(self._stale_reason(exercise_id, review_id))
            return
        review = service.latest_review(self.conn, exercise_id)
        self._drafts(review)[n] = update.message.text.strip()
        await self.send_review(exercise, with_code=False)

    async def on_error(self, update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        log.error("telegram handler failed", exc_info=context.error)

    # ---------- button presses ----------

    async def on_button(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if not self._from_parent(update):
            return
        press = Press.parse(query.data)
        actions = {
            "send": self._press_send,
            "edit": self._press_edit,
            "drop": self._press_drop,
            "again": self._press_again,
            "done": self._press_done,
            "done_yes": self._press_done_yes,
            "done_own": self._press_done_yes,
            "own": self._press_own,
            "draft_add": self._press_draft_add,
            "draft_drop": self._press_draft_drop,
        }
        if press is None or press.action not in actions:
            await query.answer("This button does not work any more.")
            return
        await actions[press.action](query, press)

    async def _press_send(self, query, press: Press) -> None:
        exercise, review = await self._shown_review(query, press)
        if exercise is None:
            return
        praise, *changes = self._drafts(review)
        try:
            service.send_feedback(self.conn, exercise.id, changes, praise)
        except ValueError:
            await query.answer("Everything is dropped. Bring something back, or mark as done.",
                               show_alert=True)
            return
        self.drafts.pop(review.id, None)
        sent = [c for c in changes if c.strip()]
        await query.answer("Sent.")
        await query.edit_message_reply_markup(None)
        listing = [praise.strip()] if praise.strip() else []
        listing += [f"Change {i} of {len(sent)}: {c}" for i, c in enumerate(sent, 1)]
        await self.bot.send_message(self.chat_id, _fit(f"Sent to the kid ({exercise.title}):\n"
                                                       + "\n".join(listing)))

    async def _press_edit(self, query, press: Press) -> None:
        exercise, review = await self._shown_review(query, press)
        if exercise is None:
            return
        current = self._drafts(review)[press.n]
        await query.answer()
        # This message is replaced by a new one after the edit; take its buttons away.
        await query.edit_message_reply_markup(None)
        prompt = await self.bot.send_message(
            self.chat_id,
            f"Now the kid reads: {current or '(dropped)'}\n\n"
            f"Send the new text for {'the first line' if press.n == 0 else f'change {press.n}'} "
            f"({exercise.title}). "
            "Send /cancel to keep it.",
            reply_markup=ForceReply(input_field_placeholder="What the kid reads"),
        )
        self.pending_edits[prompt.message_id] = (exercise.id, review.id, press.n)

    async def _press_drop(self, query, press: Press) -> None:
        exercise, review = await self._shown_review(query, press)
        if exercise is None:
            return
        drafts = self._drafts(review)
        name = "The first line" if press.n == 0 else f"Change {press.n}"
        if drafts[press.n]:
            drafts[press.n] = ""
            await query.answer(f"{name} dropped.")
        else:
            drafts[press.n] = (review.praise if press.n == 0
                               else review.suggestions[press.n - 1]["draft_for_kid"])
            await query.answer(f"{name} is back.")
        await query.edit_message_text(
            review_text(exercise, review, drafts, self._label(exercise)),
            reply_markup=review_buttons(exercise, review.id, drafts, self.public_url),
        )

    async def _press_again(self, query, press: Press) -> None:
        exercise = await self._open_or_explain(query, press, Status.AWAITING_PARENT,
                                               Status.REVIEW_FAILED)
        if exercise is None:
            return
        used = service.llm_calls_today(self.conn)
        if not core.can_call_llm(used, self.runner.daily_cap):
            await query.answer(f"No AI reviews left today ({used} of {self.runner.daily_cap} "
                               "used).", show_alert=True)
            return
        service.request_review_again(self.conn, exercise.id)
        self.runner.start(exercise.id)
        await query.answer("A new review has started.")
        await query.edit_message_reply_markup(None)
        await self.bot.send_message(
            self.chat_id,
            f"A new review of {exercise.title} has started ({used + 1} of "
            f"{self.runner.daily_cap} AI reviews used today). I will send it when it is ready.")

    async def _press_done(self, query, press: Press) -> None:
        exercise = await self._open_or_explain(query, press, Status.AWAITING_PARENT,
                                               Status.REVIEW_FAILED, Status.FEEDBACK_SENT)
        if exercise is None:
            return
        await query.answer()
        text = (f'Mark {exercise.title} as done? The kid sees "Finished. Well done." and cannot '
                "send more code. This cannot be undone.")
        if service.asks_on_own(exercise):
            markup = self._on_own_buttons(exercise, "done_own", press.review_id)
            text += "\n\nDid he solve it on his own?"
        else:
            markup = InlineKeyboardMarkup([[InlineKeyboardButton(
                "Yes, mark as done", callback_data=Press("done_yes", exercise.id,
                                                         press.review_id).data())]])
        await self.bot.send_message(self.chat_id, text, reply_markup=markup)

    async def _press_done_yes(self, query, press: Press) -> None:
        exercise = await self._open_or_explain(query, press, Status.AWAITING_PARENT,
                                               Status.REVIEW_FAILED, Status.FEEDBACK_SENT)
        if exercise is None:
            return
        if service.asks_on_own(exercise) and press.action != "done_own":
            await query.answer("This button does not work any more.")
            return
        service.mark_done(self.conn, exercise.id)
        text = f"Marked as done: {exercise.title}"
        if press.action == "done_own":
            service.set_on_own(self.conn, exercise.id, press.n == 1)
            text += " (on his own)" if press.n == 1 else " (he needed help)"
        await query.answer("Marked as done.")
        await query.edit_message_text(text)

    async def _press_own(self, query, press: Press) -> None:
        try:
            service.set_on_own(self.conn, press.exercise_id, press.n == 1)
        except (ValueError, service.NotFound):
            await query.answer("This button does not work any more.")
            return
        exercise = service.get_exercise(self.conn, press.exercise_id)
        await query.answer("Saved.")
        await query.edit_message_text(
            f"{exercise.title}: {'solved on his own' if press.n == 1 else 'he needed help'}. "
            "You can change it on the exercise page.")

    async def _press_draft_add(self, query, press: Press) -> None:
        try:
            draft = service.get_open_draft(self.conn, press.exercise_id)
            service.add_draft(self.conn, draft.id)
        except service.NotFound:
            await self._draft_gone(query)
            return
        await query.answer("Added.")
        await query.edit_message_reply_markup(None)
        await self.bot.send_message(self.chat_id, f'Added "{draft.title}". The kid can see it now.')

    async def _press_draft_drop(self, query, press: Press) -> None:
        try:
            draft = service.discard_draft(self.conn, press.exercise_id)
        except service.NotFound:
            await self._draft_gone(query)
            return
        await query.answer("Discarded.")
        await query.edit_message_text(f"Discarded: {draft.title}")

    async def _draft_gone(self, query) -> None:
        await query.answer("This suggestion was already added or discarded.")
        with contextlib.suppress(Exception):
            await query.edit_message_reply_markup(None)

    # ---------- checks ----------

    def _from_parent(self, update: Update) -> bool:
        """Only the parent's private chat: the chat and the sender must both be the parent."""
        chat, user = update.effective_chat, update.effective_user
        return (chat is not None and user is not None
                and chat.id == self.chat_id and user.id == self.chat_id)

    async def _open_or_explain(self, query, press: Press,
                               *statuses: Status) -> service.Exercise | None:
        """The exercise if the button still applies; otherwise say why and remove the buttons."""
        exercise = self._open_review(press.exercise_id, press.review_id, *statuses)
        if exercise is None:
            await query.answer(self._stale_reason(press.exercise_id, press.review_id))
            with contextlib.suppress(Exception):
                await query.edit_message_reply_markup(None)
        return exercise

    async def _shown_review(self, query, press: Press):
        """For Send, Edit and Drop: (exercise, review) only if the message pressed on
        still shows exactly the current text. Otherwise nothing happens, and the
        current version is sent as a new message."""
        exercise = await self._open_or_explain(query, press)
        if exercise is None:
            return None, None
        review = service.latest_review(self.conn, exercise.id)
        drafts = self._drafts(review)
        if not 0 <= press.n < len(drafts) and press.action != "send":
            await query.answer("This button does not work any more.")
            return None, None
        shown = (getattr(query.message, "text", None) or "").strip()
        if shown != review_text(exercise, review, drafts, self._label(exercise)).strip():
            await query.answer("This message is out of date, so nothing happened. "
                               "The current version is below.", show_alert=True)
            with contextlib.suppress(Exception):
                await query.edit_message_reply_markup(None)
            await self.send_review(exercise, with_code=False)
            return None, None
        return exercise, review

    def _open_review(self, exercise_id: int, review_id: int,
                     *statuses: Status) -> service.Exercise | None:
        """The exercise, if this button's review is still the latest and the step allows it."""
        statuses = statuses or (Status.AWAITING_PARENT,)
        try:
            exercise = service.get_exercise(self.conn, exercise_id)
        except service.NotFound:
            return None
        review = service.latest_review(self.conn, exercise_id)
        if exercise.status not in statuses or review is None or review.id != review_id:
            return None
        return exercise

    def _stale_reason(self, exercise_id: int, review_id: int) -> str:
        try:
            exercise = service.get_exercise(self.conn, exercise_id)
        except service.NotFound:
            return "This exercise does not exist any more."
        review = service.latest_review(self.conn, exercise_id)
        if exercise.status is Status.DONE:
            return "This exercise is finished."
        if exercise.status is Status.REVIEWING:
            return "The AI is reviewing again. I will send the new review."
        if review is not None and review.id != review_id:
            return "A newer review replaced this one. See the latest message."
        if exercise.status is Status.FEEDBACK_SENT:
            return "Already sent to the kid."
        return "This review is not open any more."

    def _drafts(self, review: service.StoredReview) -> list[str]:
        """What the kid will read: [first line, change 1, change 2...], as edited so far."""
        if review.id not in self.drafts:
            self.drafts[review.id] = [review.praise] + [s["draft_for_kid"]
                                                       for s in review.suggestions]
        return self.drafts[review.id]

    async def _send_code(self, exercise: service.Exercise, caption: str) -> None:
        submission = service.submissions_for(self.conn, exercise.id)[-1]
        filename = submission.filename or f"exercise-{exercise.id}-round-{submission.round}"
        if not filename.endswith(".py"):
            filename += ".py"
        await self.bot.send_document(
            self.chat_id, document=submission.code.encode(), filename=filename,
            caption=f"{exercise.title}: {caption}",
        )


async def recent_chats(token: str) -> list[tuple[int, str]]:
    """Chats that recently wrote to the bot: (chat id, name). For setup only."""
    async with telegram_bot(token) as bot:
        updates = await bot.get_updates(timeout=0)
    chats = {}
    for u in updates:
        if u.effective_chat:
            chat = u.effective_chat
            chats[chat.id] = chat.full_name or chat.title or ""
    return sorted(chats.items())


def _short(text: str) -> str:
    return text if len(text) <= WAS_LENGTH else text[: WAS_LENGTH - 1] + "…"


def _fit(text: str) -> str:
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 1] + "…"

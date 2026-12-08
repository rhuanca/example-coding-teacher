"""Runs reviews in the background and tells the parent's channel when something changed.

Used by the web app (kid submits, parent asks again) and the Telegram bot
(parent asks again). All work happens on the one asyncio event loop.
"""

import asyncio
import logging
import sqlite3
from collections.abc import Awaitable, Callable

from coding_teacher import curriculum, service

log = logging.getLogger(__name__)

# Called with an exercise id after a review ends or the kid sends the final version.
OnChange = Callable[[int], Awaitable[None]]
# Called with a short note for the parent that needs no action ("moved to tomorrow").
OnNote = Callable[[str], Awaitable[None]]

NOTIFY_ATTEMPTS = 3


class ReviewRunner:
    def __init__(self, conn: sqlite3.Connection, review_fn: service.ReviewFn, model: str,
                 daily_cap: int, ladder: curriculum.Ladder):
        self._conn = conn
        self.ladder = ladder  # also read by the Telegram bot
        self._review_fn = review_fn
        self._model = model
        self.daily_cap = daily_cap
        self._tasks: set[asyncio.Task] = set()
        self.on_change: OnChange | None = None  # set by the Telegram bot, if there is one
        self.on_note: OnNote | None = None  # likewise
        self.retry_seconds = 10.0

    def start(self, exercise_id: int) -> None:
        """Start reviewing an exercise that is in `reviewing`. Returns at once."""
        self._spawn(self._review(exercise_id))

    def changed(self, exercise_id: int) -> None:
        """Tell the parent's channel about a change that did not come from a review."""
        self._spawn(self._notify(exercise_id))

    def note(self, text: str) -> None:
        """Tell the parent's channel something quietly. Returns at once."""
        if self.on_note is not None:
            self._spawn(self._send_note(text))

    async def _send_note(self, text: str) -> None:
        try:
            await self.on_note(text)
        except Exception:
            log.exception("could not send a note to the parent")

    def resume_unfinished(self) -> None:
        """After a restart, start the reviews that were cut off."""
        for exercise_id in service.exercises_needing_review(self._conn):
            self.start(exercise_id)

    async def _review(self, exercise_id: int) -> None:
        try:
            await service.run_review(
                self._conn, self._review_fn, exercise_id, self._model, self.daily_cap,
                self.ladder,
            )
        finally:
            await self._notify(exercise_id)

    async def _notify(self, exercise_id: int) -> None:
        if self.on_change is None:
            return
        for attempt in range(1, NOTIFY_ATTEMPTS + 1):
            try:
                await self.on_change(exercise_id)
                return
            except Exception:
                # A failed notification never breaks a review; the web page still works.
                if attempt == NOTIFY_ATTEMPTS:
                    log.exception("could not notify the parent about exercise %s", exercise_id)
                else:
                    log.warning("notifying the parent failed (try %s), trying again", attempt)
                    await asyncio.sleep(self.retry_seconds)

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._finished)

    def _finished(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("review task failed", exc_info=task.exception())

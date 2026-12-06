"""Login state, role checks, CSRF and login throttling for the web app."""

import hmac
import secrets
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator

from fastapi import HTTPException, Request
from starlette.datastructures import FormData

MAX_FAILURES = 5
LOCK_SECONDS = 15 * 60


class LoginThrottle:
    """Refuses a username after MAX_FAILURES wrong passwords within LOCK_SECONDS.

    In memory: the app runs as one process, and a restart clearing it is fine.
    """

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def is_locked(self, username: str) -> bool:
        failures = self._failures.get(username)
        if failures is None:
            return False
        while failures and self._clock() - failures[0] > LOCK_SECONDS:
            failures.popleft()
        if not failures:
            del self._failures[username]  # unknown names must not pile up in memory
            return False
        return len(failures) >= MAX_FAILURES

    def record_failure(self, username: str) -> None:
        self._failures[username].append(self._clock())

    def reset(self, username: str) -> None:
        self._failures.pop(username, None)


def log_in(request: Request, user_id: int, role: str) -> None:
    request.session.clear()
    request.session.update(user_id=user_id, role=role, csrf=secrets.token_urlsafe(32))


def csrf_token(request: Request) -> str:
    if "csrf" not in request.session:
        request.session["csrf"] = secrets.token_urlsafe(32)
    return request.session["csrf"]


async def checked_form(request: Request) -> AsyncIterator[FormData]:
    """Dependency for every POST: the form, after its CSRF token is verified.

    Closes the form (and any uploaded file) when the request is finished.
    """
    form = await request.form()
    try:
        expected = request.session.get("csrf", "")
        sent = form.get("_csrf", "")
        if not expected or not isinstance(sent, str) or not hmac.compare_digest(sent, expected):
            raise HTTPException(status_code=403, detail="The form expired. Go back and try again.")
        yield form
    finally:
        await form.close()


def require_role(role: str):
    """Dependency factory: the logged-in user must have `role`."""

    def dependency(request: Request) -> int:
        if "user_id" not in request.session:
            raise HTTPException(status_code=303, headers={"Location": "/login"})
        if request.session.get("role") != role:
            raise HTTPException(status_code=403, detail="This page is not for you.")
        return request.session["user_id"]

    return dependency

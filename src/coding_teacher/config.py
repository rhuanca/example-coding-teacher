"""Settings, read once from the environment at startup."""

import os
from dataclasses import dataclass


class ConfigError(Exception):
    """A required setting is missing or invalid."""


@dataclass(frozen=True)
class Config:
    db_path: str
    session_secret: str
    review_model: str = "claude-opus-5-5"
    generate_model: str = "claude-sonnet-5-5"
    daily_llm_cap: int = 12
    parent_name: str = "Dad"
    max_code_bytes: int = 20_000
    # Off only for plain-http local development; behind Cloudflare it is https.
    secure_cookies: bool = True
    # Telegram is optional: both set, or neither.
    telegram_token: str | None = None
    telegram_parent_chat_id: int | None = None
    # Public address of the web app, for "Open in web" links in Telegram.
    public_url: str | None = None

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Config":
        env = os.environ if env is None else env
        secret = env.get("TEACHER_SESSION_SECRET", "")
        if len(secret) < 32:
            raise ConfigError(
                "TEACHER_SESSION_SECRET must be set to at least 32 random characters "
                '(e.g. python -c "import secrets; print(secrets.token_urlsafe(48))")'
            )
        try:
            cap = int(env.get("TEACHER_DAILY_LLM_CAP", cls.daily_llm_cap))
        except ValueError as e:
            raise ConfigError("TEACHER_DAILY_LLM_CAP must be a whole number") from e
        token = env.get("TELEGRAM_BOT_TOKEN") or None
        chat = env.get("TELEGRAM_PARENT_CHAT_ID") or None
        if bool(token) != bool(chat):
            raise ConfigError(
                "Set both TELEGRAM_BOT_TOKEN and TELEGRAM_PARENT_CHAT_ID, or neither "
                "(`teacher telegram-chat-id` shows your chat id)."
            )
        try:
            chat_id = int(chat) if chat else None
        except ValueError as e:
            raise ConfigError("TELEGRAM_PARENT_CHAT_ID must be a number") from e
        if chat_id is not None and chat_id <= 0:
            # Group chats have negative ids; the bot must talk to the parent alone.
            raise ConfigError("TELEGRAM_PARENT_CHAT_ID must be your own (positive) chat id, "
                              "not a group")
        public_url = (env.get("TEACHER_PUBLIC_URL") or "").rstrip("/") or None
        if public_url and not public_url.startswith("https://"):
            raise ConfigError("TEACHER_PUBLIC_URL must start with https://")
        return cls(
            db_path=env.get("TEACHER_DB", "teacher.db"),
            session_secret=secret,
            review_model=env.get("TEACHER_REVIEW_MODEL", cls.review_model),
            generate_model=env.get("TEACHER_GENERATE_MODEL", cls.generate_model),
            daily_llm_cap=cap,
            parent_name=env.get("TEACHER_PARENT_NAME", cls.parent_name),
            secure_cookies=env.get("TEACHER_INSECURE_COOKIES", "") != "1",
            telegram_token=token,
            telegram_parent_chat_id=chat_id,
            public_url=public_url,
        )

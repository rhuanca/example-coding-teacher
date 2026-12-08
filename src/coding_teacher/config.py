"""Settings, read once from the environment at startup."""

import os
import re
from dataclasses import dataclass
from urllib.parse import urlsplit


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
    # What the kid reads while his code waits for the parent ("" for the default).
    waiting_text: str = ""
    max_code_bytes: int = 20_000
    # Off only for plain-http local development; behind Cloudflare it is https.
    secure_cookies: bool = True
    # Telegram is optional: both set, or neither.
    telegram_token: str | None = None
    telegram_parent_chat_id: int | None = None
    # Public address of the web app, for "Open in web" links in Telegram. When
    # set, requests must also be addressed to its host (or to this machine).
    public_url: str | None = None
    # Cloudflare Access: both set, or neither. When set, every request must
    # carry a valid Access assertion for this application.
    access_team_domain: str | None = None  # bare, such as myteam.cloudflareaccess.com
    access_audience: str | None = None  # the application's AUD tag

    @property
    def kid_waiting_text(self) -> str:
        return self.waiting_text or (f"{self.parent_name} is looking at your code. "
                                     "You do not need to do anything now.")

    @property
    def allowed_hosts(self) -> list[str] | None:
        """Hosts the app answers to, or None for any (local development)."""
        if not self.public_url:
            return None
        return [urlsplit(self.public_url).hostname, "127.0.0.1", "localhost"]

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
        team = (env.get("TEACHER_ACCESS_TEAM_DOMAIN") or "").strip() or None
        audience = (env.get("TEACHER_ACCESS_AUD") or "").strip() or None
        if bool(team) != bool(audience):
            raise ConfigError("Set both TEACHER_ACCESS_TEAM_DOMAIN and TEACHER_ACCESS_AUD, or "
                              "neither: half of the pair would lock everyone out.")
        if team and not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", team):
            raise ConfigError("TEACHER_ACCESS_TEAM_DOMAIN must be the bare team domain, such as "
                              "myteam.cloudflareaccess.com (no https://, no dots at the ends, "
                              "no slash).")
        return cls(
            db_path=env.get("TEACHER_DB", "teacher.db"),
            session_secret=secret,
            review_model=env.get("TEACHER_REVIEW_MODEL", cls.review_model),
            generate_model=env.get("TEACHER_GENERATE_MODEL", cls.generate_model),
            daily_llm_cap=cap,
            parent_name=env.get("TEACHER_PARENT_NAME", cls.parent_name),
            waiting_text=env.get("TEACHER_WAITING_TEXT", "").strip(),
            secure_cookies=env.get("TEACHER_INSECURE_COOKIES", "") != "1",
            telegram_token=token,
            telegram_parent_chat_id=chat_id,
            public_url=public_url,
            access_team_domain=team,
            access_audience=audience,
        )

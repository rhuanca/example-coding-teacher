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
    daily_llm_cap: int = 12
    parent_name: str = "Dad"
    max_code_bytes: int = 20_000
    # Off only for plain-http local development; behind Cloudflare it is https.
    secure_cookies: bool = True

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
        return cls(
            db_path=env.get("TEACHER_DB", "teacher.db"),
            session_secret=secret,
            review_model=env.get("TEACHER_REVIEW_MODEL", cls.review_model),
            daily_llm_cap=cap,
            parent_name=env.get("TEACHER_PARENT_NAME", cls.parent_name),
            secure_cookies=env.get("TEACHER_INSECURE_COOKIES", "") != "1",
        )

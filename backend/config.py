"""Environment-driven configuration for NexusOS backend (no hardcoded secrets)."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()

_EPHEMERAL_DEV_KEY = secrets.token_urlsafe(48)


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    env: str
    database_url: str
    secret_key: str
    session_ttl_hours: int
    cors_origins: tuple[str, ...]
    enforce_https: bool
    cookie_secure: bool
    trust_proxy_headers: bool
    ollama_model: str


def get_settings() -> Settings:
    env = os.getenv("NEXUS_ENV", "development").strip().lower()
    raw_secret = os.getenv("NEXUS_SECRET_KEY", "").strip()
    if env == "production":
        if not raw_secret or raw_secret.startswith("CHANGE_ME") or len(raw_secret) < 32:
            raise RuntimeError(
                "NEXUS_SECRET_KEY must be set to a random value of at least 32 characters in production."
            )
        secret_key = raw_secret
    else:
        secret_key = raw_secret if (raw_secret and not raw_secret.startswith("CHANGE_ME")) else _EPHEMERAL_DEV_KEY

    raw_origins = os.getenv("NEXUS_CORS_ORIGINS", "http://localhost:3000")
    origins = tuple(o.strip() for o in raw_origins.split(",") if o.strip() and o.strip() != "*")
    if not origins:
        origins = ("http://localhost:3000",)

    enforce_https = _as_bool(os.getenv("NEXUS_ENFORCE_HTTPS"), default=(env == "production"))
    cookie_secure = _as_bool(os.getenv("NEXUS_COOKIE_SECURE"), default=enforce_https)
    trust_proxy = _as_bool(os.getenv("NEXUS_TRUST_PROXY_HEADERS"), default=True)

    return Settings(
        env=env,
        database_url=os.getenv("NEXUS_DATABASE_URL", "sqlite:///./nexus.db"),
        secret_key=secret_key,
        session_ttl_hours=max(1, int(os.getenv("NEXUS_SESSION_TTL_HOURS", "12"))),
        cors_origins=origins,
        enforce_https=enforce_https,
        cookie_secure=cookie_secure,
        trust_proxy_headers=trust_proxy,
        ollama_model=os.getenv("NEXUS_OLLAMA_MODEL", "qwen2.5-coder:1.5b"),
    )

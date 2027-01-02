"""Environment-driven configuration for NexusOS backend (no hardcoded secrets)."""
from __future__ import annotations
import os
import secrets
from dataclasses import dataclass
from dotenv import load_dotenv
load_dotenv()
_EPHEMERAL_DEV_KEY = secrets.token_urlsafe(48)
DEFAULT_SESSION_TTL_HOURS = 8
DEFAULT_RECEIVING_SESSION_TTL_HOURS = 4
DEFAULT_IDLE_TIMEOUT_MINUTES = 120
DEFAULT_RECEIVING_IDLE_TIMEOUT_MINUTES = 30
def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}
def _pos_int(env_key: str, default: int) -> int:
    raw = os.getenv(env_key)
    if raw is None or not raw.strip():
        return default
    return max(1, int(raw.strip()))
@dataclass(frozen=True)
class Settings:
    env: str
    database_url: str
    secret_key: str
    session_ttl_hours: int
    role_session_ttl_hours: dict[str, int]
    session_idle_timeout_minutes: int
    role_idle_timeout_minutes: dict[str, int]
    cors_origins: tuple[str, ...]
    enforce_https: bool
    cookie_secure: bool
    trust_proxy_headers: bool
    trusted_proxy_socket_path: str | None
    ollama_model: str
    def ttl_hours_for_role(self, role: str) -> int:
        return self.role_session_ttl_hours.get(role, self.session_ttl_hours)
    def idle_timeout_minutes_for_role(self, role: str) -> int:
        return self.role_idle_timeout_minutes.get(role, self.session_idle_timeout_minutes)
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
    # This legacy switch is retained for deployment compatibility, but has no effect
    # unless the request arrives on the exact configured Unix-domain socket below.
    trust_proxy = _as_bool(os.getenv("NEXUS_TRUST_PROXY_HEADERS"), default=False)
    socket_path = os.getenv("NEXUS_TRUSTED_PROXY_SOCKET_PATH", "").strip() or None
    base_ttl = _pos_int("NEXUS_SESSION_TTL_HOURS", DEFAULT_SESSION_TTL_HOURS)
    receiving_ttl_default = min(base_ttl, DEFAULT_RECEIVING_SESSION_TTL_HOURS)
    role_ttls: dict[str, int] = {
        "owner": _pos_int("NEXUS_SESSION_TTL_OWNER_HOURS", base_ttl),
        "dispatcher": _pos_int("NEXUS_SESSION_TTL_DISPATCHER_HOURS", base_ttl),
        "viewer": _pos_int("NEXUS_SESSION_TTL_VIEWER_HOURS", base_ttl),
        "receiving": _pos_int(
            "NEXUS_SESSION_TTL_RECEIVING_HOURS",
            _pos_int("NEXUS_RECEIVING_SESSION_TTL_HOURS", receiving_ttl_default),
        ),
    }
    base_idle = _pos_int("NEXUS_SESSION_IDLE_TIMEOUT_MINUTES", DEFAULT_IDLE_TIMEOUT_MINUTES)
    receiving_idle_default = min(base_idle, DEFAULT_RECEIVING_IDLE_TIMEOUT_MINUTES)
    role_idles: dict[str, int] = {
        "owner": _pos_int("NEXUS_SESSION_IDLE_TIMEOUT_OWNER_MINUTES", base_idle),
        "dispatcher": _pos_int("NEXUS_SESSION_IDLE_TIMEOUT_DISPATCHER_MINUTES", base_idle),
        "viewer": _pos_int("NEXUS_SESSION_IDLE_TIMEOUT_VIEWER_MINUTES", base_idle),
        "receiving": _pos_int(
            "NEXUS_SESSION_IDLE_TIMEOUT_RECEIVING_MINUTES",
            _pos_int("NEXUS_RECEIVING_IDLE_TIMEOUT_MINUTES", receiving_idle_default),
        ),
    }
    return Settings(
        env=env,
        database_url=os.getenv("NEXUS_DATABASE_URL", "sqlite:///./nexus.db"),
        secret_key=secret_key,
        session_ttl_hours=base_ttl,
        role_session_ttl_hours=role_ttls,
        session_idle_timeout_minutes=base_idle,
        role_idle_timeout_minutes=role_idles,
        cors_origins=origins,
        enforce_https=enforce_https,
        cookie_secure=cookie_secure,
        trust_proxy_headers=trust_proxy,
        trusted_proxy_socket_path=socket_path,
        ollama_model=os.getenv("NEXUS_OLLAMA_MODEL", "qwen2.5-coder:1.5b"),
    )

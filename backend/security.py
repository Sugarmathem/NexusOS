"""Authentication, Argon2id password hashing, server-side sessions, and RBAC."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from typing import Callable

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
import bcrypt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from config import get_settings
from database import User, UserSession, get_db, utcnow

VALID_ROLES = ("owner", "dispatcher", "receiving", "viewer")
SESSION_COOKIE_NAME = "nexus_session"

_argon2 = PasswordHasher()


def hash_password(password: str) -> str:
    """Hash a password with Argon2id. Rejects empty or short passwords."""
    if not password or len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    return _argon2.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a password against an Argon2id or bcrypt hash."""
    if not password or not password_hash:
        return False
    if password_hash.startswith("$argon2"):
        try:
            return _argon2.verify(password_hash, password)
        except (VerifyMismatchError, InvalidHashError):
            return False
    if password_hash.startswith(("$2a$", "$2b$", "$2y$")):
        try:
            return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
        except ValueError:
            return False
    return False


def hash_session_token(raw_token: str) -> str:
    """Store only the SHA-256 digest of opaque session tokens in the database."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_session(
    db: Session,
    user: User,
    *,
    ttl_hours: int | None = None,
    device_label: str | None = None,
    now: datetime | None = None,
) -> tuple[str, UserSession]:
    """Create a server-side expiring session; returns (raw_token, UserSession)."""
    current = now or utcnow()
    hours = ttl_hours if ttl_hours is not None else get_settings().session_ttl_hours
    raw_token = secrets.token_urlsafe(32)
    sess = UserSession(
        token_hash=hash_session_token(raw_token),
        user_id=user.id,
        tenant_id=user.tenant_id,
        created_at=current.isoformat(),
        expires_at=(current + timedelta(hours=hours)).isoformat(),
        device_label=device_label,
    )
    db.add(sess)
    db.flush()
    return raw_token, sess


def revoke_session(db: Session, raw_token: str, now: datetime | None = None) -> bool:
    token_hash = hash_session_token(raw_token)
    sess = db.query(UserSession).filter(UserSession.token_hash == token_hash).first()
    if sess is None or sess.revoked_at is not None:
        return False
    sess.revoked_at = (now or utcnow()).isoformat()
    db.flush()
    return True


def extract_session_token(request: Request) -> str | None:
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token:
        return cookie_token.strip()
    return None


def _parse_iso(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Authenticate the caller via server-side session (Bearer token or HttpOnly cookie)."""
    raw_token = extract_session_token(request)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token_hash = hash_session_token(raw_token)
    sess = db.query(UserSession).filter(UserSession.token_hash == token_hash).first()
    if sess is None or sess.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked session.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if _parse_iso(sess.expires_at) <= utcnow():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(User).filter(User.id == sess.user_id, User.tenant_id == sess.tenant_id).first()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account inactive or unavailable.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    request.state.session_id = sess.id
    request.state.raw_token = raw_token
    request.state.tenant_id = user.tenant_id
    request.state.user_id = user.id
    request.state.user_role = user.role
    return user


def require_roles(*allowed_roles: str) -> Callable[[User], User]:
    """Dependency enforcing server-side role checks (returns 403 for wrong role, never 401)."""
    invalid = set(allowed_roles) - set(VALID_ROLES)
    if invalid:
        raise ValueError(f"Unknown roles configured: {sorted(invalid)}")
    allowed = frozenset(allowed_roles)

    def _checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{current_user.role}' is not permitted for this action.",
            )
        return current_user

    return _checker

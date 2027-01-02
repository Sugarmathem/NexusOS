"""Authentication, Argon2id password hashing, server-side sessions, and RBAC."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import ipaddress
import secrets
from typing import Callable

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
import bcrypt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from audit import append_audit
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


def is_trusted_proxy_request(request: Request) -> bool:
    """Trust forwarding only on the exact configured absolute ASGI Unix socket (port is None)."""
    cfg = get_settings()
    expected = cfg.trusted_proxy_socket_path
    if not cfg.trust_proxy_headers or not expected or not expected.startswith("/"):
        return False
    server = request.scope.get("server")
    return (
        isinstance(server, (tuple, list))
        and len(server) >= 2
        and server[0] == expected
        and server[1] is None
    )

def _valid_ip(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return None

def extract_client_ip(request: Request) -> str | None:
    """Resolve client IP; only one valid CF header on the explicit UDS is trusted."""
    if is_trusted_proxy_request(request):
        values = [v.decode("latin-1") for k,v in request.scope.get("headers",[]) if k.lower()==b"cf-connecting-ip"]
        return _valid_ip(values[0]) if len(values)==1 else None
    if request.client and request.client.host:
        return _valid_ip(str(request.client.host)) or str(request.client.host)[:64]
    return None

def extract_device_label(request: Request, explicit: str | None = None) -> str | None:
    """Resolve a human-readable device label from request body, X-Device-Label, or User-Agent."""
    if explicit and explicit.strip():
        return explicit.strip()[:128]
    hdr = request.headers.get("x-device-label", "").strip()
    if hdr:
        return hdr[:128]
    ua = request.headers.get("user-agent", "").strip()
    if ua:
        return ua[:128]
    return None


def create_session(
    db: Session,
    user: User,
    *,
    ttl_hours: int | None = None,
    device_label: str | None = None,
    client_ip: str | None = None,
    now: datetime | None = None,
) -> tuple[str, UserSession]:
    """Create a server-side expiring session using role-scoped TTL; returns (raw_token, UserSession)."""
    current = now or utcnow()
    cfg = get_settings()
    hours = ttl_hours if ttl_hours is not None else cfg.ttl_hours_for_role(user.role)
    raw_token = secrets.token_urlsafe(32)
    now_iso = current.isoformat()
    sess = UserSession(
        token_hash=hash_session_token(raw_token),
        user_id=user.id,
        tenant_id=user.tenant_id,
        created_at=now_iso,
        expires_at=(current + timedelta(hours=hours)).isoformat(),
        device_label=device_label[:128] if device_label else None,
        last_seen_at=now_iso,
        last_ip=client_ip[:64] if client_ip else None,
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


def revoke_user_sessions(
    db: Session,
    *,
    user_id: str,
    tenant_id: str,
    session_id: str | None = None,
    now: datetime | None = None,
) -> list[str]:
    """Revoke one specific session or all active sessions for a user in a tenant; returns revoked IDs."""
    query = db.query(UserSession).filter(
        UserSession.user_id == user_id,
        UserSession.tenant_id == tenant_id,
        UserSession.revoked_at.is_(None),
    )
    if session_id is not None:
        query = query.filter(UserSession.id == session_id)
    sessions = query.all()
    now_iso = (now or utcnow()).isoformat()
    revoked_ids: list[str] = []
    for sess in sessions:
        sess.revoked_at = now_iso
        revoked_ids.append(sess.id)
    db.flush()
    return revoked_ids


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
    """Authenticate caller via server-side session, enforce absolute + idle expiry, and record activity."""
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

    now = utcnow()
    if _parse_iso(sess.expires_at) <= now:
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

    # Enforce role-aware idle timeout (GAP-4)
    cfg = get_settings()
    idle_minutes = cfg.idle_timeout_minutes_for_role(user.role)
    last_activity_str = sess.last_seen_at or sess.created_at
    if _parse_iso(last_activity_str) + timedelta(minutes=idle_minutes) <= now:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired due to inactivity.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Track live session telemetry (GAP-3)
    client_ip = extract_client_ip(request)
    sess.last_seen_at = now.isoformat()
    if client_ip:
        sess.last_ip = client_ip
    db.commit()

    request.state.session_id = sess.id
    request.state.raw_token = raw_token
    request.state.tenant_id = user.tenant_id
    request.state.user_id = user.id
    request.state.user_role = user.role
    request.state.client_ip = client_ip
    return user


def require_roles(*allowed_roles: str) -> Callable[[User], User]:
    """Dependency enforcing server-side role checks; logs RBAC_ACCESS_DENIED (403) to audit_logs."""
    invalid = set(allowed_roles) - set(VALID_ROLES)
    if invalid:
        raise ValueError(f"Unknown roles configured: {sorted(invalid)}")
    allowed = frozenset(allowed_roles)

    def _checker(
        request: Request,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        if current_user.role not in allowed:
            append_audit(
                db,
                tenant_id=current_user.tenant_id,
                action="RBAC_ACCESS_DENIED",
                entity_type="route",
                entity_id=f"{request.method} {request.url.path}",
                details={
                    "method": request.method,
                    "path": request.url.path,
                    "caller_role": current_user.role,
                    "allowed_roles": sorted(allowed),
                    "client_ip": extract_client_ip(request),
                },
                actor_user_id=current_user.id,
                actor_role=current_user.role,
                source="rbac",
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{current_user.role}' is not permitted for this action.",
            )
        return current_user

    return _checker

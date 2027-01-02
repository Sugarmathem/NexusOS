#!/usr/bin/env python3
"""Owner/operator CLI to list or revoke user sessions with hash-chained audit logging (GAP-1)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import func

from audit import append_audit
import database
from security import revoke_user_sessions


def _serialize_session(sess: database.UserSession, now_iso: str) -> dict:
    active = sess.revoked_at is None and sess.expires_at > now_iso
    return {
        "id": sess.id,
        "user_id": sess.user_id,
        "device_label": sess.device_label,
        "created_at": sess.created_at,
        "expires_at": sess.expires_at,
        "last_seen_at": sess.last_seen_at,
        "last_ip": sess.last_ip,
        "revoked_at": sess.revoked_at,
        "active": active,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List or revoke NexusOS user sessions with audit trail logging.")
    parser.add_argument("--db", required=True, help="Path to SQLite database file.")
    parser.add_argument("--action", required=True, choices=["list", "revoke"], help="Operation to perform.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--email", help="Target user email.")
    group.add_argument("--user-id", help="Target user ID.")
    parser.add_argument("--session-id", default=None, help="Specific session ID to revoke (omit to revoke all active).")
    parser.add_argument("--disable-user", action="store_true", help="Also set target user is_active=False during revoke.")
    parser.add_argument("--reason", default="incident_containment", help="Audit reason for revocation.")
    parser.add_argument("--actor", default="cli_operator", help="Operator identifier recorded in audit details.")
    args = parser.parse_args(argv)

    db_path = Path(args.db).resolve()
    if not db_path.exists():
        print(f"ERROR: database not found: {db_path}", file=sys.stderr)
        return 2

    database.configure_database(f"sqlite:///{db_path}")
    db = database.SessionLocal()
    try:
        if args.email:
            user = db.query(database.User).filter(func.lower(database.User.email) == args.email.strip().lower()).first()
        else:
            user = db.query(database.User).filter(database.User.id == args.user_id.strip()).first()

        if user is None:
            print("ERROR: user not found", file=sys.stderr)
            return 1

        now = database.utcnow()
        now_iso = now.isoformat()

        if args.action == "list":
            sessions = (
                db.query(database.UserSession)
                .filter(database.UserSession.user_id == user.id, database.UserSession.tenant_id == user.tenant_id)
                .order_by(database.UserSession.created_at.desc())
                .all()
            )
            payload = {
                "user_id": user.id,
                "tenant_id": user.tenant_id,
                "email": user.email,
                "role": user.role,
                "is_active": user.is_active,
                "sessions": [_serialize_session(s, now_iso) for s in sessions],
            }
            print(json.dumps(payload, indent=2))
            return 0

        # action == "revoke"
        if args.session_id:
            target = (
                db.query(database.UserSession)
                .filter(
                    database.UserSession.id == args.session_id,
                    database.UserSession.user_id == user.id,
                    database.UserSession.tenant_id == user.tenant_id,
                )
                .first()
            )
            if target is None:
                print(f"ERROR: session {args.session_id} not found for user {user.id}", file=sys.stderr)
                return 1

        revoked_ids = revoke_user_sessions(
            db,
            user_id=user.id,
            tenant_id=user.tenant_id,
            session_id=args.session_id,
            now=now,
        )
        if args.disable_user:
            user.is_active = False

        audit_row = append_audit(
            db,
            tenant_id=user.tenant_id,
            action="CLI_SESSION_REVOKED",
            entity_type="user",
            entity_id=user.id,
            details={
                "target_email": user.email,
                "session_id": args.session_id or "ALL",
                "revoked_session_ids": revoked_ids,
                "revoked_count": len(revoked_ids),
                "user_disabled": not user.is_active,
                "reason": args.reason,
                "operator": args.actor,
            },
            actor_user_id=None,
            actor_role="cli_admin",
            source="cli_session_mgmt",
        )
        db.commit()
        print(
            json.dumps(
                {
                    "user_id": user.id,
                    "email": user.email,
                    "revoked_count": len(revoked_ids),
                    "revoked_session_ids": revoked_ids,
                    "user_disabled": not user.is_active,
                    "audit_seq": audit_row.seq,
                    "audit_id": audit_row.id,
                },
                indent=2,
            )
        )
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())

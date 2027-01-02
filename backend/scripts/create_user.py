#!/usr/bin/env python3
"""Create a tenant (if needed) and a real user account with an Argon2id password hash.

Usage:
    python scripts/create_user.py --db ./nexus.db --tenant "Demo 3PL" --email owner@example.com --name "Alex Owner" --role owner --password-env NEXUS_INIT_PASSWORD
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from audit import append_audit
from database import Tenant, User, configure_database
from security import VALID_ROLES, hash_password


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a NexusOS user account in SQLite.")
    parser.add_argument("--db", default="nexus.db", help="Path to SQLite database file.")
    parser.add_argument("--tenant", required=True, help="Tenant name (created if absent) or existing tenant ID.")
    parser.add_argument("--demo", action="store_true", help="Mark created tenant as demo/SIMULATED.")
    parser.add_argument("--email", required=True, help="User email address.")
    parser.add_argument("--name", required=True, help="Display name.")
    parser.add_argument("--role", required=True, choices=VALID_ROLES, help="RBAC role.")
    parser.add_argument("--password-env", help="Environment variable holding the password.")
    args = parser.parse_args()

    password = os.getenv(args.password_env) if args.password_env else getpass.getpass("Password (min 8 chars): ")
    if not password or len(password) < 8:
        print("ERROR: Password must be at least 8 characters.", file=sys.stderr)
        return 1

    db_path = Path(args.db).resolve()
    configure_database(f"sqlite:///{db_path}")
    from database import SessionLocal

    db = SessionLocal()
    try:
        tenant = (
            db.query(Tenant)
            .filter((Tenant.id == args.tenant) | (Tenant.name == args.tenant))
            .first()
        )
        if tenant is None:
            tenant = Tenant(name=args.tenant, is_demo=args.demo)
            db.add(tenant)
            db.flush()

        email = args.email.strip().lower()
        if db.query(User).filter(User.email == email).first() is not None:
            print(f"ERROR: User '{email}' already exists.", file=sys.stderr)
            return 1

        user = User(
            tenant_id=tenant.id,
            email=email,
            name=args.name.strip(),
            role=args.role,
            password_hash=hash_password(password),
            is_active=True,
        )
        db.add(user)
        db.flush()

        append_audit(
            db,
            tenant_id=tenant.id,
            action="USER_CREATED_CLI",
            entity_type="user",
            entity_id=user.id,
            details={"email": user.email, "role": user.role},
            actor_user_id=user.id,
            actor_role="cli_admin",
            source="cli",
        )
        db.commit()
        print(f"OK: created user id={user.id} email={user.email} role={user.role} tenant_id={tenant.id}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())

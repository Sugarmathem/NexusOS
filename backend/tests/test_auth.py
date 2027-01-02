"""Gate Item 1 tests: real accounts, Argon2id hashes, expiring server-side sessions, no legacy credentials."""
from __future__ import annotations

from datetime import timedelta
import os
from pathlib import Path
import subprocess
import sys

import database
from security import hash_session_token, verify_password
from tests.conftest import create_tenant_with_users, login_headers


def test_legacy_hardcoded_credentials_fail(client, db_session):
    """Old hardcoded prototype credentials must never work."""
    create_tenant_with_users(db_session, "Dummy Alpha", "alpha")
    legacy_email = "admin@" + "nexus.os"
    legacy_pass = "password" + "123"
    resp = client.post("/api/auth/login", json={"email": legacy_email, "password": legacy_pass})
    assert resp.status_code == 401


def test_password_stored_as_argon2_hash_and_login_works(client, db_session):
    tenant, users, pw = create_tenant_with_users(db_session, "Dummy Alpha", "alpha", password="DepotPassword!99")
    owner = users["owner"]

    # DB holds an Argon2id hash, never plaintext
    db_row = db_session.query(database.User).filter(database.User.id == owner.id).one()
    assert db_row.password_hash.startswith("$argon2id$")
    assert "DepotPassword!99" not in db_row.password_hash
    assert verify_password("DepotPassword!99", db_row.password_hash) is True
    assert verify_password("WrongPassword!99", db_row.password_hash) is False

    # Login returns token & user info; session token stored hashed in DB
    resp = client.post("/api/auth/login", json={"email": owner.email, "password": "DepotPassword!99"})
    assert resp.status_code == 200
    body = resp.json()
    raw_token = body["token"]
    assert body["user"]["tenant_id"] == tenant.id
    assert body["user"]["role"] == "owner"

    sess = db_session.query(database.UserSession).filter(
        database.UserSession.token_hash == hash_session_token(raw_token)
    ).one()
    assert sess.token_hash != raw_token
    assert sess.revoked_at is None

    # Authenticated /api/auth/me works
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {raw_token}"})
    assert me.status_code == 200
    assert me.json()["email"] == owner.email


def test_expired_session_rejected(client, db_session):
    _, users, pw = create_tenant_with_users(db_session, "Dummy Expire", "exp")
    headers = login_headers(client, users["owner"].email, pw)
    raw_token = headers["Authorization"].split(" ", 1)[1]

    # Force expiry in the past
    sess = db_session.query(database.UserSession).filter(
        database.UserSession.token_hash == hash_session_token(raw_token)
    ).one()
    sess.expires_at = (database.utcnow() - timedelta(minutes=5)).isoformat()
    db_session.commit()

    resp = client.get("/api/auth/me", headers=headers)
    assert resp.status_code == 401


def test_logout_revokes_session(client, db_session):
    _, users, pw = create_tenant_with_users(db_session, "Dummy Logout", "log")
    headers = login_headers(client, users["owner"].email, pw)

    out = client.post("/api/auth/logout", headers=headers)
    assert out.status_code == 200

    # Token can no longer be used
    again = client.get("/api/auth/me", headers=headers)
    assert again.status_code == 401


def test_cli_create_user_provisions_real_account(client, temp_db_path: Path):
    script = Path(__file__).resolve().parent.parent / "scripts" / "create_user.py"
    env = {**os.environ, "NEXUS_CLI_PW": "CliProvisioned!42"}
    proc = subprocess.run(
        [
            sys.executable,
            str(script),
            "--db",
            str(temp_db_path),
            "--tenant",
            "CLI Demo 3PL",
            "--demo",
            "--email",
            "cli.owner@dummy.test",
            "--name",
            "CLI Owner",
            "--role",
            "owner",
            "--password-env",
            "NEXUS_CLI_PW",
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr

    # Rebind app engine to pick up committed CLI row and sign in
    resp = client.post("/api/auth/login", json={"email": "cli.owner@dummy.test", "password": "CliProvisioned!42"})
    assert resp.status_code == 200
    assert resp.json()["user"]["role"] == "owner"

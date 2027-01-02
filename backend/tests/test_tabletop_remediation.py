"""Tests for breach tabletop remediation (GAP-1 through GAP-5 from docs/BREACH_TABLETOP_2027-01-02.md)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import database
from security import hash_session_token
from tests.conftest import create_tenant_with_users, login_headers


def _snapshot_sqlite(src: Path, dst: Path) -> None:
    with sqlite3.connect(str(src)) as s_conn, sqlite3.connect(str(dst)) as d_conn:
        s_conn.backup(d_conn)


def test_gap1_owner_session_list_and_revoke_single_or_all_with_audit(client, db_session):
    """GAP-1: Owner lists user sessions, revokes one or all (with optional disable), audited & tenant-isolated."""
    _, users_a, pw_a = create_tenant_with_users(db_session, "Tabletop 3PL A", "tta")
    _, users_b, pw_b = create_tenant_with_users(db_session, "Tabletop 3PL B", "ttb")

    hdr_owner_a = login_headers(client, users_a["owner"].email, pw_a)
    hdr_owner_b = login_headers(client, users_b["owner"].email, pw_b)
    hdr_disp_a = login_headers(client, users_a["dispatcher"].email, pw_a)

    # Dock supervisor logs in on two devices
    r_phone = client.post(
        "/api/auth/login",
        json={"email": users_a["receiving"].email, "password": pw_a, "device_label": "Dock-Phone-01"},
        headers={"X-Forwarded-For": "203.0.113.10"},
    )
    r_tablet = client.post(
        "/api/auth/login",
        json={"email": users_a["receiving"].email, "password": pw_a, "device_label": "Dock-Tablet-02"},
        headers={"X-Forwarded-For": "203.0.113.11"},
    )
    assert r_phone.status_code == 200 and r_tablet.status_code == 200
    phone_sess_id = r_phone.json()["session_id"]
    tablet_sess_id = r_tablet.json()["session_id"]
    hdr_phone = {"Authorization": f"Bearer {r_phone.json()['token']}"}
    hdr_tablet = {"Authorization": f"Bearer {r_tablet.json()['token']}"}
    recv_id = users_a["receiving"].id

    # Non-owner gets 403; cross-tenant owner gets 404
    assert client.get(f"/api/admin/users/{recv_id}/sessions", headers=hdr_disp_a).status_code == 403
    assert client.get(f"/api/admin/users/{recv_id}/sessions", headers=hdr_owner_b).status_code == 404
    assert (
        client.post(
            f"/api/admin/users/{recv_id}/sessions/revoke",
            json={"reason": "cross_tenant_attempt"},
            headers=hdr_owner_b,
        ).status_code
        == 404
    )

    # Owner A lists both active sessions
    listed = client.get(f"/api/admin/users/{recv_id}/sessions", headers=hdr_owner_a)
    assert listed.status_code == 200
    sessions = listed.json()["sessions"]
    assert len(sessions) == 2
    assert {s["id"] for s in sessions} == {phone_sess_id, tablet_sess_id}
    assert all(s["active"] is True for s in sessions)

    # Revoke ONLY the lost phone session
    rev_one = client.post(
        f"/api/admin/users/{recv_id}/sessions/revoke",
        json={"session_id": phone_sess_id, "reason": "lost_dock_phone"},
        headers=hdr_owner_a,
    )
    assert rev_one.status_code == 200
    assert rev_one.json()["revoked_count"] == 1
    assert rev_one.json()["revoked_session_ids"] == [phone_sess_id]
    assert rev_one.json()["user_disabled"] is False

    # Lost phone token immediately rejected with 401; tablet stays valid
    assert client.get("/api/inventory", headers=hdr_phone).status_code == 401
    assert client.get("/api/inventory", headers=hdr_tablet).status_code == 200

    # Revoke ALL remaining sessions + disable account
    rev_all = client.post(
        f"/api/admin/users/{recv_id}/sessions/revoke",
        json={"disable_user": True, "reason": "full_containment"},
        headers=hdr_owner_a,
    )
    assert rev_all.status_code == 200
    assert rev_all.json()["revoked_count"] == 1
    assert rev_all.json()["revoked_session_ids"] == [tablet_sess_id]
    assert rev_all.json()["user_disabled"] is True

    # Tablet immediately rejected and re-login blocked
    assert client.get("/api/inventory", headers=hdr_tablet).status_code == 401
    assert (
        client.post("/api/auth/login", json={"email": users_a["receiving"].email, "password": pw_a}).status_code
        == 401
    )

    # Immutable audit trail recorded ADMIN_SESSION_REVOKED and chain verifies clean
    logs = client.get("/api/logs", params={"action": "ADMIN_SESSION_REVOKED"}, headers=hdr_owner_a).json()
    assert len(logs) == 2
    assert client.get("/api/audit/verify", headers=hdr_owner_a).json()["valid"] is True


def test_gap1_cli_manage_sessions_list_and_revoke_with_valid_chain(client, db_session, temp_db_path: Path, tmp_path: Path):
    """GAP-1 CLI: manage_sessions.py lists and revokes sessions without raw SQLite and keeps audit chain valid."""
    _, users, pw = create_tenant_with_users(db_session, "CLI Session 3PL", "clises")
    login_resp = client.post(
        "/api/auth/login",
        json={"email": users["receiving"].email, "password": pw, "device_label": "Handheld-A7"},
        headers={"X-Forwarded-For": "198.51.100.42"},
    )
    assert login_resp.status_code == 200
    hdr_recv = {"Authorization": f"Bearer {login_resp.json()['token']}"}

    script = Path(__file__).resolve().parent.parent / "scripts" / "manage_sessions.py"
    verify_script = Path(__file__).resolve().parent.parent / "scripts" / "verify_chain.py"

    list_run = subprocess.run(
        [sys.executable, str(script), "--db", str(temp_db_path), "--action", "list", "--email", users["receiving"].email],
        capture_output=True,
        text=True,
        check=False,
    )
    assert list_run.returncode == 0, list_run.stderr
    listed = json.loads(list_run.stdout)
    assert len(listed["sessions"]) == 1
    assert listed["sessions"][0]["device_label"] == "Handheld-A7"
    assert listed["sessions"][0]["last_ip"] == "198.51.100.42"

    rev_run = subprocess.run(
        [
            sys.executable,
            str(script),
            "--db",
            str(temp_db_path),
            "--action",
            "revoke",
            "--email",
            users["receiving"].email,
            "--disable-user",
            "--reason",
            "tabletop_cli_drill",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert rev_run.returncode == 0, rev_run.stderr
    revoked = json.loads(rev_run.stdout)
    assert revoked["revoked_count"] == 1
    assert revoked["user_disabled"] is True

    # Stolen token is now rejected
    assert client.get("/api/inventory", headers=hdr_recv).status_code == 401

    # Audit chain remains valid with CLI_SESSION_REVOKED recorded
    snap = tmp_path / "cli_snap.db"
    _snapshot_sqlite(temp_db_path, snap)
    vc = subprocess.run([sys.executable, str(verify_script), "--db", str(snap)], capture_output=True, text=True, check=False)
    assert vc.returncode == 0, vc.stdout + vc.stderr
    assert '"valid": true' in vc.stdout

    hdr_owner = login_headers(client, users["owner"].email, pw)
    cli_logs = client.get("/api/logs", params={"action": "CLI_SESSION_REVOKED"}, headers=hdr_owner).json()
    assert len(cli_logs) == 1
    assert cli_logs[0]["data"]["reason"] == "tabletop_cli_drill"


def test_gap2_role_denied_403_and_sensitive_gets_logged_in_audit_chain(client, db_session):
    """GAP-2: Role-denied 403s and read-only operational/sensitive GETs are written to append-only audit_logs."""
    _, users, pw = create_tenant_with_users(db_session, "Audit Reads 3PL", "aread")
    hdr_owner = login_headers(client, users["owner"].email, pw)
    hdr_recv = login_headers(client, users["receiving"].email, pw)

    # Simulated lost phone attempts forbidden export (403) and reads operational data (200)
    assert client.get("/api/tenant/export", headers=hdr_recv).status_code == 403
    assert client.get("/api/inventory", headers=hdr_recv).status_code == 200
    assert client.get("/api/trucks", headers=hdr_recv).status_code == 200
    assert client.get("/api/loads", headers=hdr_recv).status_code == 200

    # Owner reads export, sessions, and logs
    assert client.get("/api/tenant/export", headers=hdr_owner).status_code == 200
    assert client.get(f"/api/admin/users/{users['receiving'].id}/sessions", headers=hdr_owner).status_code == 200
    first_logs_read = client.get("/api/logs", headers=hdr_owner)
    assert first_logs_read.status_code == 200

    # Second read of /api/logs confirms AUDIT_LOGS_VIEWED was also recorded
    all_logs = client.get("/api/logs", headers=hdr_owner).json()
    actions = {entry["action"] for entry in all_logs}
    assert "RBAC_ACCESS_DENIED" in actions
    assert "INVENTORY_VIEWED" in actions
    assert "TRUCKS_VIEWED" in actions
    assert "LOADS_VIEWED" in actions
    assert "TENANT_EXPORT" in actions
    assert "ADMIN_SESSIONS_VIEWED" in actions
    assert "AUDIT_LOGS_VIEWED" in actions

    denied = [e for e in all_logs if e["action"] == "RBAC_ACCESS_DENIED"]
    assert denied[0]["actor_user_id"] == users["receiving"].id
    assert denied[0]["data"]["path"] == "/api/tenant/export"
    assert client.get("/api/audit/verify", headers=hdr_owner).json()["valid"] is True


def test_gap3_session_tracks_device_label_last_seen_and_last_ip(client, db_session):
    """GAP-3: device_label, last_seen_at, and last_ip are populated on login and updated on requests."""
    _, users, pw = create_tenant_with_users(db_session, "Telemetry 3PL", "tel")
    hdr_owner = login_headers(client, users["owner"].email, pw)

    login_resp = client.post(
        "/api/auth/login",
        json={"email": users["dispatcher"].email, "password": pw, "device_label": "Dispatch-Chrome-Win11"},
        headers={"X-Forwarded-For": "203.0.113.55, 10.0.0.1"},
    )
    assert login_resp.status_code == 200
    sess_id = login_resp.json()["session_id"]
    token = login_resp.json()["token"]

    # Backdate initial last_seen_at slightly, then make an authenticated request from a new IP
    sess = db_session.query(database.UserSession).filter(database.UserSession.id == sess_id).one()
    assert sess.device_label == "Dispatch-Chrome-Win11"
    assert sess.last_ip == "203.0.113.55"
    earlier = (database.utcnow() - timedelta(minutes=5)).isoformat()
    sess.last_seen_at = earlier
    db_session.commit()

    me_resp = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}", "X-Forwarded-For": "198.51.100.88"},
    )
    assert me_resp.status_code == 200

    # Owner session list shows updated last_seen_at, last_ip, and device_label
    listed = client.get(f"/api/admin/users/{users['dispatcher'].id}/sessions", headers=hdr_owner).json()
    matched = [s for s in listed["sessions"] if s["id"] == sess_id][0]
    assert matched["device_label"] == "Dispatch-Chrome-Win11"
    assert matched["last_ip"] == "198.51.100.88"
    assert matched["last_seen_at"] > earlier


def test_gap4_shorter_default_ttl_per_role_ttl_and_idle_timeout(client, db_session, monkeypatch):
    """GAP-4: Default TTL shortened to 8h (4h for receiving) with per-role env overrides and idle timeout."""
    monkeypatch.delenv("NEXUS_SESSION_TTL_HOURS", raising=False)
    monkeypatch.delenv("NEXUS_SESSION_TTL_RECEIVING_HOURS", raising=False)
    monkeypatch.delenv("NEXUS_SESSION_IDLE_TIMEOUT_MINUTES", raising=False)
    monkeypatch.delenv("NEXUS_SESSION_IDLE_TIMEOUT_RECEIVING_MINUTES", raising=False)

    _, users, pw = create_tenant_with_users(db_session, "TTL Policy 3PL", "ttl")

    owner_login = client.post("/api/auth/login", json={"email": users["owner"].email, "password": pw}).json()
    recv_login = client.post("/api/auth/login", json={"email": users["receiving"].email, "password": pw}).json()

    # Office role gets 8h TTL + 120m idle timeout; dock receiving role gets 4h TTL + 30m idle timeout
    assert owner_login["ttl_hours"] == 8
    assert owner_login["idle_timeout_minutes"] == 120
    assert recv_login["ttl_hours"] == 4
    assert recv_login["idle_timeout_minutes"] == 30

    # Verify stored expires_at matches 4h window for receiving
    recv_sess = (
        db_session.query(database.UserSession)
        .filter(database.UserSession.token_hash == hash_session_token(recv_login["token"]))
        .one()
    )
    delta_hours = (
        datetime.fromisoformat(recv_sess.expires_at) - datetime.fromisoformat(recv_sess.created_at)
    ).total_seconds() / 3600.0
    assert abs(delta_hours - 4.0) < 0.05

    # Simulate 31 minutes of inactivity on receiving phone -> rejected even though 4h absolute TTL remains
    recv_sess.last_seen_at = (database.utcnow() - timedelta(minutes=31)).isoformat()
    db_session.commit()
    idle_resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {recv_login['token']}"})
    assert idle_resp.status_code == 401
    assert "inactivity" in idle_resp.json()["detail"].lower()

    # Owner at 31 minutes idle is STILL allowed (120m idle timeout), but rejected at 121 minutes idle
    owner_sess = (
        db_session.query(database.UserSession)
        .filter(database.UserSession.token_hash == hash_session_token(owner_login["token"]))
        .one()
    )
    owner_sess.last_seen_at = (database.utcnow() - timedelta(minutes=31)).isoformat()
    db_session.commit()
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {owner_login['token']}"}).status_code == 200

    owner_sess.last_seen_at = (database.utcnow() - timedelta(minutes=121)).isoformat()
    db_session.commit()
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {owner_login['token']}"}).status_code == 401


def test_gap5_audit_logs_filter_by_actor_user_id_and_since_until_dates(client, db_session):
    """GAP-5: GET /api/logs filters by actor_user_id, action, and since/until timestamps or dates."""
    _, users, pw = create_tenant_with_users(db_session, "Filter Logs 3PL", "flog")
    hdr_owner = login_headers(client, users["owner"].email, pw)
    hdr_recv = login_headers(client, users["receiving"].email, pw)

    # Create distinct events for owner vs receiving
    client.post("/api/trucks", json={"truck_code": "FLG-1", "driver_name": "D1"}, headers=hdr_owner)
    client.post(
        "/api/bays/confirm",
        json={"bay_code": "F-01", "sku": "SKU-F", "name": "Filtered Stock", "quantity": 5},
        headers=hdr_recv,
    )

    # Filter by actor_user_id == receiving user
    recv_logs = client.get("/api/logs", params={"actor_user_id": users["receiving"].id}, headers=hdr_owner)
    assert recv_logs.status_code == 200
    rows = recv_logs.json()
    assert len(rows) >= 2
    assert all(r["actor_user_id"] == users["receiving"].id for r in rows)
    assert any(r["action"] == "BAY_STOCK_CONFIRMED" for r in rows)
    assert not any(r["action"] == "TRUCK_CREATED" for r in rows)

    # Filter by since (future timestamp -> 0 rows) and since (today date YYYY-MM-DD -> >=1 rows)
    future_iso = (database.utcnow() + timedelta(hours=1)).isoformat()
    empty = client.get("/api/logs", params={"since": future_iso}, headers=hdr_owner)
    assert empty.status_code == 200
    assert empty.json() == []

    today_str = database.utcnow().strftime("%Y-%m-%d")
    today_rows = client.get(
        "/api/logs",
        params={"actor_user_id": users["receiving"].id, "since": today_str, "until": today_str},
        headers=hdr_owner,
    )
    assert today_rows.status_code == 200
    assert len(today_rows.json()) >= 2

    # Invalid date returns HTTP 400
    bad = client.get("/api/logs", params={"since": "not-a-date"}, headers=hdr_owner)
    assert bad.status_code == 400

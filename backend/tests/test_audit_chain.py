"""Gate Item 5 tests: append-only SQLite triggers, hash chain, daily seal, verify_chain.py, tamper test."""
from __future__ import annotations

from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest
from sqlalchemy.exc import DatabaseError

import database
from tests.conftest import create_tenant_with_users, login_headers


def _snapshot_sqlite(src: Path, dst: Path) -> None:
    with sqlite3.connect(str(src)) as src_conn, sqlite3.connect(str(dst)) as dst_conn:
        src_conn.backup(dst_conn)


def test_audit_chain_append_only_daily_seal_and_tamper_detection(client, db_session, temp_db_path: Path, tmp_path: Path):
    tenant, users, pw = create_tenant_with_users(db_session, "Audit 3PL", "aud")
    headers = login_headers(client, users["owner"].email, pw)

    # Generate multiple audited actions
    t1 = client.post("/api/trucks", json={"truck_code": "AUD-1", "driver_name": "D1"}, headers=headers).json()
    client.patch(f"/api/trucks/{t1['id']}/status", json={"status": "DELAYED"}, headers=headers)
    client.post(
        "/api/loads/import",
        json={
            "load_ref": "AUD-LD-1",
            "consignor": "Audit Consignor",
            "load_date": "2027-01-02",
            "lines": [{"sku": "SKU-A", "expected_qty": 12}],
        },
        headers=headers,
    )

    # Create daily seal
    seal_resp = client.post("/api/audit/seal", json={}, headers=headers)
    assert seal_resp.status_code == 200
    seal = seal_resp.json()
    assert seal["entry_count"] >= 4
    assert len(seal["seal_hash"]) == 64

    # API verification passes
    verify_resp = client.get("/api/audit/verify", headers=headers)
    assert verify_resp.status_code == 200
    vdata = verify_resp.json()
    assert vdata["valid"] is True
    assert vdata["checked_entries"] >= 4
    assert vdata["checked_seals"] == 1

    # Append-only SQLite triggers block UPDATE and DELETE on audit_logs and audit_daily_seals
    first_log = db_session.query(database.AuditLog).filter(database.AuditLog.tenant_id == tenant.id).first()
    assert first_log is not None
    with pytest.raises(DatabaseError, match="append-only"):
        db_session.execute(
            database.text("UPDATE audit_logs SET action = 'FORGED' WHERE id = :id"),
            {"id": first_log.id},
        )
        db_session.commit()
    db_session.rollback()

    with pytest.raises(DatabaseError, match="append-only"):
        db_session.execute(
            database.text("DELETE FROM audit_logs WHERE id = :id"),
            {"id": first_log.id},
        )
        db_session.commit()
    db_session.rollback()

    with pytest.raises(DatabaseError, match="append-only"):
        db_session.execute(
            database.text("DELETE FROM audit_daily_seals WHERE id = :id"),
            {"id": seal["id"]},
        )
        db_session.commit()
    db_session.rollback()

    # Standalone verify_chain.py passes on clean copy
    script = Path(__file__).resolve().parent.parent / "scripts" / "verify_chain.py"
    clean_copy = tmp_path / "clean_copy.db"
    _snapshot_sqlite(temp_db_path, clean_copy)
    clean_run = subprocess.run(
        [sys.executable, str(script), "--db", str(clean_copy)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert clean_run.returncode == 0, clean_run.stdout + clean_run.stderr

    # Tamper test: bypass trigger on a copy via raw SQLite and alter row seq=2
    tampered_copy = tmp_path / "tampered_copy.db"
    _snapshot_sqlite(temp_db_path, tampered_copy)
    raw_conn = sqlite3.connect(str(tampered_copy))
    try:
        raw_conn.execute("DROP TRIGGER IF EXISTS trg_audit_logs_no_update")
        row2 = raw_conn.execute(
            "SELECT id, seq FROM audit_logs WHERE tenant_id = ? AND seq = 2", (tenant.id,)
        ).fetchone()
        assert row2 is not None
        raw_conn.execute(
            "UPDATE audit_logs SET details_json = '{\"tampered\":true}' WHERE id = ?", (row2[0],)
        )
        raw_conn.commit()
    finally:
        raw_conn.close()

    tamper_run = subprocess.run(
        [sys.executable, str(script), "--db", str(tampered_copy)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert tamper_run.returncode == 1
    assert '"valid": false' in tamper_run.stdout
    assert row2[0] in tamper_run.stdout
    assert "entry_hash mismatch" in tamper_run.stdout

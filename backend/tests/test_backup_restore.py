"""Gate Item 6 tests: online SQLite backup, SHA-256 integrity, restore into clean DB, data match."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from tests.conftest import create_tenant_with_users, login_headers


def test_backup_and_restore_into_clean_database(client, db_session, temp_db_path: Path, tmp_path: Path):
    tenant, users, pw = create_tenant_with_users(db_session, "Backup 3PL", "bk")
    headers = login_headers(client, users["owner"].email, pw)

    trk = client.post("/api/trucks", json={"truck_code": "BK-10", "driver_name": "Backup Driver"}, headers=headers).json()
    client.post(
        "/api/loads/import",
        json={
            "load_ref": "BK-LOAD-1",
            "consignor": "Backup Shipper",
            "load_date": "2027-01-02",
            "truck_id": trk["id"],
            "lines": [{"sku": "BK-SKU-1", "expected_qty": 44}],
        },
        headers=headers,
    )
    client.post("/api/bays/confirm", json={"bay_code": "A-01", "sku": "BK-SKU-1", "name": "Pallet", "quantity": 44}, headers=headers)
    client.post("/api/audit/seal", json={}, headers=headers)

    scripts_dir = Path(__file__).resolve().parent.parent / "scripts"
    backup_dir = tmp_path / "backups"

    # Run backup script
    bk_proc = subprocess.run(
        [sys.executable, str(scripts_dir / "backup_db.py"), "--db", str(temp_db_path), "--out-dir", str(backup_dir), "--label", "gate6"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bk_proc.returncode == 0, bk_proc.stdout + bk_proc.stderr
    manifest = json.loads(bk_proc.stdout)
    assert manifest["audit_valid"] is True
    assert manifest["table_counts"]["trucks"] == 1
    assert manifest["table_counts"]["inbound_loads"] == 1
    assert manifest["table_counts"]["inventory_items"] == 1
    assert manifest["table_counts"]["audit_logs"] >= 4
    assert manifest["table_counts"]["audit_daily_seals"] == 1

    # Restore into a completely fresh target DB
    restored_db = tmp_path / "clean_env" / "restored.db"
    rs_proc = subprocess.run(
        [
            sys.executable,
            str(scripts_dir / "restore_db.py"),
            "--backup",
            manifest["backup_file"],
            "--target",
            str(restored_db),
            "--manifest",
            manifest["manifest_file"],
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert rs_proc.returncode == 0, rs_proc.stdout + rs_proc.stderr
    report = json.loads(rs_proc.stdout)
    assert report["passed"] is True
    assert report["counts_match_manifest"] is True
    assert report["audit_valid"] is True
    assert report["audit_tips_match_manifest"] is True

    # Independently query restored DB to prove actual records came back intact
    conn = sqlite3.connect(str(restored_db))
    try:
        row = conn.execute("SELECT truck_code, driver_name FROM trucks WHERE tenant_id = ?", (tenant.id,)).fetchone()
        assert row == ("BK-10", "Backup Driver")
        inv = conn.execute("SELECT sku, bay_code, quantity FROM inventory_items WHERE tenant_id = ?", (tenant.id,)).fetchone()
        assert inv == ("BK-SKU-1", "A-01", 44)
    finally:
        conn.close()

    # Corrupting backup bytes must fail SHA-256 verification on restore
    corrupted_target = tmp_path / "clean_env" / "corrupted_restore.db"
    bk_path = Path(manifest["backup_file"])
    data = bytearray(bk_path.read_bytes())
    data[-1] ^= 0xFF
    bk_path.write_bytes(bytes(data))

    bad_proc = subprocess.run(
        [sys.executable, str(scripts_dir / "restore_db.py"), "--backup", str(bk_path), "--target", str(corrupted_target)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_proc.returncode != 0
    assert not corrupted_target.exists()

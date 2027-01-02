#!/usr/bin/env python3
"""Restore a NexusOS SQLite backup into a clean target file and prove integrity, row counts, and audit chain."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from audit import verify_audit_chain
from database import configure_database
from scripts.backup_db import collect_table_counts, sha256_file


def restore_sqlite(backup_file: Path, target_db: Path, manifest_file: Path | None = None) -> dict:
    if not backup_file.exists():
        raise FileNotFoundError(f"Backup file not found: {backup_file}")
    if target_db.exists():
        raise FileExistsError(f"Refusing to overwrite existing target database: {target_db}")

    started = time.monotonic()
    actual_sha = sha256_file(backup_file)

    checksum_path = backup_file.with_suffix(backup_file.suffix + ".sha256")
    if checksum_path.exists():
        expected_sha = checksum_path.read_text(encoding="utf-8").strip().split()[0]
        if actual_sha != expected_sha:
            raise ValueError(f"Checksum mismatch: expected {expected_sha}, got {actual_sha}")

    manifest_data = None
    if manifest_file is None:
        candidate = backup_file.with_suffix(".manifest.json")
        if candidate.exists():
            manifest_file = candidate
    if manifest_file and manifest_file.exists():
        manifest_data = json.loads(manifest_file.read_text(encoding="utf-8"))
        if manifest_data.get("sha256") and manifest_data["sha256"] != actual_sha:
            raise ValueError("Manifest SHA-256 does not match backup file.")

    target_db.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(str(backup_file))
    dst_conn = sqlite3.connect(str(target_db))
    try:
        src_conn.backup(dst_conn)
        integrity = dst_conn.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"Restored DB integrity_check failed: {integrity}")
    finally:
        dst_conn.close()
        src_conn.close()

    restored_counts = collect_table_counts(target_db)
    counts_match = True
    if manifest_data is not None:
        counts_match = restored_counts == manifest_data.get("table_counts")

    configure_database(f"sqlite:///{target_db.resolve()}")
    from database import SessionLocal

    db = SessionLocal()
    try:
        audit_report = verify_audit_chain(db)
    finally:
        db.close()

    tips_match = True
    if manifest_data is not None:
        tips_match = audit_report["tips"] == manifest_data.get("audit_tips")

    duration_ms = round((time.monotonic() - started) * 1000, 2)
    return {
        "restored_at": datetime.now(timezone.utc).isoformat(),
        "backup_file": str(backup_file.resolve()),
        "target_db": str(target_db.resolve()),
        "sha256_verified": actual_sha,
        "duration_ms": duration_ms,
        "integrity_check": "ok",
        "table_counts": restored_counts,
        "counts_match_manifest": counts_match,
        "audit_valid": audit_report["valid"],
        "audit_tips_match_manifest": tips_match,
        "passed": counts_match and audit_report["valid"] and tips_match,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Restore a NexusOS SQLite backup into a clean DB and verify.")
    parser.add_argument("--backup", required=True, help="Path to backup .db file.")
    parser.add_argument("--target", required=True, help="Path to new clean target .db file (must not exist).")
    parser.add_argument("--manifest", default=None, help="Optional path to .manifest.json.")
    args = parser.parse_args()

    report = restore_sqlite(
        Path(args.backup),
        Path(args.target),
        Path(args.manifest) if args.manifest else None,
    )
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

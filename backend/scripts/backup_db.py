#!/usr/bin/env python3
"""Online backup of a NexusOS SQLite database with SHA-256 checksum and table row-count manifest."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from audit import verify_audit_chain
from database import configure_database


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def collect_table_counts(db_path: Path) -> dict[str, int]:
    conn = sqlite3.connect(str(db_path))
    try:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        counts: dict[str, int] = {}
        for table in tables:
            counts[table] = int(conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
        return counts
    finally:
        conn.close()


def backup_sqlite(source_db: Path, output_dir: Path, label: str | None = None) -> dict:
    if not source_db.exists():
        raise FileNotFoundError(f"Source database does not exist: {source_db}")

    output_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    stem = f"nexus-backup-{label}-{ts}" if label else f"nexus-backup-{ts}"
    backup_path = output_dir / f"{stem}.db"
    checksum_path = output_dir / f"{stem}.db.sha256"
    manifest_path = output_dir / f"{stem}.manifest.json"

    src_conn = sqlite3.connect(str(source_db))
    dst_conn = sqlite3.connect(str(backup_path))
    try:
        src_conn.backup(dst_conn)
        integrity = dst_conn.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"Backup integrity check failed: {integrity}")
    finally:
        dst_conn.close()
        src_conn.close()

    digest = sha256_file(backup_path)
    checksum_path.write_text(f"{digest}  {backup_path.name}\n", encoding="utf-8")

    counts = collect_table_counts(backup_path)
    configure_database(f"sqlite:///{backup_path.resolve()}")
    from database import SessionLocal

    db = SessionLocal()
    try:
        audit_report = verify_audit_chain(db)
    finally:
        db.close()

    duration_ms = round((time.monotonic() - started) * 1000, 2)
    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_db": str(source_db.resolve()),
        "backup_file": str(backup_path.resolve()),
        "checksum_file": str(checksum_path.resolve()),
        "sha256": digest,
        "size_bytes": backup_path.stat().st_size,
        "duration_ms": duration_ms,
        "table_counts": counts,
        "audit_valid": audit_report["valid"],
        "audit_tips": audit_report["tips"],
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    manifest["manifest_file"] = str(manifest_path.resolve())
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Create an online backup of the NexusOS SQLite database.")
    parser.add_argument("--db", required=True, help="Path to source SQLite database.")
    parser.add_argument("--out-dir", default="backups", help="Directory to write backup artifacts.")
    parser.add_argument("--label", default=None, help="Optional label for backup filename.")
    args = parser.parse_args()

    manifest = backup_sqlite(Path(args.db), Path(args.out_dir), label=args.label)
    print(json.dumps(manifest, indent=2))
    return 0 if manifest["audit_valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

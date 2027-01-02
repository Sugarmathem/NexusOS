#!/usr/bin/env python3
"""Verify the append-only hash-chained audit trail and daily seals in a NexusOS SQLite DB.

Exits 0 if the chain and all seals are intact, 1 if any tampering or gap is detected.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from audit import verify_audit_chain
from database import configure_database


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify NexusOS audit hash chain and daily seals.")
    parser.add_argument("--db", required=True, help="Path to SQLite database file.")
    parser.add_argument("--tenant", default=None, help="Optional single tenant_id to verify.")
    args = parser.parse_args()

    db_path = Path(args.db).resolve()
    if not db_path.exists():
        print(f"ERROR: Database file not found: {db_path}", file=sys.stderr)
        return 2

    configure_database(f"sqlite:///{db_path}")
    from database import SessionLocal

    db = SessionLocal()
    try:
        report = verify_audit_chain(db, tenant_id=args.tenant)
        print(json.dumps(report, indent=2))
        return 0 if report["valid"] else 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())

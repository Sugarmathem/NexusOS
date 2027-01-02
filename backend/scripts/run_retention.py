#!/usr/bin/env python3
"""Run the NexusOS data retention job (90d pings, 2y trips, 7y receipts/audit)."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database import configure_database
from retention import run_retention


def main() -> int:
    parser = argparse.ArgumentParser(description="Execute NexusOS retention purge on SQLite DB.")
    parser.add_argument("--db", required=True, help="Path to SQLite database.")
    parser.add_argument("--as-of", default=None, help="Optional ISO-8601 UTC timestamp for test clock.")
    parser.add_argument("--tenant", default=None, help="Optional tenant_id filter.")
    args = parser.parse_args()

    configure_database(f"sqlite:///{Path(args.db).resolve()}")
    from database import SessionLocal

    now = datetime.fromisoformat(args.as_of) if args.as_of else None
    db = SessionLocal()
    try:
        summary = run_retention(db, now=now, tenant_id=args.tenant)
        print(json.dumps(summary, indent=2))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())

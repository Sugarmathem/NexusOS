"""Data retention job per NexusOS privacy schedule H5:
- Raw position pings: 90 days
- Trips: 2 years (730 days)
- Receipts, exceptions, and audit logs: 7 years (audit logs are append-only and never purged early)
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from audit import append_audit
from database import AuditLog, InboundLoad, PositionPing, Tenant, Trip, utcnow

PING_RETENTION_DAYS = 90
TRIP_RETENTION_DAYS = 730
RECORD_RETENTION_DAYS = 2555  # 7 years


def _parse_iso(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def run_retention(
    db: Session,
    *,
    now: datetime | None = None,
    tenant_id: str | None = None,
    actor_user_id: str | None = None,
    actor_role: str | None = None,
) -> dict[str, Any]:
    """Purge expired pings (>90d) and trips (>2y) while preserving audit & receipt records."""
    current = now or utcnow()
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)

    ping_cutoff = current - timedelta(days=PING_RETENTION_DAYS)
    trip_cutoff = current - timedelta(days=TRIP_RETENTION_DAYS)

    ping_query = db.query(PositionPing)
    trip_query = db.query(Trip)
    audit_query = db.query(AuditLog)
    load_query = db.query(InboundLoad)

    if tenant_id is not None:
        ping_query = ping_query.filter(PositionPing.tenant_id == tenant_id)
        trip_query = trip_query.filter(Trip.tenant_id == tenant_id)
        audit_query = audit_query.filter(AuditLog.tenant_id == tenant_id)
        load_query = load_query.filter(InboundLoad.tenant_id == tenant_id)

    deleted_pings = 0
    for ping in ping_query.all():
        if _parse_iso(ping.recorded_at) < ping_cutoff:
            db.delete(ping)
            deleted_pings += 1

    deleted_trips = 0
    for trip in trip_query.all():
        if _parse_iso(trip.ended_at) < trip_cutoff:
            db.delete(trip)
            deleted_trips += 1

    kept_pings = ping_query.count() - deleted_pings
    kept_trips = trip_query.count() - deleted_trips
    kept_audit = audit_query.count()
    kept_loads = load_query.count()

    db.flush()

    summary = {
        "ran_at": current.isoformat(),
        "ping_cutoff": ping_cutoff.isoformat(),
        "trip_cutoff": trip_cutoff.isoformat(),
        "deleted_pings": deleted_pings,
        "deleted_trips": deleted_trips,
        "kept_pings": max(0, kept_pings),
        "kept_trips": max(0, kept_trips),
        "kept_audit_logs": kept_audit,
        "kept_loads": kept_loads,
    }

    target_tenants = (
        [tenant_id]
        if tenant_id is not None
        else [row[0] for row in db.query(Tenant.id).all()]
    )
    for tid in target_tenants:
        append_audit(
            db,
            tenant_id=tid,
            action="RETENTION_JOB_RUN",
            entity_type="retention",
            entity_id=tid,
            details=summary,
            actor_user_id=actor_user_id,
            actor_role=actor_role or "system",
            source="retention_job",
            timestamp=current,
        )

    db.commit()
    return summary

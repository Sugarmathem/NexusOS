"""Append-only, hash-chained audit log with daily seals and chain verification."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from database import AuditDailySeal, AuditLog, utcnow

GENESIS_HASH = "0" * 64


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def compute_entry_hash(
    *,
    tenant_id: str,
    seq: int,
    timestamp: str,
    actor_user_id: str | None,
    actor_role: str | None,
    action: str,
    entity_type: str,
    entity_id: str,
    source: str,
    details_json: str,
    prev_hash: str,
) -> str:
    body = canonical_json({
        "tenant_id": tenant_id,
        "seq": seq,
        "timestamp": timestamp,
        "actor_user_id": actor_user_id,
        "actor_role": actor_role,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "source": source,
        "details_json": details_json,
        "prev_hash": prev_hash,
    })
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def compute_seal_hash(
    *,
    tenant_id: str,
    seal_date: str,
    first_seq: int,
    last_seq: int,
    entry_count: int,
    tip_hash: str,
) -> str:
    body = canonical_json({
        "tenant_id": tenant_id,
        "seal_date": seal_date,
        "first_seq": first_seq,
        "last_seq": last_seq,
        "entry_count": entry_count,
        "tip_hash": tip_hash,
    })
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def append_audit(
    db: Session,
    *,
    tenant_id: str,
    action: str,
    entity_type: str,
    entity_id: str,
    details: dict[str, Any],
    actor_user_id: str | None = None,
    actor_role: str | None = None,
    source: str = "api",
    timestamp: datetime | None = None,
) -> AuditLog:
    """Append a hash-chained audit record for a tenant."""
    last = (
        db.query(AuditLog)
        .filter(AuditLog.tenant_id == tenant_id)
        .order_by(AuditLog.seq.desc())
        .first()
    )
    next_seq = 1 if last is None else last.seq + 1
    prev_hash = GENESIS_HASH if last is None else last.entry_hash
    ts_str = (timestamp or utcnow()).isoformat()
    details_str = canonical_json(details)
    entry_hash = compute_entry_hash(
        tenant_id=tenant_id,
        seq=next_seq,
        timestamp=ts_str,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        source=source,
        details_json=details_str,
        prev_hash=prev_hash,
    )
    row = AuditLog(
        tenant_id=tenant_id,
        seq=next_seq,
        timestamp=ts_str,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        source=source,
        details_json=details_str,
        prev_hash=prev_hash,
        entry_hash=entry_hash,
    )
    db.add(row)
    db.flush()
    return row


def create_daily_seal(
    db: Session,
    *,
    tenant_id: str,
    seal_date: str | None = None,
    sealed_by_user_id: str | None = None,
) -> AuditDailySeal:
    """Seal the tenant's audit chain for a UTC calendar date (YYYY-MM-DD)."""
    target_date = seal_date or utcnow().strftime("%Y-%m-%d")
    existing = (
        db.query(AuditDailySeal)
        .filter(AuditDailySeal.tenant_id == tenant_id, AuditDailySeal.seal_date == target_date)
        .first()
    )
    if existing is not None:
        return existing

    entries = (
        db.query(AuditLog)
        .filter(AuditLog.tenant_id == tenant_id, AuditLog.timestamp.startswith(target_date))
        .order_by(AuditLog.seq.asc())
        .all()
    )
    if not entries:
        # Seal up to the current chain tip with zero entries for that date if chain exists, or genesis.
        tip = (
            db.query(AuditLog)
            .filter(AuditLog.tenant_id == tenant_id)
            .order_by(AuditLog.seq.desc())
            .first()
        )
        first_seq = 0 if tip is None else tip.seq
        last_seq = first_seq
        entry_count = 0
        tip_hash = GENESIS_HASH if tip is None else tip.entry_hash
    else:
        first_seq = entries[0].seq
        last_seq = entries[-1].seq
        entry_count = len(entries)
        tip_hash = entries[-1].entry_hash

    seal_hash = compute_seal_hash(
        tenant_id=tenant_id,
        seal_date=target_date,
        first_seq=first_seq,
        last_seq=last_seq,
        entry_count=entry_count,
        tip_hash=tip_hash,
    )
    seal = AuditDailySeal(
        tenant_id=tenant_id,
        seal_date=target_date,
        first_seq=first_seq,
        last_seq=last_seq,
        entry_count=entry_count,
        tip_hash=tip_hash,
        seal_hash=seal_hash,
        sealed_by_user_id=sealed_by_user_id,
    )
    db.add(seal)
    db.flush()
    return seal


def verify_audit_chain(db: Session, *, tenant_id: str | None = None) -> dict[str, Any]:
    """Recompute every hash link and daily seal; return exact tampered event(s) on failure."""
    if tenant_id is not None:
        tenant_ids = [tenant_id]
    else:
        tenant_ids = [
            row[0]
            for row in db.query(AuditLog.tenant_id).distinct().order_by(AuditLog.tenant_id).all()
        ]
        seal_tenants = [
            row[0]
            for row in db.query(AuditDailySeal.tenant_id).distinct().order_by(AuditDailySeal.tenant_id).all()
        ]
        for tid in seal_tenants:
            if tid not in tenant_ids:
                tenant_ids.append(tid)

    failures: list[dict[str, Any]] = []
    checked_entries = 0
    checked_seals = 0
    tips: dict[str, str] = {}

    for tid in tenant_ids:
        entries = (
            db.query(AuditLog)
            .filter(AuditLog.tenant_id == tid)
            .order_by(AuditLog.seq.asc())
            .all()
        )
        expected_prev = GENESIS_HASH
        expected_seq = 1
        by_seq: dict[int, AuditLog] = {}

        for row in entries:
            checked_entries += 1
            by_seq[row.seq] = row
            if row.seq != expected_seq:
                failures.append({
                    "tenant_id": tid,
                    "event_id": row.id,
                    "seq": row.seq,
                    "reason": f"sequence gap: expected {expected_seq}, got {row.seq}",
                })
            if row.prev_hash != expected_prev:
                failures.append({
                    "tenant_id": tid,
                    "event_id": row.id,
                    "seq": row.seq,
                    "reason": "prev_hash mismatch",
                })
            recomputed = compute_entry_hash(
                tenant_id=row.tenant_id,
                seq=row.seq,
                timestamp=row.timestamp,
                actor_user_id=row.actor_user_id,
                actor_role=row.actor_role,
                action=row.action,
                entity_type=row.entity_type,
                entity_id=row.entity_id,
                source=row.source,
                details_json=row.details_json,
                prev_hash=row.prev_hash,
            )
            if row.entry_hash != recomputed:
                failures.append({
                    "tenant_id": tid,
                    "event_id": row.id,
                    "seq": row.seq,
                    "reason": "entry_hash mismatch (row tampered)",
                })
            expected_prev = row.entry_hash
            expected_seq = row.seq + 1

        tips[tid] = expected_prev

        seals = (
            db.query(AuditDailySeal)
            .filter(AuditDailySeal.tenant_id == tid)
            .order_by(AuditDailySeal.seal_date.asc())
            .all()
        )
        for seal in seals:
            checked_seals += 1
            recomputed_seal = compute_seal_hash(
                tenant_id=seal.tenant_id,
                seal_date=seal.seal_date,
                first_seq=seal.first_seq,
                last_seq=seal.last_seq,
                entry_count=seal.entry_count,
                tip_hash=seal.tip_hash,
            )
            if seal.seal_hash != recomputed_seal:
                failures.append({
                    "tenant_id": tid,
                    "seal_id": seal.id,
                    "seal_date": seal.seal_date,
                    "reason": "seal_hash mismatch (seal tampered)",
                })
            if seal.entry_count > 0:
                tip_row = by_seq.get(seal.last_seq)
                if tip_row is None or tip_row.entry_hash != seal.tip_hash:
                    failures.append({
                        "tenant_id": tid,
                        "seal_id": seal.id,
                        "seal_date": seal.seal_date,
                        "reason": "seal tip_hash does not match audit chain entry",
                    })

    return {
        "valid": len(failures) == 0,
        "checked_entries": checked_entries,
        "checked_seals": checked_seals,
        "tips": tips,
        "failures": failures,
    }


def serialize_audit(row: AuditLog) -> dict[str, Any]:
    return {
        "id": row.id,
        "seq": row.seq,
        "tenant_id": row.tenant_id,
        "timestamp": row.timestamp,
        "actor_user_id": row.actor_user_id,
        "actor_role": row.actor_role,
        "action": row.action,
        "entity_type": row.entity_type,
        "entity_id": row.entity_id,
        "source": row.source,
        "data": json.loads(row.details_json),
        "prev_hash": row.prev_hash,
        "entry_hash": row.entry_hash,
    }

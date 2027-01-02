"""Core implementation of the six NexusOS seam-integrity rules (Annex I) and tenant helpers."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
from typing import Any, TypeVar

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from audit import append_audit
from database import (
    BayAllocation,
    BayTransfer,
    CheckoffEvent,
    ExceptionRecord,
    InboundLoad,
    InventoryItem,
    LoadLine,
    PositionPing,
    TelematicsSource,
    Truck,
    User,
    utcnow,
)

T = TypeVar("T")

VALID_RESOLUTION_CODES = frozenset({
    "CARRIER_CREDIT_ISSUED",
    "SUPPLIER_SHORT_SHIPPED",
    "FOUND_AT_DOCK",
    "COUNT_CORRECTED",
    "DAMAGE_CLAIM_FILED",
    "WRITTEN_OFF",
    "REVISION_ACCEPTED",
    "CONFLICT_RESOLVED_SERVER",
    "CONFLICT_RESOLVED_DEVICE",
    "DATA_RESTORED",
    "OTHER_DOCUMENTED",
})


def parse_iso(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def enforce_tenant_record(
    db: Session,
    *,
    model: type[T],
    record_id: str,
    caller: User,
    entity_type: str,
) -> T:
    """Fetch record scoped strictly to caller.tenant_id; log cross-tenant probe and return 404."""
    record = (
        db.query(model)
        .filter(model.id == record_id, model.tenant_id == caller.tenant_id)
        .first()
    )
    if record is not None:
        return record

    # Check if the ID belongs to another tenant so we can emit a security audit event
    # while still returning a uniform 404 (never leaking whether the ID exists).
    foreign = db.query(model).filter(model.id == record_id).first()
    if foreign is not None:
        append_audit(
            db,
            tenant_id=caller.tenant_id,
            action="CROSS_TENANT_ACCESS_DENIED",
            entity_type=entity_type,
            entity_id=record_id,
            details={"attempted_by": caller.id, "caller_tenant": caller.tenant_id},
            actor_user_id=caller.id,
            actor_role=caller.role,
            source="security",
        )
        db.commit()

    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{entity_type} not found.")


# ---------------------------------------------------------------------------
# Seam 1: Stale position & freshness
# ---------------------------------------------------------------------------

def compute_freshness(
    recorded_at: str | None,
    *,
    now: datetime | None = None,
    source_status: str = "GREEN",
) -> tuple[str, float | None]:
    """Freshness by recorded time: LIVE <=2m, DELAYED 2-15m, STALE 15-60m, NO SIGNAL >60m."""
    if not recorded_at:
        return "NO SIGNAL", None
    current = now or utcnow()
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    rec = parse_iso(recorded_at)
    age_minutes = max(0.0, (current - rec).total_seconds() / 60.0)

    if age_minutes > 60.0:
        label = "NO SIGNAL"
    elif age_minutes > 15.0:
        label = "STALE"
    elif age_minutes > 2.0:
        label = "DELAYED"
    else:
        label = "LIVE"

    # Seam 5 integration: revoked/RED telematics source degrades LIVE/DELAYED board label to STALE
    if source_status == "RED" and label in {"LIVE", "DELAYED"}:
        label = "STALE"

    return label, round(age_minutes, 2)


def ingest_position_ping(
    db: Session,
    *,
    caller: User,
    truck: Truck,
    lat: float,
    lon: float,
    recorded_at: str,
    source: str = "geotab",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record every ping in history; never let an older recorded_at overwrite a newer current point."""
    current = now or utcnow()
    rec_dt = parse_iso(recorded_at)

    ping = PositionPing(
        tenant_id=caller.tenant_id,
        truck_id=truck.id,
        lat=lat,
        lon=lon,
        recorded_at=rec_dt.isoformat(),
        ingested_at=current.isoformat(),
        source=source,
        is_simulated=truck.is_simulated,
    )
    db.add(ping)

    updated_current = False
    if truck.last_recorded_at is None or rec_dt > parse_iso(truck.last_recorded_at):
        truck.last_recorded_at = rec_dt.isoformat()
        truck.last_lat = lat
        truck.last_lon = lon
        truck.source = source
        updated_current = True

    freshness, age_min = compute_freshness(truck.last_recorded_at, now=current)
    # Never infer arrival from a stale or no-signal ping.
    arrival_inferred = False

    append_audit(
        db,
        tenant_id=caller.tenant_id,
        action="POSITION_PING_INGESTED",
        entity_type="truck",
        entity_id=truck.id,
        details={
            "ping_id": ping.id,
            "recorded_at": ping.recorded_at,
            "updated_current": updated_current,
            "freshness": freshness,
            "arrival_inferred": arrival_inferred,
        },
        actor_user_id=caller.id,
        actor_role=caller.role,
        source=source,
        timestamp=current,
    )
    db.commit()
    return {
        "ping_id": ping.id,
        "truck_id": truck.id,
        "updated_current": updated_current,
        "current_recorded_at": truck.last_recorded_at,
        "current_lat": truck.last_lat,
        "current_lon": truck.last_lon,
        "freshness": freshness,
        "age_minutes": age_min,
        "arrival_inferred": arrival_inferred,
    }


def _find_role_user(db: Session, tenant_id: str, role: str) -> User | None:
    return (
        db.query(User)
        .filter(User.tenant_id == tenant_id, User.role == role, User.is_active.is_(True))
        .order_by(User.created_at.asc())
        .first()
    )


def default_exception_owners(db: Session, tenant_id: str, fallback_user_id: str) -> tuple[str, str]:
    """Return (primary_owner_id, backup_owner_id) ensuring every exception has an owner."""
    dispatcher = _find_role_user(db, tenant_id, "dispatcher")
    owner = _find_role_user(db, tenant_id, "owner")
    primary = (dispatcher.id if dispatcher else None) or (owner.id if owner else fallback_user_id)
    backup = (owner.id if owner and owner.id != primary else None) or (
        dispatcher.id if dispatcher and dispatcher.id != primary else primary
    )
    return primary, backup


def create_owned_exception(
    db: Session,
    *,
    tenant_id: str,
    exception_type: str,
    details: dict[str, Any],
    actor: User,
    load_id: str | None = None,
    truck_id: str | None = None,
    owner_user_id: str | None = None,
    backup_owner_user_id: str | None = None,
    now: datetime | None = None,
) -> ExceptionRecord:
    current = now or utcnow()
    default_primary, default_backup = default_exception_owners(db, tenant_id, actor.id)
    primary = owner_user_id or default_primary
    backup = backup_owner_user_id or default_backup

    exc = ExceptionRecord(
        tenant_id=tenant_id,
        load_id=load_id,
        truck_id=truck_id,
        exception_type=exception_type,
        status="OPEN",
        owner_user_id=primary,
        backup_owner_user_id=backup,
        details_json=details,
        created_at=current.isoformat(),
    )
    db.add(exc)
    db.flush()
    append_audit(
        db,
        tenant_id=tenant_id,
        action="EXCEPTION_CREATED",
        entity_type="exception",
        entity_id=exc.id,
        details={
            "exception_type": exception_type,
            "owner_user_id": primary,
            "backup_owner_user_id": backup,
            "load_id": load_id,
            "truck_id": truck_id,
        },
        actor_user_id=actor.id,
        actor_role=actor.role,
        source="seam_rule",
        timestamp=current,
    )
    return exc


def check_stale_inbound_loads(
    db: Session,
    *,
    caller: User,
    now: datetime | None = None,
    threshold_minutes: float = 30.0,
) -> list[dict[str, Any]]:
    """Raise a 'stale_data' exception owned by dispatcher for inbound loads with no ping >=30 min."""
    current = now or utcnow()
    loads = (
        db.query(InboundLoad)
        .filter(
            InboundLoad.tenant_id == caller.tenant_id,
            InboundLoad.status.in_(("EXPECTED", "IN_TRANSIT", "ARRIVING")),
        )
        .all()
    )
    created: list[dict[str, Any]] = []
    for load in loads:
        if not load.truck_id:
            continue
        truck = (
            db.query(Truck)
            .filter(Truck.id == load.truck_id, Truck.tenant_id == caller.tenant_id)
            .first()
        )
        if truck is None:
            continue
        freshness, age_min = compute_freshness(truck.last_recorded_at, now=current)
        if age_min is None or age_min >= threshold_minutes:
            existing = (
                db.query(ExceptionRecord)
                .filter(
                    ExceptionRecord.tenant_id == caller.tenant_id,
                    ExceptionRecord.load_id == load.id,
                    ExceptionRecord.exception_type == "stale_data",
                    ExceptionRecord.status == "OPEN",
                )
                .first()
            )
            if existing is None:
                exc = create_owned_exception(
                    db,
                    tenant_id=caller.tenant_id,
                    exception_type="stale_data",
                    details={
                        "truck_id": truck.id,
                        "freshness": freshness,
                        "age_minutes": age_min,
                        "threshold_minutes": threshold_minutes,
                    },
                    actor=caller,
                    load_id=load.id,
                    truck_id=truck.id,
                    now=current,
                )
                created.append({
                    "exception_id": exc.id,
                    "load_id": load.id,
                    "truck_id": truck.id,
                    "owner_user_id": exc.owner_user_id,
                    "freshness": freshness,
                    "age_minutes": age_min,
                })
    db.commit()
    return created


# ---------------------------------------------------------------------------
# Seam 2: Duplicate import & revision diff
# ---------------------------------------------------------------------------

def load_fingerprint(tenant_id: str, load_ref: str, consignor: str, load_date: str) -> str:
    raw = f"{tenant_id}|{load_ref.strip().upper()}|{consignor.strip().upper()}|{load_date.strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def compute_line_diff(
    existing_lines: list[LoadLine],
    incoming_lines: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    old_map = {line.sku: {"sku": line.sku, "description": line.description, "expected_qty": line.expected_qty} for line in existing_lines}
    new_map = {
        str(line["sku"]).strip(): {
            "sku": str(line["sku"]).strip(),
            "description": str(line.get("description", "")).strip(),
            "expected_qty": int(line["expected_qty"]),
        }
        for line in incoming_lines
    }
    diffs: list[dict[str, Any]] = []
    for sku in sorted(set(old_map) | set(new_map)):
        if sku not in old_map:
            diffs.append({"sku": sku, "change": "added", "old_qty": None, "new_qty": new_map[sku]["expected_qty"]})
        elif sku not in new_map:
            diffs.append({"sku": sku, "change": "removed", "old_qty": old_map[sku]["expected_qty"], "new_qty": None})
        elif old_map[sku]["expected_qty"] != new_map[sku]["expected_qty"]:
            diffs.append({
                "sku": sku,
                "change": "quantity_changed",
                "old_qty": old_map[sku]["expected_qty"],
                "new_qty": new_map[sku]["expected_qty"],
            })
    return diffs


def import_load_sheet(
    db: Session,
    *,
    caller: User,
    load_ref: str,
    consignor: str,
    load_date: str,
    destination_site: str,
    lines: list[dict[str, Any]],
    truck_id: str | None = None,
    expected_source: str = "sheet",
) -> dict[str, Any]:
    """Idempotent import on load fingerprint; changed lines return diff without applying until confirmed."""
    if truck_id:
        enforce_tenant_record(db, model=Truck, record_id=truck_id, caller=caller, entity_type="truck")

    fp = load_fingerprint(caller.tenant_id, load_ref, consignor, load_date)
    existing = (
        db.query(InboundLoad)
        .filter(InboundLoad.tenant_id == caller.tenant_id, InboundLoad.fingerprint == fp)
        .first()
    )

    if existing is None:
        load = InboundLoad(
            tenant_id=caller.tenant_id,
            load_ref=load_ref.strip(),
            consignor=consignor.strip(),
            load_date=load_date.strip(),
            fingerprint=fp,
            destination_site=destination_site.strip() or "Sydney Depot",
            truck_id=truck_id,
            expected_source=expected_source,
            revision=1,
            status="EXPECTED",
        )
        db.add(load)
        db.flush()
        for item in lines:
            db.add(LoadLine(
                tenant_id=caller.tenant_id,
                load_id=load.id,
                sku=str(item["sku"]).strip(),
                description=str(item.get("description", "")).strip(),
                expected_qty=int(item["expected_qty"]),
            ))
        append_audit(
            db,
            tenant_id=caller.tenant_id,
            action="LOAD_IMPORTED",
            entity_type="load",
            entity_id=load.id,
            details={"load_ref": load.load_ref, "fingerprint": fp, "line_count": len(lines), "revision": 1},
            actor_user_id=caller.id,
            actor_role=caller.role,
            source=expected_source,
        )
        db.commit()
        return {
            "status": "imported",
            "load_id": load.id,
            "fingerprint": fp,
            "revision": load.revision,
            "line_count": len(lines),
            "diff": [],
        }

    existing_lines = (
        db.query(LoadLine)
        .filter(LoadLine.load_id == existing.id, LoadLine.tenant_id == caller.tenant_id)
        .all()
    )
    diff = compute_line_diff(existing_lines, lines)
    if not diff:
        # Exact duplicate: idempotent 200, no extra load, no extra import event!
        return {
            "status": "duplicate",
            "load_id": existing.id,
            "fingerprint": fp,
            "revision": existing.revision,
            "line_count": len(existing_lines),
            "diff": [],
        }

    # Changed file: hold diff as pending revision; do NOT overwrite lines until explicit apply.
    existing.pending_revision_json = {
        "proposed_lines": [
            {
                "sku": str(item["sku"]).strip(),
                "description": str(item.get("description", "")).strip(),
                "expected_qty": int(item["expected_qty"]),
            }
            for item in lines
        ],
        "diff": diff,
        "proposed_at": utcnow().isoformat(),
        "proposed_by": caller.id,
    }
    db.commit()
    return {
        "status": "revision_pending",
        "load_id": existing.id,
        "fingerprint": fp,
        "revision": existing.revision,
        "requires_confirmation": True,
        "diff": diff,
    }


def apply_load_revision(db: Session, *, caller: User, load: InboundLoad) -> dict[str, Any]:
    """Apply a held revision; if the load was already checked off, raise an exception."""
    pending = load.pending_revision_json
    if not pending or not pending.get("proposed_lines"):
        raise HTTPException(status_code=400, detail="No pending revision to apply for this load.")

    proposed_lines = pending["proposed_lines"]
    diff = pending.get("diff", [])

    existing_lines = {
        line.sku: line
        for line in db.query(LoadLine)
        .filter(LoadLine.load_id == load.id, LoadLine.tenant_id == caller.tenant_id)
        .all()
    }
    proposed_skus = set()
    for item in proposed_lines:
        sku = item["sku"]
        proposed_skus.add(sku)
        if sku in existing_lines:
            existing_lines[sku].expected_qty = int(item["expected_qty"])
            if item.get("description"):
                existing_lines[sku].description = item["description"]
        else:
            db.add(LoadLine(
                tenant_id=caller.tenant_id,
                load_id=load.id,
                sku=sku,
                description=item.get("description", ""),
                expected_qty=int(item["expected_qty"]),
            ))

    for sku, line in existing_lines.items():
        if sku not in proposed_skus:
            db.delete(line)

    load.revision += 1
    load.pending_revision_json = None
    load.updated_at = utcnow().isoformat()

    append_audit(
        db,
        tenant_id=caller.tenant_id,
        action="LOAD_REVISION_APPLIED",
        entity_type="load",
        entity_id=load.id,
        details={"revision": load.revision, "diff": diff, "after_checkoff": load.checked_off},
        actor_user_id=caller.id,
        actor_role=caller.role,
        source="sheet_revision",
    )

    raised_exception_id = None
    if load.checked_off:
        exc = create_owned_exception(
            db,
            tenant_id=caller.tenant_id,
            exception_type="post_checkoff_revision",
            details={"load_id": load.id, "revision": load.revision, "diff": diff},
            actor=caller,
            load_id=load.id,
            truck_id=load.truck_id,
        )
        raised_exception_id = exc.id

    db.commit()
    return {
        "status": "revision_applied",
        "load_id": load.id,
        "revision": load.revision,
        "diff": diff,
        "exception_id": raised_exception_id,
    }


# ---------------------------------------------------------------------------
# Seam 3: Offline sync conflict & idempotent replay
# ---------------------------------------------------------------------------

def sync_offline_checkoffs(
    db: Session,
    *,
    caller: User,
    load: InboundLoad,
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Process offline dock check-off queue preserving device timestamps, detecting conflicts, ignoring replays."""
    accepted: list[dict[str, Any]] = []
    replayed: list[str] = []
    conflicts: list[dict[str, Any]] = []

    for ev in events:
        client_event_id = str(ev["client_event_id"]).strip()
        existing_ev = (
            db.query(CheckoffEvent)
            .filter(
                CheckoffEvent.tenant_id == caller.tenant_id,
                CheckoffEvent.client_event_id == client_event_id,
            )
            .first()
        )
        if existing_ev is not None:
            # Exact replay: ignore without double-counting or duplicating audit entries.
            replayed.append(client_event_id)
            continue

        sku = str(ev["sku"]).strip()
        line = (
            db.query(LoadLine)
            .filter(
                LoadLine.load_id == load.id,
                LoadLine.tenant_id == caller.tenant_id,
                LoadLine.sku == sku,
            )
            .first()
        )
        if line is None:
            raise HTTPException(status_code=404, detail=f"Load line SKU '{sku}' not found.")

        device_expected = int(ev["device_expected_qty"])
        server_expected = line.expected_qty
        counted_qty = int(ev["counted_qty"])
        device_ts = parse_iso(str(ev["device_timestamp"])).isoformat()
        variance_type = str(ev.get("variance_type") or ("short" if counted_qty < server_expected else ("over" if counted_qty > server_expected else "none")))
        reason_code = ev.get("reason_code")
        photo_hash = ev.get("photo_hash")

        conflict = device_expected != server_expected

        chk = CheckoffEvent(
            tenant_id=caller.tenant_id,
            load_id=load.id,
            line_id=line.id,
            client_event_id=client_event_id,
            device_timestamp=device_ts,
            device_expected_qty=device_expected,
            server_expected_qty=server_expected,
            counted_qty=counted_qty,
            variance_type=variance_type,
            reason_code=reason_code,
            photo_hash=photo_hash,
            actor_user_id=caller.id,
            conflict_detected=conflict,
        )
        db.add(chk)
        db.flush()

        # Keep device timestamp and counted quantity; never overwrite server_expected automatically on conflict.
        line.accepted_qty = counted_qty
        line.variance_type = variance_type
        line.reason_code = reason_code
        line.photo_hash = photo_hash
        line.checked_by = caller.id
        line.checked_at = device_ts
        load.checked_off = True
        load.status = "CONFLICT" if conflict else "CHECKED_OFF"
        load.updated_at = utcnow().isoformat()

        append_audit(
            db,
            tenant_id=caller.tenant_id,
            action="OFFLINE_CHECKOFF_SYNCED",
            entity_type="load_line",
            entity_id=line.id,
            details={
                "client_event_id": client_event_id,
                "device_timestamp": device_ts,
                "sku": sku,
                "device_expected_qty": device_expected,
                "server_expected_qty": server_expected,
                "counted_qty": counted_qty,
                "variance_type": variance_type,
                "conflict": conflict,
            },
            actor_user_id=caller.id,
            actor_role=caller.role,
            source="offline_sync",
        )

        conflict_exc_id = None
        if conflict:
            exc = create_owned_exception(
                db,
                tenant_id=caller.tenant_id,
                exception_type="offline_sync_conflict",
                details={
                    "client_event_id": client_event_id,
                    "sku": sku,
                    "device_expected_qty": device_expected,
                    "server_expected_qty": server_expected,
                    "counted_qty": counted_qty,
                    "device_timestamp": device_ts,
                    "requires_human_decision": True,
                },
                actor=caller,
                load_id=load.id,
                truck_id=load.truck_id,
            )
            conflict_exc_id = exc.id
            conflicts.append({
                "exception_id": exc.id,
                "client_event_id": client_event_id,
                "sku": sku,
                "device_expected_qty": device_expected,
                "server_expected_qty": server_expected,
                "counted_qty": counted_qty,
            })

        accepted.append({
            "checkoff_id": chk.id,
            "client_event_id": client_event_id,
            "sku": sku,
            "device_timestamp": device_ts,
            "counted_qty": counted_qty,
            "conflict": conflict,
            "conflict_exception_id": conflict_exc_id,
        })

    db.commit()
    return {
        "load_id": load.id,
        "accepted": accepted,
        "replayed_ignored": replayed,
        "conflicts": conflicts,
    }


# ---------------------------------------------------------------------------
# Seam 4: Wrong bay confirmation conflict & reconciled transfer
# ---------------------------------------------------------------------------

def confirm_bay_stock(
    db: Session,
    *,
    caller: User,
    bay_code: str,
    sku: str,
    name: str,
    quantity: int,
    load_id: str | None = None,
) -> dict[str, Any]:
    """Human confirmation of stock into a chosen bay; conflicting claim returns 409 with claimer & time."""
    if quantity <= 0:
        raise HTTPException(status_code=400, detail="Confirmed quantity must be positive.")
    bay = bay_code.strip().upper()
    if not bay:
        raise HTTPException(status_code=400, detail="A bay_code is required.")
    if load_id:
        enforce_tenant_record(db, model=InboundLoad, record_id=load_id, caller=caller, entity_type="load")

    existing = (
        db.query(BayAllocation)
        .filter(
            BayAllocation.tenant_id == caller.tenant_id,
            BayAllocation.bay_code == bay,
            BayAllocation.status == "OCCUPIED",
        )
        .first()
    )
    if existing is not None:
        claimer = db.query(User).filter(User.id == existing.claimed_by_user_id).first()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": f"Bay {bay} is already claimed.",
                "bay_code": bay,
                "claimed_by_user_id": existing.claimed_by_user_id,
                "claimed_by_name": claimer.name if claimer else existing.claimed_by_user_id,
                "claimed_at": existing.claimed_at,
            },
        )

    now_iso = utcnow().isoformat()
    alloc = BayAllocation(
        tenant_id=caller.tenant_id,
        bay_code=bay,
        load_id=load_id,
        sku=sku.strip(),
        quantity=quantity,
        claimed_by_user_id=caller.id,
        claimed_at=now_iso,
        status="OCCUPIED",
    )
    db.add(alloc)

    inv = (
        db.query(InventoryItem)
        .filter(
            InventoryItem.tenant_id == caller.tenant_id,
            InventoryItem.sku == sku.strip(),
            InventoryItem.bay_code == bay,
        )
        .first()
    )
    if inv is None:
        inv = InventoryItem(
            tenant_id=caller.tenant_id,
            sku=sku.strip(),
            name=name.strip() or sku.strip(),
            bay_code=bay,
            quantity=quantity,
            is_simulated=False,
        )
        db.add(inv)
    else:
        inv.quantity += quantity

    append_audit(
        db,
        tenant_id=caller.tenant_id,
        action="BAY_STOCK_CONFIRMED",
        entity_type="bay",
        entity_id=bay,
        details={"sku": sku.strip(), "quantity": quantity, "load_id": load_id},
        actor_user_id=caller.id,
        actor_role=caller.role,
        source="dock_confirmation",
    )
    db.commit()
    return {
        "allocation_id": alloc.id,
        "bay_code": bay,
        "sku": alloc.sku,
        "quantity": alloc.quantity,
        "claimed_by_user_id": caller.id,
        "claimed_at": now_iso,
    }


def transfer_bay_stock(
    db: Session,
    *,
    caller: User,
    from_bay: str,
    to_bay: str,
    sku: str,
    quantity: int,
    reason: str,
) -> dict[str, Any]:
    """Move stock between bays via a paired from->to transfer event; totals reconcile."""
    src = from_bay.strip().upper()
    dst = to_bay.strip().upper()
    if src == dst:
        raise HTTPException(status_code=400, detail="Source and destination bays must differ.")
    if quantity <= 0:
        raise HTTPException(status_code=400, detail="Transfer quantity must be positive.")
    if not reason.strip():
        raise HTTPException(status_code=400, detail="Transfer reason is required.")

    src_inv = (
        db.query(InventoryItem)
        .filter(
            InventoryItem.tenant_id == caller.tenant_id,
            InventoryItem.sku == sku.strip(),
            InventoryItem.bay_code == src,
        )
        .first()
    )
    if src_inv is None or src_inv.quantity < quantity:
        raise HTTPException(status_code=400, detail=f"Insufficient stock of {sku} in bay {src}.")

    src_inv.quantity -= quantity

    dst_inv = (
        db.query(InventoryItem)
        .filter(
            InventoryItem.tenant_id == caller.tenant_id,
            InventoryItem.sku == sku.strip(),
            InventoryItem.bay_code == dst,
        )
        .first()
    )
    if dst_inv is None:
        dst_inv = InventoryItem(
            tenant_id=caller.tenant_id,
            sku=sku.strip(),
            name=src_inv.name,
            bay_code=dst,
            quantity=quantity,
            is_simulated=src_inv.is_simulated,
        )
        db.add(dst_inv)
    else:
        dst_inv.quantity += quantity

    src_alloc = (
        db.query(BayAllocation)
        .filter(BayAllocation.tenant_id == caller.tenant_id, BayAllocation.bay_code == src)
        .first()
    )
    if src_alloc is not None:
        src_alloc.quantity = max(0, src_alloc.quantity - quantity)
        if src_alloc.quantity == 0:
            src_alloc.status = "VACANT"

    dst_alloc = (
        db.query(BayAllocation)
        .filter(BayAllocation.tenant_id == caller.tenant_id, BayAllocation.bay_code == dst)
        .first()
    )
    now_iso = utcnow().isoformat()
    if dst_alloc is None:
        db.add(BayAllocation(
            tenant_id=caller.tenant_id,
            bay_code=dst,
            sku=sku.strip(),
            quantity=quantity,
            claimed_by_user_id=caller.id,
            claimed_at=now_iso,
            status="OCCUPIED",
        ))
    else:
        dst_alloc.quantity += quantity
        dst_alloc.status = "OCCUPIED"
        dst_alloc.claimed_by_user_id = caller.id
        dst_alloc.claimed_at = now_iso

    transfer = BayTransfer(
        tenant_id=caller.tenant_id,
        from_bay=src,
        to_bay=dst,
        sku=sku.strip(),
        quantity=quantity,
        reason=reason.strip(),
        actor_user_id=caller.id,
        transferred_at=now_iso,
    )
    db.add(transfer)
    db.flush()

    ev_out = append_audit(
        db,
        tenant_id=caller.tenant_id,
        action="BAY_TRANSFER_OUT",
        entity_type="bay",
        entity_id=src,
        details={"transfer_id": transfer.id, "from_bay": src, "to_bay": dst, "sku": sku.strip(), "quantity": -quantity, "reason": reason.strip()},
        actor_user_id=caller.id,
        actor_role=caller.role,
        source="bay_transfer",
    )
    ev_in = append_audit(
        db,
        tenant_id=caller.tenant_id,
        action="BAY_TRANSFER_IN",
        entity_type="bay",
        entity_id=dst,
        details={"transfer_id": transfer.id, "from_bay": src, "to_bay": dst, "sku": sku.strip(), "quantity": quantity, "reason": reason.strip()},
        actor_user_id=caller.id,
        actor_role=caller.role,
        source="bay_transfer",
    )
    db.commit()
    return {
        "transfer_id": transfer.id,
        "from_bay": src,
        "to_bay": dst,
        "sku": sku.strip(),
        "quantity": quantity,
        "from_bay_remaining": src_inv.quantity,
        "to_bay_total": dst_inv.quantity,
        "audit_event_pair": [ev_out.id, ev_in.id],
    }


# ---------------------------------------------------------------------------
# Seam 5: Telematics revoked credential + exponential backoff
# ---------------------------------------------------------------------------

def get_or_create_telematics_source(db: Session, tenant_id: str, provider: str = "geotab") -> TelematicsSource:
    src = (
        db.query(TelematicsSource)
        .filter(TelematicsSource.tenant_id == tenant_id, TelematicsSource.provider == provider)
        .first()
    )
    if src is None:
        src = TelematicsSource(tenant_id=tenant_id, provider=provider, status="GREEN", credential_valid=True)
        db.add(src)
        db.flush()
    return src


def run_telematics_sync_cycle(
    db: Session,
    *,
    caller: User,
    provider: str = "geotab",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Run one sync cycle; revoked creds trigger backoff and flip source RED within 2 cycles + alert owner."""
    current = now or utcnow()
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)

    src = get_or_create_telematics_source(db, caller.tenant_id, provider)

    if src.next_retry_at is not None and current < parse_iso(src.next_retry_at):
        return {
            "provider": src.provider,
            "status": src.status,
            "skipped_backoff": True,
            "next_retry_at": src.next_retry_at,
            "consecutive_failures": src.consecutive_failures,
            "owner_alerted": src.owner_alerted_at is not None,
        }

    src.last_attempt_at = current.isoformat()
    if src.credential_valid:
        src.status = "GREEN"
        src.consecutive_failures = 0
        src.backoff_seconds = 60
        src.next_retry_at = None
        src.last_success_at = current.isoformat()
        db.commit()
        return {
            "provider": src.provider,
            "status": src.status,
            "skipped_backoff": False,
            "consecutive_failures": 0,
            "owner_alerted": False,
        }

    # Revoked credential path
    src.consecutive_failures += 1
    backoff = min(3600, 60 * (2 ** (src.consecutive_failures - 1)))
    src.backoff_seconds = backoff
    src.next_retry_at = (current + timedelta(seconds=backoff)).isoformat()

    if src.consecutive_failures >= 2:
        src.status = "RED"
        if src.owner_alerted_at is None:
            src.owner_alerted_at = current.isoformat()
            owner = _find_role_user(db, caller.tenant_id, "owner")
            append_audit(
                db,
                tenant_id=caller.tenant_id,
                action="SOURCE_OWNER_ALERTED",
                entity_type="telematics_source",
                entity_id=src.id,
                details={
                    "provider": src.provider,
                    "status": "RED",
                    "owner_user_id": owner.id if owner else caller.id,
                    "consecutive_failures": src.consecutive_failures,
                },
                actor_user_id=caller.id,
                actor_role=caller.role,
                source="telematics_sync",
                timestamp=current,
            )
    else:
        src.status = "DEGRADED"

    append_audit(
        db,
        tenant_id=caller.tenant_id,
        action="TELEMATICS_SYNC_FAILED",
        entity_type="telematics_source",
        entity_id=src.id,
        details={
            "provider": src.provider,
            "reason": "credential_revoked",
            "status": src.status,
            "consecutive_failures": src.consecutive_failures,
            "backoff_seconds": backoff,
            "next_retry_at": src.next_retry_at,
        },
        actor_user_id=caller.id,
        actor_role=caller.role,
        source="telematics_sync",
        timestamp=current,
    )
    db.commit()
    return {
        "provider": src.provider,
        "status": src.status,
        "skipped_backoff": False,
        "consecutive_failures": src.consecutive_failures,
        "backoff_seconds": backoff,
        "next_retry_at": src.next_retry_at,
        "owner_alerted": src.owner_alerted_at is not None,
    }


# ---------------------------------------------------------------------------
# Seam 6: Unowned exception escalation (24h -> dispatcher, 72h -> owner) & close code
# ---------------------------------------------------------------------------

def escalate_exceptions(
    db: Session,
    *,
    caller: User,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Escalate open exceptions at 24h -> dispatcher and 72h -> owner."""
    current = now or utcnow()
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)

    dispatcher = _find_role_user(db, caller.tenant_id, "dispatcher")
    owner = _find_role_user(db, caller.tenant_id, "owner")

    open_excs = (
        db.query(ExceptionRecord)
        .filter(
            ExceptionRecord.tenant_id == caller.tenant_id,
            ExceptionRecord.status == "OPEN",
        )
        .all()
    )

    escalated_24h: list[str] = []
    escalated_72h: list[str] = []

    for exc in open_excs:
        age_hours = (current - parse_iso(exc.created_at)).total_seconds() / 3600.0
        if age_hours >= 72.0 and exc.escalated_72h_at is None:
            if owner is not None:
                exc.owner_user_id = owner.id
            exc.escalated_72h_at = current.isoformat()
            if exc.escalated_24h_at is None:
                exc.escalated_24h_at = current.isoformat()
            escalated_72h.append(exc.id)
            append_audit(
                db,
                tenant_id=caller.tenant_id,
                action="EXCEPTION_ESCALATED_72H",
                entity_type="exception",
                entity_id=exc.id,
                details={"new_owner_user_id": exc.owner_user_id, "age_hours": round(age_hours, 2)},
                actor_user_id=caller.id,
                actor_role=caller.role,
                source="escalation_job",
                timestamp=current,
            )
        elif age_hours >= 24.0 and exc.escalated_24h_at is None:
            if dispatcher is not None:
                exc.owner_user_id = dispatcher.id
            elif owner is not None:
                exc.owner_user_id = owner.id
            exc.escalated_24h_at = current.isoformat()
            escalated_24h.append(exc.id)
            append_audit(
                db,
                tenant_id=caller.tenant_id,
                action="EXCEPTION_ESCALATED_24H",
                entity_type="exception",
                entity_id=exc.id,
                details={"new_owner_user_id": exc.owner_user_id, "age_hours": round(age_hours, 2)},
                actor_user_id=caller.id,
                actor_role=caller.role,
                source="escalation_job",
                timestamp=current,
            )

    db.commit()
    return {
        "checked": len(open_excs),
        "escalated_24h": escalated_24h,
        "escalated_72h": escalated_72h,
    }


def close_exception(
    db: Session,
    *,
    caller: User,
    exc: ExceptionRecord,
    resolution_code: str | None,
    note: str | None = None,
) -> ExceptionRecord:
    """Close an exception; requires a valid resolution_code (else 400)."""
    code = (resolution_code or "").strip().upper()
    if not code or code not in VALID_RESOLUTION_CODES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"A valid resolution_code is required to close an exception. Allowed: {sorted(VALID_RESOLUTION_CODES)}",
        )
    now_iso = utcnow().isoformat()
    exc.status = "CLOSED"
    exc.resolution_code = code
    exc.closed_at = now_iso
    exc.closed_by_user_id = caller.id
    if note:
        exc.details_json = {**(exc.details_json or {}), "close_note": note}

    append_audit(
        db,
        tenant_id=caller.tenant_id,
        action="EXCEPTION_CLOSED",
        entity_type="exception",
        entity_id=exc.id,
        details={"resolution_code": code, "note": note},
        actor_user_id=caller.id,
        actor_role=caller.role,
        source="api",
    )
    db.commit()
    db.refresh(exc)
    return exc

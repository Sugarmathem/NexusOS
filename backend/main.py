"""NexusOS FastAPI Engine — secured with Argon2id sessions, RBAC, tenant isolation,
append-only hash-chained audit trail, security headers, and the six seam rules.
"""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import hashlib
import io
import json
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

try:
    import ollama  # type: ignore
except ImportError:  # pragma: no cover - optional in CI/test environments
    ollama = None

from audit import append_audit, create_daily_seal, serialize_audit, verify_audit_chain
from config import get_settings
from database import (
    AuditDailySeal,
    AuditLog,
    BayAllocation,
    BayTransfer,
    CheckoffEvent,
    ExceptionRecord,
    InboundLoad,
    InventoryItem,
    LoadLine,
    PositionPing,
    TelematicsSource,
    Tenant,
    Trip,
    Truck,
    User,
    UserSession,
    get_db,
    init_db,
    utcnow,
)
from retention import run_retention
from seams import (
    apply_load_revision,
    check_stale_inbound_loads,
    close_exception,
    compute_freshness,
    confirm_bay_stock,
    create_owned_exception,
    enforce_tenant_record,
    escalate_exceptions,
    get_or_create_telematics_source,
    import_load_sheet,
    ingest_position_ping,
    parse_iso,
    run_telematics_sync_cycle,
    sync_offline_checkoffs,
    transfer_bay_stock,
)
from security import (
    SESSION_COOKIE_NAME,
    VALID_ROLES,
    create_session,
    extract_client_ip,
    extract_device_label,
    is_trusted_proxy_request,
    get_current_user,
    require_roles,
    revoke_session,
    revoke_user_sessions,
    verify_password,
)

init_db()

settings = get_settings()

app = FastAPI(
    title="NexusOS Engine",
    docs_url=None if settings.env == "production" else "/docs",
    redoc_url=None if settings.env == "production" else "/redoc",
    openapi_url=None if settings.env == "production" else "/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def https_and_security_headers_middleware(request: Request, call_next):
    """Enforce HTTPS redirect (301) when configured and attach strict security headers."""
    cfg = get_settings()
    if cfg.enforce_https:
        proto = request.url.scheme
        # Trust forwarded protocol only across the same explicit UDS boundary (single exact header, no duplicates/lists).
        if is_trusted_proxy_request(request):
            raw_proto = [
                v.decode("latin-1").strip().lower()
                for k, v in request.scope.get("headers", [])
                if k.lower() == b"x-forwarded-proto"
            ]
            if len(raw_proto) == 1 and raw_proto[0] in {"http", "https"}:
                proto = raw_proto[0]
        if proto != "https":
            https_url = str(request.url.replace(scheme="https"))
            return RedirectResponse(url=https_url, status_code=status.HTTP_301_MOVED_PERMANENTLY)

    response: Response = await call_next(request)
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=(self)"
    response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


STATUSES = {"ENROUTE", "LOADING", "DELIVERED", "DELAYED"}

# Authoritative route inventory: (METHOD, PATH) -> allowed roles ("PUBLIC" for exempt routes only)
ROUTE_INVENTORY: dict[tuple[str, str], tuple[str, ...]] = {
    ("GET", "/api/status"): ("PUBLIC",),
    ("POST", "/api/auth/login"): ("PUBLIC",),
    ("POST", "/api/auth/logout"): VALID_ROLES,
    ("GET", "/api/auth/me"): VALID_ROLES,
    ("GET", "/api/trucks"): VALID_ROLES,
    ("POST", "/api/trucks"): ("owner", "dispatcher"),
    ("PATCH", "/api/trucks/{truck_id}/status"): ("owner", "dispatcher", "receiving"),
    ("GET", "/api/inventory"): VALID_ROLES,
    ("GET", "/api/logs"): ("owner", "dispatcher", "viewer"),
    ("GET", "/api/audit/verify"): ("owner", "dispatcher"),
    ("POST", "/api/audit/seal"): ("owner",),
    ("GET", "/api/ai-insight"): VALID_ROLES,
    ("GET", "/api/insights"): VALID_ROLES,
    ("POST", "/api/chat"): VALID_ROLES,
    ("POST", "/api/positions"): ("owner", "dispatcher"),
    ("GET", "/api/positions/{truck_id}"): VALID_ROLES,
    ("POST", "/api/loads/import"): ("owner", "dispatcher"),
    ("GET", "/api/loads"): VALID_ROLES,
    ("GET", "/api/loads/{load_id}"): VALID_ROLES,
    ("POST", "/api/loads/{load_id}/apply-revision"): ("owner", "dispatcher"),
    ("POST", "/api/loads/check-stale"): ("owner", "dispatcher"),
    ("POST", "/api/loads/{load_id}/checkoffs/sync"): ("owner", "dispatcher", "receiving"),
    ("GET", "/api/bays"): VALID_ROLES,
    ("POST", "/api/bays/confirm"): ("owner", "dispatcher", "receiving"),
    ("POST", "/api/bays/transfer"): ("owner", "dispatcher", "receiving"),
    ("GET", "/api/exceptions"): VALID_ROLES,
    ("POST", "/api/exceptions"): ("owner", "dispatcher", "receiving"),
    ("PATCH", "/api/exceptions/{exc_id}/assign"): ("owner", "dispatcher"),
    ("POST", "/api/exceptions/escalate"): ("owner", "dispatcher"),
    ("POST", "/api/exceptions/{exc_id}/close"): ("owner", "dispatcher"),
    ("GET", "/api/telematics/health"): VALID_ROLES,
    ("POST", "/api/telematics/credential"): ("owner",),
    ("POST", "/api/telematics/sync"): ("owner", "dispatcher"),
    ("GET", "/api/tenant/export"): ("owner",),
    ("DELETE", "/api/tenant/data"): ("owner",),
    ("POST", "/api/admin/retention/run"): ("owner",),
    ("GET", "/api/admin/users/{user_id}/sessions"): ("owner",),
    ("POST", "/api/admin/users/{user_id}/sessions/revoke"): ("owner",),
    ("GET", "/api/security/route-inventory"): ("owner",),
}


def _truck_to_dict(truck: Truck, *, source_status: str = "GREEN", now: datetime | None = None) -> dict[str, Any]:
    freshness, age_minutes = compute_freshness(truck.last_recorded_at, now=now, source_status=source_status)
    return {
        "id": truck.id,
        "truck_code": truck.truck_code,
        "tenant_id": truck.tenant_id,
        "driver": truck.driver_name,
        "status": truck.status,
        "location": truck.location,
        "eta_minutes": truck.eta_minutes,
        "cargo_weight_lbs": truck.cargo_weight_lbs,
        "health_score": truck.health_score,
        "cargo_list": truck.cargo_list or [],
        "delayed_since": truck.delayed_since,
        "last_recorded_at": truck.last_recorded_at,
        "last_lat": truck.last_lat,
        "last_lon": truck.last_lon,
        "source": truck.source,
        "is_simulated": truck.is_simulated,
        "freshness": freshness,
        "age_minutes": age_minutes,
    }


def _exception_to_dict(exc: ExceptionRecord) -> dict[str, Any]:
    return {
        "id": exc.id,
        "tenant_id": exc.tenant_id,
        "load_id": exc.load_id,
        "truck_id": exc.truck_id,
        "exception_type": exc.exception_type,
        "status": exc.status,
        "owner_user_id": exc.owner_user_id,
        "backup_owner_user_id": exc.backup_owner_user_id,
        "resolution_code": exc.resolution_code,
        "details": exc.details_json or {},
        "created_at": exc.created_at,
        "escalated_24h_at": exc.escalated_24h_at,
        "escalated_72h_at": exc.escalated_72h_at,
        "closed_at": exc.closed_at,
        "closed_by_user_id": exc.closed_by_user_id,
    }


# ---------------------------------------------------------------------------
# Public routes (EXEMPT: health + login ONLY)
# ---------------------------------------------------------------------------

@app.get("/api/status")
async def health_check():
    return {"status": "online", "engine": "nexusos-secure", "auth": "required"}


class LoginRequest(BaseModel):
    email: str
    password: str
    device_label: str | None = None


@app.post("/api/auth/login")
async def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    user = db.query(User).filter(func.lower(User.email) == email).first()
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    cfg = get_settings()
    resolved_device = extract_device_label(request, body.device_label)
    client_ip = extract_client_ip(request)
    role_ttl_hours = cfg.ttl_hours_for_role(user.role)
    role_idle_minutes = cfg.idle_timeout_minutes_for_role(user.role)

    raw_token, sess = create_session(
        db,
        user,
        ttl_hours=role_ttl_hours,
        device_label=resolved_device,
        client_ip=client_ip,
    )
    append_audit(
        db,
        tenant_id=user.tenant_id,
        action="USER_LOGIN",
        entity_type="session",
        entity_id=sess.id,
        details={
            "email": user.email,
            "role": user.role,
            "device_label": resolved_device,
            "client_ip": client_ip,
            "ttl_hours": role_ttl_hours,
            "idle_timeout_minutes": role_idle_minutes,
        },
        actor_user_id=user.id,
        actor_role=user.role,
        source="auth",
    )
    db.commit()

    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        secure=cfg.cookie_secure,
        samesite="lax",
        max_age=role_ttl_hours * 3600,
    )
    return {
        "token": raw_token,
        "session_id": sess.id,
        "device_label": sess.device_label,
        "ttl_hours": role_ttl_hours,
        "idle_timeout_minutes": role_idle_minutes,
        "expires_at": sess.expires_at,
        "user": {
            "id": user.id,
            "tenant_id": user.tenant_id,
            "email": user.email,
            "name": user.name,
            "role": user.role,
        },
    }


# ---------------------------------------------------------------------------
# Authenticated session routes
# ---------------------------------------------------------------------------

@app.post("/api/auth/logout")
async def logout(
    request: Request,
    response: Response,
    current_user: User = Depends(require_roles(*VALID_ROLES)),
    db: Session = Depends(get_db),
):
    raw_token = getattr(request.state, "raw_token", None)
    if raw_token:
        revoke_session(db, raw_token)
    append_audit(
        db,
        tenant_id=current_user.tenant_id,
        action="USER_LOGOUT",
        entity_type="session",
        entity_id=getattr(request.state, "session_id", "unknown"),
        details={"user_id": current_user.id},
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        source="auth",
    )
    db.commit()
    response.delete_cookie(SESSION_COOKIE_NAME)
    return {"status": "logged_out"}


@app.get("/api/auth/me")
async def me(current_user: User = Depends(require_roles(*VALID_ROLES))):
    return {
        "id": current_user.id,
        "tenant_id": current_user.tenant_id,
        "email": current_user.email,
        "name": current_user.name,
        "role": current_user.role,
    }


# ---------------------------------------------------------------------------
# Trucks & Inventory (strictly tenant-scoped)
# ---------------------------------------------------------------------------

@app.get("/api/trucks")
async def read_trucks(
    request: Request,
    search: str | None = None,
    as_of: str | None = None,
    current_user: User = Depends(require_roles(*VALID_ROLES)),
    db: Session = Depends(get_db),
):
    src = (
        db.query(TelematicsSource)
        .filter(TelematicsSource.tenant_id == current_user.tenant_id, TelematicsSource.provider == "geotab")
        .first()
    )
    source_status = src.status if src else "GREEN"
    now = parse_iso(as_of) if as_of else utcnow()

    query = db.query(Truck).filter(Truck.tenant_id == current_user.tenant_id)
    if search:
        needle = search.lower()
        query = query.filter(
            or_(
                func.lower(Truck.id).contains(needle),
                func.lower(Truck.truck_code).contains(needle),
                func.lower(Truck.driver_name).contains(needle),
                func.lower(Truck.location).contains(needle),
            )
        )
    trucks = query.order_by(Truck.truck_code).all()
    append_audit(
        db,
        tenant_id=current_user.tenant_id,
        action="TRUCKS_VIEWED",
        entity_type="truck_list",
        entity_id=current_user.tenant_id,
        details={"search": search, "result_count": len(trucks), "client_ip": extract_client_ip(request)},
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        source="read_audit",
    )
    db.commit()
    return [_truck_to_dict(t, source_status=source_status, now=now) for t in trucks]


class TruckCreate(BaseModel):
    truck_code: str
    driver_name: str
    status: str = "ENROUTE"
    location: str = "Sydney Depot"
    eta_minutes: int = 0
    cargo_weight_lbs: int = 0
    cargo_list: list[dict[str, Any]] = Field(default_factory=list)
    health_score: int = 100
    is_simulated: bool = True

    @field_validator("status")
    @classmethod
    def validate_status(cls, value: str) -> str:
        normalized = value.upper()
        if normalized not in STATUSES:
            raise ValueError("A valid truck status is required.")
        return normalized


@app.post("/api/trucks", status_code=status.HTTP_201_CREATED)
async def create_truck(
    body: TruckCreate,
    current_user: User = Depends(require_roles("owner", "dispatcher")),
    db: Session = Depends(get_db),
):
    # tenant_id is ALWAYS taken from the authenticated session, never from request body
    clean_code = body.truck_code.strip()
    existing = (
        db.query(Truck)
        .filter(Truck.tenant_id == current_user.tenant_id, Truck.truck_code == clean_code)
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Truck code '{clean_code}' already exists for this tenant.",
        )
    truck = Truck(
        tenant_id=current_user.tenant_id,
        truck_code=clean_code,
        driver_name=body.driver_name.strip(),
        status=body.status,
        location=body.location.strip(),
        eta_minutes=body.eta_minutes,
        cargo_weight_lbs=body.cargo_weight_lbs,
        cargo_list=body.cargo_list,
        health_score=body.health_score,
        is_simulated=body.is_simulated,
        source="SIMULATED" if body.is_simulated else "geotab",
    )
    db.add(truck)
    db.flush()
    append_audit(
        db,
        tenant_id=current_user.tenant_id,
        action="TRUCK_CREATED",
        entity_type="truck",
        entity_id=truck.id,
        details={"truck_code": truck.truck_code, "is_simulated": truck.is_simulated},
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    db.commit()
    db.refresh(truck)
    return _truck_to_dict(truck)


class StatusUpdate(BaseModel):
    status: str

    @field_validator("status")
    @classmethod
    def validate_status(cls, value: str) -> str:
        normalized = value.upper()
        if normalized not in STATUSES:
            raise ValueError("A valid truck status is required.")
        return normalized


@app.patch("/api/trucks/{truck_id}/status")
async def update_truck_status(
    truck_id: str,
    body: StatusUpdate,
    current_user: User = Depends(require_roles("owner", "dispatcher", "receiving")),
    db: Session = Depends(get_db),
):
    truck = enforce_tenant_record(db, model=Truck, record_id=truck_id, caller=current_user, entity_type="truck")
    previous_status = truck.status
    truck.status = body.status

    append_audit(
        db,
        tenant_id=current_user.tenant_id,
        action="TRUCK_STATUS_CHANGE",
        entity_type="truck",
        entity_id=truck.id,
        details={"old": previous_status, "new": body.status},
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )

    if body.status == "DELAYED" and previous_status != "DELAYED":
        truck.delayed_since = utcnow().isoformat()
    elif previous_status == "DELAYED" and body.status != "DELAYED":
        truck.delayed_since = None

    inventory_changes = []
    if body.status == "DELIVERED" and previous_status != "DELIVERED":
        truck.eta_minutes = 0
        for cargo_item in truck.cargo_list or []:
            sku = cargo_item.get("sku")
            quantity = int(cargo_item.get("quantity", 0) or 0)
            if not sku or quantity <= 0:
                continue
            item = (
                db.query(InventoryItem)
                .filter(InventoryItem.tenant_id == current_user.tenant_id, InventoryItem.sku == sku)
                .first()
            )
            if item is None:
                continue
            decremented = min(quantity, item.quantity)
            item.quantity -= decremented
            inventory_changes.append({
                "sku": sku,
                "name": item.name,
                "decremented": decremented,
                "remaining": item.quantity,
            })
            append_audit(
                db,
                tenant_id=current_user.tenant_id,
                action="INVENTORY_DECREMENT",
                entity_type="inventory",
                entity_id=item.id,
                details={"sku": sku, "amount": decremented, "reason": "delivery"},
                actor_user_id=current_user.id,
                actor_role=current_user.role,
            )

    db.commit()
    db.refresh(truck)
    return {"updated_truck": _truck_to_dict(truck), "inventory_changes": inventory_changes}


@app.get("/api/inventory")
async def read_inventory(
    request: Request,
    search: str | None = None,
    current_user: User = Depends(require_roles(*VALID_ROLES)),
    db: Session = Depends(get_db),
):
    query = db.query(InventoryItem).filter(InventoryItem.tenant_id == current_user.tenant_id)
    if search:
        needle = search.lower()
        query = query.filter(
            or_(
                func.lower(InventoryItem.sku).contains(needle),
                func.lower(InventoryItem.name).contains(needle),
                func.lower(InventoryItem.bay_code).contains(needle),
            )
        )
    items = query.order_by(InventoryItem.sku, InventoryItem.bay_code).all()
    append_audit(
        db,
        tenant_id=current_user.tenant_id,
        action="INVENTORY_VIEWED",
        entity_type="inventory",
        entity_id=current_user.tenant_id,
        details={"search": search, "result_count": len(items), "client_ip": extract_client_ip(request)},
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        source="read_audit",
    )
    db.commit()
    return [
        {
            "id": item.id,
            "sku": item.sku,
            "name": item.name,
            "bay_code": item.bay_code,
            "quantity": item.quantity,
            "is_simulated": item.is_simulated,
        }
        for item in items
    ]


# ---------------------------------------------------------------------------
# Audit trail (persistent, append-only, hash-chained, daily seal, verify)
# ---------------------------------------------------------------------------

def _parse_filter_bound(raw: str, *, end_of_day: bool = False) -> datetime:
    value = raw.strip()
    try:
        if len(value) == 10 and value[4] == "-" and value[7] == "-":
            dt = datetime.fromisoformat(value)
            if end_of_day:
                dt = dt.replace(hour=23, minute=59, second=59, microsecond=999999)
            return dt.replace(tzinfo=timezone.utc)
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid date/timestamp filter '{raw}'. Use ISO-8601 or YYYY-MM-DD.",
        ) from exc


@app.get("/api/logs")
async def read_audit_logs(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    actor_user_id: str | None = Query(default=None),
    action: str | None = Query(default=None),
    since: str | None = Query(default=None),
    until: str | None = Query(default=None),
    current_user: User = Depends(require_roles("owner", "dispatcher", "viewer")),
    db: Session = Depends(get_db),
):
    since_dt = _parse_filter_bound(since, end_of_day=False) if since else None
    until_dt = _parse_filter_bound(until, end_of_day=True) if until else None

    query = db.query(AuditLog).filter(AuditLog.tenant_id == current_user.tenant_id)
    if actor_user_id:
        query = query.filter(AuditLog.actor_user_id == actor_user_id.strip())
    if action:
        query = query.filter(AuditLog.action == action.strip())

    if since_dt is not None or until_dt is not None:
        candidates = query.order_by(AuditLog.seq.desc()).all()
        rows: list[AuditLog] = []
        for row in candidates:
            row_dt = parse_iso(row.timestamp).astimezone(timezone.utc)
            if since_dt is not None and row_dt < since_dt:
                continue
            if until_dt is not None and row_dt > until_dt:
                continue
            rows.append(row)
            if len(rows) >= limit:
                break
    else:
        rows = query.order_by(AuditLog.seq.desc()).limit(limit).all()

    serialized = [serialize_audit(r) for r in rows]
    append_audit(
        db,
        tenant_id=current_user.tenant_id,
        action="AUDIT_LOGS_VIEWED",
        entity_type="audit_logs",
        entity_id=current_user.tenant_id,
        details={
            "actor_user_id_filter": actor_user_id,
            "action_filter": action,
            "since": since,
            "until": until,
            "limit": limit,
            "result_count": len(serialized),
            "client_ip": extract_client_ip(request),
        },
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        source="read_audit",
    )
    db.commit()
    return serialized


@app.get("/api/audit/verify")
async def verify_audit(
    current_user: User = Depends(require_roles("owner", "dispatcher")),
    db: Session = Depends(get_db),
):
    return verify_audit_chain(db, tenant_id=current_user.tenant_id)


class SealRequest(BaseModel):
    seal_date: str | None = None


@app.post("/api/audit/seal")
async def seal_audit_day(
    body: SealRequest,
    current_user: User = Depends(require_roles("owner")),
    db: Session = Depends(get_db),
):
    seal = create_daily_seal(
        db,
        tenant_id=current_user.tenant_id,
        seal_date=body.seal_date,
        sealed_by_user_id=current_user.id,
    )
    db.commit()
    return {
        "id": seal.id,
        "tenant_id": seal.tenant_id,
        "seal_date": seal.seal_date,
        "first_seq": seal.first_seq,
        "last_seq": seal.last_seq,
        "entry_count": seal.entry_count,
        "tip_hash": seal.tip_hash,
        "seal_hash": seal.seal_hash,
        "sealed_at": seal.sealed_at,
    }


# ---------------------------------------------------------------------------
# Read-only cited AI endpoints (tenant-scoped)
# ---------------------------------------------------------------------------

@app.get("/api/ai-insight")
async def get_ai_insight(
    current_user: User = Depends(require_roles(*VALID_ROLES)),
    db: Session = Depends(get_db),
):
    items = db.query(InventoryItem).filter(InventoryItem.tenant_id == current_user.tenant_id).all()
    trucks = db.query(Truck).filter(Truck.tenant_id == current_user.tenant_id).all()
    now = utcnow()
    low_stock = [
        {"id": item.id, "sku": item.sku, "name": item.name, "bay_code": item.bay_code, "quantity": item.quantity}
        for item in items
        if item.quantity < 20
    ]
    stale_delayed = [
        truck
        for truck in trucks
        if truck.status == "DELAYED"
        and truck.delayed_since
        and (now - parse_iso(truck.delayed_since)).total_seconds() > 2 * 3600
    ]
    citations: list[str] = []
    alerts: list[str] = []
    for item in low_stock:
        citations.append(f"inventory:{item['id']}")
        alerts.append(f"Critical Alert: {item['sku']} is low ({item['quantity']} units) [ref: inventory:{item['id']}].")
    for truck in stale_delayed:
        citations.append(f"truck:{truck.id}")
        alerts.append(f"{truck.truck_code} is delayed at {truck.location} [ref: truck:{truck.id}].")

    insight_text = " ".join(alerts) if alerts else "All systems nominal: stock levels healthy and no delayed trucks."
    severity = "high" if low_stock else ("medium" if stale_delayed else "low")
    total_trucks = len(trucks)
    avg_health = round(sum(t.health_score for t in trucks) / total_trucks, 1) if total_trucks else 0

    return {
        "insight_text": insight_text,
        "severity": severity,
        "read_only": True,
        "citations": citations,
        "details": {
            "critical_items": low_stock,
            "delayed_trucks": [
                {
                    "id": t.id,
                    "truck_code": t.truck_code,
                    "location": t.location,
                    "delayed_hours": round((now - parse_iso(t.delayed_since)).total_seconds() / 3600, 1)
                    if t.delayed_since
                    else 0.0,
                }
                for t in trucks
                if t.status == "DELAYED"
            ],
            "fleet_health": {
                "avg_health_score": avg_health,
                "total_trucks": total_trucks,
                "active_trucks": sum(1 for t in trucks if t.status in {"ENROUTE", "LOADING"}),
                "delayed_trucks": len(stale_delayed),
            },
            "stock": {
                "total_skus": len(items),
                "total_units": sum(i.quantity for i in items),
                "healthy_skus": sum(1 for i in items if i.quantity >= 20),
                "low_stock_count": len(low_stock),
            },
        },
    }


@app.get("/api/insights")
async def get_insights(
    current_user: User = Depends(require_roles(*VALID_ROLES)),
    db: Session = Depends(get_db),
):
    trucks = db.query(Truck).filter(Truck.tenant_id == current_user.tenant_id).all()
    items = db.query(InventoryItem).filter(InventoryItem.tenant_id == current_user.tenant_id).all()
    return {
        "tenant_id": current_user.tenant_id,
        "read_only": True,
        "at_risk_deliveries": [
            {"truck_id": t.id, "truck_code": t.truck_code, "reason": t.status, "location": t.location}
            for t in trucks
            if t.status == "DELAYED"
        ],
        "inventory_alerts": [
            {"id": i.id, "sku": i.sku, "bay_code": i.bay_code, "quantity": i.quantity, "status": "Low Stock"}
            for i in items
            if i.quantity < 20
        ],
    }


class ChatRequest(BaseModel):
    text: str


@app.post("/api/chat")
async def chat_with_ai(
    body: ChatRequest,
    current_user: User = Depends(require_roles(*VALID_ROLES)),
    db: Session = Depends(get_db),
):
    """Read-only AI query endpoint citing the caller's tenant records only."""
    truck_count = db.query(Truck).filter(Truck.tenant_id == current_user.tenant_id).count()
    exc_count = (
        db.query(ExceptionRecord)
        .filter(ExceptionRecord.tenant_id == current_user.tenant_id, ExceptionRecord.status == "OPEN")
        .count()
    )
    if ollama is None:
        return {
            "read_only": True,
            "response": (
                f"Tenant {current_user.tenant_id} currently has {truck_count} trucks and "
                f"{exc_count} open exceptions. Local LLM runtime is not connected."
            ),
            "citations": [f"tenant:{current_user.tenant_id}"],
        }
    try:
        resp = ollama.chat(
            model=get_settings().ollama_model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        f"You are read-only NexusOS assistant for tenant {current_user.tenant_id}. "
                        f"Known facts: {truck_count} trucks, {exc_count} open exceptions. Never invent data."
                    ),
                },
                {"role": "user", "content": body.text},
            ],
        )
        return {"read_only": True, "response": resp["message"]["content"], "citations": [f"tenant:{current_user.tenant_id}"]}
    except Exception:
        return {
            "read_only": True,
            "response": (
                f"Tenant {current_user.tenant_id} currently has {truck_count} trucks and "
                f"{exc_count} open exceptions. Local LLM is unavailable."
            ),
            "citations": [f"tenant:{current_user.tenant_id}"],
        }


# ---------------------------------------------------------------------------
# Seam 1 endpoints: Position pings & freshness
# ---------------------------------------------------------------------------

class PositionIngestRequest(BaseModel):
    truck_id: str
    lat: float
    lon: float
    recorded_at: str
    source: str = "geotab"
    as_of: str | None = None


@app.post("/api/positions")
async def ingest_position(
    body: PositionIngestRequest,
    current_user: User = Depends(require_roles("owner", "dispatcher")),
    db: Session = Depends(get_db),
):
    truck = enforce_tenant_record(db, model=Truck, record_id=body.truck_id, caller=current_user, entity_type="truck")
    now = parse_iso(body.as_of) if body.as_of else utcnow()
    return ingest_position_ping(
        db,
        caller=current_user,
        truck=truck,
        lat=body.lat,
        lon=body.lon,
        recorded_at=body.recorded_at,
        source=body.source,
        now=now,
    )


@app.get("/api/positions/{truck_id}")
async def get_truck_positions(
    truck_id: str,
    as_of: str | None = None,
    current_user: User = Depends(require_roles(*VALID_ROLES)),
    db: Session = Depends(get_db),
):
    truck = enforce_tenant_record(db, model=Truck, record_id=truck_id, caller=current_user, entity_type="truck")
    src = (
        db.query(TelematicsSource)
        .filter(TelematicsSource.tenant_id == current_user.tenant_id, TelematicsSource.provider == "geotab")
        .first()
    )
    source_status = src.status if src else "GREEN"
    now = parse_iso(as_of) if as_of else utcnow()
    freshness, age_min = compute_freshness(truck.last_recorded_at, now=now, source_status=source_status)

    history = (
        db.query(PositionPing)
        .filter(PositionPing.tenant_id == current_user.tenant_id, PositionPing.truck_id == truck.id)
        .order_by(PositionPing.recorded_at.desc())
        .all()
    )
    return {
        "truck_id": truck.id,
        "current": {
            "recorded_at": truck.last_recorded_at,
            "lat": truck.last_lat,
            "lon": truck.last_lon,
            "source": truck.source,
            "freshness": freshness,
            "age_minutes": age_min,
        },
        "history": [
            {
                "id": p.id,
                "lat": p.lat,
                "lon": p.lon,
                "recorded_at": p.recorded_at,
                "ingested_at": p.ingested_at,
                "source": p.source,
            }
            for p in history
        ],
    }


# ---------------------------------------------------------------------------
# Seam 2 & 3 endpoints: Load import, revision diff, stale check, offline sync
# ---------------------------------------------------------------------------

class LoadLineInput(BaseModel):
    sku: str
    description: str = ""
    expected_qty: int = Field(..., ge=0)


class LoadImportRequest(BaseModel):
    load_ref: str
    consignor: str
    load_date: str
    destination_site: str = "Sydney Depot"
    truck_id: str | None = None
    expected_source: str = "sheet"
    lines: list[LoadLineInput] = Field(..., min_length=1)


@app.post("/api/loads/import")
async def import_load(
    body: LoadImportRequest,
    current_user: User = Depends(require_roles("owner", "dispatcher")),
    db: Session = Depends(get_db),
):
    return import_load_sheet(
        db,
        caller=current_user,
        load_ref=body.load_ref,
        consignor=body.consignor,
        load_date=body.load_date,
        destination_site=body.destination_site,
        lines=[line.model_dump() for line in body.lines],
        truck_id=body.truck_id,
        expected_source=body.expected_source,
    )


@app.get("/api/loads")
async def list_loads(
    request: Request,
    current_user: User = Depends(require_roles(*VALID_ROLES)),
    db: Session = Depends(get_db),
):
    loads = (
        db.query(InboundLoad)
        .filter(InboundLoad.tenant_id == current_user.tenant_id)
        .order_by(InboundLoad.created_at.desc())
        .all()
    )
    append_audit(
        db,
        tenant_id=current_user.tenant_id,
        action="LOADS_VIEWED",
        entity_type="load_list",
        entity_id=current_user.tenant_id,
        details={"result_count": len(loads), "client_ip": extract_client_ip(request)},
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        source="read_audit",
    )
    db.commit()
    return [
        {
            "id": l.id,
            "tenant_id": l.tenant_id,
            "load_ref": l.load_ref,
            "consignor": l.consignor,
            "load_date": l.load_date,
            "fingerprint": l.fingerprint,
            "truck_id": l.truck_id,
            "revision": l.revision,
            "status": l.status,
            "checked_off": l.checked_off,
            "has_pending_revision": l.pending_revision_json is not None,
        }
        for l in loads
    ]


@app.get("/api/loads/{load_id}")
async def get_load(
    load_id: str,
    request: Request,
    current_user: User = Depends(require_roles(*VALID_ROLES)),
    db: Session = Depends(get_db),
):
    load = enforce_tenant_record(db, model=InboundLoad, record_id=load_id, caller=current_user, entity_type="load")
    lines = (
        db.query(LoadLine)
        .filter(LoadLine.load_id == load.id, LoadLine.tenant_id == current_user.tenant_id)
        .order_by(LoadLine.sku)
        .all()
    )
    append_audit(
        db,
        tenant_id=current_user.tenant_id,
        action="LOAD_VIEWED",
        entity_type="load",
        entity_id=load.id,
        details={"load_ref": load.load_ref, "line_count": len(lines), "client_ip": extract_client_ip(request)},
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        source="read_audit",
    )
    db.commit()
    return {
        "id": load.id,
        "tenant_id": load.tenant_id,
        "load_ref": load.load_ref,
        "consignor": load.consignor,
        "load_date": load.load_date,
        "fingerprint": load.fingerprint,
        "truck_id": load.truck_id,
        "revision": load.revision,
        "status": load.status,
        "checked_off": load.checked_off,
        "pending_revision": load.pending_revision_json,
        "lines": [
            {
                "id": ln.id,
                "sku": ln.sku,
                "description": ln.description,
                "expected_qty": ln.expected_qty,
                "accepted_qty": ln.accepted_qty,
                "variance_type": ln.variance_type,
                "reason_code": ln.reason_code,
                "checked_by": ln.checked_by,
                "checked_at": ln.checked_at,
            }
            for ln in lines
        ],
    }


@app.post("/api/loads/{load_id}/apply-revision")
async def apply_revision(
    load_id: str,
    current_user: User = Depends(require_roles("owner", "dispatcher")),
    db: Session = Depends(get_db),
):
    load = enforce_tenant_record(db, model=InboundLoad, record_id=load_id, caller=current_user, entity_type="load")
    return apply_load_revision(db, caller=current_user, load=load)


class StaleCheckRequest(BaseModel):
    as_of: str | None = None
    threshold_minutes: float = 30.0


@app.post("/api/loads/check-stale")
async def check_stale_loads(
    body: StaleCheckRequest,
    current_user: User = Depends(require_roles("owner", "dispatcher")),
    db: Session = Depends(get_db),
):
    now = parse_iso(body.as_of) if body.as_of else utcnow()
    created = check_stale_inbound_loads(db, caller=current_user, now=now, threshold_minutes=body.threshold_minutes)
    return {"created_exceptions": created}


class OfflineCheckoffItem(BaseModel):
    client_event_id: str
    sku: str
    device_expected_qty: int = Field(..., ge=0)
    counted_qty: int = Field(..., ge=0)
    device_timestamp: str
    variance_type: str | None = None
    reason_code: str | None = None
    photo_hash: str | None = None


class OfflineSyncRequest(BaseModel):
    events: list[OfflineCheckoffItem] = Field(..., min_length=1)


@app.post("/api/loads/{load_id}/checkoffs/sync")
async def sync_checkoffs(
    load_id: str,
    body: OfflineSyncRequest,
    current_user: User = Depends(require_roles("owner", "dispatcher", "receiving")),
    db: Session = Depends(get_db),
):
    load = enforce_tenant_record(db, model=InboundLoad, record_id=load_id, caller=current_user, entity_type="load")
    return sync_offline_checkoffs(
        db,
        caller=current_user,
        load=load,
        events=[ev.model_dump() for ev in body.events],
    )


# ---------------------------------------------------------------------------
# Seam 4 endpoints: Bay confirmation & transfer
# ---------------------------------------------------------------------------

@app.get("/api/bays")
async def list_bays(
    current_user: User = Depends(require_roles(*VALID_ROLES)),
    db: Session = Depends(get_db),
):
    allocs = (
        db.query(BayAllocation)
        .filter(BayAllocation.tenant_id == current_user.tenant_id)
        .order_by(BayAllocation.bay_code)
        .all()
    )
    return [
        {
            "id": a.id,
            "bay_code": a.bay_code,
            "sku": a.sku,
            "quantity": a.quantity,
            "status": a.status,
            "claimed_by_user_id": a.claimed_by_user_id,
            "claimed_at": a.claimed_at,
        }
        for a in allocs
    ]


class BayConfirmRequest(BaseModel):
    bay_code: str
    sku: str
    name: str = ""
    quantity: int
    load_id: str | None = None


@app.post("/api/bays/confirm", status_code=status.HTTP_201_CREATED)
async def confirm_bay(
    body: BayConfirmRequest,
    current_user: User = Depends(require_roles("owner", "dispatcher", "receiving")),
    db: Session = Depends(get_db),
):
    return confirm_bay_stock(
        db,
        caller=current_user,
        bay_code=body.bay_code,
        sku=body.sku,
        name=body.name,
        quantity=body.quantity,
        load_id=body.load_id,
    )


class BayTransferRequest(BaseModel):
    from_bay: str
    to_bay: str
    sku: str
    quantity: int
    reason: str


@app.post("/api/bays/transfer")
async def transfer_bay(
    body: BayTransferRequest,
    current_user: User = Depends(require_roles("owner", "dispatcher", "receiving")),
    db: Session = Depends(get_db),
):
    return transfer_bay_stock(
        db,
        caller=current_user,
        from_bay=body.from_bay,
        to_bay=body.to_bay,
        sku=body.sku,
        quantity=body.quantity,
        reason=body.reason,
    )


# ---------------------------------------------------------------------------
# Seam 6 endpoints: Exception ownership, escalation, and closure
# ---------------------------------------------------------------------------

@app.get("/api/exceptions")
async def list_exceptions(
    current_user: User = Depends(require_roles(*VALID_ROLES)),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(ExceptionRecord)
        .filter(ExceptionRecord.tenant_id == current_user.tenant_id)
        .order_by(ExceptionRecord.created_at.desc())
        .all()
    )
    unowned_count = (
        db.query(ExceptionRecord)
        .filter(
            ExceptionRecord.tenant_id == current_user.tenant_id,
            ExceptionRecord.status == "OPEN",
            ExceptionRecord.owner_user_id.is_(None),
        )
        .count()
    )
    return {
        "items": [_exception_to_dict(r) for r in rows],
        "unowned_count": unowned_count,
    }


class ExceptionCreateRequest(BaseModel):
    exception_type: str
    load_id: str | None = None
    truck_id: str | None = None
    owner_user_id: str | None = None
    backup_owner_user_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None


@app.post("/api/exceptions", status_code=status.HTTP_201_CREATED)
async def create_exception(
    body: ExceptionCreateRequest,
    current_user: User = Depends(require_roles("owner", "dispatcher", "receiving")),
    db: Session = Depends(get_db),
):
    if body.load_id:
        enforce_tenant_record(db, model=InboundLoad, record_id=body.load_id, caller=current_user, entity_type="load")
    if body.truck_id:
        enforce_tenant_record(db, model=Truck, record_id=body.truck_id, caller=current_user, entity_type="truck")
    now = parse_iso(body.created_at) if body.created_at else utcnow()
    exc = create_owned_exception(
        db,
        tenant_id=current_user.tenant_id,
        exception_type=body.exception_type,
        details=body.details,
        actor=current_user,
        load_id=body.load_id,
        truck_id=body.truck_id,
        owner_user_id=body.owner_user_id,
        backup_owner_user_id=body.backup_owner_user_id,
        now=now,
    )
    db.commit()
    db.refresh(exc)
    return _exception_to_dict(exc)


class ExceptionAssignRequest(BaseModel):
    owner_user_id: str | None = None
    backup_owner_user_id: str | None = None


@app.patch("/api/exceptions/{exc_id}/assign")
async def assign_exception(
    exc_id: str,
    body: ExceptionAssignRequest,
    current_user: User = Depends(require_roles("owner", "dispatcher")),
    db: Session = Depends(get_db),
):
    exc = enforce_tenant_record(db, model=ExceptionRecord, record_id=exc_id, caller=current_user, entity_type="exception")
    if body.owner_user_id is not None:
        enforce_tenant_record(db, model=User, record_id=body.owner_user_id, caller=current_user, entity_type="user")
    if body.backup_owner_user_id is not None:
        enforce_tenant_record(db, model=User, record_id=body.backup_owner_user_id, caller=current_user, entity_type="user")

    prev_owner = exc.owner_user_id
    exc.owner_user_id = body.owner_user_id
    if body.backup_owner_user_id is not None:
        exc.backup_owner_user_id = body.backup_owner_user_id

    append_audit(
        db,
        tenant_id=current_user.tenant_id,
        action="EXCEPTION_ASSIGNED",
        entity_type="exception",
        entity_id=exc.id,
        details={"old_owner": prev_owner, "new_owner": exc.owner_user_id},
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    db.commit()
    db.refresh(exc)
    return _exception_to_dict(exc)


class EscalateRequest(BaseModel):
    as_of: str | None = None


@app.post("/api/exceptions/escalate")
async def run_escalation(
    body: EscalateRequest,
    current_user: User = Depends(require_roles("owner", "dispatcher")),
    db: Session = Depends(get_db),
):
    now = parse_iso(body.as_of) if body.as_of else utcnow()
    return escalate_exceptions(db, caller=current_user, now=now)


class CloseExceptionRequest(BaseModel):
    resolution_code: str | None = None
    note: str | None = None


@app.post("/api/exceptions/{exc_id}/close")
async def close_exception_route(
    exc_id: str,
    body: CloseExceptionRequest,
    current_user: User = Depends(require_roles("owner", "dispatcher")),
    db: Session = Depends(get_db),
):
    exc = enforce_tenant_record(db, model=ExceptionRecord, record_id=exc_id, caller=current_user, entity_type="exception")
    closed = close_exception(db, caller=current_user, exc=exc, resolution_code=body.resolution_code, note=body.note)
    return _exception_to_dict(closed)


# ---------------------------------------------------------------------------
# Seam 5 endpoints: Telematics health, credential revocation, sync backoff
# ---------------------------------------------------------------------------

@app.get("/api/telematics/health")
async def telematics_health(
    current_user: User = Depends(require_roles(*VALID_ROLES)),
    db: Session = Depends(get_db),
):
    src = get_or_create_telematics_source(db, current_user.tenant_id, "geotab")
    db.commit()
    return {
        "provider": src.provider,
        "status": src.status,
        "credential_valid": src.credential_valid,
        "consecutive_failures": src.consecutive_failures,
        "backoff_seconds": src.backoff_seconds,
        "next_retry_at": src.next_retry_at,
        "last_attempt_at": src.last_attempt_at,
        "last_success_at": src.last_success_at,
        "owner_alerted_at": src.owner_alerted_at,
    }


class CredentialUpdateRequest(BaseModel):
    provider: str = "geotab"
    credential_valid: bool


@app.post("/api/telematics/credential")
async def update_telematics_credential(
    body: CredentialUpdateRequest,
    current_user: User = Depends(require_roles("owner")),
    db: Session = Depends(get_db),
):
    src = get_or_create_telematics_source(db, current_user.tenant_id, body.provider)
    src.credential_valid = body.credential_valid
    if body.credential_valid:
        src.status = "GREEN"
        src.consecutive_failures = 0
        src.next_retry_at = None
        src.owner_alerted_at = None
    append_audit(
        db,
        tenant_id=current_user.tenant_id,
        action="TELEMATICS_CREDENTIAL_UPDATED",
        entity_type="telematics_source",
        entity_id=src.id,
        details={"provider": src.provider, "credential_valid": body.credential_valid},
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    db.commit()
    return {"provider": src.provider, "credential_valid": src.credential_valid, "status": src.status}


class SyncCycleRequest(BaseModel):
    provider: str = "geotab"
    as_of: str | None = None


@app.post("/api/telematics/sync")
async def trigger_telematics_sync(
    body: SyncCycleRequest,
    current_user: User = Depends(require_roles("owner", "dispatcher")),
    db: Session = Depends(get_db),
):
    now = parse_iso(body.as_of) if body.as_of else utcnow()
    return run_telematics_sync_cycle(db, caller=current_user, provider=body.provider, now=now)


# ---------------------------------------------------------------------------
# Gate Items 7 & 8: Tenant export & delete + retention job + route inventory
# ---------------------------------------------------------------------------

@app.get("/api/tenant/export")
async def export_tenant_data(
    current_user: User = Depends(require_roles("owner")),
    db: Session = Depends(get_db),
):
    """Export full tenant records (CSV loads + JSON dispute pack) with SHA-256 pack hash."""
    tid = current_user.tenant_id
    trucks = db.query(Truck).filter(Truck.tenant_id == tid).order_by(Truck.id).all()
    inventory = db.query(InventoryItem).filter(InventoryItem.tenant_id == tid).order_by(InventoryItem.sku).all()
    loads = db.query(InboundLoad).filter(InboundLoad.tenant_id == tid).order_by(InboundLoad.id).all()
    lines = db.query(LoadLine).filter(LoadLine.tenant_id == tid).order_by(LoadLine.id).all()
    exceptions = db.query(ExceptionRecord).filter(ExceptionRecord.tenant_id == tid).order_by(ExceptionRecord.id).all()
    audit_rows = db.query(AuditLog).filter(AuditLog.tenant_id == tid).order_by(AuditLog.seq.asc()).all()

    csv_buf = io.StringIO()
    writer = csv.writer(csv_buf)
    writer.writerow(["load_id", "load_ref", "consignor", "load_date", "status", "revision", "sku", "expected_qty", "accepted_qty", "variance_type"])
    lines_by_load: dict[str, list[LoadLine]] = {}
    for ln in lines:
        lines_by_load.setdefault(ln.load_id, []).append(ln)
    for l in loads:
        for ln in lines_by_load.get(l.id, []):
            writer.writerow([l.id, l.load_ref, l.consignor, l.load_date, l.status, l.revision, ln.sku, ln.expected_qty, ln.accepted_qty, ln.variance_type])

    pack = {
        "tenant_id": tid,
        "exported_at": utcnow().isoformat(),
        "exported_by": current_user.id,
        "trucks": [_truck_to_dict(t) for t in trucks],
        "inventory": [{"id": i.id, "sku": i.sku, "bay_code": i.bay_code, "quantity": i.quantity} for i in inventory],
        "loads": [{"id": l.id, "load_ref": l.load_ref, "consignor": l.consignor, "load_date": l.load_date, "status": l.status} for l in loads],
        "exceptions": [_exception_to_dict(e) for e in exceptions],
        "audit_chain_tip": audit_rows[-1].entry_hash if audit_rows else None,
        "audit_count": len(audit_rows),
        "loads_csv": csv_buf.getvalue(),
    }
    pack_hash = hashlib.sha256(json.dumps(pack, sort_keys=True).encode("utf-8")).hexdigest()
    pack["pack_hash"] = pack_hash

    append_audit(
        db,
        tenant_id=tid,
        action="TENANT_EXPORT",
        entity_type="tenant",
        entity_id=tid,
        details={"pack_hash": pack_hash, "loads": len(loads), "exceptions": len(exceptions)},
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        source="export",
    )
    db.commit()
    return pack


class TenantDeleteRequest(BaseModel):
    confirm_tenant_id: str


@app.delete("/api/tenant/data")
async def delete_tenant_data(
    body: TenantDeleteRequest,
    current_user: User = Depends(require_roles("owner")),
    db: Session = Depends(get_db),
):
    """Purge all operational records for the caller's tenant and emit a signed confirmation + audit entry."""
    tid = current_user.tenant_id
    if body.confirm_tenant_id != tid:
        raise HTTPException(status_code=400, detail="confirm_tenant_id must match your authenticated tenant_id.")

    deleted_counts = {
        "checkoff_events": db.query(CheckoffEvent).filter(CheckoffEvent.tenant_id == tid).delete(),
        "bay_transfers": db.query(BayTransfer).filter(BayTransfer.tenant_id == tid).delete(),
        "bay_allocations": db.query(BayAllocation).filter(BayAllocation.tenant_id == tid).delete(),
        "exceptions": db.query(ExceptionRecord).filter(ExceptionRecord.tenant_id == tid).delete(),
        "load_lines": db.query(LoadLine).filter(LoadLine.tenant_id == tid).delete(),
        "inbound_loads": db.query(InboundLoad).filter(InboundLoad.tenant_id == tid).delete(),
        "position_pings": db.query(PositionPing).filter(PositionPing.tenant_id == tid).delete(),
        "trips": db.query(Trip).filter(Trip.tenant_id == tid).delete(),
        "inventory_items": db.query(InventoryItem).filter(InventoryItem.tenant_id == tid).delete(),
        "trucks": db.query(Truck).filter(Truck.tenant_id == tid).delete(),
        "telematics_sources": db.query(TelematicsSource).filter(TelematicsSource.tenant_id == tid).delete(),
    }

    tenant = db.query(Tenant).filter(Tenant.id == tid).first()
    now_iso = utcnow().isoformat()
    if tenant is not None:
        tenant.deleted_at = now_iso

    confirmation_hash = hashlib.sha256(
        json.dumps({"tenant_id": tid, "deleted_at": now_iso, "deleted_counts": deleted_counts}, sort_keys=True).encode("utf-8")
    ).hexdigest()

    audit_row = append_audit(
        db,
        tenant_id=tid,
        action="TENANT_DATA_DELETED",
        entity_type="tenant",
        entity_id=tid,
        details={"deleted_counts": deleted_counts, "confirmation_hash": confirmation_hash},
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        source="tenant_deletion",
    )
    db.commit()
    return {
        "status": "deleted",
        "tenant_id": tid,
        "deleted_at": now_iso,
        "deleted_counts": deleted_counts,
        "confirmation_hash": confirmation_hash,
        "audit_event_id": audit_row.id,
    }


class RetentionRunRequest(BaseModel):
    as_of: str | None = None


@app.post("/api/admin/retention/run")
async def trigger_retention(
    body: RetentionRunRequest,
    current_user: User = Depends(require_roles("owner")),
    db: Session = Depends(get_db),
):
    now = parse_iso(body.as_of) if body.as_of else utcnow()
    return run_retention(
        db,
        now=now,
        tenant_id=current_user.tenant_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )


class RevokeSessionsRequest(BaseModel):
    session_id: str | None = None
    disable_user: bool = False
    reason: str = Field(default="incident_containment", min_length=1, max_length=255)


@app.get("/api/admin/users/{user_id}/sessions")
async def list_user_sessions(
    user_id: str,
    request: Request,
    include_revoked: bool = Query(default=True),
    current_user: User = Depends(require_roles("owner")),
    db: Session = Depends(get_db),
):
    """Owner-only: inspect a tenant user's sessions including device_label, last_seen_at, and last_ip."""
    target = enforce_tenant_record(db, model=User, record_id=user_id, caller=current_user, entity_type="user")
    query = db.query(UserSession).filter(
        UserSession.user_id == target.id,
        UserSession.tenant_id == current_user.tenant_id,
    )
    if not include_revoked:
        query = query.filter(UserSession.revoked_at.is_(None))
    sessions = query.order_by(UserSession.created_at.desc()).all()

    now = utcnow()
    cfg = get_settings()
    idle_minutes = cfg.idle_timeout_minutes_for_role(target.role)
    items = []
    for sess in sessions:
        exp_dt = parse_iso(sess.expires_at)
        last_dt = parse_iso(sess.last_seen_at or sess.created_at)
        idle_expired = (now - last_dt).total_seconds() >= idle_minutes * 60
        is_active = sess.revoked_at is None and exp_dt > now and not idle_expired
        items.append(
            {
                "id": sess.id,
                "user_id": sess.user_id,
                "device_label": sess.device_label,
                "created_at": sess.created_at,
                "expires_at": sess.expires_at,
                "last_seen_at": sess.last_seen_at,
                "last_ip": sess.last_ip,
                "revoked_at": sess.revoked_at,
                "active": is_active,
            }
        )

    append_audit(
        db,
        tenant_id=current_user.tenant_id,
        action="ADMIN_SESSIONS_VIEWED",
        entity_type="user",
        entity_id=target.id,
        details={
            "target_email": target.email,
            "include_revoked": include_revoked,
            "session_count": len(items),
            "client_ip": extract_client_ip(request),
        },
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        source="admin_session_mgmt",
    )
    db.commit()
    return {
        "user_id": target.id,
        "tenant_id": target.tenant_id,
        "email": target.email,
        "name": target.name,
        "role": target.role,
        "is_active": target.is_active,
        "sessions": items,
    }


@app.post("/api/admin/users/{user_id}/sessions/revoke")
async def admin_revoke_user_sessions(
    user_id: str,
    body: RevokeSessionsRequest,
    request: Request,
    current_user: User = Depends(require_roles("owner")),
    db: Session = Depends(get_db),
):
    """Owner-only: revoke one specific session or all active sessions for a user, with immutable audit event."""
    target = enforce_tenant_record(db, model=User, record_id=user_id, caller=current_user, entity_type="user")

    if body.session_id is not None:
        exists = (
            db.query(UserSession)
            .filter(
                UserSession.id == body.session_id,
                UserSession.user_id == target.id,
                UserSession.tenant_id == current_user.tenant_id,
            )
            .first()
        )
        if exists is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Session '{body.session_id}' not found for user '{target.id}'.",
            )

    revoked_ids = revoke_user_sessions(
        db,
        user_id=target.id,
        tenant_id=current_user.tenant_id,
        session_id=body.session_id,
    )
    if body.disable_user:
        target.is_active = False

    audit_row = append_audit(
        db,
        tenant_id=current_user.tenant_id,
        action="ADMIN_SESSION_REVOKED",
        entity_type="user",
        entity_id=target.id,
        details={
            "target_email": target.email,
            "session_id": body.session_id or "ALL",
            "revoked_session_ids": revoked_ids,
            "revoked_count": len(revoked_ids),
            "user_disabled": not target.is_active,
            "reason": body.reason,
            "client_ip": extract_client_ip(request),
        },
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        source="admin_session_mgmt",
    )
    db.commit()
    return {
        "user_id": target.id,
        "email": target.email,
        "revoked_count": len(revoked_ids),
        "revoked_session_ids": revoked_ids,
        "user_disabled": not target.is_active,
        "audit_seq": audit_row.seq,
        "audit_event_id": audit_row.id,
    }


@app.get("/api/security/route-inventory")
async def get_route_inventory(current_user: User = Depends(require_roles("owner"))):
    return [
        {"method": method, "path": path, "allowed_roles": list(roles)}
        for (method, path), roles in sorted(ROUTE_INVENTORY.items())
    ]


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)

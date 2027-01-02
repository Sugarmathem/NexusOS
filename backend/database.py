"""SQLite persistence for NexusOS: tenant-scoped models, sessions, audit chain, and seam entities."""
from __future__ import annotations

from datetime import datetime, timezone
import uuid

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from config import get_settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str = "") -> str:
    token = uuid.uuid4().hex[:16]
    return f"{prefix}_{token}" if prefix else token


class Base(DeclarativeBase):
    pass


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("ten"))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[str] = mapped_column(String(64), default=lambda: utcnow().isoformat(), nullable=False)
    deleted_at: Mapped[str | None] = mapped_column(String(64), nullable=True)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("usr"))
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("tenants.id"), index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)  # owner, dispatcher, receiving, viewer
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[str] = mapped_column(String(64), default=lambda: utcnow().isoformat(), nullable=False)


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("ses"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id"), index=True, nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("tenants.id"), index=True, nullable=False)
    created_at: Mapped[str] = mapped_column(String(64), default=lambda: utcnow().isoformat(), nullable=False)
    expires_at: Mapped[str] = mapped_column(String(64), nullable=False)
    revoked_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    device_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_seen_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)


class Truck(Base):
    __tablename__ = "trucks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "truck_code", name="uq_truck_tenant_code"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("trk"))
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("tenants.id"), index=True, nullable=False)
    truck_code: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    driver_name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="ENROUTE", nullable=False)
    location: Mapped[str] = mapped_column(String(255), default="Unknown", nullable=False)
    eta_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cargo_weight_lbs: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cargo_list: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    health_score: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    delayed_since: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_recorded_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(64), default="SIMULATED", nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class InventoryItem(Base):
    __tablename__ = "inventory_items"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sku", "bay_code", name="uq_inventory_tenant_sku_bay"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("inv"))
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("tenants.id"), index=True, nullable=False)
    sku: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    bay_code: Mapped[str] = mapped_column(String(64), default="UNASSIGNED", nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class PositionPing(Base):
    __tablename__ = "position_pings"
    __table_args__ = (
        Index("ix_pings_tenant_truck_recorded", "tenant_id", "truck_id", "recorded_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("png"))
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("tenants.id"), index=True, nullable=False)
    truck_id: Mapped[str] = mapped_column(String(64), ForeignKey("trucks.id"), index=True, nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    recorded_at: Mapped[str] = mapped_column(String(64), nullable=False)
    ingested_at: Mapped[str] = mapped_column(String(64), default=lambda: utcnow().isoformat(), nullable=False)
    source: Mapped[str] = mapped_column(String(64), default="geotab", nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Trip(Base):
    __tablename__ = "trips"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("trp"))
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("tenants.id"), index=True, nullable=False)
    truck_id: Mapped[str] = mapped_column(String(64), ForeignKey("trucks.id"), index=True, nullable=False)
    started_at: Mapped[str] = mapped_column(String(64), nullable=False)
    ended_at: Mapped[str] = mapped_column(String(64), nullable=False)
    origin: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    destination: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    distance_km: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class InboundLoad(Base):
    __tablename__ = "inbound_loads"
    __table_args__ = (
        UniqueConstraint("tenant_id", "fingerprint", name="uq_load_tenant_fingerprint"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("lod"))
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("tenants.id"), index=True, nullable=False)
    load_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    consignor: Mapped[str] = mapped_column(String(200), nullable=False)
    load_date: Mapped[str] = mapped_column(String(32), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    destination_site: Mapped[str] = mapped_column(String(200), default="Sydney Depot", nullable=False)
    truck_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("trucks.id"), nullable=True)
    expected_source: Mapped[str] = mapped_column(String(32), default="sheet", nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="EXPECTED", nullable=False)
    checked_off: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    pending_revision_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[str] = mapped_column(String(64), default=lambda: utcnow().isoformat(), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), default=lambda: utcnow().isoformat(), nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class LoadLine(Base):
    __tablename__ = "load_lines"
    __table_args__ = (
        UniqueConstraint("load_id", "sku", name="uq_load_line_sku"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("lin"))
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("tenants.id"), index=True, nullable=False)
    load_id: Mapped[str] = mapped_column(String(64), ForeignKey("inbound_loads.id"), index=True, nullable=False)
    sku: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    expected_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    accepted_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    variance_type: Mapped[str] = mapped_column(String(32), default="none", nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    photo_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    checked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    checked_at: Mapped[str | None] = mapped_column(String(64), nullable=True)


class CheckoffEvent(Base):
    __tablename__ = "checkoff_events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "client_event_id", name="uq_checkoff_tenant_client_event"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("chk"))
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("tenants.id"), index=True, nullable=False)
    load_id: Mapped[str] = mapped_column(String(64), ForeignKey("inbound_loads.id"), index=True, nullable=False)
    line_id: Mapped[str] = mapped_column(String(64), ForeignKey("load_lines.id"), index=True, nullable=False)
    client_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    device_timestamp: Mapped[str] = mapped_column(String(64), nullable=False)
    synced_at: Mapped[str] = mapped_column(String(64), default=lambda: utcnow().isoformat(), nullable=False)
    device_expected_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    server_expected_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    counted_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    variance_type: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    photo_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actor_user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    conflict_detected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class BayAllocation(Base):
    __tablename__ = "bay_allocations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "bay_code", name="uq_bay_tenant_code"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("bay"))
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("tenants.id"), index=True, nullable=False)
    bay_code: Mapped[str] = mapped_column(String(64), nullable=False)
    load_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("inbound_loads.id"), nullable=True)
    sku: Mapped[str] = mapped_column(String(128), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    claimed_by_user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    claimed_at: Mapped[str] = mapped_column(String(64), default=lambda: utcnow().isoformat(), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="OCCUPIED", nullable=False)


class BayTransfer(Base):
    __tablename__ = "bay_transfers"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("xfr"))
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("tenants.id"), index=True, nullable=False)
    from_bay: Mapped[str] = mapped_column(String(64), nullable=False)
    to_bay: Mapped[str] = mapped_column(String(64), nullable=False)
    sku: Mapped[str] = mapped_column(String(128), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    actor_user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    transferred_at: Mapped[str] = mapped_column(String(64), default=lambda: utcnow().isoformat(), nullable=False)


class ExceptionRecord(Base):
    __tablename__ = "exceptions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("exc"))
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("tenants.id"), index=True, nullable=False)
    load_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("inbound_loads.id"), nullable=True)
    truck_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("trucks.id"), nullable=True)
    exception_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="OPEN", nullable=False)
    owner_user_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("users.id"), nullable=True)
    backup_owner_user_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("users.id"), nullable=True)
    resolution_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[str] = mapped_column(String(64), default=lambda: utcnow().isoformat(), nullable=False)
    escalated_24h_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    escalated_72h_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    closed_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    closed_by_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class TelematicsSource(Base):
    __tablename__ = "telematics_sources"
    __table_args__ = (
        UniqueConstraint("tenant_id", "provider", name="uq_source_tenant_provider"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("src"))
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("tenants.id"), index=True, nullable=False)
    provider: Mapped[str] = mapped_column(String(64), default="geotab", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="GREEN", nullable=False)  # GREEN, DEGRADED, RED
    credential_valid: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    backoff_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    next_retry_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_attempt_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_success_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    owner_alerted_at: Mapped[str | None] = mapped_column(String(64), nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "seq", name="uq_audit_tenant_seq"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("aud"))
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    timestamp: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actor_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), nullable=False)
    source: Mapped[str] = mapped_column(String(64), default="api", nullable=False)
    details_json: Mapped[str] = mapped_column(Text, nullable=False)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class AuditDailySeal(Base):
    __tablename__ = "audit_daily_seals"
    __table_args__ = (
        UniqueConstraint("tenant_id", "seal_date", name="uq_audit_seal_tenant_date"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("sel"))
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    seal_date: Mapped[str] = mapped_column(String(16), nullable=False)  # YYYY-MM-DD (UTC)
    first_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    last_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    entry_count: Mapped[int] = mapped_column(Integer, nullable=False)
    tip_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    seal_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    sealed_at: Mapped[str] = mapped_column(String(64), default=lambda: utcnow().isoformat(), nullable=False)
    sealed_by_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


APPEND_ONLY_TRIGGERS_SQL = (
    """
    CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_update
    BEFORE UPDATE ON audit_logs
    BEGIN
        SELECT RAISE(ABORT, 'audit_logs is append-only: UPDATE is prohibited');
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_delete
    BEFORE DELETE ON audit_logs
    BEGIN
        SELECT RAISE(ABORT, 'audit_logs is append-only: DELETE is prohibited');
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_audit_daily_seals_no_update
    BEFORE UPDATE ON audit_daily_seals
    BEGIN
        SELECT RAISE(ABORT, 'audit_daily_seals is append-only: UPDATE is prohibited');
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_audit_daily_seals_no_delete
    BEFORE DELETE ON audit_daily_seals
    BEGIN
        SELECT RAISE(ABORT, 'audit_daily_seals is append-only: DELETE is prohibited');
    END;
    """,
)


def create_db_engine(database_url: str | None = None) -> Engine:
    url = database_url or get_settings().database_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    eng = create_engine(url, connect_args=connect_args)

    if url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _set_sqlite_pragmas(dbapi_conn, _connection_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return eng


engine = create_db_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def configure_database(database_url: str) -> Engine:
    """Rebind module-level engine and SessionLocal (used by tests and CLI scripts)."""
    global engine, SessionLocal
    engine.dispose()
    engine = create_db_engine(database_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    init_db(engine)
    return engine


def init_db(target_engine: Engine | None = None) -> None:
    """Create all tables and install append-only triggers on audit tables."""
    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)
    if str(eng.url).startswith("sqlite"):
        with eng.begin() as conn:
            # Idempotent lightweight migration for existing SQLite databases
            existing_cols = {
                row[1] for row in conn.execute(text("PRAGMA table_info(user_sessions)")).fetchall()
            }
            for col_name, col_type in (
                ("device_label", "VARCHAR(128)"),
                ("last_seen_at", "VARCHAR(64)"),
                ("last_ip", "VARCHAR(64)"),
            ):
                if existing_cols and col_name not in existing_cols:
                    conn.execute(text(f"ALTER TABLE user_sessions ADD COLUMN {col_name} {col_type}"))
            for trigger_sql in APPEND_ONLY_TRIGGERS_SQL:
                conn.execute(text(trigger_sql))


def get_db():
    """FastAPI dependency: yields a scoped DB session."""
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()

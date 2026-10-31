"""SQLite persistence for NexusOS: models, engine, seeding, and session helper."""
from datetime import datetime, timedelta

from sqlalchemy import JSON, Integer, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

DATABASE_URL = "sqlite:///./nexus.db"

# check_same_thread=False: FastAPI sync endpoints run in a threadpool.
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


class Truck(Base):
    __tablename__ = "trucks"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    driver_name: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    location: Mapped[str] = mapped_column(String)
    eta_minutes: Mapped[int] = mapped_column(Integer, default=0)
    cargo_weight_lbs: Mapped[int] = mapped_column(Integer, default=0)
    cargo_list: Mapped[list] = mapped_column(JSON, default=list)
    health_score: Mapped[int] = mapped_column(Integer, default=100)
    delayed_since: Mapped[str | None] = mapped_column(String, nullable=True)


class InventoryItem(Base):
    __tablename__ = "inventory_items"

    sku: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    quantity: Mapped[int] = mapped_column(Integer, default=0)


# Initial mock data (used only when the tables are empty).
SEED_INVENTORY = {
    "Test-001": {"name": "Test1", "quantity": 999},
    "TEST-02": {"name": "Test2", "quantity": 999},
    "TEST-09": {"name": "Test3", "quantity": 999},
}

SEED_TRUCKS = [
    {"id": "TX-100", "driver_name": "Driver A", "status": "Enroute", "location": "Chicago Hub",
     "eta_minutes": 45, "cargo_weight_lbs": 24000, "health_score": 97,
     "cargo_list": [{"sku": "SKU-102", "quantity": 30}]},
    {"id": "TX-101", "driver_name": "Driver B", "status": "Loading", "location": "Detroit Depot",
     "eta_minutes": 90, "cargo_weight_lbs": 31000, "health_score": 92,
     "cargo_list": [{"sku": "FUEL-D2", "quantity": 25}, {"sku": "BOX-X9", "quantity": 10}]},
    {"id": "TX-102", "driver_name": "Driver C", "status": "Delayed", "location": "St. Louis Gate",
     "eta_minutes": 120, "cargo_weight_lbs": 18500, "health_score": 88,
     "cargo_list": [{"sku": "SKU-102", "quantity": 15}]},
    {"id": "TX-103", "driver_name": "Driver D", "status": "Enroute", "location": "Milwaukee Dock",
     "eta_minutes": 30, "cargo_weight_lbs": 42000, "health_score": 95,
     "cargo_list": [{"sku": "BOX-X9", "quantity": 12}, {"sku": "FUEL-D2", "quantity": 40}]},
    {"id": "TX-104", "driver_name": "Driver E", "status": "Enroute", "location": "Chicago Hub",
     "eta_minutes": 60, "cargo_weight_lbs": 27500, "health_score": 91,
     "cargo_list": [{"sku": "SKU-102", "quantity": 22}]},
]


def seed_database() -> None:
    """Insert the initial mock fleet/inventory on first run (empty tables only)."""
    session = SessionLocal()
    try:
        if session.query(Truck).count() == 0:
            now = datetime.now()
            for index, seed in enumerate(SEED_TRUCKS):
                # Backdate the seeded delayed truck so the AI insight engine's
                # "delayed > 2 hours" check has a mock delay duration.
                delayed_since = (
                    (now - timedelta(hours=2.5 + index * 0.5)).isoformat()
                    if seed["status"] == "Delayed"
                    else None
                )
                session.add(Truck(delayed_since=delayed_since, **seed))
        if session.query(InventoryItem).count() == 0:
            for sku, item in SEED_INVENTORY.items():
                session.add(InventoryItem(sku=sku, name=item["name"], quantity=item["quantity"]))
        session.commit()
    finally:
        session.close()


def init_db() -> None:
    """Create tables if they don't exist, then seed initial data."""
    Base.metadata.create_all(bind=engine)
    seed_database()


def get_db():
    """FastAPI dependency: yields a scoped DB session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
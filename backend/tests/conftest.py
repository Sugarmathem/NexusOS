"""Pytest fixtures: isolated temporary SQLite DB per test (never touches real nexus.db)."""
from __future__ import annotations

from pathlib import Path
import sys

from fastapi.testclient import TestClient
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import database  # noqa: E402
from main import app  # noqa: E402
from security import hash_password  # noqa: E402


@pytest.fixture()
def temp_db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_file = tmp_path / "test_nexus.db"
    db_url = f"sqlite:///{db_file}"
    monkeypatch.setenv("NEXUS_ENV", "test")
    monkeypatch.setenv("NEXUS_DATABASE_URL", db_url)
    monkeypatch.setenv("NEXUS_ENFORCE_HTTPS", "false")
    database.configure_database(db_url)
    yield db_file
    database.engine.dispose()


@pytest.fixture()
def client(temp_db_path: Path) -> TestClient:
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def db_session(temp_db_path: Path):
    session = database.SessionLocal()
    try:
        yield session
    finally:
        session.close()


def create_tenant_with_users(session, tenant_name: str, email_prefix: str, password: str = "StrongPass!2027"):
    """Seed one dummy tenant with all four RBAC roles (owner, dispatcher, receiving, viewer)."""
    tenant = database.Tenant(name=tenant_name, is_demo=True)
    session.add(tenant)
    session.flush()

    users = {}
    for role in ("owner", "dispatcher", "receiving", "viewer"):
        u = database.User(
            tenant_id=tenant.id,
            email=f"{email_prefix}.{role}@dummy.test",
            name=f"{tenant_name} {role.title()}",
            role=role,
            password_hash=hash_password(password),
            is_active=True,
        )
        session.add(u)
        session.flush()
        users[role] = u
    session.commit()
    return tenant, users, password


def login_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, f"Login failed for {email}: {resp.text}"
    token = resp.json()["token"]
    return {"Authorization": f"Bearer {token}"}

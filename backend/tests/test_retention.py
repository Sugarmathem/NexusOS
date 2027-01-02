"""Gate Item 8 tests: retention job purges >90d pings and >2y trips while preserving audit logs & loads."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import database
from tests.conftest import create_tenant_with_users, login_headers


def test_retention_job_with_test_clock(client, db_session):
    tenant, users, pw = create_tenant_with_users(db_session, "Retention 3PL", "ret")
    headers = login_headers(client, users["owner"].email, pw)

    trk = client.post("/api/trucks", json={"truck_code": "RET-1", "driver_name": "R Driver"}, headers=headers).json()
    client.post(
        "/api/loads/import",
        json={
            "load_ref": "RET-LD-1",
            "consignor": "Shipper",
            "load_date": "2027-01-02",
            "truck_id": trk["id"],
            "lines": [{"sku": "RET-SKU", "expected_qty": 5}],
        },
        headers=headers,
    )

    test_now = datetime(2027, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    # Seed pings: one 91 days old (should delete), one 89 days old (should keep)
    old_ping = database.PositionPing(
        tenant_id=tenant.id,
        truck_id=trk["id"],
        lat=-33.86,
        lon=151.20,
        recorded_at=(test_now - timedelta(days=91)).isoformat(),
    )
    fresh_ping = database.PositionPing(
        tenant_id=tenant.id,
        truck_id=trk["id"],
        lat=-33.87,
        lon=151.21,
        recorded_at=(test_now - timedelta(days=89)).isoformat(),
    )
    # Seed trips: one 3 years old (should delete), one 1 year old (should keep)
    old_trip = database.Trip(
        tenant_id=tenant.id,
        truck_id=trk["id"],
        started_at=(test_now - timedelta(days=365 * 3 + 1)).isoformat(),
        ended_at=(test_now - timedelta(days=365 * 3)).isoformat(),
        origin="Sydney",
        destination="Wetherill Park",
        distance_km=42.0,
    )
    recent_trip = database.Trip(
        tenant_id=tenant.id,
        truck_id=trk["id"],
        started_at=(test_now - timedelta(days=365 + 1)).isoformat(),
        ended_at=(test_now - timedelta(days=365)).isoformat(),
        origin="Sydney",
        destination="Chullora",
        distance_km=25.0,
    )
    db_session.add_all([old_ping, fresh_ping, old_trip, recent_trip])
    db_session.commit()

    audit_before = db_session.query(database.AuditLog).filter(database.AuditLog.tenant_id == tenant.id).count()

    resp = client.post("/api/admin/retention/run", json={"as_of": test_now.isoformat()}, headers=headers)
    assert resp.status_code == 200
    summary = resp.json()
    assert summary["deleted_pings"] == 1
    assert summary["deleted_trips"] == 1

    # Verify exact remaining rows
    remaining_pings = db_session.query(database.PositionPing).filter(database.PositionPing.tenant_id == tenant.id).all()
    assert [p.id for p in remaining_pings] == [fresh_ping.id]

    remaining_trips = db_session.query(database.Trip).filter(database.Trip.tenant_id == tenant.id).all()
    assert [t.id for t in remaining_trips] == [recent_trip.id]

    # Audit logs and inbound loads are preserved (and 1 RETENTION_JOB_RUN audit entry was appended)
    audit_after = db_session.query(database.AuditLog).filter(database.AuditLog.tenant_id == tenant.id).count()
    assert audit_after == audit_before + 1
    assert db_session.query(database.InboundLoad).filter(database.InboundLoad.tenant_id == tenant.id).count() == 1
    assert client.get("/api/audit/verify", headers=headers).json()["valid"] is True

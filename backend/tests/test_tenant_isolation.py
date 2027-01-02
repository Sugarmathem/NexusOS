"""Gate Item 3 tests: strict tenant_id isolation from session; cross-tenant reads/writes -> 404."""
from __future__ import annotations

import database
from tests.conftest import create_tenant_with_users, login_headers


def test_cross_tenant_reads_and_writes_blocked_with_404_and_audited(client, db_session):
    tenant_a, users_a, pw_a = create_tenant_with_users(db_session, "Tenant Alpha Pty Ltd", "ta")
    tenant_b, users_b, pw_b = create_tenant_with_users(db_session, "Tenant Beta Pty Ltd", "tb")

    hdr_a = login_headers(client, users_a["owner"].email, pw_a)
    hdr_b = login_headers(client, users_b["owner"].email, pw_b)

    # Tenant B creates truck, load, bay stock, and exception
    trk_b = client.post(
        "/api/trucks",
        json={"truck_code": "BETA-01", "driver_name": "Beta Driver"},
        headers=hdr_b,
    ).json()
    assert trk_b["tenant_id"] == tenant_b.id

    load_b = client.post(
        "/api/loads/import",
        json={
            "load_ref": "BETA-LOAD-1",
            "consignor": "Beta Consignor",
            "load_date": "2027-01-02",
            "truck_id": trk_b["id"],
            "lines": [{"sku": "BETA-SKU", "expected_qty": 20}],
        },
        headers=hdr_b,
    ).json()
    load_b_id = load_b["load_id"]

    bay_b = client.post(
        "/api/bays/confirm",
        json={"bay_code": "B-01", "sku": "BETA-SKU", "name": "Beta Box", "quantity": 20, "load_id": load_b_id},
        headers=hdr_b,
    )
    assert bay_b.status_code == 201

    exc_b = client.post(
        "/api/exceptions",
        json={"exception_type": "short", "load_id": load_b_id, "details": {"secret": "beta-only"}},
        headers=hdr_b,
    ).json()

    # Tenant A lists must NOT contain any of Tenant B's records
    assert client.get("/api/trucks", headers=hdr_a).json() == []
    assert client.get("/api/inventory", headers=hdr_a).json() == []
    assert client.get("/api/loads", headers=hdr_a).json() == []
    assert client.get("/api/bays", headers=hdr_a).json() == []
    assert client.get("/api/exceptions", headers=hdr_a).json()["items"] == []

    # Direct ID probes by Tenant A against Tenant B's records MUST return 404
    assert client.patch(f"/api/trucks/{trk_b['id']}/status", json={"status": "DELAYED"}, headers=hdr_a).status_code == 404
    assert client.get(f"/api/positions/{trk_b['id']}", headers=hdr_a).status_code == 404
    assert client.post(
        "/api/positions",
        json={"truck_id": trk_b["id"], "lat": -33.8, "lon": 151.2, "recorded_at": "2027-01-02T01:00:00+00:00"},
        headers=hdr_a,
    ).status_code == 404
    assert client.get(f"/api/loads/{load_b_id}", headers=hdr_a).status_code == 404
    assert client.post(f"/api/loads/{load_b_id}/apply-revision", headers=hdr_a).status_code == 404
    assert client.post(
        f"/api/loads/{load_b_id}/checkoffs/sync",
        json={
            "events": [{
                "client_event_id": "cross-ev-1",
                "sku": "BETA-SKU",
                "device_expected_qty": 20,
                "counted_qty": 1,
                "device_timestamp": "2027-01-02T01:00:00+00:00",
            }]
        },
        headers=hdr_a,
    ).status_code == 404
    assert client.patch(
        f"/api/exceptions/{exc_b['id']}/assign",
        json={"owner_user_id": users_a["owner"].id},
        headers=hdr_a,
    ).status_code == 404
    assert client.post(
        f"/api/exceptions/{exc_b['id']}/close",
        json={"resolution_code": "FOUND_AT_DOCK"},
        headers=hdr_a,
    ).status_code == 404

    # Tenant A cannot delete Tenant B's data even by supplying Tenant B's ID
    assert client.request("DELETE", "/api/tenant/data", json={"confirm_tenant_id": tenant_b.id}, headers=hdr_a).status_code == 400

    # Tenant A's audit log recorded CROSS_TENANT_ACCESS_DENIED events (and contains zero Tenant B records)
    logs_a = client.get("/api/logs", headers=hdr_a).json()
    assert all(entry["tenant_id"] == tenant_a.id for entry in logs_a)
    denied_events = [e for e in logs_a if e["action"] == "CROSS_TENANT_ACCESS_DENIED"]
    assert len(denied_events) >= 5

    # Tenant B's records remain completely intact
    assert len(client.get("/api/trucks", headers=hdr_b).json()) == 1
    assert client.get(f"/api/loads/{load_b_id}", headers=hdr_b).status_code == 200


def test_request_body_cannot_override_session_tenant_id(client, db_session):
    tenant_a, users_a, pw_a = create_tenant_with_users(db_session, "Tenant One", "t1")
    tenant_b, _, _ = create_tenant_with_users(db_session, "Tenant Two", "t2")
    hdr_a = login_headers(client, users_a["owner"].email, pw_a)

    # Attempt to smuggle tenant_b.id in JSON payload; server must ignore it and use session tenant_a.id
    resp = client.post(
        "/api/trucks",
        json={"truck_code": "SPOOF-1", "driver_name": "Test", "tenant_id": tenant_b.id},
        headers=hdr_a,
    )
    assert resp.status_code == 201
    assert resp.json()["tenant_id"] == tenant_a.id

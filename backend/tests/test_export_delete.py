"""Gate Item 7 tests: tenant export (CSV + dispute pack + SHA-256 hash) and deletion to 0 counts."""
from __future__ import annotations

import database
from tests.conftest import create_tenant_with_users, login_headers


def test_tenant_export_and_delete_end_to_end(client, db_session):
    tenant_a, users_a, pw_a = create_tenant_with_users(db_session, "Export Co A", "exa")
    tenant_b, users_b, pw_b = create_tenant_with_users(db_session, "Keep Co B", "exb")
    hdr_a = login_headers(client, users_a["owner"].email, pw_a)
    hdr_b = login_headers(client, users_b["owner"].email, pw_b)

    # Seed records in both Tenant A and Tenant B
    trk_a = client.post("/api/trucks", json={"truck_code": "EXA-1", "driver_name": "A Driver"}, headers=hdr_a).json()
    client.post(
        "/api/loads/import",
        json={
            "load_ref": "EXA-LD-1",
            "consignor": "Shipper A",
            "load_date": "2027-01-02",
            "truck_id": trk_a["id"],
            "lines": [{"sku": "EXA-SKU", "expected_qty": 15}],
        },
        headers=hdr_a,
    )
    client.post("/api/bays/confirm", json={"bay_code": "E-01", "sku": "EXA-SKU", "quantity": 15}, headers=hdr_a)
    client.post("/api/exceptions", json={"exception_type": "short"}, headers=hdr_a)

    client.post("/api/trucks", json={"truck_code": "EXB-1", "driver_name": "B Driver"}, headers=hdr_b)

    # Export Tenant A
    exp_resp = client.get("/api/tenant/export", headers=hdr_a)
    assert exp_resp.status_code == 200
    pack = exp_resp.json()
    assert pack["tenant_id"] == tenant_a.id
    assert len(pack["pack_hash"]) == 64
    assert len(pack["trucks"]) == 1
    assert len(pack["loads"]) == 1
    assert len(pack["exceptions"]) == 1
    assert "EXA-LD-1" in pack["loads_csv"]
    assert "EXA-SKU" in pack["loads_csv"]

    # Delete Tenant A operational data
    del_resp = client.request("DELETE", "/api/tenant/data", json={"confirm_tenant_id": tenant_a.id}, headers=hdr_a)
    assert del_resp.status_code == 200
    receipt = del_resp.json()
    assert receipt["status"] == "deleted"
    assert len(receipt["confirmation_hash"]) == 64
    assert receipt["deleted_counts"]["trucks"] == 1
    assert receipt["deleted_counts"]["inbound_loads"] == 1
    assert receipt["deleted_counts"]["inventory_items"] == 1
    assert receipt["deleted_counts"]["exceptions"] == 1

    # Verify Tenant A operational counts are all 0
    assert db_session.query(database.Truck).filter(database.Truck.tenant_id == tenant_a.id).count() == 0
    assert db_session.query(database.InboundLoad).filter(database.InboundLoad.tenant_id == tenant_a.id).count() == 0
    assert db_session.query(database.LoadLine).filter(database.LoadLine.tenant_id == tenant_a.id).count() == 0
    assert db_session.query(database.InventoryItem).filter(database.InventoryItem.tenant_id == tenant_a.id).count() == 0
    assert db_session.query(database.ExceptionRecord).filter(database.ExceptionRecord.tenant_id == tenant_a.id).count() == 0
    assert db_session.query(database.BayAllocation).filter(database.BayAllocation.tenant_id == tenant_a.id).count() == 0

    # Audit trail records BOTH TENANT_EXPORT and TENANT_DATA_DELETED and remains valid
    logs_a = client.get("/api/logs", headers=hdr_a).json()
    actions = {row["action"] for row in logs_a}
    assert "TENANT_EXPORT" in actions
    assert "TENANT_DATA_DELETED" in actions
    assert client.get("/api/audit/verify", headers=hdr_a).json()["valid"] is True

    # Tenant B is completely untouched
    assert db_session.query(database.Truck).filter(database.Truck.tenant_id == tenant_b.id).count() == 1

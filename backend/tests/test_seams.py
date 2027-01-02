"""Gate Item 11 tests: all six NexusOS seam-integrity acceptance tests (Annex I)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import database
from tests.conftest import create_tenant_with_users, login_headers


# ---------------------------------------------------------------------------
# Seam 1: Stale position
# ---------------------------------------------------------------------------

def test_seam_1_stale_position(client, db_session):
    """Annex I #1: T -> LIVE, T+16 -> STALE (not LIVE), T+61 -> NO SIGNAL;
    older T-5 point stored in history without overwriting T; 30-min stale load raises dispatcher exception.
    """
    _, users, pw = create_tenant_with_users(db_session, "Seam1 Co", "s1")
    hdr_disp = login_headers(client, users["dispatcher"].email, pw)

    trk = client.post("/api/trucks", json={"truck_code": "S1-TRK", "driver_name": "Driver 1"}, headers=hdr_disp).json()
    t0 = datetime(2027, 1, 2, 8, 0, 0, tzinfo=timezone.utc)

    # Ingest point at T
    r_ingest = client.post(
        "/api/positions",
        json={"truck_id": trk["id"], "lat": -33.850, "lon": 150.900, "recorded_at": t0.isoformat(), "as_of": t0.isoformat()},
        headers=hdr_disp,
    )
    assert r_ingest.status_code == 200
    assert r_ingest.json()["freshness"] == "LIVE"
    assert r_ingest.json()["arrival_inferred"] is False

    # Query at T+16 min -> STALE, never "LIVE"
    r_16 = client.get(f"/api/positions/{trk['id']}", params={"as_of": (t0 + timedelta(minutes=16)).isoformat()}, headers=hdr_disp)
    assert r_16.status_code == 200
    assert r_16.json()["current"]["freshness"] == "STALE"
    assert r_16.json()["current"]["freshness"] != "LIVE"

    # Query at T+61 min -> NO SIGNAL
    r_61 = client.get(f"/api/positions/{trk['id']}", params={"as_of": (t0 + timedelta(minutes=61)).isoformat()}, headers=hdr_disp)
    assert r_61.status_code == 200
    assert r_61.json()["current"]["freshness"] == "NO SIGNAL"

    # Ingest an older out-of-order point at T-5 min -> appears in history, current stays T
    t_old = t0 - timedelta(minutes=5)
    r_old = client.post(
        "/api/positions",
        json={"truck_id": trk["id"], "lat": -33.999, "lon": 150.111, "recorded_at": t_old.isoformat(), "as_of": (t0 + timedelta(minutes=1)).isoformat()},
        headers=hdr_disp,
    )
    assert r_old.status_code == 200
    assert r_old.json()["updated_current"] is False

    pos_state = client.get(f"/api/positions/{trk['id']}", params={"as_of": (t0 + timedelta(minutes=1)).isoformat()}, headers=hdr_disp).json()
    assert len(pos_state["history"]) == 2
    assert pos_state["current"]["recorded_at"] == t0.isoformat()
    assert pos_state["current"]["lat"] == -33.850

    # Inbound load with no ping for 30 min raises 'stale_data' exception owned by dispatcher
    load = client.post(
        "/api/loads/import",
        json={
            "load_ref": "S1-LOAD",
            "consignor": "Shipper S1",
            "load_date": "2027-01-02",
            "truck_id": trk["id"],
            "lines": [{"sku": "SKU-S1", "expected_qty": 10}],
        },
        headers=hdr_disp,
    ).json()
    r_stale = client.post(
        "/api/loads/check-stale",
        json={"as_of": (t0 + timedelta(minutes=31)).isoformat(), "threshold_minutes": 30.0},
        headers=hdr_disp,
    )
    assert r_stale.status_code == 200
    created = r_stale.json()["created_exceptions"]
    assert len(created) == 1
    assert created[0]["load_id"] == load["load_id"]
    assert created[0]["owner_user_id"] == users["dispatcher"].id


# ---------------------------------------------------------------------------
# Seam 2: Duplicate import
# ---------------------------------------------------------------------------

def test_seam_2_duplicate_import(client, db_session):
    """Annex I #2: file A twice -> 200 duplicate, 1 load, 1 import event;
    file A' -> 200 diff, held until apply-revision; revision after check-off raises exception.
    """
    tenant, users, pw = create_tenant_with_users(db_session, "Seam2 Co", "s2")
    hdr_disp = login_headers(client, users["dispatcher"].email, pw)
    hdr_recv = login_headers(client, users["receiving"].email, pw)

    file_a = {
        "load_ref": "LD-2001",
        "consignor": "Acme Freight",
        "load_date": "2027-01-02",
        "lines": [
            {"sku": "PAL-01", "description": "Widgets", "expected_qty": 12},
            {"sku": "PAL-02", "description": "Gadgets", "expected_qty": 8},
        ],
    }

    r1 = client.post("/api/loads/import", json=file_a, headers=hdr_disp)
    assert r1.status_code == 200
    assert r1.json()["status"] == "imported"
    load_id = r1.json()["load_id"]

    # Second identical import -> 200 duplicate, still 1 load, 1 LOAD_IMPORTED event, unchanged lines
    r2 = client.post("/api/loads/import", json=file_a, headers=hdr_disp)
    assert r2.status_code == 200
    assert r2.json()["status"] == "duplicate"
    assert r2.json()["load_id"] == load_id
    assert db_session.query(database.InboundLoad).filter(database.InboundLoad.tenant_id == tenant.id).count() == 1
    import_events = (
        db_session.query(database.AuditLog)
        .filter(database.AuditLog.tenant_id == tenant.id, database.AuditLog.action == "LOAD_IMPORTED")
        .count()
    )
    assert import_events == 1

    # Import A' with one line quantity changed -> 200 diff, NOT applied yet
    file_a_prime = {
        **file_a,
        "lines": [
            {"sku": "PAL-01", "description": "Widgets", "expected_qty": 15},
            {"sku": "PAL-02", "description": "Gadgets", "expected_qty": 8},
        ],
    }
    r3 = client.post("/api/loads/import", json=file_a_prime, headers=hdr_disp)
    assert r3.status_code == 200
    assert r3.json()["status"] == "revision_pending"
    assert r3.json()["requires_confirmation"] is True
    assert r3.json()["diff"] == [{"sku": "PAL-01", "change": "quantity_changed", "old_qty": 12, "new_qty": 15}]

    # Lines still hold original qty 12 before explicit apply
    before_apply = client.get(f"/api/loads/{load_id}", headers=hdr_disp).json()
    assert {ln["sku"]: ln["expected_qty"] for ln in before_apply["lines"]}["PAL-01"] == 12

    # Explicitly apply revision -> 1 revision event, updated qty
    r_apply = client.post(f"/api/loads/{load_id}/apply-revision", headers=hdr_disp)
    assert r_apply.status_code == 200
    assert r_apply.json()["revision"] == 2
    assert r_apply.json()["exception_id"] is None
    after_apply = client.get(f"/api/loads/{load_id}", headers=hdr_disp).json()
    assert {ln["sku"]: ln["expected_qty"] for ln in after_apply["lines"]}["PAL-01"] == 15

    # Check off load, then revise again -> raises post_checkoff_revision exception!
    client.post(
        f"/api/loads/{load_id}/checkoffs/sync",
        json={
            "events": [{
                "client_event_id": "s2-chk-1",
                "sku": "PAL-01",
                "device_expected_qty": 15,
                "counted_qty": 15,
                "device_timestamp": "2027-01-02T09:00:00+00:00",
            }]
        },
        headers=hdr_recv,
    )
    file_a_double = {
        **file_a,
        "lines": [
            {"sku": "PAL-01", "description": "Widgets", "expected_qty": 18},
            {"sku": "PAL-02", "description": "Gadgets", "expected_qty": 8},
        ],
    }
    assert client.post("/api/loads/import", json=file_a_double, headers=hdr_disp).json()["status"] == "revision_pending"
    r_post = client.post(f"/api/loads/{load_id}/apply-revision", headers=hdr_disp)
    assert r_post.status_code == 200
    assert r_post.json()["exception_id"] is not None


# ---------------------------------------------------------------------------
# Seam 3: Offline sync conflict
# ---------------------------------------------------------------------------

def test_seam_3_offline_sync_conflict(client, db_session):
    """Annex I #3: device offline records expected 12, counted 9 short; server changes expected to 10;
    sync preserves device timestamp & creates conflict exception showing both values; replay ignored.
    """
    tenant, users, pw = create_tenant_with_users(db_session, "Seam3 Co", "s3")
    hdr_disp = login_headers(client, users["dispatcher"].email, pw)
    hdr_recv = login_headers(client, users["receiving"].email, pw)

    # Initial load with expected 12
    base_load = {
        "load_ref": "LD-3001",
        "consignor": "Offline Shipper",
        "load_date": "2027-01-02",
        "lines": [{"sku": "SKU-OFF", "expected_qty": 12}],
    }
    load_id = client.post("/api/loads/import", json=base_load, headers=hdr_disp).json()["load_id"]

    # While device is offline, server revises expected to 10
    client.post(
        "/api/loads/import",
        json={**base_load, "lines": [{"sku": "SKU-OFF", "expected_qty": 10}]},
        headers=hdr_disp,
    )
    client.post(f"/api/loads/{load_id}/apply-revision", headers=hdr_disp)

    device_ts = "2027-01-02T07:45:00+00:00"
    offline_payload = {
        "events": [{
            "client_event_id": "dev1-evt-999",
            "sku": "SKU-OFF",
            "device_expected_qty": 12,
            "counted_qty": 9,
            "device_timestamp": device_ts,
            "variance_type": "short",
            "reason_code": "not_loaded",
            "photo_hash": "abc123photo",
        }]
    }

    # Device 1 syncs -> accepted with original timestamp + conflict exception holding BOTH values (12 and 10)
    sync1 = client.post(f"/api/loads/{load_id}/checkoffs/sync", json=offline_payload, headers=hdr_recv)
    assert sync1.status_code == 200
    body1 = sync1.json()
    assert len(body1["accepted"]) == 1
    assert body1["accepted"][0]["device_timestamp"] == device_ts
    assert body1["accepted"][0]["conflict"] is True
    assert len(body1["conflicts"]) == 1
    assert body1["conflicts"][0]["device_expected_qty"] == 12
    assert body1["conflicts"][0]["server_expected_qty"] == 10
    assert body1["conflicts"][0]["counted_qty"] == 9

    audit_count_after_sync1 = (
        db_session.query(database.AuditLog)
        .filter(
            database.AuditLog.tenant_id == tenant.id,
            database.AuditLog.action.in_(("LOAD_REVISION_APPLIED", "OFFLINE_CHECKOFF_SYNCED")),
        )
        .count()
    )
    assert audit_count_after_sync1 == 2

    # Device 1 replays exact same queue -> ignored, no double counting, audit unchanged
    sync2 = client.post(f"/api/loads/{load_id}/checkoffs/sync", json=offline_payload, headers=hdr_recv)
    assert sync2.status_code == 200
    body2 = sync2.json()
    assert body2["accepted"] == []
    assert body2["replayed_ignored"] == ["dev1-evt-999"]
    assert body2["conflicts"] == []

    assert db_session.query(database.CheckoffEvent).filter(database.CheckoffEvent.tenant_id == tenant.id).count() == 1
    audit_count_after_replay = (
        db_session.query(database.AuditLog)
        .filter(
            database.AuditLog.tenant_id == tenant.id,
            database.AuditLog.action.in_(("LOAD_REVISION_APPLIED", "OFFLINE_CHECKOFF_SYNCED")),
        )
        .count()
    )
    assert audit_count_after_replay == 2


# ---------------------------------------------------------------------------
# Seam 4: Wrong bay
# ---------------------------------------------------------------------------

def test_seam_4_wrong_bay(client, db_session):
    """Annex I #4: two users confirm to bay B-04 -> first succeeds, second gets 409 with claimer & time;
    transfer B-04 -> C-02 writes paired from->to audit events with user & reason; bay totals reconcile.
    """
    _, users, pw = create_tenant_with_users(db_session, "Seam4 Co", "s4")
    hdr_recv = login_headers(client, users["receiving"].email, pw)
    hdr_disp = login_headers(client, users["dispatcher"].email, pw)

    # First user confirms to bay B-04 -> succeeds
    r1 = client.post(
        "/api/bays/confirm",
        json={"bay_code": "B-04", "sku": "SKU-BAY", "name": "Crates", "quantity": 25},
        headers=hdr_recv,
    )
    assert r1.status_code == 201

    # Second user tries to claim B-04 -> 409 with who claimed it and when
    r2 = client.post(
        "/api/bays/confirm",
        json={"bay_code": "B-04", "sku": "SKU-OTHER", "name": "Other", "quantity": 10},
        headers=hdr_disp,
    )
    assert r2.status_code == 409
    detail = r2.json()["detail"]
    assert detail["bay_code"] == "B-04"
    assert detail["claimed_by_user_id"] == users["receiving"].id
    assert detail["claimed_at"]

    # Move stock B-04 -> C-02
    r_xfr = client.post(
        "/api/bays/transfer",
        json={"from_bay": "B-04", "to_bay": "C-02", "sku": "SKU-BAY", "quantity": 10, "reason": "Cold-chain bay required"},
        headers=hdr_disp,
    )
    assert r_xfr.status_code == 200
    xfr = r_xfr.json()
    assert xfr["from_bay_remaining"] == 15
    assert xfr["to_bay_total"] == 10
    assert len(xfr["audit_event_pair"]) == 2

    # Bay totals reconcile (15 + 10 == 25) and both audit events recorded
    inv = client.get("/api/inventory", headers=hdr_disp).json()
    by_bay = {item["bay_code"]: item["quantity"] for item in inv if item["sku"] == "SKU-BAY"}
    assert by_bay == {"B-04": 15, "C-02": 10}
    assert sum(by_bay.values()) == 25

    logs = client.get("/api/logs", headers=hdr_disp).json()
    xfr_actions = [e["action"] for e in logs if e["id"] in xfr["audit_event_pair"]]
    assert set(xfr_actions) == {"BAY_TRANSFER_OUT", "BAY_TRANSFER_IN"}


# ---------------------------------------------------------------------------
# Seam 5: Failed permissions & revoked Geotab credential
# ---------------------------------------------------------------------------

def test_seam_5_failed_permissions(client, db_session):
    """Annex I #5: role matrix returns 200/403 (never silent 401); revoked Geotab credential
    flips source RED within 2 sync cycles with backoff, alerts owner, marks board STALE;
    cross-tenant read returns 404 + audit entry.
    """
    _, users_a, pw_a = create_tenant_with_users(db_session, "Seam5 A", "s5a")
    _, users_b, pw_b = create_tenant_with_users(db_session, "Seam5 B", "s5b")

    hdr_owner = login_headers(client, users_a["owner"].email, pw_a)
    hdr_viewer = login_headers(client, users_a["viewer"].email, pw_a)
    hdr_b = login_headers(client, users_b["owner"].email, pw_b)

    # Role matrix spot-checks (full matrix also in test_route_inventory.py)
    assert client.get("/api/trucks", headers=hdr_viewer).status_code == 200
    assert client.post("/api/trucks", json={"truck_code": "V-1", "driver_name": "X"}, headers=hdr_viewer).status_code == 403
    assert client.post("/api/telematics/credential", json={"provider": "geotab", "credential_valid": False}, headers=hdr_viewer).status_code == 403

    # Create a truck with a fresh ping at T
    t0 = datetime(2027, 1, 2, 10, 0, 0, tzinfo=timezone.utc)
    trk = client.post("/api/trucks", json={"truck_code": "GEO-1", "driver_name": "Geo Driver"}, headers=hdr_owner).json()
    client.post(
        "/api/positions",
        json={"truck_id": trk["id"], "lat": -33.86, "lon": 151.20, "recorded_at": t0.isoformat(), "as_of": t0.isoformat()},
        headers=hdr_owner,
    )

    # Revoke Geotab credential
    assert client.post("/api/telematics/credential", json={"provider": "geotab", "credential_valid": False}, headers=hdr_owner).status_code == 200

    # Sync cycle 1 -> DEGRADED, backoff 60s
    c1 = client.post("/api/telematics/sync", json={"provider": "geotab", "as_of": (t0 + timedelta(seconds=10)).isoformat()}, headers=hdr_owner).json()
    assert c1["status"] == "DEGRADED"
    assert c1["skipped_backoff"] is False

    # Retry within backoff interval (20s later) -> skipped (no more than 1 retry per backoff interval)
    c_skip = client.post("/api/telematics/sync", json={"provider": "geotab", "as_of": (t0 + timedelta(seconds=30)).isoformat()}, headers=hdr_owner).json()
    assert c_skip["skipped_backoff"] is True
    assert c_skip["consecutive_failures"] == 1

    # Sync cycle 2 after backoff expires -> RED within 2 sync cycles + owner alerted
    c2 = client.post("/api/telematics/sync", json={"provider": "geotab", "as_of": (t0 + timedelta(seconds=75)).isoformat()}, headers=hdr_owner).json()
    assert c2["status"] == "RED"
    assert c2["owner_alerted"] is True

    # Truck board labels position STALE even though ping is <2 min old
    trucks = client.get("/api/trucks", params={"as_of": (t0 + timedelta(seconds=80)).isoformat()}, headers=hdr_owner).json()
    assert trucks[0]["freshness"] == "STALE"

    # Cross-tenant read returns 404 + audit entry
    assert client.get(f"/api/positions/{trk['id']}", headers=hdr_b).status_code == 404
    logs_b = client.get("/api/logs", headers=hdr_b).json()
    assert any(e["action"] == "CROSS_TENANT_ACCESS_DENIED" for e in logs_b)


# ---------------------------------------------------------------------------
# Seam 6: Unowned exception
# ---------------------------------------------------------------------------

def test_seam_6_unowned_exception(client, db_session):
    """Annex I #6: owner set at creation; unassign tracked accurately; escalation at 24h -> dispatcher
    and 72h -> owner; close without resolution code -> 400; close with code -> 200.
    """
    tenant, users, pw = create_tenant_with_users(db_session, "Seam6 Co", "s6")
    hdr_disp = login_headers(client, users["dispatcher"].email, pw)
    hdr_recv = login_headers(client, users["receiving"].email, pw)

    t0 = datetime(2027, 1, 2, 6, 0, 0, tzinfo=timezone.utc)

    # Create exception without specifying owner -> primary & backup auto-assigned
    exc = client.post(
        "/api/exceptions",
        json={"exception_type": "damaged", "created_at": t0.isoformat()},
        headers=hdr_recv,
    ).json()
    assert exc["owner_user_id"] == users["dispatcher"].id
    assert exc["backup_owner_user_id"] == users["owner"].id

    # Explicitly unassign -> unowned_count equals DB count (1)
    client.patch(f"/api/exceptions/{exc['id']}/assign", json={"owner_user_id": None}, headers=hdr_disp)
    listing = client.get("/api/exceptions", headers=hdr_disp).json()
    db_unowned = (
        db_session.query(database.ExceptionRecord)
        .filter(
            database.ExceptionRecord.tenant_id == tenant.id,
            database.ExceptionRecord.status == "OPEN",
            database.ExceptionRecord.owner_user_id.is_(None),
        )
        .count()
    )
    assert listing["unowned_count"] == db_unowned == 1

    # Escalation at +24h -> assigns dispatcher
    esc24 = client.post("/api/exceptions/escalate", json={"as_of": (t0 + timedelta(hours=24, minutes=1)).isoformat()}, headers=hdr_disp).json()
    assert exc["id"] in esc24["escalated_24h"]
    after24 = [e for e in client.get("/api/exceptions", headers=hdr_disp).json()["items"] if e["id"] == exc["id"]][0]
    assert after24["owner_user_id"] == users["dispatcher"].id

    # Escalation at +72h -> assigns owner
    esc72 = client.post("/api/exceptions/escalate", json={"as_of": (t0 + timedelta(hours=72, minutes=1)).isoformat()}, headers=hdr_disp).json()
    assert exc["id"] in esc72["escalated_72h"]
    after72 = [e for e in client.get("/api/exceptions", headers=hdr_disp).json()["items"] if e["id"] == exc["id"]][0]
    assert after72["owner_user_id"] == users["owner"].id

    # Attempt to close without resolution_code -> 400
    bad_close = client.post(f"/api/exceptions/{exc['id']}/close", json={}, headers=hdr_disp)
    assert bad_close.status_code == 400

    # Attempt to close with invalid resolution_code -> 400
    bad_close2 = client.post(f"/api/exceptions/{exc['id']}/close", json={"resolution_code": "MADE_UP"}, headers=hdr_disp)
    assert bad_close2.status_code == 400

    # Close with valid resolution_code -> 200 CLOSED
    ok_close = client.post(
        f"/api/exceptions/{exc['id']}/close",
        json={"resolution_code": "DAMAGE_CLAIM_FILED", "note": "Photo verified"},
        headers=hdr_disp,
    )
    assert ok_close.status_code == 200
    assert ok_close.json()["status"] == "CLOSED"
    assert ok_close.json()["resolution_code"] == "DAMAGE_CLAIM_FILED"

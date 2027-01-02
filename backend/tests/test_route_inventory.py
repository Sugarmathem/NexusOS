"""Gate Item 2 tests: route inventory completeness, default-deny 401, server-side RBAC 403."""
from __future__ import annotations

from fastapi.routing import APIRoute

from main import ROUTE_INVENTORY, app
from tests.conftest import create_tenant_with_users, login_headers


def _sample_path(path: str) -> str:
    return (
        path.replace("{truck_id}", "trk_nonexistent")
        .replace("{load_id}", "lod_nonexistent")
        .replace("{exc_id}", "exc_nonexistent")
        .replace("{user_id}", "usr_nonexistent")
    )


def _sample_body(method: str, path: str, suffix: str = "0") -> dict | None:
    if method in {"GET", "OPTIONS"}:
        return None
    if path == "/api/auth/logout":
        return None
    if path == "/api/trucks":
        return {"truck_code": f"SIM-99-{suffix}", "driver_name": "Dummy Driver"}
    if path == "/api/trucks/{truck_id}/status":
        return {"status": "ENROUTE"}
    if path == "/api/audit/seal":
        return {}
    if path == "/api/chat":
        return {"text": "Where are my trucks?"}
    if path == "/api/positions":
        return {"truck_id": "trk_x", "lat": -33.86, "lon": 151.20, "recorded_at": "2027-01-02T00:00:00+00:00"}
    if path == "/api/loads/import":
        return {
            "load_ref": "REF-RBAC",
            "consignor": "Dummy Co",
            "load_date": "2027-01-02",
            "lines": [{"sku": "SKU-1", "expected_qty": 10}],
        }
    if path == "/api/loads/{load_id}/apply-revision":
        return None
    if path == "/api/loads/check-stale":
        return {}
    if path == "/api/loads/{load_id}/checkoffs/sync":
        return {
            "events": [{
                "client_event_id": "ev-1",
                "sku": "SKU-1",
                "device_expected_qty": 10,
                "counted_qty": 10,
                "device_timestamp": "2027-01-02T00:00:00+00:00",
            }]
        }
    if path == "/api/bays/confirm":
        return {"bay_code": f"Z-{suffix}", "sku": "SKU-1", "quantity": 5}
    if path == "/api/bays/transfer":
        return {"from_bay": "Z-99", "to_bay": "Z-98", "sku": "SKU-1", "quantity": 1, "reason": "reorg"}
    if path == "/api/exceptions":
        return {"exception_type": "short"}
    if path == "/api/exceptions/{exc_id}/assign":
        return {"owner_user_id": None}
    if path == "/api/exceptions/escalate":
        return {}
    if path == "/api/exceptions/{exc_id}/close":
        return {"resolution_code": "FOUND_AT_DOCK"}
    if path == "/api/telematics/credential":
        return {"provider": "geotab", "credential_valid": True}
    if path == "/api/telematics/sync":
        return {"provider": "geotab"}
    if path == "/api/tenant/data":
        return {"confirm_tenant_id": "wrong_id"}
    if path == "/api/admin/retention/run":
        return {}
    if path == "/api/admin/users/{user_id}/sessions/revoke":
        return {"reason": "rbac_check"}
    return {}


def test_every_api_route_is_in_inventory():
    discovered: set[tuple[str, str]] = set()
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path.startswith("/api/"):
            for method in route.methods:
                if method in {"HEAD", "OPTIONS"}:
                    continue
                discovered.add((method, route.path))

    missing = discovered - set(ROUTE_INVENTORY.keys())
    extra = set(ROUTE_INVENTORY.keys()) - discovered
    assert not missing, f"Routes missing from ROUTE_INVENTORY: {missing}"
    assert not extra, f"Stale entries in ROUTE_INVENTORY: {extra}"


def test_unauthenticated_requests_denied_on_every_non_exempt_route(client):
    """Default deny: every non-exempt API route returns 401 without a session."""
    for (method, path), roles in ROUTE_INVENTORY.items():
        if roles == ("PUBLIC",):
            continue
        url = _sample_path(path)
        body = _sample_body(method, path)
        resp = client.request(method, url, json=body)
        assert resp.status_code == 401, f"{method} {path} returned {resp.status_code} unauthenticated (expected 401)"

    # Health check remains accessible
    assert client.get("/api/status").status_code == 200


def test_role_matrix_enforced_server_side(client, db_session):
    """Every authenticated role gets 403 on forbidden routes and never 401 silently."""
    _, users, pw = create_tenant_with_users(db_session, "RBAC Co", "rbac")
    role_headers = {role: login_headers(client, user.email, pw) for role, user in users.items()}

    for (method, path), allowed_roles in ROUTE_INVENTORY.items():
        if allowed_roles == ("PUBLIC",) or path == "/api/auth/logout":
            continue
        url = _sample_path(path)
        for role, headers in role_headers.items():
            body = _sample_body(method, path, suffix=role)
            resp = client.request(method, url, json=body, headers=headers)
            assert resp.status_code != 401, f"{method} {path} returned silent 401 for authenticated {role}"
            assert resp.status_code < 500, f"{method} {path} returned 5xx ({resp.status_code}) for {role}"
            if role not in allowed_roles:
                assert resp.status_code == 403, (
                    f"{method} {path} allowed role '{role}' ({resp.status_code}), expected 403"
                )
            else:
                assert resp.status_code != 403, (
                    f"{method} {path} rejected permitted role '{role}' with 403"
                )

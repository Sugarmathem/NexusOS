# NexusOS API Route Inventory & RBAC Matrix

Default policy: **deny all**. Every route requires a valid, non-expired, non-revoked server-side session (`401 Unauthorized` if missing/invalid) and a server-side role check (`403 Forbidden` if role is disallowed). Only `GET /api/status` and `POST /api/auth/login` are public.

This table is automatically cross-checked against FastAPI `app.routes` by `backend/tests/test_route_inventory.py`.

| Method | Path | Allowed Roles | Tenant-Scoped | Test Coverage |
|---|---|---|---|---|
| GET | `/api/status` | PUBLIC (health only) | N/A | `test_route_inventory.py` |
| POST | `/api/auth/login` | PUBLIC (auth entry) | Account's tenant | `test_auth.py` |
| POST | `/api/auth/logout` | owner, dispatcher, receiving, viewer | Session tenant | `test_auth.py`, `test_route_inventory.py` |
| GET | `/api/auth/me` | owner, dispatcher, receiving, viewer | Session tenant | `test_auth.py`, `test_route_inventory.py` |
| GET | `/api/trucks` | owner, dispatcher, receiving, viewer | Yes | `test_route_inventory.py`, `test_tenant_isolation.py` |
| POST | `/api/trucks` | owner, dispatcher | Yes | `test_route_inventory.py`, `test_tenant_isolation.py` |
| PATCH | `/api/trucks/{truck_id}/status` | owner, dispatcher, receiving | Yes (404 cross-tenant) | `test_route_inventory.py`, `test_tenant_isolation.py` |
| GET | `/api/inventory` | owner, dispatcher, receiving, viewer | Yes | `test_route_inventory.py`, `test_tenant_isolation.py` |
| GET | `/api/logs` | owner, dispatcher, viewer | Yes | `test_route_inventory.py`, `test_audit_chain.py` |
| GET | `/api/audit/verify` | owner, dispatcher | Yes | `test_route_inventory.py`, `test_audit_chain.py` |
| POST | `/api/audit/seal` | owner | Yes | `test_route_inventory.py`, `test_audit_chain.py` |
| GET | `/api/ai-insight` | owner, dispatcher, receiving, viewer | Yes | `test_route_inventory.py`, `test_tenant_isolation.py` |
| GET | `/api/insights` | owner, dispatcher, receiving, viewer | Yes | `test_route_inventory.py`, `test_tenant_isolation.py` |
| POST | `/api/chat` | owner, dispatcher, receiving, viewer | Yes | `test_route_inventory.py`, `test_tenant_isolation.py` |
| POST | `/api/positions` | owner, dispatcher | Yes (404 cross-tenant) | `test_seams.py`, `test_route_inventory.py` |
| GET | `/api/positions/{truck_id}` | owner, dispatcher, receiving, viewer | Yes (404 cross-tenant) | `test_seams.py`, `test_tenant_isolation.py` |
| POST | `/api/loads/import` | owner, dispatcher | Yes | `test_seams.py`, `test_route_inventory.py` |
| GET | `/api/loads` | owner, dispatcher, receiving, viewer | Yes | `test_seams.py`, `test_tenant_isolation.py` |
| GET | `/api/loads/{load_id}` | owner, dispatcher, receiving, viewer | Yes (404 cross-tenant) | `test_seams.py`, `test_tenant_isolation.py` |
| POST | `/api/loads/{load_id}/apply-revision` | owner, dispatcher | Yes (404 cross-tenant) | `test_seams.py`, `test_route_inventory.py` |
| POST | `/api/loads/check-stale` | owner, dispatcher | Yes | `test_seams.py`, `test_route_inventory.py` |
| POST | `/api/loads/{load_id}/checkoffs/sync` | owner, dispatcher, receiving | Yes (404 cross-tenant) | `test_seams.py`, `test_route_inventory.py` |
| GET | `/api/bays` | owner, dispatcher, receiving, viewer | Yes | `test_seams.py`, `test_route_inventory.py` |
| POST | `/api/bays/confirm` | owner, dispatcher, receiving | Yes | `test_seams.py`, `test_route_inventory.py` |
| POST | `/api/bays/transfer` | owner, dispatcher, receiving | Yes | `test_seams.py`, `test_route_inventory.py` |
| GET | `/api/exceptions` | owner, dispatcher, receiving, viewer | Yes | `test_seams.py`, `test_tenant_isolation.py` |
| POST | `/api/exceptions` | owner, dispatcher, receiving | Yes | `test_seams.py`, `test_route_inventory.py` |
| PATCH | `/api/exceptions/{exc_id}/assign` | owner, dispatcher | Yes (404 cross-tenant) | `test_seams.py`, `test_route_inventory.py` |
| POST | `/api/exceptions/escalate` | owner, dispatcher | Yes | `test_seams.py`, `test_route_inventory.py` |
| POST | `/api/exceptions/{exc_id}/close` | owner, dispatcher | Yes (404 cross-tenant) | `test_seams.py`, `test_route_inventory.py` |
| GET | `/api/telematics/health` | owner, dispatcher, receiving, viewer | Yes | `test_seams.py`, `test_route_inventory.py` |
| POST | `/api/telematics/credential` | owner | Yes | `test_seams.py`, `test_route_inventory.py` |
| POST | `/api/telematics/sync` | owner, dispatcher | Yes | `test_seams.py`, `test_route_inventory.py` |
| GET | `/api/tenant/export` | owner | Yes | `test_export_delete.py`, `test_route_inventory.py` |
| DELETE | `/api/tenant/data` | owner | Yes | `test_export_delete.py`, `test_route_inventory.py` |
| POST | `/api/admin/retention/run` | owner | Yes | `test_retention.py`, `test_route_inventory.py` |
| GET | `/api/admin/users/{user_id}/sessions` | owner | Yes (404 cross-tenant) | `test_tabletop_remediation.py`, `test_route_inventory.py` |
| POST | `/api/admin/users/{user_id}/sessions/revoke` | owner | Yes (404 cross-tenant) | `test_tabletop_remediation.py`, `test_route_inventory.py` |
| GET | `/api/security/route-inventory` | owner | N/A | `test_route_inventory.py` |

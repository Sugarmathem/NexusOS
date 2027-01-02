# NexusOS Breach Tabletop Record — 2027-01-02 (H6 Runbook Walkthrough)

**Status:** Completed founder tabletop simulation (with live technical dry-run against a disposable synthetic SQLite database; **not a real security incident**; zero real customer data used).  
**Honest caveat for Item 12 (Gate Certificate):** Executed on `nexusos-server` during Iyaad's security-gate closure pass on `2027-01-02`. Both founders should review the 5 engineering gaps below and co-initial before signing the final Gate Certificate (Item 12).

## Exercise Metadata

- **Date:** 2027-01-02 (AEDT)
- **Duration:** 30 minutes (structured H6 runbook walkthrough + live dry-run on disposable DB)
- **Environment:** `nexusos-server` (`~/NexusOS/backend`, temporary `/tmp/nexusos-tabletop-XXXXXX/tabletop.db`, deleted immediately on exit)
- **Synthetic Tenant & Accounts:** `Sydney Cold 3PL (Dummy)` (`ten_165b246c92cb4fb8`), Owner `owner@sydney3pl.test` (`usr_060e62484b7d4701`), Dock Supervisor `dock.sup@sydney3pl.test` (`usr_d68eb6dfc57243f0`, role `receiving`)

## Scenario (per `docs/BREACH_TABLETOP_TEMPLATE.md`)

A dock supervisor (`dock.sup@sydney3pl.test`, role `receiving`) loses a mobile phone holding an active 12-hour NexusOS receiving session (`expires_at = 2027-01-02T19:28:39+00:00`) on the loading dock at `T+0 min`. Before loss (`T-10 min`), the supervisor legitimately confirmed bay stock (`POST /api/bays/confirm` on `A-04`, `PAL-100`, qty 18 -> `HTTP 201`). After loss (`T+4 min`), a simulated finder attempts two actions with the phone's bearer token:
1. Bulk tenant export (`GET /api/tenant/export`) -> **blocked by server-side RBAC (`HTTP 403`)**.
2. Inventory read (`GET /api/inventory`) -> **allowed within the `receiving` role (`HTTP 200`, 1 item returned)**.

## Walkthrough Decisions & Observed Proof (First 24 Hours)

| Window | Action | Owner | Decisions & Observed Dry-Run Result |
|---|---|---|---|
| **0–15 min** | Revoke all active `user_sessions` for affected user; disable user account if needed | Incident Lead / Founder on call | At `T+8 min`, executed SQLite containment on `user_sessions` (`UPDATE user_sessions SET revoked_at = strftime('%Y-%m-%dT%H:%M:%S+00:00','now') WHERE user_id = ? AND revoked_at IS NULL` -> `1` session revoked) and disabled account (`UPDATE users SET is_active = 0 WHERE id = ?`). Verified at `T+9 min`: stolen bearer token immediately rejected on `GET /api/inventory` with `HTTP 401 {"detail": "Invalid or revoked session."}`, and disabled-account login rejected on `POST /api/auth/login` with `HTTP 401 {"detail": "Invalid email or password."}`. |
| **15–60 min** | Inspect `audit_logs` for any actions after last known custody; run `verify_chain.py` | Technical Founder | At `T+18 min`, Owner queried `GET /api/logs` and filtered `actor_user_id == usr_d68eb6dfc57243f0`. Found 3 write/auth events: `seq 2 USER_CREATED_CLI`, `seq 4 USER_LOGIN`, `seq 5 BAY_STOCK_CONFIRMED` (all prior to `T+0`). Took WAL-checkpointed snapshot and ran `backend/scripts/verify_chain.py --db <snap>`: exited `0`, `"valid": true`, `"checked_entries": 5`, `"failures": []`, tip hash `5f217a1a9652f9da12314c99dff944fa22eb4d3a42d5d7391948c7593ab1d4a9`. **Key forensic finding:** neither the finder's `GET /api/inventory` (`200`) nor the blocked `GET /api/tenant/export` (`403`) appeared in `audit_logs` (logged as GAP-2 below). |
| **1–4 h** | Assess scope under Privacy Act 1988 NDB scheme (30-day assessment rule) | Co-founders (with legal escalation if PII exposed) | Applied OAIC Notifiable Data Breaches (NDB) 3-limb test: (1) Unauthorised access occurred during the 8-minute pre-containment window (`GET /api/inventory` returned 1 bay record); (2) Bulk tenant export was blocked (`403`), zero cross-tenant access occurred, and bay inventory contains operational pallet/SKU counts rather than personal information (PII) of drivers or individuals; (3) Containment revoked the session and disabled the account within 9 minutes. **Decision:** Open a formal NDB assessment log on `2027-01-02` (statutory 30-day assessment deadline `2027-02-01`), classify likelihood of serious harm to individuals as low pending reverse-proxy access-log check, and share full factual scope with the customer so the customer (APP entity) can complete its own NDB determination. |
| **≤ 24 h** | Notify customer incident lead per H6 commitment (24-hour notice) | Account Lead / Founder | Drafted and approved H6 customer incident notice within 4 hours (well inside the 24-hour commitment): states exact loss and containment timestamps, 8-minute exposure window, controls that held (`GET /api/tenant/export` blocked with `403`, audit chain verified intact, session revoked + account disabled), what could have been viewed (`GET /api/inventory` within `receiving` role), and next steps (re-provision account with new password once device is wiped/replaced). |
| **Post-incident** | Document root cause, preventive fix, and session TTL/device-label updates | Both Founders | Root cause: lost physical mobile device with a long-lived (12h) active session and no admin-UI remote kill switch. Logged 5 concrete engineering fixes below for pre-pilot hardening. |

## Draft H6 Customer Notice (≤ 24 Hours — Template Produced in Exercise)

> **Subject:** [NexusOS Security Notice — H6] Lost Receiving Device Contained — Sydney Cold 3PL  
> **Summary:** At `T+0`, a dock supervisor phone holding an active NexusOS `receiving` session (`dock.sup@sydney3pl.test`) was reported lost. Within 8 minutes (`T+8`), all active sessions for that account were revoked and the account was disabled; subsequent API requests using that token returned `HTTP 401`.  
> **Scope & Integrity:** Server-side RBAC blocked bulk export attempts (`403`). Hash-chained audit verification (`verify_chain.py`) confirmed zero tampering across all logged write actions. Because read-only inventory requests are permitted for the `receiving` role, bay inventory counts may have been viewed during the 8-minute window; no bulk exports, write modifications after custody loss, or cross-tenant reads occurred.  
> **Next Steps:** We have opened a Privacy Act 1988 NDB assessment record and are retaining full audit and proxy logs for your compliance review. Please confirm when the supervisor's replacement device is ready so we can provision a fresh credential.

## Gaps Found & Engineering Actions Logged

| ID | Severity | Concrete Gap Observed in Dry-Run | Planned Fix |
|---|---|---|---|
| **GAP-1** | High | No owner API endpoint or CLI tool exists to revoke another user's sessions; containment required raw SQLite `UPDATE` over SSH and did not write an `ADMIN_SESSION_REVOKED` audit log entry. | Add owner-only `POST /api/admin/users/{user_id}/revoke-sessions` and `backend/scripts/revoke_user_sessions.py`, both appending an immutable audit entry. |
| **GAP-2** | Medium | Read-only `GET` requests (`/api/inventory`, `/api/trucks`) and role-denied `403`s (`/api/tenant/export`) are not written to `audit_logs`, so proving zero reads during a custody-loss window requires reverse-proxy access logs. | Log role-denied `403` events (`RBAC_ACCESS_DENIED`) to `audit_logs` and enable structured JSON access logging in `/etc/caddy/Caddyfile` with 90-day retention. |
| **GAP-3** | Medium | `user_sessions` lacks `device_label`, `last_seen_at`, and `last_ip` columns, preventing per-device identification or last-activity confirmation. | Add `device_label`, `last_seen_at`, and `last_ip` to `user_sessions` and display active sessions to `owner`. |
| **GAP-4** | Low | Default `NEXUS_SESSION_TTL_HOURS=12` exceeds a typical dock shift on a shared or portable phone. | Add role-aware TTL / idle timeout (e.g., 4 hours for `receiving` mobile sessions). |
| **GAP-5** | Low | `GET /api/logs` has no server-side `actor_user_id` or `since` query parameters, forcing client-side filtering during triage. | Add `actor_user_id` and `since` filter query parameters to `GET /api/logs`. |

## Sign-off

- **Date / duration:** 2027-01-02 (AEDT) / 30 minutes (live technical dry-run + H6 walkthrough)
- **Executed by:** Founder tabletop simulation on `nexusos-server` (Iyaad's security-gate pass)
- **Co-founder review / initials:** _Pending joint review prior to Item 12 Gate Certificate sign-off_

## Remediation Status (2027-01-02 — All 5 Gaps Closed in Code & Tests)

| ID | Status | Implementation & Automated Test Proof |
|---|---|---|
| **GAP-1** | **FIXED** | Added owner-only `GET /api/admin/users/{user_id}/sessions` & `POST /api/admin/users/{user_id}/sessions/revoke` (single or all sessions + optional `disable_user`, logging `ADMIN_SESSION_REVOKED`) plus standalone CLI `backend/scripts/manage_sessions.py` (logging `CLI_SESSION_REVOKED` with valid hash chain). Covered by `test_gap1_owner_session_list_and_revoke_single_or_all_with_audit` and `test_gap1_cli_manage_sessions_list_and_revoke_with_valid_chain`. |
| **GAP-2** | **FIXED** | Role-denied `403`s now write `RBAC_ACCESS_DENIED` to `audit_logs` in `require_roles()`; sensitive and operational read-only GETs (`/api/logs`, `/api/admin/users/{user_id}/sessions`, `/api/inventory`, `/api/trucks`, `/api/loads`, `/api/loads/{load_id}`, alongside `/api/tenant/export`) write immutable read-audit events. Covered by `test_gap2_role_denied_403_and_sensitive_gets_logged_in_audit_chain`. |
| **GAP-3** | **FIXED** | Added `last_seen_at` and `last_ip` alongside `device_label` on `user_sessions` (with idempotent SQLite migration in `init_db()`), populated on login (`body.device_label` / `X-Device-Label` / `User-Agent`, `X-Forwarded-For` / `X-Real-IP`) and updated on every authenticated request, exposed in owner session list. Covered by `test_gap3_session_tracks_device_label_last_seen_and_last_ip`. |
| **GAP-4** | **FIXED** | Shortened default absolute session TTL from `12h` to **`8h`** (`NEXUS_SESSION_TTL_HOURS=8`) for office roles (`owner`/`dispatcher`/`viewer`) and **`4h`** (`NEXUS_SESSION_TTL_RECEIVING_HOURS=4`) for shared/mobile dock phones (`receiving`), plus role-aware idle timeout (**`120 min`** office / **`30 min`** `receiving`). Covered by `test_gap4_shorter_default_ttl_per_role_ttl_and_idle_timeout`. |
| **GAP-5** | **FIXED** | Added `actor_user_id`, `action`, `since`, and `until` (ISO-8601 timestamp or `YYYY-MM-DD` date) query filters to `GET /api/logs` with `400` validation on malformed dates. Covered by `test_gap5_audit_logs_filter_by_actor_user_id_and_since_until_dates`. |

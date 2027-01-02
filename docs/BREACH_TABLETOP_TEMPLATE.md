# NexusOS Breach Tabletop Record (H6 Runbook Walkthrough)

**Status: NOT YET EXECUTED** — Due Sun 17 Jan 2027. Requires a live 30-minute walkthrough by both founders.

## Scenario
A dock supervisor loses a phone holding an active NexusOS receiving session.

## Walkthrough Checklist (First 24 Hours)
| Window | Action | Owner | Actual Notes (fill during walkthrough) |
|---|---|---|---|
| 0–15 min | Revoke all active `user_sessions` for affected user; disable user account if needed | | |
| 15–60 min | Inspect `audit_logs` for any actions after last known custody; run `verify_chain.py` | | |
| 1–4 h | Assess scope under Privacy Act 1988 NDB scheme (30-day assessment rule) | | |
| ≤ 24 h | Notify customer incident lead per H6 commitment (24-hour notice) | | |
| Post-incident | Document root cause, preventive fix, and session TTL/device-label updates | | |

## Sign-off (fill after walkthrough)
- Date / duration:
- Participants:
- Gaps found and fixes logged:

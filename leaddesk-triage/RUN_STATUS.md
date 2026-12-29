# RUN_STATUS — verified runtime PASS (2026-12-30 Asia/Shanghai)

**Status: PASS — an original synthetic n8n triage workflow ran end-to-end on real local n8n 2.50.21.** This is verified technical sample evidence, not customer delivery, production certification or income.

## Observed run

- Runtime: installed n8n `2.50.21` (CLI version check exit 0), Node `v24.22.3`, Windows. Fresh per-run database with random local encryption key; server loopback only.
- Receipt timestamp: `2026-12-29T16:54:22.479Z` = 2026-12-30 00:54:22 Asia/Shanghai. The same suite passed twice; final saved receipts are from this second run. Ephemeral test port was `50197`, no server remains open.
- `n8n import:workflow`: exit 0, successfully imported one workflow.
- `n8n publish:workflow`: exit 0; publication outbox completed, workflow active, version linked, native Webhook trigger status `activated`.
- `/healthz`: HTTP 200. The driver then waited for n8n to recognize `GET /webhook/leaddesk-triage` as a registered POST-only route before issuing the first real POST.
- **9 actual POSTs → 9 expected HTTP 200 JSON responses → all assertions PASS.** No failed/retried lead POSTs.
- Final returned state: `received=9, tasks_created=2, duplicates_blocked=1, stored_plans=2`.
- Post-run `n8n export:workflow --all` exit 0; exported workflow `active:true`, `versionId==activeVersionId`, `staticData.global.leaddeskDemo.counters` has received 9 / tasks 2 / duplicates 1 and two simulated plan keys. This corroborates persistence from the real execution.

## Case evidence

| # | Synthetic input | Actual branch | Outcome |
|---|---|---|---|
| 01 | Qualified `mira.chen@example.test`, weekday slot, consent | `qualified_simulated_plan` | `TASK-D6F9867FDA5E` created; simulation-only |
| 02 | Same normalized email/source, phone and slot reformatted | `duplicate` | No new task; original reference preserved |
| 03 | Missing budget | `needs_human` | Missing field reported, plan null |
| 04 | USD 15,000 enterprise budget | `needs_human` | Manual review, plan null |
| 05 | Sunday slot | `needs_human` | Rejected slot reported, plan null |
| 06 | Low budget/timeline/intent | `low_intent` | Plan null |
| 07 | Vendor spam | `declined` | Plan null |
| 08 | Consent false | `declined` | Plan null |
| 09 | Distinct qualified `jon.bell@example.test` | `qualified_simulated_plan` | Second simulated task `TASK-6B01734F1FB2` |

Actual receipts: `artifacts/test-results.json`, nine `artifacts/response-*.json`, `artifacts/n8n-exported-workflow.json`, `artifacts/cli-output.log`, `artifacts/last-run-console.log`. `node test/verify-evidence.mjs` reads the main receipts and exits 0 for this run.

## What changed from the earlier failed attempt

The initial attempt sent POST immediately after `/healthz` returned 200 and received 404. Diagnostic snapshots at first showed no publication/trigger rows; a later diagnostic with correctly parsed workflow ID showed the outbox moving from pending to completed and trigger status becoming `activated`. n8n logs distinguished an unknown GET from a registered POST-only route. Root cause was the harness racing startup activation, not an unregistered workflow or a business-logic failure. The driver now waits for that explicit registration signal; the synthetic inputs, workflow nodes and business rules are unchanged. Earlier failure/diagnostic files were retired from the public evidence folder.

## Limits and safety boundary

- Deterministic synthetic-only JSON workflow using native nodes; **not an LLM/autonomous agent**, not a real outreach/booking/CRM/payment system. No external credentials or services were connected.
- No real client data or real personal data used; all email/phone/company inputs are fictional. Plan task IDs are simulated local keys, not real bookings or invoices.
- Single local Windows process and fresh database; no claim about Docker/Linux/hosted n8n, GUI import, concurrency, high availability, distributed idempotency or security hardening. `staticData` is single-instance demo persistence.
- n8n npm deprecation and missing optional Python runner notices were observed; this JS-only test succeeded. No paid n8n license, service subscription or other purchase was made.
- Dependency install notes: official pinned package installed; pnpm reported ignored-builds exit, sqlite3 native prebuilt binary was fetched from the npmmirror binary host. An initial pnpm default store at `D:/.pnpm-store/v11` was outside the target directory; later installs stayed local. See earlier project setup records if reproducing dependency installation.
- Final check: `.runtime/` empty after cleanup; harness kills only the process tree it spawned. No n8n server left running. No revenue and no customer engagement is claimed.

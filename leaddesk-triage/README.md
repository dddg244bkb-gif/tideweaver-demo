# LeadDesk — Missed Inbound Lead Triage

**Runtime-verified original n8n demo · 9/9 synthetic cases passed on n8n 2.50.21 (Windows, Node v24.22.3).**

中文一句话：这是一个用真实 n8n 运行验证过的原创「漏接咨询分流」小工作流。它只做确定性规则分类、生成模拟跟进计划和内存去重；不接邮件、日历、CRM、LLM，也没有客户数据、真实付费或成交案例。

## What this is

An original, self-contained small automation concept for triaging missed inbound leads. It was authored for this portfolio during this task; it is not a customer project, was not copied from a template, and uses only synthetic, fictional inputs (`.test` email domains and NANP `202-555-0100`–`0199` fictional numbers). No real client data is used.

The workflow is a deterministic triage prototype, **not an LLM agent or a production lead-management system**. Its value as a sample is that the importable workflow, routing, simulated plans and persisted duplicate guard were exercised in a fresh local n8n runtime.

## Files

- [workflows/leaddesk-triage.workflow.json](workflows/leaddesk-triage.workflow.json) — importable workflow with 8 native nodes: 1 Webhook, 1 Code, 1 Switch, 5 Respond to Webhook.
- [workflows/lead-logic.js](workflows/lead-logic.js) — original Code-node source: normalization, validation, classification, simulated plan and idempotency guard.
- [workflows/input-schema.json](workflows/input-schema.json) — input JSON Schema.
- [test/run-demo.mjs](test/run-demo.mjs) — real runtime driver. It creates a fresh ephemeral database, imports/publishes, waits for the POST route to become registered, starts n8n on loopback, sends nine synthetic requests, checks responses and persisted state, exports the workflow, then kills its own process tree.
- [test/verify-evidence.mjs](test/verify-evidence.mjs) — read-only summary check over the two main receipts.
- [test/logic-only.mjs](test/logic-only.mjs) — optional earlier Node `vm` unit check with mocked n8n APIs. It is **not runtime evidence**; the runtime results below come from real n8n.
- [artifacts/test-results.json](artifacts/test-results.json) — nine actual requests, returned responses, assertions and run metadata.
- [artifacts/response-01-qualified-first.json](artifacts/response-01-qualified-first.json) … `response-09-qualified-second-key.json` — each actual HTTP response paired with its synthetic input.
- [artifacts/n8n-exported-workflow.json](artifacts/n8n-exported-workflow.json) — post-run `export:workflow` output with the persisted n8n `staticData` counters and two simulated plan keys.
- [artifacts/cli-output.log](artifacts/cli-output.log) — CLI command transcript.
- [RUN_STATUS.md](RUN_STATUS.md) — concise verified run record, scope and known limits.
- [package.json](package.json), [pnpm-lock.yaml](pnpm-lock.yaml), [pnpm-workspace.yaml](pnpm-workspace.yaml) — pinned dependency metadata. No credentials, tokens or `.env` are included. `node_modules` and temporary runtime databases are not part of the public sample.

## What it does

`POST /webhook/leaddesk-triage` → `Normalize, Classify & Plan` (native Code node) → `Route by Decision` (native Switch) → one of five `Respond to Webhook` JSON results:

1. `qualified_simulated_plan` — at least 3 of 5 buying-signal groups, valid contact details and consent, budget at least USD 500 but below USD 10,000, timeline at most 14 days, and a Tuesday–Thursday 10:00 or 14:00 UTC slot with at least 12 hours' notice. It authors a **simulated-only** follow-up plan; nothing is sent or booked.
2. `needs_human` — missing/invalid required field, slot outside the demo rule, or enterprise budget at least USD 10,000 requiring review.
3. `duplicate` — same normalized source + lowercase email already has a simulated plan; returns the original task reference and creates nothing.
4. `low_intent` — fewer than 3 buying-signal groups, budget below USD 500, or timeline over 14 days.
5. `declined` — vendor/spam signals or `consent_to_contact: false`.

Normalization trims source strings and lowercases source/email, strips phone formatting and converts obvious US/China forms to E.164, and normalizes equivalent ISO UTC slots. Required fields, amount, integer days, slot format, weekday/time and consent type are validated. Classification is fixed deterministic logic, no model inference.

Idempotency key = `lead:<normalized source>:<lowercase email>`; the simulated task id is an FNV-1a fingerprint of that key. Counters and plans live in n8n workflow `staticData` for this single local instance. That is a demo-level guard, not a production distributed lock, recovery or durable external database design.

### Explicit non-claims

- Synthetic-only: only JSON plans are returned. **No email, SMS, outreach, calendar invitation, CRM record, LLM call, payment or other external side effect occurs.**
- No real client data, customer case, testimonial, traffic, purchase order, revenue or paid delivery is claimed. This is not the earlier static front-end prototype and is not a delivered customer automation.
- Only Windows local n8n 2.50.21 + Node v24.22.3 loopback was verified. Docker, Linux, a hosted/other n8n instance, GUI import, production security hardening, multi-user concurrency and external integrations were not tested.
- The npm package emitted deprecation and missing-Python-runner notices. The tested workflow uses only the bundled JavaScript Code node and native nodes; it passed. Deprecations remain a maintenance consideration.

## Verified results — 2026-12-30 00:54:22 Asia/Shanghai (2026-12-29T16:54:22Z)

| Check | Result |
|---|---|
| n8n CLI installed/version | PASS — `2.50.21`, exit 0 |
| Workflow import into a fresh DB | PASS — `Successfully imported 1 workflow.` |
| Publication/activation | PASS — active workflow, trigger registered as POST, persisted trigger status `activated` |
| Real production Webhook requests | **PASS — 9 requests returned expected HTTP 200 JSON** |
| First qualified lead | PASS — simulated task `TASK-D6F9867FDA5E`, task_created true |
| Normalized duplicate | PASS — `duplicate`, no new task, original reference `TASK-D6F9867FDA5E` preserved |
| Missing budget / enterprise budget / invalid slot | PASS — all `needs_human`, manual review flag true, plan null |
| Low intent / vendor pitch / no consent | PASS — expected `low_intent` or `declined`, plan null |
| Distinct second qualified lead | PASS — separate simulated task `TASK-6B01734F1FB2` |
| Persisted state exported from real n8n | PASS — `received:9, tasks_created:2, duplicates_blocked:1`; two stored simulated plan keys in exported `staticData` |
| External integrations | none connected or tested; intentionally out of scope |

All cases in [artifacts/test-results.json](artifacts/test-results.json) are PASS. The per-response files contain the actual returned JSON, not hand-authored expected outputs. The exported n8n workflow is corroborating post-run state: two plan entries and the same counters appear under `staticData.global.leaddeskDemo`. The temporary runtime DB is deleted after export; the exported JSON and test receipts remain as evidence.

## Reproduce

Requirements: Windows with Node v24.22.3 (or compatible Node 24), installed project dependencies as pinned. From this directory:

```bash
node test/run-demo.mjs       # real local n8n runtime; expect PASS: 9 synthetic cases through n8n 2.50.21
node test/verify-evidence.mjs # read saved PASS receipts and exported persisted counters
node test/logic-only.mjs      # optional mocked logic check only; not runtime proof
```

The runtime driver starts from a fresh randomly named n8n user folder per run, generates a random local encryption key, uses a free loopback port, disables telemetry/version notices, and removes its temporary folder in `finally`. It does not read or alter any existing n8n user profile. To regenerate, install `n8n@2.50.21` and its dependencies locally; large dependency trees and private n8n data should not be committed.

### Verification detail worth keeping

`/healthz` becomes 200 before the CLI publication outbox finishes registering the trigger. The first harness sent its POST immediately and got 404; that was a test timing error, not a working workflow. The fixed driver waits until a read-only GET probe is answered by n8n as a registered POST-only route before sending the first lead. It then sends exactly nine POSTs. See [RUN_STATUS.md](RUN_STATUS.md) for the concise verified run record.

No public customer results, revenue or delivered work are implied by this prototype.

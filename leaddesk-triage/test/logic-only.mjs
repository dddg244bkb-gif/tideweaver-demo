// LOCAL LOGIC-ONLY HARNESS. This is NOT n8n. It executes the Code-node source in Node's vm with n8n API mocks.
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';
const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const source = fs.readFileSync(path.join(root, 'workflows', 'lead-logic.js'), 'utf8');
const staticStore = {};
function run(payload) {
  const sandbox = { $input: { first: () => ({ json: { body: payload } }) }, $getWorkflowStaticData: () => staticStore, Date, BigInt, console };
  return vm.runInNewContext('(function(){\n' + source + '\n})()', sandbox)[0].json;
}
function upcoming(daysMin, utcDay, hour) { const d = new Date(Date.now() + (daysMin + 1) * 86400000); d.setUTCHours(hour, 0, 0, 0); while (d.getUTCDay() !== utcDay || d.getTime() < Date.now() + daysMin * 86400000) d.setUTCDate(d.getUTCDate() + 1); return d.toISOString().replace('.000Z', 'Z'); }
const goodSlot = upcoming(3, 3, 10); const sundaySlot = upcoming(5, 0, 10);
const base = (name, email, phone, x = {}) => ({ source: 'synthetic_form_v1', contact_name: name + ' (synthetic)', company: 'Example Test Co (fictional)', email, phone, message: 'We are ready to start. Please send a proposal and book a call this week.', budget_usd: 1200, timeline_days: 7, preferred_slot: goodSlot, consent_to_contact: true, ...x });
const missing = base('Devon Reed', 'devon.reed@example.test', '+1 202-555-0103', { budget_usd: undefined, message: 'Please send pricing and book a call ASAP. We are ready to start.' }); delete missing.budget_usd;
const tests = [
 { id: 'qualified-first', payload: base('Mira Chen', 'mira.chen@example.test', '+1 (202) 555-0101'), branch: 'qualified_simulated_plan', task: true },
 { id: 'duplicate-normalized-same-source', payload: base('Mira Chen', 'MIRA.CHEN@EXAMPLE.TEST', '+1 202 555 0101', { source: ' Synthetic_Form_V1 ' }), branch: 'duplicate', task: false },
 { id: 'missing-budget', payload: missing, branch: 'needs_human', task: false, reason: 'required_information_missing_or_invalid' },
 { id: 'enterprise-manual-review', payload: base('Alex Morgan', 'alex.morgan@example.test', '+1 202-555-0104', { budget_usd: 15000, message: 'We need a custom migration proposal. Budget approved. Book a consultation ASAP. Please send pricing.' }), branch: 'needs_human', task: false, reason: 'enterprise_budget_requires_manual_review' },
 { id: 'invalid-slot', payload: base('Priya Nair', 'priya.nair@example.test', '+1 202-555-0105', { preferred_slot: sundaySlot }), branch: 'needs_human', task: false },
 { id: 'low-intent', payload: base('Morgan Vale', 'morgan.vale@example.test', '+1 202-555-0102', { budget_usd: 250, timeline_days: 60, message: 'Just browsing for now, maybe later.' }), branch: 'low_intent', task: false },
 { id: 'declined-spam', payload: base('Sales Pitch', 'sales.pitch@example.test', '+1 202-555-0106', { message: 'We offer SEO services and backlinks for your website. Book a call to discuss pricing.' }), branch: 'declined', task: false },
 { id: 'declined-no-consent', payload: base('Casey Stone', 'casey.stone@example.test', '+1 202-555-0108', { consent_to_contact: false }), branch: 'declined', task: false },
 { id: 'qualified-second-key', payload: base('Jon Bell', 'jon.bell@example.test', '+1 202-555-0107', { budget_usd: 750, timeline_days: 10 }), branch: 'qualified_simulated_plan', task: true }
];
const results = [];
for (const t of tests) { const r = run(t.payload); const ok = r.branch === t.branch && r.idempotency.task_created === t.task && (!t.reason || r.classification.reason === t.reason); results.push({ id: t.id, ok, branch: r.branch, reason: r.classification.reason, task_created: r.idempotency.task_created, task_id: r.plan?.task_id ?? null, incoming_phone_normalized: r.normalized?.phone_e164 ?? null, missing_fields: r.classification.missing_or_invalid_fields }); if (!ok) process.exitCode = 1; }
const summary = { runner: 'Node vm local mock of n8n Code-node APIs; NOT executed by n8n', executed_at_utc: new Date().toISOString(), passed: results.filter(r => r.ok).length, failed: results.filter(r => !r.ok).length, static_state: staticStore.leaddeskDemo.counters, results };
fs.writeFileSync(path.join(root, 'artifacts', 'logic-only-results.json'), JSON.stringify(summary, null, 2) + '\n');
console.log('LOCAL LOGIC-ONLY: ' + summary.passed + ' passed, ' + summary.failed + ' failed (not n8n runtime evidence)');
for (const r of results) console.log((r.ok ? 'PASS ' : 'FAIL ') + r.id + ' -> ' + r.branch + ' | ' + r.reason + ' | task_created=' + r.task_created);

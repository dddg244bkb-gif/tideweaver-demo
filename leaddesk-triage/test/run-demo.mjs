import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import { fileURLToPath } from 'node:url';
import { spawn, spawnSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const artifacts = path.join(root, 'artifacts');
const runtimeRoot = path.join(root, '.runtime');
fs.mkdirSync(artifacts, { recursive: true });
fs.mkdirSync(runtimeRoot, { recursive: true });
const stamp = new Date().toISOString().replace(/[:.]/g, '-');
const runtimeDir = path.join(runtimeRoot, 'run-' + stamp + '-' + process.pid);
fs.mkdirSync(runtimeDir, { recursive: true });
const n8nPkg = JSON.parse(fs.readFileSync(path.join(root, 'node_modules', 'n8n', 'package.json'), 'utf8'));
const n8nBin = path.join(root, 'node_modules', 'n8n', 'bin', 'n8n');
const clean = (s) => String(s ?? '').replace(/\u001b\[[0-9;]*[A-Za-z]/g, '').replaceAll(root, '<DEMO_ROOT>').replaceAll(root.replaceAll('\\', '/'), '<DEMO_ROOT>').replaceAll(root.replaceAll('/', '\\'), '<DEMO_ROOT>').trim();
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
function freePort() { return new Promise((resolve, reject) => { const srv = net.createServer(); srv.once('error', reject); srv.listen(0, '127.0.0.1', () => { const p = srv.address().port; srv.close(() => resolve(p)); }); }); }
function expect(cond, msg) { if (!cond) throw new Error('ASSERTION_FAILED: ' + msg); }
function futureUtc(daysMin, utcDay, hour) {
  const d = new Date(Date.now() + (daysMin + 1) * 86400000);
  d.setUTCHours(hour, 0, 0, 0);
  while (d.getUTCDay() !== utcDay || d.getTime() < Date.now() + daysMin * 86400000) d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString().replace('.000Z', 'Z');
}
const validSlot = futureUtc(3, 3, 10);
const invalidSlot = futureUtc(5, 0, 10);
const base = (name, email, phone, extra = {}) => ({
  source: 'synthetic_form_v1',
  contact_name: name + ' (synthetic)',
  company: 'Example Test Co (fictional)',
  email, phone,
  message: 'We are ready to start. Please send a proposal and book a call this week.',
  budget_usd: 1200, timeline_days: 7, preferred_slot: validSlot, consent_to_contact: true, ...extra
});
const qualifiedA = base('Mira Chen', 'mira.chen@example.test', '+1 (202) 555-0101');
const duplicateA = base('Mira Chen', 'MIRA.CHEN@EXAMPLE.TEST', '+1 202 555 0101', { source: ' Synthetic_Form_V1 ', preferred_slot: validSlot.replace('Z', '+00:00') });
const missingBudget = base('Devon Reed', 'devon.reed@example.test', '+1 202-555-0103', { message: 'Please send pricing and book a call ASAP. We are ready to start.', timeline_days: 5 }); delete missingBudget.budget_usd;
const enterprise = base('Alex Morgan', 'alex.morgan@example.test', '+1 202-555-0104', { budget_usd: 15000, message: 'We need a custom migration proposal. Budget approved. Book a consultation ASAP. Please send pricing.' });
const badSlot = base('Priya Nair', 'priya.nair@example.test', '+1 202-555-0105', { budget_usd: 2400, preferred_slot: invalidSlot });
const lowIntent = base('Morgan Vale', 'morgan.vale@example.test', '+1 202-555-0102', { budget_usd: 250, timeline_days: 60, message: 'Just browsing for now, maybe later.' });
const spam = base('Sales Pitch', 'sales.pitch@example.test', '+1 202-555-0106', { budget_usd: 1500, message: 'We offer SEO services and backlinks for your website. Book a call to discuss pricing.' });
const noConsent = base('Casey Stone', 'casey.stone@example.test', '+1 202-555-0108', { consent_to_contact: false });
const qualifiedB = base('Jon Bell', 'jon.bell@example.test', '+1 202-555-0107', { budget_usd: 750, timeline_days: 10 });
const cases = [
  { id: '01-qualified-first', payload: qualifiedA, expect: { branch: 'qualified_simulated_plan', reason: 'high_intent_contactable_within_booking_rules', task_created: true, tasks_created: 1 } },
  { id: '02-duplicate-same-source', payload: duplicateA, expect: { branch: 'duplicate', reason: 'idempotency_key_already_has_simulated_plan', task_created: false, duplicate: true, tasks_created: 1, duplicates_blocked: 1 } },
  { id: '03-needs-human-missing-budget', payload: missingBudget, expect: { branch: 'needs_human', reason: 'required_information_missing_or_invalid', task_created: false, tasks_created: 1 }, missing: 'budget_usd' },
  { id: '04-needs-human-enterprise', payload: enterprise, expect: { branch: 'needs_human', reason: 'enterprise_budget_requires_manual_review', task_created: false, tasks_created: 1 } },
  { id: '05-needs-human-slot', payload: badSlot, expect: { branch: 'needs_human', reason: 'booking_slot_outside_tue_thu_10_or_14_utc', task_created: false, tasks_created: 1 }, missing: 'preferred_slot' },
  { id: '06-low-intent', payload: lowIntent, expect: { branch: 'low_intent', reason: 'fewer_than_3_deterministic_buying_signals', task_created: false, tasks_created: 1 } },
  { id: '07-declined-vendor-spam', payload: spam, expect: { branch: 'declined', reason: 'unsolicited_vendor_or_spam_signals', task_created: false, tasks_created: 1 } },
  { id: '08-declined-no-consent', payload: noConsent, expect: { branch: 'declined', reason: 'contact_consent_declined', task_created: false, tasks_created: 1 } },
  { id: '09-qualified-second-key', payload: qualifiedB, expect: { branch: 'qualified_simulated_plan', reason: 'high_intent_contactable_within_booking_rules', task_created: true, tasks_created: 2 } },
];
let server = null; let serverOut = ''; let serverErr = ''; let exitInfo = null; let cliLogPath = null;
const evidence = { meta: {}, checks: [], responses: [], outcome: 'running' };
try {
  const port = await freePort();
  const home = path.join(runtimeDir, 'n8n-user');
  fs.mkdirSync(home, { recursive: true });
  const env = { ...process.env, CI: 'true', N8N_USER_FOLDER: home, N8N_ENCRYPTION_KEY: randomBytes(32).toString('hex'), N8N_PORT: String(port), N8N_HOST: '127.0.0.1', N8N_LISTEN_ADDRESS: '127.0.0.1', N8N_PROTOCOL: 'http', N8N_DIAGNOSTICS_ENABLED: 'false', N8N_VERSION_NOTIFICATIONS_ENABLED: 'false', N8N_PERSONALIZATION_ENABLED: 'false', N8N_HIRING_BANNER_ENABLED: 'false', N8N_TEMPLATES_ENABLED: 'false', N8N_COMMUNITY_PACKAGES_ENABLED: 'false', N8N_SECURE_COOKIE: 'false', N8N_LOG_LEVEL: 'info' }; env.PATH = path.dirname(process.execPath) + path.delimiter + (env.PATH || env.Path || '');
  const cliPath = path.join(runtimeDir, 'n8n-cli.log');
  cliLogPath = cliPath;
  fs.writeFileSync(cliPath, '');
  const cli = (args, timeout = 180000) => { const r = spawnSync(process.execPath, [n8nBin, ...args], { cwd: root, env, encoding: 'utf8', timeout }); const txt = clean([r.stdout, r.stderr].filter(Boolean).join('\n')); fs.appendFileSync(cliPath, '$ n8n ' + args.join(' ') + '\n' + txt + '\n[exit ' + r.status + ']\n\n'); return { status: r.status, text: txt, error: r.error }; };
  const version = cli(['--version'], 30000);
  expect(version.status === 0, 'n8n --version failed: ' + version.text);
  const workflowPath = path.join(root, 'workflows', 'leaddesk-triage.workflow.json');
  const imported = cli(['import:workflow', '--input', workflowPath]);
  expect(imported.status === 0, 'n8n import:workflow failed: ' + imported.text);
  const listed = cli(['list:workflow'], 60000);
  expect(listed.status === 0, 'n8n list:workflow failed: ' + listed.text);
  const listRow = listed.text.split(/\r?\n/).map(l => l.trim()).find(l => l.includes('|LeadDesk - Missed Inbound Lead Triage'));
  expect(!!listRow, 'imported workflow not listed: ' + listed.text);
  const workflowId = listRow.split('|')[0].trim();
  const activated = cli(['publish:workflow', '--id=' + workflowId], 60000);
  expect(activated.status === 0, 'n8n publish:workflow failed: ' + activated.text);
  expect(/published|publishing|success/i.test(activated.text), 'publish result not confirmed: ' + activated.text);
  const baseUrl = 'http://127.0.0.1:' + port;
  server = spawn(process.execPath, [n8nBin, 'start'], { cwd: root, env, stdio: ['ignore', 'pipe', 'pipe'] });
  server.stdout.on('data', d => { serverOut += d.toString(); });
  server.stderr.on('data', d => { serverErr += d.toString(); });
  server.on('exit', (code, signal) => { exitInfo = { code, signal }; });
  let ready = false;
  const deadline = Date.now() + 90000;
  while (Date.now() < deadline) {
    if (exitInfo) throw new Error('n8n server exited early: ' + JSON.stringify(exitInfo) + '\n' + clean(serverOut + '\n' + serverErr).slice(-4000));
    try { const r = await fetch(baseUrl + '/healthz', { signal: AbortSignal.timeout(1500) }); if (r.ok) { ready = true; break; } } catch {}
    await sleep(700);
  }
  if (!ready) throw new Error('n8n server not ready in 90s: ' + clean(serverOut + '\n' + serverErr).slice(-4000));
  // /healthz becomes ready before the CLI publication outbox activates the webhook.
  // Probe read-only GET until n8n explicitly recognizes the route as POST-only; never replay the lead POST.
  let routeReady = false; let lastProbe = '';
  const activationDeadline = Date.now() + 90000;
  while (Date.now() < activationDeadline) {
    if (exitInfo) throw new Error('n8n server exited while activating: ' + JSON.stringify(exitInfo));
    const probe = await fetch(baseUrl + '/webhook/leaddesk-triage', { method: 'GET', signal: AbortSignal.timeout(1500) }).catch(() => null);
    const body = probe ? await probe.text().catch(() => '') : '';
    lastProbe = probe ? probe.status + ' ' + body.slice(0, 160) : 'fetch failed';
    if (probe && body.includes('Did you mean to make a POST request')) { routeReady = true; break; }
    await sleep(700);
  }
  if (!routeReady) throw new Error('webhook POST route not registered within 90s; last probe: ' + lastProbe + '\n' + clean(serverOut + '\n' + serverErr).slice(-4000));
  await sleep(300);
  const versionMatch = version.text.match(/\d+\.\d+\.\d+[^\s]*/);
  evidence.meta = { executed_at_utc: new Date().toISOString(), n8n_version_output: version.text, installed_n8n_package_version: n8nPkg.version, node_version: process.version, platform: process.platform, local_webhook_url: baseUrl + '/webhook/leaddesk-triage', valid_slot_utc: validSlot, invalid_slot_utc: invalidSlot, test_data_origin: 'hand-authored synthetic records; .test domains; NANP 202-555-0100..0199 fictional numbers' };
  let firstTaskId = null; let firstFingerprint = null; let firstKey = null; let secondTaskId = null;
  for (let i = 0; i < cases.length; i++) {
    const c = cases[i];
    const res = await fetch(baseUrl + '/webhook/leaddesk-triage', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(c.payload), signal: AbortSignal.timeout(30000) });
    const text = await res.text();
    expect(res.status === 200, c.id + ' HTTP status ' + res.status + ' body=' + text.slice(0, 500));
    let json; try { json = JSON.parse(text); } catch { throw new Error(c.id + ' response is not JSON: ' + text.slice(0, 500)); }
    const e = c.expect;
    expect(json.branch === e.branch, c.id + ' branch expected ' + e.branch + ' got ' + json.branch + ' reason=' + json.classification?.reason);
    expect(json.classification?.reason === e.reason, c.id + ' reason expected ' + e.reason + ' got ' + json.classification?.reason);
    expect(json.idempotency?.task_created === e.task_created, c.id + ' task_created expected ' + e.task_created);
    expect(json.state_snapshot?.tasks_created === e.tasks_created, c.id + ' tasks_created expected ' + e.tasks_created + ' got ' + json.state_snapshot?.tasks_created);
    if (e.duplicate) { expect(json.idempotency?.duplicate === true, c.id + ' duplicate must be true'); expect(json.plan === null, c.id + ' duplicate must not return a new plan'); expect(json.idempotency?.original_task_id === firstTaskId, c.id + ' duplicate must reference first task'); expect(json.idempotency?.key === firstKey, c.id + ' normalized key must match first'); expect(json.state_snapshot?.duplicates_blocked === 1, c.id + ' duplicates_blocked must be 1'); expect(typeof json.idempotency?.original_created_at === 'string' && json.idempotency.original_created_at.length > 0, 'duplicate must expose original_created_at'); }
    if (c.missing) expect(json.classification?.missing_or_invalid_fields?.includes(c.missing), c.id + ' missing field ' + c.missing + ' not reported');
    expect(json.plan !== undefined, c.id + ' plan field missing');
    expect(json.integration_status?.llm_used === false && json.integration_status?.email_connected === false && json.integration_status?.calendar_connected === false && json.integration_status?.payment_connected === false, c.id + ' integration status must be explicit and false');
    if (e.branch === 'qualified_simulated_plan') {
      expect(json.plan?.status === 'simulation_only_not_executed', c.id + ' plan status');
      expect(json.plan?.appointment_hold?.status === 'simulated_only' && json.plan?.appointment_hold?.calendar_event_created === false, c.id + ' hold must be simulated only');
      expect(json.plan?.side_effects?.emails_sent === 0 && json.plan?.side_effects?.calendar_events_created === 0 && json.plan?.side_effects?.crm_records_created === 0 && json.plan?.side_effects?.payments_charged === 0, c.id + ' side effects must be zero');
      expect(json.classification?.booking_ready === true, c.id + ' booking_ready true');
      expect(json.classification?.intent_score >= 3, c.id + ' intent score >= 3');
      if (i === 0) { firstTaskId = json.plan.task_id; firstFingerprint = json.idempotency.fingerprint_fnv1a64; firstKey = json.idempotency.key; expect(json.normalized?.email === 'mira.chen@example.test', 'email normalization failed'); expect(json.normalized?.phone_e164 === '+12025550101', 'phone normalization failed'); expect(json.normalized?.preferred_slot_utc?.startsWith(validSlot.slice(0, 19)), 'slot not normalized'); }
      else { secondTaskId = json.plan.task_id; expect(secondTaskId !== firstTaskId, 'distinct lead must get distinct task'); }
    }
    if (e.branch === 'needs_human') { expect(json.classification?.manual_review_required === true, c.id + ' manual_review_required'); expect(json.plan === null, c.id + ' no plan for needs_human'); }
    if (e.branch === 'low_intent' || e.branch === 'declined') { expect(json.plan === null, c.id + ' no plan for ' + e.branch); expect(json.classification?.booking_ready === false, c.id + ' booking_ready false'); }
    evidence.checks.push({ case: c.id, status: 'PASS', http_status: res.status, expected_branch: e.branch, expected_reason: e.reason, tasks_created: json.state_snapshot.tasks_created });
    evidence.responses.push({ case: c.id, synthetic_input: c.payload, response: json });
    fs.writeFileSync(path.join(artifacts, 'response-' + c.id + '.json'), JSON.stringify({ synthetic_input: c.payload, http_status: res.status, response: json }, null, 2) + '\n');
  }
  expect(evidence.responses.length === 9 && evidence.checks.every(x => x.status === 'PASS'), 'all cases must pass');
  const final = evidence.responses[evidence.responses.length - 1].response.state_snapshot;
  expect(final.received === 9 && final.tasks_created === 2 && final.duplicates_blocked === 1 && final.stored_plans === 2, 'final persisted state counters mismatch: ' + JSON.stringify(final));
  evidence.persisted_state_snapshot = final;
  const exported = cli(['export:workflow', '--all', '--output', path.join(artifacts, 'n8n-exported-workflow.json')]);
  evidence.workflow_export_cli = { exit_code: exported.status, note: 'Optional post-run n8n export; check file for runtime staticData.' };
  evidence.outcome = 'PASS';
  evidence.server_startup_excerpt = clean(serverOut + '\n' + serverErr).split(/\r?\n/).filter(l => /ready|Editor|version|webhook|error/i.test(l)).slice(-12);
  fs.writeFileSync(path.join(artifacts, 'test-results.json'), JSON.stringify(evidence, null, 2) + '\n');
  fs.writeFileSync(path.join(artifacts, 'cli-output.log'), fs.readFileSync(cliPath, 'utf8') + '\n[exit code] ' + activated.status + '\n');
  console.log('PASS: ' + evidence.checks.length + ' synthetic cases through n8n ' + n8nPkg.version);
  for (const x of evidence.checks) console.log(x.case + ' -> ' + x.expected_branch + ' [' + x.expected_reason + '] tasks_created=' + x.tasks_created);
  console.log('STATE ' + JSON.stringify(final));
  console.log('FIRST_TASK ' + firstTaskId + ' SECOND_TASK ' + secondTaskId);
} catch (err) {
  evidence.outcome = 'FAIL'; evidence.error = clean(err && err.stack || err); evidence.server_log_tail = clean(serverOut + '\n' + serverErr).slice(-7000); if (cliLogPath && fs.existsSync(cliLogPath)) { try { fs.writeFileSync(path.join(artifacts, 'cli-output.log'), fs.readFileSync(cliLogPath, 'utf8')); } catch {} }
  try { fs.writeFileSync(path.join(artifacts, 'test-results.json'), JSON.stringify(evidence, null, 2) + '\n'); fs.writeFileSync(path.join(artifacts, 'failure.log'), evidence.error + '\n--- server log ---\n' + evidence.server_log_tail + '\n'); } catch {}
  console.error('FAIL: ' + clean(err && err.message || err));
  if (evidence.server_log_tail) console.error(evidence.server_log_tail);
  process.exitCode = 1;
} finally {
  if (server && server.pid) { try { spawnSync('taskkill', ['/PID', String(server.pid), '/T', '/F'], { encoding: 'utf8', timeout: 15000 }); } catch {} await sleep(1000); }
  try { fs.rmSync(runtimeDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 300 }); } catch {}
}

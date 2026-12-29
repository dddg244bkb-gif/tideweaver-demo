import fs from 'node:fs';
const r = JSON.parse(fs.readFileSync(new URL('../artifacts/test-results.json', import.meta.url), 'utf8'));
const raw = JSON.parse(fs.readFileSync(new URL('../artifacts/n8n-exported-workflow.json', import.meta.url), 'utf8'));
const w = Array.isArray(raw) ? raw[0] : raw;
const checks = { outcome: r.outcome, meta: r.meta, checkCount: r.checks?.length, passCount: r.checks?.filter(x => x.status === 'PASS').length, responseCount: r.responses?.length, persisted_state_snapshot: r.persisted_state_snapshot, allChecks: r.checks?.map(x => x.case + ':' + x.status), workflowExportCli: r.workflow_export_cli, startup: r.server_startup_excerpt, exportedActive: w.active, exportedVersionId: w.versionId, exportedActiveVersionId: w.activeVersionId, exportedStaticData: w.staticData, error: r.error };
console.log(JSON.stringify(checks, null, 2));
const ok = r.outcome === 'PASS' && r.checks?.length === 9 && r.checks.every(x => x.status === 'PASS') && r.responses?.length === 9 && Object.values(r.persisted_state_snapshot || {}).length >= 4;
process.exitCode = ok ? 0 : 1;

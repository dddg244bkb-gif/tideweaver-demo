// ORIGINAL DEMO LOGIC. Synthetic data only. No network calls or external side effects.
// Deterministic triage rules. Idempotency state lives only in this n8n workflow's production staticData.
const incoming = $input.first().json;
const body = (incoming.body && typeof incoming.body === 'object' && !Array.isArray(incoming.body)) ? incoming.body : incoming;
const now = new Date();
const nowIso = now.toISOString();
const store = $getWorkflowStaticData('global');
if (!store.leaddeskDemo || !store.leaddeskDemo.plans || !store.leaddeskDemo.counters) {
  store.leaddeskDemo = { plans: {}, counters: { received: 0, tasks_created: 0, duplicates_blocked: 0 } };
}
const state = store.leaddeskDemo;
state.counters.received += 1;
const str = (v) => typeof v === 'string' ? v.trim() : '';
function parseMoney(v) {
  if (typeof v === 'number' && Number.isFinite(v)) return Math.round(v * 100) / 100;
  if (typeof v === 'string') { const s = v.trim().replace(/[$,]/g, ''); if (/^\d+(\.\d{1,2})?$/.test(s)) return Number(s); }
  return null;
}
function parseDays(v) {
  if (typeof v === 'number' && Number.isInteger(v)) return v;
  if (typeof v === 'string' && /^\d+$/.test(v.trim())) return Number(v.trim());
  return null;
}
function normalizePhone(v) {
  if (typeof v !== 'string') return null;
  const s = v.trim();
  if (!s || !/^[+\d\s().-]+$/.test(s)) return null;
  let d = s.replace(/[\s().-]/g, '');
  if (d.startsWith('00')) d = '+' + d.slice(2);
  if (!d.startsWith('+')) {
    if (/^\d{10}$/.test(d)) d = '+1' + d;
    else if (/^1\d{10}$/.test(d)) d = '+86' + d;
    else return null;
  }
  return /^\+[1-9]\d{7,14}$/.test(d) ? d : null;
}
function parseSlot(v) {
  const raw = str(v);
  if (!raw) return { value: null, issue: 'missing' };
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?(\.\d{1,3})?(Z|[+-]\d{2}:\d{2})$/.test(raw)) return { value: null, issue: 'invalid_format' };
  const d = new Date(raw);
  if (!Number.isFinite(d.getTime())) return { value: null, issue: 'invalid_format' };
  const day = d.getUTCDay();
  const hour = d.getUTCHours();
  const withinPublishedSlots = [2, 3, 4].includes(day) && [10, 14].includes(hour) && d.getUTCMinutes() === 0 && d.getUTCSeconds() === 0;
  if (!withinPublishedSlots) return { value: null, issue: 'outside_tue_thu_10_or_14_utc' };
  if (d.getTime() <= now.getTime() + 12 * 60 * 60 * 1000) return { value: null, issue: 'less_than_12h_notice_or_past' };
  return { value: d.toISOString(), issue: null };
}
function fnv1a64(text) {
  let h = 14695981039346656037n;
  const prime = 1099511628211n;
  for (let i = 0; i < text.length; i++) { h ^= BigInt(text.charCodeAt(i)); h = BigInt.asUintN(64, h * prime); }
  return h.toString(16).padStart(16, '0');
}
const source = str(body.source).toLowerCase();
const contactName = str(body.contact_name);
const company = str(body.company).slice(0, 120);
const email = str(body.email).toLowerCase();
const emailValid = email.length <= 254 && /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email);
const phone = normalizePhone(body.phone);
const message = str(body.message).replace(/\s+/g, ' ');
const budget = parseMoney(body.budget_usd);
const timeline = parseDays(body.timeline_days);
const slot = parseSlot(body.preferred_slot);
const errors = {};
if (!/^[a-z0-9][a-z0-9_-]{0,39}$/.test(source)) errors.source = 'missing_or_invalid_slug';
if (!contactName || contactName.length > 100) errors.contact_name = 'missing_or_too_long';
if (!emailValid) errors.email = 'missing_or_invalid_format';
if (!phone) errors.phone = 'missing_or_unrecognized_e164_format';
if (!message || message.length > 4000) errors.message = 'missing_or_too_long';
if (budget === null || budget < 0) errors.budget_usd = 'missing_or_invalid_nonnegative_amount';
if (timeline === null || timeline < 0) errors.timeline_days = 'missing_or_invalid_nonnegative_integer';
const missingFields = Object.keys(errors);
if (typeof body.consent_to_contact !== 'boolean') missingFields.push('consent_to_contact');
const OPTOUT = /\b(unsubscribe me|remove me from your list|do not contact me|stop contacting me)\b/i;
const SPAM = /\b(seo services?|guest posts?|buy backlinks?|backlinks?|crypto investment|outsourced sales|lead generation services?)\b/i;
const VENDOR_OFFER = /\bwe offer (web design|software development|marketing) services?\b/i;
const isOptOut = !!message && OPTOUT.test(message);
const isSpam = !!message && (SPAM.test(message) || VENDOR_OFFER.test(message));
const SIGNALS = [
  { id: 'booking_request', points: 1, pattern: /\b(book|schedule|call|consultation|consult|demo)\b/i },
  { id: 'commercial_intent', points: 1, pattern: /\b(proposal|quote|pricing|cost)\b/i },
  { id: 'urgency', points: 1, pattern: /\b(asap|urgent|immediately|this week|right away)\b/i },
  { id: 'implementation_ready', points: 1, pattern: /\b(start|kickoff|kick-off|onboard|implement|launch|automate|migrate)\b/i },
  { id: 'buying_authority', points: 1, pattern: /\b(ready to (?:buy|start|proceed)|budget approved|approved|decision[- ]maker|i can sign)\b/i }
];
const signals = SIGNALS.filter(s => message && s.pattern.test(message)).map(s => s.id);
const intentScore = SIGNALS.filter(s => signals.includes(s.id)).reduce((a, s) => a + s.points, 0);
let branch = '';
let reason = '';
let manualReview = false;
let missingForBranch = [];
if (isOptOut) { branch = 'declined'; reason = 'contact_opt_out'; }
else if (isSpam) { branch = 'declined'; reason = 'unsolicited_vendor_or_spam_signals'; }
else if (body.consent_to_contact === false) { branch = 'declined'; reason = 'contact_consent_declined'; }
else if (missingFields.length > 0) { branch = 'needs_human'; reason = 'required_information_missing_or_invalid'; manualReview = true; missingForBranch = missingFields.slice(); }
else if (intentScore < 3) { branch = 'low_intent'; reason = 'fewer_than_3_deterministic_buying_signals'; }
else if (budget < 500) { branch = 'low_intent'; reason = 'budget_below_500_usd_pilot_floor'; }
else if (timeline > 30) { branch = 'low_intent'; reason = 'timeline_beyond_30_days'; }
else if (budget >= 10000) { branch = 'needs_human'; reason = 'enterprise_budget_requires_manual_review'; manualReview = true; }
else if (timeline > 14) { branch = 'low_intent'; reason = 'timeline_beyond_14_day_booking_window'; }
else if (slot.issue) { branch = 'needs_human'; reason = 'booking_slot_' + slot.issue; manualReview = true; missingForBranch = ['preferred_slot']; }
else { branch = 'qualified_simulated_plan'; reason = 'high_intent_contactable_within_booking_rules'; }
const key = (emailValid && /^[a-z0-9][a-z0-9_-]{0,39}$/.test(source)) ? ('lead:' + source + ':' + email) : null;
const fingerprint = key ? fnv1a64(key) : null;
let plan = null;
let taskCreated = false;
let originalTaskId = null;
let originalCreatedAt = null;
if (branch === 'qualified_simulated_plan') {
  if (state.plans[key]) {
    branch = 'duplicate';
    reason = 'idempotency_key_already_has_simulated_plan';
    originalTaskId = state.plans[key].task_id;
    originalCreatedAt = state.plans[key].created_at;
    state.counters.duplicates_blocked += 1;
  } else {
    const taskId = 'TASK-' + fingerprint.slice(0, 12).toUpperCase();
    plan = {
      plan_type: 'simulated_follow_up_plan',
      status: 'simulation_only_not_executed',
      task_id: taskId,
      idempotency_key: key,
      created_at: nowIso,
      source: source,
      lead: { contact_name: contactName, company: company || null, email: email, phone_e164: phone },
      intent_score: intentScore,
      appointment_hold: { slot_utc: slot.value, status: 'simulated_only', calendar_event_created: false },
      follow_up: {
        external_messages_sent: 0,
        recommended_steps: [
          { day: 0, action: 'HUMAN_REVIEW_scope_and_draft_reply' },
          { day: 1, action: 'SIMULATED_hold_discovery_call_and_draft_proposal' },
          { day: 4, action: 'SIMULATED_follow_up_if_no_reply' }
        ]
      },
      side_effects: { emails_sent: 0, calendar_events_created: 0, crm_records_created: 0, payments_charged: 0 }
    };
    state.plans[key] = { task_id: taskId, created_at: nowIso, source: source, email: email, slot_utc: slot.value };
    state.counters.tasks_created += 1;
    taskCreated = true;
    originalTaskId = taskId;
    originalCreatedAt = nowIso;
  }
}
const result = {
  demo: 'leaddesk_triage_v1',
  synthetic_notice: 'Synthetic demo output only. No real appointment, email, SMS, calendar, CRM or payment action was executed.',
  processed_at: nowIso,
  branch: branch,
  classification: {
    reason: reason,
    intent_score: intentScore,
    signals: signals,
    booking_ready: branch === 'qualified_simulated_plan',
    manual_review_required: manualReview,
    missing_or_invalid_fields: missingForBranch,
    validation_errors: errors
  },
  normalized: {
    source: source || null,
    contact_name: contactName || null,
    company: company || null,
    email: emailValid ? email : null,
    phone_e164: phone,
    message: message || null,
    budget_usd: budget,
    timeline_days: timeline,
    preferred_slot_utc: slot.issue ? null : slot.value,
    consent_to_contact: typeof body.consent_to_contact === 'boolean' ? body.consent_to_contact : null
  },
  idempotency: {
    key: key,
    fingerprint_fnv1a64: fingerprint,
    task_created: taskCreated,
    duplicate: branch === 'duplicate',
    original_task_id: originalTaskId,
    original_created_at: originalCreatedAt
  },
  plan: plan,
  state_snapshot: { received: state.counters.received, tasks_created: state.counters.tasks_created, duplicates_blocked: state.counters.duplicates_blocked, stored_plans: Object.keys(state.plans).length },
  integration_status: { llm_used: false, email_connected: false, calendar_connected: false, sms_connected: false, crm_connected: false, payment_connected: false }
};
return [{ json: result }];

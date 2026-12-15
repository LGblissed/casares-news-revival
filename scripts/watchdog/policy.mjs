// Nominal UTC slots :13/:43, unique half-open windows ±15 minutes.
import {addTransition, newOutbox, validOutbox} from './outbox.mjs';

export const minute = 60_000;
export const workflowId = 440402585;
export const modeName = 'slot_assist';
const cronMinutes = [16, 20, 46, 50];
export const watchdogCron = `${cronMinutes.join(',')} * * * *`;
const period = 30 * minute;
const tolerance = 15 * minute;
const anchor = 13 * minute;
const cutoff = 8 * minute;
const day = 1440 * minute;
const cap6 = 13; // A rolling window can straddle two jittered boundary slots.
const cap24 = 49;
const activeStatuses = new Set(['queued', 'in_progress', 'requested', 'waiting', 'pending']);
export const activeStates = Object.freeze([...activeStatuses]);
const uuid = /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/;
const pos = s => typeof s === 'string' && /^[1-9][0-9]*$/.test(s);
const hex = (s, n) => typeof s === 'string' && s.length === n && /^[0-9a-f]+$/.test(s);
const instant = n => Number.isSafeInteger(n) && n > 0;
const record = x => x !== null && typeof x === 'object' && !Array.isArray(x);
const validIncidents = list => Array.isArray(list) && list.length <= 32 && new Set(list).size === list.length
  && list.every(value => typeof value === 'string' && /^[a-z0-9][a-z0-9-]{0,47}$/.test(value));
const hold = reason => ({action: 'hold', reason});
const knownIncidents = new Set(['api_unavailable', 'credential_expiring', 'credential_rejected', 'workflow_not_active',
  'heartbeat_unknown', 'runs_unknown', 'queue_stale', 'dispatch_unresolved', 'heartbeat_stale', 'rate_limited']);
const isoStamp = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/;
const stamp = value => typeof value === 'string' && isoStamp.test(value) ? Date.parse(value) : NaN;

export const nominalCronMinute = at => instant(at) ? at - at % minute : null;

function tickSlot(now, scheduledAt) {
  if (!instant(now) || !instant(scheduledAt) || now < scheduledAt) return null;
  // Identify the configured UTC minute using provider time. Raw provider time
  // remains the lower bound, and the absolute slot deadline never moves.
  const nominal = nominalCronMinute(scheduledAt);
  if (!cronMinutes.includes((nominal / minute) % 60)) return null;
  const slot = Math.floor((nominal - anchor) / period) * period + anchor;
  return now < slot + cutoff ? slot : null;
}

function effectiveCycle(state, now) {
  const h = state?.lastEffectiveCycle;
  const ended = stamp(h?.at), prepared = stamp(h?.preparedAt), started = stamp(h?.startedAt);
  if (h?.version !== 1 || h.verification !== 'exact-bundle' || !hex(h.commit, 40) || !hex(h.digest, 64)
      || !hex(h.manifestSha256, 64) || !pos(h.run) || !pos(h.attempt) || !instant(ended)
      || !instant(prepared) || !instant(started) || started > prepared || prepared > ended || ended > now
      || !['valid', 'partial', 'deferred'].includes(h.collectionOutcome)
      || !['healthy', 'degraded'].includes(h.acquisition)) return null;
  return {started, ended};
}

export const heartbeat = (state, now) => effectiveCycle(state, now)?.ended ?? null;

export function validRun(run) {
  return record(run) && instant(run.id) && run.workflow_id === workflowId && run.head_branch === 'main'
    && typeof run.event === 'string' && typeof run.display_title === 'string'
    && (run.status === 'completed' || activeStatuses.has(run.status)) && instant(stamp(run.created_at));
}

export function newJournal(now, stream = crypto.randomUUID()) {
  if (!instant(now) || typeof stream !== 'string' || !uuid.test(stream)) throw Error('invalid provisioning identity');
  return {version: 2, attempts: [], lastTick: now, productionIncidents: [], outbox: newOutbox(stream)};
}

function validJournal(journal, now) {
  if (!record(journal) || journal.version !== 2 || !instant(journal.lastTick) || journal.lastTick > now
      || !validOutbox(journal.outbox, journal.lastTick) || !validIncidents(journal.productionIncidents)
      || !Array.isArray(journal.attempts) || journal.attempts.length > cap24 + 1
      || !journal.attempts.every((entry, i, entries) => record(entry) && instant(entry.at) && instant(entry.slot)
        && entry.slot % period === anchor && entry.at >= entry.slot + 3 * minute && entry.at < entry.slot + cutoff
        && entry.at <= journal.lastTick && (i === 0 || (entries[i - 1].at < entry.at && entries[i - 1].slot < entry.slot)))
      || (journal.lastScheduledAt !== undefined && (!instant(journal.lastScheduledAt) || journal.lastScheduledAt > journal.lastTick))
      || (journal.retryAt !== undefined && !instant(journal.retryAt))
      || (journal.incident !== undefined && !knownIncidents.has(journal.incident))) return false;
  const p = journal.pending, last = journal.attempts.at(-1);
  return p === undefined || (record(p) && typeof p.id === 'string' && uuid.test(p.id)
    && (p.fenced === undefined || p.fenced === true)
    && last !== undefined && p.at === last.at && p.slot === last.slot && (p.runId === undefined || instant(p.runId)));
}

function matchingRun(pending, runs, now) {
  if (pending === undefined) return undefined;
  const notBefore = Math.floor(pending.at / 1000) * 1000; // GitHub emits second precision.
  const candidates = runs.filter(run => run.event === 'workflow_dispatch'
    && run.display_title === `Casares News (live) [watchdog:${pending.id}]`
    && stamp(run.created_at) >= notBefore && stamp(run.created_at) <= now);
  if (pending.runId !== undefined) return candidates.find(run => run.id === pending.runId);
  return candidates.length === 1 ? candidates[0] : undefined;
}

export function decide({now, scheduledAt, state, runs, journal, mode, workflowState, expiresAt, renewable, canary = '100'}) {
  if (mode !== modeName) return hold('disabled');
  const slot = tickSlot(now, scheduledAt);
  if (slot === null) return hold('invalid_tick_time');
  if (!validJournal(journal, now)) return hold('journal_unknown');
  if (!renewable && (!instant(expiresAt) || expiresAt <= now + 14 * day)) return hold('credential_expiring');
  if (workflowState !== 'active') return hold('workflow_not_active');
  const cycle = effectiveCycle(state, now);
  if (cycle === null) return hold('heartbeat_unknown');
  if (!Array.isArray(runs) || !runs.every(validRun) || new Set(runs.map(run => run.id)).size !== runs.length
      || runs.some(run => stamp(run.created_at) > now)) return hold('runs_unknown');
  if (journal.pending !== undefined && !matchingRun(journal.pending, runs, now)) return hold('dispatch_unresolved');

  const active = runs.filter(run => run.status !== 'completed'
    && !(run.event === 'workflow_dispatch' && run.display_title === 'Casares News (check)'));
  if (active.length) return hold(active.some(run => now - stamp(run.created_at) > 45 * minute)
    ? 'queue_stale' : 'run_active');
  if (cycle.started >= slot - tolerance && cycle.ended < slot + tolerance) return hold('slot_effective');
  if (state.lastAcquisitionSlot === slot) return hold('slot_claimed');
  if (journal.attempts.some(entry => entry.slot >= slot)) return hold('slot_reserved');
  const recent = journal.attempts.filter(entry => now - entry.at < day);
  if (recent.some(entry => now - entry.at < 20 * minute)) return hold('cooldown');
  if (recent.length >= cap24 || recent.filter(entry => now - entry.at < 360 * minute).length >= cap6) {
    return hold('dispatch_budget');
  }
  if (!['0', '25', '50', '75', '100'].includes(canary)
      || ((slot - anchor) / period) % 4 >= Number(canary) / 25) return hold('canary_excluded');
  return {action: 'dispatch', reason: 'slot_uncovered', slot};
}

function incidentFor(reason, journal, now, state) {
  if (reason === 'dispatch_unresolved' && now - journal.pending.at < 45 * minute) return undefined;
  if (knownIncidents.has(reason)) return reason;
  const at = heartbeat(state, now);
  return at !== null && now - at >= 180 * minute ? 'heartbeat_stale' : undefined;
}

export async function tick({now, scheduledAt, mode, expiresAt, renewable, canary, read, load, save, post, newId,
  slotFence = false, clock = () => now}) {
  if (mode !== modeName) return hold('disabled');
  const slot = tickSlot(now, scheduledAt);
  if (slot === null) return hold('invalid_tick_time');
  const journal = await load();
  if (journal === undefined) return hold('journal_missing');
  if (!validJournal(journal, now)) return hold('journal_unknown');
  if (journal.lastScheduledAt !== undefined
      && nominalCronMinute(scheduledAt) <= nominalCronMinute(journal.lastScheduledAt)) return hold('replayed_tick');
  let next = {...journal, lastTick: now, lastScheduledAt: scheduledAt,
    attempts: journal.attempts.filter(entry => now - entry.at < day || entry.at === journal.pending?.at)};
  // An older bounded request cannot begin collection in a later slot.
  // Unfenced legacy reservations still require their original receipt.
  const expiredIntent = slotFence && next.pending?.fenced && next.pending.slot < slot ? next.pending.slot : undefined;
  if (expiredIntent !== undefined) {
    delete next.pending;
    next.attempts = next.attempts.filter(entry => now - entry.at < day);
  }

  async function finish(plan, state, retryAt) {
    const incident = incidentFor(plan.reason, next, now, state);
    const transition = incident === journal.incident ? undefined
      : {from: journal.incident ?? null, to: incident ?? null};
    next = {...next, lastReason: plan.reason};
    if (instant(retryAt) && retryAt > now) next.retryAt = retryAt;
    else delete next.retryAt;
    if (incident !== undefined) next.incident = incident;
    else delete next.incident;
    if (transition) next.outbox = addTransition(next.outbox, transition.from, transition.to, now);
    if (state?.version === 1 && validIncidents(state.incidents)) {
      const current = [...state.incidents].sort();
      for (const code of next.productionIncidents) {
        if (!current.includes(code)) next.outbox = addTransition(next.outbox, `prod:${code}`, null, now);
      }
      for (const code of current) {
        if (!next.productionIncidents.includes(code)) next.outbox = addTransition(next.outbox, null, `prod:${code}`, now);
      }
      next.productionIncidents = current;
    }
    await save(next); // Incident and queued notification are a single journal write.
    return {...plan, ...(transition ? {transition} : {}), ...(expiredIntent === undefined ? {} : {expiredIntent})};
  }

  if (!renewable && (!instant(expiresAt) || expiresAt <= now + 14 * day)) {
    return finish(hold('credential_expiring'), undefined, next.retryAt);
  }
  if (next.retryAt > now) return finish(hold('rate_limited'), undefined, next.retryAt);
  const lookback = next.pending?.runId === undefined ? day : 2 * day;
  if (next.pending !== undefined && now - next.pending.at >= lookback) {
    // An absent run beyond the diagnostic lookback is no evidence of non-submission.
    return finish(hold('dispatch_unresolved'));
  }

  async function inspect() {
    try {
      return {view: await read(next.pending, now)};
    } catch (error) {
      const reason = ['credential_rejected', 'rate_limited', 'runs_unknown'].includes(error?.reason)
        ? error.reason : 'api_unavailable';
      return {error: await finish(hold(reason), undefined, error?.retryAt)};
    }
  }

  const first = await inspect();
  if (first.error) return first.error;
  const plan = decide({...first.view, now, scheduledAt, mode, expiresAt, renewable, canary, journal: next});
  // Run identity can close a journal intent. Acquisition success comes only from the durable heartbeat.
  if (!['heartbeat_unknown', 'workflow_not_active', 'runs_unknown', 'journal_unknown'].includes(plan.reason)
      && matchingRun(next.pending, first.view.runs, now)) {
    delete next.pending;
    next.attempts = next.attempts.filter(entry => now - entry.at < day);
  }
  if (plan.action !== 'dispatch') return finish(plan, first.view.state);

  const second = await inspect();
  if (second.error) return second.error;
  const again = decide({...second.view, now, scheduledAt, mode, expiresAt, renewable, canary, journal: next});
  if (again.action !== 'dispatch') return finish(again, second.view.state);
  const reservedAt = clock();
  if (reservedAt < now || tickSlot(reservedAt, scheduledAt) !== slot) return finish(hold('slot_deadline'), second.view.state);
  const id = newId();
  if (typeof id !== 'string' || !uuid.test(id)) throw Error('invalid request identity');
  next = {...next, lastTick: reservedAt, attempts: [...next.attempts, {slot, at: reservedAt}],
    pending: {id, slot, at: reservedAt, ...(slotFence ? {fenced: true} : {})}, lastReason: 'dispatch_reserved'};
  await save(next);
  const beforePost = clock();
  if (beforePost < reservedAt || tickSlot(beforePost, scheduledAt) !== slot) {
    delete next.pending; // No call to post was made. The slot remains spent.
    return finish(hold('slot_deadline'), second.view.state);
  }
  try {
    const runId = await post(id, slot);
    if (!instant(runId)) return finish(hold('dispatch_unresolved'), second.view.state);
    next.pending = {...next.pending, runId};
  } catch (error) {
    return finish(hold('dispatch_unresolved'), second.view.state, error?.retryAt);
  }
  return finish({action: 'submitted', reason: 'dispatch_accepted', id, slot, runId: next.pending.runId}, second.view.state);
}

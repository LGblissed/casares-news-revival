import assert from 'node:assert/strict';
import {test} from 'node:test';
import {decide, heartbeat, minute, newJournal, tick, workflowId} from '../scripts/watchdog/policy.mjs';
import {addTransition, deliver, MAX_ATTEMPTS} from '../scripts/watchdog/outbox.mjs';
import worker, {readInventory, retryAt, Watchdog} from '../scripts/watchdog/worker.mjs';

const now = Date.parse('2026-12-07T23:46:00Z');
const nominal = now - 3 * minute;
const expiresAt = now + 100 * 1440 * minute;
const intentId = '12345678-1234-4234-a234-123456789abc';
const stream = '98765432-1234-4234-a234-123456789abc';
const iso = timestamp => new Date(timestamp).toISOString();
const journalAt = (at = now, fields = {}) => ({...newJournal(at, stream), ...fields});
const attemptAgo = (steps, offset = 3) => {
  const slot = nominal - steps * 30 * minute;
  return {slot, at: slot + offset * minute};
};
const effective = (started, ended) => ({lastEffectiveCycle: {
  version: 1, at: iso(ended), preparedAt: iso(ended), startedAt: iso(started),
  commit: 'a'.repeat(40), digest: 'b'.repeat(64), manifestSha256: 'c'.repeat(64),
  run: '41', attempt: '1', collectionOutcome: 'valid', acquisition: 'healthy', verification: 'exact-bundle',
}});
const state = (age = 120, at = now) => effective(at - (age + 1) * minute, at - age * minute);
const view = {state: state(), runs: [], workflowState: 'active'};
const input = {...view, now, scheduledAt: now, mode: 'slot_assist', expiresAt, journal: journalAt()};
const run = (fields = {}) => ({
  id: 301, workflow_id: workflowId, status: 'completed', created_at: iso(now - minute),
  event: 'workflow_dispatch', head_branch: 'main', display_title: `Casares News (live) [watchdog:${intentId}]`,
  ...fields,
});
const pending = (fields = {}) => journalAt(now, {
  attempts: [attemptAgo(3)], pending: {id: intentId, ...attemptAgo(3), ...fields},
});
const check = (fields, reason) => assert.equal(decide({...input, ...fields}).reason, reason);

test('one half-open slot credits actual start and effective completion together', () => {
  const edge = nominal - 15 * minute;
  check({state: effective(edge, now)}, 'slot_effective');
  check({state: effective(edge - 1, edge)}, 'slot_uncovered');
  check({state: {lastEffectiveCycle: {...state(1).lastEffectiveCycle, startedAt: undefined}}}, 'heartbeat_unknown');
  check({state: {lastEffectiveCycle: {...state().lastEffectiveCycle, startedAt: iso(now)}}}, 'heartbeat_unknown');
  const futureSlot = now + 30 * minute;
  check({now: futureSlot, scheduledAt: futureSlot,
    state: effective(nominal + 14 * minute, nominal + 15 * minute)}, 'slot_uncovered');
  check({mode: 'emergency'}, 'disabled');
  check({mode: 'off'}, 'disabled');
  check({mode: 'toString'}, 'disabled');
});

test('heartbeat is independent of novelty, enabled workflow, and submission', () => {
  check({state: {}}, 'heartbeat_unknown');
  check({state: state(-1)}, 'heartbeat_unknown');
  assert.equal(heartbeat({lastEffectiveCycle: {...state().lastEffectiveCycle, verification: 'json-only'}}, now), null);
  check({expiresAt: now}, 'credential_expiring');
  check({workflowState: 'disabled_inactivity'}, 'workflow_not_active');
  check({runs: [run({workflow_id: 1})]}, 'runs_unknown');
  check({runs: [run({created_at: iso(now + minute)})]}, 'runs_unknown');
});

test('active production and stale queue hold. Exact check dispatch runs in a separate group', () => {
  check({runs: [run({status: 'queued'})]}, 'run_active');
  check({runs: [run({status: 'waiting', created_at: iso(now - 46 * minute)})]}, 'queue_stale');
  check({runs: [run({status: 'in_progress', display_title: 'Casares News (check)'})]}, 'slot_uncovered');
  check({runs: [run({status: 'in_progress', display_title: 'Casares News (demo)'})]}, 'run_active');
  check({runs: [run({status: 'unexpected'})]}, 'runs_unknown');
});

test('a spent slot, malformed attempts, old and regressed journals fail closed', () => {
  const backup = now + 4 * minute;
  check({now: backup, scheduledAt: backup, journal: journalAt(now, {attempts: [attemptAgo(0)]})}, 'slot_reserved');
  check({journal: journalAt(now, {version: 1})}, 'journal_unknown');
  check({journal: journalAt(now, {attempts: [{...attemptAgo(0), at: now + 1}]})}, 'journal_unknown');
  check({journal: journalAt(now + 1)}, 'journal_unknown');
  check({journal: journalAt(now, {attempts: [attemptAgo(0), attemptAgo(0)]})}, 'journal_unknown');
  check({journal: journalAt(now, {pending: {}})}, 'journal_unknown');
  check({journal: journalAt(now, {pending: pending().pending})}, 'journal_unknown');
  check({journal: journalAt(now, {outbox: {stream, events: [null]}})}, 'journal_unknown');
});

test('reconciliation requires UUID, workflow, branch, event, creation time, and a known ID when present', () => {
  check({journal: pending()}, 'dispatch_unresolved');
  check({journal: pending(), runs: [run({display_title: 'Casares News (live)'})]}, 'dispatch_unresolved');
  check({journal: pending(), runs: [run({event: 'schedule'})]}, 'dispatch_unresolved');
  check({journal: pending(), runs: [run({created_at: iso(now - 110 * minute)})]}, 'dispatch_unresolved');
  check({journal: pending(), runs: [run(), run({id: 302})]}, 'dispatch_unresolved');
  check({journal: pending({runId: 302}), runs: [run()]}, 'dispatch_unresolved');
  check({journal: pending({runId: 301}), runs: [run(), run({id: 302})]}, 'slot_uncovered');
  check({journal: pending(), runs: [run()]}, 'slot_uncovered');
});

function fake({postError, rejectSave = 0, initial = journalAt(), lookup = () => view} = {}) {
  let current = structuredClone(initial);
  let posts = 0, reads = 0, saves = 0;
  return {
    args: {
      now, scheduledAt: now, mode: 'slot_assist', expiresAt,
      read: async (...args) => lookup(++reads, ...args),
      load: async () => structuredClone(current),
      save: async value => {
        if (++saves === rejectSave) throw Error('fixture storage write failed');
        current = structuredClone(value);
      },
      post: async id => {
        assert.equal(current.pending.id, id);
        posts++;
        if (postError) throw postError;
        return 301;
      },
      newId: () => intentId,
    },
    get journal() { return current; },
    get posts() { return posts; },
    get reads() { return reads; },
  };
}
const at = (f, minutes) => ({...f.args, now: now + minutes * minute, scheduledAt: now + minutes * minute});

test('failed pre-POST save withholds outbound request. A lost post-result write preserves the reserved intent', async () => {
  const before = fake({rejectSave: 1});
  await assert.rejects(tick(before.args), /fixture storage/);
  assert.equal(before.posts, 0);
  const after = fake({rejectSave: 2});
  await assert.rejects(tick(after.args), /fixture storage/);
  assert.equal(after.posts, 1);
  assert.deepEqual(after.journal.pending, {id: intentId, at: now, slot: nominal});
  const restart = fake({initial: after.journal});
  assert.equal((await tick(at(restart, 120))).reason, 'dispatch_unresolved');
  assert.equal(restart.posts, 0);
});

test('accepted POST saves exact ID. Backup tick sees the same spent slot after a restart', async () => {
  const accepted = fake();
  assert.deepEqual(await tick(accepted.args), {
    action: 'submitted', reason: 'dispatch_accepted', id: intentId, runId: 301, slot: nominal,
  });
  assert.deepEqual(accepted.journal.pending, {id: intentId, at: now, runId: 301, slot: nominal});
  const restart = fake({initial: accepted.journal, lookup: (_, pending) => {
    assert.equal(pending?.runId, 301);
    return {...view, runs: [run({created_at: iso(now)})]};
  }});
  assert.equal((await tick(at(restart, 4))).reason, 'slot_reserved');
  assert.equal(restart.posts, 0);
  assert.equal(restart.journal.pending, undefined);
});

test('ambiguous POST stays on hold, persists one incident, and stops querying after lookback', async () => {
  const f = fake({postError: Error('fixture timeout')});
  assert.equal((await tick(f.args)).reason, 'dispatch_unresolved');
  const first = await tick(at(f, 60));
  assert.deepEqual(first.transition, {from: null, to: 'dispatch_unresolved'});
  assert.equal((await tick(at(f, 64))).transition, undefined);
  assert.equal(f.journal.outbox.events.length, 1);
  const reads = f.reads;
  assert.equal((await tick(at(f, 24 * 60))).reason, 'dispatch_unresolved');
  assert.equal(f.reads, reads);
  assert.equal(f.posts, 1);
});

test('provider seconds do not move the cutoff or create a second nominal tick', async () => {
  const f = fake();
  const at = now + 25_000;
  assert.equal((await tick({...f.args, now: at, scheduledAt: at})).action, 'submitted');
  assert.equal((await tick({...f.args, now: at + 1, scheduledAt: at + 1})).reason, 'replayed_tick');
  assert.equal((await tick({...f.args, now: now + 5 * minute, scheduledAt: at})).reason, 'invalid_tick_time');
  assert.equal(f.posts, 1);
});

test('second view matters, and invalid or replayed cron cannot POST', async () => {
  const f = fake({lookup: count => ({...view, state: count === 1 ? state() : state(1)})});
  assert.equal((await tick(f.args)).reason, 'slot_effective');
  assert.equal((await tick(f.args)).reason, 'replayed_tick');
  assert.equal((await tick({...f.args, scheduledAt: now - 15 * minute})).reason, 'invalid_tick_time');
  assert.equal((await tick({...f.args, scheduledAt: now + 1})).reason, 'invalid_tick_time');
  assert.equal((await tick({...f.args, now: now + 5 * minute})).reason, 'invalid_tick_time');
  assert.equal(f.posts, 0);
  assert.equal(f.reads, 2);
});

test('durable intent clock and recheck immediately before sending obey the cutoff', async () => {
  const f = fake();
  assert.equal((await tick({...f.args, clock: () => now + 1500})).action, 'submitted');
  assert.equal(f.journal.pending.at, now + 1500);
  assert.equal(f.journal.lastTick, now + 1500);
  const late = fake();
  let clockCalls = 0;
  assert.equal((await tick({...late.args, clock: () => ++clockCalls === 1 ? now : now + 5 * minute})).reason, 'slot_deadline');
  assert.equal(late.posts, 0);
  assert.equal(late.journal.pending, undefined);
  assert.equal(late.journal.attempts.length, 1);
});

test('kill switches and missing/corrupt journals never make GitHub calls', async () => {
  const f = fake();
  assert.equal((await tick({...f.args, mode: 'off'})).reason, 'disabled');
  assert.equal((await tick({...f.args, mode: 'emergency'})).reason, 'disabled');
  assert.equal((await tick({...f.args, load: async () => undefined})).reason, 'journal_missing');
  assert.equal((await tick({...f.args, load: async () => null})).reason, 'journal_unknown');
  assert.equal(f.reads, 0);
  assert.equal(f.posts, 0);
  assert.equal(worker.fetch(new Request('https://public.invalid/'), {}).status, 404);
  await worker.scheduled({scheduledTime: now}, {MODE: 'off'});
  await worker.scheduled({scheduledTime: now}, {MODE: 'slot_assist', SLOT_ASSIST_BUDGET_APPROVED: 'false'});
  const object = new Watchdog(serialFixture(undefined).ctx, {MODE: 'slot_assist'});
  const response = await object.fetch(new Request('https://internal/tick', {method: 'POST'}));
  assert.equal((await response.json()).reason, 'disabled');
});

test('read rate-limit is persisted, no requests until Retry-After, recovery emitted once', async () => {
  const retryAt = now + 40 * minute;
  const f = fake({lookup: reads => {
    if (reads === 1) throw Object.assign(Error('fixture rate limit'), {reason: 'rate_limited', retryAt});
    return {...view, state: state(1, now + 60 * minute)};
  }});
  assert.deepEqual((await tick(f.args)).transition, {from: null, to: 'rate_limited'});
  assert.equal((await tick(at(f, 4))).reason, 'rate_limited');
  assert.equal((await tick(at(f, 30))).reason, 'rate_limited');
  assert.equal(f.reads, 1);
  assert.deepEqual((await tick(at(f, 60))).transition, {from: 'rate_limited', to: null});
  assert.equal(f.posts, 0);
});

test('invalid, overflowing, or unknown Retry-After values hold rather than shortening delay', () => {
  assert.equal(retryAt(new Headers(), now), now + 15 * minute);
  assert.equal(retryAt(new Headers({'Retry-After': '3600'}), now), now + 60 * minute);
  assert.equal(retryAt(new Headers({'Retry-After': new Date(now + 90 * minute).toUTCString()}), now), now + 90 * minute);
  for (const raw of ['soon', '1.5', 'Sat, 30 Feb 2026 09:30:00 GMT', '9'.repeat(80)]) {
    assert.equal(retryAt(new Headers({'Retry-After': raw}), now), Number.MAX_SAFE_INTEGER);
  }
  assert.equal(retryAt(new Headers({'X-RateLimit-Remaining': '0'}), now), Number.MAX_SAFE_INTEGER);
  assert.equal(retryAt(new Headers({'Retry-After': '3600', 'X-RateLimit-Remaining': '0',
    'X-RateLimit-Reset': String((now + 90 * minute) / 1000)}), now), now + 90 * minute);
});

test('an ambiguous POST rate limit survives restart without a shortened retry', async () => {
  const f = fake({postError: Object.assign(Error('fixture rate limited'), {retryAt: Number.MAX_SAFE_INTEGER})});
  assert.equal((await tick(f.args)).reason, 'dispatch_unresolved');
  assert.equal(f.journal.retryAt, Number.MAX_SAFE_INTEGER);
  const restarted = fake({initial: f.journal});
  assert.equal((await tick(at(restarted, 30))).reason, 'rate_limited');
  assert.equal(restarted.posts, 0);
  assert.equal(restarted.reads, 0);
});

test('checking an expiring credential preserves the previous rate deadline across renewal', async () => {
  const retryAt = now + 90 * minute;
  const f = fake({lookup: () => { throw Object.assign(Error('fixture limit'), {reason: 'rate_limited', retryAt}); }});
  assert.equal((await tick(f.args)).reason, 'rate_limited');
  assert.equal((await tick({...at(f, 4), expiresAt: now})).reason, 'credential_expiring');
  assert.equal(f.journal.retryAt, retryAt);
  const renewed = fake({initial: f.journal});
  assert.equal((await tick(at(renewed, 30))).reason, 'rate_limited');
  assert.equal(renewed.reads, 0);
});

test('outbox retries the same event after lost ACK, then delivers recovery FIFO', async () => {
  const f = fake({lookup: () => ({...view, state: state(1, now + 30 * minute)})});
  const first = await tick({...f.args, expiresAt: now});
  assert.deepEqual(first.transition, {from: null, to: 'credential_expiring'});
  assert.equal(f.journal.outbox.events.length, 1);
  const [notice] = f.journal.outbox.events;
  const args = {...f.args, now};
  const accepted = [];
  const wrong = await deliver({...args, publish: async event => {
    accepted.push(event.id);
    return {ack: 'wrong'};
  }});
  assert.equal(wrong, 'delivery_unconfirmed');
  assert.equal(f.journal.outbox.events[0].attempts, 1);
  assert.equal(await deliver({...args, publish: async () => assert.fail('early retry')}), 'delivery_backoff');
  const later = now + 30 * minute;
  assert.deepEqual((await tick(at(f, 30))).transition, {from: 'credential_expiring', to: null});
  assert.equal(f.journal.outbox.events.length, 2);

  const restarted = fake({initial: f.journal});
  const publish = async event => {
    accepted.push(event.id);
    return {ack: event.id};
  };
  assert.equal(await deliver({...restarted.args, now: later, publish}), 'acknowledged');
  assert.deepEqual(accepted, [notice.id, notice.id]);
  assert.equal(await deliver({...restarted.args, now: later, publish}), 'acknowledged');
  assert.notEqual(accepted.at(-1), notice.id);
  assert.equal(restarted.journal.outbox.events.length, 0);
});

test('lost ACK persistence cannot remove notice and repeated failures stop at retry budget', async () => {
  const base = journalAt(now);
  base.outbox = addTransition(base.outbox, null, 'api_unavailable', now);
  const lost = fake({initial: base, rejectSave: 2});
  await assert.rejects(deliver({...lost.args, now, publish: async event => ({ack: event.id})}), /fixture storage/);
  assert.equal(lost.journal.outbox.events.length, 1);

  const f = fake({initial: lost.journal});
  let calls = 0;
  for (let i = 1; i < MAX_ATTEMPTS; i++) {
    const due = f.journal.outbox.events[0].nextAt;
    assert.equal(await deliver({...f.args, now: due, publish: async () => {calls++; throw Error('unreachable');}}), 'delivery_unconfirmed');
  }
  assert.equal(await deliver({...f.args, now: f.journal.outbox.events[0].nextAt, publish: async () => assert.fail('extra retry')}),
    'delivery_exhausted');
  assert.equal(calls, MAX_ATTEMPTS - 1);
});

test('notification Retry-After lasts across replacement of the process', async () => {
  const base = journalAt(now);
  base.outbox = addTransition(base.outbox, null, 'api_unavailable', now);
  const f = fake({initial: base});
  const due = now + 90 * minute;
  const publish = async () => {throw Object.assign(Error('receiver unavailable'), {retryAt: due});};
  assert.equal(await deliver({...f.args, now, publish}), 'delivery_unconfirmed');
  assert.equal(f.journal.outbox.events[0].nextAt, due);
  const restarted = fake({initial: f.journal});
  assert.equal(await deliver({...restarted.args, now: due - 1, publish: async () => assert.fail('early retry')}),
    'delivery_backoff');
});

test('outbox capacity is finite and overflow survives as an explicit later notice', async () => {
  const base = journalAt();
  for (let i = 0; i < 40; i++) base.outbox = addTransition(base.outbox, null, 'api_unavailable', now);
  assert.equal(base.outbox.events.length, 32);
  assert.equal(base.outbox.overflow.count, 8);
  const f = fake({initial: base});
  assert.equal(await deliver({...f.args, now, publish: async event => ({ack: event.id})}), 'acknowledged');
  assert.equal(f.journal.outbox.events.length, 32);
  assert.equal(f.journal.outbox.events.at(-1).kind, 'overflow');
  assert.equal(f.journal.outbox.events.at(-1).count, 8);
});

test('watchdog reads durable production incidents even if the run died before notifying', async () => {
  const f = fake({lookup: (number, _, at) => ({...view, state: {version: 1, ...state(1, at),
    ...(number === 1 ? {incidents: ['publisher-pacing-portal-el-toro']} : number === 3 ? {incidents: []} : {})}})});
  await tick(f.args);
  await tick(at(f, 30)); // Absent producer alert data cannot imply recovery.
  assert.deepEqual(f.journal.outbox.events.map(({from, to}) => ({from, to})), [
    {from: null, to: 'prod:publisher-pacing-portal-el-toro'},
  ]);
  await tick(at(f, 60));
  assert.deepEqual(f.journal.outbox.events.map(({from, to}) => ({from, to})), [
    {from: null, to: 'prod:publisher-pacing-portal-el-toro'},
    {from: 'prod:publisher-pacing-portal-el-toro', to: null},
  ]);
});

const fixtureState = Buffer.from(JSON.stringify(state()));
const apiFixture = ({pages, direct} = {}) => async path => {
  const url = new URL(path, 'https://api.github.com');
  if (url.pathname.endsWith('/contents/health.json')) return {
    value: {encoding: 'base64', content: fixtureState.toString('base64'), size: fixtureState.length},
  };
  if (url.pathname.endsWith(`/actions/workflows/${workflowId}`)) {
    return {value: {id: workflowId, path: '.github/workflows/pages.yml', state: 'active'}};
  }
  if (url.pathname.endsWith('/actions/runs/301')) return {value: direct ?? null};
  assert.ok(url.pathname.endsWith(`/actions/workflows/${workflowId}/runs`));
  const recent = url.searchParams.has('created');
  const number = Number(url.searchParams.get('page'));
  const {runs = [], total = runs.length, link} = recent ? pages?.[number - 1] ?? {} : {};
  return {value: {total_count: total, workflow_runs: runs}, headers: new Headers(link ? {link} : {})};
};

test('complete bounded pagination, direct run lookup, and Link never carries credentials to arbitrary URL', async () => {
  const pageOne = Array.from({length: 100}, (_, i) => run({id: 1000 + i}));
  const observed = await readInventory(apiFixture({
    pages: [{runs: pageOne, total: 101, link: '<https://untrusted.example/>; rel="next"'},
      {runs: [run({id: 1100})], total: 101}],
    direct: run(),
  }), {runId: 301}, now);
  assert.equal(observed.runs.length, 102);
  assert.ok(observed.runs.some(result => result.id === 301));
  for (const pages of [
    [{runs: pageOne, total: 101}],
    [{runs: pageOne, total: 201, link: '<https://api.github.com/>; rel="next"'}],
    [{runs: pageOne, total: 101, link: '<https://api.github.com/>; rel="next"'}, {runs: [pageOne[0]], total: 101}],
    [{runs: pageOne, total: 101, link: '<https://api.github.com/>; rel="next"'}, {runs: [run({id: 1100})], total: 100}],
  ]) {
    await assert.rejects(readInventory(apiFixture({pages}), undefined, now), /runs_unknown/);
  }
});

test('parallel reads retain the longest observed rate deadline', async () => {
  const deadlines = [now + 20 * minute, Number.MAX_SAFE_INTEGER, now + 40 * minute, now + minute];
  const request = async () => {
    throw Object.assign(Error('different rate limit'), {reason: 'rate_limited', retryAt: deadlines.shift()});
  };
  await assert.rejects(readInventory(request, undefined, now),
    error => error.reason === 'rate_limited' && error.retryAt === Number.MAX_SAFE_INTEGER);
});

function serialFixture(initial) {
  let persistent = structuredClone(initial), buffered, tail = Promise.resolve();
  const ctx = {
    storage: {
      get: async () => structuredClone(persistent),
      put: async (_, journal) => {buffered = structuredClone(journal);},
      sync: async () => {persistent = structuredClone(buffered);},
    },
    blockConcurrencyWhile: task => {
      const execution = tail.then(task);
      tail = execution.catch(() => {});
      return execution;
    },
  };
  return {ctx, get journal() {return persistent;}};
}

test('adapter serializes overlapped cron, syncs intent before POST, and restores it on a new instance (runtime double)', async t => {
  let simulatedNow = now;
  const storage = serialFixture(journalAt());
  t.mock.method(Date, 'now', () => simulatedNow);
  const fixture = apiFixture();
  let posts = 0;
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(new URL(url).origin, 'https://api.github.com');
    if (options.method === 'POST') {
      posts++;
      assert.equal(storage.journal.pending.id, JSON.parse(options.body).inputs.watchdog_id);
      assert.equal(String(storage.journal.pending.slot), JSON.parse(options.body).inputs.watchdog_slot);
      assert.equal(storage.journal.pending.fenced, true);
      assert.equal(JSON.parse(options.body).ref, 'main');
      return Response.json({workflow_run_id: 301});
    }
    const path = url.split('/repos/LGblissed/casares-news-revival')[1];
    const {value, headers} = await fixture(path);
    return value === null ? new Response(null, {status: 404}) : Response.json(value, {headers});
  });
  const env = {MODE: 'slot_assist', SLOT_ASSIST_BUDGET_APPROVED: 'true',
    ALLOW_LEGACY_TOKEN: 'true', TOKEN_EXPIRES_AT: iso(expiresAt), GITHUB_TOKEN: 'fixture-only'};
  const request = () => new Request('https://internal/tick', {
    method: 'POST', body: JSON.stringify({scheduledAt: simulatedNow}),
  });
  const object = new Watchdog(storage.ctx, env);
  const responses = await Promise.all([object.fetch(request()), object.fetch(request())]);
  assert.deepEqual((await Promise.all(responses.map(r => r.json()))).map(value => value.action), ['submitted', 'hold']);
  assert.equal(posts, 1);
  simulatedNow += 30 * minute;
  const replacement = new Watchdog(storage.ctx, env);
  const recovery = await (await replacement.fetch(request())).json();
  assert.equal(recovery.reason, 'dispatch_accepted');
  assert.equal(storage.journal.pending.runId, 301);
  assert.equal(storage.journal.pending.slot, nominal + 30 * minute);
  assert.equal(posts, 2);
});

test('a fenced timeout spends its own slot and allows a later slot to recover', async () => {
  const f = fake({postError: Error('fixture timeout')});
  assert.equal((await tick({...f.args, slotFence: true})).reason, 'dispatch_unresolved');
  assert.equal((await tick({...at(f, 4), slotFence: true})).reason, 'dispatch_unresolved');
  assert.equal(f.posts, 1);
  assert.equal((await tick({...at(f, 30), slotFence: true})).reason, 'dispatch_unresolved');
  assert.equal(f.posts, 2);
  assert.equal(f.journal.pending.slot, nominal + 30 * minute);
});

test('shadow runs the read-only policy and never touches the dispatch journal', async t => {
  t.mock.method(Date, 'now', () => now);
  const fixture = apiFixture();
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(options.method, 'GET');
    const path = url.split('/repos/LGblissed/casares-news-revival')[1];
    const {value, headers} = await fixture(path);
    return Response.json(value, {headers});
  });
  const ctx = {
    blockConcurrencyWhile: task => task(),
    storage: {get: () => assert.fail('shadow must not read the journal'), put: () => assert.fail('shadow must not update the journal')},
  };
  const object = new Watchdog(ctx, {MODE: 'shadow', TOKEN_EXPIRES_AT: iso(expiresAt), GITHUB_TOKEN: 'fixture-only'});
  const response = await object.fetch(new Request('https://internal/tick', {
    method: 'POST', body: JSON.stringify({scheduledAt: now}),
  }));
  assert.equal((await response.json()).reason, 'slot_uncovered');
});

test('the optional exception service receives only a durable event and exact ACK clears it', async t => {
  let simulatedNow = now;
  const storage = serialFixture(journalAt());
  t.mock.method(Date, 'now', () => simulatedNow);
  t.mock.method(globalThis, 'fetch', async () => assert.fail('credential guard forbids API effects in this test'));
  const delivered = [];
  const env = {MODE: 'slot_assist', SLOT_ASSIST_BUDGET_APPROVED: 'true', ALLOW_LEGACY_TOKEN: 'true',
    TOKEN_EXPIRES_AT: iso(now), NOTIFICATIONS: 'bound',
    NOTIFICATION_SINK: {fetch: async (url, options) => {
      assert.equal(url, 'https://notification.internal/exception');
      const event = JSON.parse(options.body);
      assert.equal(storage.journal.outbox.events[0].id, event.id);
      assert.equal(storage.journal.outbox.events[0].attempts, 1);
      assert.deepEqual(Object.keys(event).sort(), ['at', 'from', 'id', 'kind', 'seq', 'to']);
      delivered.push(event);
      return Response.json({ack: event.id});
    }}};
  const object = new Watchdog(storage.ctx, env);
  function tickOnce() {
    return object.fetch(new Request('https://internal/tick', {
      method: 'POST', body: JSON.stringify({scheduledAt: simulatedNow}),
    })).then(response => response.json());
  }
  assert.equal((await tickOnce()).notice, 'acknowledged');
  assert.equal(storage.journal.outbox.events.length, 0);
  simulatedNow += 4 * minute;
  assert.equal((await tickOnce()).notice, 'empty');
  assert.equal(delivered.length, 1);
});

// An independent scorer assigns both observed timestamps to one midpoint-bounded UTC slot.
function score(periods, cycles) {
  const slots = new Set();
  const gaps = [];
  let prior;
  for (const {started, ended} of cycles) {
    const left = nominal - 15 * minute;
    const index = Math.floor((started - left) / (30 * minute));
    if (index >= 0 && index < periods && ended >= started && ended < left + (index + 1) * 30 * minute) slots.add(index);
    if (prior !== undefined) gaps.push((ended - prior) / minute);
    prior = ended;
  }
  gaps.sort((a, b) => a - b);
  return {slots: slots.size, expected: periods, coverage: slots.size / periods,
    p95: gaps[Math.ceil(gaps.length * 0.95) - 1] ?? 0, max: gaps.at(-1) ?? 0};
}

function simulate(days, seed, policy, {correlated = false, expired = false} = {}) {
  let x = seed >>> 0;
  const random = () => {
    x = (Math.imul(1664525, x) + 1013904223) >>> 0;
    return x / 2 ** 32;
  };
  const periods = days * 48;
  const cycles = [];
  let attempts = [];
  let latest = {started: nominal - 121 * minute, ended: nominal - 120 * minute};
  const record = cycle => {latest = cycle; cycles.push(cycle);};
  for (let i = 0; i < periods; i++) {
    const slot = nominal + i * 30 * minute;
    const native = random() < 0.63;
    const lostEarlyTick = random() < 0.05;
    const lostBackupTick = random() < 0.01;
    const jitter = Math.floor(random() * 55_000);
    const outage = correlated && i % 96 < 11; // Repeating common-mode API/runner failure.
    if (native && !outage) {
      record({started: slot + 30_000, ended: slot + 2 * minute});
      continue;
    }
    if (outage || policy === 'native') continue;
    const scheduledAt = slot + (lostEarlyTick ? 7 : 3) * minute;
    const observedAt = scheduledAt + jitter;
    if (lostEarlyTick && lostBackupTick) continue;
    attempts = attempts.filter(entry => observedAt - entry.at < 1440 * minute);
    const tokenDeadline = expired ? nominal + 30 * 1440 * minute
      : nominal + (120 + 90 * Math.floor(i / (48 * 90))) * 1440 * minute;
    if (policy === 'emergency') {
      if (observedAt - latest.ended < 90 * minute || attempts.length >= 4
          || attempts.filter(entry => observedAt - entry.at < 360 * minute).length >= 2
          || attempts.some(entry => observedAt - entry.at < 60 * minute)) continue;
    } else {
      const outcome = decide({now: observedAt, scheduledAt, state: effective(latest.started, latest.ended),
        runs: [], workflowState: 'active', mode: 'slot_assist', expiresAt: tokenDeadline,
        journal: journalAt(observedAt, {attempts})});
      if (outcome.action !== 'dispatch') continue;
      assert.equal(outcome.slot, slot);
      assert.ok(!attempts.some(entry => entry.slot === slot));
    }
    attempts.push({slot, at: observedAt});
    record({started: observedAt + minute, ended: observedAt + 6 * minute});
  }
  return score(periods, cycles);
}

test('seeded accelerated slot, fallback, correlated failure and expiry scenarios', () => {
  const seed = 0x0cafe008;
  for (const days of [1, 7, 30, 365, 1095]) {
    const slotAssist = simulate(days, seed, 'slots');
    const native = simulate(days, seed, 'native');
    const emergency = simulate(days, seed, 'emergency');
    assert.ok(slotAssist.coverage >= 0.95 && slotAssist.p95 <= 60 && slotAssist.max <= 180);
    assert.ok(emergency.coverage < 0.95 && native.coverage < 0.95);
    console.log(JSON.stringify({kind: 'slot-simulation', seed, days, slotAssist, emergency, native}));
  }
  const correlated = simulate(7, seed, 'slots', {correlated: true});
  const expired = simulate(365, seed, 'slots', {expired: true});
  assert.ok(correlated.coverage < 0.95 && expired.coverage < 0.95);
  console.log(JSON.stringify({kind: 'slot-sensitivity', seed, correlated, expired}));
});

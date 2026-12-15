// An isolated scheduler candidate. The public handler never exposes the Durable Object.
import {activeStates, decide, minute, modeName, newJournal, tick, validRun, watchdogCron, workflowId} from './policy.mjs';
import {deliver} from './outbox.mjs';
import {appTokens} from './app_auth.mjs';

const ROOT = 'https://api.github.com/repos/LGblissed/casares-news-revival';
const FLOW = `/actions/workflows/${workflowId}`;
const MAX_PAGES = 2;
const MAX_STATE = 1024 * 1024;
const positiveId = value => Number.isSafeInteger(value) && value > 0;
const activeMode = env => env.MODE === modeName && env.SLOT_ASSIST_BUDGET_APPROVED === 'true'
  && (Boolean(env.APP_CLIENT_ID) || env.ALLOW_LEGACY_TOKEN === 'true');
const shadowMode = env => env.MODE === 'shadow';
const healthEnabled = env => env.HEALTH_ENDPOINT === 'on';
const unhealthy = new Set(['api_unavailable', 'credential_expiring', 'credential_rejected', 'workflow_not_active',
  'heartbeat_unknown', 'runs_unknown', 'queue_stale', 'rate_limited', 'journal_missing', 'journal_unknown']);

class ReadError extends Error {
  constructor(reason, retryAt) {
    super(reason);
    this.reason = reason;
    this.retryAt = retryAt;
  }
}

export function retryAt(headers, now) {
  const hold = Number.MAX_SAFE_INTEGER;
  const wait = headers.get('retry-after')?.trim();
  const reset = headers.get('x-ratelimit-reset')?.trim();
  const utc = /^[A-Za-z]{3}, \d{2} [A-Za-z]{3} \d{4} \d{2}:\d{2}:\d{2} GMT$/;
  let until = now + 15 * minute;
  if (wait !== undefined) {
    const seconds = /^\d+$/.test(wait);
    const advised = seconds ? now + Number(wait) * 1000 : utc.test(wait) ? Date.parse(wait) : NaN;
    // An explicit but unreadable ceiling is not evidence that retrying after 15 minutes is safe.
    if (!Number.isSafeInteger(advised) || (!seconds && new Date(advised).toUTCString() !== wait)) return hold;
    until = Math.max(until, advised);
  }
  if (headers.get('x-ratelimit-remaining') === '0') {
    const advised = /^\d+$/.test(reset ?? '') ? Number(reset) * 1000 : NaN;
    if (!Number.isSafeInteger(advised)) return hold;
    until = Math.max(until, advised);
  }
  return until;
}

function api(env, budget, tokens) {
  let rateLimit;
  let strikes = 0, refreshedFor;
  const boundedFetch = (url, options) => {
    budget.throwIfAborted();
    if (strikes >= 44) throw new ReadError('api_unavailable');
    strikes++;
    return fetch(url, options);
  };
  return async function request(path, {body, missing = false} = {}, retryRead = true) {
    if (rateLimit !== undefined) throw new ReadError('rate_limited', rateLimit);
    budget.throwIfAborted();
    let token;
    try {
      token = tokens ? await tokens.get(budget, boundedFetch) : env.GITHUB_TOKEN;
      if (typeof token !== 'string' || !token) throw Error('missing token');
    } catch (error) {
      if (error.status === 429 || error.headers?.has('retry-after') || error.headers?.get('x-ratelimit-remaining') === '0') {
        rateLimit = Math.max(rateLimit ?? 0, retryAt(error.headers, Date.now()));
        throw new ReadError('rate_limited', rateLimit);
      }
      throw new ReadError(error.status >= 500 ? 'api_unavailable' : 'credential_rejected');
    }
    const response = await boundedFetch(ROOT + path, {
      method: body === undefined ? 'GET' : 'POST', redirect: 'error',
      signal: AbortSignal.any([budget, AbortSignal.timeout(3_500)]),
      headers: {
        Authorization: `Bearer ${token}`, Accept: 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2026-03-10', 'User-Agent': 'Casares-reliability-watchdog',
        'Content-Type': 'application/json', 'Cache-Control': 'no-cache',
      },
      ...(body === undefined ? {} : {body: JSON.stringify(body)}),
    });
    const {status, headers} = response;
    if (!response.ok) {
      if (status === 429 || headers.has('retry-after') || headers.get('x-ratelimit-remaining') === '0') {
        rateLimit = Math.max(rateLimit ?? 0, retryAt(headers, Date.now()));
        await response.body?.cancel().catch(() => {});
        throw new ReadError('rate_limited', rateLimit);
      }
      await response.body?.cancel().catch(() => {});
      if (status === 404 && missing) return {value: null, headers};
      if (status === 401 && tokens) {
        tokens.invalidate(token);
        if (body === undefined && retryRead && (refreshedFor === undefined || refreshedFor === token)) {
          refreshedFor = token;
          return request(path, {missing}, false);
        }
      }
      throw new ReadError(status === 401 || status === 403 ? 'credential_rejected' : 'api_unavailable');
    }
    return {value: status === 204 ? null : await response.json(), headers};
  };
}

async function list(request, query) {
  const byId = new Map();
  let total;
  for (let page = 1; page <= MAX_PAGES; page++) {
    const params = new URLSearchParams({branch: 'main', per_page: '100', ...query, page: String(page)});
    const {value, headers} = await request(`${FLOW}/runs?${params}`);
    if (!Number.isSafeInteger(value?.total_count) || value.total_count < 0 || value.total_count > MAX_PAGES * 100
        || (total !== undefined && total !== value.total_count) || !Array.isArray(value.workflow_runs)
        || value.workflow_runs.length > 100) throw new ReadError('runs_unknown');
    total = value.total_count;
    for (const run of value.workflow_runs) {
      if (!validRun(run) || byId.has(run.id)) throw new ReadError('runs_unknown');
      byId.set(run.id, run);
    }
    // Follow the presence of a next page while building its URL ourselves. No arbitrary Link dereference.
    if (!/;\s*rel="next"/i.test(headers.get('link') ?? '')) {
      if (byId.size !== total) throw new ReadError('runs_unknown');
      return [...byId.values()];
    }
    if (byId.size >= total || value.workflow_runs.length !== 100) throw new ReadError('runs_unknown');
  }
  throw new ReadError('runs_unknown');
}

async function parallel(tasks) {
  const results = await Promise.allSettled(tasks);
  const errors = results.filter(result => result.status === 'rejected').map(result => result.reason);
  const rateErrors = errors.filter(error => error?.reason === 'rate_limited');
  if (rateErrors.length) {
    throw new ReadError('rate_limited', Math.max(...rateErrors.map(error => error.retryAt)));
  }
  if (errors.length) throw errors[0];
  return results.map(result => result.value);
}

function decodeState(raw) {
  if (raw?.encoding !== 'base64' || !Number.isSafeInteger(raw.size) || raw.size < 1
      || raw.size > MAX_STATE || typeof raw.content !== 'string' || raw.content.length > MAX_STATE * 2) {
    throw new ReadError('api_unavailable');
  }
  const decoded = atob(raw.content.replace(/\s/g, ''));
  const bytes = new Uint8Array(decoded.length);
  for (let index = 0; index < bytes.length; index++) bytes[index] = decoded.charCodeAt(index);
  if (bytes.byteLength !== raw.size) throw new ReadError('api_unavailable');
  return JSON.parse(new TextDecoder('utf-8', {fatal: true}).decode(bytes));
}

export async function readInventory(request, pending, now, {legacyShadow = false} = {}) {
  // No more than four open HTTP requests in either batch. Two pages per query, under one tick deadline.
  const since = new Date(now - 24 * 60 * minute).toISOString();
  const [flow, raw, recent, firstActive] = await parallel([
    request(FLOW), request('/contents/health.json?ref=casares-state', {missing: legacyShadow}),
    list(request, {created: `>=${since}`}), list(request, {status: activeStates[0]}),
  ]);
  const active = await parallel(activeStates.slice(1).map(status => list(request, {status})));
  if (flow.value?.id !== workflowId || flow.value?.path !== '.github/workflows/pages.yml') throw new ReadError('api_unavailable');
  const projection = legacyShadow && raw.value === null
    ? await request('/contents/state.json?ref=casares-state') : raw;
  const state = decodeState(projection.value);
  const runs = new Map();
  for (const run of [...recent, ...firstActive, ...active.flat()]) {
    const known = runs.get(run.id);
    if (known && (run.created_at !== known.created_at || run.event !== known.event || run.display_title !== known.display_title)) {
      throw new ReadError('runs_unknown');
    }
    if (!known || run.status !== 'completed') runs.set(run.id, run);
  }
  // A trusted 200 receipt supplies a direct lookup outside the ordinary 24h inventory.
  if (positiveId(pending?.runId) && !runs.has(pending.runId)) {
    const {value: run} = await request(`/actions/runs/${pending.runId}`, {missing: true});
    if (run !== null) {
      if (!validRun(run) || run.id !== pending.runId) throw new ReadError('runs_unknown');
      runs.set(run.id, run);
    }
  }
  return {state, runs: [...runs.values()], workflowState: flow.value.state};
}

export class Watchdog {
  constructor(ctx, env) {
    this.ctx = ctx;
    this.env = env;
    this.tokens = env.APP_CLIENT_ID ? appTokens(env) : null;
  }

  async fetch(request) {
    const path = new URL(request.url).pathname;
    if (request.method === 'GET' && path === '/healthz' && healthEnabled(this.env)) {
      const health = await this.ctx.storage.get('health');
      return Response.json(health ?? {healthy: false}, {headers: {'Cache-Control': 'public, max-age=30'}});
    }
    if (request.method !== 'POST' || !['/tick', '/provision'].includes(path)) return new Response('not found', {status: 404});
    return this.ctx.blockConcurrencyWhile(async () => {
      const env = this.env;
      const storage = this.ctx.storage;
      const save = async journal => {
        await storage.put('journal', journal);
        await storage.sync(); // The default DO output gate also blocks a POST until writes survive a reset.
      };
      const now = Date.now();
      const status = async decision => {
        if (healthEnabled(env) && !['invalid_tick_time', 'replayed_tick'].includes(decision.reason)) {
          await storage.put('health', {checkedAt: new Date(now).toISOString(), healthy: !unhealthy.has(decision.reason)});
        }
      };
      try {
        if (path === '/provision') {
          if (env.MODE !== 'provision') return new Response('disabled', {status: 403});
          if (await storage.get('journal') !== undefined) return new Response('already provisioned');
          await save(newJournal(now));
          return new Response('provisioned');
        }
        if (!activeMode(env) && !shadowMode(env)) return Response.json({action: 'hold', reason: 'disabled'});
        const {scheduledAt} = await request.json();
        const gateway = api(env, AbortSignal.timeout(14_000), this.tokens);
        const expiresAt = Date.parse(env.TOKEN_EXPIRES_AT);
        const renewable = Boolean(this.tokens);
        const canary = env.CANARY_PERCENT;
        if (shadowMode(env)) {
          const view = await readInventory(gateway, undefined, now, {legacyShadow: true});
          const decision = decide({...view, now, scheduledAt, mode: modeName, expiresAt, renewable, canary,
            journal: newJournal(now)});
          await status(decision);
          console.log(JSON.stringify({kind: 'watchdog-shadow', scheduledAt, ...decision}));
          return Response.json(decision);
        }
        const result = await tick({
          now, scheduledAt, mode: env.MODE, expiresAt, renewable, canary, slotFence: true,
          read: (pending, at) => readInventory(gateway, pending, at),
          load: () => storage.get('journal'), save,
          post: async (id, slot) => {
            const inputs = {mode: 'live', watchdog_id: id, watchdog_slot: String(slot)};
            const {value} = await gateway(`${FLOW}/dispatches`, {body: {ref: 'main', inputs}});
            return value?.workflow_run_id;
          },
          newId: () => crypto.randomUUID(),
          clock: Date.now,
        });
        await status(result);
        console.log(JSON.stringify({kind: 'watchdog-decision', scheduledAt, ...result}));
        if (result.transition || ['journal_missing', 'journal_unknown'].includes(result.reason)) {
          console.log(JSON.stringify({kind: 'watchdog-incident', reason: result.reason, transition: result.transition}));
        }
        if (result.expiredIntent !== undefined) {
          console.log(JSON.stringify({kind: 'watchdog-slot-expired', slot: result.expiredIntent}));
        }
        if (env.NOTIFICATIONS !== 'bound' || !env.NOTIFICATION_SINK
            || ['journal_missing', 'journal_unknown', 'invalid_tick_time'].includes(result.reason)) {
          return Response.json(result);
        }
        const notice = await deliver({
          now: Date.now(), load: () => storage.get('journal'), save,
          publish: async event => {
            const response = await env.NOTIFICATION_SINK.fetch('https://notification.internal/exception', {
              method: 'POST', redirect: 'error', signal: AbortSignal.timeout(3_000),
              headers: {'Content-Type': 'application/json'}, body: JSON.stringify(event),
            });
            if (!response.ok) {
              await response.body?.cancel().catch(() => {});
              if (response.status === 429 || response.headers.has('retry-after')) {
                throw new ReadError('rate_limited', retryAt(response.headers, Date.now()));
              }
              return undefined;
            }
            return response.json();
          },
        });
        return Response.json({...result, notice});
      } catch {
        // Internal telemetry. Storage failure is the path with no reliable deduplication.
        console.log(JSON.stringify({kind: 'watchdog-incident', reason: 'tick_failed'}));
        return new Response('watchdog tick failed', {status: 503});
      }
    });
  }
}

export default {
  async scheduled(event, env) {
    if (env.MODE !== 'provision' && !activeMode(env) && !shadowMode(env)) return;
    const path = env.MODE === 'provision' ? '/provision' : '/tick';
    if (path === '/tick' && event.cron !== watchdogCron) throw Error('unexpected watchdog cron trigger');
    const response = await env.WATCHDOG.get(env.WATCHDOG.idFromName('casares')).fetch(`https://internal${path}`, {
      method: 'POST', body: JSON.stringify({scheduledAt: event.scheduledTime}),
    });
    if (!response.ok) throw Error('watchdog tick failed');
  },
  fetch(request, env) {
    if (request.method === 'GET' && new URL(request.url).pathname === '/healthz' && healthEnabled(env)) {
      return env.WATCHDOG.get(env.WATCHDOG.idFromName('casares')).fetch('https://internal/healthz');
    }
    return new Response('not found', {status: 404});
  },
};

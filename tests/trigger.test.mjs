import assert from 'node:assert/strict';
import test from 'node:test';
import {tick} from '../scripts/trigger/worker.mjs';

const env = {REPOSITORY: 'LGblissed/casares-news-revival', WORKFLOW: 'pages.yml', GITHUB_TOKEN: 'fixture-token'};
const json = (body, status = 200) => new Response(JSON.stringify(body), {status});

function wire(...responses) {
  const calls = [];
  const request = async (url, init = {}) => {
    calls.push({url, ...init});
    const next = responses.shift();
    if (next instanceof Error) throw next;
    return next;
  };
  return {calls, request};
}

test('dispatches a live run on main when no run is active', async () => {
  const {calls, request} = wire(json({workflow_runs: [{id: 1, status: 'completed'}]}), new Response(null, {status: 204}));
  assert.deepEqual(await tick(env, request), {action: 'dispatched'});
  assert.equal(calls[1].url, 'https://api.github.com/repos/LGblissed/casares-news-revival/actions/workflows/pages.yml/dispatches');
  assert.equal(calls[1].method, 'POST');
  assert.deepEqual(JSON.parse(calls[1].body), {ref: 'main', inputs: {mode: 'live'}});
  assert.equal(calls[1].headers.Authorization, 'Bearer fixture-token');
});

test('accepts the newer 200 dispatch response with a run id', async () => {
  const {request} = wire(json({workflow_runs: []}), json({workflow_run_id: 9}));
  assert.deepEqual(await tick(env, request), {action: 'dispatched'});
});

test('skips while a run is queued or in progress', async () => {
  for (const status of ['queued', 'in_progress']) {
    const {calls, request} = wire(json({workflow_runs: [{id: 7, status}]}));
    assert.deepEqual(await tick(env, request), {action: 'skipped', reason: 'run-active', run: 7});
    assert.equal(calls.length, 1);
  }
});

test('still dispatches when the run listing fails', async () => {
  for (const listing of [new Error('network'), json({message: 'boom'}, 500)]) {
    const {calls, request} = wire(listing, new Response(null, {status: 204}));
    assert.deepEqual(await tick(env, request), {action: 'dispatched'});
    assert.equal(calls.length, 2);
  }
});

test('fails loudly on a rejected dispatch, such as an expired token', async () => {
  const {request} = wire(json({workflow_runs: []}), json({message: 'Bad credentials'}, 401));
  await assert.rejects(tick(env, request), /dispatch failed: HTTP 401.*Bad credentials/);
});

test('refuses to run without its configuration', async () => {
  await assert.rejects(tick({...env, GITHUB_TOKEN: ''}, async () => {}), /GITHUB_TOKEN/);
  await assert.rejects(tick({...env, REPOSITORY: 'not a repo'}, async () => {}), /REPOSITORY/);
});

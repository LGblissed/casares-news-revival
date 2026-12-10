import assert from 'node:assert/strict';
import {test} from 'node:test';
import {appJwt, appTokens} from '../scripts/watchdog/app_auth.mjs';
import {decide, minute, newJournal} from '../scripts/watchdog/policy.mjs';

const now = Date.parse('2026-12-10T12:16:00Z');
const env = {MODE: 'slot_assist', APP_INSTALLATION_ID: '51', APP_REPOSITORY_ID: '61',
  APP_CLIENT_ID: 'fixture', APP_PRIVATE_KEY: 'fixture-only'};
const permissions = {actions: 'write', contents: 'read', metadata: 'read'};
const repositories = [{id: 61, full_name: 'LGblissed/casares-news-revival'}];

test('renews a scoped token before expiry and coalesces concurrent issuance', async () => {
  let clock = now, calls = 0;
  const auth = appTokens(env, {
    clock: () => clock, sign: async () => 'fixture.jwt.signature',
    fetcher: async (url, options) => {
      assert.equal(url, 'https://api.github.com/app/installations/51/access_tokens');
      assert.equal(options.redirect, 'error');
      assert.deepEqual(JSON.parse(options.body), {repository_ids: [61], permissions: {actions: 'write', contents: 'read'}});
      return Response.json({token: `fixture_only_for_auth_tests_${++calls}`,
        expires_at: new Date(clock + 60 * minute).toISOString(), permissions, repositories}, {status: 201});
    },
  });
  const issued = await Promise.all([auth.get(), auth.get(), auth.get()]);
  assert.equal(new Set(issued).size, 1);
  assert.equal(calls, 1);
  clock += 59 * minute;
  const second = await auth.get();
  assert.notEqual(second, issued[0]);
  auth.invalidate(second);
  await auth.get();
  assert.equal(calls, 3);
});

test('shadow narrows privilege and rejects credentials over-scoped by the server', async () => {
  for (const [scope, grant, error] of [
    [[...repositories, {id: 62}], {...permissions, actions: 'read'}, /repository differs/],
    [repositories, permissions, /scope failed/],
    [repositories, {...permissions, actions: 'read', pages: 'write'}, /scope failed/],
  ]) {
    const auth = appTokens({...env, MODE: 'shadow'}, {clock: () => now, sign: async () => 'fixture',
      fetcher: async (_, options) => {
        assert.equal(JSON.parse(options.body).permissions.actions, 'read');
        return Response.json({token: 'fixture_only_for_auth_tests',
          expires_at: new Date(now + 60 * minute).toISOString(), permissions: grant, repositories: scope}, {status: 201});
      }});
    await assert.rejects(auth.get(), error);
  }
});

test('WebCrypto signs verifiable time-limited JWT using an ephemeral offline key', async () => {
  const algorithm = {name: 'RSASSA-PKCS1-v1_5', modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: 'SHA-256'};
  const pair = await crypto.subtle.generateKey(algorithm, true, ['sign', 'verify']);
  const bytes = await crypto.subtle.exportKey('pkcs8', pair.privateKey);
  const pem = `-----BEGIN PRIVATE KEY-----\n${Buffer.from(bytes).toString('base64')}\n-----END PRIVATE KEY-----`;
  const seconds = Math.floor(now / 1000);
  const jwt = await appJwt(pem, 'fixture', seconds);
  const [header, claims, signature] = jwt.split('.');
  assert.deepEqual(JSON.parse(Buffer.from(header, 'base64url')), {alg: 'RS256', typ: 'JWT'});
  assert.deepEqual(JSON.parse(Buffer.from(claims, 'base64url')), {iat: seconds - 60, exp: seconds + 300, iss: 'fixture'});
  assert.equal(await crypto.subtle.verify(algorithm, pair.publicKey,
    Buffer.from(signature, 'base64url'), Buffer.from(`${header}.${claims}`)), true);
});

test('canary selects exactly one of four slots at 25% across tick repeats', () => {
  const iso = time => new Date(time).toISOString();
  const state = {lastEffectiveCycle: {version: 1, verification: 'exact-bundle', commit: 'a'.repeat(40),
    digest: 'b'.repeat(64), manifestSha256: 'c'.repeat(64), run: '4', attempt: '1',
    startedAt: iso(now - 60 * minute), preparedAt: iso(now - 59 * minute), at: iso(now - 58 * minute),
    collectionOutcome: 'valid', acquisition: 'healthy'}};
  const selected = [];
  for (let i = 0; i < 4; i++) {
    const start = now + i * 30 * minute;
    const decisions = [start, start + 4 * minute].map(t => decide({now: t, scheduledAt: t, state, runs: [],
      journal: newJournal(t), mode: 'slot_assist', workflowState: 'active', renewable: true, canary: '25'}));
    assert.equal(decisions[0].action, decisions[1].action);
    if (decisions[0].action === 'dispatch') selected.push(i);
  }
  assert.equal(selected.length, 1);
});

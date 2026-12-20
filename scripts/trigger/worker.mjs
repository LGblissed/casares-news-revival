// Starts the Casares News pipeline at :13 and :43 UTC, because GitHub's own
// schedule starts only a few of its 48 daily runs. Collection, state and the
// Pages deploy stay in GitHub Actions. GitHub's schedule remains as a backup:
// production.py claims one slot per half hour, so a duplicate start is skipped.
const API = 'https://api.github.com';
const ACTIVE = new Set(['queued', 'in_progress', 'waiting', 'pending', 'requested']);

export async function tick(env, request = fetch) {
  const repo = env.REPOSITORY;
  const workflow = env.WORKFLOW || 'pages.yml';
  if (!/^[\w.-]+\/[\w.-]+$/.test(repo || '')) throw new Error('REPOSITORY must be owner/name');
  if (!env.GITHUB_TOKEN) throw new Error('GITHUB_TOKEN secret is missing');
  const headers = {
    Accept: 'application/vnd.github+json',
    Authorization: `Bearer ${env.GITHUB_TOKEN}`,
    'User-Agent': 'casares-news-trigger',
    'X-GitHub-Api-Version': '2022-11-28',
  };
  const base = `${API}/repos/${repo}/actions/workflows/${workflow}`;

  // Skip when a run is already queued or running. If the check itself fails,
  // dispatch anyway: the pipeline's slot claim prevents double collection.
  try {
    const listed = await request(`${base}/runs?branch=main&per_page=5`, {headers});
    if (listed.ok) {
      const {workflow_runs: runs = []} = await listed.json();
      const busy = runs.find(run => ACTIVE.has(run.status));
      if (busy) return {action: 'skipped', reason: 'run-active', run: busy.id};
    }
  } catch {}

  const response = await request(`${base}/dispatches`, {
    method: 'POST',
    headers: {...headers, 'Content-Type': 'application/json'},
    body: JSON.stringify({ref: 'main', inputs: {mode: 'live'}}),
  });
  if (response.status !== 204 && response.status !== 200) {
    const detail = (await response.text()).slice(0, 300);
    // A thrown error marks the Cron Event as failed in the Cloudflare dashboard.
    throw new Error(`dispatch failed: HTTP ${response.status} ${detail}`);
  }
  return {action: 'dispatched'};
}

export default {
  async scheduled(event, env) {
    const result = await tick(env);
    console.log(JSON.stringify({kind: 'casares-trigger', scheduledTime: event.scheduledTime, ...result}));
  },
  async fetch() {
    return new Response('Not found', {status: 404});
  },
};

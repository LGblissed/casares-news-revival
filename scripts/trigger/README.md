# Casares News trigger

GitHub starts only a few of the 48 daily runs scheduled in `pages.yml`. This Cloudflare Worker starts the same workflow at :13 and :43 UTC through GitHub's API (`workflow_dispatch`, `mode: live`). Nothing else moves: collection, the `casares-state` branch and the Pages deploy stay in GitHub Actions.

- GitHub's own schedule stays as a backup. `production.py` claims one half-hour slot per run, so a second start in the same slot is skipped without collecting.
- The Worker skips a tick while a run is queued or in progress.
- Runs started this way are not affected by GitHub's 60-day rule for scheduled workflows in inactive public repositories.
- Cost: one Cron Trigger (the Workers Free plan allows 5 per account) and two requests per tick.

## Setup (once, about 10 minutes)

### 1. GitHub token

GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token.

- Resource owner: `LGblissed`
- Repository access: **Only select repositories** → `casares-news-revival`
- Repository permissions: **Actions → Read and write**. Metadata (read) is added automatically. Nothing else.
- Expiration: "No expiration" is allowed for a personal repository. If you choose a date, set a reminder: when it expires, the ticks fail and only GitHub's schedule remains.

Copy the token. It goes only into Cloudflare, never into the repository or a chat.

### 2. Deploy the Worker

Needs Node.js and a free Cloudflare account. From a checkout of this repository:

```sh
cd scripts/trigger
npx wrangler login
npx wrangler deploy
npx wrangler secret put GITHUB_TOKEN
```

Paste the token when `secret put` asks for it. Ticks that run before the secret is set fail harmlessly.

### 3. Check it works

- Cloudflare dashboard → Workers & Pages → `casares-news-trigger` → Settings → Triggers → **Cron Events**: one entry per tick, green when the dispatch succeeded.
- `npx wrangler tail` shows each tick live: `dispatched` or `skipped`.
- GitHub → Actions: runs named **Casares News (live)** about every 30 minutes.

A red Cron Event with `HTTP 401` means the token expired or was revoked: create a new one and run `npx wrangler secret put GITHUB_TOKEN` again.

## Stop or remove

`npx wrangler delete` removes the Worker. Pages keeps running on GitHub's schedule alone.

## Relation to `scripts/watchdog/`

`scripts/watchdog/` is an earlier, much larger design for the same job. It was never activated (`MODE = "off"`). This Worker replaces it.

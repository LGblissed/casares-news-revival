# Changelog

## 2026-12-20 · On-time starts

- Added a Cloudflare Worker (`scripts/trigger/`) that starts the workflow at :13 and :43 UTC through `workflow_dispatch`, because GitHub starts only a few scheduled runs a day. GitHub's schedule remains as a backup; slot claims prevent double collection.

## 2026-12-20 · Transient publisher refusals

- Some publishers answer certain GitHub runners with HTTP 415, a challenge page or a rate limit, and answer others normally. A refusal now costs one run instead of days.
- An HTML page in place of a feed is a temporary refusal, not an unreadable feed. An HTML page or error in place of robots.txt keeps the last valid rules (RFC 9309) and the crawl delay learned from them.
- Open-ended publisher holds (lost response, unreadable Retry-After, unknown policy) expire after six hours. Valid Retry-After values are still honoured in full.
- Source incidents require two dark days or eight consecutive failures; an unreadable response, which signals a layout change, still alerts after three.

## 2026-12-04 · Servicios

- Removed the dedicated weather card from Servicios. Local reporting on weather events follows the existing editorial criteria.

## Autonomous production

- Separated verified code deployments, periodic collection and publication of changed editions. Replaced the temporary cache with a durable state branch and transition-based alerts.
- Moved operational details to GitHub Actions and retained source links and editorial warnings.
- Kept the browser and semantic checks while using the Chrome already installed on the pinned Ubuntu image.

## 0.9.0-preview.1 · 2026-12-03

- Applied the chosen Pure / Minimal visual direction, six-section navigation and final authorship.
- Added a date-aware cultural and community agenda, institutional notices, and links for citizen services.
- Strengthened canonical identity, date checks and source failure isolation. Added per-source cadence, backoff and workflow health summaries.
- Kept five RDF formats and explicit metadata provenance. Added portable Windows startup.
- Scoped the Chromium selectors for the news filters, agenda and downloads. Organized project documentation and kept the Windows shortcut at the root of the portable demo.

## 2021 archive

Andrés Milla created the original React news reader and semantic Django API. The original repositories preserve their history and license.

# Casares News

Casares News is an independent Spanish-language index of local reporting, cultural and community events, and official service links for Carlos Casares, Buenos Aires. Browse Últimas, Ciudad, Cultura, Deportes, Agenda and Servicios. Search headlines, filter publications and follow links to their original publishers.

[GitHub Pages preview](https://lgblissed.github.io/casares-news-revival/) · The preview serves a dated demonstration edition.

Andrés Milla created the original project around 2021, bringing local headlines together in a React interface backed by a Django RDF API. Andrés and Lautaro Grondona, two friends from Carlos Casares, modernized it collaboratively in 2026. The revival carries the original semantic work, credits and GPLv2 license forward. [Andrés Milla](https://github.com/Pastorsin) · [Lautaro Grondona](https://github.com/LGblissed)

[Original frontend](https://github.com/Pastorsin/casares-news) · [Original Django API](https://github.com/Pastorsin/casares-news-api) · [Original deployment](https://pastorsin.github.io/casares-news/)

## Run locally

Use Python 3.12 or newer. The collector and reader need no packages from pip or npm. On Windows extract the demo and double-click **Abrir Casares News.cmd**. From a source checkout, the shortcut is in `scripts/`. See the [Spanish quick start](docs/START_HERE.md).

```sh
python scripts/launch.py
```

The launcher prints the local URL, opens the browser and serves the edition until you press Ctrl+C. The preview includes 17 attributed publication links and four dated activities. The page labels the dated edition as a fallback. In a second terminal, run the following command to probe the candidate live sources.

```sh
python edition.py refresh
```

Keep the local server running while refreshing. The reader checks for a new edition every five minutes while visible, when its tab becomes visible, and when the browser reports that it is back online. When the article set changes, **Ver nueva edición** lets readers switch without losing their place during a refresh. Reload the page for an immediate check. `build` reuses valid saved state if available. To build the original fallback independently, pass `--state .cache/demo-only.json --out dist` and use that state path for builds only.

## How it works

1. A scheduled Python task checks the configured publishers' robots policies and retrieves their RSS, Atom or typed calendar metadata over HTTPS. Sources run independently with bounded concurrency, timed backoff, request and size limits, and one retry for selected temporary failures. Public live runs use source entries with verified acquisition and recorded reuse evidence.
2. The canonical article link identifies a publication. The collector strips known tracking parameters, preserves meaningful parameters, normalizes dates, and stores up to 60 publications per source. HTTP validators avoid downloading unchanged feeds when publishers support them. Missing or invalid feeds retain the previous articles and their last successful check.
3. The collector atomically writes a public `news.json`. The browser loads this snapshot from the same origin and filters locally. Article publication dates and event start/end dates remain distinct. Date-only inputs retain day precision. Dates with offsets are normalized to UTC and displayed in Buenos Aires time. Services link to official pages for current conditions.
4. The export panel turns the current filter results into the same RDF graph in JSON-LD, RDF/XML, Turtle, N-Triples, and Notation3. Article nodes carry the headline, date, original URL and publisher. Casares News index records link each article to its stable identifier, category and metadata source.

Python handles HTTP, XML, dates, concurrency, and filesystem operations through its standard library. HTML, CSS, and browser JavaScript handle presentation and filtering. A bounded snapshot removes the need for an application server, database hosting, and per-reader API or RDF queries. The runtime has zero third-party packages or external fonts. See the [release report](docs/FINAL-RELEASE-REPORT.md) for measurements and the original comparison.

## Verify

On Windows, open PowerShell in this directory and run the readiness checks with Python 3.12+ and Node.js 24 installed.

```powershell
python scripts/readiness.py
```

Read `.preview/readiness/<run>/report.json` for each gate's outcome and execution status. The command exercises real publisher endpoints when connected, installs verification tools, runs Chromium checks, audits test dependencies and packages the fallback demo. Use `--offline` to omit network checks, `--skip-install` to use installed dependencies, or `--browser-channel chrome` or `msedge` to use an installed browser. Open the browser captures and check the keyboard and screen reader paths when reviewing visual changes.

```sh
python -m unittest discover -s tests -v
python edition.py build
node tests/site.test.mjs
```

CI also parses all five exports with RDFLib and compares them with an independently constructed graph. Its dependency is confined to verification.

```sh
python -m pip install -r tests/requirements.txt
python tests/rdf_roundtrip.py
```

Browser verification requires Node.js 24, Playwright, and its Chromium build.

```sh
npm install --ignore-scripts --omit=optional
node node_modules/playwright/cli.js install chromium
node tests/browser.mjs
```

On Linux CI, install Chromium with `--with-deps`. The browser suite serves the site beneath `/demo/` to exercise relative URLs as they work on GitHub Project Pages. Offline CI uses the fallback edition and serves all fixtures on localhost.

### Screenshots

The browser suite captures the desktop front page, light and dark mobile layouts, and the 2021 loading state reconstructed from the original frontend. The 2021 fixture preserves the historical layout and colors and uses a fallback font when Tangerine is unavailable. CI uploads images, accessibility findings and lab measurements as `browser-evidence`.

The [historical fixture](tests/fixtures/historical.html) also opens independently. See the [Actions results](https://github.com/LGblissed/casares-news-revival/actions) for screenshots and browser assertions.

## Deploy

Run `python scripts/package_release.py` and serve `.preview/release/public/` from any static host. It includes `news.json`, the GPLv2 license and `source.zip` with the corresponding source. A fallback deployment keeps its dated edition until a refresh is run and its output is deployed.

For GitHub Pages on an authorized repository:

1. Choose **GitHub Actions** under **Settings → Pages**. Keep the original repositories as the historical upstreams.
2. Run **Verify Casares News** and inspect the browser and demo artifacts. Run **Refresh Casares News** with **check** to probe publisher feeds without deploying.
3. Dispatch **demo** for a labeled fallback deployment after reviewing the linked metadata and source terms. The Pages artifact includes the same source ZIP as the demo package.
4. After verifying endpoints and reuse terms, mark each approved entry `ACTIVE` and add its `reuseEvidence`. Then set `CASARES_LIVE=true`. This enables manual **live** deployments and a 30-minute scheduler on the default branch. Per-source cadence may be slower. A live run with zero working feeds leaves the deployed edition available. The Actions cache retains per-source snapshots and validators. Cache eviction can remove the collection history from the next successful build. Workflow failure alerts depend on the repository's GitHub notification settings.

Refresh jobs run serially. Deployment jobs use the dedicated Pages environment and its scoped permissions. No secrets are needed. For a different host, run `python edition.py refresh` under an equivalent scheduler and publish a successful build. [GitHub Pages workflow documentation](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages)

To resume the existing preview release, use `scripts/Continue-Preview.ps1` from the source checkout in PowerShell. It verifies the target branch and history, then publishes the correction and repository reorganization as separate commits, runs CI, and deploys and verifies the demo before finalizing the prerelease. [Contributing](docs/CONTRIBUTING.md)

## Source policy and known limits

- Publisher pages and publication dates underpin the fallback. Technical acquisition and reuse statuses are documented per source and kept separate from linked content. The preview has no verified active automated publisher. [Source registry](docs/SOURCE-REGISTRY.md)
- The site displays link metadata and does not republish bodies, publisher images, video, or advertising. Public feed access and robots directives govern technical availability. Headline reuse remains subject to each publisher's terms.
- Stable identity is scoped to a normalized publication URL. If a publisher changes a permalink, the new URL may appear as a separate item. Parallel coverage at different outlets remains available as separate publications.
- Push subscriptions, Telegram, the old API routes, and historical article IDs are outside the revival runtime. The original code contains those contracts and stays available upstream. RDF file exports remain available under **Datos**.
- Live publisher ingestion awaits technical verification and reuse clearance. The deployment and candidate checks are tracked in [GitHub Actions](https://github.com/LGblissed/casares-news-revival/actions).

## License and attribution

The revival code carries the [GNU GPL version 2](LICENSE), matching the license in Andrés's UI archive. The favicon and reconstructed historical CSS come from the original frontend. Publisher headlines and linked reporting remain attributed to the publishers and outside the software license. The cover is the generated rural illustration selected in the Theme Lab. [Final release report and illustration provenance](docs/FINAL-RELEASE-REPORT.md)

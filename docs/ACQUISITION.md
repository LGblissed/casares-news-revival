# Casares News acquisition engine

Audit window: **November 28 through December 4, 2026**, inclusive, in Carlos Casares. This package contains the existing static portal, the Python collector and its independent control sample. Python 3.12 or later and Node are sufficient for the engine and snapshot validator. The browser CI also installs the verification dependencies in `package.json`.

## Execution and contracts

1. **Choose a verified revision.** The production workflow keeps `17,47 * * * *` UTC. The scheduled trigger runs when `CASARES_LIVE=true`. The prepare job resolves the latest successful CI for a push to `main`. A code deployment can publish a changed revision from durable data. A scheduled or manual LIVE deployment can also collect. CHECK reads candidates independently and never publishes. [Pages workflow](../.github/workflows/pages.yml) · [CI](../.github/workflows/ci.yml)
2. **Observe source cadence.** CasaresHoy, Casares Online and Ruta5 are due every 30 minutes, El Toro and Multimedios every 60, and the municipality every 180. These minimum separations are measured from the last attempt, so a delayed or slightly early scheduler tick may lengthen the gap. Four workers isolate source failures. A robots check is refreshed every six hours. The client accepts same-origin HTTPS redirects, limits responses, uses six-second I/O timeouts and retries selected transient failures once. `Retry-After` and exponential backoff reduce load during outages. [Source register](SOURCE-REGISTRY.md) · [Configuration](../data/sources.json)
3. **Extract only publication metadata.** RSS 2.0 and Atom provide the title, publisher URL, publication date, categories and a lead. The lead stays in memory for locality. Raw XML with DOCTYPE or entity declarations is rejected. Ruta5 discovers cards in the dedicated local section and checks up to twelve unseen detail URLs. The path must be a same-origin `/nota/<id>/<slug>/` and current robots rules must allow it. A numeric article ID avoids a repeat lookup when the listing presents the same post under multiple links. The detail supplies the original H1 and published metadata or the full local dateline. A relative date on the list never becomes a date in the index. Detail failures keep a usable partial result and withhold validators so the next due collection can retry. [Collector](../edition.py)
4. **Select and normalize.** Firm locality cues include the district, its localities and named institutions such as ACCUDI and CEC 801. For a mixed feed the collector tries title and original tags, a verified source-specific local section or category, and then the bounded RSS lead. Opinion, sponsored labels and horoscopes are outside the factual index. Clearly broad categories need separate local evidence. Topic mapping prefers original tags and falls back to deterministic headline cues when the feed lacks a useful category. Near-identical URLs within one publisher collapse after removing tracking parameters and normalizing encoding and slash conventions. The SHA-256 ID comes from the canonical URL. Similar headlines and different publisher URLs remain separate records. Dates are validated and compared in the Buenos Aires time zone. An explicit date without a clock keeps day precision. [Selection and integrity](../edition.py)
5. **Keep history out of current announcements.** Acquired press metadata stays eligible in the public index for 28 local days and official records for 14. Generic municipal titles without a subject are excluded. A qualifying official headline keeps its actual title. Seed links remain separately curated, and older municipal seed notices stay outside the production index. The most recent valid records and validators remain in the rolling checkpoint. The production engine can recover articles with acquisition provenance from the last valid public snapshot if the checkpoint is absent. [Persistence and filtering](../scripts/production.py)
6. **Publish atomically.** Production validates candidate data with the same JavaScript schema the browser uses. It writes a bounded checkpoint to `casares-state` with HTTP validators, first observation timestamps and incident counters. Actions serializes production work. A digest of public data controls publication, so HTTP success timestamps, retry counters and first-observation metrics do not cause a Pages deployment. A changed verified code revision can deploy even when articles are unchanged. The Pages verification step checks the public revision and digest after delivery. [Persistence and publication](../scripts/production.py) · [Browser validator](../site/assets/model.mjs)

## Independent sample and results

The comparison set uses original publisher URLs and datelines located independently of the collector. It contains 15 local publications and four explicit controls. It is a **bounded sample**, since publisher pages, search coverage and archive access vary. The sample's descriptions and control tags are audit annotations used to construct test inputs. They are not captured RSS bodies or production content. [Reference data](../tests/fixtures/acquisition-sample.json)

| Source | Sample local | Controls | Replayed acquired | Wrong controls in replay | Direct probe from this environment |
| --- | ---: | ---: | ---: | ---: | --- |
| CasaresHoy | 5 | 0 | 5 | 0 | Network unavailable |
| Casares Online | 2 | 2 | 2 | 0 | Network unavailable |
| Casares Multimedios | 0 | 1 | 0 | 0 | Network unavailable |
| Portal El Toro | 2 | 0 | 2 | 0 | Network unavailable |
| Noticias Ruta5 | 6 | 0 | 6 | 0 | Network unavailable |
| Municipalidad | 0 | 1 | 0 | 0 | Network unavailable |

The replay passed all comparisons of title, local date and canonical URL and found zero same-source duplicates. Both attributed ACCUDI links from December 3 remained present. The CEC 801 article passed without a literal place name in its headline, and the historical municipal control stayed outside the edition. A same-edition cycle exercised HTTP 304 semantics and did not publish another edition. The transport suite uses real localhost HTTP for retries, failure isolation, persistence and recovery. Ruta5's fallback and partial recovery were exercised with reconstructed markup. [Regression tests](../tests/test_acquisition.py) · [Transport tests](../tests/test_pipeline.py)

The starting audit reported 26 public items, with no acquired press coverage and ten older municipal records. GitHub CHECK previously reached five RSS channels. This workspace's direct probe reached none of the six endpoints because its network proxy denied access. The current Pages data and a scheduled production cycle of this revision could not be verified here. Coverage, actual omission reasons for unreachable feeds, and live publication latency remain **unmeasured**. [Earlier GitHub CHECK](https://github.com/LGblissed/casares-news-revival/actions/runs/47255923426)

## Reproduce and verify

Run these commands from the source directory. The first probe is read-only. The public comparison records direct source attribution, exact titles, dates, links, known article times, omissions, controls and duplicates.

```powershell
python -m unittest discover -s tests -v
python edition.py build --state .cache/demo-only.json
node tests/site.test.mjs
python scripts/audit_acquisition.py --live --out .preview/acquisition-live.json
python scripts/audit_acquisition.py --public --out .preview/acquisition-pages.json
```

Use the administrator's personal PowerShell with `gh` authenticated as LGblissed to run `./scripts/Activate-Production.ps1`. It audits the archive, pushes a regular commit over existing history, requires CI and verifies fresh acquired press links in Pages. The one-time LIVE run confirms an initial collection. After a scheduled run appears, run the script with `-CheckSchedule` and repeat the public comparison. The schedule check matches the commit and requires a successful collection step. It leaves production unchanged and records pending when the scheduler has yet to supply evidence.

The sample validates December 3 regressions only while the original links remain accessible. For a later seven-day audit, pass an equivalent independently reviewed file with `--sample`. Direct probes report lag from the source timestamp to first observation. A first probe against already-published stories measures their age at observation. It cannot establish normal scheduled discovery latency. For recurring operation, use `firstSeenDelayMinutes` in consecutive production logs and compare the new URLs against the verified Pages edition. Exact elapsed time is excluded for date-only articles.

## Known boundaries

- Publishers control feed depth and can omit items, change formats, or deny automated access. The collector does not infer a headline or publication date from a missing field. Broad RSS channels can push local items out of their listing between checks or before an initial acquisition.
- Place names and local tags are explainable heuristics. A short mixed-feed lead that supplies neither a district cue nor a specific local institution can still be missed. The audited public example links and false-inclusion controls serve as regression inputs when the rule changes.
- Ruta5 validates first-page listings and detail metadata through one origin. It does not crawl historical pagination or refetch every prior note for updates. Changes to its cards or dateline require checking against raw production HTML.
- GitHub does not guarantee the scheduled trigger will run precisely on time. Workflows may be delayed or disabled after inactivity. The durable checkpoint and previously validated Pages edition remain available during a collection outage. [GitHub schedule behavior](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

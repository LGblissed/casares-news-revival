# Product readiness

Casares News was created by Andrés Milla (Andi / Pastorsin) around 2021. The revival keeps a static reader, a scheduled collector and semantic exports. The original repos and the archived backend experiment remain historical references. This phase targets a dependable local-news reader for Carlos Casares.

## Evidence from this workspace

| Check | Status | Evidence |
| --- | --- | --- |
| Fallback build and model | Passed | The static fallback has 14 original links from four publishers. Six Node checks cover filtering, ordering, stable paging, edition changes, validation and the five export serializations. |
| Acquisition, normalization and persistence against controlled HTTP | Passed | Nine Python tests. The pipeline test reads RSS and Atom over localhost, persists private state, serves the public snapshot over HTTP, checks canonical URLs and UTC dates, observes conditional retrieval, simulates partial and total outage, and confirms recovery. Its fixtures are synthetic. |
| Live publisher requests | Executed and blocked | The local proxy could not connect. All four publisher robots checks failed before feed retrieval. Public HTML showed recent publishing activity, but feed XML, publisher reuse authorization and live ingest remain unverified. |
| Five formats with independent RDFLib parsing | Prepared and blocked | Local package resolution could not obtain RDFLib. The check compares blank-node-isomorphic graphs and typed dates, and it can check the five Chromium downloads. Locally, Python's XML parser read all 32 RDF/XML descriptions and found 14 separate provenance records. JSON-LD node counts and the shared triple syntax agreed with that structure. |
| Desktop and mobile Chromium, axe and lab performance | Prepared and blocked | The npm registry was unreachable from this workspace. Earlier attempts at system Chromium startup were denied by the sandbox. Browser metrics and new screenshots are pending. |
| Palette and controls | Passed for declared color pairs | Contrast calculations from the CSS palette give body text 15.24:1 in light and 14.19:1 in dark against the page. Muted text gives 6.31:1 and 8.88:1. Control boundaries give at least 3.96:1 and 4.44:1 against their adjacent backgrounds. The theme control was enlarged to 44 pixels. This is a static design check. |
| Runtime inventory and release package | Passed locally | The runtime uses browser APIs and the Python standard library. Packaging includes the GPLv2 license and matching source inside the deployable demo and excludes working state, logs and dependency folders. |
| Advisory services and license review | Static review done. Connected scans pending. | Verification-only dependencies are declared separately. Playwright is Apache-2.0, axe-core is MPL-2.0 and RDFLib is BSD-3-Clause. The dated publisher headlines and artwork are attributed separately from the GPLv2 source. [Playwright license](https://github.com/microsoft/playwright/blob/main/LICENSE) · [axe-core license](https://github.com/dequelabs/axe-core/blob/develop/LICENSE) · [RDFLib license](https://github.com/RDFLib/rdflib/blob/7.6.0/LICENSE) |

## What the RDF asserts

The original URL identifies a `schema:NewsArticle`. Its publisher is a `schema:NewsMediaOrganization`. `schema:datePublished` retains either day precision (`xsd:date`) or the publisher's timestamp normalized to UTC (`xsd:dateTime`). A separate index record uses `schema:mainEntity` to refer to the article and stores the index identifier and category as metadata. `prov:wasDerivedFrom` links that record to the feed or directly inspected publication that supplied its metadata. The article node itself has no derivation from its syndication feed. [Schema.org mainEntity](https://schema.org/mainEntity) · [Schema.org datePublished](https://schema.org/datePublished) · [PROV-O derivation](https://www.w3.org/TR/prov-o/#wasDerivedFrom)

## Run on Windows

With Python 3.12+, Node.js 24 and a network connection, run this from the unpacked source directory in PowerShell.

```powershell
python scripts/readiness.py
```

The command installs development-only test packages, tries the four configured feed candidates and builds a separate live snapshot for inspection. It does not deploy or contact the publishers about reuse. A successful technical check needs at least one healthy publisher with a feed item dated within the last 14 days. The report records other candidates individually. Use `--browser-channel chrome` or `--browser-channel msedge` to test an installed Chromium channel. Use `--skip-install` with the test dependencies already installed, or `--offline` to skip network-dependent steps.

Each run gets its own `.preview/readiness/<run>/report.json`. Outcomes are `passed`, `failed`, `blocked` or `skipped`, with a separate `executed` flag, command log and exit code where available. A command can execute and stop before its test starts, for example if a browser dependency is missing. The command exits nonzero if a required automated gate remains unresolved. The fallback demo is packaged even if live testing fails.

- `live/news.json` shows what the live collector persisted. Per-source evidence records the last successful check and acquired item counts. Match a few dates and permalinks against the original articles and review each publisher's terms for headline reuse before enabling public live refreshes. Remove sources without an acceptable reuse basis from `data/sources.json` before enabling the existing `CASARES_LIVE` setting.
- `browser/` contains the desktop and mobile captures, the historical reconstruction, WCAG-tagged axe output, raw Chromium performance measurements, and the five browser downloads. Open the screenshots to check hierarchy, wrapping and spacing. Use keyboard and a screen reader to confirm that the skip link, filters, edition switch and downloads make sense in order. Automated metrics are local lab measurements.
- `release/public/` is the static directory. It includes the dated fallback, `LICENSE` and the exact `source.zip`. The sibling demo and source archives can be distributed together. GitHub Pages requires an authorized repository and an explicit deployment. [Playwright Chromium channels](https://playwright.dev/docs/browsers) · [Accessibility testing](https://playwright.dev/docs/accessibility-testing) · [GNU GPLv2](https://www.gnu.org/licenses/old-licenses/gpl-2.0.en.html)

## Release decisions

The local demo is safe to inspect independently of any feed. An actual launch still depends on a successful publisher check, documented reuse terms, credible Chromium and accessibility evidence, reviewed advisory output, and the owner's publication decision. Keep the demo and public release tied to the same source revision.

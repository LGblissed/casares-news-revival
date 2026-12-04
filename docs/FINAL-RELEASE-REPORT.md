# Final release report

**Casares News · 0.9.0-preview.1 · 2026-12-03**

| State | Result |
| --- | --- |
| IMPLEMENTED | Pure / Minimal with the actual Theme Lab palette and dark variant, Verdana headings, Segoe UI body, balanced three-column layout, a fixed editorial illustration, final linked credits, six navigation areas, dated agenda, citizen service links, five RDF formats and portable startup. |
| IMPLEMENTED | Scheduled Python collection with HTTP validators, source-level cadence and backoff, atomic snapshots, conditional deployment, health notices and preservation of the last valid edition. Article identity uses canonical URLs. Agenda event dates, publication dates and service links have separate meanings. |
| TESTED | 12 Python and 8 Node tests cover strict calendar dates, repeated canonical URLs, location filtering, malformed source content, paging, event changes and cancellation, and RDF output structure. The controlled HTTP test exercised initial ingest, 304, simultaneous loss and recovery across four cycles. A separate cadence test confirms retry backoff and recovery. |
| TESTED | The fallback contains 17 dated links and four dated activities. The organizer or reporting source accompanies each record. The Theme Lab and shipped JPEG have the same SHA-256, `44d8f6cb8a35a542558df053b2a4e9c59dd986b6007bcee0d621d151ffe9e83a`. |
| TESTED | The first GitHub Actions CHECK passed. The first CI run reached Chromium and failed on a locator shared by two category controls. The corrected suite targets each filter explicitly. Follow the current CI status and browser evidence in [GitHub Actions](https://github.com/LGblissed/casares-news-revival/actions). |
| PENDING | Source-by-source reuse clearance and live publishing. The preview serves a dated demonstration edition. |

Recorded source metrics cover logical requests, body bytes, elapsed acquisition time, failures, latest publication and last success. Controlled sample reads used two logical requests per source. For one source, the initial response returned 786 body bytes and the following 304 cycle returned 28 bytes from the robots file and zero bytes from the feed. This sample measures the local fixture path. Production discovery latency and browser performance are pending.

The extracted demo started on loopback with its shipped launcher. Its nine requested app files weighed **236,781 bytes**. The median retrieval of all nine was **112.4 ms** in eight localhost passes, without browser rendering. Palette contrast for body text was **17.33:1** in light and **15.62:1** in dark. Control boundaries against adjacent colors were at least **3.89:1** and **4.91:1** respectively. The 2021 frontend used paged RDF responses from a remote API. The preview serves one edition snapshot and filters it locally. Equivalent runtime measurements from 2021 are unavailable.

The selected deployment is GitHub Pages with GitHub Actions scheduled at minutes 13 and 43 UTC. Public repositories on standard hosted runners are eligible for free Actions usage. Schedule execution can be delayed or dropped and inactive public repositories can have schedules disabled after 60 days. Cache eviction can remove retained history. Healthy sources still publish during partial outages. Persistent errors raise a separate workflow alert. Cloudflare Cron could offer a different execution cadence, with a Worker implementation and separate state or deployment integration. No dedicated runtime was needed for this Python collector at the observed local load. [GitHub schedule](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) · [GitHub billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions) · [Cloudflare limits](https://developers.cloudflare.com/workers/platform/limits/)

WebSub needs a verified feed hub and an HTTPS callback. The candidate feeds have no verified hub here, so this preview uses bounded polling and validators. The nominal discovery window is the configured interval plus provider scheduling delay and publisher feed delay. [WebSub](https://www.w3.org/TR/websub/)

## Historical contract and attribution

Andrés Milla's original React frontend requested paged RDF from a Django API on Heroku. The revival preserves the five export formats. In the current graph the article links to its publishing organization through `schema:publisher`. The historical mapping used `schema:creator` for that relationship. Publication dates retain day or timestamp precision. A separate record uses `schema:mainEntity` for the article and `prov:wasDerivedFrom` for the metadata source. The legacy API, Web Push subscriptions and Telegram reporting remain available in the original code. [Original frontend](https://github.com/Pastorsin/casares-news) · [Original backend](https://github.com/Pastorsin/casares-news-api)

Lautaro Grondona supplied the cover, an illustration of Carlos Casares station at sunset generated with ChatGPT. The local WebP is resized to 1008 × 567 and preserves the original framing. The project uses the illustration under OpenAI's output terms. [WebP cover](../site/assets/cover-casares.webp) · [OpenAI Terms of Use](https://openai.com/policies/terms-of-use/)

The favicon and historical reconstruction draw from the original GPLv2 frontend. Verification dependencies are distributed separately under their own licenses. [Playwright license](https://github.com/microsoft/playwright/blob/main/LICENSE) · [axe-core license](https://github.com/dequelabs/axe-core/blob/develop/LICENSE) · [RDFLib license](https://github.com/RDFLib/rdflib/blob/7.6.0/LICENSE)

[Quick start](START_HERE.md) · [Source registry](SOURCE-REGISTRY.md)

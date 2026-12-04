# Casares News revival report

**Reference date** December 3, 2026

## 2021 baseline

The supplied frontend archive contains a React 16 and Create React App 3 application and a GPLv2 license. Both production and development frontend settings point to the same Heroku API. Review covered the available frontend tree and the backend README, routes, models, views, RDF fixtures, renderer, scraper entry points and five source adapters, scheduler, reporting, settings, and dependency manifest. The sandbox could not clone the backend or enumerate its full tree. The backend review relied on GitHub and individually retrieved source files. [Frontend](https://github.com/Pastorsin/casares-news) · [Backend](https://github.com/Pastorsin/casares-news-api)

The original UI requests `GET /articles/?start=0&offset=10` with a format in the request's `Content-Type` header. Django slices the descending date query, maps the articles and newspapers into RDF, and serializes the graph for each request. The UI identifies `schema:NewsArticle` and connects it to a `schema:NewsMediaOrganization` through `schema:creator`. Exporting downloads another response for the number of loaded articles. A source parser's layout assumptions and exceptions in the async UI requests could leave the loading indicator in place. [Article view](https://github.com/Pastorsin/casares-news-api/blob/main/apps/news/views.py) · [RDF mappings](https://github.com/Pastorsin/casares-news-api/blob/main/data/rdf_io.json) · [Original listing](https://github.com/Pastorsin/casares-news/blob/main/src/components/news/NewsColumnSection/NewsColumnSection.js)

APScheduler launches five Beautiful Soup scrapers hourly. The Django model enforces title, date, and source uniqueness, while the scraper's lookup uses title, URL, and source. The reporter can send Telegram run summaries. In the browser, a service worker and VAPID handle Web Push. The API accepts client keys, browser, and registration ID at `POST /notification/`. [Scraper runner](https://github.com/Pastorsin/casares-news-api/blob/main/apps/scrap/runner.py) · [Article model](https://github.com/Pastorsin/casares-news-api/blob/main/apps/news/models.py) · [Scraper serializer](https://github.com/Pastorsin/casares-news-api/blob/main/apps/scrap/serializers.py) · [Device serializer](https://github.com/Pastorsin/casares-news-api/blob/main/apps/notification/serializers.py)

The Heroku host and public UI could not be fetched from either available web route. The observed symptom from the project brief is that the shell loads and headlines do not. The frontend's dependency on the Heroku request explains how that symptom can occur. The external server's retirement date and underlying failure were unverified. As a baseline experiment, the actual historical frontend parser and format modules ran in Node with a reconstructed two-page JSON-LD response. They merged the articles, resolved the newspaper, and exposed five formats. The original React build and Python service were not started.

## What changed

| Concern | Andi's original implementation | Revival implementation |
| --- | --- | --- |
| Reading | React app requests RDF pages as the reader scrolls | Static HTML shell and one small edition snapshot with explicit pagination |
| Acquisition | Five source-specific HTML adapters and an hourly scheduler | RSS or Atom input, independent source outcomes, HTTP validators and bounded retries |
| Identity | Database keys and scraper lookups across title, date, URL and source | Stable normalized publication URL and explicit publisher provenance |
| Recovery | Listing and export depend on the API request succeeding | Retained per-source state, atomic edition replacement and dated fallback |
| Semantic data | RDFLib graph generated per request with a Heroku namespace | Browser-built article and publisher graph using canonical URLs, Schema.org and PROV-O |
| Infrastructure | Django, database, Web Push subscriptions, optional Telegram reporting | Scheduled Python command, static hosting and status in the edition |
| Editorial experience | One feed, a permission prompt and RDF export at the top | Source and category filters, accent-insensitive search, dark mode, direct links and an advanced export panel |

## Independent Opus X3 comparison

The supplemental ZIP includes `START_HERE.md`, an experimental Django backend, and a source diff. Opus removed the Git-installed RDF mapper, rewrote the graph in RDFLib, added SQLite defaults and `Accept` handling, and reported eight synthetic-fixture tests. The archive includes neither live feed evidence nor a production credential file. The modern revival remains a static edition with a periodic collector. It keeps the dual concerns of graph correctness and reader compatibility visible in separate checks.

| Evidence from the experiment | Decision for the revival |
| --- | --- |
| Reproducing the legacy RDF mapping with RDFLib is a viable compatibility approach when the original API is the goal. The candidate keeps the historical `cnews` namespace, literal URL and date fields, and `schema:creator` link. | Use RDFLib in CI to parse all five browser downloads and compare terms and datatypes with an independent graph. Keep canonical publication IRIs, exact date precision, and `schema:publisher` in the revival. |
| The original React parser accepted a reconstructed legacy page and resolved its creator. Running the actual parser on the revival export identified its article types, then failed publisher lookup because that UI expects `schema:creator`. | Document the contract boundary. Preserve the historical namespace in the original records and mappings. Restoring old API compatibility would require the historical database IDs or a verified migration map. |
| A second SQLite connection inserted a newer article between two reads using the candidate's date sort and offset logic. The result was `[4, 3]` followed by `[3, 2]`. Its uniqueness fields also allowed two rows for one URL after a title correction. | Keep URL identity and one reading edition across pagination. Apply source-health-only changes immediately. Offer content updates explicitly so they preserve the visible rows and focus until the reader switches editions. |
| Opus removed dependence on the Spanish process locale. Executing the supplied date module on this Windows host still raised `ZoneInfoNotFoundError` at import. The candidate also maps date-only input to midnight and one historical adapter strips a published timezone suffix. | Keep day precision, honor supplied offsets, and bound the implicit UTC−03:00 interpretation to contemporary local timestamps. The reader formats the data with its built-in Buenos Aires time zone. [Python zoneinfo data sources](https://docs.python.org/3/library/zoneinfo.html#data-sources) |
| The candidate Makefile still loads the deleted RDF fixture, and `runtime.txt` names Python 3.8. Its configuration includes a development key fallback, legacy CORS origins, Web Push and Telegram settings, and unpinned dependency ranges. Source HTML requests can fail outside the per-article exception handler. | Keep outbound feed access and state in the bounded collector. The runtime has no Django settings, legacy deployment scripts, credentials, or device subscriptions. |

The archival comparison read the supplied source and patch. The installation attempt could not obtain Django under the local network and package restrictions, so the full experimental Django suite and live serializer responses were not reproduced here. RDFLib 7.6 registers all five MIME types used by the candidate. The new independent CI round-trip also awaits a connected runner because the local environment could not install RDFLib. The new edition switch was exercised using the actual browser module with DOM and network doubles. The separate Playwright check covers row and focus stability in Chromium once browser execution is available. [RDFLib MIME registrations](https://github.com/RDFLib/rdflib/blob/7.6.0/rdflib/plugin.py)

## Source review

| Source | Evidence on the reference date | Collector decision |
| --- | --- | --- |
| CasaresHoy | Current local reporting through early December. The site identifies its publisher, copyright registration and contact. [Article and publisher notice](https://casareshoy.com.ar/el-club-huracan-abre-las-inscripciones-para-la-temporada-de-verano/) | Candidate `/feed/` and curated fallback |
| Casares Online | Active local reporting, with date and category visible in WordPress theme markup. [Publisher home](https://casaresonline.com.ar/) · [Local article](https://casaresonline.com.ar/cierre-de-los-talleres-de-cultura-en-el-centro-cultural/) | Candidate `/feed/` and curated fallback |
| Portal El Toro | Historical source still publishing. The current article has a dated permalink with regional categorization. [Publisher home](https://portaleltoro.com/) · [Local article](https://portaleltoro.com/2026/politica/provincial/stadnik-participo-de-una-reunion-del-comite-de-cuenca-del-rio-salado/) | Candidate `/feed/` and curated fallback |
| Casares Multimedios | Active, with a specific **Locales** category. The homepage includes reporting outside the district. [Local section](https://casaresmultimedios.com/category/locales/) · [Local article](https://casaresmultimedios.com/mejoramiento-de-la-infraestructura-vial/) | Candidate `/category/locales/feed/` and curated fallback |
| Municipalidad de Carlos Casares | The institutional site's news listing showed January 19, 2026 as its latest date in this review. [Official news](https://casares.gob.ar/category/noticias/) | Potential institutional source after regular publishing and a feed are confirmed |
| Nueva Imagen and El Oeste | The domains named in the legacy adapters could not be retrieved here. [Nueva Imagen adapter](https://github.com/Pastorsin/casares-news-api/blob/main/apps/scrap/scrappers/nuevaimagen.py) · [El Oeste adapter](https://github.com/Pastorsin/casares-news-api/blob/main/apps/scrap/scrappers/oeste.py) | Historical references |

WordPress documents the feed URL conventions used here. The actual XML, HTTP validators, robots rules and any publisher API availability remain unverified for each configured hostname. The web service returned access errors for direct feed and WordPress API attempts. A four-publisher CLI refresh also failed to connect and retained all 14 curated headline links. The fallback records cite the publishers' original links and show day-level publication dates. No article body or publisher image is distributed. No license for broader republication was established. [WordPress feeds](https://developer.wordpress.org/advanced-administration/wordpress/feeds/) · [Robots Exclusion Protocol](https://www.rfc-editor.org/rfc/rfc9309)

## Applying the domain methodology

- **Whole Domain Understanding** traced one article from discovery to the reading link, separating publication date, fetch status, publisher identity and export representation. This preserved the original human workflow and semantic properties while changing deployment.
- **Crossed Domain Knowledge** used record-reconciliation rules familiar from ledgers. A title can be corrected while the normalized link retains the record's identity. Independent outlets retain their own provenance. Reliability isolation makes each source commit its result separately before building the public snapshot.
- **Domain Mechanics Amplification** uses validators to skip parsing unchanged feeds and builds the edition once for many readers. RDF serialization runs when a reader chooses to export. The static browser, standard-library collector, and fixed-size data don’t justify an additional Rust, Go, SQL, TypeScript build or WebAssembly component at this scale. None of those alternatives was implemented or benchmarked.

## Verification and measurements

For the subsequent product-readiness checks, release packaging and Windows procedure, see [Product readiness](PRODUCT-READINESS.md).

| Check | Result |
| --- | --- |
| Python 3.14.3 | 8 passing tests covering RSS, Atom, timezone boundaries, stable IDs, malformed XML, robots rules, conditional requests, total and partial outage, atomic output, and real localhost HTTP retry and size limits |
| Node 24.14.0 | 6 passing tests for filtering, ordering, pagination, edition change detection, data validation, and escaping and graph terms across five export formats |
| Local HTTP smoke test | All nine files served successfully and matched the generated files byte for byte |
| Direct external refresh | Four connection errors. Fallback retained and source failures recorded separately |
| Browser E2E and capture | Suite added for loading, recovery, search, filtering, sorting, paging, focus, download, responsive layout, theme persistence, and empty content. Chrome and Edge failed inside the Windows sandbox on process permissions. Browser results and screenshots are pending a successful run |
| Historical reference | Original parser accepted the reconstructed two-page RDF graph. Historical visual fixture reproduces the loading state from the archived UI styles |

The Windows build reported about **26 ms** inside the Python process with **468 KiB** peak traced Python allocation. Ten localhost requests for all nine files produced a median of **11 ms** per complete set including response body reads. These timings measure file generation and local serving, with no browser rendering, broadband transfer, or remote feed latency. The built demo is about **212 KiB**. The editorial illustration accounts for about **163 KiB**. With 14 records, the compact edition is about **6.7 KiB** raw and **2.1 KiB** gzipped. The same articles as pretty JSON-LD measured about **12.5 KiB** raw and **2.3 KiB** gzipped. The compressed payload difference is small at this size. A single static request and moving RDF work away from each reading session were the main reasons for the design.

## Code, content and credentials

The runtime uses the Python and browser standard libraries. Playwright is a pinned development-only dependency for CI. The modern source tree contains no environment file, access token, private key, push subscription details or database. The original frontend's environment file is confined to the supplied archive and its separate extraction. GitHub deploy permissions are scoped to the Pages job.

The collector uses configured HTTPS publishers, limits response size and duration, rejects cross-origin and path-changing redirects, rejects XML entity and doctype declarations, and sanitizes headline text. Client code checks publisher origins and inserts text with DOM text nodes. The page has a same-origin content policy and a no-referrer policy. The export uses typed RDF literals and escapes values. Public snapshot data excludes cache validators and fetch error details. RDFLib is pinned for CI verification only.

A direct feed metadata check, live refresh, browser run, screenshot capture, and deployment are the remaining acceptance items. The existing upstream repositories, deployments, and history were left in place. The frontend ZIP is a source snapshot without Git metadata. The revival lives in a separate working copy.

## Cover illustration

The production asset is [site/assets/pampa.jpg](../site/assets/pampa.jpg). It was generated with the built-in ImageGen tool and reduced to a 1000 × 563 JPEG. It depicts an imagined rural station and serves as edition artwork.

> Editorial illustration for Casares News, a local newspaper index in the Argentine Pampas. Wide landscape, ink and muted watercolor on cream newsprint. A low red brick train station inspired by small Buenos Aires Province railway towns, a quiet platform, a few tall eucalyptus trees and flat open fields under a warm pale sky. Sophisticated hand-drawn linework in deep Bordeaux ink, soft ochre and muted dusty olive, visible paper grain, restrained contrast and ample breathing room. An imagined scene, not a representation of a real building or specific news event. Full-bleed art with no lettering, no train numbers, no text, no captions, no logos, no borders.

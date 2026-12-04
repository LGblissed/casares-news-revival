# Source registry

Review date **2026-12-04**. `ACTIVE` identifies a configured production source with verified technical access and a recorded reuse basis. `LINK_ONLY` identifies a channel readers can consult directly. `PENDING` identifies a candidate awaiting a stable format or reuse evidence. `INACTIVE` applies to a retired endpoint or archive.

## News

| Source | Status | Evidence and acquisition decision |
| --- | --- | --- |
| CasaresHoy | PENDING | CHECK read the feed. The homepage identifies a copyright registration. No applicable reuse grant found. Proposed 30-minute cadence with place-name filtering. [Publisher](https://casareshoy.com.ar/) |
| Casares Online | PENDING | CHECK read the feed. The homepage displays a copyright notice. No applicable reuse grant found. Proposed 30-minute cadence with place-name filtering. [Publisher](https://casaresonline.com.ar/) |
| Portal El Toro | PENDING | CHECK read the feed. The site mixes local and provincial coverage. No applicable reuse grant found. Proposed 60-minute cadence. [Publisher](https://portaleltoro.com/) |
| Casares Multimedios | PENDING | CHECK read the local-category feed. No applicable reuse grant found. The targeted channel can use a 120-minute cadence until a faster cadence is justified. [Locales](https://casaresmultimedios.com/category/locales/) |
| Noticias Ruta5 | LINK_ONLY | Dedicated Carlos Casares section and dated article URL. The local preview links one verified publication. Site copyright notice covers its original content. Stable section feed and reuse unverified. [Section](https://noticiasruta5.com/seccion/carlos-casares/) |
| La Trocha Digital | LINK_ONLY | Dedicated section with regional reporting, including the Girasol festival. Review its section feed and reuse before integrating. [Section](https://www.latrochadigital.com.ar/seccion/carlos-casares/) |
| Grupo La Provincia | LINK_ONLY | Regional political coverage assessed through the local tag and dated original interviews. Use a geographically bounded stream only if verified. [Tag](https://grupolaprovincia.com/tema/80/carlos-casares) |
| Cadena Nueve | LINK_ONLY | Dated regional reporting includes the district and rural access roads. General feed unsuitable without local filtering and reuse review. [Example](https://www.cadenanueve.com/2026/11/17/fatal-accidente-en-ruta-5-camion-embistio-a-una-camioneta-cuyo-conductor-fallecio/) |
| Data Oeste BA | LINK_ONLY | Regional reporting includes the district. The consulted rural-roads story is dated and older. No verified local feed. [Example](https://dataoesteba.com.ar/escala-el-conflicto-por-los-caminos-rurales-en-casares/) |
| La 100 en Casares | LINK_ONLY | Local site and an earlier festival announcement confirmed. Current cadence remains unproven. [Publisher](https://la100encasares.com.ar/) |
| Nueva Imagen | PENDING | Historical source and archive references. The old adapter hostname and a current acquisition channel could not be confirmed. [Original API](https://github.com/Pastorsin/casares-news-api) |
| El Oeste | INACTIVE | Historical newspaper material survives in an old blog. The archive does not establish whether the newspaper still publishes through another channel. [Archive](https://periodicoeloeste.blogspot.com/) |

## Institutions and citizen services

| Source | Status | Evidence and acquisition decision |
| --- | --- | --- |
| Municipalidad de Carlos Casares | ACTIVE | CHECK read the official news feed. The pilot indexes only public-information links, dates, municipality attribution and Casares News's own factual labels such as “Registro de oposición municipal.” This limited use draws on the general-interest news provision in Article 28. It copies neither publisher titles nor body, images, author profiles or attachments. Cadence 12 hours, reflecting the irregular listing. [Noticias](https://casares.gob.ar/category/noticias/) · [Ley 11.723, art. 28](https://www.argentina.gob.ar/normativa/nacional/ley-11723-42755/actualizacion) |
| Boletín Oficial Municipal | LINK_ONLY | First-party document archive with period, number and document hashes. A listed period is distinct from an official publication or effective date. Link preserved in Servicios. [Boletín](https://boletin.casares.gob.ar/boletin-oficial/index.php) |
| SIBOM | LINK_ONLY | Province record matches Carlos Casares and displayed no published bulletins at review. The municipal document archive is the useful destination. [SIBOM](https://sibom.slyt.gba.gob.ar/cities/21) |
| HCD | PENDING | Destination linked from the Municipality. Its pages and publication schedule could not be verified in this environment. [HCD](https://hcd.casares.gob.ar/) |
| Gobierno Abierto and Datos Abiertos | LINK_ONLY / PENDING | The municipality links the transparency portal. The Datos Abiertos endpoint presented an access challenge. No automated requests around that restriction. [Transparencia](https://gobabierto.ar/carloscasares/) · [Datos Abiertos](https://gobabierto.ar/carloscasares/datosabiertos/) |
| Farmacias, hospital, recolección, trámites y teléfonos | LINK_ONLY | The municipality provides the corresponding pages. Turn rotation, pickup schedules and health-service availability are confirmed at the original source. [Farmacias](https://casares.gob.ar/farmacias-de-turno/) · [Hospital](https://casares.gob.ar/hospital/) · [Recolección](https://casares.gob.ar/recoleccion/) · [Trámites](https://casares.gob.ar/tramites/) · [Teléfonos](https://casares.gob.ar/telefonos-utiles/) |
| SMN | LINK_ONLY | The federal meteorological service maintains the official map and issue times. The portal links to it without mirroring active warnings. [SMN](https://ws2.smn.gob.ar/advertencias) |
| Open-Meteo | ACTIVE | Weather-only snapshot for the official locality coordinates, one shared request per half-hour slot. Non-commercial API and CC BY 4.0 attribution shown with the adapted forecast. [Terms](https://open-meteo.com/en/terms) · [License](https://open-meteo.com/en/licence) · [Locality coordinates](https://www.argentina.gob.ar/normativa/274618_res3687-2_pdf/archivo#page=2) |
| Transporte y cortes programados | PENDING | No dependable and current machine-readable district channel established. Use original notices when a dated source confirms an individual service update. |

## Culture, events and sports

| Source | Status | Evidence and acquisition decision |
| --- | --- | --- |
| Sociedad Israelita de Carlos Casares | PENDING | The old calendar returned HTTP success without usable structured events. The homepage exposes a dated card linked to an activity with an explicit day, year and time. The new candidate reads only full dates on same-origin activity links. Records with missing years remain unassigned, and reservation forms are never fetched by the adapter. New adapter live and reuse verification are pending. [Homepage](https://si-cc.org/) · [Concierto](https://si-cc.org/actividad/1940/) |
| Cultura Casares | LINK_ONLY | Public community entry points. Private APIs and authenticated social scraping are outside acquisition. [Instagram](https://www.instagram.com/culturacasares/) · [Facebook](https://www.facebook.com/cultura.casares/) |
| Teatro Bristol, Centro Cultural Jorge Cortés, museo, bibliotecas y escuelas | LINK_ONLY / PENDING | Use individual dated pages and announcements where verified. The reviewed sites covered municipal workshops, dance and local history. An independent structured calendar across these venues was not established. [Talleres](https://casaresonline.com.ar/cierre-de-los-talleres-de-cultura-en-el-centro-cultural/) |
| ACCUDI | LINK_ONLY | Dated community event with a time range, site and registration conditions in CasaresHoy. Availability remains with its organizer. [Publicación](https://casareshoy.com.ar/accudi-realizara-un-taller-navideno-gratuito-para-ninos-y-ninas/) |
| Fiesta Nacional del Girasol | LINK_ONLY | The organizer’s website confirms location and February 5–7, 2027. Linked date and site. [Official site](https://fiestanacionaldelgirasol.ar/) |
| Liga Casarense, clubs and sport | LINK_ONLY | The index links general news about amateur football, women’s football, skating, dance and speedway. It has no standalone club feed. [Patín](https://casareshoy.com.ar/el-club-deportivo-realizo-el-cierre-anual-de-su-escuela-de-patin/) · [Speedway schedule](https://cambio2000.com.ar/site/speedway-confirmadas-las-12-fechas-mas-dos-entre-argentinos-y-extranjeros-para-el-campeonato-internacional/) |

### Acquisition policy

The demo uses attributed, dated links and checked event facts. It excludes copied article bodies, publisher images, original user posts and live service claims. Public deployment activation records the source’s permission or relevant terms alongside the checked endpoint. A robots directive informs access, while reuse requires its own basis. Using a public link does not establish a right to republish.

The [GitHub Actions CHECK](https://github.com/LGblissed/casares-news-revival/actions/runs/47255923426) verified five news feeds. The scheduled pilot checks only the approved municipal feed and the weather API. The other news feeds stay in the separate CHECK mode until their reuse basis can be recorded.

# Source registry

Review date **2026-12-04**. `ACTIVE` identifies a source in the live configuration. Deployment and coverage are tracked independently in the [engine audit](ACQUISITION.md). `LINK_ONLY` identifies a channel readers can consult directly. `PENDING` identifies a candidate awaiting a stable format or reuse evidence. `INACTIVE` applies to a retired endpoint or archive.

## News

| Source | Status | Evidence and acquisition decision |
| --- | --- | --- |
| CasaresHoy | ACTIVE | Official WordPress RSS, 30 minutes. Copyright registration 5238963 is displayed. General-interest local reporting enters the attributed link index. The headline, original categories and lead can establish locality. National and broad tourism coverage needs direct local evidence. [Publisher](https://casareshoy.com.ar/) |
| Casares Online | ACTIVE | Official WordPress RSS, 30 minutes. The site displays a copyright notice. Its general archive mixes district, provincial and national reports. The lead and specific institutions help distinguish local items. [Publisher](https://casaresonline.com.ar/) ? [CEC 801](https://casaresonline.com.ar/entregaron-mochilas-y-una-notebook-a-alumnos-del-cec-n-o-801/) |
| Portal El Toro | ACTIVE | Official WordPress RSS, 60 minutes. District and regional reporting share the feed. A specific district participant can establish locality even when a meeting happens elsewhere. [Publisher](https://portaleltoro.com/) ? [Cuenca del Salado](https://portaleltoro.com/2026/politica/provincial/stadnik-participo-de-una-reunion-del-comite-de-cuenca-del-rio-salado/) |
| Casares Multimedios | ACTIVE | Official WordPress Locales RSS, 60 minutes. The wider site carries nationwide stories and linked third-party reporting. The local channel is the scope boundary. Its indexed results did not establish any local item during the sample window. [Locales](https://casaresmultimedios.com/category/locales/) ? [Publisher](https://casaresmultimedios.com/) |
| Noticias Ruta5 | ACTIVE | The dedicated HTML section is the primary channel, every 30 minutes. Three extraction failures occurred on the published revision. The repaired adapter found six records, including 8173, using the captured permitted HTML locally. Reliability over a representative production window remains unverified. [Section](https://noticiasruta5.com/seccion/carlos-casares/) / [Source review](ACQUISITION-REVIEW.md) |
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
| Municipalidad de Carlos Casares | ACTIVE | Official news RSS, 180 minutes. Retains specific factual headlines, dates and links up to 14 local days. Generic labels and old notices stay outside current news. The most recent dated entry observed was January 19, 2026. [Noticias](https://casares.gob.ar/category/noticias/) |
| Boletín Oficial Municipal | LINK_ONLY | First-party document archive with period, number and document hashes. A listed period is distinct from an official publication or effective date. Link preserved in Servicios. [Boletín](https://boletin.casares.gob.ar/boletin-oficial/index.php) |
| SIBOM | LINK_ONLY | Province record matches Carlos Casares and displayed no published bulletins at review. The municipal document archive is the useful destination. [SIBOM](https://sibom.slyt.gba.gob.ar/cities/21) |
| HCD | LINK_ONLY | The municipal link opened the institutional homepage and legislative activity. Publication cadence remains unverified. [HCD](https://hcd.casares.gob.ar/) |
| Gobierno Abierto and Datos Abiertos | LINK_ONLY | The transparency portal and the data catalog both served the matching Carlos Casares pages on 4 December 2026. An earlier access challenge was observed on the data catalog. [Transparencia](https://gobabierto.ar/carloscasares/) · [Datos Abiertos](https://gobabierto.ar/carloscasares/datosabiertos/) |
| Farmacias | LINK_ONLY | The municipal page displays an expired rota from August–September. Servicios directs readers to the local branch of the licensing college to check current shifts. [Official branch contact](https://colfarma.org.ar/contacto-filiales/#:~:text=CARLOS%20CASARES) |
| Hospital, recolección, trámites y teléfonos | LINK_ONLY | The municipality serves the relevant pages. The hospital page links to imaging studies. The phone directory lists the hospital and local agencies. [Hospital](https://casares.gob.ar/hospital/) · [Recolección](https://casares.gob.ar/recoleccion/) · [Trámites](https://casares.gob.ar/tramites/) · [Teléfonos](https://casares.gob.ar/telefonos-utiles/) |
| SMN | LINK_ONLY | The legacy warnings host had no usable DNS address and the current map presented an access challenge. Servicios links to the official SMN app information for Android and iOS. Alert status for Carlos Casares was unverified in the audit. [Official app](https://www.argentina.gob.ar/noticias/el-smn-presenta-su-aplicacion-para-telefonos-moviles) |
| Transporte y cortes programados | PENDING | No dependable and current machine-readable district channel established. Use original notices when a dated source confirms an individual service update. |

## Culture, events and sports

| Source | Status | Evidence and acquisition decision |
| --- | --- | --- |
| Sociedad Israelita de Carlos Casares | LINK_ONLY | Readers can consult activities on the original site. The active engine does not query its calendar. Existing verified references stay in the agenda. [Homepage](https://si-cc.org/) ? [Activities](https://si-cc.org/actividades/) |
| Cultura Casares | LINK_ONLY | Public community entry points. Private APIs and authenticated social scraping are outside acquisition. [Instagram](https://www.instagram.com/culturacasares/) · [Facebook](https://www.facebook.com/cultura.casares/) |
| Teatro Bristol, Centro Cultural Jorge Cortés, museo, bibliotecas y escuelas | LINK_ONLY / PENDING | Use individual dated pages and announcements where verified. The reviewed sites covered municipal workshops, dance and local history. An independent structured calendar across these venues was not established. [Talleres](https://casaresonline.com.ar/cierre-de-los-talleres-de-cultura-en-el-centro-cultural/) |
| ACCUDI | LINK_ONLY | Dated community event with a time range, site and registration conditions in CasaresHoy. Availability remains with its organizer. [Publicación](https://casareshoy.com.ar/accudi-realizara-un-taller-navideno-gratuito-para-ninos-y-ninas/) |
| Fiesta Nacional del Girasol | LINK_ONLY | The organizer’s website confirms location and February 5–7, 2027. Linked date and site. [Official site](https://fiestanacionaldelgirasol.ar/) |
| Liga Casarense, clubs and sport | LINK_ONLY | The index links general news about amateur football, women’s football, skating, dance and speedway. It has no standalone club feed. [Patín](https://casareshoy.com.ar/el-club-deportivo-realizo-el-cierre-anual-de-su-escuela-de-patin/) · [Speedway schedule](https://cambio2000.com.ar/site/speedway-confirmadas-las-12-fechas-mas-dos-entre-argentinos-y-extranjeros-para-el-campeonato-internacional/) |

### Acquisition policy

The index retains the publisher, title, date and original destination. Descriptions are read temporarily for locality. Bodies, article photographs, full archives, author profiles and attachments stay with the publisher. The project relies on the general-interest provision in Article 28 of Law 11.723 for this limited attributed link index. The publishers have not granted blanket permission. Exclusive reporting and original expression still require attention when a restriction or objection applies. A technical access check is recorded separately. [Updated statutory text, Article 28](https://www.argentina.gob.ar/normativa/nacional/ley-11723-42755/actualizacion)

The [earlier GitHub Actions CHECK](https://github.com/LGblissed/casares-news-revival/actions/runs/47255923426) read five RSS channels. The live configuration keeps the 30-minute workflow and applies each source's cadence and robots rules. [Coverage and verification](ACQUISITION.md)

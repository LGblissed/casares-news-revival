# Operación, verificación y recuperación

La edición pública es estática. Actions ejecuta el colector Python y publica un paquete sólo cuando cambia la revisión efectiva o la edición. La ventana del cron es `13,43 * * * *` UTC. Una ranura prevista, una corrida registrada y una consulta efectiva son observaciones distintas. Usá `America/Argentina/Buenos_Aires` para mostrar la fecha a lectores y mantené UTC en las trazas.

## Verificación local

- En un checkout aislado, `python edition.py build --state .cache/demo-only.json` genera el respaldo. `python -m unittest discover -s tests -v` y `node tests/site.test.mjs` verifican la lógica y los contratos con datos locales. Python y Node deben resolver a binarios ya instalados y de versión registrada. En Windows comprobá la ruta si `python.exe` resuelve al manager de instalación.
- `python scripts/readiness.py --offline --skip-install` reúne los controles con herramientas de prueba existentes. `tests/production-cli.ps1` usa dobles de operador. `tests/rdf_roundtrip.py` requiere RDFLib. Para probar descargas RDF hace falta además una ejecución del navegador y su carpeta `CASARES_DOWNLOADS`.
- `python scripts/package_release.py --out <directorio-local>` prepara `public/` y los ZIP de demo y fuente. En un repo selecciona archivos del índice Git. Incluí los archivos revisados en ese índice antes de construir una entrega. Un ZIP de fuente nuevo trae su inventario para reconstrucciones sin Git. Las horas del filesystem quedan fuera de la metadata del ZIP. Compará determinismo con los mismos bytes de entrada y versiones de herramientas.
- Abrí el ZIP de demo extraído con `python scripts/launch.py --no-browser --port 0` para ensayar HTTP en loopback. Para verificar en navegador el directorio público exacto, usá `CASARES_SMOKE_ONLY=1`, `CASARES_LIVE_DIST=<directorio público>` y `node tests/browser.mjs` con el navegador instalado. Corre bajo `/casares-news-revival/`. Valida presupuesto, assets y contrato del candidato. La edición Pages oculta estados internos que sí están en la salida local del colector.

## Diagnóstico

| Señal | Qué indica | Siguiente lectura |
|---|---|---|
| Falta un run registrado para una ventana | El índice disponible no muestra una ejecución. La retención y latencia del scheduler afectan este dato | Evento, rama, hora, run/attempt y cobertura de la consulta |
| Run exitoso sin `source-poll` con solicitudes | Preparación o defer pueden terminar correctamente | `polledSources`, `deferredSources`, marca de intento y próximo retry |
| `source-poll` aceptado, `checkpointOutcome=saved` | Hubo observación y escritura del checkpoint del ciclo | SHA de `checkpointCommit`, parent y `cycle-prepared` |
| `checkpointOutcome=unchanged` | El ciclo conservó el checkpoint anterior | Buscar publicación/no-op por separado. Los logs antiguos con guardado declarado tienen alcance legacy |
| Paquete registrado en `pendingRelease` | Adquisición y candidata identificadas. El paquete puede todavía fallar en preflight, upload o deploy | Artifact con nombre de run/attempt, digest anclado del manifest y candidate-smoke |
| JSON público observado | Schema, revisión y digest editorial bajo la prueba correspondiente | `release-observed` y los bytes de cada recurso antes de acreditar coincidencia integral |
| SHA y manifest exactos observados | Todos los recursos listados coincidieron en la sonda del run | Revisar `confirmedRelease` en el siguiente ciclo del escritor. Guardar el artefacto exacto y su digest fuera de la retención efímera cuando corresponda |

`main`, el SHA efectivo elegido por CI, el commit de `casares-state`, el digest editorial y el SHA-256 del manifest identifican objetos distintos. `checkpointSaved` es un booleano de escritura del ciclo, no un contador de artículos. El compilador de logs etiqueta guardados legacy y exige índices sin conflicto para atribuir cobertura. Guardá run/attempt y fuente con su evidencia. Consultá `docs/ACQUISITION-OBSERVATION.md` para extraer resúmenes.

Ruta5 separa progreso de detalles y validación del listado. Dentro del límite del adaptador, el pendiente continúa con `304` y reinicio si el origen sigue elegible. Un cambio de titular visible dispara revisión acotada de la misma URL. La apertura de una URL nueva y cambios sin señal visible requieren evidencia adicional para adjudicar una corrección. Las fuentes con permiso activo y feed validado son las únicas elegibles para adquisición automática. La curación link-only sigue disponible como enlace.

## Promoción autorizada

El flujo vigente va por el repositorio normal y por CI sobre `main`. La revisión seleccionada por el último CI exitoso es la que prepara el paquete. `prepare` conserva adquisición y registra el digest de la candidata. `candidate-smoke` obtiene el mismo tar que consumiría Pages, comprueba hashes y hace el recorrido de lectura con permisos de sólo lectura. `deploy` requiere ese resultado y verifica el sitio servido usando el hash de manifest pasado por el preparador. El escritor siguiente puede reconciliar una confirmación perdida cuando la edición y todos los recursos de la candidata coinciden.

Antes de una promoción real, confirmá settings y rama efectiva, identidad de revisión, dependencias y checks, permisos efectivos y último bundle recuperable. Si falta una prueba relevante, mantené la promoción pendiente. Un push a `main` puede activar este flujo. `Activate-Production.ps1` y `Publish-Preview.ps1` son utilidades históricas. Tienen modos que consultan, clonan, crean commits o disparan operaciones. Los modos de lectura de la primera herramienta informan JSON y solicitudes observadas según su alcance. Una coincidencia JSON-only no acredita los recursos del paquete.

## Recuperación

1. Clasificá el fallo. Una fuente diferida o inválida conserva el conocimiento validado, sujeto a la ventana editorial. Una candidata fallida conserva adquisición durable y no confirma publicación. Una sonda inaccesible deja pendiente la observación.
2. Identificá el último bundle verificado con commit efectivo, digest editorial, SHA-256 de manifest, identificador del artefacto y checkpoint correspondiente. Recuperar `news.json` desde Pages permite recomponer contenido disponible. Validadores, pendientes, cursores y archivo exacto requieren sus copias correspondientes.
3. En una réplica, verificá el paquete retenido con `production.py verify --artifact <public> --commit <sha> --digest <digest> --manifest-sha256 <sha256>`. Probá que arranque con el mismo manifest y que una versión anterior completa o mezclada no pase al verificarla contra la candidata esperada. Comprobá que el estado compatible permita reanudar las consultas sin perder el parent del checkpoint.
4. Una restauración externa requiere autorización específica y un canal de deploy que promueva el archivo identificado. Retené el paquete, su hash y la evidencia antes de que caduque el artifact en Actions. Si no hay artefacto correspondiente, etiquetá una futura reconstrucción como recomposición y validala como candidata nueva. Conservá la rama de estado append-only y evitá sustituirla por una descarga pública.

## Decisión de arquitectura

Mantener Python, el scheduler y Pages preserva el contrato probado y las herramientas que operan el portal. Un cambio de scheduler necesita un inventario de ranuras y evidencia de pérdida bajo condiciones comparables. Un cambio de lenguaje necesita un perfil que distinga CPU de HTTP, cola o CDN. Una API requiere un consumidor identificado y contrato reproducible. Medí persistencia, entrega, egress, recuperación y operación antes de una comparación de infraestructura. [Límites de Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) · [Evento schedule](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).

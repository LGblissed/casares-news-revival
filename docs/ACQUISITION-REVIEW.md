# Adquisición, integridad y operación

Trabajo local del 4 de diciembre de 2026 sobre `754af43f174648f17a6026a0d1c7b6d2a5463f4f`. La edición pública capturada se validó contra ese SHA y su digest `926c0747b42efa1ad4f584228f4668ac52eb57a8862ca39809b0c0b8b4e0f328`. GitHub se consultó en modo lectura. El publicador, las pruebas y el replay trabajan en el directorio local. [CI de la base](https://github.com/LGblissed/casares-news-revival/actions/runs/47379307362) · [Pages](https://lgblissed.github.io/casares-news-revival/)

## Qué cambió y por qué

- **Ruta5.** Con los 35.403 bytes de HTML crudo, el parser anterior reconoció cero enlaces y devolvió `Ruta5 listing has no recognizable local article cards`. La causa inmediata fue `./nota/...` en una página con `<base>` del mismo medio. El filtro de texto se aplicaba además en descubrimiento, antes de verificar la nota. El adaptador normaliza solo los enlaces de ese patrón conocido sin adoptar `<base>` arbitrarios. La relevancia usa la sección, la fecha visible, el título, las etiquetas y la sinopsis de la ficha. Una ficha con indicios territoriales contradictorios conserva revisión pendiente. Una sección identificada y explícitamente vacía cuenta como consulta válida. [Sección original](https://noticiasruta5.com/seccion/carlos-casares/) · [Nota 8173](https://noticiasruta5.com/nota/8173/inscripciones-para-las-carreras-del-instituto-superior-de-formacion-docente/)
- **Fechas.** Cinco fichas devolvieron `datePublished` del 4/12 aunque la fecha visible era del 30/11 al 3/12. Para Ruta5 prevalece la entradilla visible. La 8173 muestra 4/12 a las 11:44, mientras su metadata dice 11:58:18. Si la ficha solo muestra el día, se conserva la fecha sin atribuirle una hora. Los `304` mantienen validadores y registros; las RSS vuelven a evaluar títulos o metadatos cambiados. Las fichas de Ruta5 ya conocidas no se vuelven a descargar periódicamente. Hace falta evidencia de correcciones relevantes antes de agregar reconsulta de fichas antiguas.
- **Operación.** La preparación emite por separado la decisión esperada de publicación y el resultado de adquisición. El CLI valida SHA, digest y contenido en la edición descargada antes de informar `verified`. Una advertencia de fuente subsiste en el recibo y en la salida aunque no haya cambios para publicar. Un colector general fallido conserva la edición, registra ambos resultados y devuelve error. Una validación, persistencia o publicación fallida también devuelve error. El checkpoint conserva la última edición pública validada y sus metadatos. El artefacto preparado queda separado hasta que Pages lo sirva y se pueda comprobar.
- **Frecuencia.** Con un intervalo real de 30 minutos, arrancar 5,5 s antes de la hora elegible no obliga a perder el turno. Se espera hasta que venza el mínimo, con un máximo de 60 s de espera dentro del presupuesto del job y solo para fuentes sin backoff. Una invocación adelantada por más de 60 s se difiere. Un ciclo omitido se recupera en la siguiente ejecución elegible. Con intervalos estrictos, jitter y demoras de Actions, un cron de 30 minutos no puede garantizar una consulta por turno. Los tests prueban desvíos, repeticiones, turnos omitidos y `Retry-After`, incluso si cambia la política. El cron y los intervalos de origen se conservan.

## Comparación sin referencias iniciales

Corpus de 20 publicaciones originales del 20/11 al 4/12, con 16 relevantes y 4 controles. Cuatro casos se usaron como calibración, entre ellos la Escuela Técnica del 20/11. Las otras 16 referencias se reservan para evaluación. Se etiquetó sobre enlaces, localidades y fechas de los medios, incluyendo una nota ausente del RSS capturado. Se pasan los mismos cuerpos HTTP a cada revisión desde estado vacío. Los bytes corresponden a cuerpos recibidos, sin cabeceras. Es una observación puntual, sin estimar una tasa de cobertura de producción. [Corpus](../tests/fixtures/acquisition-review.json)

| Medida | `754af43` | Implementación local |
| --- | ---: | ---: |
| Relevantes de calibración | 0/4 | 3/4 |
| Relevantes reservadas | 6/12 | 11/12 |
| Falsos positivos entre los 4 controles | 0 | 0 |
| URLs duplicadas | 0 | 0 |
| Acontecimientos del corpus con enlaces de más de un medio | 0 | 4 |
| Solicitudes del ciclo en frío | 19 | 24 |
| Bytes del ciclo en frío | 1.466.230 | 1.634.708 |
| Solicitudes y bytes de Ruta5 | 2 / 35.735 | 8 / 336.729 |

La Escuela Técnica queda incierta. El texto de esa nota y los metadatos recuperados no identifican el distrito. El padrón oficial acredita la escuela local N.º 1, pero esa denominación se comparte con otros distritos. Para el balneario se registró la denominación respaldada por la ordenanza y se comprobó el homónimo en Punilla. Para patín, `Depor 5` requiere el contexto de `Club Deportivo`; el club genérico solo no alcanza. La final en Agropecuario estaba en la publicación original y fuera del lote RSS capturado. Una final de la Liga Casarense supera la prueba territorial cuando está disponible en el canal. [Escuela Técnica](https://casaresmultimedios.com/dia-de-la-soberania-nacional-se-realizo-el-acto-oficial-en-la-escuela-tecnica/) · [Padrón](https://www.inet.edu.ar/wp-content/uploads/2023/02/01_BUENOS-AIRES.pdf#page=87) · [San Esteban](https://archive.casares.gob.ar/web_casares/fiscal_impositiva/impositiva2023.pdf#page=23) · [Homónimo](https://cordobaturismo.gov.ar/localidades/san-esteban/) · [Patín](https://casareshoy.com.ar/el-club-deportivo-realizo-el-cierre-anual-de-su-escuela-de-patin/) · [Final en Agropecuario](https://casareshoy.com.ar/la-final-del-futbol-local-se-disputara-en-la-cancha-de-agropecuario/)

## Decisión sobre Ruta5

Permanece activa. En ocho checkpoints sucesivos se observaron tres intentos de Ruta5 entre 11:34:39 y 16:46:24 UTC, todos con extracción inválida. Los otros cinco canales tuvieron 19 intentos válidos en esa ventana, según cambios de `lastAttempt`. La causa era reproducible y la sección permitida funcionó al corregirla. En el corpus recuperado, fútbol femenino y el cierre de talleres aparecen solo por Ruta5. Las otras cuatro coincidencias conservaron todos sus enlaces. En la única pareja con hora original comparable, CasaresHoy publicó inscripciones el 3/12 a las 10:50:54 y Ruta5 el 4/12 a las 11:44, hora local. La diferencia de 24 h 53 min no mide latencia de ingestión. La evidencia sigue siendo insuficiente para estimar fiabilidad semanal o frecuencia con la que Ruta5 se adelanta a otra fuente. [Registro de la corrida degradada](https://github.com/LGblissed/casares-news-revival/actions/runs/47379588564/job/145204070962)

Se evaluó el sitemap público permitido por robots. Los 123.633 bytes contienen 194 entradas de varias localidades y la 8173 ya estaba en la sección. Sus fechas de algunas fichas solo expresan medianoche y no resuelven la hora original. No se verificó un RSS específico ni una ganancia incremental que justifique consultar el sitemap como respaldo. Tampoco se incorporó el endpoint de paginación del sitio, una descarga periódica de fichas ni un agrupador de titulares. Para medir rollover hacen falta observaciones sucesivas de cada canal contra una referencia editorial independiente. [Robots](https://noticiasruta5.com/robots.txt) · [Sitemap](https://noticiasruta5.com/sitemap.xml)

## Integridad y reproducción local

La concurrencia existente serializa los workflows de producción. El checkpoint usa un commit Git con el padre leído y un push de avance normal, por lo que una actualización concurrente rechazada detiene el job. La salida que autoriza publicación se escribe después de validar el artefacto y guardar el checkpoint. Un checkpoint parcial o ilegible detiene su uso; un fallo durante una consulta conserva la colección anterior. El chequeo público confirma el contenido y la identidad que se esperaba, aunque un artefacto válido no haya llegado a publicarse. Los cambios operativos quedan fuera del digest. Los candidatos y detalles respetan robots, origen, límites de tamaño, validadores y errores HTTP. El CLI usa reintentos breves para lecturas transitorias, el flujo automático de Pages tras un push y el ID explícito para diagnosticar un run. No vuelve a despachar un LIVE por cada push cuando la adquisición ya está habilitada.

Desde `revival-2026`:

```powershell
python -m unittest discover -s tests -p 'test_*.py'
.\tests\production-cli.ps1
python edition.py build --state .cache/acquisition-review-demo.json
node tests/site.test.mjs
python scripts/replay_acquisition.py .preview/acquisition-raw-20261204/capture.json --engine .preview/production-aa690aa7d01b4caba7d39567d26bbde7/checkout
python scripts/replay_acquisition.py .preview/acquisition-raw-20261204/capture.json
```

Las pruebas usan fixtures incluidos y el mismo punto de entrada PowerShell con GitHub y Pages simulados. Los dos últimos comandos usan la captura local, excluida de Git por contener los cuerpos originales. El CLI admite `-CheckRun` para consultar explícitamente el run de Pages del SHA actual con una sesión personal. El CI de la revisión nueva y su primer ciclo programado quedan por comprobar en producción.

# Consolidación del motor · 4 de diciembre de 2026

## A. Resuelto y verificado

- **Descubrimiento.** El RSS general de CasaresHoy tenía 10 entradas, con la más antigua del 1 de diciembre. El RSS de Deportes devolvió 10 entradas y contenía la final publicada el 24 de noviembre a las 15:06 ART. Es una diferencia comprobada de alcance entre canales. No hay una captura del RSS general del 24 de noviembre que permita confirmar que la nota estuvo allí y salió por rotación. El segundo canal se consulta por lo menos 24 horas después de su intento anterior y solo con respuesta utilizable del primario. Usa sus propios validadores, robots, límite de 128 KiB, reglas territoriales e identidad por URL. Tiene un máximo de una consulta lógica adicional por día, sin abrir detalles de los candidatos secundarios. El primario tiene precedencia si entrega la misma URL. Su falla secundaria conserva la respuesta primaria. [Nota original](https://casareshoy.com.ar/la-final-del-futbol-local-se-disputara-en-la-cancha-de-agropecuario/) · [RSS de Deportes](https://casareshoy.com.ar/category/deportes/feed/)
- **Escuela Técnica.** En el RSS de Locales de Casares Multimedios, la descripción quedaba antes de los participantes. En el mismo documento, el comienzo de `content:encoded` incluye al inspector distrital Marcos Rosenzuaig, entidad que ya existía en el registro territorial. Se analiza ese comienzo solo cuando el resumen de un canal local es incierto, con tope de 1.200 caracteres de texto. Se descarta después de clasificar. El nombre genérico de la escuela por sí solo sigue siendo insuficiente y la prueba de Junín queda excluida. El cambio obliga a releer el RSS pertinente una vez aunque exista un ETag previo. [Original de Casares Multimedios](https://casaresmultimedios.com/dia-de-la-soberania-nacional-se-realizo-el-acto-oficial-en-la-escuela-tecnica/) · [Nota de Casares Online](https://casaresonline.com.ar/dia-de-la-soberania-nacional-se-realizo-el-acto-oficial-en-la-escuela-tecnica/)
- **Planificación.** El cron sigue en `13,43 * * * *`. Se registra el comienzo real de la consulta primaria, que puede ser posterior a la consulta de robots. El plazo usa el mayor entre ese instante y el inicio del intento. El margen de espera existente sigue siendo de 60 s y solo absorbe jitter que permite respetar el mínimo estricto. En prueba, un robots de siete segundos movió el intento siguiente siete segundos y las llamadas al RSS quedaron espaciadas 30 minutos. Un atraso mayor, una cancelación o backoff pueden aumentar el intervalo efectivo. Una caída posterior a una consulta y anterior al checkpoint puede perder su marcador. [Límites del programador de GitHub](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)
- **Integridad.** Las fechas sin hora se mantienen como fechas. El día local futuro se rechaza incluso cerca de medianoche. Se conserva la precedencia de la fecha visible de Ruta5 en una relectura, y sus notas con fecha futura no quedan marcadas para descarte permanente. Los registros, ETag y metadatos secundarios permanecen en el checkpoint. El hash público excluye diagnósticos. Las pruebas ejercen reemplazo local interrumpido, escritura concurrente rechazada sin forzarla, contenido alterado con SHA y digest declarados válidos, y digest esperado que difiere del observado. Se verificó con dobles que PowerShell registra una alerta aislada incluso en un ciclo programado y la distingue del fallo general o de Pages.

### Comparación reproducida desde estado vacío

Corpus de regresión de **20 URL** con publicaciones fechadas entre el 20 de noviembre y el 4 de diciembre de 2026. Tiene 16 pertinentes y cuatro controles ajenos. La primera intervención separó 4 de calibración y 16 de evaluación. La final y la Escuela Técnica se usaron explícitamente para esta etapa, por lo que el resultado de la revisión nueva es de regresión sobre el corpus conocido. Los casos de San Esteban y cierre de patín se mantuvieron y la muestra longitudinal queda separada.

| Revisión | Pertinentes | Falsos positivos / negativos | Duplicados de URL | Solicitudes | Bytes de cuerpo | Pertinentes/solicitud | Pertinentes/MB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `754af43` | 6/16 | 0 / 10 | 0 | 19 | 1.466.230 | 0,32 | 4,09 |
| `855d5a2` | 14/16 | 0 / 2 | 0 | 24 | 1.634.708 | 0,58 | 8,56 |
| Consolidación | 16/16 | 0 / 0 | 0 | 24 | 1.335.899 | 0,67 | 11,98 |

El replay suma el RSS de Deportes contemporáneo a la captura del 4 de diciembre y conserva los otros cuerpos. En la revisión nueva hubo una consulta secundaria de CasaresHoy (+27.393 bytes) y se evitó consultar el HTML de la Escuela Técnica (−326.202 bytes). Respuestas registradas faltantes en la medición final: cero. El ahorro y el alcance se refieren a ese arranque en frío. La muestra de negativos permite afirmar cero falsos positivos **entre los cuatro controles**. Las seis admisiones adicionales de CasaresHoy incluyen la final y cinco notas fuera del corpus etiquetado. La mediana de cinco procesos por revisión, incluyendo el arranque de Python y la lectura de los archivos, fue de 248, 272 y 271 ms en Windows. El costo de transporte real y la latencia programada requieren observaciones posteriores.

Ruta5 conservó sus seis admisiones en este replay. Dos hechos aparecieron solo en Ruta5 dentro del corpus y cuatro estuvieron cubiertos también por otras fuentes. La comparación preserva cada enlace. Su valor marginal en una semana, la regularidad del listado y su ventaja temporal continúan pendientes de medición.

### Reproducción local

```powershell
python -m unittest discover -s tests -p 'test_*.py'
powershell.exe -NoProfile -File .\tests\production-cli.ps1
python edition.py build --state .cache/demo-only.json
node tests/site.test.mjs
python tests/rdf_roundtrip.py
python scripts/replay_acquisition.py .preview/engine-consolidation/replay/capture.json
python scripts/observe_acquisition.py tests/fixtures/acquisition-observation-log.txt --end "2026-12-04T17:00:00Z" --sample tests/fixtures/acquisition-observation-example.json
```

Python aprobó 44 pruebas. Windows PowerShell 5.1 ejecutó el punto de entrada real con diez casos de producción doblados. JavaScript aprobó 13 pruebas. RDFLib 7.6.0 verificó cinco formatos equivalentes. Su segunda prueba, que usa descargas reales del navegador, quedó omitida al bloquearse Chrome. El ejemplo de observación devolvió 1/5 publicados, una ventana vacía verificada y una ventana sin verificar.

El replay histórico usa los cuerpos de trabajo locales de `.preview/engine-consolidation/replay`. Para comparar los tres motores sobre las mismas respuestas, pasar `--engine <checkout>` para cada revisión y la misma ruta de captura. El archivo de URLs del corpus y los tests pequeños son parte del código distribuido. Los cuerpos completos de los medios quedan en la captura local.

## B. Investigado y descartado

| Medio | Canal contrastado | Decisión |
| --- | --- | --- |
| CasaresHoy | Deportes RSS 200, 27.393 B y 10 registros. Índice sitemap 200. | RSS secundario selectivo. El sitemap enumera URLs y modificaciones, con menor contexto para decidir relevancia. |
| Casares Online | Deportes RSS 200, 48.542 B. Índice WP 200 y sitemap alternativo 404. | Dos candidatos extras quedaron inciertos. Seguir con el primario hasta verificar un beneficio editorial y costo comparable. |
| Casares Multimedios | RSS general 200, 84.405 B. WP sitemap sin respuesta utilizable. | Usar el contenido incluido en el RSS de Locales, que recuperó el caso conocido sin otra solicitud. |
| Portal El Toro | Deportes RSS 200, 9.618 B. Dos sitemaps probados 404. | Dos admisiones adicionales por metadatos, incluyendo un hecho con cobertura de otro medio en la captura. Mantenerlo como candidato para la semana de observación, sin otro canal automático en esta entrega. |
| Municipalidad | RSS general 200, 55.073 B. Índice WP 200. | Mantener el recorte de Noticias. Todavía falta demostrar avisos vigentes únicos en un canal alternativo. |
| Ruta5 | `/rss` y `/feed/` 404. El sitemap global capturado era mayor que la sección y no aporta condición territorial suficiente. | Mantener la sección editorial y las alarmas del adaptador. |

FreshRSS aporta la idea de complementar un canal truncado con retención y recuperación acotada. Miniflux separa intervalos por fuente y límites de ejecución. Scrapy registra contadores cerca de la descarga. Media Cloud evalúa la cobertura por corpus, y Osmosfeed demuestra que adquisición y entrega estática pueden compartir acciones existentes. En Casares News esas ideas se traducen en un canal probado, un solo reporte desde logs y un corpus editorial independiente. [FreshRSS](https://github.com/FreshRSS/FreshRSS/blob/edge/docs/en/users/04_Subscriptions.md) · [Miniflux](https://miniflux.app/miniflux.1.html) · [Scrapy](https://docs.scrapy.org/en/latest/topics/stats.html) · [Media Cloud](https://ojs.aaai.org/index.php/ICWSM/article/view/18127) · [Osmosfeed](https://github.com/osmoscraft/osmosfeed)

Se dejó fuera el crawling de archivos completos, la relectura de todas las URL para detectar ediciones tardías y el clustering en producción. En la muestra, una URL duplicada es un error técnico, la repetición editorial puede ser una republicación o una cobertura independiente, y un acto en la misma localidad no implica que sea el mismo hecho. Una corrección posterior que el medio no vuelva a exponer puede escapar a la observación. El costo de resolverlo requiere evidencia longitudinal.

## C. Preparado para observación

El [protocolo de siete días](ACQUISITION-OBSERVATION.md) incluye plantilla, ejemplo reproducible, fuentes predefinidas y cruce de cinco estados. El informe de 24 h, 7 d y 30 d usa logs de Actions, distingue ausencia de datos de ausencia de novedades y enlaza la adquisición con ediciones verificadas por digest y conjunto de IDs. No agrega estado de medición de crecimiento ilimitado ni otro workflow. Los logs pueden expirar. Una demora entre ejecuciones observadas tampoco demuestra por sí sola que GitHub omitió un disparo.

## D. Validación externa pendiente

La consulta pública de solo lectura confirmó `main` y Pages en `754af43f174648f17a6026a0d1c7b6d2a5463f4f`. Para un futuro paso autorizado, ejecutar primero `.\scripts\Activate-Production.ps1 -PrepareOnly`, verificar el resultado local e iniciar la publicación con `.\scripts\Activate-Production.ps1`. Luego usar `-CheckSchedule` para confirmar el ciclo real del SHA y recién allí iniciar el protocolo. Falta CI remoto, despliegue y recolección programada del candidato.

La suite de Chrome local se bloqueó por una solicitud inyectada por Kaspersky. La misma solicitud apareció al navegar un HTML inerte controlado sin scripts. La aserción de aislamiento sigue intacta y la validación completa de navegador queda pendiente del entorno de CI. Ver [errorlog](errorlog.md).

Los cambios de producción están en `edition.py`, `data/sources.json`, `scripts/production.py` y `scripts/Activate-Production.ps1`. El registro y su lectura viven en `scripts/observation_log.py` y `scripts/observe_acquisition.py`. Las pruebas, corpus, plantilla e informes acompañan esos cambios.

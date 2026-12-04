# Casares News — Optimización de la experiencia

Fecha de verificación **4 de diciembre de 2026**. La comparación toma como referencia el código de producción `a2a232e5af3725d8d85c558e0da5c801db0b0e5a` y usa la misma edición de demostración para ambos diseños.

## Qué cambié

| Recorrido | Antes | Ahora |
| --- | --- | --- |
| Abrir el portal en el teléfono | La portada y el destacado aparecían antes de la primera tarjeta. Fable reportó 1070 px hasta esa tarjeta. | El titular más reciente encabeza la lista. La ilustración aprobada conserva su proporción y su crédito bajo el primer bloque de noticias. El navegador solicita la imagen al acercarse a ella. |
| Buscar o buscar por tema | Los controles siempre ocupaban espacio y podían ofrecer filtros incompatibles con la sección. | La búsqueda queda a la vista. **Filtros** abre categoría, medio y orden. **Ciudad → Filtros → Educación** permite consultar oportunidades en tres pasos. **Cultura** abre su propia lista en un paso. |
| Leer y volver | Cada tarjeta ofrecía dos enlaces y volver desde otra sección podía perder los filtros. | La tarjeta móvil ofrece un enlace al artículo y una etiqueta de procedencia. Atrás recupera los filtros, la página y el punto de desplazamiento al volver a una sección visitada. El cambio de sección lleva el foco a su encabezado. |
| Encontrar fecha y procedencia | La tipografía secundaria móvil podía quedar cerca de 11–12,6 px. | El medio y la fecha usan 14 px con el tamaño de texto predeterminado. **Hoy** y **Ayer** acompañan la fecha absoluta en hora argentina. Se conserva la fecha original y su valor semántico. |
| Seguir una edición | La fecha de la edición y los avisos ocupaban espacio en la cabecera móvil. | La fecha de edición queda en el pie. Una edición de respaldo, un problema de conexión o noticias antiguas mantienen su aviso. **Ver nueva edición** permite actualizar en el momento elegido y conserva el titular que se estaba leyendo cuando sigue disponible. |

La navegación móvil usa la anchura y la orientación para elegir una sola composición, con accesos de al menos 44 px en los controles principales. En escritorio siguen la portada con destacado, las tres columnas y los filtros visibles. Las exportaciones continúan dentro de **Datos de la edición**, un apartado cerrado al cargar. Agenda, Servicios, temas claro y oscuro, portada y firma editorial conservan su identidad.

## Evidencia y límites

- **Aprobado localmente.** 25 pruebas de Python y 10 de JavaScript. Cubren la adquisición contextual y la excepción educativa, recuperación HTTP, persistencia, paginación, búsqueda, filtros por sección y términos RDF de los cinco serializadores. La demo contiene 17 publicaciones de respaldo. Se reconstruyeron y auditaron ambos ZIP. Una réplica limpia de la revisión base recibió el commit incremental, y una segunda ejecución conservó el mismo commit. La prueba usó un historial Git real y respuestas simuladas de GitHub.
- **Medido en archivos.** La ilustración aprobada mantiene sus 211.116 bytes. HTML, CSS y JavaScript suman 53.261 bytes en la base y 57.653 bytes en esta revisión, sin compresión. La carga diferida cambia cuándo se piden los bytes de la portada. El ahorro de transferencia inicial y las posiciones en pantalla requieren medición en navegador.
- **Preparado, pendiente de ejecución en navegador.** Comparación de capturas, posición de primera noticia y primera tarjeta, titulares visibles, peso y latencia de laboratorio. La matriz cubre 320, 360, 375, 390, 412, 430, 768, 1366 y 1920 px en ambos temas, orientación horizontal y texto al 200 %. También incluye navegación táctil, regreso desde un enlace original bajo prueba, actualización sin salto, axe, descargas RDF y conexión limitada. Chrome y Edge terminaron con errores de acceso a Crashpad o Mojo y el entorno carece de Playwright y RDFLib. Quedan pendientes las capturas inspeccionadas, la evaluación con lectores de pantalla y dispositivos físicos, y los resultados LCP, CLS e INP. [WCAG 2.2](https://www.w3.org/TR/WCAG22/) · [Web Vitals](https://web.dev/articles/vitals)
- **Adquisición.** El ensayo con respuestas reproducibles vuelve a incorporar los seis casos de Ruta5. Su sección pública y la nota de ACCUDI se pudieron consultar por separado. Los seis intentos HTTP directos del motor quedaron bloqueados durante la consulta de `robots.txt`, y la comprobación de Pages tampoco obtuvo datos. Las consultas de WordPress REST no dieron respuestas utilizables para comparar cobertura o fiabilidad. Conservé los canales y el intervalo de 30 minutos. Sigue pendiente confirmar qué registros llegan de Ruta5 a una edición pública mediante un ciclo programado. [Sección Carlos Casares de Ruta5](https://noticiasruta5.com/seccion/carlos-casares/) · [Nota de ACCUDI](https://noticiasruta5.com/nota/8162/accudi-realizara-un-taller-navideno-gratuito-para-ninos-y-ninas/) · [Contrato REST de WordPress](https://developer.wordpress.org/rest-api/reference/posts/)
- **Producción.** La ejecución de `-CheckSchedule` desde la terminal personal confirmó 13 noticias adquiridas en los últimos siete días en Pages, siete de CasaresHoy, dos de Casares Online y cuatro de Portal El Toro. La referencia registra CI y LIVE manual aprobados. Falta evidencia de una ejecución programada en la revisión base. [CI de referencia](https://github.com/LGblissed/casares-news-revival/actions/runs/47326251289) · [LIVE de referencia](https://github.com/LGblissed/casares-news-revival/actions/runs/47326366270)

## Repetir la comparación desde Windows

Desde `revival-2026`, con Chrome, Git, Python y Node.js instalados, usá la copia de referencia local si está disponible. El verificador sirve sus archivos estáticos con la misma edición que usa la revisión nueva.

```powershell
$base = '.preview\production-06a9fa80d016472e8ed596b6aa74d5c8\checkout\site'
if (-not (Test-Path -LiteralPath $base)) {
    git clone https://github.com/LGblissed/casares-news-revival.git .preview/ux-baseline
    git -C .preview/ux-baseline checkout --detach a2a232e5af3725d8d85c558e0da5c801db0b0e5a
    $base = '.preview\ux-baseline\site'
}
$env:CASARES_BASELINE_SITE = (Resolve-Path -LiteralPath $base).Path
python scripts/readiness.py --browser-channel chrome
```

El directorio `.preview/readiness/<ejecución>/browser/` recibe las capturas iniciales `baseline-*-first-screen.png` y `revival-*-first-screen.png`, los informes de axe, `responsive-matrix.json` y `slow-connection.json`. Las mediciones de ese proceso son de laboratorio. La revisión visual y táctil en Chrome, Samsung Internet y Safari físicos se hace abriendo la demo en el dispositivo.

Desde la raíz del proyecto, `.\revival-2026\scripts\Activate-Production.ps1 -PrepareOnly` prepara el commit incremental sin publicarlo. Una vez aprobada la revisión, el mismo script sin el parámetro puede iniciar la publicación. El modo `-CheckSchedule` verifica después el ciclo automático.

## Qué significa `Automatic collection: pending`

El chequeo exige una ejecución `schedule` de Pages sobre la revisión verificada de `main`, creada después de que terminó CI. Un LIVE manual puede dejar noticias en Pages aunque GitHub todavía no haya creado esa ejecución. La consulta desde PowerShell personal confirmó que el workflow está activo, `CASARES_LIVE=true` y el repositorio registra cero ejecuciones `schedule`. La próxima publicación cambia el cron a los minutos 13 y 43 UTC para intentar registrar de nuevo el disparador cada 30 minutos. La confirmación requiere una ejecución programada en GitHub. [Documentación de GitHub Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

Actualicé `-CheckSchedule` para informar si Pages está deshabilitado, si falta `CASARES_LIVE=true`, si GitHub muestra una ejecución de otra revisión o anterior al CI, o si el workflow corrió pero quedó sin confirmación de la etapa de adquisición. El chequeo solo consulta GitHub y Pages.

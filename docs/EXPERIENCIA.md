# Casares News · Integración visual final

4 de diciembre de 2026. Pages sigue en `e4236ae6d409b6a7ff5deacd8822b902de23ce0b` según el último despliegue confirmado. `main` recibió Mesas Temáticas en `6eeb3ed034b0ada88f86dc5da2231f02bd552b8c`. Su CI frenó el despliegue por el peso inicial en mobile. La corrección incremental parte de ese commit. [CI de la integración](https://github.com/LGblissed/casares-news-revival/actions/runs/47372534213/job/145178938499) · [Último LIVE confirmado](https://github.com/LGblissed/casares-news-revival/actions/runs/47366878573)

## Escritorio

- El laboratorio `Casares-News-Desktop-Mesas-Final-v2.html` aporta la cabecera fija al desplazarse, la lupa ornamental, la portada panorámica, la paleta de ambos temas y las proporciones de las mesas. Se conservan la ilustración y los enlaces originales. Georgia y Segoe UI aplican las alternativas de sistema de la referencia y evitan nuevas solicitudes de tipografías.
- Últimas muestra el primer artículo de la edición, cuatro en la Mesa central y el resto por temas. Cada mesa presenta hasta cuatro inicialmente y permite expandir el resto. Las categorías generales y futuras van a Municipio, Salud & Campo. Los registros mantienen su orden cronológico dentro de cada mesa. Cada artículo se representa una vez.
- Los chips, la búsqueda de cabecera y los selectores usan el estado de producción. El diálogo busca en toda la edición y ofrece accesos a las coincidencias de Agenda y Servicios. Enter aplica la consulta de titulares al listado paginado. Esc cierra el diálogo. La navegación conserva historial, filtros y posición de lectura. Las nuevas ediciones siguen requiriendo confirmación del lector.
- Las fechas usan `es-AR` y `America/Argentina/Buenos_Aires`. Se muestra la hora cuando está presente en origen, el año si es distinto del actual en Argentina y la fecha completa al consultar el elemento `time`. La fecha de edición procede de la publicación o del respaldo identificado en los datos. Se conservan las fuentes, los cinco formatos RDF, la autoría y la edición histórica.

## Evidencia de verificación

| Verificación | Resultado |
| --- | --- |
| Motor Python y modelo JavaScript | 25 pruebas de Python y 13 de JavaScript aprobadas. La generación conservó 17 registros. Las pruebas de mesas cubren ediciones de 0 a 150 registros, distribución desequilibrada y categorías futuras. |
| Integridad | Igualdad de los 17 pares ID y URL en la edición congelada y en la presentación completa de escritorio. Los cinco serializadores de JavaScript aprobaron. |
| Chromium embebido 150 en Windows | Los siete tamaños que usan el diseño móvil coincidieron con la base en ambos temas en la geometría medida. A 320 × 568 el titular dejó 47,91 px sobre la barra. Se midieron seis tamaños de escritorio y uno de tablet en ambos temas. La portada de referencia y la integración tienen un marco de 358 px de alto con 336 px interiores. A 1440 px ambas tienen 1292 px de ancho. El aviso de respaldo añade altura a la introducción de la demo. |
| Interacción DOM con el módulo real | 246 comprobaciones aprobadas en 12 perfiles de escritorio. Se ejercitaron las ediciones de 0, 1, 2, 4, 5 y 17 noticias en ambos temas, la expansión, filtros, diálogo, paginación, Servicios y aceptación de una edición nueva. |
| Red y recursos | Con la misma edición y el favicon, los archivos iniciales de mobile suman 305.034 bytes en Pages, 317.717 en `6eeb3ed` y 304.603 en la corrección local. El CI de `6eeb3ed` midió 317.792 bytes. La corrección deja 2.597 bytes de margen frente a 307.200 en la prueba de archivos. El HTML y los controladores exclusivos de escritorio viven en su módulo bajo demanda. Los cinco formatos RDF cargan su módulo al descargar. |
| Distribución | Los 56 archivos del código compararon byte por byte con el checkout. El lanzador de la demo extraída sirvió por HTTP la edición, los recursos nuevos y la misma copia del ZIP de código. La preparación local comprueba la ascendencia, las rutas afectadas y la reanudación. |
| Playwright, axe, RDFLib y CI | La suite y la recolección de evidencia están preparadas. Los bloqueos locales y los pasos de reproducción están en [errorlog.md](errorlog.md). La revisión requiere su propio CI. |

## Verificación y preparación en PowerShell personal

Ejecutar desde la raíz de `CasaresNews`. La comparación opcional utiliza los recursos del checkout publicado y la misma edición generada para ambas páginas.

```powershell
Set-Location .\revival-2026
$env:CASARES_BASELINE_SITE = (Resolve-Path '.preview\production-e37b1c2dd2c0446a89f2c3bfc150d7f6\checkout\site').Path
python -m pip install -r tests/requirements.txt
npm.cmd install --ignore-scripts --omit=optional --no-package-lock
python scripts/readiness.py --offline --browser-channel chrome
Remove-Item Env:CASARES_BASELINE_SITE
.\scripts\Activate-Production.ps1 -PrepareOnly
```

La comparación puede ejecutarse sin `CASARES_BASELINE_SITE` si no está disponible ese checkout. El navegador registra resultados y capturas en `.preview/screenshots/` o en el directorio indicado por el verificador. GitHub Actions conserva `browser-evidence` si alguna prueba falla.

Después de la aprobación, ejecutar `.\scripts\Activate-Production.ps1` desde `revival-2026`. El publicador usa una clonación limpia de `main`, compara las rutas contra `6eeb3ed`, audita los archivos y espera el CI del commit antes de verificar la edición pública. Un cambio ajeno en una ruta afectada requiere conservar y conciliar ambos cambios.

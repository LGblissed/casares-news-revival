# Casares News — Bento Cívico e Identidad Casarense

Verificación del 4 de diciembre de 2026. La referencia visual es el laboratorio móvil v2. La comparación del código y la edición congelada usa el candidato local anterior `1c6e5964a3ff218f675789dc7a03c30766927aa8`. La última revisión pública confirmada en el registro local es `a2a232e5af3725d8d85c558e0da5c801db0b0e5a`. El proxy del entorno impidió consultar nuevamente la revisión pública.

## Integración móvil

- **Bento Cívico.** La cabecera integra marca, lugar y fecha de edición. La introducción reúne búsqueda, filtros, categorías desplazables y tres módulos calculados a partir de la edición. Los módulos cuentan titulares de la edición, actividades próximas de la agenda y fuentes distintas representadas en las noticias. El acceso a Agenda abre el período Próximas.
- **Portada.** El primer titular de Últimas en el orden cronológico predeterminado queda sobre la ilustración aprobada. La superficie enlaza a la publicación original y muestra categoría, medio, fecha y crédito editorial. Se solicita una sola imagen local, al decidir mostrar la portada. La búsqueda, los filtros y el orden ascendente muestran directamente el listado. Los accesos directos a otras secciones omiten la solicitud de la portada.
- **Identidad Casarense.** El listado continúa en una sola columna con separadores, titulares completos y categorías diferenciadas por nombre y color. La paleta cálida de Girasol y sus verdes oliva de modo oscuro comparten los radios, la escala y el ritmo de los módulos Bento. La navegación inferior mantiene seis secciones. Las etiquetas ampliadas pueden recorrerse horizontalmente dentro de la barra.
- **Integridad.** La fila de categorías usa los valores del selector existente. La portada ocupa el primer lugar de la presentación. El filtro, los datos de edición y las exportaciones conservan el conjunto original. Se reutilizan la agenda, la navegación Atrás, las preferencias de tema, los avisos y la actualización optativa. La estética toma los colores, proporciones y jerarquías del laboratorio. Usa las tipografías del sistema y los recursos existentes del portal.

## Resultados y alcance de la evidencia

| Verificación | Resultado |
| --- | --- |
| Pruebas existentes antes y después | 25 de Python y 10 de JavaScript aprobadas en ambas revisiones, incluidos los cinco serializadores. |
| Edición congelada | `news.json` idéntico byte por byte. Mismos 17 pares de identificador y URL, con seis fuentes representadas. |
| Flujo de la interfaz | Cuatro escenarios aprobados con el módulo real `app.mjs` y dobles de DOM. Cubren edición completa, acceso directo a Ciudad, edición unitaria y vacía. La edición completa recorrió cada par de ID y URL una sola vez después de paginar. |
| Peso de los archivos | HTML, CSS y JavaScript pasan de 57.653 a 67.600 bytes sin compresión. El WebP aprobado conserva exactamente sus 211.116 bytes. |
| Contraste calculado sobre los colores CSS | En los textos y las categorías comprobados, los mínimos son 5,94:1 en claro y 8,22:1 en oscuro. Con el fondo más claro previsto bajo el degradado de la portada, el mínimo calculado es 5,63:1. Esta comprobación abarca los colores indicados. [WCAG 2.2, contraste mínimo](https://www.w3.org/TR/WCAG22/#contrast-minimum) |
| Navegador, accesibilidad y rendimiento | Chrome falló al iniciar por permisos de Crashpad y Mojo. Playwright y RDFLib faltan en este entorno. Quedan pendientes la ejecución de axe y las descargas RDF, las capturas inspeccionadas, la comparación de píxeles en escritorio, las métricas de carga e interacción y la prueba táctil en dispositivos físicos. |

## Repetir la revisión visual

Desde `revival-2026`, en PowerShell personal con Chrome, Git, Python y Node.js. La comparación usa la misma edición de respaldo para ambos sitios. Si la réplica del candidato anterior sigue en el equipo, se toma de allí. En otra computadora se puede usar la última revisión pública conocida como referencia alternativa.

```powershell
$previous = Get-ChildItem ../.preview -Directory -Filter 'cron-release-integration-*' -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($previous) {
    $record = Get-Content -Raw -LiteralPath (Join-Path $previous.FullName 'verification.json') | ConvertFrom-Json
    $env:CASARES_BASELINE_SITE = (Join-Path $record.checkoutPath 'site')
} else {
    if (-not (Test-Path .preview/mobile-baseline/.git)) {
        git clone https://github.com/LGblissed/casares-news-revival.git .preview/mobile-baseline
    }
    git -C .preview/mobile-baseline checkout --detach a2a232e5af3725d8d85c558e0da5c801db0b0e5a
    $env:CASARES_BASELINE_SITE = (Resolve-Path .preview/mobile-baseline/site).Path
}
python scripts/readiness.py --browser-channel chrome
```

El verificador guarda en `.preview/readiness/<ejecución>/browser/` capturas en ambos temas de introducción, portada, lectura, filtros, barra inferior, Agenda, Servicios y pie. También genera la comparación de escritorio, la matriz de anchuras y orientación, la prueba con texto ampliado y la simulación de conexión limitada. La prueba de zoom reproduce el viewport CSS y la densidad de 200 %. Las mediciones de interacción y carga son de laboratorio.

## Preparación incremental

Desde la raíz del proyecto, `.\revival-2026\scripts\Activate-Production.ps1 -PrepareOnly` prepara el commit sin publicar. El script admite la revisión base y los archivos idénticos al candidato anterior auditado. Si la base pública todavía tiene cambios previos pendientes, los prepara en un commit separado de la integración móvil. Tras la aprobación, el mismo script sin el parámetro publica incrementalmente y verifica CI y Pages.

El cron `13,43 * * * *` pertenece a la corrección operativa anterior. Esta integración conserva el archivo del workflow byte por byte respecto del candidato local de referencia. El último diagnóstico de PowerShell personal registró el workflow activo, `CASARES_LIVE=true` y cero ejecuciones `schedule` antes de publicar ese cambio. La operación autónoma se verifica con `-CheckSchedule` cuando aparezca una ejecución programada. [Documentación de GitHub Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

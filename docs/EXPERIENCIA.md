# Casares News — Bento Cívico e Identidad Casarense

Verificación del 4 de diciembre de 2026. La referencia visual es el laboratorio móvil v2. La integración móvil llegó a `main` en `6b870c1df1be30a4d5f46d18b65d5913b6dffd91`. El registro local de publicación confirma que CI falló antes de desplegar esa revisión. La última edición de Pages confirmada localmente corresponde a `a2a232e5af3725d8d85c558e0da5c801db0b0e5a`.

## Corrección del primer pantallazo

El run falló en la matriz responsive al exigir un titular completo sobre la barra inferior. El ciclo anterior escribía `responsive-matrix.json` después de recorrer todos los perfiles. El sandbox bloqueó el acceso al artefacto remoto. Reproduje el fallo con la misma edición y CSS del commit de `main` a **320 × 568 en claro**, el primer perfil de la matriz. La prueba local en Chromium 150 embebido se ejecutó en un `iframe` con y sin espacio reservado para una barra de desplazamiento. [CI fallido](https://github.com/LGblissed/casares-news-revival/actions/runs/47360126968/job/145135087268) · [Artefactos del run](https://github.com/LGblissed/casares-news-revival/actions/runs/47360126968)

| Perfil medido | Borde inferior del titular antes | Borde inferior después | Inicio de la barra | Titulares completos antes → después |
| --- | ---: | ---: | ---: | ---: |
| 320 × 568, ambos temas, sin espacio para la barra de desplazamiento | 511,70 px | 484,09 px | 504 px | 0 → 1 |
| 320 × 568, ambos temas, con espacio para la barra de desplazamiento | 509,31 px | 484,09 px | 504 px | 0 → 1 |
| 390 × 844, ambos temas | 511,70 px | 511,70 px | 780 px | 2 → 2 |

El espacio de la cabecera, los filtros, las categorías y los módulos se suma a la altura mínima de 205 px de la portada. A 320 × 568 la barra tapaba el final del titular. La corrección reduce márgenes, relleno y altura mínima de la portada únicamente en orientación vertical con hasta 440 px de ancho y 680 px de alto. A 568 px de altura, la altura mínima calculada pasa de 205 a 170,4 px. Se mantienen el tamaño de letra, las áreas táctiles y el flujo natural de titulares largos. Las posiciones de portada, lista y titulares en 768, 1366 y 1920 px coincidieron en las mediciones antes y después.

En todo perfil móvil de la matriz, la portada debe mostrar su titular completo. En ambos perfiles de 390 × 844, táctil y con puntero de escritorio, también debe caber el primer titular del listado. La nueva prueba registra anchura, altura, tema, geometría de la introducción y de ambos titulares, y posición de la barra antes de interrumpir el CI. Guarda capturas de las combinaciones fallidas y continúa para detectar otras.

La corrida de `ee196cc` confirmó el recorte a 320 × 568 en ambos temas. Según la evidencia del run, el titular llegaba a 509,84 px y la barra empezaba en 504 px. El segundo ajuste recupera 28 px en la variante más corta a tamaño de texto predeterminado. La prueba exige ahora 10 px de margen en ese perfil y comprueba que un titular de 251 caracteres se puede leer completo al desplazar. La medición posterior en Chromium embebido dio 47,91 px de margen con el titular de la edición. La corrida completa con Chrome de CI queda pendiente. [Run `47364257079`](https://github.com/LGblissed/casares-news-revival/actions/runs/47364257079)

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
| Peso de los archivos | La corrección añade 567 bytes de CSS sin compresión. HTML, CSS y JavaScript suman 68.167 bytes. El WebP aprobado conserva exactamente sus 211.116 bytes. |
| Contraste calculado sobre los colores CSS | En los textos y las categorías comprobados, los mínimos son 5,94:1 en claro y 8,22:1 en oscuro. Con el fondo más claro previsto bajo el degradado de la portada, el mínimo calculado es 5,63:1. Esta comprobación abarca los colores indicados. [WCAG 2.2, contraste mínimo](https://www.w3.org/TR/WCAG22/#contrast-minimum) |
| Navegador, accesibilidad y rendimiento | El sondeo local registró 32 perfiles de diseño en Chromium embebido, 16 antes y 16 después. El navegador de CI y la inspección de sus capturas siguen pendientes. El Chrome del sandbox falla por permisos de Crashpad y Mojo y faltan Playwright y RDFLib. |

## Repetir la revisión visual

Desde `revival-2026`, en PowerShell personal con Chrome, Git, Python y Node.js. Este diagnóstico carga la misma edición de respaldo en el commit que falló y en la corrección. Usa la clonación exacta que dejó el publicador.

```powershell
$env:CASARES_BASELINE_SITE = (Resolve-Path '.preview/production-67d6e0e7114d467187600d35e57adfc6/checkout/site').Path
$env:CASARES_BROWSER_CHANNEL = 'chrome'
$env:CASARES_RESPONSIVE_ONLY = '1'
python edition.py build --state .cache/responsive-reproduction.json
npm.cmd install --ignore-scripts --omit=optional --no-package-lock
node tests/browser.mjs
Remove-Item Env:CASARES_RESPONSIVE_ONLY
```

El diagnóstico guarda `responsive-matrix-baseline.json`, `responsive-matrix.json` y las capturas de fallos bajo `.preview/screenshots/`. Para la revisión completa, `python scripts/readiness.py --browser-channel chrome` incluye también accesibilidad, descargas RDF, capturas de escritorio y simulación de conexión limitada. En otra computadora se puede clonar `main`, abrir la copia en `ee196cc` y apuntar `CASARES_BASELINE_SITE` a su carpeta `site`.

## Preparación incremental

Desde la raíz del proyecto, `.\revival-2026\scripts\Activate-Production.ps1 -PrepareOnly` prepara un commit sobre `ee196cc` o un descendiente que conserve los archivos de la corrección. El alcance incluye el CSS móvil, las pruebas, el informe y el publicador. Tras la aprobación, el mismo script sin el parámetro publica incrementalmente y verifica CI y Pages.

El cron `13,43 * * * *` pertenece a la corrección operativa anterior. Esta integración conserva el archivo del workflow byte por byte respecto del candidato local de referencia. El último diagnóstico de PowerShell personal registró el workflow activo, `CASARES_LIVE=true` y cero ejecuciones `schedule` antes de publicar ese cambio. La operación autónoma se verifica con `-CheckSchedule` cuando aparezca una ejecución programada. [Documentación de GitHub Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

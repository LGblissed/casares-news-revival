# Registro de incidencias · Mesas Temáticas

Fecha de la revisión: 2026-12-04. Base `e4236ae6d409b6a7ff5deacd8822b902de23ce0b`. La revisión local aplica Mesas Temáticas sobre esa base. Los comandos se ejecutan desde `revival-2026`, salvo indicación distinta.

## CN-DESK-01 · Bloqueado · Severidad media · Lectura remota de la revisión

- Comando: `curl.exe -fsS --connect-timeout 4 'https://api.github.com/repos/LGblissed/casares-news-revival/commits/main'`.
- Esperado: obtener el SHA vigente desde GitHub antes de preparar la publicación.
- Observado: `curl: (7) Failed to connect to api.github.com:443 over proxy 127.0.0.1 after 0 ms: Could not connect to server`.
- Causa: la conexión HTTPS a GitHub está bloqueada por el proxy del entorno. Se cotejaron el SHA del checkout y el recibo de la última publicación de la terminal personal. Ambos identifican `e4236ae`. En terminal personal, `gh api repos/LGblissed/casares-news-revival/git/ref/heads/main --jq .object.sha` permite verificar avances. `scripts/Activate-Production.ps1` comprueba la ascendencia y los archivos afectados al clonar `main`.
- Evidencia: [CI de la base](https://github.com/LGblissed/casares-news-revival/actions/runs/47366669172) · [LIVE de la base](https://github.com/LGblissed/casares-news-revival/actions/runs/47366878573).

## CN-DESK-02 · Bloqueado · Severidad alta para el cierre · Chromium, capturas, axe y RDFLib

- Entorno: Windows, Windows PowerShell, Node 24.14.0, Python 3.14.3, Chrome 158.0.8127.91. La edición de respaldo contiene 17 noticias. `tests/browser.mjs` cubre ambas paletas, escritorio, perfiles móviles, teclado y descargas. `tests/rdf_roundtrip.py:9` importa RDFLib.
- Comandos: `python scripts/readiness.py --offline --browser-channel chrome`, `python tests/rdf_roundtrip.py` y el arranque directo siguiente.

```powershell
$chrome = 'C:/Program Files/Google/Chrome/Application/chrome.exe'
$profile = Join-Path (Get-Location) '.preview/desktop-chrome-check'
& $chrome --headless --no-first-run "--user-data-dir=$profile" --dump-dom 'about:blank'
```

- Esperado: Chrome inicia, Playwright prueba ambos diseños, axe registra las incidencias y RDFLib vuelve a abrir los cinco formatos.
- Observado: `ModuleNotFoundError: No module named 'rdflib'`. El verificador marcó navegador, RDF y descargas como bloqueados. `npm.cmd cache ls playwright` y `python -m pip cache list rdflib` no encontraron los paquetes locales.

```text
[ERROR:third_party\crashpad\crashpad\util\win\registration_protocol_win.cc:108] CreateFile: Access is denied. (0x5)
[FATAL:mojo\public\cpp\platform\platform_channel.cc:112] Check failed: . : Access is denied. (0x5)
[ERROR:third_party\crashpad\crashpad\client\crashpad_client_win.cc:145] crash server failed to launch, self-terminating
```

- Causa: el arranque directo falla al acceder a los canales de procesos en el sandbox. El sondeo alternativo en Chromium embebido 150.0.7871.287 obtuvo geometría, colores y resultados de interacción DOM. DevTools devolvió `Timed out: Runtime.evaluate` y `Timed out: Page.enable`. Las capturas del origen de navegador en OBS quedaron negras, también con aceleración de navegador desactivada en el perfil temporal. Se descartaron esas imágenes. Las capturas comparativas, el tacto Playwright, zoom y lector de pantalla requieren navegador personal o el CI.
- Evidencia: `.preview/readiness/20261204T155630513680Z/report.json` y `load-rdflib.log`. Para repetir la suite y obtener descargas y capturas, seguir [EXPERIENCIA.md](EXPERIENCIA.md). Para capturar fallos, el CI conserva `browser-evidence`. El ensayo comparativo puede utilizar `CASARES_BASELINE_SITE` con los archivos del commit base.
- Riesgo restante: falta comprobar en la revisión final el recorrido completo de Playwright, los contrastes de axe, la comparación de imágenes y la lectura de las cinco descargas con RDFLib.

## CN-DESK-03 · Resuelto · Severidad baja · Ejecución de pruebas JavaScript

- Comando inicial: `node --test tests/site.test.mjs`. Resultado: `Error: spawn EPERM`, `errno: -4048`, `code: 'EPERM'`, `syscall: 'spawn'`, `ChildProcess.spawn (node:internal/child_process:421:11)`.
- Causa: Node intenta iniciar un subproceso en el modo `--test`. `node tests/site.test.mjs` ejecutó el mismo archivo en el proceso actual y aprobó 12 pruebas. Este es también el comando existente de CI.

## CN-DESK-04 · Resuelto · Severidad baja · Aserciones del sondeo de escritorio

- Perfiles: 1366 × 768 en claro y oscuro; fixture de respaldo con 0 y 17 noticias. Diagnóstico del navegador embebido `desktop-flow.mjs`.
- Resultado inicial: `cover fits` falló en la edición vacía porque la portada correcta estaba oculta. `combined filter fits` comparaba el texto con `Casares Hoy` y el registro oficial de la fuente dice `CasaresHoy`.
- Corrección: el caso de cero noticias exige portada oculta y la comprobación del filtro utiliza el nombre exacto de la fuente de la edición. La repetición aprobó las 246 comprobaciones en las 12 combinaciones de tamaño de edición y tema.

## CN-DESK-05 · Resuelto con transporte local de prueba · Severidad media · Preparación incremental

- Reproducción: `git clone --bare --single-branch --branch main $reference $bare` con el checkout local limpio de `e4236ae` en `$reference` y un destino nuevo en `.preview`.
- Esperado: crear una copia de prueba para ensayar `scripts/Activate-Production.ps1 -PrepareOnly`.
- Observado: `sh.exe: *** fatal error - couldn't create signal pipe, Win32 error 5` y `fatal: Could not read from remote repository.` El clon de transporte dispara el intérprete de Git for Windows y el sandbox bloquea su canal. Un primer doble de clonación también devolvió `Cannot bind argument to parameter 'LiteralPath' because it is null`; se corrigió el alcance de la ruta en el doble.
- Verificación: se ejecuta el publicador con acceso simulado a la identidad y una copia del árbol limpio con su historial Git. Las etapas de ascendencia, selección, auditoría, staging y commit usan Git real. El control `git diff --check` exige `-c core.whitespace=cr-at-eol` para conservar el CRLF que ya trae `tests/site.test.mjs`. La prueba verifica reanudación con el candidato como `main` local. El acceso autenticado y la publicación remota corresponden al entorno personal.

## CN-DESK-06 · Resuelto · Severidad baja · Verificador local de archivos de entrega

- Comando y entrada: `python .preview/verify-desktop-archives.py $root $baseline $checkout $package $proof $baseSha $candidateSha` con los ZIP creados por la auditoría. Entorno Windows y Python 3.14.3.
- Resultado inicial: `JSONDecodeError: Expecting value: line 1 column 1 (char 0)` al leer el recibo UTF-16 de Windows PowerShell, conteo incorrecto al elegir el paquete anterior de un directorio temporal y `UnicodeDecodeError: 'utf-8' codec can't decode byte 0xe1` al leer la salida del lanzador.
- Corrección y verificación: se pasó el SHA como parámetro, se seleccionó el paquete de la ejecución actual y se extrajo la URL ASCII de la salida en bytes. Se verificaron CRC, 56 archivos de código contra el checkout y la igualdad entre el ZIP de código y la copia dentro de la demo. El lanzador de la demo extraída sirvió los archivos verificados por HTTP en `127.0.0.1`.

## CN-DESK-07 · Resuelto en CI · Severidad alta · Presupuesto móvil

- Revisión `6eeb3ed034b0ada88f86dc5da2231f02bd552b8c`. GitHub Actions, `node tests/browser.mjs`, `measurePage("revival-mobile", ...)`, 390 × 844, claro, edición DEMO. La medición informada fue `317792` contra un límite de `307200` bytes. El CI detuvo el despliegue. [Job](https://github.com/LGblissed/casares-news-revival/actions/runs/47372534213/job/145178938499) · [Artefacto](https://github.com/LGblissed/casares-news-revival/actions/runs/47372534213/artifacts/15860351070)
- Acceso al JSON del artefacto bloqueado. `gh api 'repos/LGblissed/casares-news-revival/actions/artifacts/15860351070' --jq '{name,expired}'` devolvió `proxyconnect tcp: dial tcp 127.0.0.1:9: connectex: No connection could be made because the target machine actively refused it.` Se compararon los checkouts locales exactos usando la misma edición de 17 noticias y conservando el favicon de 14.275 bytes en la suma. La comparación reproduce 317.717 bytes. La diferencia de 75 bytes con CI queda sin atribuir.
- Causa: `app.mjs` sumó 8.774 bytes, `index.html` 3.832 y `style.css` 77. El JavaScript y la hoja de estilo exclusivos de escritorio ya tenían carga condicional. En la verificación anterior se excluyó el favicon del cálculo manual y se sobrestimó el margen disponible. La configuración de tests conserva 300 KiB.
- Corrección: el módulo que se importa exclusivamente en escritorio crea su propio HTML y maneja la búsqueda global y los controles particulares. `semantic.mjs` se importa al solicitar una descarga. Una prueba de archivos suma el favicon; la prueba de navegador comprueba las solicitudes y registra los recursos en la aserción de presupuesto. `python edition.py build --state .cache/mobile-budget.json` y `node tests/site.test.mjs` verifican 304.603 bytes en el arranque móvil reconstruido. El CI del candidato requiere una ejecución nueva.
- Chromium embebido 150.0.7871.287 confirmó las solicitudes con la misma edición en las tres revisiones. En 320 × 568, 390 × 844 y 844 × 390, ambos temas, la geometría de la corrección coincidió con Pages. La prueba midió 290.383 bytes iniciales en los marcos de prueba, que omiten el favicon e incluyen 55 bytes del script de diagnóstico en el HTML. Se verificaron también la solicitud diferida de RDF, el Blob JSON-LD, la portada y la búsqueda global en escritorio. Esta ejecución no sustituye Chrome de GitHub Actions.
- El CI de `7fd1760` midió 304.678 bytes en mobile. El margen fue de 2.522 bytes. [CI](https://github.com/LGblissed/casares-news-revival/actions/runs/47374435201/job/145185661891)

## CN-DESK-08 · Resuelto en CI y Pages · Severidad media · Escape en búsqueda de escritorio

- Revisión `7fd176016b779a7f598faccfb6710dbc5d3326b2`. CI en Chromium con `node tests/browser.mjs`, `verifyDesktopMesas`, 1440 × 900 en claro y oscuro, edición DEMO. Desde Servicios, abrir la búsqueda con Ctrl+K, escribir `fUtBoL` y pulsar Escape una vez. El resultado esperado es que el diálogo cierre y el foco vuelva al botón Buscar. El CI encontró resultados y Escape limpió el campo mientras el diálogo quedó abierto. Falló `assert.ok(await dialog.isHidden(), diagnostic)`. [Job](https://github.com/LGblissed/casares-news-revival/actions/runs/47374435201/job/145185661891) · [Capturas](https://github.com/LGblissed/casares-news-revival/actions/runs/47374435201/artifacts/15860462630)
- El campo `input[type=search]` puede consumir Escape para limpiar su valor, de modo que confiar en el cierre nativo del diálogo depende del comportamiento del navegador. `site/assets/desktop.mjs`, `createDesktopView`, intercepta Escape dentro del diálogo cuando está abierto y usa el mismo cierre que el botón Esc. Se cancela la acción predeterminada y el foco se devuelve al botón Buscar. Enter sigue aplicando la consulta a la lista principal.
- La prueba conserva la exigencia de un solo Escape con el campo lleno y añade las comprobaciones del foco y del botón Esc en ambos temas. El proxy impidió descargar el artefacto remoto desde este entorno. El CI del nuevo commit queda pendiente.
- Verificación local en Windows, Chromium embebido 150.0.7871.287, 1440 × 900 claro y oscuro. Con la misma edición, el evento DOM sintético `Escape` dejó abierto el diálogo de la base. La corrección lo cerró, preservó `fUtBoL` y devolvió el foco a `desktop-search`. El botón Esc devolvió el mismo foco. Enter mantuvo dos coincidencias y enfocó `search`. La prueba de inyección de teclado del origen de navegador no registró un evento nativo. La cobertura de la pulsación nativa corresponde al recorrido Playwright añadido al CI.
- La revisión `754af43` aprobó el CI y la verificación de Pages. [CI](https://github.com/LGblissed/casares-news-revival/actions/runs/47379307362) · [Pages](https://github.com/LGblissed/casares-news-revival/actions/runs/47379578651/job/145203867771)

## CN-OPS-01 · Corregido localmente · Severidad media · Resultado del publicador

- Fecha 2026-12-04. Revisión `754af43f174648f17a6026a0d1c7b6d2a5463f4f`, PowerShell en Windows. La ejecución personal de `.\revival-2026\scripts\Activate-Production.ps1` dejó un recibo con CI verde y `live finished with failure.` La corrida manual posterior indicó `Publish required: False` y alertó por el tercer fallo consecutivo de Ruta5 al reconocer tarjetas locales. [Corrida manual](https://github.com/LGblissed/casares-news-revival/actions/runs/47379588564/job/145204070962)
- Causa en el publicador: `Wait-Run` trataba toda conclusión roja del workflow como una excepción anterior a `Check-Production`. Así omitía el resultado de Pages aunque esa revisión ya estuviera publicada.
- Corrección: `Check-Production` informa la revisión que confirma en vivo. `Report-LiveFailure` reconoce un incidente de monitoreo únicamente si la adquisición terminó correctamente y el único job fallido fue `attention`. El recibo conserva el resultado rojo, el enlace y la fuente cuando está identificada en el log. Los fallos de CI, del colector o del despliegue conservan su tratamiento de error.
- Verificación: seis casos con funciones aisladas y respuestas locales verificaron la separación de estados, los fallos de despliegue y colector, la falta de logs o de respuesta de la API y el bloqueo por CI fallido. Esta comprobación no invocó el publicador completo ni disparó workflows.

## CN-OPS-02 · Reproducido y corregido localmente · Ruta5

- 2026-12-04, base `754af43`. El cuerpo crudo de `/seccion/carlos-casares/` tiene enlaces `./nota/...`. `parse_ruta5` devolvía `Ruta5 listing has no recognizable local article cards`, con cero candidatos. La captura local y el replay identificaron seis notas con fechas visibles concordantes después de resolver esos enlaces. El registro y los comandos están en [ACQUISITION-REVIEW.md](ACQUISITION-REVIEW.md).

## CN-DESK-09 · Bloqueado por el entorno · Regresión de navegador

- 2026-12-04, base `754af43` con el motor local. `CASARES_BROWSER_CHANNEL=chrome` y `node tests/browser.mjs` iniciaron Chrome 158.0.8127.91 en Windows. `tests/browser.mjs:189`, `measurePage`, falló a 1365 × 1000 en claro con `AssertionError [ERR_ASSERTION]: unexpected third-party request`.
- `.preview/acquisition-review-browser/revival-desktop-performance.json` registra una solicitud del navegador a `gc.kis.v2.scr.kaspersky-labs.com`. La página y sus recursos son byte por byte los de la base publicada. Se conservaron la aserción, el producto y la configuración de seguridad de Windows. El CI de la nueva revisión todavía no se ejecutó.

- Repetición del 2026-12-04 sobre la consolidación basada en `855d5a2`. En PowerShell 5.1, ejecutar `$env:CASARES_BROWSER_CHANNEL='chrome'; $env:CASARES_SCREENSHOTS='.preview/engine-consolidation/browser'; python edition.py build --state .preview/engine-consolidation/demo-only.json; node tests/browser.mjs`. La demo contiene 17 notas. Chrome 158.0.8127.91 inició y el error reapareció en `measurePage` línea 189, invocada por `verifyBrowser` línea 917. La evidencia está en `.preview/engine-consolidation/browser/revival-desktop-performance.json`.
- Control independiente: servir por HTTP en `127.0.0.1` un documento con un título y un párrafo, sin enlaces, imágenes ni scripts. Abrirlo con el mismo Playwright y canal Chrome, registrar los hosts que solicite y abortar las solicitudes externas. `.preview/engine-consolidation/browser-inert-control.json` contiene el mismo host de Kaspersky. El control confirma que la solicitud aparece fuera del portal. El navegador en CI queda pendiente.

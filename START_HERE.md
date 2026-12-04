# Casares News

## Abrir la demo en Windows

1. Descomprimí todo `Casares-News-Final-Demo.zip` en una carpeta.
2. Hacé doble clic en **Abrir Casares News.cmd**. Se necesita Python 3.12 o posterior.
3. El servidor escucha en `127.0.0.1` y abre el navegador. Si 8000 ya está ocupado prueba los puertos siguientes.
4. Para cerrar la demo, cerrá la ventana de la terminal o presioná **Ctrl+C**.

Desde una terminal con Python instalado, el comando equivalente es `python launch.py`. También funciona desde el código fuente y reconstruye `dist/`. Se puede usar `--port 8080` o `--no-browser`. La demo trae una edición de respaldo fechada y una agenda con los datos comprobados el 3 de diciembre de 2026.

## Verificar la versión

Descomprimí también `Casares-News-Final-Source.zip`. Con Python 3.12+, Node.js 24 y acceso a los registros de dependencias, ejecutá desde el código fuente:

```powershell
python scripts/readiness.py
```

El informe `.preview/readiness/<run>/report.json` distingue comandos ejecutados y resultados aprobados, fallidos, bloqueados u omitidos. El directorio `browser/` reúne capturas reales de Chromium, resultados de accesibilidad, mediciones y descargas RDF cuando Chromium puede correr. La captura histórica reproduce el estado de carga del frontend archivado. En Windows se puede pedir el navegador instalado con `--browser-channel chrome` o `--browser-channel msedge`. Para verificar solo con las dependencias ya disponibles, usá `--skip-install`; `--offline` omite feeds y auditorías de red.

## Desplegar en un repositorio autorizado

Para publicar `0.9.0-preview.1` en `LGblissed/casares-news-revival`, abrí tu terminal personal de PowerShell en la carpeta del código fuente y ejecutá:

```powershell
.\scripts\Publish-Preview.ps1
```

El script requiere Git, Python 3.12+ y GitHub CLI con la sesión de `LGblissed`. Usá `-AuditOnly` para construir y revisar el paquete local sin publicar. La ejecución completa conserva el historial del frontend en `main`, comprueba que la edición sea la demo, configura Pages, corre CI y CHECK, y verifica la URL pública antes de publicar la etiqueta preliminar. Imprime los enlaces de cada ejecución y guarda su estado en `.preview/github-publish-*/result.json`. El backend histórico sigue disponible en su propio repositorio.

Para un despliegue manual:

1. Conservá los repositorios históricos como upstream. Si el trabajo se integra a un fork o rama, creala a partir del historial original y agregá esta versión sin sustituir los commits anteriores. El ZIP de código es un árbol de archivos.
2. En el repositorio de despliegue, elegí **Settings → Pages → GitHub Actions**. Corré el workflow **Verify Casares News** y revisá los resultados. Usá **Refresh Casares News** en modo **check** para probar los candidatos sin desplegar.
3. Para una demostración fechada, elegí **demo** después de revisar las fuentes de los metadatos. Alternativamente ejecutá `python scripts/package_release.py` y serví `.preview/release/public/`. La carpeta incluye licencia y código fuente correspondiente.
4. Para activar la edición autónoma, marcá como `ACTIVE` en `data/sources.json` únicamente los canales verificados. Registrá en `reuseEvidence` dónde consta la base de reutilización. Activá `CASARES_LIVE=true` y ejecutá **live** una vez. Luego actúa el cron remoto a los minutos 17 y 47, según la frecuencia de cada fuente. El motor conserva las ediciones válidas y el workflow registra fallas persistentes.

Activá las notificaciones de workflows fallidos para el repositorio. Si GitHub pausa el cron por inactividad, reactivá el workflow y ejecutá **live**. En **Reportar un error**, la versión desplegada dirige al repositorio configurado, sin pedir ni almacenar datos personales dentro del portal. [Registro de fuentes](SOURCE-REGISTRY.md) · [Informe final](FINAL-RELEASE-REPORT.md)

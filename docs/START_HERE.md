# Empezar con Casares News

## Abrir la demo

1. Descomprimí todo `Casares-News-Final-Demo.zip` y hacé doble clic en **Abrir Casares News.cmd**. Necesitás Python 3.12 o posterior.
2. El navegador se abre con la edición de demostración. El servidor escucha en `127.0.0.1` y cambia de puerto si el 8000 está ocupado.
3. Cerrá la terminal del servidor o presioná **Ctrl+C** para salir.

Desde el código fuente, el acceso directo está en `scripts/`. También podés ejecutar `python scripts/launch.py` desde la raíz del código o de la demo.

## Verificar o publicar

Para correr las verificaciones en Windows, instalá Node.js 24 y ejecutá `python scripts/readiness.py` desde el código fuente. Los resultados quedan en `.preview/readiness/<run>/report.json`. [Verificación y despliegue](https://github.com/LGblissed/casares-news-revival#verify)

Para publicar la actualización de adquisición en el repositorio existente, ejecutá `.\scripts\Activate-Production.ps1` desde tu PowerShell personal con Git, Python y GitHub CLI autenticado como **LGblissed**. El script espera el CI y verifica la edición pública. Podés consultar un ciclo automático después con `.\scripts\Activate-Production.ps1 -CheckSchedule`. Los enlaces quedan en `.preview/production-*/result.json`. El [informe del motor](ACQUISITION.md) describe la comparación con los medios.

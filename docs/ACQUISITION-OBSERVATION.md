# Observación de los primeros siete días

## Inicio y muestra

Fijar el SHA verificado en Pages, el ID de la primera ejecución **programada** para ese SHA y su hora `cycle-start` en la plantilla. La ventana va desde esa hora hasta 168 horas después. Si solo hay ejecuciones manuales, la ventana queda pendiente. Ante un cambio de SHA, conservar la muestra anterior con su propio corte y abrir otra serie. Registrar la corrección junto con el nuevo SHA antes de continuar.

Revisar todos los días a las **09:00 y 20:00, hora argentina**, incluyendo fines de semana. En cada visita cubrir el tramo desde la visita prevista anterior y recortar los extremos al inicio y cierre del estudio. Hacer una última visita al cierre para cubrir el tramo restante. Usar las páginas del medio, sus secciones y su archivo si el listado termina dentro del tramo. Registrar cada combinación fuente/tramo aunque no contenga notas pertinentes.

| Medio | Superficies públicas fijadas de antemano |
| --- | --- |
| CasaresHoy | [Portada](https://casareshoy.com.ar/) y [Deportes](https://casareshoy.com.ar/category/deportes/) |
| Casares Online | [Portada y paginación](https://casaresonline.com.ar/) |
| Casares Multimedios | [Locales](https://casaresmultimedios.com/category/locales/) |
| Portal El Toro | [Portada](https://portaleltoro.com/) y [Deportes](https://portaleltoro.com/category/deportes/) |
| Noticias Ruta5 | [Carlos Casares](https://noticiasruta5.com/seccion/carlos-casares/) |
| Municipalidad | [Noticias](https://casares.gob.ar/category/noticias/) |

1. Revisar y anotar **primero** las publicaciones originales, con Casares News y sus logs cerrados. Incluir hechos del partido, participación o efecto local comprobable y oportunidades vigentes de educación superior de utilidad directa. Excluir noticias de otras localidades sin ese vínculo, publicidad y avisos genéricos sin información utilizable. Verificar la fecha **de publicación** y anotar la precisión que muestra el original. Una fecha sin hora se registra como `AAAA-MM-DD`. Un caso fronterizo se deja anotado aparte con la evidencia disponible antes de hacer el cruce.
2. Registrar `reviewed` con `notes: []` cuando se haya revisado el tramo y no haya notas pertinentes. Registrar `unverified` y el motivo cuando falte una página, acceso o una parte del tramo. Si no pudo verificarse una fecha, dejar la nota aparte y contar esa limitación. Partir un tramo si solo pudo revisarse una parte con límites comprobables.
3. Para cada nota pertinente usar `{"url":"…","published":"…","event":"…"}`. Conservar la URL que identifica la publicación, quitando parámetros de seguimiento. Usar el mismo `event` únicamente si se comprobó que el hecho es el mismo. Marcar `reprintOf` si se confirmó una republicación y registrar el original. Fechar por su propia fuente una actualización que aporte hechos nuevos. Si la hora falta y el día coincide con un corte parcial, dejarla en la ventana diaria pertinente solo si se comprobó que cayó dentro de la ventana total.
4. Cerrar la referencia antes de consultar los logs o Pages. Mantener fijo el criterio durante la serie. Conservar URL, fecha, tramo y razones para que otra persona pueda repetir el cruce.

## Cruce y resultados

| Resultado | Evidencia necesaria |
| --- | --- |
| Publicada | ID de la URL presente en un índice de una edición pública verificada del SHA estudiado. |
| Adquirida, sin publicación observada | La admisión se persistió y una edición pública posterior, verificada e indexada, todavía no contiene el ID. Informar el último momento verificado. |
| Descubierta e incierta o excluida | El registro de decisión identifica la URL y el veredicto. Conservar el motivo. |
| No descubierta | Los logs cubren todo el tramo atribuible a la nota, incluyen una consulta válida después de su publicación y permiten descartar huecos por retención, reinicios, límites de candidatos, fetch fallido o consultas diferidas. Solo con esa comprobación poner `discoveryEvidenceComplete: true`. |
| Indeterminada | La evidencia disponible alcanza para conocer que la nota existía, pero quedan causas posibles sin distinguir. Un listado sin índice, un log perdido y una decisión sin checkpoint pueden dejar este resultado. |

Para cada medio y el total, informar **publicadas / pertinentes verificadas**, junto con el resto de resultados y el número de tramos revisados, vacíos y no verificados. Los casos indeterminados siguen en el denominador. La tasa se aplica a esa muestra y esas ventanas. Contrastar después los casos descubiertos por el RSS de Deportes y registrar cuántos quedaron fuera del canal principal, sin equiparar diferencias entre canales con cobertura total.

Para evaluar a Ruta5 y al resto usar hechos, además de notas. Contar exclusividad solo entre las fuentes y tramos evaluados con evidencia suficiente. Una republicación no suma un acontecimiento exclusivo. Comparar tiempos de publicación original y de primera incorporación verificada para hechos compartidos. Reportar denominadores y excluir de las comparaciones en minutos las fechas sin hora. Conservar por separado fallas, solicitudes, bytes y necesidad de ajustar un adaptador. Siete días preparan una comparación inicial, sin justificar una desactivación automática.

## Consulta local de logs

Usar la misma sesión de GitHub CLI en PowerShell. Bajar solo lecturas de Actions existentes. Ejecutar desde `revival-2026`.

```powershell
$repo = 'LGblissed/casares-news-revival'
$logs = '.preview/acquisition-observation'
$null = New-Item -Path $logs -ItemType Directory -Force
$end = [DateTimeOffset]::UtcNow
for ($i = 0; $i -lt 30; $i += 5) {
    $right = $end.AddDays(-$i).ToString('yyyy-MM-ddTHH:mm:ssZ')
    $left = $end.AddDays(-[Math]::Min($i + 5, 30)).ToString('yyyy-MM-ddTHH:mm:ssZ')
    $json = gh run list --repo $repo --workflow pages.yml --branch main --created "$left..$right" --limit 500 --json databaseId,attempt,status,event
    if ($LASTEXITCODE -ne 0) { throw "No se pudo enumerar $left..$right." }
    $runs = @($json | ConvertFrom-Json)
    if ($runs.Count -ge 500) { throw "La lista quedó truncada. Usá tramos más cortos." }
    foreach ($run in $runs | Where-Object { $_.status -eq 'completed' -and $_.event -in @('schedule','workflow_run','workflow_dispatch') }) {
        $file = Join-Path $logs "$($run.databaseId)-$($run.attempt).log"
        if (Test-Path -LiteralPath $file) { continue }
        $lines = gh run view $run.databaseId --repo $repo --attempt $run.attempt --log
        if ($LASTEXITCODE -ne 0) { Write-Warning "Log sin verificar: $($run.databaseId), intento $($run.attempt)"; continue }
        $records = @($lines | Select-String 'CASARES_OBSERVATION ' | ForEach-Object { $_.Line })
        Set-Content -Encoding UTF8 -LiteralPath $file -Value $records
    }
}
python scripts/observe_acquisition.py $logs --end ($end.ToString('o'))
# Para el cruce manual agregar: --sample .preview/acquisition-observation-sample.json
```

El informe junta ventanas de 24 h, 7 d y 30 d por SHA. Los intervalos sin log son huecos observados. Los registros anteriores a esta entrega no tienen estos eventos. Limpiar de la carpeta local los logs que queden fuera de la ventana cuando ya no se necesiten. El informe usa la primera observación pública como cota superior y fecha la admisión cuando la ejecución guarda su checkpoint. Las solicitudes son llamadas del colector, con sus códigos observables. Los bytes son cuerpos entregados al colector. Los reintentos de transporte y las cabeceras quedan fuera de esos contadores. [Documentación de `gh run list`](https://cli.github.com/manual/gh_run_list) · [Documentación de `gh run view`](https://cli.github.com/manual/gh_run_view)

### Ejemplo reproducible sin producción

```powershell
python scripts/observe_acquisition.py tests/fixtures/acquisition-observation-log.txt --end "2026-12-04T17:00:00Z" --sample tests/fixtures/acquisition-observation-example.json
```

El ejemplo toma las URL y fechas del fixture `acquisition-review.json` y usa eventos **simulados**. Da 1/5 publicaciones verificadas, un caso incierto, uno no descubierto, uno adquirido sin publicación observada y uno indeterminado. Incluye una ventana revisada sin novedades y otra sin verificar.

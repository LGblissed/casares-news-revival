# Adquisición contextual de Casares News

## Estado de esta revisión

La revisión contextual está preparada y verificada localmente. El comprobante local del motor anterior identifica el commit `a2a232e5af3725d8d85c558e0da5c801db0b0e5a`, CI aprobado, una ejecución LIVE exitosa y una edición pública verificada. El mismo comprobante deja pendiente el ciclo programado. La consulta directa a GitHub desde este entorno fue bloqueada por su proxy. La interfaz, los workflows y el calendario de treinta minutos siguen iguales. Esta revisión no se publicó. [CI anterior](https://github.com/LGblissed/casares-news-revival/actions/runs/47326251289) · [LIVE anterior](https://github.com/LGblissed/casares-news-revival/actions/runs/47326366270)

## Cómo decide el motor

1. Descubrimiento y selección son etapas distintas. El RSS o la sección aporta candidatos con fecha, titular y URL. Se evalúan juntos el titular, las categorías, la sinopsis y el contexto del canal. Una sección o etiqueta sirve como indicio. Los nombres que pueden ser localidades, apellidos o alusiones históricas requieren evidencia adicional. El registro contiene la denominación, los alias, el tipo, la ambigüedad y su fuente. Por ejemplo, Smith figura en la cartografía del partido, el CEC 801 tiene una matrícula numérica compartida por distintos distritos y el Hospital Julio F. Ramos puede identificarse por su nombre completo. [Registro territorial](../data/territory.json)
2. La evaluación distingue el lugar del acontecimiento, la participación de personas e instituciones del distrito y la afectación o utilidad local. Una etiqueta nacional puede coexistir con evidencia de un hecho local. Un evento deportivo en Mar del Plata sigue siendo pertinente si participa una delegación casarense. Un acontecimiento externo con una etiqueta distrital contradictoria pasa a revisión de metadatos. Las decisiones son incluir, excluir o dejar incierto y llevan códigos de razón. La categoría editorial se asigna por separado. [Reglas](../scripts/territorial.py)
3. La excepción educativa combina un medio con audiencia local, formación terciaria, universitaria o profesional superior y una oportunidad concreta. Considera inscripciones, carreras, modalidades de cursada, becas y residencias estudiantiles. Las noticias escolares externas, las entregas de diplomas y las reservas explícitas para residentes ajenos quedan fuera de esta excepción. La ciudad no es un requisito de admisión del clasificador. Las oportunidades publicadas se clasifican como Educación y conservan su causa internamente.
4. Si los metadatos iniciales son insuficientes, las cuatro fuentes RSS periodísticas autorizadas pueden consultar hasta dos páginas de detalle por ciclo para leer metadatos declarados. La URL debe pertenecer al mismo medio y su ruta debe estar habilitada en robots.txt. Las dudas se atienden por fecha y la espera indicada por el medio se respeta. Un resultado resuelto se reutiliza mientras coincidan titular, etiquetas y huella de la sinopsis. Un caso pendiente puede completarse en un ciclo con HTTP 304. El adaptador de Ruta5 ya consulta detalles para verificar fecha y titular, y utiliza esos mismos metadatos.
5. El checkpoint conserva hasta 120 observaciones recientes por fuente contextual. Contiene títulos, fechas, enlaces, etiquetas acotadas, una huella de la sinopsis y razones, incluidos los rechazos. La sinopsis existe en memoria durante la evaluación y nunca se guarda en el índice. Los diagnósticos están fuera de la interfaz. Las personas con acceso a la rama de estado pública pueden inspeccionar los metadatos operativos.
6. La huella de política une la configuración de la fuente con la versión del clasificador y del registro territorial. Un cambio reevalúa tanto aceptados como rechazados y solicita un cuerpo actualizado sin validadores antiguos. Si el servidor devuelve 304 de todas formas, se reevalúan los títulos y etiquetas guardados y se vuelven a consultar los casos inciertos dentro del presupuesto. La evidencia que dependía de una sinopsis desaparecida puede quedar sin confirmar hasta recuperarla. La política de fuentes sin selección territorial y su caché HTTP se conservan. Una caída durante la solicitud mantiene la última colección válida.

En un medio del distrito, una construcción locativa como «en Smith» y una actividad cívica cercana pueden resolver el topónimo. Un apellido aislado sigue siendo ambiguo y la coincidencia con otro lugar conserva su peso. La excepción educativa reconoce cierres de inscripción y vencimientos expresados en pasado. Los avisos con un plazo que todavía está abierto siguen siendo elegibles.

## Alternativas de descubrimiento evaluadas

| Candidato | Evidencia | Decisión en esta revisión |
| --- | --- | --- |
| Locales de Multimedios | El canal ya forma parte del motor anterior y limita el universo de búsqueda. La pertenencia al canal quedó como indicio. | Mantener el canal. |
| Educación de CasaresHoy y Comunidad de Portal El Toro | Las páginas muestran categorías. El entorno no consiguió leer y contrastar el XML de los canales específicos. | Mantener el RSS principal, sin duplicar consultas. |
| REST público de Casares Online y sitemaps de WordPress y Ruta5 | No se pudo validar respuesta, actualidad ni cobertura adicional. Un sitemap por sí solo identifica URLs y fechas de modificación. | Postergar su integración hasta comprobar ganancia sobre publicaciones originales. |
| Secciones regionales de Ruta5 | Se verificaron oportunidades de la UNQ en Pehuajó y de la UBA en Bragado. Están en otras secciones. | La excepción las reconoce cuando se le suministran como candidatos. El adaptador actual descubre solo la sección Carlos Casares. |

El criterio de incorporación para un canal adicional es que aporte publicaciones útiles ausentes del principal con destinos, fechas y condiciones de acceso comprobables. [UNQ en Pehuajó](https://noticiasruta5.com/nota/5248/sigue-abierta-la-inscripcion-para-carreras-a-distancia-de-la-unq-en-pehuajo/) · [UBA en Bragado](https://noticiasruta5.com/nota/4743/sigue-abierta-la-inscripcion-para-las-carreras-de-la-uba-2026-en-el-crub/)

## Mediciones

Se contrastaron 14 publicaciones originales, con 10 relevantes y cuatro controles, usando títulos y metadatos transcritos y notas breves verificables. Son páginas de distintas fechas. El ejercicio mide selección suponiendo que el candidato se descubrió, de forma separada de la vigencia y del rendimiento de los feeds. La precisión de ambas versiones fue 100% en la muestra. La recuperación pasó de 8/10 a 10/10. La nueva versión dejó dos controles como inciertos y ninguno se incluyó. Los casos recuperados son una participación deportiva en Mar del Plata y una inscripción universitaria difundida por El Toro. [Muestra independiente](../tests/fixtures/context-sample.json)

En la misma máquina y tras 200 repeticiones, clasificar el lote de 14 registros tomó aproximadamente 0,38 ms de promedio en el motor anterior y 1,55 ms en la revisión contextual. Es tiempo de CPU medido como duración de pared sin red. En un servidor HTTP local de prueba, la primera consulta leyó 564 bytes de cuerpo en cuatro solicitudes. Un 304 con un detalle pendiente usó dos solicitudes y 58 bytes. Una vez resueltos los detalles, otro 304 usó una solicitud y cero bytes de cuerpo. Las tres rondas tardaron aproximadamente 87, 35 y 16 ms respectivamente. Estas mediciones usan respuestas controladas y tráfico de loopback. La latencia y la cobertura reales de la revisión en producción siguen pendientes.

## Reproducir la revisión

```powershell
python -m unittest discover -s tests -v
python edition.py build --state .cache/demo-only.json
node tests/site.test.mjs
python -X utf8 scripts/audit_context.py --previous RUTA_A_CHECKOUT_ANTERIOR --out .preview/context-audit.json
```

Usá como referencia un checkout confiable del commit anterior. El comparador ejecuta su selector sobre la misma muestra. Para medir adquisición con red, `scripts/audit_acquisition.py --live` informa decisiones, solicitudes de detalle y observaciones nuevas. `--public` contrasta el índice servido por Pages. Antes de activar el cambio queda por obtener la evidencia del ciclo programado del motor vigente, medir sus omisiones y probar la política contextual contra respuestas de los medios.

Desde PowerShell personal, `.\scripts\Activate-Production.ps1 -PrepareOnly` clona `main`, audita la actualización completa y deja el commit en el checkout local indicado en pantalla. Ese modo evita el push y las ejecuciones de workflows.

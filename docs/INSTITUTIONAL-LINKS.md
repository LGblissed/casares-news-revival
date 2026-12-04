# Auditoría de enlaces institucionales · 4 de diciembre de 2026

Se comprobó la resolución DNS, HTTPS con validación de certificados, la cadena de redirecciones y el contenido público al que conduce cada enlace. Las consultas HTTP se limitaron a 1 MiB por respuesta. Para los resultados ambiguos se usó Chrome 158.0.8127.91 en perfiles temporales sin sesión. La comprobación de contenido se limitó a páginas y documentos públicos. El contacto telefónico y los formularios se verificaron como destinos, sin llamar ni enviar solicitudes.

## Servicios

| Acceso | Resultado | Decisión |
| --- | --- | --- |
| Alertas meteorológicas | `ws2.smn.gob.ar` no resolvió localmente. Un segundo resolutor devolvió el SOA de `smn.gob.ar` sin datos A, AAAA ni CNAME. La dirección publicada por Argentina.gob.ar en `www.smn.gob.ar/alertas` sí resolvió, pero mostró un desafío HTTP 403 tanto en la consulta directa como en Chrome. Ocurrió lo mismo con `/advertencias`. | Retirar el host obsoleto. Enlazar la ficha pública de la **app oficial del SMN**, abierta en Chrome y con enlaces comprobados a Android e iOS. La tarjeta indica el medio de consulta. [App oficial](https://www.argentina.gob.ar/noticias/el-smn-presenta-su-aplicacion-para-telefonos-moviles) · [Portada del SMN](https://www.argentina.gob.ar/smn) |
| Farmacias de turno | HTTPS 200. La única cartelera visible es una imagen oficial de la semana del 28 de agosto al 3 de septiembre alojada en el directorio de agosto de 2023. En diciembre de 2026 está vencida. | Reemplazar por el contacto de la filial Carlos Casares que figura en el Colegio de Farmacéuticos provincial. El texto indica consulta. No se publica un turno vigente. [Cartelera municipal](https://casares.gob.ar/farmacias-de-turno/) · [Contacto oficial](https://colfarma.org.ar/contacto-filiales/#:~:text=CARLOS%20CASARES) |
| Hospital Municipal Julio F. Ramos | HTTPS 200. La página del hospital ofrece acceso a estudios. La consulta con Python del portal de estudios detectó un problema de confianza del certificado en ese cliente. Chrome, con validación activa, abrió `Portal de Pacientes` con HTTP 200. El directorio municipal también lista el teléfono del hospital. | Conservar el enlace municipal. El resultado no verifica horarios, guardia ni disponibilidad de prestaciones. [Hospital](https://casares.gob.ar/hospital/) · [Directorio](https://casares.gob.ar/telefonos-utiles/#:~:text=HOSPITAL%20MUNICIPAL) |
| Teléfonos útiles | HTTPS 200. El directorio contiene entradas de Hospital Municipal, Policía, Bomberos y Municipalidad. | Conservar. [Teléfonos](https://casares.gob.ar/telefonos-utiles/) |
| Recolección | HTTPS 200. La página contiene el esquema de recolección y distingue los residuos secos. | Conservar la fuente del cronograma, sin copiar horarios ni inferir vigencia en feriados. [Recolección](https://casares.gob.ar/recoleccion/) |
| Trámites | HTTPS 200. El índice presenta trámites concretos, entre ellos habilitación comercial, consulta de deuda y licencias. | Conservar. Se verificó el índice, sin iniciar trámites ni usar formularios con credenciales. [Trámites](https://casares.gob.ar/tramites/) |
| Boletín Oficial Municipal | HTTPS 200. El archivo ofrece números, fechas y enlaces PDF del Boletín Oficial. | Conservar el archivo municipal. [Boletín](https://boletin.casares.gob.ar/boletin-oficial/index.php) |
| Gobierno Abierto | HTTPS 200. El portal está enlazado por el Municipio, identifica a Carlos Casares y presenta secciones de presupuesto, compras, obras y transparencia fiscal. | Conservar. [Gobierno Abierto](https://gobabierto.ar/carloscasares/) |

El estado de las alertas para Carlos Casares quedó **sin verificar**. La ficha de la aplicación permite llegar al canal oficial. Su disponibilidad y la ausencia de datos del mapa no indican ausencia de alertas.

## Otros accesos

| Acceso | Resultado |
| --- | --- |
| Municipalidad y HCD | Ambos resolvieron y sirvieron sus páginas institucionales. El HCD presenta actividades legislativas. [Municipalidad](https://casares.gob.ar/) · [HCD](https://hcd.casares.gob.ar/) |
| Datos Abiertos y SIBOM | Datos Abiertos mostró recursos de obras y presupuesto con HTTPS 200. Una comprobación anterior había recibido un desafío de acceso. El registro provincial del SIBOM corresponde al municipio correcto. El archivo municipal aporta el acceso directo a los boletines. [Datos Abiertos](https://gobabierto.ar/carloscasares/datosabiertos/) · [SIBOM](https://sibom.slyt.gba.gob.ar/cities/21) |
| Sociedad Israelita | Portada, actividades y ficha individual accesibles por HTTPS. La ficha del concierto muestra fecha, hora y formulario de reserva. No se enviaron datos. [Actividades](https://si-cc.org/actividades/) · [Ficha del concierto](https://si-cc.org/actividad/1940/) |
| Cultura Casares | Instagram redirigió por 302 al inicio de sesión y devolvió 200 para esa pantalla. Facebook mostró el perfil identificado, con aviso de iniciar sesión para ver más. Son restricciones de plataforma. Se conserva el enlace institucional existente. [Instagram](https://www.instagram.com/culturacasares/) · [Facebook](https://www.facebook.com/cultura.casares/) |
| Fiesta Nacional del Girasol | El HTTPS directo mostró el sitio oficial y las fechas del 5 al 7 de febrero de 2027, concordantes con la nota enlazada. [Organizador](https://fiestanacionaldelgirasol.ar/) · [Publicación](https://casareshoy.com.ar/5-6-y-7-de-febrero-sera-la-nueva-edicion-de-la-fiesta-nacional-del-girasol/) |
| Otras referencias de Agenda | Los enlaces a las notas sobre el taller de ACCUDI y el Campeonato Internacional de Speedway abrieron sus publicaciones originales. La nota de ACCUDI identifica la actividad del 5 de diciembre. La publicación de Speedway contiene el calendario de la competencia. [ACCUDI](https://casareshoy.com.ar/accudi-realizara-un-taller-navideno-gratuito-para-ninos-y-ninas/) · [Speedway](https://cambio2000.com.ar/site/speedway-confirmadas-las-12-fechas-mas-dos-entre-argentinos-y-extranjeros-para-el-campeonato-internacional/) |

## Verificación de la corrección

Se generó la edición estática y pasaron las 13 pruebas de `node tests/site.test.mjs`. Chrome verificó las ocho tarjetas de Servicios, los dos destinos corregidos y la ausencia de desplazamiento horizontal en 1366 × 768 y 390 × 844 con touch emulado. El cambio de enlaces queda en local, como revisión separada de la activación del motor.

## Comprobación periódica

Una verificación semanal acotada dentro de las ejecuciones existentes de Actions podría detectar DNS sin respuesta, problemas TLS y redirecciones repetidas a páginas genéricas o de acceso. Bastaría una lista fija de destinos y un resultado en el resumen del workflow. La comprobación debe quedar fuera del digest y del despliegue. Hace falta distinguir una restricción de acceso de un fallo repetido y reservar para revisión humana la vigencia de carteleras y la disponibilidad de alertas. Una prueba automática de HTTP habría aprobado la cartelera vencida.

La automatización queda evaluada y sin activar. Esta corrección modifica los dos destinos confirmados y sus pruebas. La revisión de los enlaces y del cron de producción tiene resultados independientes.

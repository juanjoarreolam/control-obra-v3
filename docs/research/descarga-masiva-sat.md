# Descarga masiva de los CFDI recibidos del SAT: vías, costos y riesgos

Investigación del issue #436 (hijo del mapa #434). Fuentes verificadas el **2026-11-09**. Caso: un cron en Render (Django, sin Celery ni Redis, tope de hosting ~50 USD/mes) descarga periódicamente los CFDI **recibidos** por cada empresa del grupo, cada una con su RFC, para que compras los ligue a sus pedidos.

## Resumen

| Vía | Credencial | Costo | Fragilidad | Quién guarda la credencial |
|---|---|---|---|---|
| **Servicio web de descarga masiva del SAT** (con librería de Python) | e.firma de cada empresa (.cer, .key, contraseña) | 0 MXN al SAT; ≈ 1 USD/mes de cron en Render | Baja: API SOAP documentada; el SAT la cambia de versión sin mucho aviso (v1.5, 30 may 2025) | Nosotros (Render o una máquina local) |
| Portal con CIEC simulando un usuario (scraping) | RFC + contraseña (CIEC) + resolver captcha | 0 MXN al SAT + servicio de captcha | Alta: captcha, tope de 500 registros por consulta, fallas de SSL del SAT | Nosotros |
| Intermediario (Facturapi, Fiscalapi, Syntage…) | e.firma o CIEC, entregada al tercero | Facturapi: 999 MXN/mes por organización + 0.20 MXN por CFDI; Fiscalapi: 199 MXN/mes base + 99 MXN/mes por RFC y tipo | Baja técnica; riesgo de proveedor | El intermediario |
| Script en la máquina del administrador que sube los XML | e.firma solo en esa máquina | 0 MXN | Media: depende de que la máquina esté prendida | El administrador |

**Recomendación:** el servicio web del SAT con la librería **`satcfdi`** (MIT, activa), en un cron de Render que en cada corrida (1) pide los recibidos vigentes de una ventana reciente por cada RFC, (2) verifica las solicitudes pendientes guardadas en la base y (3) descarga los paquetes listos. Cabe en el tope: un cron cuesta ≈ 1 USD/mes. El riesgo grande no es técnico sino de custodia: la e.firma de una persona moral firma declaraciones y sirve para pedir sellos digitales para facturar a nombre de la empresa. Si el grupo no quiere tenerla en Render, la alternativa sin costo es el mismo código corriendo en la máquina del administrador, que sube los XML a la app (encaja con «el administrador sube los XML» del mapa).

## 1. Servicio web de descarga masiva del SAT (e.firma)

### Flujo

Cuatro servicios SOAP: autenticación (devuelve un token firmado con la e.firma), solicitud, verificación y descarga. Documentación del SAT: «Generar solicitudes de descarga masiva de CFDI y CFDI de Retenciones. Verificar el estatus de las solicitudes realizadas. Permitir realizar la descarga de los archivos XML o metadatos generados en archivos compactados». Prerrequisito: «El contribuyente debe contar con el Certificado de tipo e.Firma vigente para solicitar la información». <https://wwwmat.sat.gob.mx/cs/Satellite?blobcol=urldata&blobkey=id&blobtable=MungoBlobs&blobwhere=1461174995026&ssbinary=true> (Servicio de descarga, v1.1, ago 2018)

1. **Autenticación** con la e.firma → token de vida corta.
2. **Solicitud** (desde v1.5, métodos separados `SolicitaDescargaEmitidos`, `SolicitaDescargaRecibidos`, `SolicitaDescargaFolio`) con periodo, RFC y tipo (CFDI = XML, o Metadata) → `IdSolicitud`.
3. **Verificación** del `IdSolicitud` hasta que esté terminada → lista de `IdsPaquetes`.
4. **Descarga** de cada paquete (ZIP en base64).

No hay ambiente de pruebas del SAT: se prueba con una e.firma real (dicho por proveedores, no por el SAT).

### Cambios de la versión 1.5 (en vigor desde el 30 may 2025)

- La solicitud se partió en tres métodos; en la autenticación cambió un prefijo de atributos; quien no actualizó recibe «Error 301 – XML Mal Formado» o «Error 300 – Usuario No Valido». Aviso del PAC SW sapien, que remite a la publicación del SAT: <https://developers.sw.com.mx/knowledge-base/29-mayo-2025-nueva-version-del-web-service-de-descarga-masiva-sat-para-cfdi-y-cfdi-de-retenciones/>
- «SolicitaDescargaEmitidos ya permite recuperar CFDI vigentes y cancelados (únicamente este servicio)». Mismo aviso.
- Para recibidos en XML, la solicitud «fallará a menos que se especifique que se solicitan los documentos con estado activo»; periodo mínimo de dos segundos; fecha inicial no anterior a seis años. README de phpcfdi: <https://github.com/phpcfdi/sat-ws-descarga-masiva>. La documentación de `satcfdi` lo repite: «VIGENTE es obligatorio para descarga de CFDI». <https://satcfdi.readthedocs.io/en/latest/pages/getting_started/45_cfdi_descarga_massiva.html>
- **Sin confirmar en fuente del SAT:** no encontré el PDF técnico oficial de la v1.5; el portal del SAT es una aplicación JavaScript que no se pudo leer. El propio README de phpcfdi dice «el SAT no ha publicado información oficial en su página».

### Límites

| Regla | Valor | Fuente |
|---|---|---|
| Paquete vive | 72 horas («5007 No existe el paquete solicitado: Los paquetes solo tienen un periodo de vida de 72hrs») | SAT, doc. del servicio de descarga v1.1 |
| Descargas por paquete | 2 («5008 … Un paquete solo puede descargarse un total de 2 veces») | SAT, ídem |
| Solicitudes repetidas | «5002 Se agotó las solicitudes de por vida: Para el caso de descarga de tipo CFDI, se tiene un límite máximo para solicitudes con los mismos parámetros (Fecha inicial, Fecha final, RfcEmisor, RfcReceptor)»; phpcfdi dice que el límite es 2 y que mover un segundo el periodo cuenta como otro | SAT, doc. de verificación <https://www.sat.gob.mx/cs/Satellite?blobcol=urldata&blobkey=id&blobtable=MungoBlobs&blobwhere=1461175779527>; el número 2, phpcfdi |
| Duplicada vigente | «5005 Solicitud duplicada»: no se acepta otra igual mientras la primera siga vigente | SAT, doc. de verificación |
| Tope por solicitud | «5003 Tope máximo … por solicitud de descarga masiva»; phpcfdi da 200 000 registros en XML y 1 000 000 en metadatos | Código: SAT; cifra de XML: solo phpcfdi |
| Metadatos por consulta | «hasta 1,000,000 de registros por consulta de los metadatos» | SAT, manual de usuario del portal (may 2025) |
| Descargas diarias | «5011 Límite de descargas por folio por día» (sin cifra) | SAT, doc. de verificación |
| Antigüedad | «información histórica de hasta 5 años y el ejercicio en curso» | SAT, manual de usuario del portal <https://www.sat.gob.mx/cs/Satellite?blobcol=urldata&blobkey=id&blobtable=MungoBlobs&blobwhere=1461174995051&ssbinary=true> |
| Tiempo de proceso | Portal: «un máximo de 48 horas»; servicio web: sin plazo publicado; phpcfdi: «desde minutos a horas», «raro que excedan 24 horas» | SAT manual; phpcfdi |

Para el volumen de un grupo constructor (cientos o pocos miles de recibidos al mes por empresa) ningún tope pesa; el que importa es **no repetir la misma ventana** más de dos veces y **descargar antes de 72 horas**.

### XML o metadatos, y cancelados

- El tipo de solicitud elige **XML completo** (con conceptos, lo que el mapa pide guardar) o **metadatos** (un TXT con UUID, emisor, receptor, total, fecha, estatus). Son solicitudes independientes.
- El receptor solo recupera el XML de los **vigentes**: «para el caso del receptor únicamente podrá recuperar los comprobantes vigentes»; en cambio, «Los contribuyentes emisores o receptores podrán obtener la metadata … para todos los comprobantes con estatus vigentes y cancelados». Manual del portal (may 2025), mismas reglas en el servicio web desde v1.5.
- Consecuencia para el mapa: **una cancelación posterior no se ve en el XML**. El cron puede detectarla de dos formas: una solicitud periódica de **metadatos** (trae cancelados) o la consulta pública de estado por UUID (`ConsultaCFDIService.svc`, operación `ConsultaEstadoCFDI`, sin credenciales, con RFC emisor, RFC receptor, total y UUID). Esta segunda vía la documentan librerías y PAC (<https://packagist.org/packages/phpcfdi/sat-estado-cfdi>); **no encontré la ficha del SAT**.

### Forma en un cron sin Celery

Una corrida no tiene que esperar al SAT: se guarda el `IdSolicitud` en una tabla y la siguiente corrida verifica. Por ejemplo, un cron cada pocas horas que, por empresa con e.firma: verifica las solicitudes pendientes; descarga los paquetes terminados (con margen ante las 72 h); y si no hay solicitud abierta para la ventana nueva, la pide. Render detiene una corrida a las 12 horas y el cron no tiene disco persistente, así que los ZIP se procesan en memoria y se guardan en la base o en el almacenamiento de archivos de la app. <https://render.com/docs/cronjobs>

## 2. Portal con CIEC simulando a un usuario

- El portal de descarga acepta «e.firma o Contraseña (antes CIEC)», pero tiene topes de usuario: «hasta 2,000 archivos XML por día» y «El sistema mostrará los primeros 1,000 registros». Manual del portal (may 2025).
- La librería de referencia, `phpcfdi/cfdi-sat-scraper` (PHP, MIT), hace el scraping. Con CIEC necesita un **resolvedor de captcha** (servicios como Anti-Captcha o BOX Factura AI, de pago y sin precio publicado en el README). El portal da «un tope de 500 registros por consulta», y la librería parte los periodos hasta un segundo. Advierte de errores de SSL frecuentes «por las constantes fallas que presenta el SAT». <https://github.com/phpcfdi/cfdi-sat-scraper>
- No hay equivalente maduro en Python; habría que portarlo o correr PHP.
- **Sin confirmar:** si los términos de uso del portal del SAT prohíben el acceso automatizado. No encontré el texto de términos (el portal no se dejó leer). Resolver captchas con un tercero es, de hecho, saltarse un control que el SAT puso a propósito.
- Veredicto: más frágil y sin ventaja, salvo que alguna empresa no tenga e.firma. La CIEC tampoco es inocua: con ella también se entra a CertiSAT Web («Ingresa con tu e.firma o contraseña», <https://www.sat.gob.mx/tramites/43964/ingresa-a-certisat-web>) y a los demás trámites del portal.

## 3. Intermediarios

| Proveedor | Precio publicado | Credencial | Notas |
|---|---|---|---|
| **Facturapi** | «$999 MXN por Organización / Mes + Consumo», «Costo por CFDI Sincronizado: $0.20 MXN», IVA incluido; se contrata «por organización (RFC emisor)» | e.firma (.cer, .key y contraseña) subida por API | Sincronización automática de emitidos y recibidos. <https://www.facturapi.io/pricing>, <https://www.facturapi.io/en/descarga-masiva> |
| **Fiscalapi** | «$99.00 MXN/mes por RFC y tipo», sobre «Suscripción base $199.00 MXN/mes»; IVA incluido | No lo dice la página | Recibidos de un RFC = un asiento. <https://fiscalapi.com/precios> |
| **Syntage** | Sin precio público (demo con ventas) | CIEC; credencial «encrypted at the highest level» | Extrae emitidos y recibidos, «recurring extractions». <https://syntage.com/en/recursos/faqs/> |

Cuentas aproximadas para 3 empresas con ~300 recibidos al mes cada una:
- Facturapi: 3 × 999 + 900 × 0.20 ≈ **3 177 MXN/mes** (≈ 170 USD). No cabe en el tope. **Sin confirmar** si los 999 MXN son obligatorios para quien solo sincroniza.
- Fiscalapi: 199 + 3 × 99 ≈ **496 MXN/mes** (≈ 27 USD). Cabe apenas, comiéndose más de la mitad del margen.
- SAT directo: **≈ 1 USD/mes** (cron).

Riesgos comunes: la e.firma o la CIEC de cada empresa queda en manos del tercero; hay contrato y cambios de precio; si el proveedor cierra o cambia su API hay que reescribir la integración. A cambio, absorben los cambios de versión del SAT (SW sapien anunció la v1.5 como «totalmente transparente y automática» para sus clientes).

## 4. Librerías de Python

| Librería | Licencia | Última versión | Actividad | Recibidos v1.5 |
|---|---|---|---|---|
| **`satcfdi`** (SAT-CFDI/python-satcfdi) | MIT | 26.10.1, 19 oct 2026 | commits hasta el 8 nov 2026; 168 estrellas; 0 issues abiertos | Sí: `recover_comprobante_received_request(..., estado_comprobante=EstadoComprobante.VIGENTE)`, `recover_comprobante_status`, `recover_comprobante_download`; carga la e.firma con `Signer.load(certificate, key, password)` |
| `cfdiclient` (luisiturrios1/python-cfdiclient) | **GPL-3.0** | 2.0.0, 22 oct 2026 | 140 estrellas; 0 issues | Sí: `SolicitaDescargaRecibidos`, `VerificaSolicitudDescarga`, `DescargaMasiva`; incluye `Validacion` de estado por UUID |
| `phpcfdi/sat-ws-descarga-masiva` (PHP, referencia) | MIT | — | push 20 sep 2026; 197 estrellas | Sí, documenta v1.5 |

Fuentes: <https://pypi.org/project/satcfdi/>, <https://github.com/SAT-CFDI/python-satcfdi>, <https://pypi.org/project/cfdiclient/>, <https://github.com/luisiturrios1/python-cfdiclient>, API de GitHub consultada el 2026-11-09.

`satcfdi` es la elección: MIT, Python ≥ 3.10, también parsea los CFDI (útil para leer conceptos y montos al guardar) y valida estados. `cfdiclient` sirve, pero su GPL-3.0 obligaría a liberar el código si algún día se distribuye la app. **Sin confirmar:** que `satcfdi` pase con la v1.5 en producción; su documentación usa el filtro de vigentes que exige la v1.5, pero no lo dice explícitamente.

## 5. Guardar la e.firma en Render

### Qué se puede hacer con ella

- Código Fiscal de la Federación, art. 17-D: «Cuando las disposiciones fiscales obliguen a presentar documentos, éstos deberán ser digitales y contener una firma electrónica avanzada del autor». Art. 38: el sello de la e.firma «producirá los mismos efectos que las Leyes otorgan a los documentos con firma autógrafa, teniendo el mismo valor probatorio». <https://www.diputados.gob.mx/LeyesBiblio/pdf/CFF.pdf> (última reforma DOF 09-04-2026)
- Con la e.firma se generan y envían las solicitudes de **Certificado de Sello Digital** (CSD) para emitir facturas: «es necesario contar con e.firma vigente» para la solicitud de CSD, que se envía en CertiSAT Web. <https://wwwmat.sat.gob.mx/aplicacion/16660/genera-y-descarga-tus-archivos-a-traves-de-la-aplicacion-certifica>, <https://www.sat.gob.mx/tramites/43964/ingresa-a-certisat-web>
- Es decir: quien robe .key + contraseña puede **firmar declaraciones, pedir CSD y facturar a nombre de la empresa, y renovar la propia e.firma**. Es la credencial más delicada que tendría la app. El SAT mismo advierte, en la documentación del servicio: «se debe garantizar no poner en riesgo su información almacenándola en un equipo que no sea el propio».

### Cifrado en reposo en Render

- «All of your services' environment variables and secret files are encrypted with AES-256 when stored on Render». <https://render.com/security/how-render-keeps-your-secrets-safe>
- Los *secret files* se montan en claro en `/etc/secrets/<filename>`; tope de 1 MB por servicio (sobra: un .cer y un .key pesan pocos KB). Lo que el proceso imprima a stdout queda en los logs en texto plano. <https://render.com/docs/configure-environment-variables>
- El .key del SAT ya viene cifrado con su contraseña (PKCS#8). Lo razonable: el .key en un *secret file* o en la base, y la **contraseña en otra variable de entorno**, nunca juntas en la misma tabla; el cron lee ambas y no las registra en logs. Solo el servicio del cron necesita esas variables, no el servicio web.

### Rotación

- «Para los efectos fiscales, los certificados tendrán una vigencia máxima de cuatro años, contados a partir de la fecha en que se hayan expedido. Antes de que concluya el periodo de vigencia de un certificado, su titular podrá solicitar uno nuevo.» CFF art. 17-D.
- Con un certificado vencido o revocado el servicio responde «304 Certificado Revocado o Caduco». El cron puede leer la fecha de vencimiento del .cer y avisar con semanas de anticipación; al renovar, alguien sube el .cer y .key nuevos.

### Alternativa: correr la descarga en la máquina del administrador

El mismo código (`satcfdi`) como script en la computadora del administrador, que tiene las e.firma, descarga los recibidos y los sube a la app por la misma pantalla o un endpoint autenticado. Ventajas: la e.firma nunca sale de la empresa (lo que pide el SAT), costo cero y sin depender de un tercero. Desventajas: depende de que la máquina esté prendida y del Programador de tareas de Windows; hay que repartir el script y su configuración; el estatus de cancelación se puede seguir consultando desde Render con la consulta pública por UUID, que no pide credenciales.

## Lo que no se pudo confirmar en fuente primaria

- El documento técnico oficial de la **v1.5** del servicio web (el portal del SAT no se dejó leer); los cambios vienen del aviso de SW sapien y del README de phpcfdi.
- La cifra de **200 000 XML por solicitud** y el número **2** del límite de solicitudes repetidas (solo phpcfdi).
- El plazo de proceso del **servicio web** (el SAT publica 48 h solo para el portal).
- La ficha oficial del servicio de **consulta de estado por UUID** (solo librerías y PAC).
- Los **términos de uso** del portal respecto al acceso automatizado con CIEC.
- Si los 999 MXN/mes de Facturapi aplican a quien solo usa la sincronización, y el precio de Syntage.

# El CFDI 4.0: qué guardar, cómo leerlo y su estatus

Investigación del issue #437 (hijo del mapa #434, facturas del proveedor ligadas al pedido). Fuentes primarias consultadas el **2026-11-09**: los XSD y el XSLT publicados en `sat.gob.mx/sitio_internet/cfd/`, el Anexo 20 publicado en el DOF del 13 de enero de 2022 (`Anexo20_2022.pdf`), la *Guía de llenado del CFDI* del Anexo 20 (`Anexo_20_Guia_de_llenado_CFDI.pdf`), la página del Anexo 20 en `omawww.sat.gob.mx`, el WSDL del servicio de consulta y su *Documentación del Servicio de Consulta de CFDI* v1.4 (noviembre de 2022), el Código Fiscal de la Federación (última reforma DOF 09-04-2026, Cámara de Diputados) y la documentación de Python, lxml y defusedxml. Además se hicieron tres llamadas reales al servicio de consulta (sección 4).

Lo que no se pudo confirmar en una fuente primaria se marca **sin confirmar**.

## Resumen

- **Qué guardar:** el XML completo, tal como llegó (archivo en R2), más columnas extraídas del nodo raíz, del emisor y el receptor, del Timbre Fiscal Digital (UUID, fecha de timbrado), de los impuestos totales, de los CFDI relacionados y, en una tabla aparte, de los conceptos con sus impuestos. La lista va en la sección 2.
- **Llave:** el UUID del `tfd:TimbreFiscalDigital` (36 caracteres, RFC 4122). Es único por factura y es lo que pide el SAT para consultar y cancelar. Guardarlo en mayúsculas, porque el XSD admite ambas.
- **Cómo leerlo:** con `defusedxml.ElementTree.fromstring` sobre bytes, después de topar el tamaño. Con `forbid_dtd=True` además, porque un CFDI nunca trae DOCTYPE. No hace falta lxml para leer.
- **Estatus:** el servicio SOAP público `ConsultaCFDIService.svc` del SAT. No pide credenciales ni certificado; se le manda la «expresión impresa» (`?re=…&rr=…&tt=…&id=…`) y devuelve `CodigoEstatus`, `Estado`, `EsCancelable`, `EstatusCancelacion` y `ValidacionEFOS`. El SAT pide no aumentar el volumen y declara una capacidad de 2 millones de consultas por hora para todo el país; no publica un límite por cliente.
- **Sello y cadena original:** no vale la pena validarlos en esta etapa. Un CFDI que el SAT reporta como «Vigente» con el UUID, los RFC y el total del XML ya fue timbrado y sellado. Validar el sello sí detectaría un XML alterado después del timbrado, pero el XSLT oficial es versión 2.0 con 33 `include` remotos y lxml solo implementa XSLT 1.0. El mismo efecto práctico se logra comparando el XML contra la consulta. (Superado el 2026-12-21: la consulta no ve el tipo ni la moneda, y la app verifica el sello al subir; ver §5.)

## 1. Estructura del CFDI 4.0

Espacio de nombres `http://www.sat.gob.mx/cfd/4`, prefijo `cfdi`; `Version` fijo en `"4.0"`. <http://www.sat.gob.mx/sitio_internet/cfd/4/cfdv40.xsd>

Los montos (`t_Importe`) son decimales de hasta 18 enteros y 6 decimales (`[0-9]{1,18}(.[0-9]{1,6})?`), sin negativos. Cantidad y TasaOCuota son `xs:decimal` de 6 decimales. Leerlos siempre como `Decimal` y guardarlos en `DecimalField(max_digits=24, decimal_places=6)`; el redondeo a 2 decimales para mostrar va aparte. <http://www.sat.gob.mx/sitio_internet/cfd/tipoDatos/tdCFDI/tdCFDI.xsd>

### Nodo `cfdi:Comprobante` (atributos)

| Atributo | Uso | Nota |
|---|---|---|
| `Version` | requerido | `4.0` |
| `Serie`, `Folio` | opcionales | Control interno del emisor; texto libre. Pueden faltar o repetirse entre emisores: **no sirven de llave**. |
| `Fecha` | requerido | `AAAA-MM-DDThh:mm:ss` **sin zona horaria**: la hora local del lugar de expedición (XSD). |
| `FormaPago` | condicional | `c_FormaPago`. Con PPD va `99` («Por definir») (Guía, p. 6-7). |
| `MetodoPago` | condicional | `PUE` (una sola exhibición) o `PPD` (parcialidades o diferido) (`c_MetodoPago`). |
| `CondicionesDePago` | opcional | Hasta 1000 caracteres, solo en I y E. |
| `SubTotal` | requerido | Suma de los importes de los conceptos antes de descuentos e impuestos. En T y P vale 0. |
| `Descuento` | condicional | Suma de los descuentos de los conceptos. |
| `Moneda` | requerido | ISO 4217; `MXN` para pesos. |
| `TipoCambio` | condicional | Requerido si `Moneda` no es `MXN` ni `XXX`. |
| `Total` | requerido | Subtotal − descuentos + trasladados − retenidos. En T y P vale 0. |
| `TipoDeComprobante` | requerido | `I` ingreso, `E` egreso, `T` traslado, `N` nómina, `P` pago (`c_TipoDeComprobante`). |
| `Exportacion` | requerido | `01` no aplica. |
| `LugarExpedicion` | requerido | Código postal. |
| `Sello`, `NoCertificado`, `Certificado` | requeridos | Sello del emisor (base64) y su certificado de sello digital. |
| `Confirmacion` | opcional | Clave del PAC para importes fuera de rango. |

### Nodos hijos (en el orden del XSD)

- `cfdi:InformacionGlobal` — solo en facturas globales a público en general.
- `cfdi:CfdiRelacionados` (**0 a n**), cada uno con `TipoRelacion` y uno o más `cfdi:CfdiRelacionado UUID="…"`. Claves de la Guía de llenado (p. 14): `01` nota de crédito, `02` nota de débito, `03` devolución de mercancía, `04` **sustitución de los CFDI previos**, `05` traslados facturados previamente, `06` factura generada por los traslados previos, `07` aplicación de anticipo. El `catCFDI.xsd` vigente también enumera `08` y `09`; la Guía no los describe (**sin confirmar** su vigencia; no afectan aquí).
- `cfdi:Emisor`: `Rfc`, `Nombre`, `RegimenFiscal` (requeridos), `FacAtrAdquirente`.
- `cfdi:Receptor`: `Rfc`, `Nombre`, `DomicilioFiscalReceptor`, `RegimenFiscalReceptor`, `UsoCFDI` (requeridos), `ResidenciaFiscal`, `NumRegIdTrib`.
- `cfdi:Conceptos` → `cfdi:Concepto` (**1 a n**):
  - `ClaveProdServ` (catálogo `c_ClaveProdServ`), `NoIdentificacion` (SKU o número de parte del emisor, opcional), `Cantidad`, `ClaveUnidad` (catálogo `c_ClaveUnidad`), `Unidad` (texto del emisor, opcional), `Descripcion`, `ValorUnitario`, `Importe` (= cantidad × valor unitario), `Descuento`, `ObjetoImp` (`01`–`08` en el catálogo actual; `01` = no objeto de impuesto).
  - `cfdi:Impuestos` del concepto → `Traslados/Traslado` y `Retenciones/Retencion`, cada uno con `Base`, `Impuesto` (`001` ISR, `002` IVA, `003` IEPS), `TipoFactor` (`Tasa`, `Cuota`, `Exento`), `TasaOCuota` e `Importe`. En un traslado `Exento` no van `TasaOCuota` ni `Importe`.
  - `cfdi:ACuentaTerceros`, `cfdi:InformacionAduanera`, `cfdi:CuentaPredial` (0 a n), `cfdi:ComplementoConcepto`, `cfdi:Parte` (0 a n).
- `cfdi:Impuestos` del comprobante (resumen): `TotalImpuestosTrasladados`, `TotalImpuestosRetenidos`, y la lista `Retenciones/Retencion` (`Impuesto`, `Importe`) y `Traslados/Traslado` (`Base`, `Impuesto`, `TipoFactor`, `TasaOCuota`, `Importe`), agrupados por impuesto, factor y tasa. No existe en T, P ni N.
- `cfdi:Complemento` (0 o 1) — trae **obligatoriamente** el `tfd:TimbreFiscalDigital` y, según el caso, otros complementos (pagos, impuestos locales, etc.).
- `cfdi:Addenda` (0 o 1) — extensiones libres del emisor. La Guía (p. 57 y pregunta 19, p. 83) permite poner ahí, en contratos de obra pública, penalizaciones e incumplimientos. El XSLT de la cadena original no la menciona: **no entra en el sello** y puede cambiar sin invalidar el CFDI.

### Timbre Fiscal Digital 1.1

Espacio `http://www.sat.gob.mx/TimbreFiscalDigital`, prefijo `tfd`, `Version="1.1"`. Atributos requeridos: `UUID` (36 caracteres, `[a-f0-9A-F]{8}-…`), `FechaTimbrado` (`AAAA-MM-DDThh:mm:ss`, **hora de la Zona Centro de México**), `RfcProvCertif` (el PAC), `SelloCFD`, `NoCertificadoSAT`, `SelloSAT`; `Leyenda` opcional. <http://www.sat.gob.mx/sitio_internet/cfd/TimbreFiscalDigital/TimbreFiscalDigitalv11.xsd>

Las dos fechas no tienen zona y no comparten la misma: `Fecha` es la hora local del emisor y `FechaTimbrado` la del centro. Para ordenar o filtrar por día conviene usar `FechaTimbrado` con `America/Mexico_City`; si se usa `Fecha`, saber que en zonas como Baja California o Quintana Roo no es la del centro.

## 2. Qué guardar

### Para el cuadre de hoy

Una fila por factura:

| Campo | De dónde | Para qué |
|---|---|---|
| `uuid` (único, mayúsculas) | `tfd:TimbreFiscalDigital/@UUID` | Llave; consulta de estatus; ligar notas y pagos. |
| `tipo` | `@TipoDeComprobante` | Solo `I` se liga y cuadra (mapa #434). |
| `rfc_emisor`, `nombre_emisor` | `cfdi:Emisor` | Mostrar en la bandeja solo si el RFC es de un proveedor registrado. |
| `rfc_receptor`, `nombre_receptor` | `cfdi:Receptor` | Debe ser el RFC de la empresa; bloquea ligar a un pedido de otra empresa. |
| `serie`, `folio` | `@Serie`, `@Folio` | Mostrar; lo que la gente reconoce como «número de factura». |
| `fecha_emision` | `@Fecha` | Mostrar. |
| `fecha_timbrado` | `tfd/@FechaTimbrado` | Ordenar y filtrar. |
| `metodo_pago`, `forma_pago` | `@MetodoPago`, `@FormaPago` | PPD avisa que llegarán complementos de pago. |
| `moneda`, `tipo_cambio` | `@Moneda`, `@TipoCambio` | Cuadrar contra un pedido en pesos. |
| `subtotal`, `descuento`, `total` | raíz | Cuadre. |
| `total_trasladados`, `total_retenidos` | `cfdi:Impuestos` | Cuadre (el pedido puede o no incluir IVA). |
| `sello_ultimos_8` | últimos 8 caracteres de `@Sello` | Arma la expresión `&fe=` de la consulta. |
| `estatus`, `es_cancelable`, `estatus_cancelacion`, `validacion_efos`, `consultado_en` | respuesta del SAT | Marcar cancelada y sacarla del cuadre; mostrar el aviso EFOS. |
| `archivo` | XML original en R2 | Fuente de verdad para la segunda etapa. |

Una tabla aparte de **CFDI relacionados** (`uuid_factura`, `tipo_relacion`, `uuid_relacionado`): con ella se resuelven después la sustitución (`04`) y las notas de crédito (`01`), sin volver al XML.

### Para ligar conceptos a insumos mañana

Una tabla de conceptos, en el orden del XML: `numero` (posición), `clave_prod_serv`, `no_identificacion`, `cantidad`, `clave_unidad`, `unidad`, `descripcion`, `valor_unitario`, `importe`, `descuento`, `objeto_imp`, más los traslados y retenciones del concepto (en otra tabla o en un JSON con `base`, `impuesto`, `tipo_factor`, `tasa_o_cuota`, `importe`). `NoIdentificacion` y `Descripcion` son lo que más ayuda a reconocer el mismo material entre facturas del mismo proveedor; `ClaveProdServ` es demasiado gruesa para identificar un insumo.

Como el XML completo queda en R2, la tabla de conceptos puede llenarse ahora o en la segunda etapa, releyendo los archivos. Llenarla ahora cuesta poco y deja probado el lector.

### Notas de crédito (E) y complementos de pago (P)

El mapa decide que se guardan sin cuadrar. Lo que vale extraer desde ya, porque es barato y es lo que los cuadrará después:

- **E (egreso)**: se lee igual que una I (mismo esquema, mismos conceptos e impuestos). Lo nuevo es su `CfdiRelacionados` con `TipoRelacion="01"` y los UUID de las facturas que acredita; con la tabla de relacionados queda guardado. En una E, `FormaPago` repite la de la factura de origen (Guía, p. 7).
- **P (pago)**: `SubTotal` y `Total` valen 0 y no hay `FormaPago`, `MetodoPago` ni nodo `Impuestos` (Guía, p. 8-11). Lo útil está en el complemento `pago20:Pagos` (espacio `http://www.sat.gob.mx/Pagos20`, `Version="2.0"`) dentro de `cfdi:Complemento`: `Totales/@MontoTotalPagos`, y por cada `Pago` (1 a n) `FechaPago`, `FormaDePagoP`, `MonedaP`, `TipoCambioP`, `Monto` y sus `DoctoRelacionado` (1 a n) con `IdDocumento` (**el UUID de la factura PPD pagada**), `Serie`, `Folio`, `MonedaDR`, `EquivalenciaDR`, `NumParcialidad`, `ImpSaldoAnt`, `ImpPagado`, `ImpSaldoInsoluto`, `ObjetoImpDR`. Guardar una fila por `DoctoRelacionado` (`uuid_pago`, `fecha_pago`, `uuid_factura`, `num_parcialidad`, `imp_pagado`, `imp_saldo_insoluto`, `moneda`) basta para cuadrar después pagos contra facturas. <http://www.sat.gob.mx/sitio_internet/cfd/Pagos/Pagos20.xsd>

### Sustitución

La Guía de llenado (pregunta 42, p. 91-92) fija el orden: el emisor timbra primero el CFDI correcto con `TipoRelacion="04"` y el UUID del anterior, y después cancela el anterior con motivo `01` («Comprobante emitido con errores con relación») indicando el UUID nuevo. Es decir: **la factura nueva llega antes de que la vieja salga cancelada**, y la nueva dice a cuál sustituye. Con la tabla de relacionados y la consulta de estatus, la app puede detectar «esta factura sustituye a una ya ligada» al subirla, sin esperar al cron. Qué hacer entonces queda en «Not yet specified» del mapa.

## 3. Cómo leer el XML sin riesgo

### Riesgos

La documentación de Python (sección «XML security») enumera los ataques que importan: *billion laughs* y *quadratic blowup* (expansión de entidades), *decompression bomb* y *large tokens*. El parser estándar usa Expat, que «by default … does not access local files or create network connections»; las versiones de Expat menores a 2.7.2 pueden ser vulnerables a los tres primeros. <https://docs.python.org/3.13/library/xml.html#xml-security>

El Python del proyecto en Windows (3.13.14) trae Expat 2.8.1 (`pyexpat.EXPAT_VERSION`). **Sin confirmar** la versión en la imagen de Render: depende de si ese Python usa la copia de Expat que trae o la del sistema. Es una razón más para no confiar en el parser estándar a secas.

### Recomendación: `defusedxml`

`defusedxml` 0.7.1 (última versión estable en PyPI, de marzo de 2021; las 0.8.0rc son de 2023 y siguen en pre-release). Sus funciones aceptan `forbid_dtd` (por omisión `False`), `forbid_entities` (por omisión `True`) y `forbid_external` (por omisión `True`). Un CFDI no lleva DOCTYPE, así que se puede pedir `forbid_dtd=True` y rechazar cualquier documento que lo traiga. El módulo `defusedxml.lxml` está **deprecado**: no usarlo. <https://pypi.org/project/defusedxml/>

Es una dependencia nueva (el `pyproject.toml` no la trae), pura Python y sin dependencias. Un esbozo:

```python
from defusedxml.ElementTree import fromstring

NS = {
    "cfdi": "http://www.sat.gob.mx/cfd/4",
    "tfd": "http://www.sat.gob.mx/TimbreFiscalDigital",
    "pago20": "http://www.sat.gob.mx/Pagos20",
}
LIMITE = 2 * 1024 * 1024  # bytes; ver «tamaño» abajo


def leer(contenido: bytes):
    if len(contenido) > LIMITE:
        raise ValueError("XML demasiado grande")
    raiz = fromstring(contenido, forbid_dtd=True)  # forbid_entities y forbid_external ya son True
    if raiz.tag != "{http://www.sat.gob.mx/cfd/4}Comprobante" or raiz.get("Version") != "4.0":
        raise ValueError("No es un CFDI 4.0")
    tfd = raiz.find("cfdi:Complemento/tfd:TimbreFiscalDigital", NS)
    ...
```

Notas:

- Pasar **bytes**, no `str`: el XML declara su codificación (UTF-8) y el parser la respeta.
- Buscar por espacio de nombres, no por prefijo: el emisor puede usar otros prefijos.
- Rechazar con un mensaje claro lo que no sea `cfdi:Comprobante` 4.0 (un CFDI 3.3, cuyo espacio es `http://www.sat.gob.mx/cfd/3`, o un acuse de cancelación).
- El archivo **no viene comprimido**: si algún día se aceptan ZIP (la descarga masiva del SAT los entrega así), topar el tamaño descomprimido, no solo el del ZIP.

### Si se prefiere lxml

lxml 6.1.3 es la versión actual (septiembre de 2026). Desde la 5.0 «lxml no longer expands external entities (XXE) by default»; el nuevo valor por omisión es `resolve_entities='internal'` <https://lxml.de/5.0/changes-5.0.0.html>. `no_network` viene encendido <https://lxml.de/parsing.html>. El FAQ recomienda, para contenido no confiable, `resolve_entities=False` y rechazar el documento si `root.iter(etree.Entity)` encuentra referencias <https://lxml.de/FAQ.html>. Según defusedxml, lxml protege contra *billion laughs* pero no contra *quadratic blowup*. Para leer un CFDI, lxml no aporta nada sobre defusedxml y es una dependencia binaria más; solo haría falta para validar contra el XSD o aplicar el XSLT.

### Validar contra el XSD

No hace falta. El XSD del CFDI importa `catCFDI.xsd`, que pesa **5.98 MB** (medido el 2026-11-09), cambia con cada versión de catálogos (la página del Anexo 20 enlaza `catCFDI_V_4_20261106.xls`, del 6 de noviembre de 2026) y obliga a usar lxml. El PAC ya validó la estructura antes de timbrar. Basta con comprobar, al leer, lo que la app usa: que existan el UUID, los RFC, el total y la moneda, y que los montos sean decimales.

### Tamaño típico

**Sin confirmar en una fuente primaria**: el Anexo 20 no fija un tamaño máximo del CFDI. Por estructura, un CFDI con unos pocos conceptos pesa del orden de 5 a 15 KB: el atributo `Certificado` es un certificado X.509 en base64 (unos 2 KB) y hay tres sellos de unos 344 caracteres cada uno. Cada concepto con sus impuestos añade del orden de 0.5 a 1 KB. Un tope de 2 MB deja lugar a miles de conceptos y está muy por debajo de los 10 MB que hoy acepta `archivos` para imágenes. Conviene medir las primeras facturas reales de los proveedores y ajustar.

## 4. La consulta pública de estatus

### El servicio

- **URL:** `https://consultaqr.facturaelectronica.sat.gob.mx/ConsultaCFDIService.svc`, WSDL en `?wsdl` / `?singleWsdl`. SOAP 1.1, `BasicHttpBinding`, operación `Consulta`, `SOAPAction` `http://tempuri.org/IConsultaCFDIService/Consulta`. La política del WSDL pide HTTPS con `RequireClientCertificate="false"`: **no hay credenciales, e.firma ni certificado de cliente**. (Documentación del Servicio de Consulta de CFDI v1.4, sección 2, y el WSDL vivo.)
- **Entrada:** un solo texto, `expresionImpresa`, la misma que va en el QR de la representación impresa. El Anexo 20, rubro I.D, define sus partes: `id` (UUID), `re` (RFC del emisor), `rr` (RFC del receptor), `tt` (total, hasta 18 enteros y 6 decimales, «se deben omitir los ceros no significativos») y `fe` (los 8 últimos caracteres del sello del emisor). Su propio ejemplo, sin embargo, rellena con ceros: `tt=0000014300.000000`.
- **Salida (`Acuse`):** cinco textos, todos opcionales en el WSDL: `CodigoEstatus`, `Estado`, `EsCancelable`, `EstatusCancelacion` y `ValidacionEFOS`.

### Códigos documentados por el SAT

- `CodigoEstatus`: `N - 601` «La expresión impresa proporcionada no es válida» (no respeta el formato); `N - 602` «Comprobante no encontrado» (el UUID no está en la base del SAT); `S - Comprobante obtenido satisfactoriamente`.
- `ValidacionEFOS`: `200` el emisor no está en la lista de Empresas que Facturan Operaciones Simuladas (art. 69-B del CFF); `201` ni el emisor ni los RFC a cuenta de terceros están; `100` el emisor está en la lista; `101`–`104` combinaciones de emisor y terceros en la lista. Para 100–104 el SAT pide mostrar un aviso: si el receptor dio efectos fiscales a esa factura, tiene 30 días desde la publicación para acreditar la operación o corregirse. Vale mostrarlo en la bandeja; es dato del SAT, no regla de la app.
- **Capacidad:** «hasta 2 millones de consultas por hr.»; como las consultas pegan a bases transaccionales, el SAT «solicita no aumentar la cantidad de consultas por hora». No publica un límite por cliente ni un mecanismo de bloqueo (**sin confirmar** si bloquea por IP; no está documentado).

Fuente de esta sección: *Documentación del Servicio de Consulta de CFDI* v1.4, enlazada desde <https://www.sat.gob.mx/consultas/20585/conoce-los-servicios-especializados-de-validacion> (PDF: `https://www.sat.gob.mx/cs/Satellite?blobcol=urldata&blobkey=id&blobtable=MungoBlobs&blobwhere=1461175223997&ssbinary=true`).

### Lo que el SAT no documenta (sin confirmar)

La documentación del SAT **no enumera** los valores de `Estado`, `EsCancelable` ni `EstatusCancelacion`. Los que siguen vienen de la librería `phpcfdi/sat-estado-cfdi` (fuente secundaria, pero muy usada y mantenida) y de la respuesta real:

- `Estado`: `Vigente`, `Cancelado`, `No Encontrado` (este último sí se vio en las llamadas reales).
- `EsCancelable`: `Cancelable sin aceptación`, `Cancelable con aceptación`, `No cancelable`.
- `EstatusCancelacion`: vacío si nadie pidió cancelar; `En proceso` (el receptor aún no responde), `Cancelado sin aceptación`, `Cancelado con aceptación`, `Plazo vencido` (se canceló porque el receptor no respondió a tiempo), `Solicitud rechazada`.

Por eso conviene que la app **guarde los textos tal como llegan** y derive de ellos solo dos cosas: «cancelada» (`Estado == "Cancelado"`) y «en proceso de cancelación» (`EstatusCancelacion == "En proceso"`), con cualquier otro texto tratado como desconocido y mostrado tal cual.

> **Desde el 2026-12-21** ([ADR 0035](../adr/0035-el-estatus-en-el-sat-decide-que-cuenta-y-cuantas-consultas-esperan-a-la-vez.md)), la app deriva una tercera: «no encontrado» (`Estado == "No Encontrado"`, con `N - 601` o `N - 602`). Lo que el SAT no encuentra no cuenta, no resta ni se liga hasta que lo reconozca, y cada envío del script lo vuelve a consultar.

### Llamadas reales (2026-11-09)

1. `?re=AAA010101AAA&rr=XAXX010101000&tt=1234.56&id=…` → `N - 601`, `Estado` «No Encontrado», `ValidacionEFOS` `200`. El RFC inventado del emisor hace inválida la expresión.
2. La expresión del ejemplo del Anexo 20 (`?id=5803EB8D-…&re=VISM990101474&rr=XAXX010101000&tt=14300.00&fe=rH8/bw==`) → `N - 602` «Comprobante no encontrado», con `EsCancelable`, `EstatusCancelacion` y `ValidacionEFOS` vacíos.
3. Los mismos datos en orden `re, rr, tt, id` y **sin `fe`** → también `N - 602`. El servicio acepta ese orden y no exige `fe`.

No se probó con un CFDI vigente real, así que **no se vio una respuesta «S»** ni el formato que el servicio espera para `tt` en ese caso. La primera prueba con una factura real debe confirmar que `tt` funciona con el `Total` tal como viene en el XML; si no, probar el relleno del ejemplo del Anexo 20 (10 enteros y 6 decimales).

### Cancelación y aceptación del receptor

- El artículo 29-A del CFF (párrafo reformado DOF 07-11-2025): un CFDI puede cancelarse «a más tardar en el mes en el cual se deba presentar la declaración anual» del ejercicio en que se expidió «y siempre que la persona a favor de quien se expidan acepte su cancelación»; el SAT fija por reglas la forma de aceptar. <https://www.diputados.gob.mx/LeyesBiblio/pdf/CFF.pdf>
- El Anexo 20 (rubro I.C) describe el servicio de cancelación del **emisor**: autenticado, firmado con su certificado de sello, motivos `01`–`04`, y `FolioSustitucion` obligatorio con motivo `01`. No es algo que la app use; solo explica de dónde salen los estados.
- **Sin confirmar en fuente primaria:** que el receptor tenga 3 días hábiles para responder y que, si no responde, el CFDI se cancele («Plazo vencido»), así como la lista de casos que se cancelan sin aceptación (montos de hasta 1 000 pesos, cancelación al día siguiente de la emisión, público en general, nómina…). Esas reglas están en la Resolución Miscelánea Fiscal (reglas 2.7.1.34 y 2.7.1.35); solo se encontraron resúmenes de terceros, que además dicen que la RMF 2026 sacó de la vía rápida de los 1 000 pesos a los CFDI con complemento de pago.

**Consecuencia para el cron:** el estado de una factura puede cambiar meses después de subirla (hasta la declaración anual del año siguiente) y pasar por «En proceso» varios días. Basta con revisar en el cron las facturas no canceladas de los últimos ~18 meses; una cancelada no vuelve a vigente. La frecuencia queda en «Not yet specified» del mapa.

### Cómo llamarlo desde Django

El servicio es un SOAP de una operación con respuesta plana, así que no hace falta una librería SOAP (`zeep` sería una dependencia más). Basta con armar el sobre a mano (la expresión en un CDATA o escapada), mandarlo con `urllib.request` o con el cliente HTTP que ya use el proyecto, con un `timeout` corto, y leer la respuesta con `defusedxml` (la respuesta del SAT también es XML de afuera). Espacios de la respuesta: `http://tempuri.org/` para `ConsultaResponse`/`ConsultaResult` y `http://schemas.datacontract.org/2004/07/Sat.Cfdi.Negocio.ConsultaCfdi.Servicio` para los cinco campos.

Que el SAT no responda o tarde no debe impedir subir la factura: se guarda con estatus «sin consultar» y el cron la reintenta.

## 5. ¿Validar el sello y la cadena original?

> **Actualización del 2026-12-21** ([ADR 0038](../adr/0038-un-comprobante-solo-entra-si-su-sello-coincide-con-su-contenido.md)). Sí: la app verifica el sello del emisor de cada comprobante al subirlo (`cfdi.sello`). La factura ya mueve lo por pagar, y la consulta no ve un cambio de tipo ni de moneda: con el UUID, los RFC y el total intactos, el SAT responde «Vigente». La hoja oficial de la cadena original la trae `satcfdi` con sus inclusiones copiadas localmente, y libxslt la procesa sin red: medido, 20 cadenas en 7 ms. El certificado se valida contra las autoridades del SAT que trae `satcfdi`, en la fecha en que empezó. El `SelloSAT` sigue sin verificarse. Lo de abajo se conserva como se escribió.

**No en esta etapa.** Razones:

- El sello del emisor se calcula con SHA-256 y RSA sobre la cadena original (Anexo 20, rubro I.B). La cadena original se arma con el XSLT oficial `cadenaoriginal_4_0.xslt`, que declara `version="2.0"` e incluye 33 hojas remotas, una por complemento. lxml (libxslt) implementa XSLT 1.0. **Sin confirmar** si el XSLT oficial funciona tal cual con libxslt (la comunidad lo hace, pero el SAT no lo garantiza) y en todo caso habría que copiar y mantener las 33 hojas localmente, porque no se debe descargar XSLT remoto al vuelo.
- Validar el `SelloSAT` del timbre exige además los certificados del SAT por `NoCertificadoSAT`, que se descargan aparte.
- Lo que el sello protege, que nadie alteró el XML después de timbrarlo, se cubre en la práctica con la consulta: el SAT responde por UUID, RFC emisor, RFC receptor y total. Si un XML alterado cambia esos datos, la consulta da `N - 602` o no coincide. Si altera solo los conceptos, la consulta no lo ve; para facturas **informativas** que no bloquean nada es un riesgo aceptable, y la Addenda, que tampoco entra en el sello, puede cambiar de todos modos.
- Si algún día la factura bloquea pagos o alimenta la contabilidad, se revisa: el sello del emisor se puede verificar con `cryptography` (RSA PKCS#1 v1.5 + SHA-256) usando el `Certificado` que viene en el propio XML, una vez resuelta la cadena original.

## Fuentes

- XSD del CFDI 4.0: <http://www.sat.gob.mx/sitio_internet/cfd/4/cfdv40.xsd>
- Tipos de datos: <http://www.sat.gob.mx/sitio_internet/cfd/tipoDatos/tdCFDI/tdCFDI.xsd>
- Catálogos: <http://www.sat.gob.mx/sitio_internet/cfd/catalogos/catCFDI.xsd>
- Timbre Fiscal Digital 1.1: <http://www.sat.gob.mx/sitio_internet/cfd/TimbreFiscalDigital/TimbreFiscalDigitalv11.xsd>
- Complemento de pagos 2.0: <http://www.sat.gob.mx/sitio_internet/cfd/Pagos/Pagos20.xsd>
- Cadena original 4.0: <http://www.sat.gob.mx/sitio_internet/cfd/4/cadenaoriginal_4_0/cadenaoriginal_4_0.xslt>
- Página del Anexo 20 (documentos, guía y catálogos vigentes): <http://omawww.sat.gob.mx/tramitesyservicios/Paginas/anexo_20.htm>
- Anexo 20 (DOF 13-01-2022): <http://omawww.sat.gob.mx/tramitesyservicios/Paginas/documentos/Anexo20_2022.pdf>
- Guía de llenado del CFDI: <http://omawww.sat.gob.mx/tramitesyservicios/Paginas/documentos/Anexo_20_Guia_de_llenado_CFDI.pdf>
- Servicio de consulta, WSDL: <https://consultaqr.facturaelectronica.sat.gob.mx/ConsultaCFDIService.svc?singleWsdl>
- Servicios de validación del SAT: <https://www.sat.gob.mx/consultas/20585/conoce-los-servicios-especializados-de-validacion>
- Código Fiscal de la Federación: <https://www.diputados.gob.mx/LeyesBiblio/pdf/CFF.pdf>
- Python, XML security: <https://docs.python.org/3.13/library/xml.html#xml-security>
- defusedxml: <https://pypi.org/project/defusedxml/>
- lxml: <https://lxml.de/FAQ.html>, <https://lxml.de/parsing.html>, <https://lxml.de/5.0/changes-5.0.0.html>
- Secundaria (valores de `Estado`, `EsCancelable` y `EstatusCancelacion`): <https://github.com/phpcfdi/sat-estado-cfdi>

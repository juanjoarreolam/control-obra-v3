# Formato de estimación al cliente (Infonavit)

Hallazgos del ticket [Conseguir el formato Excel de estimación de Infonavit](https://github.com/juanjoarreolam/control-obra-v2/issues/4).

> **Datos sensibles:** el archivo analizado es una estimación real y vive fuera del repo
> (`C:\Users\usuario\Documents\infonavit-control-obra\`). Aquí solo se documenta su estructura;
> no se copian importes, nombres ni números de contrato.

## Cómo se trabaja hoy

- **No hay plantilla vacía.** Cada estimación se hace copiando el `.xlsx` de la anterior y editándolo.
- **Lo que recibe Infonavit es un PDF**, impreso desde el Excel, con las firmas como imagen. El `.xlsx` es solo la herramienta para armarlo.
- **Periodicidad quincenal** (1-15 y 16-fin de mes), según los periodos de la carátula.
- **Los conceptos son del catálogo de Infonavit**, no de Opus: claves tipo `VIV-MU-4.2.1`, `VIV-EL-4.3.1`, con cantidad contractual y **precio alzado (P.A.) por unidad**. Opus es el costo interno; no hay correspondencia 1 a 1.

## Estructura del libro

Cinco hojas, todas en horizontal, con escala de impresión de 34-40 %, área de impresión definida, títulos repetidos (filas 1-5) y saltos de página manuales. Cada página repite un **encabezado del contrato** y un pie de **firmas** (Realizó: representante legal de la empresa; Autorizó: gerente estatal de obras de Infonavit).

**Encabezado del contrato** (igual en todas las hojas): nombre del proyecto, empresa, ubicación, número de contrato, periodo y monto del contrato, número de viviendas contractual, monto por vivienda (monto / viviendas), anticipos (número, periodo, monto), convenios modificatorios (número, periodo, monto, tipo), apoyo complementario, número de estimación, periodo y fecha de la estimación, viviendas a construir en el periodo y número de hoja ("01 de 04").

| Hoja | Contenido | Granularidad |
|---|---|---|
| **Carátula** | Tabla con **todas las estimaciones del contrato** (la actual y las anteriores): número, periodo de ejecución, importe, % de avance financiero y físico (importe / monto del contrato), amortización de anticipo, amortización del apoyo complementario, deducciones, retenciones, penalizaciones, totales y líquido a pagar. Abajo: saldo por ejercer, saldo por amortizar, saldo del apoyo complementario, notas al pie (por ejemplo, retenciones aplicadas o liberadas) e instructivo de llenado. | Una fila doble (financiero/físico) por estimación |
| **Estimación** | Concepto por concepto, agrupado por partida (`4.2 Obra civil`, `4.3 Instalaciones`…): clave, descripción, cantidad contractual, P.A., importe presupuestado (cant. × P.A.), volumen de la estimación anterior, acumulado anterior, de esta estimación y acumulado; importe de esta estimación (vol. × P.A.). Total por hoja, acumulado y total de la estimación. | Un renglón por concepto del catálogo |
| **Generador** | Una sección por concepto estimado: unidad (`Lote`), cantidad y **localización: lote/manzana, edificio (`M1`, `N1`…), nivel (`N1`-`N3`) y orientación de la vivienda**. El total cuadra con "esta estimación" del concepto. | Un renglón por ubicación ejecutada |
| **Croquis** | Una página por concepto (o grupo de conceptos) con clave, concepto y unidades, más **planos de conjunto** con los lotes de los edificios coloreados según el programa de entregas acordado al inicio. **Los planos no cambian entre estimaciones**; a veces llevan anotaciones de texto en celdas (por ejemplo, lotes instalados por nivel). | Una página por concepto |
| **Reporte Fotográfico** | Misma división por concepto; fotos de lo ejecutado. | Una página por concepto |

Todas las fórmulas son simples (`=+H*J`, `SUM`, referencias a `Caratula!Q7`/`Q8`). La carátula tiene capturadas a mano las estimaciones anteriores (importes y periodos), no las calcula.

## Contenido técnico del `.xlsx`

| Elemento | Cantidad | Notas |
|---|---|---|
| Celdas combinadas | 3 671 | Sobre todo en Carátula (2 228) |
| Fórmulas | 384 | Simples |
| Imágenes ancladas | 130 (46 archivos) | Logos, firmas, fotos JPEG, planos en **EMF** (9 archivos de 1.5 a 6.7 MB) |
| Formas / cuadros de texto | 2 | Bloque de firmas de la Carátula |
| Nombres definidos | 180 | Casi todos rotos (`#REF!`), heredados de copias anteriores; los válidos son las áreas y títulos de impresión |
| Vínculo externo | 1 | A otra copia de una estimación anterior en una carpeta de Descargas; residuo de copiar y pegar |
| Tamaño | 21.6 MB | Casi todo por los EMF |

## Prueba de ida y vuelta con openpyxl 3.1.5

Se abrió el archivo real, se cambiaron dos celdas y se guardó (carga 2.5 s, guardado 0.9 s):

| Se conserva | Se pierde o se altera |
|---|---|
| Celdas combinadas, fórmulas, saltos de página, áreas y títulos de impresión, configuración de página (orientación y escala), vínculo externo | **Las 10 imágenes EMF de Croquis** (los planos de conjunto) |
| 120 de las 130 imágenes (fotos, logos y firmas en PNG/JPEG) | **Los 2 cuadros de texto de la Carátula** (bloque de firmas) |
| | Los binarios de configuración de impresora y los metadatos de comentarios (cosmético) |
| | La deduplicación de imágenes: se escriben 120 archivos en lugar de 46 |

**Conclusión:** rellenar *este* archivo con openpyxl no sirve tal cual, porque perdería los planos y las firmas. Hay salidas: plantilla limpia con los planos convertidos a PNG y las firmas en celdas o como imagen; generar el libro desde cero (XlsxWriter sí escribe cuadros de texto y EMF); o **generar el PDF directamente**, ya que lo único que recibe Infonavit es el PDF. Elegir entre ellas es una decisión aparte.

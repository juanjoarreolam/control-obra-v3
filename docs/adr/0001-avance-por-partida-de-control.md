# El avance se captura por partida de control, no por concepto

> **Enmienda del 2026-12-05** ([ADR 0031](0031-el-avance-se-captura-en-porcentaje-entero-o-en-la-cantidad-de-su-medida.md)). El avance ya no va «en % por pasos (0/25/50/75/100)»: es un % entero de 0 a 100, capturado en % o en la cantidad de su medida, y se guarda el %. Los pasos 0, 25, 50, 75 y 100 se quedan como atajos. Un agrupador como partida no tiene medida del avance y se sigue capturando en %, ahora libre. La cantidad es un dato de captura: no es otra forma de pagar ni de estimar. El texto original y las notas anteriores se conservan abajo.

_Sustituido en parte por el [ADR 0011](0011-avance-por-partida-de-control-y-lote.md): la ubicación en vertical es el lote (edificio), y el nivel es una etiqueta de la partida de control._

_Enmendado por el [ADR 0018](0018-un-concepto-tambien-puede-ser-partida-de-control.md): una partida de control puede ser también un concepto, y control de obra decide en cada rama hasta dónde bajar; la consecuencia «salvo que alguien elija ese concepto como partida de control» la app no la permitía hasta entonces._

El avance se registra por **partida de control × ubicación**, en % por pasos (0/25/50/75/100). La partida de control es un agrupador del presupuesto de Opus, elegido al importar, y los conceptos que cuelgan de él heredan su avance. En vivienda vertical, la ubicación más fina es el nivel del edificio, no la vivienda. Se eligió así porque capturar por concepto supondría unos 147 renglones por edificio cada quincena, algo que no se sostiene en obra desde el celular. A la vez, ligar el avance a agrupadores del propio presupuesto conserva el avance financiero, ponderado con los importes de Opus, sin mantener una lista de actividades aparte.

## Considered Options

- **Concepto de Opus × ubicación:** lo más exacto para costo real contra presupuesto, pero la captura en obra es inviable.
- **Lista propia de actividades de control por prototipo:** la captura más simple, pero pierde el vínculo directo con el presupuesto y hay que mantenerla a mano.

## Consequences

- No se puede saber el avance de un concepto individual, salvo que alguien elija ese concepto como partida de control al importar.
- Pasar después a avance por concepto exigiría reconstruir el historial ya capturado; ir de concepto a partida sí habría sido trivial.
- Las unidades que cobra Infonavit (por vivienda, por losa) se derivan del avance por nivel; esa traducción se decide en el ticket del catálogo del contrato.

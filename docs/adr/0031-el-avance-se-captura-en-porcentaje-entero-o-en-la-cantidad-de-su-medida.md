# El avance se captura en % entero o en la cantidad de su medida; se guarda el %

El avance de una partida de control en una ubicación es un **% entero de 0 a 100**, y se captura de dos maneras:

- **En %**, con un entero libre de 0 a 100: un trabajo al 40 % se registra al 40 %, no al 25 ni al 50. Se quedan los atajos 0, 25, 50, 75 y 100.
- **En la cantidad acumulada hecha** (no la de hoy), en la **medida del avance** de la partida en el lote de la captura: «18 de 40 M2 → 45 %».

Lo que se guarda es el %. La cantidad es un dato de captura: la app la convierte al % que le corresponde y guarda ese % como el avance, junto a una instantánea de con qué se capturó. El % guardado es lo que siguen leyendo el % físico, lo devengado del contratista, el valor ganado, cobro y el programa, sin cambiar su regla: importe × % / 100, así que 40 % de un importe de $1,250.50 pesa $500.20.

Se eligió así porque en obra no se piensa en pasos de 25 %: se sabe que van 18 de los 40 m² de cimbra, o 3 de las 5 barrenanclas, y había que traducirlo a mano y redondear al paso más cercano. Con pasos fijos, el % físico, lo devengado y el valor ganado iban a saltos de 25 %, y una partida al 40 % se registraba al 25 o al 50. Guardar el % y no la cantidad deja quieto todo lo que ya manda dinero.

## La regla de conversión

En el servidor vive en un solo lugar, las reglas del avance (`avance.reglas.porcentaje_de`; lo vigila `tests/test_una_sola_conversion_a_porcentaje.py`), y se calcula con decimales exactos, sin punto flotante:

- **100** si la cantidad llega al total (cantidad ≥ total);
- si no, **cantidad × 100 / total, truncada**, que da a lo más 99.

| Cantidad | Total | % |
|---|---|---|
| 18 | 40 M2 | 45 |
| 40 | 40 | 100 (el límite) |
| 39.99 | 40 | 99 (el de al lado) |
| 99.9 | 100 | 99, no 100 |
| 0.29 | 1 | 29, no 28 (sin error de punto flotante) |
| 25.90 | 51.80 M3 | 50 |
| 25.89 | 51.80 M3 | 49, no 50 (trunca, no redondea al más cercano) |
| 249.40 | 498.80 M2 | 50 |
| 249.39 | 498.80 M2 | 49 |
| 498.79 | 498.80 M2 | 99 |
| 498.80 | 498.80 M2 | 100 |
| 0 | 40 | 0 (cantidad válida) |
| −0.01 | 40 | se rechaza (cantidad negativa) |

El navegador la repite para el % en vivo (`static/js/avance-en-vivo.js`, en enteros escalados, no en punto flotante), y la inversa, la menor cantidad que da un % (la de los atajos), vive en `avance.reglas.cantidad_al` y en `avanceEscrito.cantidadDe`. No hay una tabla de casos que lean los dos: las pruebas del navegador comparan, caso por caso, el % en vivo con el que guarda el servidor. Si difieren, lo que se guarda lo decide el servidor.

Truncar no acumula error porque el avance es acumulado: cada captura dice cuánto va hecho en total, no cuánto se hizo desde la anterior, así que el truncado de una no se suma al de la siguiente.

El 100 exacto solo llega con la partida completa. Por eso siguen valiendo, sin cambio, las reglas que dependen de él: la unidad estimable en cobro, «no se programa una partida al 100 %» y la cuenta de partidas al 100 % del % físico.

**Sobreejecución.** Si la cantidad pasa del total y el % cambia, se guarda 100 % con la cantidad real, y el historial la marca «más de lo presupuestado»: 130 de 120 M2 sobre una partida al 75 % guarda 100 % con 130. En el borde, 120 de 120 M2 da 100 % sin la marca y 120.01 de 120 M2 da 100 % con ella.

**Si el % no cambia, no se crea nada**, como hoy al capturar el % que ya tiene. Una cantidad nueva que da el mismo % tampoco crea captura, y la pantalla lo dice:

- 30 de 40 sobre una partida al 75 % → «sigue en 75 %: no hay cambio que registrar»; 30.39 de 40 (75.97, que trunca a 75) tampoco; 30.40 de 40 → 76 %, se registra y pide fotos.
- 130 de 120 M2 sobre una partida que ya está al 100 % → no se crea ninguna captura: «sigue en 100 %: no hay cambio que registrar».

**Bajar y subir** siguen como hoy, en cantidad o en %: sobre una partida al 45 %, 16 de 40 (40 %) pide motivo, escribir 40 % también lo pide, y 18.4 de 40 (46 %) pide de una a cinco fotos.

## La instantánea

La captura de avance y el saldo inicial de avance guardan, cuando se capturó en cantidad, la cantidad, el total y la unidad con que se capturó. Van los tres juntos o ninguno, el total es mayor que 0 y la cantidad no es negativa. La instantánea no manda dinero: dice con qué se capturó, y lo que cuenta es el %.

Las capturas que ya existen siguen valiendo, sin medida: una captura de antes en 75 % sigue en 75 % y no trae cantidad.

Con una versión nueva, el % no se mueve: una partida guardada en 45 % con «18 de 40 M2» sigue en 45 % si una versión nueva deja el total en 36. No pasa a 50 % (18 de 36), y lo devengado, lo estimado y lo pagado no se mueven.

## Qué partidas tienen medida del avance

La medida del avance es la cantidad y la unidad, en el lote de la captura y en la versión vigente, contra la que se mide el avance de una partida de control. En esta decisión:

- Una partida que es concepto ([ADR 0018](0018-un-concepto-tambien-puede-ser-partida-de-control.md)) se mide con su renglón: una de 51.80 M3 se captura «de 51.80 M3».
- Una partida de varios conceptos se mide con la suma de sus conceptos vigentes, solo si todos tienen la misma unidad: con 120.50 «M2» y 378.30 «m2», 498.80. Se suman porque la regla de unidades de Opus que ya existe compara sin mayúsculas, acentos, espacios ni puntos. Con «M2» y «ML» no tiene medida y se captura en %.
- Un agrupador, la partida por omisión del [ADR 0001](0001-avance-por-partida-de-control.md), no tiene medida en esta decisión: se captura en % libre. Elegir su medida va en otra spec.
- Tampoco tienen medida: total en cero, unidad vacía, concepto en porcentaje y concepto fuera de la vigente.

Una partida sin medida se captura solo en %.

## Los ADR que toca

- [ADR 0006](0006-estimacion-al-cliente-por-unidades-de-conteo.md), por el 100 % exacto: una unidad es estimable cuando todas sus partidas ligadas están al 100 %, y el 100 solo llega con la partida completa. Un muro con unidad de conteo «nivel» cuyo colado va en 51.75 de 51.80 M3 (99 %) no hace estimable el N1 aunque fierro y molde estén al 100 %; con 51.80 de 51.80 (100 %) sí.
- [ADR 0015](0015-nomina-semanal-por-maistro-sin-flujo.md), [ADR 0016](0016-costo-real-por-consumo-y-devengado-contra-presupuesto-ganado.md) y [ADR 0021](0021-monto-del-contrato-con-contratista-conserva-lo-devengado-de-lo-que-sale.md), porque el valor ganado de mano de obra, lo devengado de contratista y el pago van por incremento de avance y siguen saliendo de importe × % / 100, ahora con cualquier entero.
- [ADR 0020](0020-una-partida-de-control-puede-juntar-varios-conceptos.md), por la suma de los conceptos: la medida de una partida de varios conceptos es la suma de los suyos cuando comparten unidad.
- Enmienda lo que dicen de pasos el [ADR 0001](0001-avance-por-partida-de-control.md) («en % por pasos»), el [ADR 0003](0003-alcance-de-externos-en-partidas-de-control.md) («el mismo avance por pasos» y «no encaja en pasos») y el [ADR 0018](0018-un-concepto-tambien-puede-ser-partida-de-control.md) (su opción descartada y sus consecuencias), y aclara en el [ADR 0013](0013-requisicion-propuesta-desde-el-programa.md) que los pasos del programa ya no son los de la captura.

## Considered Options

- **Guardar la cantidad y recalcular el % con el total vigente:** más fiel a lo medido, pero una versión nueva con otro total movería hacia atrás lo devengado, lo estimado o lo pagado: 18 de 40 (45 %) pasaría a 18 de 36 (50 %) sin que nadie capturara nada. Por eso se guarda el %, y la cantidad queda como instantánea.
- **% con decimales:** más fino, pero no hace falta para pagar ni estimar, y cada consumidor del avance tendría que cambiar de tipo. Queda fuera.
- **Seguir en pasos de 25 %:** lo más simple, pero obliga a traducir a mano lo medido en obra y deja el % físico, lo devengado y el valor ganado a saltos de 25 %.

## Consequences

- La cantidad es un dato de captura: no es otra forma de pagar ni de estimar, ni el catálogo por cantidades que descarta el [ADR 0003](0003-alcance-de-externos-en-partidas-de-control.md). La cantidad se convierte al % y se paga y se estima por el %.
- La actividad programada sigue en pasos (0, 25, 50, 75 y 100) hasta la spec del programa, y los atajos de la captura usan esos mismos valores. Con el avance en 40 %, la semana se programa a 50, 75 o 100.
- El avance guardado sigue siendo un entero, ahora acotado de 0 a 100 en la base en lugar de una lista de pasos. Las consultas de pasos y de cambios de paso siguen devolviendo enteros, así que sus consumidores fuera de avance no cambian de tipo.
- La hoja de avance se vuelve una rejilla de captura con el campo en cantidad o en %, y la partida en un lote y el saldo inicial usan el mismo control de valor (`DESIGN.md`). El % de una captura se pinta con un solo formato común para cualquier entero, no con la etiqueta de los pasos.
- El campo de cantidad sale solo en las partidas con medida: en obras con agrupadores como partida, sale en menos renglones hasta que se decida cómo se mide un agrupador.

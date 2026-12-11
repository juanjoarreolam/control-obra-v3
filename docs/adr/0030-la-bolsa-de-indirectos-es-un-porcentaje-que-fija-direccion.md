# La bolsa de indirectos es un % que fija dirección, no el sobrecosto de Opus

> **Enmienda del 2026-12-11** (revisión de arquitectura del 11 dic, por implementar). **Lo cargado a la bolsa se cuenta al centavo**: lo recibido de sus artículos, por renglón del pedido como lo pedido (enmienda del 2026-12-11 del [ADR 0016](0016-costo-real-por-consumo-y-devengado-contra-presupuesto-ganado.md)), y los gastos indirectos, que ya se capturan al centavo. La bolsa se juzga rebasada a centavos: deja de salir «Rebasada» con «Disponible $0.00», y un rebase de un centavo que viene de los renglones del pedido es real y avisa. Se decidió porque lo recibido de los artículos se sumaba con hasta 20 decimales contra un total al centavo. El texto original y la enmienda anterior se conservan abajo.

> **Enmienda del 2026-12-09** (spec #36). La base del % es el importe de Opus de los presupuestos vigentes **sin la bolsa de la obra**: la suma del de cada concepto, el que muestran el visor y Avance a quien no ve la bolsa, de vivienda y urbanización juntos porque la bolsa es de la obra (ADR 0024), y no la explosión. Así una bolsa no depende de la otra. El total es ese importe por el %, redondeado a centavos una sola vez, sobre toda la obra. El % va de 0 a 100 con dos decimales y lo fija en la casa de la obra quien tiene «Fijar el % de indirectos» (de serie, dirección). El gasto indirecto se captura sin IVA y ya pagado: carga la bolsa por su monto sin IVA y no es por pagar. El texto original se conserva abajo.

La bolsa de indirectos de una obra es un % que dirección fija sobre el importe de Opus de los presupuestos vigentes, no los indirectos que Opus calcula. El respaldo de Opus trae la tabla `Sobrecosto` (indirectos de oficina y de campo, financiamiento, utilidad, cargos adicionales), pero en los presupuestos de la constructora el precio unitario es igual al costo directo y esa tabla no aporta nada (docs/research/estructura-respaldos-opus.md). Importarla daría una bolsa en cero; un % propio sigue a la versión vigente igual que la bolsa de la obra y lo puede cambiar dirección sin pasar por el presupuestador.

## Consequences

- Si un día los presupuestos traen sobrecosto, importarlo es otra decisión: este % no se reemplaza solo.
- Los indirectos no entran al % físico ni al presupuesto ganado: solo al costo real, contra la bolsa.

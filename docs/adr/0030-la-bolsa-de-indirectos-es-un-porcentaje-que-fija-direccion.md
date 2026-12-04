# La bolsa de indirectos es un % que fija dirección, no el sobrecosto de Opus

La bolsa de indirectos de una obra es un % que dirección fija sobre el importe de Opus de los presupuestos vigentes, no los indirectos que Opus calcula. El respaldo de Opus trae la tabla `Sobrecosto` (indirectos de oficina y de campo, financiamiento, utilidad, cargos adicionales), pero en los presupuestos de la constructora el precio unitario es igual al costo directo y esa tabla no aporta nada (docs/research/estructura-respaldos-opus.md). Importarla daría una bolsa en cero; un % propio sigue a la versión vigente igual que la bolsa de la obra y lo puede cambiar dirección sin pasar por el presupuestador.

## Consequences

- Si un día los presupuestos traen sobrecosto, importarlo es otra decisión: este % no se reemplaza solo.
- Los indirectos no entran al % físico ni al presupuesto ganado: solo al costo real, contra la bolsa.

# La carátula se deriva del contrato y cada estimación la sobrescribe con motivo

Los montos de la carátula de la estimación al cliente **se calculan del contrato** y control de obra solo los **sobrescribe con motivo** en la estimación donde haga falta. El contrato lleva una lista de anticipos, un apoyo complementario opcional, un % de retención y sus convenios modificatorios; la amortización de cada estimación es el % que los anticipos (y, aparte, el apoyo) representan del monto del contrato aplicado al importe de la estimación hasta agotar el saldo por amortizar; la retención es el % del contrato sobre el importe y su liberación es una retención negativa con nota al pie; las deducciones y las penalizaciones son renglones de texto libre con monto que se capturan en el borrador. Todo lo demás (importe, % financiero y físico, saldos por ejercer y por amortizar, acumulados por concepto, monto por vivienda) se deriva. Se eligió así porque el Excel de hoy tiene estos montos capturados a mano en cada estimación y copiados de la anterior, que es donde se cuelan los errores de arrastre; derivarlos del contrato los hace consistentes entre estimaciones y la sobrescritura con motivo cubre lo que el contrato no prevé. Completa el [ADR 0006](0006-estimacion-al-cliente-por-unidades-de-conteo.md) (de dónde sale el volumen) y el [ADR 0007](0007-estimacion-al-cliente-como-pdf-guardado.md) (cómo se emite) con de dónde sale cada monto.

Con la carátula se cierran las demás decisiones del corte 4 (cobro al cliente):

- **La liga de un concepto del contrato se hace a posiciones** (la partida de control de la rama modelo) y aplica a todos los lotes del contrato de ese prototipo. Con el [ADR 0011](0011-avance-por-partida-de-control-y-lote.md), la unidad de conteo «nivel» son las partidas ligadas del lote con esa etiqueta, «vivienda» las viviendas de ese nivel y «edificio» el lote completo.
- **Las viviendas se capturan por prototipo**: cuántas hay en cada nivel y su orientación; la app las replica en cada lote y la ficha del lote admite excepciones. Una vivienda vertical es lote + nivel + orientación, única por nivel, sin número propio; en horizontal el lote es la vivienda.
- **La urbanización se estima a mano** con su generador, la excepción del ADR 0006, porque no tiene lotes ni unidades. No hay unidad de conteo «área».
- **Una unidad estimada sigue estimada** aunque una partida baje de 100 % después: al cliente no se le descuenta; la app avisa.
- **Emitir no requiere autorización.** Al cancelar, el borrador con el mismo número nace precargado con la estimación cancelada.
- **El saldo inicial de lo ya estimado no se construye en el corte 4**: la regla del ADR 0006 sigue en pie, pero en Bosques Arboleda es cero y se decide y construye antes de dar de alta una obra con estimaciones previas.

## Considered Options

- **Capturar cada monto de la carátula a mano en cada estimación**, como en el Excel: flexible, pero obliga a arrastrar saldos y porcentajes a mano y es donde hoy se cuelan los errores.
- **Derivar todo sin sobrescritura**: consistente, pero un acuerdo puntual con el cliente (amortizar distinto en una quincena, liberar una retención parcial) no cabría y habría que falsear el contrato para cuadrarlo.
- **Una lista de retenciones con nombre y % por contrato**: cubre contratos con varias retenciones, pero la carátula de Infonavit tiene una sola columna y el contrato de Arboleda un solo %; si hace falta, se agrega después.
- **Una unidad de conteo «área» para la urbanización**: evitaría la captura a mano, pero exigiría definir qué área está terminada con etiquetas que solo agrupan, y los conceptos de urbanización del catálogo no casan con ellas.
- **Descontar al cliente la unidad cuyo avance bajó**: fiel al avance, pero Infonavit paga unidades enteras y lo emitido no se retoca (ADR 0007); una bajada real se corrige con la cancelación mientras no haya siguiente.

## Consequences

- El contrato guarda monto original, lista de anticipos (número, fecha, monto), apoyo complementario (monto y fecha), % de retención, viviendas contractuales, lotes y convenios (número, fecha, periodo, monto, tipo entre monto, plazo y catálogo, y descripción). El monto que usa la carátula es el original más los convenios; los cambios al catálogo se capturan sobre el catálogo citando el convenio, con historial.
- Cada estimación guarda sus montos calculados y, donde los hubo, los sobrescritos con su motivo; el PDF emitido congela ambos. Las notas al pie salen de las liberaciones, deducciones y penalizaciones.
- La estimación lleva periodo capturado (la app propone la quincena siguiente), número consecutivo por contrato desde 1, «viviendas a construir en el periodo» capturado con propuesta, y entra en ella toda unidad terminada con captura validada al 100 % hasta el fin del periodo que no esté estimada. No hay periodos cerrados: lo excluido pasa a la siguiente. Rebasar la cantidad contractual avisa sin bloquear.
- Los importes no llevan IVA.
- Un concepto sin partidas ligadas (urbanización, extraordinario) lleva volumen y renglones de generador en texto que suman el volumen, y sus fotos se suben aparte.
- Los conceptos sin foto se marcan en el borrador y las fotos se suben desde ahí; la captura de avance sigue con foto opcional.
- Permisos configurables: ver estimaciones al cliente (dirección, control de obra y contabilidad por omisión) y preparar y emitir (control de obra).
- Un contrato con varias retenciones distintas o con amortización no proporcional necesitará revisar este ADR.

# Un concepto con unidades emitidas no cambia cómo cuenta, y su lote no cambia de contrato

Mientras tenga unidades en una estimación emitida, a un concepto del contrato no se le cambia la unidad de conteo ni se le quitan posiciones, y un lote no sale de su contrato; se rechaza con un mensaje que dice cómo salir. Lo cobrado se identifica por concepto, lote, nivel y orientación, y ningún contrato pregunta por lo estimado en otro, así que cambiar cualquiera de esos datos hacía que la app volviera a proponer lo ya cobrado, sin aviso: de nivel a vivienda el cliente pagaba la PB dos veces, de nivel a edificio dejaban de proponerse tres niveles, pasar las posiciones a otro concepto volvía a proponer todo y un lote que tomaba otro contrato cobraba sus niveles de nuevo. Completa el [ADR 0006](0006-estimacion-al-cliente-por-unidades-de-conteo.md), que solo decidió el volumen a mano.

Solo cuentan las emitidas: una cancelada o una unidad excluida no bloquean. La salida es cancelar desde la última estimación hacia atrás; el borrador que nace de la cancelación propone las unidades de hoy y deja de proponer las de un lote que ya salió. Si ya es tarde para cancelar, lo que falta se cobra con un extraordinario estimado a mano, por convenio. Agregarle posiciones a un concepto sí se permite, porque no toca lo cobrado.

## Considered Options

- **Avisar y dejar pasar:** el aviso no evita el doble cobro, y lo emitido al cliente no se retoca ([ADR 0007](0007-estimacion-al-cliente-como-pdf-guardado.md)).
- **Reasignar lo estimado a la unidad nueva:** habría que definir cuántas viviendas equivalen a un nivel ya cobrado, y el acumulado mezclaría dos unidades contra una sola cantidad contractual.
- **Trasladar un lote a otro contrato con sus unidades cobradas:** nadie lo ha pedido, y sería decidir qué contrato se queda con lo cobrado, sus fotos y sus saldos. Se construye si aparece un caso real.
- **Bloquear con la misma fuente que protege relotificar:** esa cuenta también canceladas y excluidas, y un lote ya no podría salir ni después de cancelar.

## Consequences

- La unidad de conteo y las posiciones ligadas siguen sin pedir convenio mientras el concepto no tenga unidades emitidas.
- Lo cobrado se queda en el contrato que lo cobró.

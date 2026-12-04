# El alcance de subcontratos y destajos se expresa en partidas de control × ubicaciones

> **Enmienda del 2026-10-24** ([ADR 0017](0017-contratistas-sin-acceso-a-la-app.md)). El externo ya no captura: el avance de las partidas de un contratista lo captura el residente o control de obra, con foto, y cuenta desde que se captura, sin validación. Lo demás sigue en pie: el alcance en partidas de control × ubicaciones con su precio, una sola captura que alimenta el avance físico, el pago del contratista y la estimación al cliente, y a lo más un contratista por partida de control × ubicación. El avance cuenta en el periodo de su fecha de captura. El texto original se conserva abajo.

El alcance de cada subcontrato o destajo es un conjunto de **partidas de control × ubicaciones**, cada una con su precio. El externo captura el mismo avance por pasos que el residente, y esa única captura, una vez validada, alimenta el avance físico, el pago del externo y la estimación al cliente. Se eligió así para que haya una sola versión del avance: si cada contrato tuviera su propio catálogo (m² de block, piezas), habría que conciliar a mano lo que se le paga al externo con lo que se le estima al cliente.

## Considered Options

- **Cantidades de los conceptos del contrato del externo (m², piezas):** es más parecido a cómo se pagan algunos destajos, pero obliga a llevar un registro aparte del avance físico.
- **Catálogo propio por contrato, vinculado a las partidas de control:** es flexible, pero el vínculo es una tabla más que mantener y una fuente más de discrepancias.

## Consequences

- Cada partida de control × ubicación pertenece a lo más a un externo. Si se reasigna, lo ya validado se queda con el contrato anterior.
- Un trabajo que no encaja en pasos de una partida de control no se puede pagar como destajo dentro de la app, salvo que se elija esa partida al importar.
- El avance cuenta en el periodo en que se valida, no en el que se reporta, para que los cortes cerrados (pago semanal, estimación quincenal) no cambien.

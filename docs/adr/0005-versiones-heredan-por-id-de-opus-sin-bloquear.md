# Las versiones de presupuesto heredan por ID de Opus y no se bloquean por lo que rompen

Cada versión publicada de un presupuesto hereda de la anterior las partidas de control, la rama repetida y el emparejamiento de ramas con lotes por el `RenglonDePresupuestoId` de Opus, que se conserva entre respaldos del mismo archivo. La versión es vigente desde que se publica, aunque deje partidas de control retiradas con avance o alcance encima: no se bloquea. Lo retirado conserva su avance como histórico, lo nuevo queda pendiente para control de obra, y un traslado de avance explícito pasa el avance y el alcance de una partida retirada a su sustituta sin contarlo como avance nuevo. Se eligió así para que el presupuestador pueda seguir modificando el presupuesto en Opus sin congelar la obra ni volver a pagar o estimar trabajo ya hecho.

## Considered Options

- **Bloquear la publicación** mientras haya partidas retiradas con avance o alcance: obliga a resolver todo antes de que la versión mande, y una modificación urgente en Opus se queda atorada.
- **Borrador que control de obra marca como vigente:** agrega un paso sin ganar nada, porque lo que control de obra revisa (pendientes y retiradas) lo puede resolver sobre la vigente.
- **Recapturar en vez de trasladar:** la partida sustituta arranca en 0 y, al recapturarla, el trabajo se vuelve a pagar al contratista y a contar en la estimación.
- **Rechazar los archivos rehechos o copiados** (pocos IDs casan) y tratarlos como presupuesto nuevo: es más simple, pero se pierde el avance de una obra en curso. En su lugar, si casan menos de la mitad de los IDs, se empareja por ruta de claves con revisión del administrador y el archivo nuevo pasa a ser el origen.

## Consequences

- La llave de todo lo que cuelga del presupuesto es (archivo de Opus de origen, ID de renglón); cambiarla después exigiría rehacer la herencia de lo ya capturado.
- La versión vigente puede tener partidas retiradas y pendientes sin resolver; las pantallas y los reportes tienen que mostrarlas en lugar de suponer que no existen.
- Un traslado solo va a una partida sin avance propio en la misma ubicación y nunca al alcance de otro contratista, para conservar la regla de a lo más un contratista por partida de control × ubicación (ADR 0003).
- No hay reversión: para regresar a un presupuesto anterior se vuelve a publicar su archivo como versión nueva.

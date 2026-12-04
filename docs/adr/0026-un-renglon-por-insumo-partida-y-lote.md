# Un insumo lleva a lo más un renglón por partida de control y lote en una requisición

Al agregar a una requisición sin enviar un insumo en una partida de control y un lote donde ya tiene renglón, la cantidad **se suma a ese renglón** en lugar de crear otro. Vale para el flujo por partida y para el flujo por insumo. Se eligió así porque la requisición pasa a leerse y a corregirse por insumo (los insumos a la izquierda, sus lotes y partidas a la derecha, y «Editar cantidades» por insumo): ahí cada cruce de insumo, partida y lote es una celda, y una celda con dos renglones pide dos campos para una sola cantidad. Para compras, además, dos renglones iguales son dos líneas del mismo material para el mismo lugar.

La regla vive en la operación de agregar, no en la base. Cumbres ya tiene requisiciones reales, que pueden traer dos renglones en la misma celda: esos se conservan y se muestran los dos; no se funden.

## Considered Options

- **Seguir creando un renglón cada vez que se agrega**, como hasta ahora: conserva cada agregado por separado y, en una propuesta, distingue lo que puso el programa de lo agregado a mano. Pero la vista por insumo tendría que sumar renglones para decir la cantidad de una celda, y «Editar cantidades» mostraría varios campos para lo mismo.
- **Sumar solo en el flujo por insumo:** es menos cambio, pero la misma requisición se comportaría distinto según por dónde se agregó.
- **Exigirlo en la base y fundir los duplicados que ya existen:** deja la regla sin excepciones, pero reescribe renglones ya capturados, y los de una requisición enviada no se tocan.

## Consequences

- Lo que se suma se convierte a la unidad del renglón que ya existe. El exceso contra el saldo por requisitar se vuelve a comparar con la suma y pide motivo como hoy.
- En una requisición propuesta, sumar a un renglón que puso el programa es editarle la cantidad: conserva lo que propuso el programa y se sigue marcando si el programa cambia. Lo agregado a mano solo queda como renglón aparte, sin cantidad propuesta, donde el programa no propuso ese insumo. Enmienda el [ADR 0013](0013-requisicion-propuesta-desde-el-programa.md).
- Agregar sigue siendo todo o nada.
- Ya no hay un renglón «de lo último que agregué» que quitar por separado: deshacerlo es bajar la cantidad del renglón o quitarlo.
- Una requisición enviada no cambia: la regla es de la captura.

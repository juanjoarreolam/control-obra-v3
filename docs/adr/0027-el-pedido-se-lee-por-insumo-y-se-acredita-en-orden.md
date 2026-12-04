# El pedido se lee por insumo y lo que llega se acredita en orden

El pedido, su recepción, la devolución al proveedor y la salida del almacén se leen por insumo, igual que la requisición: los insumos a la izquierda y sus lotes y partidas de control a la derecha. El **insumo del pedido** es solo una forma de leerlo, sin registro propio: en la base sigue un renglón de pedido por renglón de requisición (un insumo en una partida de control y un lote, [ADR 0026](0026-un-renglon-por-insumo-partida-y-lote.md)), y una salida sigue siendo de una partida de control en un lote. Se eligió así porque cada renglón aparta lo por pedir de su lote, recibe lo que llega, carga lo directo al frente a su partida de control y su lote, y vuelve a quedar por pedir con un faltante, una devolución o una cancelación. Si un renglón juntara varios lotes, habría que guardar debajo cuánto le toca a cada uno, que es volver a guardar los renglones por lote.

Cuando se escribe una sola cantidad para el insumo (lo que compras pide de él o lo que el almacenista recibe), se reparte **en orden** entre sus renglones: primero la requisición más antigua y, en ella, el orden del árbol, aunque los renglones sean de la misma requisición. Lo devuelto al proveedor se descuenta en el orden inverso. Lo que está fuera de los lotes va al final de su presupuesto, después de todos sus lotes, también de los retirados: se surte después de ellos y, en una devolución, se le resta primero. Lo de un presupuesto sin lotes conserva su lugar (decisión del 22 nov 2026). Así los lotes quedan completos y uno solo queda corto, y es ese el que vuelve a quedar por pedir si compras cierra con faltante.

## Considered Options

- **Un renglón de pedido por insumo en la base.** El PDF y la remisión dicen eso mismo, pero se pierde a qué lote y partida de control va lo que se aparta, se recibe, llega directo al frente o vuelve a quedar por pedir.
- **Repartir en proporción a lo que le falta a cada lote**, como reparte la requisición al agregar en varios lotes. Con un faltante, todos los lotes quedarían pedidos en parte, cada uno con un resto chico difícil de seguir en la requisición.
- **Que el almacenista capture lote por lote.** La remisión trae un total por insumo y lo que entra al almacén es una sola existencia para toda la obra: el lote se decide en la salida.
- **Repartir en el orden del árbol, lote por lote, sin mirar la requisición.** Se pesó el 23 nov 2026, cuando el pedido dejó de separar por requisición en pantalla. Cada lote quedaría completo antes de pasar al siguiente, que es como se lee la pantalla, pero una requisición más antigua podría quedar con faltante mientras una más nueva ya se surtió. La más antigua es la necesidad más vieja, y el orden de los lotes en el árbol no dice nada de urgencia. Cambiarlo tocaría también Recibir y Devolver.

## Consequences

- Un insumo del pedido lleva un solo IVA, el de todos sus renglones.
- El pedido no separa por requisición al leerse: cada partida de control en un lote es un solo renglón en pantalla, con la suma de sus requisiciones, y de cada insumo se dicen una vez los folios de sus requisiciones. Lo que compras escribe para una partida de control en un lote se reparte con la misma regla entre los renglones de sus requisiciones.
- Cuando el mismo lote viene en dos requisiciones y se pide de menos, pueden quedar cortos dos lotes y no uno: se llena primero toda la requisición más antigua. La pantalla lo dice junto al total del insumo.
- El importe de un insumo en el PDF es la suma de los importes de sus renglones, cada uno redondeado al centavo, para que cuadre con el total del pedido.
- Lo que llega de un insumo va al almacén o directo al frente, nunca a los dos. Directo al frente solo se ofrece cuando no hay duda del lote: le queda uno por recibir, o llega justo lo que falta. Si no, entra al almacén y se le da salida a su lote.
- La salida de un insumo registra una salida por cada partida de control y lote donde se escribe una cantidad. Junto a cada uno muestra, como referencia, lo recibido ahí menos lo que ya salió y no regresó por devolución al almacén; el tope sigue siendo la existencia.

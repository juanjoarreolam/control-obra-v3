# Una compra se mide contra el umbral con IVA de 16 %, sin restar ajustes y junto con los pedidos recientes al mismo proveedor

El umbral de autorización de la obra decide qué pedidos esperan el visto bueno de dirección. Hasta ahora se comparaba con el total de cada pedido por separado, con su IVA y su ajuste reales. Se decidió que un pedido se mida con su **valor para el umbral** y junto con los pedidos recientes de la obra al mismo proveedor, porque el umbral sirve para que dirección vea las compras grandes, y una compra grande sigue siéndolo aunque se reparta en varios pedidos o lleve otra tasa de IVA:

- **El valor para el umbral** de un pedido es lo mayor entre lo que sigue pedido con IVA de 16 % por renglón (su importe al centavo más el 16 % de ese importe al centavo, con la mitad hacia arriba, como el IVA del pedido) y su total real. Así las tasas de 0 % y 8 % cuentan como 16 %, un ajuste de IVA negativo no resta y uno positivo que deje el total real por encima sí cuenta: el umbral nunca mira menos de lo que se va a pagar. Incluye el excedente del pedido.
- **Se suman los pedidos recientes**: los de la misma obra al mismo proveedor (la misma fila de proveedor; dos altas del mismo proveedor con nombres distintos cuentan como dos), a nombre de cualquier empresa del grupo y también los de la bolsa, por autorizar, emitidos (también los ya autorizados) o cerrados, creados hoy o en los 6 días naturales anteriores, por la fecha de su creación en la hora de la app (desde las 00:00 de hoy − 6). Cuentan por lo que sigue pedido de cada uno hoy. Los rechazados y los cancelados no cuentan.
- **Rebasa** si el valor del pedido más el de los recientes pasa del umbral; igual, no.
- **Se mide una vez, al crearlo, y la medida queda fija**: el pedido guarda su valor, lo que sumaron los recientes y cuáles fueron, se emita o no. No se reevalúa al pasar los días, al cancelar uno de los sumados ni al cambiar el umbral; autorizar no vuelve a sumar nada. Los pedidos que ya existían no se reevalúan, pero cuentan en los nuevos. Lo que dirección lee al autorizar (cuánto rebasa) es lo guardado menos el umbral de hoy; en los creados antes de que se guardara la medida, su total menos el umbral, sin lista.

**No cambia nada de lo que se paga ni se muestra como importe**: el total del pedido, su PDF, lo por pagar, el cuadre, el ahorro de compra, la bolsa y la cifra del pendiente «Pedido por autorizar» siguen con el IVA y el ajuste reales.

**Dos pedidos a la vez en la misma obra se forman en fila**: para medirlo, `pedidos.crear` toma la obra al final del orden de candados, después de los orígenes del pedido y antes de la empresa y la firma, solo su fila y con `FOR NO KEY UPDATE`, y con ella tomada relee el umbral y suma. El segundo ve al primero, y un cambio del umbral a la vez también espera o hace esperar (enmienda del [ADR 0010](0010-orden-global-de-candados.md)). No se toma al proveedor: la subida de facturas lo tiene tomado mientras guarda los XML en el almacenamiento, y un pedido nuevo no debe esperarla. Tampoco a los pedidos que suma: los guarda sin llave foránea en la base (`Pedido.sumados_al_umbral`), porque con ella esperaría a quien tiene tomado uno de ellos (al cancelarlo, devolverle o cerrarlo con faltante), y ese, a su vez, a las requisiciones que el nuevo ya tomó.

La pantalla del pedido nuevo le dice a quien ve costos, antes de enviar, si rebasa, con qué cuenta cuando no es el total y cuánto viene de otros pedidos; quien no ve costos lo sabe al enviar: el motivo dice si rebasa por la suma. Dirección lee el valor del pedido, lo de los sumados con sus folios y su estado de hoy, y cuánto rebasa; sin ver costos, que rebasa junto con otros pedidos recientes y sus folios, sin cifras. El aviso a quienes autorizan sigue sin montos ni motivo, y dice si es por la suma. El doble envío no cambia: el token se aparta antes que nada.

## Considered Options

- **Comparar solo el total de cada pedido** (lo de antes): una compra repartida en pedidos chicos, o con una tasa de IVA menor o un ajuste negativo, no llegaba a dirección.
- **Reevaluar los pedidos al cambiar algo** (un sumado que se cancela, el umbral que cambia): un pedido ya emitido no se puede regresar a por autorizar sin deshacer su folio, y uno por autorizar cambiaría de razón sin que nadie lo pidiera. La medida se congela y la sección de autorización dice cuánto rebasa hoy.
- **Tomar al proveedor para formar la fila**: rompía la promesa de la enmienda del 2026-12-15 del ADR 0010 y haría esperar a un pedido nuevo mientras una subida de facturas guarda sus XML.

## Consequences

- A un proveedor al que se le compra seguido se le pedirá autorización más veces: después de autorizar un pedido que pasa del umbral, cualquier pedido a ese proveedor en esa obra durante los 6 días siguientes, aunque sea chico, vuelve a pedirla.
- La primera semana tras el despliegue ya cuentan los pedidos de los 7 días anteriores, así que pueden subir las autorizaciones.
- Un pedido con insumos que de verdad van a 0 % u 8 % puede pedir autorización aunque su total real no rebase el umbral.
- Los pedidos a la vez en una misma obra esperan su turno solo en el tramo final de crear; los de otras obras no se esperan por esto.
- Lo facturado de más de un pedido se compara con su IVA real y solo con lo de ese pedido: no se suma a los recientes ni cuenta a 16 %.

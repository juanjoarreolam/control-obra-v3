# Permisos configurables por rol, con reglas fijas

> **Enmienda del 2026-10-24** ([ADR 0017](0017-contratistas-sin-acceso-a-la-app.md)). Los contratistas ya no tienen usuario en la app, así que dos de las cuatro reglas fijas dejan de existir: «un usuario externo nunca ve más allá de su contratista» y «un usuario externo nunca es administrador». Quedan las otras dos. El texto original se conserva abajo.

> **Enmienda del 2026-11-04.** Una excepción a que ver costos sea de un rol en la obra: quien publica ve, en la revisión antes de publicar, el costo por unidad de la obra y del archivo en los conflictos de clave, aunque no tenga rol en esa obra. Elegir entre conservar y tomar una clave es parte de publicar, y esos costos son lo que delata un cambio de medida. Es solo esa tabla: sin rol, sigue sin ver costos en el resto de la obra. Se descartó avisar que faltan por permiso, porque seguiría decidiendo a ciegas, y pedir un rol para publicar con conflictos, porque un rol da mucho más que esa cifra. Hoy publica solo el dueño del producto; si llega a publicar alguien que no deba ver costos, hay que revisar esta excepción.

> **Enmienda del 2026-11-10** (spec #446). Otra excepción: la **bandeja de facturas** muestra el importe de cada factura, egreso y complemento de pago, y al pie los de los emisores sin registrar, a quien la abre: quien edita pedidos y ve costos en alguna obra, o el administrador, aunque no tenga rol en ninguna. La bandeja es de la empresa, no de una obra: una factura por ligar aún no tiene obra, y su importe es lo que compras compara para reconocer de qué pedido es. Lo de la obra sigue cerrado: los pedidos que se proponen son solo los de las obras donde quien mira liga (edita pedidos y ve costos), y de una ligada, el pedido y su obra solo los ve quien abre los pedidos de esa obra. Se descartó esconder los importes a quien no ve costos en la obra del pedido, porque la por ligar no tiene obra que preguntar.

> **Enmienda del 2026-12-15** ([ADR 0033](0033-solo-llegan-los-comprobantes-de-proveedores-validados-con-pedidos.md)). Cambia la excepción de la bandeja de facturas de la enmienda del 2026-11-10. A la app ya solo llegan los comprobantes de un proveedor validado al que esa empresa le emitió algún pedido, así que una factura por ligar sí tiene obras que preguntar: las de los pedidos que esa empresa le emitió a su proveedor, aunque después se cerraran o se cancelaran. Cada factura, egreso y complemento de pago, con sus importes, lo ve quien liga (edita pedidos y ve costos) en alguna de esas obras; el administrador los ve todos. Se van «Emisores sin registrar» y sus importes: en su lugar el administrador ve los proveedores por validar, sin facturas ni importes, y compras ve los proveedores con pedidos a los que no les llegan comprobantes, solo de las obras donde liga. La razón de la enmienda anterior para no acotarla («la por ligar no tiene obra que preguntar») deja de valer. La enmienda del 2026-11-10 se conserva arriba.

> **Enmienda del 2026-12-21.** A quien no ve costos tampoco se le entrega algo ordenado o emparejado por un costo, porque el orden también lo dice: si las ofertas del comparativo salen de la más barata a la más cara, quien no ve los precios sabe cuál cotizó más barato. Por eso a quien no puede ver costos en la obra del comparativo, las ofertas le salen por nombre del proveedor, sin distinguir mayúsculas ni acentos (`compras.views_cotizaciones._vista`: el comparativo de un insumo o artículo, lo por cotizar de la obra, el formulario de captura y «Cotizaciones de este insumo» del pedido); quien ve costos las sigue viendo de la más barata a la más cara. Ninguna pantalla marca a la más barata: «Elegido» y «Listo para pedir a…» dicen lo que eligió compras, no el precio. Lo vigila `compras/tests/test_orden_del_comparativo.py`.

Lo que puede hacer cada rol no está fijo en la app. Un rol es un conjunto de permisos con nombre (una acción sobre un módulo, más "ver costos" y "ver precio de venta"). El administrador edita los roles y puede crear otros nuevos. La app trae como punto de partida los roles del glosario con una matriz por defecto. Se eligió así para ajustar los roles a cómo trabaja el equipo sin cambiar la app, a pesar de que una matriz fija era más simple de construir y de probar. Para que un error de configuración no tenga consecuencias graves, cuatro reglas quedan fijas en código:

- Un usuario externo nunca ve más allá de su contratista, tenga los permisos que tenga.
- Nadie autoriza lo que creó, salvo dirección.
- Siempre queda al menos un administrador activo.
- Un usuario externo nunca es administrador. El alta y los cambios de usuarios lo rechazan, y si un dato lo juntara, la verificación de permisos lo trata como externo. Se agregó después de la revisión de la PR #52 (#53): sin ella, un externo administrador daba de alta usuarios y asignaba roles, por encima de su contratista.

## Considered Options

- **Matriz fija en código:** más simple y fácil de probar. Cada caso que no encajara exigiría cambiar la app.
- **Permisos sueltos por usuario, además de roles:** se descartó porque con ellos ya no se sabe qué puede hacer alguien con solo mirar sus roles.

## Consequences

- Cada pantalla y cada acción consulta permisos, no nombres de rol. "Dirección" es la única excepción, por la regla de autorizar lo propio.
- Los cambios de roles y permisos quedan en el historial de cambios, porque es la única forma de reconstruir por qué alguien pudo hacer algo.
- Las pruebas cubren la matriz por defecto y las cuatro reglas fijas, no todas las configuraciones posibles.

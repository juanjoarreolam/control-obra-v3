# Lo por pagar de un pedido se programa por factura y el pago se aplica en orden

> **Enmienda del 2026-12-08** ([spec #35](https://github.com/juanjoarreolam/control-obra-v3/issues/35), ticket #38). Los días de crédito con que vence una factura son los del pedido, no los de una cotización: el pedido los congela al crearse, aunque quede por autorizar, con los menores de las cotizaciones de sus renglones. Un renglón de contado, sin cotización o con una cotización a crédito sin días o sin forma de pago cuenta como cero, así que basta uno así para que las facturas del pedido venzan en su fecha. Corregir después una cotización no los cambia. Se eligió así porque un pedido puede juntar renglones de varias cotizaciones, y el vencimiento debe ser el pactado al pedir, no el de una corrección posterior. Los pedidos que ya existían los tomaron con una migración, de las cotizaciones de sus renglones como estaban entonces. El texto original se conserva abajo.

> **Enmienda del 2026-12-08** ([spec #35](https://github.com/juanjoarreolam/control-obra-v3/issues/35), ticket #40). El tope del pago a un pedido ya no es lo pedido con IVA: es lo que cobran sus facturas, más lo por facturar, menos lo pagado. Cada factura que cuenta cobra su total, ya sin lo retenido, menos los egresos que la restan; lo por facturar es lo que sigue pedido con IVA menos el importe con IVA de esas facturas, y no baja de cero, así que una factura que rebasa lo pedido se paga completa. Lo pagado se aplica a las facturas de la más antigua a la más nueva (en un empate, la que se subió primero) y después a lo por facturar; lo que sobra queda a favor del pedido. Es una sola lectura (`compras.por_pagar`) para el tope, las pantallas y el pendiente.

> **Decisión del 2026-12-09** (spec #35, hallazgo P1 de la revisión). Al contar los pendientes, la base decide si debe el pedido que debe más de lo que cobran sus facturas acreditadas; el pedido cuyo saldo depende de sus egresos lo decide la lectura, que lee todos los que haya juntos, y la cuenta sube de 15 a 22 consultas sean cuantos sean. Se acepta porque el costo es fijo y no crece con los pedidos; las otras salidas eran copiar la regla del cuadre en SQL recursivo a mano o guardar el por pagar del pedido, contra este mismo ADR.

Contabilidad programa y colorea lo por pagar por su fecha de vencimiento, y un pedido puede tener varias facturas con fechas y créditos distintos. Por eso lo por pagar de un pedido es cada factura ligada, que vence en su fecha más los días de crédito de la cotización (de contado, en su propia fecha), y lo pedido sin factura queda como «por facturar». El pago se sigue registrando contra el pedido y se aplica a sus facturas de la más antigua a la más nueva. Se eligió así porque el cuadre, el ajuste de IVA y las parcialidades ya viven en el pedido, y la factura es informativa y puede llegar tarde, cancelarse o sustituirse: atar el pago a una factura obligaría a re-ligar pagos cada vez que el SAT cambia una.

## Considered Options

- **Programar por pedido.** Una sola fecha por pedido no distingue la factura vencida de la que llegó ayer, que es lo que el usuario pidió ver.
- **Registrar cada pago contra una factura.** Exacto, pero un pago sin factura (anticipo, contado) no tendría a dónde ir, y cancelar o sustituir una factura dejaría pagos huérfanos.

## Consequences

- Lo pagado de una factura es una lectura: se recalcula si se liga, cancela o sustituye otra factura del mismo pedido.
- Las estimaciones de subcontrato no tienen factura en la app: vencen a los días de crédito de su contrato desde que se autorizan.

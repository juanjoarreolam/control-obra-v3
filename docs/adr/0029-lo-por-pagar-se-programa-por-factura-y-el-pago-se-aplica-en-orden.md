# Lo por pagar de un pedido se programa por factura y el pago se aplica en orden

Contabilidad programa y colorea lo por pagar por su fecha de vencimiento, y un pedido puede tener varias facturas con fechas y créditos distintos. Por eso lo por pagar de un pedido es cada factura ligada, que vence en su fecha más los días de crédito de la cotización (de contado, en su propia fecha), y lo pedido sin factura queda como «por facturar». El pago se sigue registrando contra el pedido y se aplica a sus facturas de la más antigua a la más nueva. Se eligió así porque el cuadre, el ajuste de IVA y las parcialidades ya viven en el pedido, y la factura es informativa y puede llegar tarde, cancelarse o sustituirse: atar el pago a una factura obligaría a re-ligar pagos cada vez que el SAT cambia una.

## Considered Options

- **Programar por pedido.** Una sola fecha por pedido no distingue la factura vencida de la que llegó ayer, que es lo que el usuario pidió ver.
- **Registrar cada pago contra una factura.** Exacto, pero un pago sin factura (anticipo, contado) no tendría a dónde ir, y cancelar o sustituir una factura dejaría pagos huérfanos.

## Consequences

- Lo pagado de una factura es una lectura: se recalcula si se liga, cancela o sustituye otra factura del mismo pedido.
- Las estimaciones de subcontrato no tienen factura en la app: vencen a los días de crédito de su contrato desde que se autorizan.

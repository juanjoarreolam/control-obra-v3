# Lo pagado de un anticipo al contratista conserva su IVA

El anticipo al contratista se captura sin IVA y se paga con el IVA del contrato. Cuando un cambio al contrato cambia el IVA, lo ya pagado del anticipo conserva el IVA con que se pagó y el nuevo aplica solo a lo que falta por pagar; para eso cada pago del anticipo guarda su tasa. Se eligió así porque el pago ya ocurrió fuera de la app, con una factura a esa tasa: recalcularlo con el IVA nuevo le pide a contabilidad pagar lo que nadie facturó, o le inventa un saldo a favor. Es la regla de la estimación de subcontrato, que congela su tasa al enviarse.

## Considered Options

- **Todo el anticipo conserva el IVA de cuando entró al contrato.** Con $100,000.00 a 8 %, la mitad pagada y un cambio a 16 %, faltarían $54,000.00: lo que falta se pagaría con una tasa que el contrato ya no tiene.
- **El IVA vigente para todo el anticipo, con un aviso en el cambio.** Faltarían $62,000.00: el saldo de lo ya pagado se mueve con cada cambio y la app deja pagar la diferencia.

## Consequences

- El total con IVA de un anticipo deja de ser su monto por uno más el IVA del contrato: es lo pagado más lo que falta al IVA de hoy.
- Los pagos anteriores a esta decisión llevan el IVA que su contrato tenía al migrar.
- No cubre un IVA mal capturado desde el alta en que al contratista sí se le debe la diferencia de lo ya pagado.
- La carátula no cambia: amortiza desde el monto sin IVA, esté pagado o no.

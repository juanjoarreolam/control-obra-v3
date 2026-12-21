"""Formulario de pagos (aparte de `compras.forms` para no chocar con otros tickets)."""

from decimal import Decimal

from django import forms

from cuentas import doble_envio


class FormularioDePago(doble_envio.ConToken):
    """La base del pago a un contrato con contratista (`subcontratos.forms` agrega lo suyo); la
    página de pagos de un pedido, que también lo usaba, quedó de consulta (spec #172, ticket #178:
    el pago a un proveedor se registra en «Registrar pago», con `pagos.forms`). Lleva el token
    del registro común (`cuentas.doble_envio.ConToken`), nuevo cada vez que se abre: repetir el
    envío (doble toque, reenvío del celular, «Atrás») no registra otro pago."""

    fecha = forms.DateField(
        label="Fecha del pago", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    monto = forms.DecimalField(
        min_value=Decimal("0.01"),
        max_digits=14,
        decimal_places=2,
        label="Monto con IVA",
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "0.01"}),
    )
    referencia = forms.CharField(
        max_length=100, help_text="De la transferencia o el cheque.", label="Referencia"
    )
    folio_de_factura = forms.CharField(
        max_length=60, required=False, label="Folio de la factura (opcional)"
    )

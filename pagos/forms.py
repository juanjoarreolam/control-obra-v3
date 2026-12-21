"""Los formularios de Pagos."""

from decimal import Decimal

from django import forms

from cuentas import doble_envio
from cuentas.pesos import CENTAVO
from obras.models import Obra
from pagos.models import GastoIndirecto

_MONTO = GastoIndirecto._meta.get_field("monto")


class FormularioDePago(forms.Form):
    """Un pago a un proveedor (spec #172): la transferencia (su fecha, su referencia y su monto
    con IVA) y, por cada documento de lo que se le debe (`pagos.registrar_pago.Documento`), su
    casilla en `documento` (marcada, la nombra por su clave) y su monto en `monto-<clave>`. Con
    los documentos marcados en la dirección, llega con ellos marcados y, a quien ve costos, con su
    saldo propuesto. `filas` da cada documento con su casilla y su campo, en el orden de la
    lista."""

    fecha = forms.DateField(
        label="Fecha del pago", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    referencia = forms.CharField(
        max_length=100, help_text="De la transferencia o el cheque.", label="Referencia"
    )
    monto = forms.DecimalField(
        min_value=CENTAVO,
        max_digits=14,
        decimal_places=2,
        label="Monto con IVA",
        help_text="El de la transferencia.",
        widget=forms.NumberInput(
            attrs={"inputmode": "decimal", "step": "0.01", "data-monto-de-la-transferencia": ""}
        ),
    )
    documento = forms.MultipleChoiceField(
        required=False, widget=forms.CheckboxSelectMultiple, label="Lo que se paga"
    )

    def __init__(self, *args, documentos, hoy, **kwargs):
        super().__init__(*args, **kwargs)
        self.documentos = documentos
        self.fields["documento"].choices = [(d.clave, d.folio) for d in documentos]
        self.initial.setdefault("fecha", hoy)
        self.initial.setdefault("documento", [d.clave for d in documentos if d.marcado])
        for d in documentos:
            nombre = self.nombre_del_monto(d)
            self.fields[nombre] = forms.DecimalField(
                required=False,
                min_value=CENTAVO,
                max_digits=14,
                decimal_places=2,
                label=f"Monto de {d.folio}" if d.factura else f"Monto por facturar de {d.folio}",
                widget=forms.NumberInput(
                    attrs={"inputmode": "decimal", "step": "0.01", "data-monto-del-documento": ""}
                ),
            )
            self.initial.setdefault(nombre, d.propuesto)

    @staticmethod
    def nombre_del_monto(documento) -> str:
        return f"monto-{documento.clave}"

    def filas(self) -> list[tuple]:
        """Cada documento con su casilla y el campo de su monto."""
        casillas = list(self["documento"])
        return [
            (d, casilla, self[self.nombre_del_monto(d)])
            for d, casilla in zip(self.documentos, casillas, strict=True)
        ]


class FormularioDeFecha(forms.Form):
    """Mover una de las fechas de un documento de lo por pagar: `que` dice cuál."""

    VENCIMIENTO, PROGRAMADA = "vencimiento", "programada"

    que = forms.ChoiceField(
        choices=[(VENCIMIENTO, "Fecha de vencimiento"), (PROGRAMADA, "Fecha programada")],
        widget=forms.HiddenInput,
    )
    fecha = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))

    def __init__(self, *args, que: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        if que is not None:
            self.initial["que"] = que
            self.fields["fecha"].label = dict(self.fields["que"].choices)[que]


class FormularioDeGasto(forms.Form):
    """Capturar o corregir un gasto indirecto en una de `obras` (las obras donde se puede). Lo
    demás (un monto mayor que cero y a centavos, una fecha que no es futura) lo dice el dominio
    (`pagos.gastos_indirectos`), con sus palabras."""

    obra = forms.ModelChoiceField(queryset=Obra.objects.none())
    concepto = forms.CharField(max_length=GastoIndirecto._meta.get_field("concepto").max_length)
    fecha = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    # Sin decimales fijos: el medio centavo lo rechaza el dominio; el tope es el de la columna.
    monto = forms.DecimalField(
        label="Monto sin IVA",
        max_digits=_MONTO.max_digits,
        max_value=Decimal(10) ** (_MONTO.max_digits - _MONTO.decimal_places) - CENTAVO,
    )

    def __init__(self, *args, obras, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["obra"].queryset = obras


class FormularioDeCapturaDeGasto(doble_envio.ConToken, FormularioDeGasto):
    """La captura de un gasto indirecto: el mismo, con el token del registro común
    (`cuentas.doble_envio.ConToken`), nuevo cada vez que se abre. Corregir un gasto no lo lleva:
    fija un valor."""

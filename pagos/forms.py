"""Los formularios de Pagos."""

from decimal import Decimal

from django import forms

from cuentas import doble_envio
from cuentas.pesos import CENTAVO
from obras.models import Obra
from pagos.models import GastoIndirecto

_MONTO = GastoIndirecto._meta.get_field("monto")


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

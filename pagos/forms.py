"""Los formularios de Pagos."""

from django import forms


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

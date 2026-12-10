from django import forms

from obras.models import Obra


class FormularioDeMaistro(forms.Form):
    """Alta y edición de un maistro mayor. `obras`: las que quien edita puede tocar; en la
    edición lleva además «activo» (desmarcado, la baja lógica)."""

    nombre = forms.CharField(max_length=120)
    categoria = forms.CharField(
        label="Categoría",
        max_length=120,
        required=False,
        help_text="En texto libre, p. ej. «albañil» o «yesero».",
    )
    activo = forms.BooleanField(
        required=False,
        help_text="Desmárcalo para darlo de baja: ya no se elige al capturar avance ni nómina; "
        "lo ya capturado con él se queda.",
    )
    obras = forms.ModelMultipleChoiceField(
        queryset=Obra.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="Obras en las que está",
    )

    def __init__(self, *args, obras, con_activo: bool, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["obras"].queryset = obras
        if not con_activo:
            del self.fields["activo"]


def _monto(**opciones):
    return forms.DecimalField(
        max_digits=16,
        decimal_places=2,
        min_value=0,
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "0.01"}),
        **opciones,
    )


class FormularioDeLaSemana(forms.Form):
    """Un monto por renglón de la nómina semanal (`nomina.semanal.RenglonDeLaNomina`), en
    `monto-<pk del maistro>`; vacío borra el renglón."""

    def __init__(self, *args, renglones, **kwargs):
        super().__init__(*args, **kwargs)
        self.renglones = list(renglones)
        for renglon in self.renglones:
            self.fields[self.nombre(renglon)] = _monto(
                required=False, label=f"Pagado a {renglon.maistro}", initial=renglon.monto
            )

    @staticmethod
    def nombre(renglon) -> str:
        return f"monto-{renglon.maistro.pk}"

    def con_campos(self):
        """Cada renglón con su campo, en orden."""
        return [(renglon, self[self.nombre(renglon)]) for renglon in self.renglones]

    def montos(self) -> dict:
        """{maistro: monto o None}, ya validado."""
        return {r.maistro: self.cleaned_data[self.nombre(r)] for r in self.renglones}


class FormularioDeLasCuotas(forms.Form):
    """Un monto por tipo de cuota de un mes (`nomina.cuotas.RenglonDeLaCuota`), en
    `monto-<tipo>`; vacío borra el de ese tipo."""

    def __init__(self, *args, renglones, **kwargs):
        super().__init__(*args, **kwargs)
        self.renglones = list(renglones)
        for renglon in self.renglones:
            self.fields[self.nombre(renglon)] = _monto(
                required=False, label=renglon.tipo.label, initial=renglon.monto
            )

    @staticmethod
    def nombre(renglon) -> str:
        return f"monto-{renglon.tipo.value}"

    def con_campos(self):
        """Cada renglón con su campo, en orden."""
        return [(renglon, self[self.nombre(renglon)]) for renglon in self.renglones]

    def montos(self) -> dict:
        """{tipo: monto o None}, ya validado."""
        return {r.tipo: self.cleaned_data[self.nombre(r)] for r in self.renglones}


class FormularioDeLaPrevia(forms.Form):
    fecha = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        help_text="Hasta cuándo cubre lo pagado; por omisión, la del saldo inicial de avance.",
    )
    monto = _monto(
        label="Monto pagado", help_text="Lo pagado de mano de obra propia hasta esa fecha."
    )

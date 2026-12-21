from django import forms

from cuentas import enviados
from cuentas.campos import CampoDeFecha
from obras.maistros import categoria_limpia, nombre_limpio, tambien_esta
from obras.models import Obra


class FormularioDeMaistro(forms.Form):
    """Alta y edición de un maistro mayor. `obras`: las que quien edita puede tocar; en la
    edición lleva además «activo» (desmarcado, la baja lógica).

    Con `solo_obras` (las obras del maistro que quien edita no toca), el nombre, la categoría y
    «activo» van deshabilitados: son de todas sus obras, y aquí solo se le pone o se le quita en
    las suyas. Un campo deshabilitado de Django ignora en silencio lo que llega, así que si llega
    el nombre (la ficha se abrió editable, o lo armaron a mano), `clean` compara los tres con lo
    guardado (`initial`; que falte «activo» es la baja) y, si algo difiere, rechaza todo el
    formulario con el mensaje de `obras.maistros.tambien_esta`: tampoco se guardan sus obras. Si
    no llega el nombre, pasa."""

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

    def __init__(self, *args, obras, con_activo: bool, solo_obras=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["obras"].queryset = obras
        if not con_activo:
            del self.fields["activo"]
        self.solo_obras = list(solo_obras)
        if self.solo_obras:
            for campo in ("nombre", "categoria", "activo"):
                self.fields[campo].disabled = True

    def clean(self):
        datos = super().clean()
        if self.solo_obras and self.add_prefix("nombre") in self.data and self._los_cambia():
            self.add_error(None, tambien_esta(self.solo_obras))
        return datos

    def _los_cambia(self) -> bool:
        """¿Lo que llegó cambia el nombre, la categoría o «activo» de lo guardado? Se comparan
        limpios, con la limpieza de `obras.maistros`."""
        nombre = nombre_limpio(enviados.texto(self.data.get(self.add_prefix("nombre"))))
        categoria = categoria_limpia(enviados.texto(self.data.get(self.add_prefix("categoria"))))
        activo = self.fields["activo"].widget.value_from_datadict(
            self.data, self.files, self.add_prefix("activo")
        )
        guardado = (self.initial["nombre"], self.initial["categoria"], self.initial["activo"])
        return (nombre, categoria, activo) != guardado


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
    fecha = CampoDeFecha(
        help_text="Hasta cuándo cubre lo pagado; por omisión, la del saldo inicial de avance.",
    )
    monto = _monto(
        label="Monto pagado", help_text="Lo pagado de mano de obra propia hasta esa fecha."
    )

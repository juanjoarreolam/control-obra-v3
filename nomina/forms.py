from django import forms

from cuentas import enviados
from cuentas.campos import CampoDeFecha
from cuentas.lo_mostrado import ConLoMostrado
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


class _FormularioDeMontos(ConLoMostrado, forms.Form):
    """Un monto por renglón, guardados en masa. Cada casilla manda además lo que mostraba al abrir,
    también si estaba vacía (`mostrado`): quien guarda solo escribe la que cambió. Una vacía borra
    el monto si mostraba uno o si no se sabe qué mostraba."""

    def __init__(self, *args, renglones, **kwargs):
        self.renglones = list(renglones)
        de_ahora = {self.nombre(r): r.monto for r in self.renglones}
        super().__init__(*args, initial=de_ahora, **kwargs)
        for renglon in self.renglones:
            self.fields[self.nombre(renglon)] = _monto(
                required=False, label=self._etiqueta(renglon)
            )
        if self.is_bound:
            self._completar(de_ahora)
        self._poner_los_ocultos()

    def _completar(self, de_ahora: dict) -> None:
        """La casilla que no viene en el envío (la del maistro que la pantalla no mostraba) queda
        como recién abierta, con su monto de ahora: no se escribe y, si la pantalla vuelve con un
        error, sale con él."""
        self.data = self.data.copy()
        for nombre, monto in de_ahora.items():
            if self.add_prefix(nombre) not in self.data:
                self._poner(self.add_prefix(nombre), monto)
                self._poner(self.add_initial_prefix(nombre), monto)

    @staticmethod
    def _clave(renglon):
        """De quién o de qué es el monto del renglón, como lo pide quien guarda."""
        raise NotImplementedError

    @staticmethod
    def _etiqueta(renglon) -> str:
        raise NotImplementedError

    @staticmethod
    def nombre(renglon) -> str:
        raise NotImplementedError

    def con_campos(self):
        """Cada renglón con su campo, en orden."""
        return [(renglon, self[self.nombre(renglon)]) for renglon in self.renglones]

    def montos(self) -> dict:
        """{clave: monto o None}, ya validado."""
        return {self._clave(r): self.cleaned_data[self.nombre(r)] for r in self.renglones}

    def mostrado(self) -> dict:
        """{clave: monto o None} de lo que mostraba cada casilla al abrir, ya validado; sin la que
        no lo mandó o no se lee."""
        mostrado = self.lo_mostrado()
        return {
            self._clave(r): mostrado[self.nombre(r)]
            for r in self.renglones
            if self.nombre(r) in mostrado
        }


class FormularioDeLaSemana(_FormularioDeMontos):
    """Un monto por maistro de la nómina semanal (`nomina.semanal.RenglonDeLaNomina`), en
    `monto-<pk del maistro>`. La clave de `montos` y `mostrado` es el maistro."""

    @staticmethod
    def _clave(renglon):
        return renglon.maistro

    @staticmethod
    def _etiqueta(renglon) -> str:
        return f"Pagado a {renglon.maistro}"

    @staticmethod
    def nombre(renglon) -> str:
        return f"monto-{renglon.maistro.pk}"


class FormularioDeLasCuotas(_FormularioDeMontos):
    """Un monto por tipo de cuota de un mes (`nomina.cuotas.RenglonDeLaCuota`), en
    `monto-<tipo>`. La clave de `montos` y `mostrado` es el tipo."""

    @staticmethod
    def _clave(renglon):
        return renglon.tipo

    @staticmethod
    def _etiqueta(renglon) -> str:
        return renglon.tipo.label

    @staticmethod
    def nombre(renglon) -> str:
        return f"monto-{renglon.tipo.value}"


class FormularioDeLaPrevia(forms.Form):
    fecha = CampoDeFecha(
        help_text="Hasta cuándo cubre lo pagado; por omisión, la del saldo inicial de avance.",
    )
    monto = _monto(
        label="Monto pagado", help_text="Lo pagado de mano de obra propia hasta esa fecha."
    )

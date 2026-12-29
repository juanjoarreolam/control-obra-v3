from decimal import Decimal

from django import forms
from django.utils.html import format_html, format_html_join

from almacen import unidades
from almacen.almacenes import Surtido
from almacen.models import Almacen, UnidadDeCompra
from almacen.salidas import QUIEN_RECIBE
from almacen.traspasos import POR_QUE_LLEGO_MENOS, PorEnviar, cambio_el_destino, llego_menos
from almacen.unidades import arranca_en
from cuentas import doble_envio, enviados
from cuentas.lo_mostrado import ConLoMostrado


def opcion_de_opus(insumo) -> tuple[str, str]:
    """La opción de la unidad de Opus del selector de unidad: vacía, «bulto (de Opus)»."""
    return "", f"{insumo.unidad} (de Opus)"


def opciones_de_unidad(insumo, de_compra) -> list[tuple[str, str]]:
    """Las opciones del selector de unidad de una captura (`almacen/_selector_de_unidad.html`):
    la de Opus y, por su pk, las unidades de compra `de_compra` que le aplican al insumo, como
    «1 kilo = 0.02 bulto»."""
    return [opcion_de_opus(insumo), *((str(u.pk), str(u)) for u in de_compra)]


def _la_que_ya_no_aplica(de_compra, capturado) -> UnidadDeCompra | None:
    """La unidad de compra de `capturado` (un renglón, una compra: lo que guarda `unidad_de_compra`
    y, en `unidad`, su nombre al capturarlo), si ya no está entre `de_compra`, las que le aplican.
    Para algo nuevo no hay: `capturado` None."""
    la_suya = capturado.unidad_de_compra if capturado else None
    if la_suya is None or la_suya.pk in {u.pk for u in de_compra}:
        return None
    return la_suya


def elegibles_al_reabrir(de_compra, capturado) -> dict[str, UnidadDeCompra]:
    """{pk como cadena: unidad de compra} de las que se pueden elegir en una captura que reabre
    `capturado`: `de_compra`, las que le aplican, y la suya si dejó de aplicar."""
    elegibles = {str(u.pk): u for u in de_compra}
    if (la_suya := _la_que_ya_no_aplica(de_compra, capturado)) is not None:
        elegibles[str(la_suya.pk)] = la_suya
    return elegibles


def selector_al_reabrir(campo, insumo, de_compra, capturado) -> None:
    """Llena `campo`, el selector de una captura que reabre `capturado`, con las opciones de
    `opciones_de_unidad`. Si su unidad de compra ya no está entre `de_compra`, la agrega rotulada
    con el nombre guardado, «PZA (ya no aplica)», y marca el selector con `data-ya-no-aplica` y su
    pk: su factor va contra la unidad de Opus anterior, así que static/js/capturas.js no la
    convierte y, al dejarla, vacía lo escrito (ADR 0019). Arrancar en la suya es del `initial` del
    formulario; las que se aceptan de regreso, de `elegibles_al_reabrir`."""
    opciones = opciones_de_unidad(insumo, de_compra)
    if (la_suya := _la_que_ya_no_aplica(de_compra, capturado)) is not None:
        opciones.append((str(la_suya.pk), f"{capturado.unidad} (ya no aplica)"))
        campo.widget.attrs["data-ya-no-aplica"] = str(la_suya.pk)
    campo.choices = opciones


class FormularioDeUnidad(forms.Form):
    """Alta de una unidad de compra: «1 saco = 0.05 ton»."""

    nombre = forms.CharField(
        max_length=40, label="Unidad de compra", help_text="Por ejemplo, saco."
    )
    factor = forms.DecimalField(
        min_value=Decimal("0.0000000001"),
        max_digits=24,
        decimal_places=10,
        label="Equivale a (en unidad de Opus)",
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "any"}),
    )


AL_REVES = "al_reves"


class FormularioDeLaVentana(FormularioDeUnidad):
    """El alta en la ventana «Otra unidad…»: la equivalencia se escribe en cualquier sentido,
    «1 PZA = 0.00672 TON» o, `al_reves`, «1 TON = 148.8 PZA» (se guarda como 1/148.8)."""

    sentido = forms.ChoiceField(
        required=False,
        choices=[("", "1 de la nueva = x de Opus"), (AL_REVES, "1 de Opus = x de la nueva")],
    )

    @property
    def al_reves(self) -> bool:
        return self.cleaned_data["sentido"] == AL_REVES

    def factor_de_la_unidad(self) -> Decimal:
        """Cuánto de la de Opus es una de la nueva (tras `is_valid`)."""
        escrito = self.cleaned_data["factor"]
        return unidades.al_reves(escrito) if self.al_reves else escrito


VER_EN = "ver-en"


class FormularioDeVerEn(forms.Form):
    """En qué unidad se ve la existencia de cada insumo de `insumos`: la de Opus o una de las que
    le aplican (`unidades`: {insumo_pk: [UnidadDeCompra]}). La pide `consulta` (`u-<pk>`; vacía,
    la de Opus); si no la pide, o pide una que no le aplica, arranca en la de `por_omision`
    ({insumo_pk: UnidadDeCompra}; sin ella, en la de Opus). Cada selector va en su renglón y es
    del formulario GET `#ver-en` (`VER_EN`), así que «Ver» envía la de todos."""

    def __init__(self, consulta, *, insumos, unidades, por_omision):
        super().__init__()
        self._elegidas = {}
        for insumo in insumos:
            suyas = {str(u.pk): u for u in unidades.get(insumo.pk, [])}
            pedida = consulta.get(f"u-{insumo.pk}")
            # Vacía: la de Opus; sin pedirla, o una que no le aplica: la de por omisión.
            elegida = arranca_en(
                insumo,
                por_omision=por_omision,
                eligio=pedida == "" or pedida in suyas,
                elegida=suyas.get(pedida),
            )
            self._elegidas[insumo.pk] = elegida
            self.fields[f"u-{insumo.pk}"] = forms.ChoiceField(
                required=False,
                label="Ver en",
                choices=opciones_de_unidad(insumo, suyas.values()),
                initial=str(elegida.pk) if elegida else "",
                widget=forms.Select(
                    attrs={"form": VER_EN, "aria-label": f"Ver en: {insumo.descripcion}"}
                ),
            )

    def elegida(self, insumo):
        """La unidad de compra en que se ve el insumo; None: la de Opus."""
        return self._elegidas[insumo.pk]

    def campo(self, insumo):
        return self[f"u-{insumo.pk}"]


class FormularioDeNombre(forms.Form):
    """Un nombre del catálogo de unidades, sin equivalencia: agregarlo o renombrar otro."""

    nombre = forms.CharField(max_length=40, label="Nombre", help_text="Por ejemplo, saco.")


class _CampoDeAlmacen(forms.ModelChoiceField):
    """Uno de `surtidos` ({almacen_pk: Surtido}), con las obras que surte si son varias. Las de los
    comunes van también junto al selector, que ya elegido corta lo que no cabe en su renglón."""

    surtidos: dict[int, Surtido] = {}

    def ofrecer(self, surtidos: list[Surtido]) -> None:
        self.surtidos = {surtido.almacen.pk: surtido for surtido in surtidos}
        self.queryset = Almacen.objects.filter(pk__in=self.surtidos)
        comunes = [(surtido.con_sus_obras,) for surtido in surtidos if surtido.comun]
        self.help_text = comunes and format_html(
            "<ul>{}</ul>", format_html_join("", "<li data-surte>{}</li>", comunes)
        )

    def label_from_instance(self, almacen) -> str:
        return self.surtidos[almacen.pk].con_sus_obras


class _CampoDeLoQueSurten(forms.Field):
    """Campo oculto: las obras que surtía cada almacén que ofreció la página, «12:3-4 15:7» (pks).
    Se lee como {almacen_pk: obras}, sin lo que no se entienda. La página manda siempre las de su
    `initial`, también al volver a pintarse: las de hoy, no las que llegaron."""

    widget = forms.HiddenInput

    def prepare_value(self, value: dict[int, frozenset[int]]) -> str:
        return " ".join(f"{pk}:{'-'.join(map(str, sorted(obras)))}" for pk, obras in value.items())

    def bound_data(self, data, initial):
        return initial

    def to_python(self, value: str | None) -> dict[int, frozenset[int]]:
        surtian = {}
        for almacen, _, obras in (parte.partition(":") for parte in (value or "").split()):
            pk, pks = enviados.entero(almacen), [enviados.entero(obra) for obra in obras.split("-")]
            if pk is not None and None not in pks:
                surtian[pk] = frozenset(pks)
        return surtian


class FormularioDeEnvio(doble_envio.ConToken):
    """Traspaso a otro almacén: el destino, cuánto se envía de cada insumo mostrado
    (`cantidad-<pk>`, vacío = nada) en qué unidad (`unidad-<pk>`, vacía = de Opus; arranca en la
    de `por_omision`) y una nota. Lleva el token del registro común
    (`cuentas.doble_envio.ConToken`), nuevo cada vez que se abre la pantalla: repetir el envío no
    envía otro traspaso (`traspasos.enviar`).

    La página manda también, en `destinos`, a qué obras surtía cada almacén que ofreció. Si el
    elegido ya no surte a las mismas se rechaza, y vuelve a pintarse con las de hoy. Uno que no
    viene ahí no se eligió en esta pantalla y se borra: una página abierta antes de que el destino
    fuera un almacén manda el número de una obra, que podría ser el de otro almacén."""

    destinos = _CampoDeLoQueSurten(required=False)  # antes que `destino`, que se lee con él
    destino = _CampoDeAlmacen(
        queryset=None,
        label="Almacén de destino",
        error_messages={
            "required": "Elige el almacén de destino.",
            "invalid_choice": "Ese almacén ya no puede ser el destino: es el que surte a esta obra "
            "o se quedó sin obras. Elige otro.",
        },
    )
    nota = forms.CharField(
        required=False,
        label="Nota (opcional)",
        help_text="Quién lo lleva, para qué frente…",
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, *args, destinos, insumos, unidades, por_omision=None, **kwargs):
        """`destinos`: los `almacenes.Surtido` que se ofrecen; `insumos`: los que el
        formulario muestra; `unidades`: {insumo_pk: [UnidadDeCompra]}; `por_omision`:
        {insumo_pk: la unidad con que arranca} (sin él, en la de Opus)."""
        super().__init__(*args, **kwargs)
        self.ofrecer(destinos)
        self._insumos = insumos
        self._unidades = {
            insumo.pk: {str(u.pk): u for u in unidades.get(insumo.pk, [])} for insumo in insumos
        }
        for insumo in insumos:
            self.fields[f"cantidad-{insumo.pk}"] = forms.DecimalField(
                required=False,
                min_value=Decimal("0.0001"),
                max_digits=24,
                decimal_places=10,
                label="Se envía",
                widget=forms.NumberInput(
                    attrs={
                        "inputmode": "decimal",
                        "step": "any",
                        "aria-label": f"Se envía: {insumo.descripcion}",
                    }
                ),
            )
            arranca = (por_omision or {}).get(insumo.pk)
            self.fields[f"unidad-{insumo.pk}"] = forms.ChoiceField(
                required=False,
                label="Unidad",
                choices=opciones_de_unidad(insumo, self._unidades[insumo.pk].values()),
                initial=str(arranca.pk) if arranca else "",
                widget=forms.Select(attrs={"aria-label": f"Unidad: {insumo.descripcion}"}),
            )

    def ofrecer(self, destinos: list[Surtido]) -> None:
        """Los destinos de ahora: al abrir la pantalla y al volver a pintarse tras un rechazo."""
        self.fields["destino"].ofrecer(destinos)
        self["destino"].help_text = self.fields["destino"].help_text  # ya se había leído
        self.fields["destinos"].initial = {
            surtido.almacen.pk: frozenset(obra.pk for obra in surtido.obras) for surtido in destinos
        }

    @property
    def surtia(self) -> frozenset[int]:
        """Las obras (pk) que surtía el destino elegido cuando se abrió la pantalla."""
        return self.cleaned_data["destinos"][self.cleaned_data["destino"].pk]

    def clean_destinos(self):
        """Sin el destino que no viene aquí: no se eligió en esta pantalla."""
        surtian = self.cleaned_data["destinos"]
        if enviados.entero(self.data.get("destino")) not in surtian:
            self.data = self.data.copy()
            self.data["destino"] = ""
        return surtian

    def clean_destino(self):
        destino = self.cleaned_data["destino"]
        ahora = self.fields["destino"].surtidos[destino.pk]
        if cambio := cambio_el_destino(ahora, self.cleaned_data["destinos"][destino.pk]):
            raise forms.ValidationError(cambio)
        return destino

    def filas(self):
        """Para la plantilla: [(insumo, campo de cantidad, campo de unidad)]."""
        return [
            (insumo, self[f"cantidad-{insumo.pk}"], self[f"unidad-{insumo.pk}"])
            for insumo in self._insumos
        ]

    def clean(self):
        datos = super().clean()
        if not any(datos.get(f"cantidad-{insumo.pk}") for insumo in self._insumos):
            raise forms.ValidationError("Escribe cuánto se envía de al menos un insumo.")
        return datos

    def por_enviar(self) -> list[PorEnviar]:
        """Lo que se envía (tras `is_valid`)."""
        return [
            PorEnviar(
                insumo,
                self.cleaned_data[f"cantidad-{insumo.pk}"],
                self._unidades[insumo.pk].get(self.cleaned_data[f"unidad-{insumo.pk}"]),
            )
            for insumo in self._insumos
            if self.cleaned_data.get(f"cantidad-{insumo.pk}")
        ]


class FormularioDeRecepcionDeTraspaso(forms.Form):
    """Cuánto llegó de cada renglón (`recibida-<pk>`, en la unidad en que se envió; propone lo
    enviado) y por qué llegó menos, obligatorio si de alguno llegó menos de lo enviado. La regla
    es la de `traspasos.recibir` (`traspasos.llego_menos`), que se pregunta solo por las
    cantidades válidas (la que no lo es ya lleva su error); aquí solo pone el error en la nota."""

    nota = forms.CharField(
        required=False,
        label="¿Por qué llegó menos?",
        help_text=(
            "Obligatorio si algo llegó incompleto; lo verán las dos obras y quien autoriza ajustes "
            "en la que envió."
        ),
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, *args, renglones, entre_almacenes=False, **kwargs):
        """`entre_almacenes`: alguno de los dos surte a varias obras, y la ayuda de la nota habla de
        almacenes y no de obras."""
        super().__init__(*args, **kwargs)
        if entre_almacenes:
            self.fields["nota"].help_text = (
                "Obligatorio si algo llegó incompleto; lo verán los dos almacenes y quien autoriza "
                "ajustes en el que envió."
            )
        self._renglones = renglones
        for renglon in renglones:
            llego = f"Llegó ({renglon.nombre_de_unidad})"
            self.fields[f"recibida-{renglon.pk}"] = forms.DecimalField(
                min_value=Decimal(0),
                max_value=renglon.enviada,
                max_digits=24,
                decimal_places=10,
                initial=f"{renglon.enviada.normalize():f}",  # «100», no «1E+2»
                label=llego,
                widget=forms.NumberInput(
                    attrs={
                        "inputmode": "decimal",
                        "step": "any",
                        "aria-label": f"{llego}: {renglon.insumo.descripcion}",
                    }
                ),
            )

    def campo(self, renglon):
        return self[f"recibida-{renglon.pk}"]

    def recibidas(self) -> dict:
        return {r: self.cleaned_data[f"recibida-{r.pk}"] for r in self._renglones}

    def clean(self):
        datos = super().clean()
        incompleto = any(
            llego_menos(r, datos[f"recibida-{r.pk}"])
            for r in self._renglones
            if f"recibida-{r.pk}" in datos
        )
        if incompleto and not (datos.get("nota") or "").strip():
            self.add_error("nota", POR_QUE_LLEGO_MENOS)
        return datos


def _campo_de_lo_que_sale(**opciones) -> forms.DecimalField:
    return forms.DecimalField(
        min_value=Decimal("0.0000000001"),
        max_digits=24,
        decimal_places=10,
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "any"}),
        **opciones,
    )


# La opción de `recibe` para quien no está en la lista: su nombre va en `otro`.
OTRA_PERSONA = "otra"


class _EnvioDeSalida(doble_envio.ConToken):
    """Lo de un envío del almacén al frente, sin la cantidad: en qué unidad (la de Opus o una de
    compra) y quién lo recibe, un usuario de la obra o un contratista (`recibe` = «u<pk>» o
    «c<pk>») o, si no, el nombre en `otro`. Sin nadie elegido ni escrito, el error va en el campo
    que falta: `otro` si se eligió «Otra persona», y si no, `recibe`. Lleva el token del registro
    común (`cuentas.doble_envio.ConToken`), nuevo cada vez que se abre la pantalla: repetir el envío
    no registra otra salida (`salidas.registrar`, `salidas.registrar_envio`)."""

    unidad = forms.ChoiceField(required=False)
    recibe = forms.ChoiceField(required=False, label="Recibe")
    otro = forms.CharField(
        max_length=120,
        required=False,
        label="O escribe quién recibe",
        help_text="Si no está en la lista: nombre y, si quieres, su puesto o cuadrilla.",
    )
    nota = forms.CharField(
        required=False, label="Nota (opcional)", widget=forms.Textarea(attrs={"rows": 2})
    )

    def __init__(self, *args, insumo, unidades, usuarios, contratistas, por_omision=None, **kwargs):
        """`por_omision`: la unidad de compra con que arranca (sin ella, la de Opus)."""
        super().__init__(*args, **kwargs)
        self._unidades = {str(u.pk): u for u in unidades}
        self.fields["unidad"].choices = opciones_de_unidad(insumo, unidades)
        self.fields["unidad"].initial = str(por_omision.pk) if por_omision else ""
        self._quienes = {f"u{u.pk}": u for u in usuarios} | {f"c{c.pk}": c for c in contratistas}
        opciones = [
            ("", "Elige quién recibe"),
            (OTRA_PERSONA, "Otra persona (escribe abajo)"),
        ]
        if usuarios:
            opciones.append(("Usuarios de la obra", [(f"u{u.pk}", _nombre(u)) for u in usuarios]))
        if contratistas:
            opciones.append(("Contratistas", [(f"c{c.pk}", c.nombre) for c in contratistas]))
        self.fields["recibe"].choices = opciones

    def clean_unidad(self):
        valor = self.cleaned_data.get("unidad")
        return self._unidades.get(valor) if valor else None

    def clean(self):
        datos = super().clean()
        # Un formulario que caducó se abre de nuevo: no se le pide nada más.
        if {"token", "recibe", "otro"} <= datos.keys() and not self.quien_recibe():
            falta = "otro" if datos["recibe"] == OTRA_PERSONA else "recibe"
            self.add_error(falta, QUIEN_RECIBE)
        return datos

    def quien_recibe(self):
        """El usuario, el contratista o el nombre escrito (tras `is_valid`)."""
        return self._quienes.get(self.cleaned_data.get("recibe")) or self.cleaned_data["otro"]

    def ir_al_primer_error(self) -> None:
        """Al volver a pintar un envío rechazado: la pantalla abre en el primer campo con error, la
        cantidad antes que lo demás, como van en ella (`autofocus`, también sin JavaScript). Con un
        error de todo el formulario, arriba, que es donde se lee."""
        if self.non_field_errors():
            return
        con_error = sorted(self.errors, key=lambda nombre: not nombre.startswith("cantidad"))
        if con_error:
            self.fields[con_error[0]].widget.attrs["autofocus"] = True


class FormularioDeSalida(_EnvioDeSalida):
    """Cuánto sale a una partida, en qué unidad y quién lo recibe."""

    cantidad = _campo_de_lo_que_sale()
    field_order = ["cantidad"]


# Lo escrito para una partida que dejó de estar entre abrir la pantalla y enviarla: no se registra
# nada (aquí y en «Agregar por insumo», `compras.forms.FormularioDeCeldas`).
LA_LISTA_CAMBIO = (
    "La lista de partidas cambió mientras capturabas: revisa las cantidades y vuelve a enviar."
)


class FormularioDeSalidaPorConcepto(_EnvioDeSalida):
    """Un envío a varios conceptos en sus lotes (`partidas`, las partidas de control propuestas):
    cuánto sale a cada una (`cantidad-<pk>`, vacío = nada), con una sola unidad y un solo «quién
    recibe» para todo el envío. Cada campo es su propia fila (`filas`), para que la pantalla le
    ponga al lado lo que necesite."""

    def __init__(self, *args, partidas, **kwargs):
        super().__init__(*args, **kwargs)
        self._partidas = list(partidas)
        for partida in self._partidas:
            self.fields[f"cantidad-{partida.pk}"] = _campo_de_lo_que_sale(
                required=False, label=f"Sale a {partida}"
            )

    def filas(self) -> list[tuple]:
        """Para la plantilla: [(partida, campo de su cantidad)], en el orden de `partidas`."""
        return [(partida, self[f"cantidad-{partida.pk}"]) for partida in self._partidas]

    def clean(self):
        datos = super().clean()
        nuestros = {f"cantidad-{p.pk}" for p in self._partidas}
        ajenos = [
            nombre
            for nombre, valor in self.data.items()
            if nombre.startswith("cantidad-") and nombre not in nuestros and str(valor).strip()
        ]
        if ajenos:
            # Una partida que se dejó de proponer entre la pantalla y el envío: no se registra
            # el resto sin él.
            raise forms.ValidationError(LA_LISTA_CAMBIO)
        if not any(datos.get(nombre) for nombre in nuestros):
            raise forms.ValidationError("Escribe cuánto sale a al menos una partida.")
        return datos

    def cantidades(self) -> dict:
        """{partida: cantidad} de los campos con cantidad, en el orden de `partidas` (tras
        `is_valid`)."""
        return {
            partida: cantidad
            for partida in self._partidas
            if (cantidad := self.cleaned_data.get(f"cantidad-{partida.pk}"))
        }


class FormularioDeDevolucion(doble_envio.ConToken):
    """Cuánto regresa del frente, en la unidad de la salida (`unidad`, su nombre, para la
    etiqueta). Lleva el token del registro común (`cuentas.doble_envio.ConToken`), nuevo cada vez
    que se abre la salida: repetir el envío no devuelve otra vez (`salidas.devolver`)."""

    cantidad = forms.DecimalField(
        min_value=Decimal("0.0000000001"),
        max_digits=24,
        decimal_places=10,
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "any"}),
    )
    nota = forms.CharField(
        required=False, label="Nota (opcional)", widget=forms.Textarea(attrs={"rows": 2})
    )

    def __init__(self, *args, unidad: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cantidad"].label = f"Regresa ({unidad})" if unidad else "Regresa"


def _nombre(usuario) -> str:
    return usuario.get_full_name() or usuario.get_username()


class FormularioDeAlmacen(ConLoMostrado, forms.Form):
    """El nombre de un almacén; manda el que mostraba (`cuentas.lo_mostrado`)."""

    nombre = forms.CharField(
        max_length=Almacen._meta.get_field("nombre").max_length,
        label="Nombre",
        help_text="Con el que lo reconocen en obra. No se repite.",
    )

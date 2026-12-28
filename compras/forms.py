import json
import re
from dataclasses import dataclass
from decimal import Decimal

from django import forms
from django.forms import BoundField
from django.utils.text import capfirst

from almacen.cifras import cifra, sin_coma_de_miles
from almacen.forms import (
    LA_LISTA_CAMBIO,
    elegibles_al_reabrir,
    opciones_de_unidad,
    selector_al_reabrir,
)
from almacen.models import UnidadDeCompra
from almacen.topes import en_el_campo
from almacen.unidades import Unidad, arranca_en, en_una_sola, no_es_la_de_hoy
from compras.captura_por_insumo import insumo_del_campo
from compras.cotizaciones import Condiciones, Precio
from compras.models import (
    TOPE_DE_LOS_DIAS_DE_CREDITO,
    UN_PASO_DE_LA_CAPTURA,
    ArticuloDeLaBolsa,
    BolsaDelArticulo,
    CompraPrevia,
    Flete,
    FormaDePago,
)
from compras.previas import A_NIVEL_OBRA
from compras.proveedores import SOLO_EL_ADMINISTRADOR
from compras.requisiciones import LA_DE_CADA_RENGLON, EnCeldas, PorAgregar
from compras.rfc import limpio
from cuentas import doble_envio, enviados
from cuentas.campos import CampoDeFecha
from cuentas.lo_mostrado import ConLoMostrado
from presupuesto.models import PartidaDeControl


class FormularioDeCantidades(forms.Form):
    """El paso 4 de la requisición: por cada insumo marcado, cuánto se pide
    (`cantidad-<pk>`; vacío: ese no se agrega), en qué unidad (`unidad-<pk>`; vacía: la de
    Opus; arranca en la de `por_omision`) y el motivo por si rebasa el saldo (`motivo-<pk>`)."""

    DECIMALES = 4

    def __init__(
        self,
        *args,
        insumos,
        unidades: dict[int, list[UnidadDeCompra]],
        por_omision: dict[int, UnidadDeCompra] | None = None,
        **kwargs,
    ):
        """`unidades`: {insumo_pk: [UnidadDeCompra]}; `por_omision`: {insumo_pk: la unidad con
        que arranca} (sin él, en la de Opus)."""
        super().__init__(*args, **kwargs)
        self._insumos = insumos
        self._unidades = {
            insumo.pk: {str(u.pk): u for u in unidades.get(insumo.pk, [])} for insumo in insumos
        }
        for n, insumo in enumerate(insumos):
            atributos = {"inputmode": "decimal", "step": "any"}
            if n == 0:
                atributos["autofocus"] = True
            self.fields[f"cantidad-{insumo.pk}"] = forms.DecimalField(
                required=False,
                min_value=Decimal("0.0001"),
                max_digits=14,
                decimal_places=self.DECIMALES,
                label="Cantidad",
                widget=forms.NumberInput(attrs=atributos),
            )
            arranca = (por_omision or {}).get(insumo.pk)
            self.fields[f"unidad-{insumo.pk}"] = forms.ChoiceField(
                required=False,
                label="Unidad",
                choices=opciones_de_unidad(insumo, self._unidades[insumo.pk].values()),
                initial=str(arranca.pk) if arranca else "",
            )
            self.fields[f"motivo-{insumo.pk}"] = forms.CharField(
                required=False,
                label="Motivo para rebasar el saldo",
                widget=forms.Textarea(attrs={"rows": 2}),
            )

    def empezar_en_el_motivo(self, insumo) -> None:
        """El cursor cae en el motivo de `insumo` (el que falta), no en la primera cantidad."""
        for campo in self.fields.values():
            campo.widget.attrs.pop("autofocus", None)
        self.fields[f"motivo-{insumo.pk}"].widget.attrs["autofocus"] = True

    def campos(self, insumo):
        """Para la plantilla: (cantidad, unidad, motivo) de un insumo."""
        return tuple(self[f"{campo}-{insumo.pk}"] for campo in ("cantidad", "unidad", "motivo"))

    def clean(self):
        datos = super().clean()
        if not self.errors and not any(datos.get(f"cantidad-{i.pk}") for i in self._insumos):
            raise forms.ValidationError("Escribe la cantidad de al menos un insumo.")
        return datos

    def por_agregar(self) -> list[PorAgregar]:
        """Lo que se agrega (tras `is_valid`): los insumos con cantidad."""
        return [
            PorAgregar(
                insumo,
                self.cleaned_data[f"cantidad-{insumo.pk}"],
                self._unidades[insumo.pk].get(self.cleaned_data[f"unidad-{insumo.pk}"]),
                self.cleaned_data[f"motivo-{insumo.pk}"],
            )
            for insumo in self._insumos
            if self.cleaned_data.get(f"cantidad-{insumo.pk}")
        ]


@dataclass(frozen=True)
class UnidadDelInsumo:
    """La unidad en que se captura un insumo en «Agregar por insumo»
    (`FormularioDeCeldas.unidad_de`): la elegida (None: la de Opus) entre las que ofrece su
    selector (`campo`), la de Opus y las de compra que le aplican (`de_compra`). `otra_unidad`:
    «Otra unidad…», la página de unidades del insumo de vuelta a la captura (vacía: no da de alta
    unidades).

    Cada cifra va en cada unidad del selector (`EnCadaUnidad`): lo que falta (`falta`: en una
    de compra, lo que suman las sugerencias de sus celdas, #740), la sugerencia de cada celda
    (`sugerencia`, hacia abajo) y lo que ya lleva (`en_cada_una`, al medio hacia arriba)."""

    insumo: object
    elegida: UnidadDeCompra | None
    de_compra: tuple[UnidadDeCompra, ...]
    campo: BoundField
    otra_unidad: str = ""

    @property
    def en(self) -> Unidad:
        return Unidad.de(self.elegida)

    @property
    def nombre(self) -> str:
        return self.en.nombre_en(self.insumo)

    @property
    def opcion(self) -> str:
        """Su valor en el selector: vacío, la de Opus."""
        return "" if self.elegida is None else str(self.elegida.pk)

    @property
    def ver(self) -> str:
        """El id de su formulario de «Ver», que lleva el selector."""
        return ver_unidad(self.insumo)

    @property
    def opciones(self) -> list[tuple[str, Unidad]]:
        """Cada unidad del selector con su valor en él."""
        return [("", Unidad.de(None)), *((str(u.pk), Unidad.de(u)) for u in self.de_compra)]

    @property
    def nombres(self) -> str:
        """{opción: el nombre de su unidad}, en JSON."""
        return json.dumps({opcion: u.nombre_en(self.insumo) for opcion, u in self.opciones})

    def en_cada_una(self, en_opus: Decimal) -> "EnCadaUnidad":
        """Una cantidad del insumo en unidad de Opus (lo que ya lleva) en cada unidad del
        selector, al medio hacia arriba."""
        return self._en_cada_una(lambda unidad: unidad.desde_opus(en_opus))

    def falta(self, de) -> "EnCadaUnidad":
        """Lo que falta en lo que suma celdas del insumo (`de`: el lote, la partida, el agrupador
        o el insumo de `captura_por_insumo`) en cada unidad del selector: en la de Opus, lo que
        suman sus celdas; en una de compra, lo que suman sus sugerencias en ella (`falta_en`,
        #740)."""
        return self._en_cada_una(de.falta_en)

    def sugerencia(self, celda) -> "EnCadaUnidad":
        """La sugerencia de una celda del insumo en cada unidad (`Celda.sugerencia_en`)."""
        return self._en_cada_una(celda.sugerencia_en)

    def _en_cada_una(self, en) -> "EnCadaUnidad":
        valores = {opcion: en(unidad) for opcion, unidad in self.opciones}
        return EnCadaUnidad(
            self.opcion,
            {opcion: cifra(valor) for opcion, valor in valores.items()},
            {opcion: u.nombre_en(self.insumo) for opcion, u in self.opciones},
            {opcion: en_el_campo(valor) for opcion, valor in valores.items()},
        )


@dataclass(frozen=True)
class EnCadaUnidad:
    """Una cantidad del insumo en cada unidad de su selector, por opción: para leerse (`cifras`)
    y como se escribe en el campo (`campos`). La pantalla la escribe en la elegida (`opcion`) y
    lleva las demás en JSON: static/js/agregar-por-insumo-unidad.js las cambia con el selector."""

    opcion: str
    cifras: dict[str, str]
    nombres: dict[str, str]
    campos: dict[str, str]

    @property
    def en_la_elegida(self) -> str:
        """«3,260.102»."""
        return self.cifras[self.opcion]

    @property
    def con_nombre(self) -> str:
        """«3,260.102 kilo»."""
        return f"{self.en_la_elegida} {self.nombres[self.opcion]}"

    @property
    def cifras_json(self) -> str:
        return json.dumps(self.cifras)

    @property
    def con_nombres_json(self) -> str:
        return json.dumps({o: f"{c} {self.nombres[o]}" for o, c in self.cifras.items()})

    @property
    def campos_json(self) -> str:
        return json.dumps(self.campos)


class _CantidadConComaDeMiles(forms.DecimalField):
    """Una cantidad que acepta también la coma de miles con que la pantalla escribe las cifras, la
    sugerencia entre ellas («3,060.102», `cifra`): escrita tal cual, vale lo mismo. Solo en grupos
    de tres: «1,5» sigue sin ser una cantidad. Es la de cada celda de «Agregar por insumo» y la de
    cada renglón en «Editar cantidades». La regla es `almacen.cifras.sin_coma_de_miles`, la misma
    con que la ruta del almacén lee varias cantidades al cambiar de unidad."""

    def to_python(self, value):
        if isinstance(value, str):
            value = sin_coma_de_miles(value)
        return super().to_python(value)


_MOTIVO_DEL_INSUMO = "Alguna celda rebasa lo que falta: escribe el motivo (uno para todo el insumo)"


class FormularioDeCeldas(forms.Form):
    """«Agregar por insumo», paso 3: la cantidad de cada celda de la captura
    (`captura_por_insumo.Celda`, en su campo `Celda.campo`); vacía, esa no se agrega. Si alguna
    está mal escrita no se agrega nada, y lo dice; tampoco si llega escrita una que ya no es celda
    (`escrito_fuera_de_las_celdas`). Cada insumo lleva su motivo (`motivo-<pk>`), uno para todas
    sus celdas, por si alguna rebasa el saldo; también el que no tiene celdas, que se carga por
    «Agregar otra partida».

    Cada insumo se captura en una sola unidad (`unidad-<pk>`; vacía: la de Opus), la de todas sus
    celdas. El selector de su encabezado arranca en la que pide la dirección (`en_la_direccion`, la
    de «Ver», si le aplica) o, sin ella, en la última con que se requisitó (`por_omision`); va en
    el formulario de «Ver» (`ver_unidad`), y en este la unidad en que va lo escrito llega en un
    campo escondido con el mismo nombre."""

    DECIMALES = FormularioDeCantidades.DECIMALES

    def __init__(
        self,
        data=None,
        *,
        insumos,
        celdas,
        unidades: dict[int, list[UnidadDeCompra]] | None = None,
        por_omision: dict[int, UnidadDeCompra] | None = None,
        en_la_direccion=None,
        otra_unidad: dict[int, str] | None = None,
        initial=None,
    ):
        """`insumos`: los de la captura, con celdas o sin ellas; `celdas`: las de todos ellos.
        `unidades`: {pk del insumo: las unidades de compra que le aplican}; `por_omision`: {pk del
        insumo: la última con que se requisitó} (`almacen.unidades.por_omision`);
        `en_la_direccion`: la consulta de la página; `otra_unidad`: {pk del insumo: «Otra
        unidad…»} (`almacen.otra_unidad.enlaces`). `initial`, sin `data`: lo escrito que se
        vuelve a pintar sin revisarlo («Agregar otra partida»), con la unidad en que se escribió."""
        super().__init__(data, initial=initial)
        self._celdas = list(celdas)
        self._pks_de_la_captura = {insumo.pk for insumo in insumos}
        self._otra_unidad = otra_unidad or {}
        self._de_compra: dict[int, dict[str, UnidadDeCompra]] = {}
        self._arranca: dict[int, UnidadDeCompra | None] = {}
        pedidas = en_la_direccion or {}
        for insumo in insumos:
            self.fields[_motivo(insumo.pk)] = forms.CharField(
                required=False, label=_MOTIVO_DEL_INSUMO
            )
            suyas = {str(u.pk): u for u in (unidades or {}).get(insumo.pk, [])}
            pedida = pedidas.get(_unidad(insumo.pk))
            self._de_compra[insumo.pk] = suyas
            self._arranca[insumo.pk] = arranque = arranca_en(
                insumo,
                por_omision=por_omision or {},
                eligio=pedida == "" or pedida in suyas,
                elegida=suyas.get(pedida or ""),
            )
            self.fields[_unidad(insumo.pk)] = forms.ChoiceField(
                required=False,
                label="Unidad",
                choices=opciones_de_unidad(insumo, suyas.values()),
                initial=str(arranque.pk) if arranque else "",
                widget=forms.Select(attrs={"form": ver_unidad(insumo)}),
            )
        for celda in self._celdas:
            self.fields[celda.campo] = _CantidadConComaDeMiles(
                required=False,
                min_value=UN_PASO_DE_LA_CAPTURA,
                max_digits=14,
                decimal_places=self.DECIMALES,
                error_messages={
                    "invalid": "No es una cantidad.",
                    "min_value": "Debe ser mayor que cero.",
                    "max_decimal_places": "Lleva más de 4 decimales.",
                    "max_digits": "Es demasiado grande.",
                    "max_whole_digits": "Es demasiado grande.",
                },
            )

    def campo(self, celda) -> BoundField:
        return self[celda.campo]

    def motivo(self, insumo) -> BoundField:
        return self[_motivo(insumo.pk)]

    def unidad_de(self, insumo) -> UnidadDelInsumo:
        """La unidad en que van las celdas del insumo: la que llegó en el envío, si es una de su
        selector; si no, en la que arranca."""
        return UnidadDelInsumo(
            insumo,
            self._elegida(insumo.pk),
            tuple(self._de_compra[insumo.pk].values()),
            self[_unidad(insumo.pk)],
            self._otra_unidad.get(insumo.pk, ""),
        )

    def _elegida(self, pk: int) -> UnidadDeCompra | None:
        # La del envío o, al volver a pintar lo escrito sin revisarlo, la de `initial`.
        enviada = (self.data if self.is_bound else self.initial).get(_unidad(pk))
        if enviada == "" or enviada in self._de_compra[pk]:
            return self._de_compra[pk].get(enviada)
        return self._arranca[pk]

    def escrito_fuera_de_las_celdas(self, enviado) -> bool:
        """¿Llega en `enviado` algo escrito en el campo de una celda (`Celda.campo`) de un insumo
        de la captura que ya no es de sus celdas? Entre abrir el paso y enviarlo, una versión
        retiró su partida o la dejó fuera de los lotes, ya no pide el insumo, o control de obra la
        quitó de las partidas de control: lo escrito ahí no es de ningún campo. No cuentan los
        vacíos (sin JavaScript viajan todas las celdas) ni los de un insumo que no está en la
        captura. La que se quedó sin saldo con algo escrito sigue siendo celda
        (`captura_por_insumo.captura`, `escritas`)."""
        suyas = {celda.campo for celda in self._celdas}
        return any(
            nombre not in suyas
            and insumo_del_campo(nombre) in self._pks_de_la_captura
            and str(valor).strip()
            for nombre, valor in enviado.items()
        )

    def clean(self):
        datos = super().clean()
        if self.escrito_fuera_de_las_celdas(self.data):
            # No se agrega lo demás sin lo que se escribió ahí.
            raise forms.ValidationError(LA_LISTA_CAMBIO)
        malas = [
            f"{c.insumo.descripcion} en {c.nombre}" for c in self._celdas if c.campo in self.errors
        ]
        if malas:
            cuales = (
                f"la cantidad de {malas[0]}"
                if len(malas) == 1
                else f"las cantidades de {', '.join(malas[:-1])} y {malas[-1]}"
            )
            raise forms.ValidationError(f"No se agregó nada: revisa {cuales}.")
        if not any(datos.get(celda.campo) for celda in self._celdas):
            raise forms.ValidationError("Escribe la cantidad de al menos un insumo.")
        return datos

    def por_agregar(self) -> list[EnCeldas]:
        """Lo que se agrega (tras `is_valid`): cada insumo con sus celdas con cantidad, en el orden
        de la captura, en la unidad de sus celdas y con su motivo."""
        insumos, cantidades = {}, {}
        for celda in self._celdas:
            if cantidad := self.cleaned_data.get(celda.campo):
                insumos[celda.insumo.pk] = celda.insumo
                cantidades.setdefault(celda.insumo.pk, {})[celda.partida] = cantidad
        return [
            EnCeldas(insumos[pk], suyas, self._elegida(pk), self.cleaned_data[_motivo(pk)])
            for pk, suyas in cantidades.items()
        ]


def _unidad(pk: int) -> str:
    """El campo de la unidad de un insumo en «Agregar por insumo», en sus dos formularios."""
    return f"unidad-{pk}"


def _motivo(pk: int) -> str:
    """El campo del motivo de un insumo en «Agregar por insumo»."""
    return f"motivo-{pk}"


def ver_unidad(insumo) -> str:
    """El id del formulario de «Ver» del insumo, que vuelve a abrir el paso en la unidad
    elegida."""
    return f"ver-unidad-{insumo.pk}"


_CAMPO_DE_CANTIDAD = re.compile(r"cantidad-(\d+)")

# La opción del selector de unidad de la edición con que cada renglón conserva la suya.
_LA_DE_CADA_RENGLON = "cada"


class _CantidadDelRenglon(_CantidadConComaDeMiles):
    """La cantidad de un renglón en «Editar cantidades»: la que ya `tiene` llega de vuelta tal cual
    y vale, también con más decimales que los de la captura (una propuesta con su cantidad exacta,
    `compras.propuestas`)."""

    def __init__(self, *, tiene: Decimal | None, **opciones):
        self._tiene = tiene
        super().__init__(**opciones)

    def run_validators(self, value):
        if value != self._tiene:
            super().run_validators(value)


class FormularioDeEdicion(forms.Form):
    """«Editar cantidades» de un insumo de la requisición sin enviar
    (`requisiciones.editar_cantidades`): la cantidad de cada renglón (`cantidad-<pk>`; vacía o en
    cero, lo quita), la unidad del insumo (`unidad`) y un motivo para el insumo, por si rebasa el
    saldo.

    `renglones`: los del insumo, cuyos campos arrancan en lo que tienen. Al guardar cuenta solo lo
    que llegó en el envío (con JavaScript, solo los campos que cambiaron), también de un renglón
    que ya no está: lo que no llegó no se toca y, al pintar la edición de nuevo, sigue en lo que
    tiene.

    La unidad es una para todos sus renglones, con las opciones del selector de una captura
    (`almacen/_selector_de_unidad.html`): la de Opus y `unidades`, las de compra que le aplican a
    `insumo`. Arranca en la de sus renglones si todos van en la misma unidad de compra (la misma
    opción del selector, con el mismo nombre y factor: `Unidad.es_la_misma`), también si dejó de
    aplicar (`selector_al_reabrir`, ADR 0019); si no (dos kilos de distinto factor son dos
    unidades), en «La de cada renglón», que no cambia ninguna. Lo que no la manda conserva la de
    arranque.
    `unidad_al_abrir` (oculto) dice en cuál arrancó al abrirse: si llega la misma, no se tocó y
    cada renglón conserva la suya, también el que otro agregó en otra unidad mientras tanto."""

    DECIMALES = FormularioDeCantidades.DECIMALES

    # Sin que el navegador las reponga con «Atrás», como los campos de las cantidades
    # (`compras/_renglon_a_editar.html`): vuelven juntos a lo que pintó el servidor.
    unidad = forms.ChoiceField(
        required=False, label="Unidad", widget=forms.Select(attrs={"autocomplete": "off"})
    )
    unidad_al_abrir = forms.CharField(
        required=False, widget=forms.HiddenInput(attrs={"autocomplete": "off"})
    )
    motivo = forms.CharField(required=False, label="Motivo, si rebasa el saldo")

    def __init__(self, data=None, *, insumo, renglones, unidades: list[UnidadDeCompra]):
        renglones = list(renglones)
        self._insumo = insumo
        self._aplican = {u.pk: u for u in unidades}
        self._renglones = {r.pk: r for r in renglones}
        self._enviados = [] if data is None else _enviados(data)
        en_una = len({r.unidad_de_compra_id for r in renglones}) == 1 and en_una_sola(
            r.su_unidad for r in renglones
        )
        arranca = str(renglones[0].unidad_de_compra_id or "") if en_una else _LA_DE_CADA_RENGLON
        iniciales = {
            **{_campo(r.pk): f"{r.cantidad.normalize():f}" for r in renglones},
            "unidad": arranca,
        }
        if data is not None:
            data = data.copy()
            for campo, valor in iniciales.items():
                data.setdefault(campo, valor)
        super().__init__(data, initial={**iniciales, "unidad_al_abrir": arranca})
        if en_una:
            self._unidades = elegibles_al_reabrir(unidades, renglones[0])
            selector_al_reabrir(self.fields["unidad"], insumo, unidades, renglones[0])
        else:
            self._unidades = {str(u.pk): u for u in unidades}
            self.fields["unidad"].choices = [
                (_LA_DE_CADA_RENGLON, "La de cada renglón"),
                *opciones_de_unidad(insumo, unidades),
            ]
        for pk in dict.fromkeys([*self._renglones, *self._enviados]):
            # Con la coma de miles, como las celdas de «Agregar por insumo».
            self.fields[_campo(pk)] = _CantidadDelRenglon(
                tiene=self._renglones[pk].cantidad if pk in self._renglones else None,
                required=False,
                min_value=0,
                max_digits=14,
                decimal_places=FormularioDeCantidades.DECIMALES,
                error_messages={
                    "invalid": "No es una cantidad.",
                    "min_value": "No puede ser negativa.",
                    "max_decimal_places": "Lleva más de 4 decimales.",
                    "max_digits": "Es demasiado grande.",
                    "max_whole_digits": "Es demasiado grande.",
                },
            )

    def campo(self, renglon) -> BoundField:
        return self[_campo(renglon.pk)]

    def clean(self):
        datos = super().clean()
        malos = [
            self._renglones[pk].cargado_a for pk in self._renglones if _campo(pk) in self.errors
        ]
        if malos:
            cuales = (
                f"la cantidad de {malos[0]}"
                if len(malos) == 1
                else f"las cantidades de {', '.join(malos[:-1])} y {malos[-1]}"
            )
            raise forms.ValidationError(f"No se guardó nada: revisa {cuales}.")
        return datos

    def trae_renglones_que_ya_no_estan(self) -> bool:
        """¿Llegó la cantidad de un renglón que ya no es del insumo (otro lo quitó)?"""
        return any(pk not in self._renglones for pk in self._enviados)

    def cantidades(self) -> dict[int, Decimal | None]:
        """Lo que llegó en el envío (tras `is_valid`): pk del renglón → su cantidad nueva (None si
        se vació)."""
        return {pk: self.cleaned_data[_campo(pk)] for pk in self._enviados}

    def unidad_elegida(self) -> UnidadDeCompra | object | None:
        """La unidad del insumo (tras `is_valid`): una de compra, None (la de Opus) o
        `requisiciones.LA_DE_CADA_RENGLON`, también si llegó la misma en que arrancó al abrirse."""
        valor = self.cleaned_data["unidad"]
        al_abrir = self.cleaned_data["unidad_al_abrir"]
        no_se_toco = "unidad_al_abrir" in self.data and valor == al_abrir
        if valor == _LA_DE_CADA_RENGLON or no_se_toco:
            return LA_DE_CADA_RENGLON
        return self._unidades.get(valor)

    def unidad_del_campo(self, renglon) -> str:
        """En qué unidad va lo que trae el campo de `renglon`, para su rótulo: la del selector (lo
        enviado o la de arranque) o, con «La de cada renglón» o la suya, la del renglón. La suya
        elegida, si el renglón va en ella con otro nombre o factor que los de hoy, con el nombre de
        hoy: guardar lo pasa a ella (`no_es_la_de_hoy`)."""
        valor = self["unidad"].value()
        suya = valor == str(renglon.unidad_de_compra_id or "")
        if valor == _LA_DE_CADA_RENGLON or (suya and not self._la_de_hoy_de(renglon, valor)):
            return renglon.unidad
        if valor and valor not in self._unidades:
            return renglon.unidad  # no es una opción: el envío no se guarda
        return Unidad.de(self._unidades.get(valor)).nombre_en(self._insumo)

    def _la_de_hoy_de(self, renglon, valor: str) -> bool:
        """¿El envío eligió en el selector `valor`, la unidad de `renglon`, y guardarlo lo pasa a
        la de hoy? Si no es la de arranque (`unidad_al_abrir`, como en `unidad_elegida`) y el
        renglón va en ella con otro nombre o factor."""
        se_eligio = self.is_bound and valor != self.data.get("unidad_al_abrir")
        return se_eligio and self.no_es_la_de_hoy(renglon)

    def ya_no_aplica(self, renglon) -> bool:
        """¿La unidad de compra de `renglon` dejó de aplicar al insumo? Su cantidad no se convierte
        (ADR 0019)."""
        return renglon.unidad_de_compra_id not in {None, *self._aplican}

    def no_es_la_de_hoy(self, renglon) -> bool:
        """¿`renglon` va en una unidad de compra que le aplica, pero con otro nombre o factor que
        los de hoy (`almacen.unidades.no_es_la_de_hoy`)? Elegirla en el selector lo pasa a la de
        hoy (`requisiciones.editar_cantidades`), aunque su campo diga la misma cifra."""
        unidad = self._aplican.get(renglon.unidad_de_compra_id)
        return no_es_la_de_hoy(renglon.su_unidad, unidad, self._insumo)


def _campo(pk: int) -> str:
    return f"cantidad-{pk}"


def _enviados(data) -> list[int]:
    """Los pk de los renglones cuya cantidad llegó en el envío (`cantidad-<pk>`). El campo cuyo
    pk no se lee (`cuentas.enviados`) no es la cantidad de un renglón: se ignora."""
    return enviados.enteros(m[1] for m in map(_CAMPO_DE_CANTIDAD.fullmatch, data) if m)


class FormularioDeFactor(forms.Form):
    factor = forms.DecimalField(
        min_value=Decimal("0.0000000001"),
        max_digits=24,
        decimal_places=10,
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "any"}),
    )


class FormularioDePropuesta(FormularioDeFactor):
    """Otro factor para una unidad de compra, con su motivo: lo autoriza el administrador."""

    motivo = forms.CharField(max_length=500)


class FormularioDeArticulo(forms.Form):
    """Lo que el residente pide a la bolsa de la obra o a la de indirectos, en texto libre."""

    descripcion = forms.CharField(
        max_length=200,
        label="¿Qué necesitas?",
        help_text="Por ejemplo, guantes de carnaza.",
        widget=forms.TextInput(attrs={"autofocus": True}),
    )
    unidad = forms.CharField(max_length=40, help_text="Por ejemplo, par o pieza.")
    cantidad = forms.DecimalField(
        min_value=Decimal("0.0001"),
        max_digits=14,
        decimal_places=4,
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "any"}),
    )
    bolsa = forms.ChoiceField(
        label="¿A qué bolsa va?",
        choices=[(b.value, capfirst(b.label)) for b in BolsaDelArticulo],
        initial=BolsaDelArticulo.OBRA,
        widget=forms.RadioSelect,
        help_text="La de indirectos es para los gastos indirectos de la obra, como la oficina de "
        "campo.",
    )
    nota = forms.CharField(
        required=False,
        label="Para qué o dónde (opcional)",
        widget=forms.Textarea(attrs={"rows": 2}),
    )


class FormularioDeProveedor(ConLoMostrado, forms.Form):
    """El alta y la ficha de un proveedor. La ficha manda lo que mostraba cada campo
    (`cuentas.lo_mostrado`), para guardar solo lo que se cambió.

    Con `rfc_fijo` (el RFC guardado de un proveedor validado, a quien no lo puede cambiar), el
    campo del RFC va deshabilitado y su ayuda dice por qué; el navegador no lo manda y se guarda el
    que tenía. Un campo deshabilitado de Django ignora en silencio lo que llega, así que si alguien
    lo manda con otro RFC (o vacío), `clean` lo rechaza en el campo: la ficha no dice «guardado»
    sin haberlo cambiado; si es el que mostraba la ficha, no lo tocó y no se rechaza. Al volver con
    el error, el campo pinta el RFC guardado."""

    nombre = forms.CharField(max_length=200, label="Nombre del proveedor")
    correo = forms.EmailField(
        required=False, label="Correo (opcional)", help_text="Para enviarle los pedidos."
    )
    rfc = forms.CharField(
        required=False,
        label="RFC (opcional)",
        help_text="Sin él es que no factura; con él, en cuanto el administrador lo valida, llegan "
        "a la app sus comprobantes a las empresas que le emitieron pedidos.",
    )

    def __init__(self, *args, rfc_fijo: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.rfc_fijo = rfc_fijo
        if rfc_fijo is not None:
            self.fields["rfc"].disabled = True
            self.fields["rfc"].help_text = SOLO_EL_ADMINISTRADOR

    def clean(self):
        datos = super().clean()
        nombre = self.add_prefix("rfc")
        if self.rfc_fijo is not None and nombre in self.data:
            llego, mostraba = (
                limpio(enviados.texto(self.data.get(campo, self.rfc_fijo)))
                for campo in (nombre, self.add_initial_prefix("rfc"))
            )
            if llego not in (self.rfc_fijo, mostraba):
                self.add_error("rfc", SOLO_EL_ADMINISTRADOR)
        return datos


def clave_del_item(item) -> str:
    """La clave de un item por cotizar en los nombres de sus campos: `i<pk>` (insumo) o `a<pk>`
    (artículo de la bolsa)."""
    return ("a" if isinstance(item, ArticuloDeLaBolsa) else "i") + str(item.pk)


@dataclass(frozen=True)
class SelectorDeUnidad:
    """El selector de unidad de un insumo por cotizar, `unidad-<clave>`, en la captura de la
    cotización y en la solicitud de cotización: la de Opus y las unidades de compra que le aplican
    (`de_compra`) y, si lo que se reabre (`capturado`: el renglón ya capturado, lo que trae el
    comparativo) está en una que ya no le aplica, también esa, rotulada
    (`almacen.forms.selector_al_reabrir`). De regreso solo acepta las que ofreció
    (`elegibles_al_reabrir`)."""

    nombre: str  # el del campo
    elegibles: dict[str, UnidadDeCompra]

    @classmethod
    def agregar(
        cls, form, clave: str, insumo, de_compra, capturado=None, *, label: str, arranca=None
    ) -> "SelectorDeUnidad":
        """Le agrega el campo a `form`. `arranca`: en qué arranca si el formulario no trae otra
        cosa (el pk de una unidad de compra, como cadena; vacía, la de Opus); sin ella, en la
        primera opción, la de Opus."""
        nombre = f"unidad-{clave}"
        campo = forms.ChoiceField(required=False, label=label)
        selector_al_reabrir(campo, insumo, de_compra, capturado)
        form.fields[nombre] = campo
        if arranca is not None:
            form.initial.setdefault(nombre, arranca)
        return cls(nombre, elegibles_al_reabrir(de_compra, capturado))

    def elegida(self, cleaned_data) -> UnidadDeCompra | None:
        """La unidad de compra con que regresó (tras `is_valid`); None: la de Opus."""
        return self.elegibles.get(cleaned_data.get(self.nombre) or "")


class FormularioDeCotizacion(forms.Form):
    """Proveedor, fecha y condiciones (todas opcionales), y un precio (opcional) por cada item:
    los insumos con la unidad en que se cotizan y los artículos de la bolsa en su unidad. Los
    campos de cada item se llaman `precio-i<pk>`/`unidad-i<pk>` (insumo) o `precio-a<pk>`
    (artículo). Que las condiciones cuadren (días de crédito solo con crédito…) lo decide
    `compras.cotizaciones`."""

    proveedor = forms.ModelChoiceField(queryset=None, empty_label="Elige el proveedor")
    fecha = CampoDeFecha()
    vigencia = CampoDeFecha(
        required=False, label="Vigencia", help_text="Hasta cuándo vale el precio."
    )
    dias_de_entrega = forms.IntegerField(
        required=False,
        min_value=0,
        max_value=999,
        label="Tiempo de entrega (días)",
        widget=forms.NumberInput(attrs={"inputmode": "numeric"}),
    )
    flete = forms.ChoiceField(
        required=False, label="Flete", choices=[("", "No lo dijo"), *Flete.choices]
    )
    forma_de_pago = forms.ChoiceField(
        required=False, label="Forma de pago", choices=[("", "No lo dijo"), *FormaDePago.choices]
    )
    dias_de_credito = forms.IntegerField(
        required=False,
        min_value=1,
        max_value=TOPE_DE_LOS_DIAS_DE_CREDITO,
        label="Días de crédito",
        help_text="Solo con crédito.",
        widget=forms.NumberInput(attrs={"inputmode": "numeric"}),
    )
    otras_condiciones = forms.CharField(
        required=False,
        label="Otras condiciones",
        help_text="Lo que no cabe arriba.",
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, *args, proveedores, items, unidades_por_insumo, capturados=None, **kwargs):
        """`items`: [(item, unidad propuesta: UnidadDeCompra | None)];
        `unidades_por_insumo`: {insumo_pk: [UnidadDeCompra]};
        `capturados`: al corregir, los renglones ya capturados de sus insumos ({insumo_pk: renglón
        de cotización}), que se reabren también en la unidad que ya no aplica."""
        super().__init__(*args, **kwargs)
        self.fields["proveedor"].queryset = proveedores
        capturados = capturados or {}
        self._items = []
        for item, propuesta in items:
            clave = clave_del_item(item)
            self.fields[f"precio-{clave}"] = forms.DecimalField(
                required=False,
                min_value=Decimal("0.0001"),
                max_digits=18,
                decimal_places=4,
                label="Precio sin IVA",
                widget=forms.NumberInput(
                    attrs={
                        "inputmode": "decimal",
                        "step": "any",
                        "aria-label": f"Precio sin IVA: {item.descripcion}",
                    }
                ),
            )
            unidad = None
            if not isinstance(item, ArticuloDeLaBolsa):
                unidad = SelectorDeUnidad.agregar(
                    self,
                    clave,
                    item,
                    unidades_por_insumo.get(item.pk, []),
                    capturados.get(item.pk),
                    label="por",
                    arranca=None if propuesta is None else str(propuesta.pk),
                )
            self._items.append((item, clave, unidad))

    def renglones(self):
        """Para la plantilla: [(item, campo de precio, campo de unidad o None)]."""
        return [
            (item, self[f"precio-{clave}"], None if unidad is None else self[unidad.nombre])
            for item, clave, unidad in self._items
        ]

    def precios(self) -> list[Precio]:
        """Los precios capturados (tras `is_valid`)."""
        precios = []
        for item, clave, unidad in self._items:
            precio = self.cleaned_data.get(f"precio-{clave}")
            if precio is None:
                continue
            elegida = None if unidad is None else unidad.elegida(self.cleaned_data)
            precios.append(Precio(item, precio, elegida))
        return precios

    def condiciones(self) -> Condiciones:
        """Las condiciones capturadas (tras `is_valid`)."""
        datos = self.cleaned_data
        return Condiciones(
            vigencia=datos.get("vigencia"),
            dias_de_entrega=datos.get("dias_de_entrega"),
            flete=datos.get("flete") or "",
            forma_de_pago=datos.get("forma_de_pago") or "",
            dias_de_credito=datos.get("dias_de_credito"),
            otras=datos.get("otras_condiciones") or "",
        )

    @staticmethod
    def iniciales(cotizacion) -> dict:
        """Lo capturado en `cotizacion`, para corregirla."""
        return {
            "proveedor": cotizacion.proveedor_id,
            "fecha": cotizacion.fecha,
            "vigencia": cotizacion.vigencia,
            "dias_de_entrega": cotizacion.dias_de_entrega,
            "flete": cotizacion.flete,
            "forma_de_pago": cotizacion.forma_de_pago,
            "dias_de_credito": cotizacion.dias_de_credito,
            "otras_condiciones": cotizacion.otras_condiciones,
        }


class FormularioDeArchivoDePrevias(forms.Form):
    archivo = forms.FileField(
        label="Plantilla llena (.xlsx)",
        widget=forms.ClearableFileInput(attrs={"accept": ".xlsx"}),
    )

    def clean_archivo(self):
        archivo = self.cleaned_data["archivo"]
        if archivo.size > 5 * 1024 * 1024:
            raise forms.ValidationError("El archivo pesa más de 5 MB: ¿es la plantilla?")
        return archivo


class FormularioDeInsumoDePrevia(forms.Form):
    """El primer paso de capturar una compra previa en pantalla: la clave del insumo, por GET,
    para pintar el formulario con las unidades que le aplican."""

    clave = forms.CharField(max_length=100, label="Clave del insumo")


class FormularioDeCompraPrevia(forms.Form):
    """Una compra previa de `insumo` en pantalla, con los mismos datos que una fila de la
    plantilla. La unidad se elige en el selector: la de Opus (vacía) o una unidad de compra que le
    aplica, sin escribirla ni su factor; la nueva se da de alta con «Otra unidad…». La partida de
    control se elige de las vigentes (vacía: a nivel obra). Al corregir una compra cuya partida se
    retiró, esa también se ofrece, marcada, para conservarla; igual su unidad de compra, si dejó
    de aplicar (`selector_al_reabrir`).

    La cantidad y el precio llegan como se escribieron: los redondea y los revisa
    `previas.guardar`, con la regla del archivo, y su rechazo se pinta bajo su campo."""

    cantidad = forms.DecimalField(
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "any"}),
    )
    unidad = forms.ChoiceField(required=False, label="Unidad")
    precio = forms.DecimalField(
        label="Precio unitario sin IVA",
        help_text="En la unidad elegida.",
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "any"}),
    )
    fecha = CampoDeFecha(help_text="Anterior a la fecha de corte.")
    proveedor = forms.CharField(
        max_length=200, required=False, help_text="Si no existe, se da de alta."
    )
    referencia = forms.CharField(
        max_length=100, required=False, help_text="Folio de factura, nota o remisión."
    )
    partida = forms.ChoiceField(required=False, label="Partida de control")

    def __init__(
        self,
        *args,
        insumo,
        unidades: list[UnidadDeCompra],
        partidas,
        retirada: PartidaDeControl | None = None,
        capturada: CompraPrevia | None = None,
        **kwargs,
    ):
        """`unidades`: las de compra que aplican a `insumo`; `partidas`: las
        `previas.PartidaConNombre` vigentes de la obra; `retirada`: la partida que ya tiene la
        compra que se corrige, si ya no es vigente; `capturada`: la compra que se corrige, si
        sigue en `insumo`."""
        super().__init__(*args, **kwargs)
        self._insumo = insumo
        self._unidades = elegibles_al_reabrir(unidades, capturada)
        selector_al_reabrir(self.fields["unidad"], insumo, unidades, capturada)
        self._partidas = {str(p.partida.pk): p.partida for p in partidas}
        opciones = [("", A_NIVEL_OBRA)]
        if retirada is not None:
            self._partidas[str(retirada.pk)] = retirada
            nombres = (retirada.presupuesto.nombre, retirada.lote, retirada.nombre)
            nombre = " · ".join(str(n) for n in nombres if n)
            opciones.append((str(retirada.pk), f"{nombre} (retirada)"))
            self.fields["partida"].help_text = (
                "Su partida de control se retiró del presupuesto vigente: puedes conservarla o "
                "cambiarla a una vigente."
            )
        self.fields["partida"].choices = opciones + [
            (str(p.partida.pk), " · ".join(n for n in p.nombres if n)) for p in partidas
        ]

    def datos(self) -> dict:
        """La fila para `previas.guardar` (tras `is_valid`): la clave del insumo y el nombre de la
        unidad elegida, como los escribiría la plantilla, y su pk en `unidad_de_compra`, con el
        que se conserva la que la compra ya tenía."""
        datos = dict(self.cleaned_data)
        datos.pop("token", None)  # el de la captura nueva va aparte: no es de la fila
        elegida = self._unidades.get(datos["unidad"])
        datos["clave"] = self._insumo.clave
        datos["unidad"] = elegida.nombre if elegida else self._insumo.unidad
        datos["unidad_de_compra"] = elegida.pk if elegida else None
        datos["partida"] = self._partidas.get(datos.get("partida") or "")
        return datos


class FormularioDeCompraPreviaNueva(doble_envio.ConToken, FormularioDeCompraPrevia):
    """La captura nueva de una compra previa: la misma, con el token del registro común
    (`cuentas.doble_envio.ConToken`), nuevo cada vez que se abre. Corregir una compra previa no
    lo lleva: escribe sobre la misma."""

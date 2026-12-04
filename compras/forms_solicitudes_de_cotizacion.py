"""Formulario de la solicitud de cotización (aparte de `compras.forms` para no chocar con otros
tickets que lo editan)."""

from decimal import Decimal
from typing import NamedTuple

from django import forms
from django.forms import BoundField

from almacen.cifras import exacta
from almacen.models import UnidadDeCompra
from compras.forms import SelectorDeUnidad, clave_del_item
from compras.forms_pedidos import campo_del_uso_del_cfdi, ofrecer_empresas_con_su_uso
from compras.pdf import RenglonPorCotizar


class _EnElComparativo(NamedTuple):
    """Lo que el selector de unidad lee de lo que trae el comparativo, como de un renglón capturado
    (`almacen.forms.selector_al_reabrir`): en `unidad_de_compra`, la del comparativo solo si ya no
    le aplica al insumo (la que le aplica ya va entre las suyas, y en ella arranca el selector por
    el `initial` del formulario), y en `unidad`, su nombre guardado."""

    unidad_de_compra: UnidadDeCompra | None
    unidad: str


class ItemPorCotizar(NamedTuple):
    """Lo que la pantalla muestra de un item del comparativo: el insumo o artículo de la bolsa y
    lo por pedir (`cantidad`) en la unidad del comparativo (`unidad`, su nombre). Sin sus montos
    (el costo de Opus, las ofertas): la solicitud no lleva precios, así que no llegan a la
    plantilla, tampoco a quien ve costos (README, «Convenciones»)."""

    item: object
    es_de_la_bolsa: bool
    cantidad: Decimal
    unidad: str


class RenglonDeLaSolicitud(NamedTuple):
    """Un item del formulario, para la plantilla: lo que muestra (`ItemPorCotizar`), la clave de
    sus campos (`i<pk>` o `a<pk>`), la casilla, la cantidad, el selector de unidad (None en la
    bolsa) y «Otra unidad…» (la página de unidades del insumo, de vuelta aquí; vacía en la bolsa
    o para quien no da de alta unidades)."""

    c: ItemPorCotizar
    clave: str
    incluir: BoundField
    cantidad: BoundField
    unidad: BoundField | None
    otra_unidad: str


class _Item(NamedTuple):
    """Un item por cotizar: lo que trae el comparativo (`comparativo.Comparativo`), la clave de
    sus campos y, en un insumo, su selector de unidad y la unidad de compra del comparativo si ya
    no le aplica. Sin selector es de la bolsa, y va en la suya."""

    c: object
    clave: str
    unidad: SelectorDeUnidad | None
    ya_no_aplica: UnidadDeCompra | None = None


class FormularioDeSolicitudDeCotizacion(forms.Form):
    """Proveedor, empresa, uso del CFDI, lugar de entrega, fecha límite, condiciones y contacto, y
    por cada item por cotizar si entra, cuánto se pide y, en un insumo, en qué unidad. Los campos
    de cada item se llaman `incluir-<clave>`, `cantidad-<clave>` y `unidad-<clave>`, con la clave
    `i<pk>` (insumo) o `a<pk>` (artículo de la bolsa, que va en la suya: sin unidad), como en
    `FormularioDeCotizacion`. El proveedor solo pone su nombre en el PDF: no cambia la empresa ni
    otro campo.

    La unidad es la del selector de la captura de la cotización (`compras.forms.SelectorDeUnidad`):
    la de Opus y las de compra que le aplican al insumo. Arranca en la unidad del comparativo, la
    unidad en que más se requisitó (la de más renglones por pedir; en un empate, la de la
    requisición más antigua), con lo por pedir en ella; si esa ya no le aplica, va también entre
    las opciones, rotulada (ADR 0019). Solo se aceptan de regreso las que se ofrecieron, y solo en
    lo marcado: la de un renglón sin marcar, como su cantidad, no sale al PDF. Lo escrito sale al
    PDF tal cual, con el nombre de la unidad elegida: no se convierte ni se guarda."""

    # Al cambiar de unidad, static/js/capturas.js convierte lo escrito a los decimales que imprime
    # el PDF (`almacen.cifras.cifra`, en compras/pdf.py). El campo acepta más: los de la cantidad
    # con que arranca, lo por pedir tal cual.
    DECIMALES = 4

    proveedor = forms.ModelChoiceField(
        queryset=None,
        required=False,
        label="Proveedor (opcional)",
        empty_label="Sin proveedor: la misma para varios",
        help_text="Su nombre sale en el PDF.",
    )
    empresa = forms.ModelChoiceField(
        queryset=None, empty_label="Elige la empresa", help_text="Sale con su razón social y RFC."
    )
    uso_del_cfdi = campo_del_uso_del_cfdi(help_text="Con el que el proveedor facturaría.")
    lugar_de_entrega = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}))
    fecha_limite = forms.DateField(
        label="Fecha límite para cotizar",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    condiciones = forms.CharField(
        required=False,
        label="Condiciones que se piden (opcional)",
        help_text="Flete incluido, crédito, vigencia mínima…",
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    contacto = forms.CharField(
        help_text="A quién le contesta el proveedor.",
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, *args, proveedores, pendientes, unidades_por_insumo, **kwargs):
        """`pendientes`: [comparativo.Comparativo] de lo por cotizar de la obra;
        `unidades_por_insumo`: {insumo_pk: [UnidadDeCompra]}, las que le aplican a cada insumo
        (`almacen.unidades.por_insumo`)."""
        super().__init__(*args, **kwargs)
        self.fields["proveedor"].queryset = proveedores
        ofrecer_empresas_con_su_uso(self)
        ya_no_aplican = _las_que_ya_no_aplican(pendientes, unidades_por_insumo)
        self._items: list[_Item] = []
        for c in pendientes:
            clave = clave_del_item(c.item)
            self.fields[f"incluir-{clave}"] = forms.BooleanField(
                required=False, initial=True, label="Cotizar"
            )
            self.fields[f"cantidad-{clave}"] = forms.DecimalField(
                required=False,
                min_value=Decimal("0.0000000001"),
                max_digits=24,
                decimal_places=10,
                initial=exacta(c.cantidad),
                label="Cantidad",
                widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "any"}),
            )
            if c.es_de_la_bolsa:
                self._items.append(_Item(c, clave, None))
                continue
            ya_no_aplica = ya_no_aplican.get(c.unidad_de_compra_id)
            unidad = SelectorDeUnidad.agregar(
                self,
                clave,
                c.item,
                unidades_por_insumo.get(c.item.pk, []),
                _EnElComparativo(ya_no_aplica, c.unidad),
                label="Unidad",
                arranca=str(c.unidad_de_compra_id or ""),
            )
            self._items.append(_Item(c, clave, unidad, ya_no_aplica))

    def insumos(self) -> list:
        """Los items que llevan el selector de unidad, para su «Otra unidad…»: los insumos."""
        return [i.c.item for i in self._items if i.unidad is not None]

    def renglones(self, otra_unidad: dict[int, str] | None = None) -> list[RenglonDeLaSolicitud]:
        """Para la plantilla, en el orden de lo por cotizar. `otra_unidad`: {pk del insumo: «Otra
        unidad…»} (`almacen.otra_unidad.enlaces` de `insumos()`); sin él, ninguno lo lleva."""
        otra_unidad = otra_unidad or {}
        return [
            RenglonDeLaSolicitud(
                ItemPorCotizar(i.c.item, i.c.es_de_la_bolsa, i.c.cantidad, i.c.unidad),
                i.clave,
                self[f"incluir-{i.clave}"],
                self[f"cantidad-{i.clave}"],
                None if i.unidad is None else self[i.unidad.nombre],
                "" if i.unidad is None else otra_unidad.get(i.c.item.pk, ""),
            )
            for i in self._items
        ]

    def clean(self):
        datos = super().clean()
        incluidos = 0
        for i in self._items:
            if not datos.get(f"incluir-{i.clave}"):
                # No sale al PDF: su unidad, como su cantidad, no detiene la descarga.
                if i.unidad is not None:
                    self.errors.pop(i.unidad.nombre, None)
                continue
            incluidos += 1
            cantidad = f"cantidad-{i.clave}"
            if datos.get(cantidad) is None and cantidad not in self.errors:
                self.add_error(cantidad, "Escribe cuánto se cotiza.")
        if self._items and not incluidos:
            raise forms.ValidationError("Elige al menos un insumo.")
        return datos

    def por_cotizar(self) -> list[RenglonPorCotizar]:
        """Lo elegido, con la cantidad capturada y el nombre de la unidad elegida (tras
        `is_valid`)."""
        return [
            RenglonPorCotizar(
                i.c.item.descripcion,
                self.cleaned_data[f"cantidad-{i.clave}"],
                self._nombre_de_la_unidad(i),
            )
            for i in self._items
            if self.cleaned_data.get(f"incluir-{i.clave}")
        ]

    def _nombre_de_la_unidad(self, item: _Item) -> str:
        """El de la bolsa, el suyo; en un insumo, el de Opus, el de la unidad de compra elegida o,
        si es la del comparativo que ya no aplica, el nombre guardado en lo requisitado."""
        if item.unidad is None:
            return item.c.unidad
        elegida = item.unidad.elegida(self.cleaned_data)
        if elegida is None:
            return item.c.item.unidad
        return item.c.unidad if elegida == item.ya_no_aplica else elegida.nombre


def _las_que_ya_no_aplican(pendientes, unidades_por_insumo) -> dict[int, UnidadDeCompra]:
    """{pk: unidad de compra} de las del comparativo que ya no le aplican a su insumo, de la base:
    el comparativo solo trae su pk, y las que le aplican ya vienen en `unidades_por_insumo`."""
    pks = set()
    for c in pendientes:
        if c.es_de_la_bolsa or c.unidad_de_compra_id is None:
            continue
        if c.unidad_de_compra_id not in {u.pk for u in unidades_por_insumo.get(c.item.pk, [])}:
            pks.add(c.unidad_de_compra_id)
    return UnidadDeCompra.objects.in_bulk(pks) if pks else {}

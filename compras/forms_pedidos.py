"""Formularios de empresas y pedidos (aparte de `compras.forms` para no chocar con otros
tickets que lo editan): la empresa y su logo, la firma de autorización de la obra, y el pedido. El
campo del uso del CFDI y las empresas con su uso habitual los comparte el formulario de la
solicitud de cotización (`compras.forms_solicitudes_de_cotizacion`). El token de un solo uso del
pedido nuevo es el campo del registro común (`cuentas.doble_envio.ConToken`)."""

import dataclasses
import json
import re
from decimal import Decimal

from django import forms
from django.db.models import Q

from almacen import topes
from almacen.cifras import cifra
from almacen.unidades import Unidad
from compras import campos_por_envio, empresas, pedidos, reparto, umbral
from compras.insumo_del_pedido import (
    InsumoDelPedido,
    LoteDelPedido,
    PartidaDelPedido,
    insumos_del_pedido,
)
from compras.models import (
    SIN_USO_DEL_CFDI,
    TOPE_DEL_SKU,
    ArticuloDeLaBolsa,
    RenglonDeRequisicion,
    TasaDeIva,
    UsoDelCfdi,
    credito_en_palabras,
    importe_al_centavo,
    iva_al_centavo,
)
from compras.por_insumo import lugar_en_el_arbol
from cuentas import doble_envio, enviados
from cuentas.listas import en_lista
from cuentas.lo_mostrado import ConLoMostrado
from presupuesto import vigente
from presupuesto.models import con_su_agrupador
from presupuesto.por_partida import RETIRADA


def campo_del_uso_del_cfdi(label: str = "Uso del CFDI", **opciones) -> forms.ChoiceField:
    """El mismo en la empresa, el pedido y la solicitud de cotización: «Sin uso del CFDI» (vacío)
    y las claves del catálogo."""
    return forms.ChoiceField(
        required=False,
        choices=[("", SIN_USO_DEL_CFDI), *UsoDelCfdi.choices],
        label=label,
        **opciones,
    )


def ofrecer_empresas_con_su_uso(form: forms.Form) -> None:
    """Las empresas a elegir en el campo `empresa` del formulario y, en el del uso, el habitual de
    cada una: static/js/uso-del-cfdi.js lo pone al elegir otra empresa."""
    form.fields["empresa"].queryset = empresas.todas()
    habituales = empresas.todas().values_list("pk", "uso_del_cfdi")
    form.fields["uso_del_cfdi"].widget.attrs["data-usos-habituales"] = json.dumps(
        {str(pk): uso for pk, uso in habituales}
    )


class FormularioDeEmpresa(ConLoMostrado, forms.Form):
    """El alta y los datos de una empresa; al corregirlos manda lo que mostraba cada campo, para
    guardar solo lo que se cambió (`cuentas.lo_mostrado`)."""

    nombre = forms.CharField(max_length=200, label="Razón social")
    clave = forms.CharField(
        max_length=10, help_text="Corta: encabeza los folios de sus pedidos (CA-12)."
    )
    rfc = forms.CharField(
        label="RFC", help_text="La reconoce como receptora de las facturas de sus proveedores."
    )
    domicilio = forms.CharField(
        required=False,
        label="Domicilio (opcional)",
        help_text="Sale en el PDF del pedido.",
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    uso_del_cfdi = campo_del_uso_del_cfdi(
        "Uso habitual del CFDI",
        help_text="El que se propone en sus pedidos y solicitudes de cotización.",
    )


class FormularioDeFirma(ConLoMostrado, forms.Form):
    """El cargo y el nombre de quien firma, y la ficha de la imagen si se sube otra. Manda lo que
    mostraba la pantalla (`cuentas.lo_mostrado`), también en `imagen` la clave de la imagen que se
    veía: los tres son de la misma persona. Sin firma, los tres van vacíos."""

    cargo = forms.CharField(
        max_length=120,
        label="Cargo de quien firma",
        error_messages={"required": "Escribe el cargo de quien firma."},
    )
    nombre = forms.CharField(
        max_length=200,
        required=False,
        label="Nombre (opcional)",
        help_text="Sin nombre, la firma lleva solo el cargo.",
    )
    firma = forms.CharField(widget=forms.HiddenInput, required=False)
    imagen = forms.CharField(widget=forms.HiddenInput, required=False)


class FormularioDeLogo(forms.Form):
    """La ficha de la imagen que static/js/adjunto.js ya subió al bucket."""

    logo = forms.CharField(
        widget=forms.HiddenInput, error_messages={"required": "Elige la imagen del logo."}
    )


# Los nombres de los campos del pedido nuevo de antes de que se nombraran por su lugar (spec #765):
# por el origen del pedido de su primer renglón, «r<pk>» o «a<pk>». Solo sirven mientras quede
# abierta una pantalla de antes del despliegue de la spec: después se quitan, con `_caduco` y las
# pruebas «…caduca» de compras/tests/test_pedido_nuevo_por_lote_y_partida.py.
_DE_ANTES = re.compile(r"(?:cantidad|iva|quitar|total)-[ra]\d+")

# El nombre del campo de cantidad de un lugar (`_Lugar.campo`).
_LUGAR = re.compile(
    r"cantidad-(?:i(?P<insumo>\d+)-(?P<lote>[ls])(?P<de_lote>\d+)"
    r"-(?P<partida>[px])(?P<de_partida>\d+)|b(?P<articulo>\d+))"
)


@dataclasses.dataclass(frozen=True)
class _Lugar:
    """Dónde cae lo escrito en un campo de cantidad del pedido nuevo, que no cambia con lo por
    pedir (spec #765): un insumo de Opus (`insumo`, su pk) en un lote (`lote`) o en lo sin lote
    de un presupuesto (`presupuesto`), en una posición (`partida`, la clave de la posición) o en
    una partida retirada (`partida`, su pk, y `retirada`); o un artículo de la bolsa
    (`articulo`). Su campo (`campo`, `del_campo`) es `cantidad-<insumo>-<lote>-<partida>`: la
    clave del insumo (`clave`, «i<pk>»), la del lote («l<pk>» de un lote, «s<pk>» de lo sin lote
    de un presupuesto) y la de la partida («p<pk>» de su posición, «x<pk>» de la retirada); en la
    bolsa, `cantidad-<clave del artículo>` («b<pk>»)."""

    insumo: int | None = None
    lote: int | None = None
    presupuesto: int | None = None
    partida: int | None = None
    retirada: bool = False
    articulo: int | None = None

    @classmethod
    def de(
        cls,
        insumo: InsumoDelPedido,
        lote: LoteDelPedido | None = None,
        partida: PartidaDelPedido | None = None,
    ) -> "_Lugar":
        """El de un campo del insumo del pedido: su partida en su lote; en la bolsa, su artículo.
        La clave del lote es la de `compras.por_insumo.EnLote` («<pk>» de un lote,
        «presupuesto-<pk>» de lo sin lote) y la de la partida, la de su posición o
        («retirada», <pk>)."""
        if partida is None:
            return cls(articulo=insumo.articulo.pk)
        tipo, pk = partida.clave
        sin_lote = lote.clave.removeprefix("presupuesto-")
        return cls(
            insumo=insumo.insumo.pk,
            lote=int(lote.clave) if sin_lote == lote.clave else None,
            presupuesto=int(sin_lote) if sin_lote != lote.clave else None,
            partida=pk,
            retirada=tipo == "retirada",
        )

    @classmethod
    def del_campo(cls, nombre: str) -> "_Lugar | None":
        """El lugar del nombre de un campo; None si no es el de un lugar, o si alguno de sus pk
        no se lee (`cuentas.enviados`)."""
        hallado = _LUGAR.fullmatch(nombre)
        if hallado is None:
            return None
        if hallado["articulo"]:
            articulo = enviados.entero(hallado["articulo"])
            return None if articulo is None else cls(articulo=articulo)
        insumo, de_lote, de_partida = (
            enviados.entero(hallado[grupo]) for grupo in ("insumo", "de_lote", "de_partida")
        )
        if None in (insumo, de_lote, de_partida):
            return None
        return cls(
            insumo=insumo,
            lote=de_lote if hallado["lote"] == "l" else None,
            presupuesto=de_lote if hallado["lote"] == "s" else None,
            partida=de_partida,
            retirada=hallado["partida"] == "x",
        )

    @property
    def clave(self) -> str:
        """La de su insumo, o la de su artículo, en el formulario (`_clave`)."""
        return f"i{self.insumo}" if self.articulo is None else f"b{self.articulo}"

    @property
    def campo(self) -> str:
        if self.articulo is not None:
            return f"cantidad-{self.clave}"
        del_lote = f"l{self.lote}" if self.lote is not None else f"s{self.presupuesto}"
        de_la_partida = f"{'x' if self.retirada else 'p'}{self.partida}"
        return f"cantidad-{self.clave}-{del_lote}-{de_la_partida}"

    @classmethod
    def del_renglon(cls, renglon: RenglonDeRequisicion) -> "tuple[_Lugar, _Lugar]":
        """Los dos lugares en que puede estar un renglón de un insumo de Opus: el de su insumo en
        su lote (o en lo sin lote de su presupuesto) y en su posición (la dice `vigente`, que lee
        la rama modelo) o, si se escribió como retirada, en su partida."""
        en_su_posicion = cls(
            insumo=renglon.insumo_id,
            lote=renglon.lote_id,
            presupuesto=renglon.partida.presupuesto_id if renglon.lote_id is None else None,
            partida=vigente.clave_de_posicion(renglon.partida),
        )
        retirada = dataclasses.replace(en_su_posicion, partida=renglon.partida_id, retirada=True)
        return en_su_posicion, retirada


CERO = Decimal(0)

# El error del motivo del excedente que falta, en su campo (`motivo-<clave>`).
SIN_MOTIVO_DEL_EXCEDENTE = "Pides más de lo por pedir: escribe por qué."


@dataclasses.dataclass(frozen=True)
class CampoEnElFormulario:
    """Un campo de cantidad de un insumo del pedido: el de una partida de control en un lote
    (`partida`, la `PartidaDelPedido`) o, en la bolsa, el de su artículo (`partida` None). Con sus
    renglones propuestos, en el orden del reparto (la misma partida en un lote, en dos
    requisiciones, son dos), y lo por pedir, la suma de lo de sus renglones: su tope y su «Máx»
    (`almacen.topes.EnUnidad`). Lo escrito en él se reparte entre sus renglones
    (`_lo_que_se_pide`); `se_pide` es lo que se pediría de ellos con lo escrito en todo su
    insumo: lo suyo o, si manda el total, lo que les toca de él, con su parte del excedente del
    pedido. Su unidad y su precio son los de su insumo del pedido."""

    renglones: tuple
    cantidad: forms.BoundField
    por_pedir: topes.EnUnidad
    partida: PartidaDelPedido | None
    se_pide: Decimal

    @property
    def escrito(self) -> Decimal:
        return _escrito(self.cantidad)


@dataclasses.dataclass(frozen=True)
class LoteEnElFormulario:
    """Un lote del insumo del pedido (`compras.insumo_del_pedido.LoteDelPedido`: su clave, su
    nombre, su banda y, en `cantidad`, lo que suma lo por pedir de sus renglones, en la unidad
    del insumo) con los campos de sus partidas, en el orden del árbol: `cantidad` es lo que se
    pediría de sus partidas con lo escrito (`CampoEnElFormulario.se_pide`): lo que dicen sus
    campos, salvo que mande el total del insumo."""

    lote: LoteDelPedido
    campos: list[CampoEnElFormulario]

    @property
    def cantidad(self) -> Decimal:
        return sum((campo.se_pide for campo in self.campos), CERO)


@dataclasses.dataclass(frozen=True)
class InsumoEnElFormulario:
    """Un insumo del pedido (`compras.insumo_del_pedido`) con su IVA, su «Quitar del pedido», su
    total (con su «Máx»: `por_pedir`, la suma de lo por pedir de sus renglones), el motivo de su
    excedente (spec #78), su SKU (spec #86), sus lotes (ninguno en la bolsa) y sus campos, lote
    por lote (en la bolsa, el de su artículo), y lo que se pediría de cada renglón con lo escrito
    (`se_pide`, en el orden del reparto: `_lo_que_se_pide`, con el excedente del pedido si el
    total lo lleva) y lo que suma: la cantidad, la de la lista y la de «Todos los lotes», el
    importe sin IVA y el IVA (cada renglón al centavo, como `RenglonDePedido`). Lo que no es una
    cantidad cuenta como cero."""

    insumo: InsumoDelPedido
    iva: forms.BoundField
    quitar: forms.BoundField
    total: forms.BoundField
    motivo_del_excedente: forms.BoundField
    sku: forms.BoundField
    por_pedir: topes.EnUnidad
    lotes: list[LoteEnElFormulario]
    campos: list[CampoEnElFormulario]
    se_pide: tuple[Decimal, ...]

    @property
    def clave_en_el_formulario(self) -> str:
        """La suya en el formulario (`_clave`): la de su IVA, su «Quitar», su total y su sección.
        No es la de su insumo del pedido (`InsumoDelPedido.clave`, la del origen del pedido de
        menor pk entre los de sus renglones), que cambia con lo por pedir."""
        return _clave(self.insumo)

    @property
    def quitado(self) -> bool:
        return bool(self.quitar.value())

    @property
    def dias_de_credito(self) -> int:
        """Los de la cotización de la que sale, una para todos sus renglones; cero, de contado."""
        return min(renglon.dias_de_credito for renglon in self.insumo.renglones)

    def _importes(self) -> list[Decimal]:
        return [
            importe_al_centavo(cantidad, renglon.precio)
            for renglon, cantidad in zip(self.insumo.renglones, self.se_pide, strict=True)
        ]

    @property
    def cantidad(self) -> Decimal:
        return sum(self.se_pide, CERO)

    @property
    def importe(self) -> Decimal:
        return sum(self._importes(), CERO)

    @property
    def importe_de_iva(self) -> Decimal:
        tasa = _tasa_escrita(self.iva)
        return sum((iva_al_centavo(importe, tasa) for importe in self._importes()), CERO)

    @property
    def con_iva_de_16(self) -> Decimal:
        """Su importe con IVA de 16 % por renglón, sea cual sea su IVA: lo que cuenta para el
        umbral (`compras.umbral.a_16`)."""
        return umbral.a_16(self._importes())


@dataclasses.dataclass(frozen=True)
class CreditoDelPedido:
    """El crédito con que quedaría el pedido, como se lee. `lo_pierde`: queda de contado por un
    insumo, aunque la cotización de otro sí da crédito."""

    texto: str
    lo_pierde: bool = False


class FormularioDePedido(doble_envio.ConToken):
    """Empresa, uso del CFDI, condiciones y, por cada insumo del pedido (los renglones propuestos
    que comparten insumo, unidad, precio e IVA: `compras.insumo_del_pedido`), su IVA, si se
    quita del pedido, su SKU (spec #86: abre con el recordado, `pedidos.propuesta`), su total y
    cuánto se pide en cada partida de control en un lote (spec #745; en la bolsa, de su
    artículo). Cada campo se nombra por su lugar, que no cambia con lo por pedir (spec #765):
    `iva-<clave>`, `quitar-<clave>`, `sku-<clave>` y `total-<clave>` por su insumo (`_clave`: en
    la propuesta, cada insumo o artículo es un solo insumo del pedido) y `cantidad-<lugar>` por
    el insumo, el lote y la partida (`_cantidad`; en la bolsa, el artículo). Lo escrito en una
    partida se reparte en orden entre sus renglones, sobre lo por pedir de cada uno al enviar; un
    renglón en cero o vacío no se pide; el IVA del insumo vale para todos sus renglones. Así, lo
    escrito en una pantalla abierta cae en su lugar aunque, entretanto, otro pedido haya tomado o
    devuelto alguno de sus renglones, y se juzga en su campo contra lo por pedir de hoy. Lo escrito
    para un lugar que ya no está en la propuesta detiene el pedido con un aviso que lo nombra
    (`_ya_no_por_pedir`), y un envío con los nombres de antes, por renglón, caduca (`_DE_ANTES`).
    Si el total difiere de la suma de sus campos, manda el total y se reparte sobre los renglones
    que van en el pedido (`_lo_que_se_pide`); el total llega vacío (sin JavaScript mandan las
    partidas; static/js/total-del-insumo.js lo llena) y puede pasar de lo por pedir del insumo: lo
    de más es el excedente del pedido (spec #78), que exige el motivo del insumo (`motivo-<clave>`);
    los campos de cada lugar no pasan de lo suyo. A quien ve costos (`ve_costos`) le lleva además
    `ajuste_de_iva`, el ajuste de IVA de todo el pedido (spec #681), en pesos con su signo y dos
    decimales a lo más; vacío, None (cero). Lleva además el token del registro común
    (`cuentas.doble_envio.ConToken`), nuevo cada vez que se abre: repetir el envío (doble clic,
    recarga) no crea otro pedido (`pedidos.crear`). Lo que cuenta lo escrito para el umbral de la
    obra (con IVA de 16 % y sin restar el ajuste, ADR 0036) lo da `valor_para_el_umbral`; el total
    que se muestra y se paga, `total_con_iva`."""

    empresa = forms.ModelChoiceField(queryset=None, empty_label="Elige la empresa")
    uso_del_cfdi = campo_del_uso_del_cfdi(help_text="Con el que el proveedor factura el pedido.")
    condiciones = forms.CharField(
        required=False,
        label="Condiciones (opcional)",
        help_text="Lugar y tiempo de entrega, forma de pago… Salen en el PDF.",
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    # Lo exige `pedidos.crear` solo si el pedido rebasa el umbral (`pedidos.SinMotivo`).
    motivo_de_autorizacion = forms.CharField(
        required=False,
        label="Por qué rebasa el umbral",
        help_text="Solo si el pedido rebasa el umbral de la obra, con IVA de 16 %, sin restar "
        "ajustes y junto con los pedidos a este proveedor de los últimos 7 días: dirección lo lee "
        "al autorizar.",
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(
        self, data=None, *args, propuesta: list[pedidos.Renglon], ve_costos: bool, **kwargs
    ):
        # Una pantalla abierta antes de que los campos se nombraran por su lugar manda lo escrito
        # con nombres que ya no se leen: caduca y regresa como recién abierta, con el aviso
        # (`full_clean`).
        self._caduco = data is not None and any(_DE_ANTES.fullmatch(nombre) for nombre in data)
        super().__init__(None if self._caduco else data, *args, **kwargs)
        ofrecer_empresas_con_su_uso(self)
        if ve_costos:
            # Solo existe para quien ve costos: sin el campo, lo que llegue en el envío se ignora
            # y el pedido se crea sin ajuste de IVA.
            self.fields["ajuste_de_iva"] = forms.DecimalField(
                required=False,
                max_digits=14,
                decimal_places=2,
                label="Ajuste de IVA",
                help_text="Con su signo: + suma, \N{MINUS SIGN} resta.",
                error_messages={
                    "invalid": "Escribe el ajuste de IVA en pesos, como 12.50 o -0.03.",
                    "max_decimal_places": "El ajuste de IVA lleva dos decimales a lo más.",
                },
            )
        self._insumos = insumos_del_pedido(propuesta)
        self._obra_id = propuesta[0].origen_del_pedido.obra_id if propuesta else None
        for insumo in self._insumos:
            clave = _clave(insumo)
            self.fields[f"iva-{clave}"] = forms.TypedChoiceField(
                coerce=int,
                choices=TasaDeIva.choices,
                initial=TasaDeIva.DIECISEIS,
                label=f"IVA de {insumo.descripcion}",
            )
            self.fields[f"quitar-{clave}"] = forms.BooleanField(
                required=False, label="Quitar del pedido"
            )
            # Lo exige `clean` solo si el total pasa de lo por pedir (el excedente del pedido).
            self.fields[_motivo_del_excedente(insumo)] = forms.CharField(
                required=False,
                label=f"Por qué se pide de más {insumo.descripcion}",
                widget=forms.Textarea(attrs={"rows": 2}),
            )
            # Con el SKU recordado ya escrito (`pedidos.propuesta`); sin espacios a los lados.
            self.fields[_sku(insumo)] = forms.CharField(
                required=False,
                max_length=TOPE_DEL_SKU,
                initial=insumo.sku,
                label=f"SKU de {insumo.descripcion}",
                error_messages={
                    "max_length": f"El SKU lleva a lo más {TOPE_DEL_SKU} caracteres.",
                },
                widget=forms.TextInput(attrs={"autocomplete": "off"}),
            )
            self.fields[_total(insumo)] = forms.DecimalField(
                required=False,
                min_value=0,
                max_digits=24,
                decimal_places=10,
                label=f"Total de {insumo.descripcion} ({insumo.unidad})",
                widget=forms.NumberInput(
                    attrs={"inputmode": "decimal", "step": "any", "data-cantidad": True}
                ),
            )
            turno = {_del_origen(r): i for i, r in enumerate(insumo.renglones)}
            for nombre, renglones, partida, lote in _de_cada_campo(insumo):
                unidad = insumo.unidad
                atributos = {
                    "inputmode": "decimal",
                    "step": "any",
                    # Para que static/js/total-del-insumo.js reparta el total como el servidor, y
                    # static/js/total-del-pedido.js redondee cada renglón: el turno de cada renglón
                    # en el orden del reparto del insumo y lo que tiene por pedir.
                    "data-reparto": json.dumps(
                        [[turno[_del_origen(r)], str(_sin_ceros(r.cantidad))] for r in renglones]
                    ),
                }
                if partida is not None:
                    # El renglón no dice su lote (lo dice su banda): el lector de pantalla lo
                    # oye en el nombre del campo.
                    atributos["aria-label"] = f"{partida.nombre} · {lote.nombre} ({unidad})"
                self.fields[nombre] = forms.DecimalField(
                    required=False,
                    min_value=0,
                    max_digits=24,
                    decimal_places=10,
                    initial=_sin_ceros(_suma(renglones)),
                    label=f"Cantidad ({unidad})",
                    widget=forms.NumberInput(attrs=atributos),
                )

    def insumos(self) -> list[InsumoEnElFormulario]:
        """Para la plantilla: cada insumo del pedido, en el orden de la lista, con sus lotes y sus
        partidas en el orden del árbol."""
        return [self._en_el_formulario(insumo) for insumo in self._insumos]

    def _en_el_formulario(self, insumo: InsumoDelPedido) -> InsumoEnElFormulario:
        total = _escrito(self[_total(insumo)], si_no=None)
        partes = _lo_que_se_pide(
            insumo.renglones,
            [
                (renglones, _escrito(self[nombre]))
                for nombre, renglones, _, _ in _de_cada_campo(insumo)
            ],
            total,
        )
        se_pide = tuple(cantidad for cantidad, _ in partes)
        del_renglon = dict(zip(map(_del_origen, insumo.renglones), se_pide, strict=True))

        def campo(nombre, renglones, partida=None) -> CampoEnElFormulario:
            return CampoEnElFormulario(
                renglones,
                self[nombre],
                _por_pedir(renglones[0], _suma(renglones)),
                partida,
                sum((del_renglon[_del_origen(r)] for r in renglones), CERO),
            )

        if insumo.lotes is None:  # un artículo de la bolsa
            lotes, campos = [], [campo(_cantidad(insumo), insumo.renglones)]
        else:
            lotes = [
                LoteEnElFormulario(
                    lote, [campo(_cantidad(insumo, lote, p), p.renglones, p) for p in lote.partidas]
                )
                for lote in insumo.lotes
            ]
            campos = [c for lote in lotes for c in lote.campos]
        clave = _clave(insumo)
        return InsumoEnElFormulario(
            insumo,
            self[f"iva-{clave}"],
            self[f"quitar-{clave}"],
            self[_total(insumo)],
            self[_motivo_del_excedente(insumo)],
            self[_sku(insumo)],
            _por_pedir(insumo.renglones[0], insumo.cantidad),
            lotes,
            campos,
            se_pide,
        )

    def total_con_iva(self) -> Decimal:
        """Lo que suma lo escrito en los insumos que no se quitan, con su IVA y el ajuste de IVA
        completo (al crearlo, nada ha vuelto a quedar por pedir): el que la pantalla pinta al abrir
        (static/js/total-del-pedido.js lo sigue en vivo). Un ajuste de IVA que la casilla no admite
        cuenta como cero."""
        insumos = sum((i.importe + i.importe_de_iva for i in self.insumos() if not i.quitado), CERO)
        return insumos + self._ajuste_de_iva_escrito()

    def valor_para_el_umbral(self) -> Decimal:
        """Lo que cuenta lo escrito para el umbral de la obra, como `compras.umbral.valor`: lo mayor
        entre los insumos que no se quitan con IVA de 16 % por renglón, sin el ajuste de IVA, y el
        total con IVA (`total_con_iva`). static/js/total-del-pedido.js lo sigue en vivo."""
        a_16 = sum((i.con_iva_de_16 for i in self.insumos() if not i.quitado), CERO)
        return max(a_16, self.total_con_iva())

    def credito(self) -> CreditoDelPedido:
        """El crédito con que quedaría el pedido con lo escrito, el que fija `pedidos.crear`: los
        menores días de los insumos que se piden (sin ninguno, de todos). Lo sigue en vivo, con
        las mismas palabras, static/js/pedido-por-insumo.js."""
        insumos = self.insumos()
        van = [i for i in insumos if not i.quitado and i.cantidad > 0] or insumos
        plazos = {i.dias_de_credito for i in van}
        dias = min(plazos, default=0)
        if len(plazos) < 2:
            return CreditoDelPedido(credito_en_palabras(dias))
        if dias:
            return CreditoDelPedido(
                f"{credito_en_palabras(dias)}, el menor plazo de sus cotizaciones"
            )
        sin_dias = [i.insumo.descripcion for i in van if not i.dias_de_credito]
        return CreditoDelPedido(
            f"Queda de contado: {en_lista(sin_dias)} no trae{'n' * (len(sin_dias) > 1)} días de "
            "crédito",
            lo_pierde=True,
        )

    def _ajuste_de_iva_escrito(self) -> Decimal:
        if "ajuste_de_iva" not in self.fields:
            return CERO
        campo = self["ajuste_de_iva"]
        try:
            valor = campo.field.clean(campo.value())
        except forms.ValidationError:
            return CERO
        return valor or CERO

    @property
    def campos_del_envio(self) -> int:
        """Lo que manda la pantalla tal como abre sin JavaScript (con él viaja casi lo mismo: todo
        abre con lo por pedir): cada campo del formulario menos las casillas «Quitar del pedido»,
        que sin marcar no viajan, más el campo del CSRF."""
        sin_quitar = sum(1 for nombre in self.fields if not nombre.startswith("quitar-"))
        return campos_por_envio.con_el_csrf(sin_quitar)

    @property
    def tope_de_campos(self) -> int | None:
        """El tope de campos por envío (`compras.campos_por_envio`); None, sin tope."""
        return campos_por_envio.tope()

    @property
    def demasiados_campos(self) -> bool:
        """¿Lo que manda la pantalla pasa del tope? Django lo rechazaría con un 400, con o sin
        JavaScript."""
        return campos_por_envio.pasa_del_tope(self.campos_del_envio)

    def full_clean(self):
        super().full_clean()
        if self._caduco:
            # Sin leer nada de lo que llegó: el formulario va sin datos, como recién abierto.
            self.cleaned_data = {}
            self.add_error(None, doble_envio.CADUCO)

    def clean(self):
        datos = super().clean()
        for insumo in self._insumos:
            if datos.get(f"quitar-{_clave(insumo)}"):
                continue
            # Cada campo, contra lo por pedir de sus renglones; el total no tiene tope, pero lo
            # que pasa de lo por pedir (el excedente del pedido) exige su motivo.
            for campo, renglones, _, _ in _de_cada_campo(insumo):
                escrito, maximo = datos.get(campo), _suma(renglones)
                if escrito is not None and escrito > maximo:
                    self.add_error(campo, _rebasa(_por_pedir(renglones[0], maximo)))
            if (
                self._con_excedente(insumo, datos)
                and not datos.get(_motivo_del_excedente(insumo), "").strip()
            ):
                self.add_error(_motivo_del_excedente(insumo), SIN_MOTIVO_DEL_EXCEDENTE)
        for aviso in self._ya_no_por_pedir(datos):
            self.add_error(None, aviso)
        # Con una cantidad que no se entiende, o de más, su error basta.
        if not self._a_pedir(datos) and not any(
            c.startswith(("cantidad-", "total-")) for c in self.errors
        ):
            raise forms.ValidationError("Incluye al menos un renglón.")
        return datos

    def _ya_no_por_pedir(self, datos) -> list[str]:
        """Los avisos de lo escrito para un lugar que ya no está en la propuesta: una cantidad
        mayor que cero en un `cantidad-<lugar>` que ya no es un campo, de un insumo que no se
        quita (en la pantalla de hoy o, si ya no está en ella, en la que se envió). Pasa si, con la
        pantalla abierta, otro pedido tomó todo lo del lugar, dejó de pedirse a este proveedor o
        una versión nueva retiró su partida. El lugar se lee de la base, porque ya no está en la
        propuesta (`_cambio`). Un artículo de la bolsa conserva el rechazo de lo que aparta lo por
        pedir (`compras.comprometido`). Lo escrito en un lugar que sigue en la propuesta se juzga
        en su campo, contra lo por pedir de hoy (`clean`)."""
        sin_campo = [nombre for nombre in self.data if nombre not in self.fields]
        quitados = {_clave(i) for i in self._insumos if datos.get(f"quitar-{_clave(i)}")}
        quitados |= {
            nombre.removeprefix("quitar-")
            for nombre in sin_campo
            if nombre.startswith("quitar-") and self._marcada(nombre)
        }
        lugares = [
            lugar
            for nombre in sin_campo
            if (lugar := _Lugar.del_campo(nombre))
            and _mayor_que_cero(self.data.get(nombre))
            and lugar.clave not in quitados
        ]
        if not lugares:
            return []
        articulos = ArticuloDeLaBolsa.objects.filter(obra_id=self._obra_id).in_bulk(
            [lugar.articulo for lugar in lugares if lugar.articulo is not None]
        )
        renglones = _en_los_lugares(
            [lugar for lugar in lugares if lugar.articulo is None], self._obra_id
        )
        en_el_arbol = lugar_en_el_arbol(renglones.values())
        avisos = []
        for lugar in lugares:
            if lugar.articulo in articulos:
                articulo = articulos[lugar.articulo]
                avisos.append(f"{articulo} ya no está por pedir a este proveedor.")
            elif (renglon := renglones.get(lugar)) is not None:
                avisos.append(_cambio(renglon, lugar, en_el_arbol[renglon.pk].nombre_del_lote))
        return avisos

    def _marcada(self, nombre: str) -> bool:
        """¿La casilla `nombre` llegó marcada?"""
        return forms.CheckboxInput().value_from_datadict(self.data, self.files, nombre)

    def a_pedir(self) -> list[pedidos.Renglon]:
        """Los renglones con cantidad de los insumos que no se quitan, cada uno con el IVA de su
        insumo (tras `is_valid`)."""
        return self._a_pedir(self.cleaned_data)

    def _a_pedir(self, datos) -> list[pedidos.Renglon]:
        a_pedir = []
        for insumo in self._insumos:
            clave = _clave(insumo)
            if datos.get(f"quitar-{clave}") or f"iva-{clave}" not in datos:
                continue
            # Una vez por insumo: cada reparto recorre todos sus renglones.
            partes = self._partes(insumo, datos)
            motivo = (
                datos.get(_motivo_del_excedente(insumo), "").strip()
                if _lleva_excedente(partes)
                else ""
            )
            a_pedir += [
                dataclasses.replace(
                    renglon,
                    cantidad=cantidad,
                    tasa_de_iva=datos[f"iva-{clave}"],
                    excedente=excedente,
                    motivo_del_excedente=motivo,
                    sku=datos.get(_sku(insumo), ""),
                )
                for renglon, (cantidad, excedente) in zip(insumo.renglones, partes, strict=True)
                if cantidad > 0
            ]
        return a_pedir

    def _partes(self, insumo: InsumoDelPedido, datos) -> list[tuple[Decimal, Decimal]]:
        """De cada renglón del insumo, en el orden del reparto: (lo que se pide, su excedente)."""
        return _lo_que_se_pide(
            insumo.renglones,
            [
                (renglones, datos.get(nombre) or CERO)
                for nombre, renglones, _, _ in _de_cada_campo(insumo)
            ],
            datos.get(_total(insumo)),
        )

    def _con_excedente(self, insumo: InsumoDelPedido, datos) -> bool:
        """¿Lo que se pide del insumo pasa de lo por pedir de sus renglones?"""
        return _lleva_excedente(self._partes(insumo, datos))


def _lleva_excedente(partes: list[tuple[Decimal, Decimal]]) -> bool:
    """¿Alguna de las partes de un insumo (`FormularioDePedido._partes`) lleva excedente?"""
    return any(excedente > 0 for _, excedente in partes)


def _mayor_que_cero(texto) -> bool:
    try:
        return Decimal(str(texto).strip()) > 0
    except ArithmeticError:
        return False


def _en_los_lugares(lugares: list[_Lugar], obra_id) -> dict[_Lugar, RenglonDeRequisicion]:
    """De cada lugar de un insumo de Opus (el del nombre de un campo), un renglón de requisición
    de la obra en él (`_Lugar.del_renglon`), el más antiguo, para nombrarlo. Sin el lugar del que
    la obra no tiene ninguno: el nombre no es de ella. En una sola consulta para todos, y cada
    renglón se busca entre los lugares, sin compararlo con cada uno."""
    if not lugares:
        return {}
    en_sus_lotes = Q(lote_id__in={lugar.lote for lugar in lugares if lugar.lote is not None})
    sin_lote = Q(
        lote__isnull=True,
        partida__presupuesto_id__in={
            lugar.presupuesto for lugar in lugares if lugar.presupuesto is not None
        },
    )
    candidatos = (
        RenglonDeRequisicion.objects.filter(
            en_sus_lotes | sin_lote,
            requisicion__obra_id=obra_id,
            insumo_id__in={lugar.insumo for lugar in lugares},
        )
        .select_related("insumo", *vigente.para_nombrar(partida="partida", lote="lote"))
        .order_by("pk")
    )
    buscados = set(lugares)
    hallados = {}
    for renglon in candidatos:
        for lugar in _Lugar.del_renglon(renglon):
            if lugar in buscados:
                hallados.setdefault(lugar, renglon)
    return hallados


def _cambio(renglon: RenglonDeRequisicion, lugar: _Lugar, nombre_del_lote: str) -> str:
    """El aviso del lugar que ya no está en la propuesta: su insumo con su clave, su partida y su
    lote (`nombre_del_lote`, como en `compras.por_insumo`: «Fuera de los lotes» o el nombre del
    presupuesto si va sin lote). La partida, como se nombraba al abrir la pantalla: sin «· retirada»
    si entonces estaba vigente, aunque una versión nueva la haya retirado."""
    agrupador, propio = renglon.partida.partes_del_nombre
    if lugar.retirada:
        propio = f"{propio}{RETIRADA}"
    return (
        f"Lo por pedir de “{renglon.insumo}” en {con_su_agrupador(agrupador, propio)} · "
        f"{nombre_del_lote} cambió mientras armabas el pedido. Revísalo y vuelve a enviar."
    )


def _rebasa(maximo: topes.EnUnidad) -> str:
    """«Rebasa lo por pedir: 5 bulto.», con su equivalente en la unidad de Opus si lo tiene."""
    equivale = f" {maximo.opus}" if maximo.opus else ""
    return f"Rebasa lo por pedir: {cifra(maximo.cifra)} {maximo.nombre}{equivale}."


def _de_cada_campo(
    insumo: InsumoDelPedido,
) -> list[tuple[str, tuple, PartidaDelPedido | None, LoteDelPedido | None]]:
    """El nombre (`_cantidad`) y los renglones de cada campo de cantidad del insumo del pedido,
    con su partida y su lote: uno por partida de control en un lote, lote por lote y partida por
    partida en el orden del árbol; en la bolsa, el de su artículo, sin partida ni lote."""
    if insumo.lotes is None:
        return [(_cantidad(insumo), insumo.renglones, None, None)]
    return [
        (_cantidad(insumo, lote, partida), partida.renglones, partida, lote)
        for lote in insumo.lotes
        for partida in lote.partidas
    ]


def _lo_que_se_pide(
    renglones: tuple, escritos: list[tuple[tuple, Decimal]], total: Decimal | None
) -> list[tuple[Decimal, Decimal]]:
    """Cuánto se pide de cada renglón de un insumo del pedido y cuánto de eso es su parte del
    excedente del pedido, en el orden de `renglones` (el del reparto). `escritos`: los renglones
    de cada campo con lo escrito en él, que se reparte en orden entre ellos sobre lo por pedir de
    cada uno (`compras.reparto`: primero la requisición más antigua); los campos no pasan de lo
    suyo (`clean`), así que no llevan excedente. Si el total (`None`: vacío) difiere de lo que
    suman los campos, manda el total, repartido sobre los renglones que van en el pedido según
    los campos (los de cada campo que lleva cantidad, también el renglón al que de lo escrito en
    su campo no le toca nada; si ningún campo lleva, todos): en orden si no los completa y, si los
    completa, con lo que pasa de ahí dividido entre ellos en proporción a lo por pedir de cada uno
    (`reparto.con_excedente`, spec #78). Un renglón que los campos dejan fuera no recibe nada. Así
    se decide igual con JavaScript o sin él (static/js/lo-que-se-pide.js hace la misma cuenta)."""
    toca = {
        _del_origen(renglon): parte
        for suyos, escrito in escritos
        for renglon, parte in _en_orden(escrito, suyos)
    }
    if total is None or total == sum((escrito for _, escrito in escritos), CERO):
        return [(toca[_del_origen(renglon)], CERO) for renglon in renglones]
    van = {_del_origen(r) for suyos, escrito in escritos if escrito > 0 for r in suyos}
    en_el_pedido = [r for r in renglones if _del_origen(r) in van] or list(renglones)
    partes = {
        _del_origen(renglon): (parte, excedente)
        for renglon, parte, excedente in reparto.con_excedente(
            total, [(renglon, renglon.cantidad) for renglon in en_el_pedido]
        )
    }
    return [partes.get(_del_origen(renglon), (CERO, CERO)) for renglon in renglones]


def _en_orden(cantidad: Decimal, renglones) -> list[tuple[pedidos.Renglon, Decimal]]:
    """`cantidad` repartida en orden entre `renglones` sobre lo por pedir de cada uno."""
    return reparto.en_orden(cantidad, [(renglon, renglon.cantidad) for renglon in renglones])


def _suma(renglones) -> Decimal:
    """Lo por pedir de `renglones`, que comparten unidad (la de su insumo del pedido)."""
    return sum((renglon.cantidad for renglon in renglones), CERO)


def _del_origen(renglon: pedidos.Renglon) -> str:
    return renglon.origen_del_pedido.clave


def _clave(insumo: InsumoDelPedido) -> str:
    """La del insumo del pedido en el formulario: «i<pk>» de su insumo de Opus o «b<pk>» de su
    artículo de la bolsa. No se repite, porque en la propuesta cada insumo o artículo es un solo
    insumo del pedido (`pedidos.propuesta`: un precio y una unidad por insumo), y no cambia con lo
    por pedir, como `InsumoDelPedido.clave` (la del origen del pedido de menor pk entre los de
    sus renglones)."""
    if insumo.es_de_la_bolsa:
        return f"b{insumo.articulo.pk}"
    return f"i{insumo.insumo.pk}"


def _cantidad(
    insumo: InsumoDelPedido,
    lote: LoteDelPedido | None = None,
    partida: PartidaDelPedido | None = None,
) -> str:
    """El nombre del campo de cantidad de un lugar (`_Lugar.campo`): el de la partida del insumo
    en el lote; en la bolsa, el de su artículo."""
    return _Lugar.de(insumo, lote, partida).campo


def _total(insumo: InsumoDelPedido) -> str:
    return f"total-{_clave(insumo)}"


def _sku(insumo: InsumoDelPedido) -> str:
    """El campo del SKU del insumo (spec #86)."""
    return f"sku-{_clave(insumo)}"


def _motivo_del_excedente(insumo: InsumoDelPedido) -> str:
    """El campo del motivo del excedente del insumo (spec #78)."""
    return f"motivo-{_clave(insumo)}"


def _escrito(campo: forms.BoundField, si_no: Decimal | None = CERO) -> Decimal | None:
    """Lo escrito en el campo de cantidad (o, sin enviar, lo propuesto); lo que el campo no admite
    (lo que no es un número finito, un negativo, más cifras de las que se guardan) cuenta como cero.
    Con `si_no=None`, eso y lo vacío es `None` y el cero cuenta tal cual (el total del insumo)."""
    try:
        valor = campo.field.clean(campo.value())
    except forms.ValidationError:
        return si_no
    return si_no if valor is None else valor


def _tasa_escrita(campo: forms.BoundField) -> int:
    try:
        return int(campo.value())
    except (TypeError, ValueError):
        return 0


def _por_pedir(renglon: pedidos.Renglon, cifra_por_pedir: Decimal) -> topes.EnUnidad:
    """Lo por pedir del renglón (`cifra_por_pedir`: el suyo, o la suma de los de su insumo del
    pedido, que comparten unidad) en su unidad (la de la cotización), con su equivalente en la de
    Opus si es una unidad de compra.

    Excepción declarada a la regla del tope (`almacen.unidades`: el máx se convierte hacia abajo con
    `tope_desde_opus`): aquí el máx es lo por pedir de la propuesta tal cual, ya convertido como
    `OrigenDelPedido.por_pedir_en` (HALF_UP y sin el resto de convertir), no hacia abajo. Así el máx
    es la misma cifra que propone el renglón. No se rechaza aunque, de regreso a la unidad del
    renglón de requisición, pase un residuo de lo que falta: `comprometido` compara lo pedido con lo
    que falta en la unidad del pedido, convertido igual, y lo que sobra de redondear es residuo que
    cubre lo que falta (el renglón queda pedido). Hacia abajo, en cambio, dejaría por pedir un
    resto."""
    de_compra = None  # en la de Opus, o de la bolsa
    if renglon.unidad_de_compra is not None:
        de_compra = Unidad(renglon.unidad, renglon.factor_a_opus)
    return topes.en_su_unidad(
        renglon.unidad,
        _sin_ceros(cifra_por_pedir),
        de_compra=de_compra,
        de_opus=renglon.origen_del_pedido.unidad_de_opus,
    )


def _sin_ceros(valor: Decimal) -> Decimal:
    """10.0000000000 → 10 (y no 1E+1), 2.5000 → 2.5."""
    valor = valor.normalize()
    return valor.quantize(Decimal(1)) if valor == valor.to_integral() else valor

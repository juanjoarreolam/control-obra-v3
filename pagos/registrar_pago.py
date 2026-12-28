"""Lo que una empresa le debe a un proveedor, para registrar un pago (spec #172): la pantalla
«Registrar pago» de General › Pagos.

    de(usuario, empresa, proveedor, marcados=()) -> LoQueSeDebe
    clave(documento) -> str                            # cómo lo nombra la dirección
    direccion(empresa, proveedor, *documentos) -> url  # la pantalla con esos documentos marcados
    documentos(claves) -> {clave: Comprobante | Pedido}  # los que nombran, al enviar
    bien_escrita(texto) -> bool                        # ¿es una clave?

Un documento es una factura (`Comprobante`) o un pedido, que aquí es su **lo por facturar** (como
en `pagos.fechas`). Entran los pedidos de `empresa` a `proveedor` que admiten pagos (con folio,
emitidos o cerrados: `compras.pagos.admite_pagos`) en las obras donde `usuario` registra pagos
(`acceso.REGISTRA`), y de cada uno lo que dice la lectura de lo por pagar (`compras.por_pagar`,
ADR 0029): cada factura ligada que cuenta con saldo, y lo por facturar, si queda algo. Las facturas
van por su pedido (por folio) y, dentro, en el orden en que se les aplica lo pagado; después, los
pedidos con algo por facturar, por folio. Lo que no se paga no sale: una factura por ligar, «no
es de pedido», cancelada, sustituida, que el SAT no encuentra o en otra moneda (no cuenta), un
pedido cancelado o por autorizar, y un documento sin saldo.

**La dirección** nombra a los documentos marcados por su clave (`?documento=factura-<pk>`,
`?documento=por-facturar-<pk del pedido>`, una vez por documento): así se llega con ellos desde
otras pantallas. Una clave que no nombra un documento de la lista se ignora.

**Los montos** (el saldo, lo que espera, el tope del pedido y el monto que se propone) son solo de
quien ve costos en la obra del documento: a quien no, son None y no se le propone nada. A cada
marcado se le propone lo que se puede pagar ya de él (`compras.pagos.monto_propuesto`), sin que los
marcados de un pedido pasen entre todos de lo que se puede pagar ya de ese pedido; a los demás,
nada.

**Lo que espera autorización** (lo facturado de más, `compras.facturado_de_mas`) no se paga: un
pago cumple el tope de cada documento y el de su pedido (ADR 0029). La lista los dice sin quitar
nada de lo que se debe:

- el documento del que hoy no se puede pagar nada (`se_paga` falso) sale con su saldo, sin casilla
  ni monto, porque espera él (`espera_autorizacion`) o porque lo detiene su pedido
  (`lo_detiene_su_pedido`: lo de más está en otra de sus facturas). Aunque la dirección lo nombre,
  no llega marcado;
- el que se puede pagar en parte propone esa parte y dice por qué no todo.

El folio de su pedido liga a donde se autoriza (el pedido), a quien abre los pedidos de la obra. A
quien no ve costos se le dice lo mismo, sin cifras.

**Lo ya pagado que no cuenta** (`pagos_sin_pedido`): el pago de una factura que se desligó de uno
de esos pedidos y sigue sin ninguno se va con ella (ADR 0029), y lo que pagó vuelve a salir por
pagar en el pedido. La pantalla lo avisa, para no pagarlo otra vez; el monto, solo a quien ve costos
en la obra del pedido. No cambia lo que se debe ni lo que se propone.

Un número fijo de consultas, sean cuantos sean los pedidos: los pedidos, su lectura
(`por_pagar.de_varios`), los pagos sin pedido y las obras donde el usuario ve costos y donde abre
los pedidos.
"""

import datetime
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import urlencode

from django.urls import reverse
from django.utils import timezone

from compras import acceso as de_compras
from compras import por_pagar
from compras.models import (
    PEDIDOS_VIGENTES,
    Comprobante,
    Empresa,
    Pedido,
    Proveedor,
    RenglonDeTransferencia,
)
from compras.pagos import monto_propuesto, sin_pedido
from cuentas.enviados import entero
from cuentas.pesos import CENTAVO
from obras.models import Obra
from pagos import acceso, fechas

CERO = Decimal(0)
FACTURA = "factura"
POR_FACTURAR = "por-facturar"


def documentos(claves: Iterable[str]) -> dict[str, Comprobante | Pedido]:
    """Los documentos que nombran `claves`, por su clave: cada factura y cada pedido que sigue en
    la app, sea de quien sea y se pague o no (eso lo decide el registro del pago,
    `compras.pagos.registrar_transferencia`). Una clave mal escrita, o de un documento que ya no
    está, no trae nada. Dos consultas."""
    leidas = [leida for c in claves if (leida := _leida(c)) is not None]
    de = {tipo: [pk for t, pk in leidas if t == tipo] for tipo in (FACTURA, POR_FACTURAR)}
    hallados: list[Comprobante | Pedido] = [
        *Comprobante.objects.filter(pk__in=de[FACTURA]),
        *Pedido.objects.filter(pk__in=de[POR_FACTURAR]).select_related("empresa"),
    ]
    return {clave(d): d for d in hallados}


def bien_escrita(texto: str) -> bool:
    """¿Es `texto` una clave de documento (`factura-<pk>`, `por-facturar-<pk>`)?"""
    return _leida(texto) is not None


def _leida(texto) -> tuple[str, int] | None:
    """El tipo y el pk de la clave `texto`; None si no es una."""
    if not isinstance(texto, str):
        return None
    for tipo in (POR_FACTURAR, FACTURA):
        inicio = f"{tipo}-"
        if texto.startswith(inicio) and (pk := entero(texto.removeprefix(inicio))) is not None:
            return tipo, pk
    return None


def clave(documento: Comprobante | Pedido) -> str:
    """Cómo nombra la dirección (y el formulario) a `documento`: una factura, o un pedido por su
    lo por facturar."""
    if isinstance(documento, Pedido):
        return f"{POR_FACTURAR}-{documento.pk}"
    return f"{FACTURA}-{documento.pk}"


def direccion(empresa: Empresa, proveedor: Proveedor, *documentos: Comprobante | Pedido) -> str:
    """La pantalla de `empresa` y `proveedor` con `documentos` marcados."""
    url = reverse("pagos:registrar_pago", args=[empresa.pk, proveedor.pk])
    if documentos:
        url += "?" + urlencode([("documento", clave(d)) for d in documentos])
    return url


@dataclass(frozen=True)
class Documento:
    """Lo que se debe de una factura del pedido o, sin factura, de lo que le queda por facturar."""

    pedido: Pedido
    factura: Comprobante | None  # None: lo por facturar
    saldo: Decimal | None  # con IVA; None a quien no ve costos en la obra
    marcado: bool
    # Lo que se le propone al marcarlo: lo que se puede pagar ya de él, él solo; y el monto con que
    # llega, si llega marcado. Los dos, None a quien no ve costos.
    por_proponer: Decimal | None
    propuesto: Decimal | None
    se_paga: bool  # ¿se puede pagar hoy algo de él?
    espera_autorizacion: bool  # ¿parte o todo él?
    espera: Decimal | None  # cuánto; None si nada espera y a quien no ve costos
    # Lo detiene o lo limita lo facturado de más de otra factura de su pedido.
    lo_detiene_su_pedido: bool
    # Lo que se le puede pagar hoy a su pedido entre todos sus documentos, si algo espera; None si
    # nada espera (su pedido no quita nada) y a quien no ve costos.
    pagable_del_pedido: Decimal | None
    # La página de su pedido, donde se autoriza, si algo lo detiene y el usuario la abre.
    se_autoriza_en: str | None

    @property
    def clave(self) -> str:
        return clave(self.factura or self.pedido)

    @property
    def obra(self) -> Obra:
        return self.pedido.obra

    @property
    def folio(self) -> str:
        """El de la factura; en lo por facturar, el del pedido."""
        return self.factura.folio_mostrado if self.factura else self.pedido.folio

    @property
    def fecha(self) -> datetime.date | None:
        """El día de la factura, en la hora de la app; ninguno en lo por facturar."""
        return timezone.localdate(self.factura.fecha_emision) if self.factura else None

    @property
    def vence(self) -> datetime.date | None:
        """Su fecha de vencimiento vigente (`pagos.fechas`); ninguna en lo por facturar."""
        return fechas.vence(self.factura) if self.factura else None


@dataclass(frozen=True)
class PagoSinPedido:
    """Un pago que nombra una factura que se desligó de `pedido` y sigue sin ninguno."""

    pedido: Pedido
    pago: RenglonDeTransferencia
    monto: Decimal | None  # None a quien no ve costos en la obra del pedido


@dataclass(frozen=True)
class LoQueSeDebe:
    empresa: Empresa
    proveedor: Proveedor
    facturas: list[Documento]
    por_facturar: list[Documento]
    pagos_sin_pedido: list[PagoSinPedido]

    @property
    def documentos(self) -> list[Documento]:
        return self.facturas + self.por_facturar

    @property
    def con_montos(self) -> bool:
        """¿Ve quien la abrió el saldo de alguno?"""
        return any(d.saldo is not None for d in self.documentos)

    @property
    def se_paga_algo(self) -> bool:
        """¿Hay algún documento que se pueda pagar hoy?"""
        return any(d.se_paga for d in self.documentos)


def de(
    usuario, empresa: Empresa, proveedor: Proveedor, marcados: Iterable[str] = ()
) -> LoQueSeDebe:
    marcados = set(marcados)
    pedidos = (
        Pedido.objects.filter(
            empresa=empresa,
            proveedor=proveedor,
            obra__in=acceso.REGISTRA.obras(usuario),
            numero__isnull=False,
            estado__in=PEDIDOS_VIGENTES,
        )
        .select_related("obra", "empresa", "proveedor")
        .order_by("numero")
    )
    lecturas = por_pagar.de_varios(pedidos)
    ve_costos = set(de_compras.VEN_COSTOS.obras(usuario).values_list("pk", flat=True))
    abre_pedidos = set(de_compras.PEDIDOS.obras_donde_abre(usuario).values_list("pk", flat=True))
    facturas, por_facturar = [], []
    for pedido in pedidos:
        for documento in _del_pedido(
            lecturas[pedido.pk],
            marcados,
            ve_costos=pedido.obra_id in ve_costos,
            abre_el_pedido=pedido.obra_id in abre_pedidos,
        ):
            (facturas if documento.factura is not None else por_facturar).append(documento)
    por_pk = {pedido.pk: pedido for pedido in pedidos}
    sin_contar = [
        PagoSinPedido(pedido, pago, monto=pago.monto if pedido.obra_id in ve_costos else None)
        for pago in sin_pedido(pedidos)
        for pedido in [por_pk[pago.factura.ultimo_pedido_id]]
    ]
    return LoQueSeDebe(empresa, proveedor, facturas, por_facturar, sin_contar)


def _del_pedido(
    lectura: por_pagar.PorPagar, marcados: set[str], *, ve_costos: bool, abre_el_pedido: bool
) -> list[Documento]:
    """Los documentos con saldo de un pedido, de su lectura de lo por pagar, con los de
    `marcados` (claves) marcados si se les puede proponer algo entre todos."""
    pedido = lectura.pedido
    con_saldo = [d for d in lectura.documentos if d.saldo > 0]
    elegidos = [d for d in con_saldo if clave(d.factura or pedido) in marcados]
    propuestas = dict(lectura.propuestas(elegidos))
    documentos = []
    for d in con_saldo:
        if d.factura is not None:
            d.factura.pedido = pedido  # para su vencimiento, sin volver a leerlo
        pagable, propuesta = lectura.pagable_de(d), propuestas.get(d, CERO)
        lo_detiene_su_pedido = lectura.lo_detiene_el_pedido(d)
        documentos.append(
            Documento(
                pedido,
                d.factura,
                saldo=d.saldo if ve_costos else None,
                marcado=propuesta > 0,
                por_proponer=monto_propuesto(pagable, ve_costos=ve_costos),
                propuesto=monto_propuesto(propuesta, ve_costos=ve_costos),
                se_paga=pagable > 0,
                espera_autorizacion=d.espera > 0,
                espera=d.espera if ve_costos and d.espera else None,
                lo_detiene_su_pedido=lo_detiene_su_pedido,
                pagable_del_pedido=max(lectura.pagable, CERO).quantize(CENTAVO)
                if ve_costos and lectura.en_espera
                else None,
                se_autoriza_en=reverse("compras:pedido", args=[pedido.pk])
                if abre_el_pedido and (d.espera or lo_detiene_su_pedido)
                else None,
            )
        )
    return documentos

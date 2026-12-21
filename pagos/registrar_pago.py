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
es de pedido», cancelada, sustituida o en otra moneda (no cuenta), un pedido cancelado o por
autorizar, y un documento sin saldo.

**La dirección** nombra a los documentos marcados por su clave (`?documento=factura-<pk>`,
`?documento=por-facturar-<pk del pedido>`, una vez por documento): así se llega con ellos desde
otras pantallas. Una clave que no nombra un documento de la lista se ignora.

**Los montos** (el saldo y el monto que se propone) son solo de quien ve costos en la obra del
documento: a quien no, su saldo es None y no se le propone nada. A cada marcado se le propone su
saldo (`compras.pagos.monto_propuesto`); a los demás, nada.

Un número fijo de consultas, sean cuantos sean los pedidos: los pedidos, su lectura
(`por_pagar.de_varios`) y las obras donde el usuario ve costos.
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
from compras.models import PEDIDOS_VIGENTES, Comprobante, Empresa, Pedido, Proveedor
from compras.pagos import monto_propuesto
from cuentas.enviados import entero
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
        resto = texto[len(tipo) + 1 :] if texto.startswith(f"{tipo}-") else ""
        if resto.isascii() and resto.isdigit() and (pk := entero(resto)) is not None:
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

    @property
    def clave(self) -> str:
        return clave(self.factura or self.pedido)

    @property
    def obra(self) -> Obra:
        return self.pedido.obra

    @property
    def por_proponer(self) -> Decimal | None:
        """Lo que se le propone al marcarlo: su saldo, a centavos; nada a quien no ve costos."""
        return None if self.saldo is None else monto_propuesto(self.saldo, ve_costos=True)

    @property
    def propuesto(self) -> Decimal | None:
        """El monto con que llega: lo que se le propone, si llega marcado."""
        return self.por_proponer if self.marcado else None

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
class LoQueSeDebe:
    empresa: Empresa
    proveedor: Proveedor
    facturas: list[Documento]
    por_facturar: list[Documento]

    @property
    def documentos(self) -> list[Documento]:
        return self.facturas + self.por_facturar

    @property
    def marcados(self) -> list[Documento]:
        return [d for d in self.documentos if d.marcado]

    @property
    def suma(self) -> Decimal:
        """La suma de lo que se propone de los marcados."""
        return sum((d.propuesto or CERO for d in self.marcados), CERO)

    @property
    def con_montos(self) -> bool:
        """¿Ve quien la abrió el saldo de alguno?"""
        return any(d.saldo is not None for d in self.documentos)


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
    facturas, por_facturar = [], []
    for pedido in pedidos:
        ve = pedido.obra_id in ve_costos
        for d in lecturas[pedido.pk].documentos:
            if d.saldo <= 0:
                continue
            if d.factura is not None:
                d.factura.pedido = pedido  # para su vencimiento, sin volver a leerlo
            documento = Documento(
                pedido,
                d.factura,
                d.saldo if ve else None,
                clave(d.factura or pedido) in marcados,
            )
            (facturas if d.factura is not None else por_facturar).append(documento)
    return LoQueSeDebe(empresa, proveedor, facturas, por_facturar)

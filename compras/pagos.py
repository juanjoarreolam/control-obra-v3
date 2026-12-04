"""Pagos de pedidos: contabilidad registra lo que pagó, en parcialidades y aun antes de recibir.

    registrar(quien, pedido, *, fecha, monto, referencia, folio_de_factura="") -> Pago
    de(pedido) -> [Pago]
    pagado(pedido) -> Decimal
    pagado_de_varios(pedidos) -> {pedido_pk: Decimal}   # los que tienen pagos, en una consulta
    pagado_en_la_obra(obra, al) -> Decimal   # de todos sus pedidos, con fecha hasta `al`
    saldo_por_pagar(pedido) -> Decimal   # pedido.total - pagado; negativo: a favor
    admite_pagos(pedido) -> bool         # emitido (con folio) y vigente
    cuenta(obra) -> [Cuenta]             # por pedido emitido: total, pagado y saldo
    validar(fecha, monto, referencia)    # lo que todo pago lleva (también los de contratos)
    rebasa_el_saldo(que, saldo, *, ve_costos, femenino=False) -> str  # el rechazo del pago que
                                         # pasa del saldo (también el de contratos)
    OTRAS_CUENTAS["…"] = fuente          # fuente(obra) -> [OtraCuenta]: lo que otras apps
                                         # pagan en la obra (los contratos con contratistas)

El saldo por pagar no se guarda: sale de `pedido.total` (con IVA, de lo que sigue pedido), así
que baja solo cuando algo del pedido vuelve a quedar por pedir (`comprometido.regresar`:
cierre con faltante, devolución a proveedor). Un pedido cancelado regresa todo: su total es
cero, ya no se debe y lo pagado queda a favor. Sin validación de CFDI.

`config.pendientes` no lo lee de aquí: para «Lo por pagar» lo recalcula en la base
(`_con_saldo`), con una copia de la regla del total y de qué pedido admite pagos. Son dos
fórmulas: las pruebas de «Lo por pagar» de `config/tests/test_pendientes.py` que llaman a
`saldo_por_pagar` (el redondeo y el ajuste de IVA) comparan las dos, y quien cambie el total o
`admite_pagos` cambia también la copia.

La pantalla de pagos de la obra muestra también lo que otras apps pagan ahí: `compras` no las
conoce, así que cada una registra su fuente en `OTRAS_CUENTAS` al arrancar (`subcontratos`, sus
contratos con contratistas).
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from compras import pedidos
from compras.models import PEDIDOS_VIGENTES, Pago, Pedido
from cuentas.acciones import Accion
from cuentas.permisos import puede
from cuentas.pesos import pesos

CERO = Decimal(0)
CENTAVO = Decimal("0.01")


class PagoRechazado(Exception):
    """El pago no se puede registrar; el mensaje es para quien lo intentó."""


@dataclass(frozen=True)
class Cuenta:
    pedido: Pedido
    total: Decimal
    pagado: Decimal

    @property
    def saldo(self) -> Decimal:
        """Por pagar; negativo si se pagó más de lo que quedó pedido (a favor)."""
        return self.total - self.pagado


@dataclass(frozen=True)
class OtraCuenta:
    """Lo que otra app paga en la obra (un contrato con contratista): su total con IVA, lo
    pagado y su saldo por pagar (lo que de cada uno de sus documentos falta por pagar)."""

    folio: str
    url: str  # sus pagos
    de_quien: str
    que: str
    total: Decimal
    pagado: Decimal
    por_pagar: Decimal


# Por título de la sección: `fuente(obra) -> [OtraCuenta]`. `subcontratos` registra aquí, como
# «Contratos con contratistas» (#228), sus contratos autorizados.
OTRAS_CUENTAS: dict[str, Callable[[object], list[OtraCuenta]]] = {}


def otras_cuentas(obra) -> list[tuple[str, list[OtraCuenta]]]:
    return [(titulo, fuente(obra)) for titulo, fuente in OTRAS_CUENTAS.items()]


def rebasa_el_saldo(que: str, saldo: Decimal, *, ve_costos: bool, femenino: bool = False) -> str:
    """El rechazo de un pago que pasa del saldo por pagar de `que`, nombrado sin artículo
    («pedido CA-1», «anticipo del C-1»; con `femenino`, «Estimación 2 del C-1»). Lo usan también
    los pagos de subcontratos.

    Con saldo a favor (negativo) lo dice con palabras y sin signo, como la cuenta de al lado
    («Saldo a favor $226.20»): «El pedido CA-1 ya no tiene saldo por pagar: tiene $226.20 a
    favor.». Con saldo cero o positivo: «El pago rebasa el saldo por pagar del pedido CA-1:
    $78.60.». El saldo es un monto: solo lo lee quien ve costos."""
    el, del_ = ("La", "de la") if femenino else ("El", "del")
    if saldo < 0:
        cuanto = f": tiene {pesos(-saldo)} a favor" if ve_costos else ""
        return f"{el} {que} ya no tiene saldo por pagar{cuanto}."
    cuanto = f": {pesos(saldo)}" if ve_costos else ""
    return f"El pago rebasa el saldo por pagar {del_} {que}{cuanto}."


@transaction.atomic
def registrar(
    quien,
    pedido: Pedido,
    *,
    fecha,
    monto: Decimal,
    referencia: str,
    folio_de_factura: str = "",
) -> Pago:
    """Contabilidad (o quien tenga `REGISTRAR_PAGOS` en la obra) registra un pago (con IVA) del
    pedido, sin pasarse de su saldo por pagar. La fecha es la del pago: hoy o antes.

    Bloquea solo el pedido (`pedidos.bloquear`), no la obra: dos pagos del mismo pedido se
    forman en fila y el segundo relee el saldo, mientras se siguen creando pedidos de la obra."""
    referencia = (referencia or "").strip()
    validar(fecha, monto, referencia)
    pedidos.bloquear(pedido)
    if not puede(quien, Accion.REGISTRAR_PAGOS, pedido.obra):
        raise PagoRechazado("No puedes registrar pagos en esta obra.")
    if not admite_pagos(pedido):
        raise PagoRechazado(
            f"El {pedido} no se puede pagar: está {pedido.get_estado_display().lower()}."
        )
    saldo = saldo_por_pagar(pedido)
    if monto > saldo:
        raise PagoRechazado(
            rebasa_el_saldo(
                str(pedido), saldo, ve_costos=puede(quien, Accion.VER_COSTOS, pedido.obra)
            )
        )
    return Pago.objects.create(
        pedido=pedido,
        fecha=fecha,
        monto=monto,
        referencia=referencia,
        folio_de_factura=(folio_de_factura or "").strip(),
        registrado_por=quien,
    )


def admite_pagos(pedido: Pedido) -> bool:
    """¿Se le pueden registrar pagos? Los que tienen folio y siguen vigentes: emitidos y cerrados
    (también con faltante)."""
    return pedido.numero is not None and pedido.estado in PEDIDOS_VIGENTES


def de(pedido: Pedido) -> list[Pago]:
    return list(pedido.pagos.select_related("registrado_por"))


def pagado(pedido: Pedido) -> Decimal:
    return pedido.pagos.aggregate(suma=Sum("monto"))["suma"] or CERO


def pagado_de_varios(pedidos) -> dict[int, Decimal]:
    """`pagado` de cada uno de `pedidos` (o sus pk) que tenga pagos, en una consulta."""
    return dict(
        Pago.objects.filter(pedido__in=pedidos)
        .values("pedido")
        .annotate(suma=Sum("monto"))
        .order_by()
        .values_list("pedido", "suma")
    )


def pagado_en_la_obra(obra, al) -> Decimal:
    """Lo pagado (con IVA) de los pedidos de la obra con fecha de pago a más tardar `al`."""
    return (
        Pago.objects.filter(pedido__obra=obra, fecha__lte=al).aggregate(suma=Sum("monto"))["suma"]
        or CERO
    )


def saldo_por_pagar(pedido: Pedido) -> Decimal:
    return pedido.total - pagado(pedido)


def cuenta(obra) -> list[Cuenta]:
    """Lo pagado y el saldo de cada pedido emitido de la obra (también de los cancelados que
    tengan pagos: su saldo queda a favor), del más reciente al más antiguo."""
    elegidos = (
        Pedido.objects.filter(obra=obra, numero__isnull=False)
        .filter(Q(estado__in=PEDIDOS_VIGENTES) | Q(pagos__isnull=False))
        .distinct()
        .select_related("proveedor", "empresa")
        .prefetch_related("renglones")
        .annotate(suma_de_pagos=Sum("pagos__monto"))
        # Con GROUP BY, Django no aplica `Meta.ordering`: el orden va explícito.
        .order_by("-creado_en", "-pk")
    )
    return [Cuenta(p, p.total, p.suma_de_pagos or CERO) for p in elegidos]


def validar(fecha, monto: Decimal, referencia: str) -> None:
    """Monto positivo a centavos, referencia y una fecha que ya pasó; `PagoRechazado` si no."""
    if monto is None or monto <= 0:
        raise PagoRechazado("El monto debe ser mayor que cero.")
    if monto != monto.quantize(CENTAVO):
        raise PagoRechazado("El monto va en pesos y centavos.")
    if not referencia:
        raise PagoRechazado("Escribe la referencia del pago (transferencia, cheque…).")
    if fecha is None or fecha > timezone.localdate():
        raise PagoRechazado("La fecha del pago no puede ser futura.")

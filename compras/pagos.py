"""Pagos de pedidos: contabilidad registra lo que pagó, en parcialidades y aun antes de recibir.

    registrar(quien, pedido, *, fecha, monto, referencia, folio_de_factura="", token=None)
        -> RenglonDeTransferencia   # una transferencia de un renglón sin factura del pedido
    formulario(pedido) -> doble_envio.Formulario   # los pagos del pedido, para el doble envío
    OTRO_PAGO                            # el resto del mensaje de su segundo envío (también el de
                                         # los pagos de un contrato)
    de(pedido) -> [RenglonDeTransferencia]   # sus pagos sin factura y los que nombran a sus
                                         # facturas, con su transferencia
    pagado(pedido) -> Decimal            # sus pagos sin factura y los que nombran a sus facturas
    pagado_en_la_obra(obra, al) -> Decimal   # de todos sus pedidos, con fecha hasta `al`
    en_la_obra_de_su_pedido() -> QuerySet[RenglonDeTransferencia]   # los que cuentan en un
                                         # pedido, con la obra y la empresa de ese pedido
    saldo_por_pagar(pedido) -> Decimal   # su por pagar (`compras.por_pagar`); negativo: a favor
    admite_pagos(pedido) -> bool         # emitido (con folio) y vigente
    cuenta(obra) -> [Cuenta]             # por pedido emitido: total, pagado y saldo
    cuenta_del(pedido) -> Cuenta         # la suya
    validar(fecha, monto, referencia)    # lo que todo pago lleva (también los de contratos)
    rebasa_el_saldo(que, saldo, *, ve_costos, femenino=False) -> str  # el rechazo del pago que
                                         # pasa del saldo (también el de contratos)
    monto_propuesto(saldo, *, ve_costos) -> Decimal | None  # con qué monto se abre el registro
                                         # (también el de contratos)
    LIGA_A_PAGOS["Pagos"] = fuente       # fuente(usuario, obra) -> url | None: Pagos, de
                                         # General (la app `pagos`, que la registra al arrancar)
    liga_a_pagos(usuario, obra) -> url | None   # la liga de regreso de las páginas para
                                         # registrar un pago (también la de un contrato)

El saldo por pagar no se guarda: es lo por pagar del pedido (`compras.por_pagar`), lo que cobran
sus facturas más lo por facturar, menos lo pagado, y es el tope de un pago (ADR 0029). Lo pagado
de más queda a favor. Un pedido cancelado regresa todo y desliga sus facturas: ya no se debe, y lo
pagado queda a favor. Sin validación de CFDI.

El pago a un proveedor se guarda como una transferencia (`Transferencia`) con sus renglones
(`RenglonDeTransferencia`), cada uno de una factura o de un pedido sin factura. Desde la página
de pagos del pedido se registra una transferencia de un solo renglón sin factura de ese pedido, y
lo pagado de un pedido es lo de sus pagos sin factura más lo de los renglones que nombran a sus
facturas ligadas (`compras.cuadre.pagos_de_varios`).

El formulario de los pagos de un pedido lleva el token del registro común de formularios ya
enviados (`cuentas.doble_envio`, ADR 0032): `registrar` lo aparta con el pedido ya bloqueado, y
su segundo envío no registra otro pago (`doble_envio.YaSeEnvio`). Sin token, como lo llaman las
siembras y las pruebas de la operación, no aparta nada.

Lo por pagar de todas las obras está en Pagos, de General (spec #35), una app de más arriba que
`compras` no conoce: por eso la liga de regreso a Pagos de la página de pagos de un pedido (y de la
de un contrato con contratista) la pide la vista a `LIGA_A_PAGOS`, donde `pagos` la registra al
arrancar; solo sale a quien abre Pagos en la obra.
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, QuerySet, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from compras import cuadre, pedidos, por_pagar
from compras.models import (
    PEDIDOS_VIGENTES,
    Pedido,
    RenglonDeTransferencia,
    SituacionDeLaFactura,
    Transferencia,
)
from cuentas import doble_envio
from cuentas.acciones import Accion
from cuentas.permisos import puede
from cuentas.pesos import pesos

CERO = Decimal(0)
CENTAVO = Decimal("0.01")


# La clase de «el formulario» de los pagos de un pedido en el registro común del doble envío: con
# el pedido, es `formulario(pedido)`.
PAGOS_DE_UN_PEDIDO = "pagos de un pedido"

# Lo que sigue al inicio común del mensaje del segundo envío (`doble_envio.informar`), en los pagos
# de un pedido y en los de un contrato con contratista.
OTRO_PAGO = "no se registró otro pago. Para registrar otro, abre el formulario de nuevo."


class PagoRechazado(Exception):
    """El pago no se puede registrar; el mensaje es para quien lo intentó."""


@dataclass(frozen=True)
class Cuenta:
    pedido: Pedido
    total: Decimal  # lo que sigue pedido con IVA
    lo_por_pagar: por_pagar.PorPagar

    @property
    def pagado(self) -> Decimal:
        return self.lo_por_pagar.pagado

    @property
    def saldo(self) -> Decimal:
        """Su por pagar; negativo si se pagó más de lo que cobran sus facturas y lo por facturar
        (a favor)."""
        return self.lo_por_pagar.saldo


# Por título de la liga: `fuente(usuario, obra) -> url`, o `None` si ese usuario no abre Pagos
# en la obra. `compras` no conoce a las apps de arriba: `pagos` registra aquí la suya.
LIGA_A_PAGOS: dict[str, Callable[[object, object], str | None]] = {}


def liga_a_pagos(usuario, obra) -> str | None:
    """A dónde vuelve, desde la página de pagos de un pedido o de un contrato, quien abre Pagos en
    la obra; None a quien no lo abre ahí."""
    return next((url for fuente in LIGA_A_PAGOS.values() if (url := fuente(usuario, obra))), None)


def monto_propuesto(saldo: Decimal, *, ve_costos: bool) -> Decimal | None:
    """El monto con que el formulario de registro propone pagar un documento: su saldo por pagar
    con IVA, a centavos, para confirmarlo o bajarlo en una parcialidad. Ninguno con saldo cero o a
    favor, ni a quien no ve costos: sería un monto que no ve. Lo usan también los pagos de
    subcontratos."""
    if not ve_costos or saldo <= 0:
        return None
    return saldo.quantize(CENTAVO)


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
    token=None,
) -> RenglonDeTransferencia:
    """Contabilidad (o quien tenga `REGISTRAR_PAGOS` en la obra) registra un pago (con IVA) del
    pedido, sin pasarse de su saldo por pagar (`saldo_por_pagar`): una transferencia de la empresa
    del pedido a su proveedor, con un solo renglón, sin factura, de ese pedido, que lleva el folio
    de factura capturado como texto. Da ese renglón. La fecha es la del pago: hoy o antes.

    Bloquea solo el pedido (`pedidos.bloquear`), no la obra: dos pagos del mismo pedido se
    forman en fila y el segundo relee el saldo, mientras se siguen creando pedidos de la obra.

    Con el `token` de su formulario, lo aparta justo después de bloquear el pedido
    (`doble_envio.apartar`): si ese formulario ya registró su pago, lanza `doble_envio.YaSeEnvio`
    sin registrar otro; si el token es de otro formulario, `doble_envio.Caduco`. Un pago
    rechazado deshace lo apartado."""
    referencia = (referencia or "").strip()
    validar(fecha, monto, referencia)
    pedidos.bloquear(pedido)
    doble_envio.apartar(token, formulario(pedido), quien)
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
    transferencia = Transferencia.objects.create(
        empresa_id=pedido.empresa_id,
        proveedor_id=pedido.proveedor_id,
        fecha=fecha,
        monto=monto,
        referencia=referencia,
        registrado_por=quien,
    )
    return RenglonDeTransferencia.objects.create(
        transferencia=transferencia,
        pedido=pedido,
        monto=monto,
        folio_de_factura=(folio_de_factura or "").strip(),
    )


def formulario(pedido: Pedido) -> doble_envio.Formulario:
    """Los pagos de `pedido`, como formulario del registro común del doble envío."""
    return doble_envio.Formulario(PAGOS_DE_UN_PEDIDO, pedido.pk)


def admite_pagos(pedido: Pedido) -> bool:
    """¿Se le pueden registrar pagos? Los que tienen folio y siguen vigentes: emitidos y cerrados
    (también con faltante)."""
    return pedido.numero is not None and pedido.estado in PEDIDOS_VIGENTES


def de(pedido: Pedido) -> list[RenglonDeTransferencia]:
    """Lo pagado del pedido: sus pagos sin factura y los renglones que nombran a sus facturas
    ligadas (el de una factura va al pedido de su liga de hoy: la sigue al desligarla y volverla
    a ligar), por la fecha de su transferencia, cada uno con ella y con su factura."""
    return list(
        RenglonDeTransferencia.objects.filter(
            Q(pedido=pedido)
            | Q(factura__pedido=pedido, factura__situacion=SituacionDeLaFactura.LIGADA)
        )
        .select_related("transferencia__registrado_por", "factura")
        .order_by("transferencia__fecha", "transferencia", "pk")
    )


def pagado(pedido: Pedido) -> Decimal:
    """Lo de sus pagos sin factura y lo de los renglones que nombran a sus facturas ligadas."""
    return cuadre.pagado_de_varios([pedido.pk]).get(pedido.pk, CERO)


def en_la_obra_de_su_pedido() -> QuerySet[RenglonDeTransferencia]:
    """Los renglones de las transferencias que cuentan en un pedido, anotados con la obra y la
    empresa de ese pedido (sus pk: `obra_de_su_pedido`, `empresa_de_su_pedido`): el renglón sin
    factura cuenta en su pedido; el que nombra una factura, en el pedido al que la factura está
    ligada hoy (la sigue al desligarla y volverla a ligar). Una factura por ligar no tiene
    pedido: el renglón que la nombra lleva las dos vacías y no cuenta en ninguna obra."""
    return RenglonDeTransferencia.objects.annotate(
        obra_de_su_pedido=Coalesce("pedido__obra", "factura__pedido__obra"),
        empresa_de_su_pedido=Coalesce("pedido__empresa", "factura__pedido__empresa"),
    )


def pagado_en_la_obra(obra, al) -> Decimal:
    """Lo pagado (con IVA) a los pedidos de la obra, de transferencias con fecha a más tardar
    `al`: cada renglón en la obra de su pedido (`en_la_obra_de_su_pedido`)."""
    return (
        en_la_obra_de_su_pedido()
        .filter(obra_de_su_pedido=obra.pk, transferencia__fecha__lte=al)
        .aggregate(suma=Sum("monto"))["suma"]
        or CERO
    )


def saldo_por_pagar(pedido: Pedido) -> Decimal:
    """Su por pagar (`compras.por_pagar`); negativo, lo que tiene a favor."""
    return por_pagar.de(pedido).saldo


def cuenta(obra) -> list[Cuenta]:
    """Lo pagado y el saldo de cada pedido emitido de la obra (también de los cancelados que
    tengan pagos: su saldo queda a favor), del más reciente al más antiguo."""
    elegidos = list(
        Pedido.objects.filter(obra=obra, numero__isnull=False)
        .filter(Q(estado__in=PEDIDOS_VIGENTES) | Q(pagos_sin_factura__isnull=False))
        .distinct()
        .select_related("proveedor", "empresa")
        .prefetch_related("renglones")
        .order_by("-creado_en", "-pk")
    )
    lecturas = por_pagar.de_varios(elegidos)
    return [Cuenta(p, p.total, lecturas[p.pk]) for p in elegidos]


def cuenta_del(pedido: Pedido) -> Cuenta:
    return Cuenta(pedido, pedido.total, por_pagar.de(pedido))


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

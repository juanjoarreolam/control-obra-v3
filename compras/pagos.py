"""Pagos de pedidos: contabilidad registra lo que pagó, en parcialidades y aun antes de recibir.

    registrar(quien, pedido, *, fecha, monto, referencia, folio_de_factura="", token=None) -> Pago
    formulario(pedido) -> doble_envio.Formulario   # los pagos del pedido, para el doble envío
    OTRO_PAGO                            # el resto del mensaje de su segundo envío (también el de
                                         # los pagos de un contrato)
    de(pedido) -> [Pago]
    pagado(pedido) -> Decimal
    pagado_en_la_obra(obra, al) -> Decimal   # de todos sus pedidos, con fecha hasta `al`
    saldo_por_pagar(pedido) -> Decimal   # su por pagar (`compras.por_pagar`); negativo: a favor
    admite_pagos(pedido) -> bool         # emitido (con folio) y vigente
    cuenta(obra) -> [Cuenta]             # por pedido emitido: total, pagado y saldo
    cuenta_del(pedido) -> Cuenta         # la suya
    validar(fecha, monto, referencia)    # lo que todo pago lleva (también los de contratos)
    rebasa_el_saldo(que, saldo, *, ve_costos, femenino=False) -> str  # el rechazo del pago que
                                         # pasa del saldo (también el de contratos)
    lo_que_se_puede_pagar(pedido) -> PorPagar  # lo que lee `registrar`, con lo pagable
    rebasa_lo_pagable(que, lectura, *, ve_costos) -> str  # el del pago que pasa de lo que se
                                         # puede pagar ya, con lo facturado de más en espera
    monto_propuesto(saldo, *, ve_costos) -> Decimal | None  # con qué monto se abre el registro
                                         # (también el de contratos)
    LIGA_A_PAGOS["Pagos"] = fuente       # fuente(usuario, obra) -> url | None: Pagos, de
                                         # General (la app `pagos`, que la registra al arrancar)
    liga_a_pagos(usuario, obra) -> url | None   # la liga de regreso de las páginas para
                                         # registrar un pago (también la de un contrato)

El saldo por pagar no se guarda: es lo por pagar del pedido (`compras.por_pagar`), lo que cobran
sus facturas más lo por facturar, menos lo pagado (ADR 0029). El tope de un pago es lo que se
puede pagar ya: el saldo menos lo facturado de más que espera autorización
(`compras.facturado_de_mas`); lo que se debe se sigue viendo completo. Lo pagado
de más queda a favor. Un pedido cancelado regresa todo y desliga sus facturas: ya no se debe, y lo
pagado queda a favor. Sin validación de CFDI.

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
from django.db.models import Q, Sum
from django.utils import timezone

from compras import pedidos, por_pagar
from compras.models import PEDIDOS_VIGENTES, Pago, Pedido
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

    @property
    def en_espera(self) -> Decimal:
        """Lo facturado de más que espera autorización (`compras.facturado_de_mas`)."""
        return self.lo_por_pagar.en_espera

    @property
    def pagable(self) -> Decimal:
        """Lo que se puede pagar ya: el saldo menos lo que espera autorización."""
        return self.lo_por_pagar.pagable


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


def lo_que_se_puede_pagar(pedido: Pedido) -> por_pagar.PorPagar:
    """Lo por pagar del pedido, con lo que se puede pagar ya (`PorPagar.pagable`): lo que lee
    `registrar` con el pedido ya bloqueado. Es una función pública aparte solo para que las
    pruebas de concurrencia detengan ahí a `registrar` (`tests.hilos.detener`, que solo detiene
    funciones públicas), con el pedido tomado y lo por pagar ya leído."""
    return por_pagar.de(pedido)


def rebasa_lo_pagable(que: str, lectura: por_pagar.PorPagar, *, ve_costos: bool) -> str:
    """El rechazo del pago que pasa de lo que se puede pagar ya de un pedido con lo facturado de
    más en espera de autorización (`compras.facturado_de_mas`): cuánto se puede pagar ya y
    cuánto espera; sin ver costos, lo mismo sin cifras."""
    if not ve_costos:
        return (
            f"El pago rebasa lo que se puede pagar ya del {que}: parte de lo facturado espera "
            "autorización."
        )
    return (
        f"El pago rebasa lo que se puede pagar ya del {que}: {pesos(max(lectura.pagable, CERO))}; "
        f"{pesos(lectura.en_espera)} espera autorización."
    )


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
) -> Pago:
    """Contabilidad (o quien tenga `REGISTRAR_PAGOS` en la obra) registra un pago (con IVA) del
    pedido, sin pasarse de lo que se puede pagar ya (`por_pagar.PorPagar.pagable`: su saldo por
    pagar menos lo facturado de más que espera autorización). La fecha es la del pago: hoy o
    antes.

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
    lectura = lo_que_se_puede_pagar(pedido)
    if monto > lectura.pagable:
        ve_costos = puede(quien, Accion.VER_COSTOS, pedido.obra)
        if lectura.en_espera:
            raise PagoRechazado(rebasa_lo_pagable(str(pedido), lectura, ve_costos=ve_costos))
        raise PagoRechazado(rebasa_el_saldo(str(pedido), lectura.saldo, ve_costos=ve_costos))
    return Pago.objects.create(
        pedido=pedido,
        fecha=fecha,
        monto=monto,
        referencia=referencia,
        folio_de_factura=(folio_de_factura or "").strip(),
        registrado_por=quien,
    )


def formulario(pedido: Pedido) -> doble_envio.Formulario:
    """Los pagos de `pedido`, como formulario del registro común del doble envío."""
    return doble_envio.Formulario(PAGOS_DE_UN_PEDIDO, pedido.pk)


def admite_pagos(pedido: Pedido) -> bool:
    """¿Se le pueden registrar pagos? Los que tienen folio y siguen vigentes: emitidos y cerrados
    (también con faltante)."""
    return pedido.numero is not None and pedido.estado in PEDIDOS_VIGENTES


def de(pedido: Pedido) -> list[Pago]:
    return list(pedido.pagos.select_related("registrado_por"))


def pagado(pedido: Pedido) -> Decimal:
    return pedido.pagos.aggregate(suma=Sum("monto"))["suma"] or CERO


def pagado_en_la_obra(obra, al) -> Decimal:
    """Lo pagado (con IVA) de los pedidos de la obra con fecha de pago a más tardar `al`."""
    return (
        Pago.objects.filter(pedido__obra=obra, fecha__lte=al).aggregate(suma=Sum("monto"))["suma"]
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
        .filter(Q(estado__in=PEDIDOS_VIGENTES) | Q(pagos__isnull=False))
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

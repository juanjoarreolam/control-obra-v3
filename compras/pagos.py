"""Pagos de pedidos: contabilidad registra lo que pagó, en parcialidades y aun antes de recibir.

    registrar(quien, pedido, *, fecha, monto, referencia, folio_de_factura="")
        -> RenglonDeTransferencia   # una transferencia de un renglón sin factura del pedido
                                         # (las siembras y las pruebas)
    registrar_transferencia(quien, empresa, proveedor, *, fecha, referencia, monto, renglones,
                            token=None) -> Transferencia   # «Registrar pago»: cada renglón
                                         # (documento, monto), una factura o un pedido sin
                                         # factura; todo o nada
    formulario_de_registrar(empresa, proveedor) -> doble_envio.Formulario   # «Registrar pago»
                                         # de esa empresa a ese proveedor, para el doble envío
    RenglonRechazado                     # el rechazo por un renglón: `.documento`
    OTRO_PAGO                            # el resto del mensaje de su segundo envío (también el de
                                         # los pagos de un contrato)
    para_registrar(lectura) -> url | None   # «Registrar pago» con los documentos del pedido con
                                         # saldo marcados; None si no admite pagos
    REGISTRAR_PAGO_EN["Registrar pago"] = fuente   # fuente(empresa, proveedor, *documentos) -> url
                                         # (la app `pagos`, que la registra al arrancar)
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
sus facturas más lo por facturar, menos lo pagado. El tope de un pago es el de cada renglón: el
saldo de su factura, o lo que le queda por facturar a su pedido (ADR 0029). Lo pagado de más queda a
favor. Un pedido cancelado regresa todo y desliga sus facturas: ya no se debe, y lo pagado queda a
favor. Sin validación de CFDI.

El pago a un proveedor se guarda como una transferencia (`Transferencia`) con sus renglones
(`RenglonDeTransferencia`), cada uno de una factura o de un pedido sin factura. Lo pagado de un
pedido es lo de sus pagos sin factura más lo de los renglones que nombran a sus facturas ligadas
(`compras.cuadre.pagos_de_varios`). `registrar` guarda una transferencia de un solo renglón sin
factura de un pedido, con el tope de los pagos de antes, el saldo de todo el pedido: la usan las
siembras y las pruebas; en pantalla, todo pago se registra en «Registrar pago» (spec #172, ticket
#178), y la página de pagos del pedido queda de consulta.

«Registrar pago», de General › Pagos (spec #172), registra una transferencia de una empresa a un
proveedor con varios renglones, de facturas ligadas y de pedidos sin factura, de varias obras
(`registrar_transferencia`): valida lo que todo pago lleva, el permiso en la obra de cada pedido
que toca, que cada documento sea de esa empresa y ese proveedor y vaya una sola vez, que cada
factura esté ligada y cuente y cada pedido admita pagos, el tope de cada renglón y que sumen el
monto. Toma los candados de todos los pedidos que toca, por pk, y después los de sus facturas
(ADR 0010), y lee los topes con ellos tomados. Su formulario en el registro común es el de esa
empresa y ese proveedor (`formulario_de_registrar`).

Lo por pagar de todas las obras está en Pagos, de General (spec #35), una app de más arriba que
`compras` no conoce: por eso la liga de regreso a Pagos de la página de pagos de un pedido (y de la
de un contrato con contratista) la pide la vista a `LIGA_A_PAGOS`, donde `pagos` la registra al
arrancar; solo sale a quien abre Pagos en la obra. Lo mismo el enlace de esa página a «Registrar
pago» (`para_registrar`, con la fuente que `pagos` registra en `REGISTRAR_PAGO_EN`).
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, QuerySet, Sum
from django.utils import timezone

from compras import cuadre, facturas, pedidos, por_pagar
from compras.models import (
    PEDIDOS_VIGENTES,
    Comprobante,
    Empresa,
    Pedido,
    Proveedor,
    RenglonDeTransferencia,
    SituacionDeLaFactura,
    TipoDeComprobante,
    Transferencia,
)
from cuentas import doble_envio
from cuentas.acciones import Accion
from cuentas.permisos import puede
from cuentas.pesos import pesos

CERO = Decimal(0)
CENTAVO = Decimal("0.01")


# La de «Registrar pago», la de una empresa a un proveedor: con ellos, es
# `formulario_de_registrar(empresa, proveedor)`.
REGISTRAR_PAGO = "registrar pago"

# Lo que sigue al inicio común del mensaje del segundo envío (`doble_envio.informar`), en «Registrar
# pago» y en los pagos de un contrato con contratista.
OTRO_PAGO = "no se registró otro pago. Para registrar otro, abre el formulario de nuevo."


class PagoRechazado(Exception):
    """El pago no se puede registrar; el mensaje es para quien lo intentó."""


class RenglonRechazado(PagoRechazado):
    """El pago no se puede registrar por uno de sus renglones: el de `documento` (la factura o
    el pedido que nombra), para que su pantalla diga el rechazo junto a él."""

    def __init__(self, documento, mensaje: str):
        super().__init__(mensaje)
        self.documento = documento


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


# Por título: `fuente(empresa, proveedor, *documentos) -> url`, «Registrar pago» de esa empresa y
# ese proveedor con `documentos` marcados (cada uno, una factura o un pedido por su lo por
# facturar). `pagos` registra aquí la suya.
REGISTRAR_PAGO_EN: dict[str, Callable[..., str]] = {}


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
) -> RenglonDeTransferencia:
    """Quien tenga `REGISTRAR_PAGOS` en la obra registra un pago (con IVA) del pedido, sin
    pasarse de su saldo por pagar (`saldo_por_pagar`): una transferencia de la empresa del pedido
    a su proveedor, con un solo renglón, sin factura, de ese pedido, que lleva `folio_de_factura`
    como texto (el de los pagos de antes). Da ese renglón. La fecha es la del pago: hoy o antes.
    La llaman las siembras y las pruebas; en pantalla se registra con `registrar_transferencia`.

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


@transaction.atomic
def registrar_transferencia(
    quien,
    empresa: Empresa,
    proveedor: Proveedor,
    *,
    fecha,
    referencia: str,
    monto: Decimal,
    renglones: Iterable[tuple[Comprobante | Pedido, Decimal]],
    token=None,
) -> Transferencia:
    """Quien registra pagos en las obras de los pedidos que toca registra un pago de `empresa` a
    `proveedor`: una transferencia con su fecha (hoy o antes), su referencia y su monto con IVA, y
    un renglón por cada `(documento, monto)` de `renglones`: una factura (`Comprobante`), que
    nombra, o un pedido, que es un pago sin factura de él. Da la transferencia. Es todo o nada:
    `PagoRechazado` sin registrar nada, con el primer motivo en este orden:

    1. lo que todo pago lleva (`validar`) y, en cada renglón, un monto mayor que cero a centavos
       (al menos un renglón);
    2. el permiso de registrar pagos en la obra de cada pedido que toca (el sin factura, o el de
       la liga de la factura);
    3. que cada documento sea de `empresa` a `proveedor` y vaya en un solo renglón;
    4. que cada factura esté ligada y cuente (en pesos, ni cancelada ni sustituida), y que cada
       pedido admita pagos (`admite_pagos`);
    5. el tope de cada renglón en la lectura de lo por pagar (`compras.por_pagar`): el saldo de su
       factura, que ya descuenta lo que le tocó de los pagos sin factura, o lo que le queda por
       facturar a su pedido. El rechazo dice el tope solo a quien ve costos en la obra;
    6. que los renglones sumen el monto.

    Los rechazos por un renglón son `RenglonRechazado`, con su documento. Toma los candados de
    todos los pedidos que toca, por pk, y luego los de sus facturas (`_tomar`, ADR 0010), y con
    ellos tomados aparta el `token` de su formulario (`formulario_de_registrar`,
    `doble_envio.apartar`: `YaSeEnvio` si ya registró, `Caduco` si es de otro formulario) y lee
    todo lo demás. Sin token, como en las pruebas, no aparta nada."""
    referencia = (referencia or "").strip()
    renglones = list(renglones)
    validar(fecha, monto, referencia)
    _validar_los_renglones(renglones)
    tomados = _tomar(renglones)
    doble_envio.apartar(token, formulario_de_registrar(empresa, proveedor), quien)
    _exigir_el_permiso(quien, tomados)
    _exigir_que_sean_suyos(empresa, proveedor, tomados)
    _exigir_que_se_paguen(tomados)
    _exigir_los_topes(quien, tomados)
    _exigir_que_sumen(monto, renglones)
    transferencia = Transferencia.objects.create(
        empresa=empresa,
        proveedor=proveedor,
        fecha=fecha,
        monto=monto,
        referencia=referencia,
        registrado_por=quien,
    )
    RenglonDeTransferencia.objects.bulk_create(
        RenglonDeTransferencia(
            transferencia=transferencia,
            factura=r.factura,
            pedido=None if r.factura else r.pedido,
            monto=r.monto,
        )
        for r in tomados
    )
    return transferencia


@dataclass(frozen=True)
class _Tomado:
    """Un renglón de la transferencia, con su documento releído con su candado: la factura que
    nombra (`factura`, y su pedido, el de su liga, o ninguno) o, sin factura, el pedido."""

    documento: Comprobante | Pedido  # como llegó: con él se nombra en los rechazos
    monto: Decimal
    factura: Comprobante | None
    pedido: Pedido | None


def _tomar(renglones: list[tuple[Comprobante | Pedido, Decimal]]) -> list[_Tomado]:
    """Los candados de la transferencia, en el orden del ADR 0010: los de todos los pedidos que
    toca (los sin factura y los de la liga de cada factura), por pk y en una sola consulta
    (`pedidos.bloquear_varios`), y después los de sus facturas, por pk y en otra
    (`facturas.bloquear_varias`). Da cada renglón con su documento releído con su candado.

    `RenglonRechazado` si un documento ya no está en la app, o si una factura cambió de pedido
    mientras se esperaban los candados: su pedido nuevo no está tomado, y tomarlo después de la
    factura sería ir contra el orden."""
    de_factura = [d.pk for d, _ in renglones if isinstance(d, Comprobante)]
    sus_pedidos = set(
        Comprobante.objects.filter(pk__in=de_factura, pedido__isnull=False).values_list(
            "pedido", flat=True
        )
    )
    sin_factura = {d.pk for d, _ in renglones if isinstance(d, Pedido)}
    pedidos_tomados = {p.pk: p for p in pedidos.bloquear_varios(sin_factura | sus_pedidos)}
    facturas_tomadas = {
        f.pk: f for f in cuadre.con_sustituta(facturas.bloquear_varias(sorted(set(de_factura))))
    }
    tomados = []
    for documento, cuanto in renglones:
        de_un_pedido = isinstance(documento, Pedido)
        tomado = (pedidos_tomados if de_un_pedido else facturas_tomadas).get(documento.pk)
        if tomado is None:
            raise RenglonRechazado(
                documento, f"{_al_inicio(_nombre(documento))} ya no está en la app."
            )
        if de_un_pedido:
            tomados.append(_Tomado(documento, cuanto, None, tomado))
            continue
        factura = tomado
        if factura.pedido_id is not None and factura.pedido_id not in pedidos_tomados:
            raise RenglonRechazado(
                documento,
                f"{_al_inicio(_nombre(documento))} cambió de pedido mientras se registraba el "
                "pago: vuelve a intentarlo.",
            )
        pedido = pedidos_tomados.get(factura.pedido_id)
        tomados.append(_Tomado(documento, cuanto, factura, pedido))
    return tomados


def _exigir_el_permiso(quien, tomados: list[_Tomado]) -> None:
    """`quien` registra pagos en la obra de cada pedido que toca la transferencia: el de cada
    pago sin factura y el de la liga de cada factura. Una factura por ligar no toca ninguno (la
    rechaza `_exigir_que_se_paguen`)."""
    for r in tomados:
        if r.pedido is not None and not puede(quien, Accion.REGISTRAR_PAGOS, r.pedido.obra):
            de = f"de la factura {r.factura.folio_mostrado}" if r.factura else f"del {r.pedido}"
            raise RenglonRechazado(
                r.documento, f"No puedes registrar pagos en {r.pedido.obra}, la obra {de}."
            )


def _exigir_que_sean_suyos(empresa: Empresa, proveedor: Proveedor, tomados: list[_Tomado]) -> None:
    """Cada documento es de `empresa` a `proveedor` (una factura, por su receptor y el RFC de su
    emisor; un pedido, por los suyos) y va en un solo renglón."""
    vistos = set()
    for r in tomados:
        if r.factura is not None:
            if r.factura.empresa_id != empresa.pk:
                raise RenglonRechazado(
                    r.documento,
                    f"La factura {r.factura.folio_mostrado} se le emitió a {r.factura.empresa}, "
                    f"no a {empresa}.",
                )
            if r.factura.rfc_emisor != proveedor.rfc:
                raise RenglonRechazado(
                    r.documento,
                    f"La factura {r.factura.folio_mostrado} la emitió otro RFC "
                    f"({r.factura.rfc_emisor}), no {proveedor}.",
                )
        elif r.pedido.empresa_id != empresa.pk:
            raise RenglonRechazado(
                r.documento, f"El {r.pedido} es de {r.pedido.empresa}, no de {empresa}."
            )
        elif r.pedido.proveedor_id != proveedor.pk:
            raise RenglonRechazado(
                r.documento, f"El {r.pedido} es a {r.pedido.proveedor}, no a {proveedor}."
            )
        cual = (Comprobante, r.factura.pk) if r.factura else (Pedido, r.pedido.pk)
        if cual in vistos:
            raise RenglonRechazado(
                r.documento,
                f"{_al_inicio(_nombre(r.documento))} va en más de un renglón: cada documento va "
                "una sola vez.",
            )
        vistos.add(cual)


def _exigir_que_se_paguen(tomados: list[_Tomado]) -> None:
    """Cada factura es una factura ligada que cuenta (en pesos, ni cancelada en el SAT ni
    sustituida: la regla del cuadre), y cada pedido que toca admite pagos (`admite_pagos`)."""
    for r in tomados:
        if (factura := r.factura) is not None:
            folio = factura.folio_mostrado
            if factura.tipo != TipoDeComprobante.FACTURA:
                raise RenglonRechazado(
                    r.documento, f"El comprobante {folio} no es una factura: no se paga."
                )
            if factura.situacion != SituacionDeLaFactura.LIGADA:
                raise RenglonRechazado(
                    r.documento,
                    f"La factura {folio} no está ligada a un pedido: solo se pagan las ligadas.",
                )
            if factura.cancelado:
                raise RenglonRechazado(
                    r.documento, f"La factura {folio} está cancelada en el SAT: ya no se paga."
                )
            if factura.sustituida_por is not None:
                raise RenglonRechazado(
                    r.documento,
                    f"La factura {folio} está sustituida por "
                    f"{factura.sustituida_por.folio_mostrado}: ya no se paga.",
                )
            if factura.moneda != cuadre.PESOS:
                raise RenglonRechazado(
                    r.documento,
                    f"La factura {folio} es en {factura.moneda}: solo se pagan las facturas en "
                    "pesos.",
                )
        if not admite_pagos(r.pedido):
            raise RenglonRechazado(
                r.documento,
                f"El {r.pedido} no se puede pagar: está {r.pedido.get_estado_display().lower()}.",
            )


def _exigir_los_topes(quien, tomados: list[_Tomado]) -> None:
    """Ningún renglón pasa de su tope en la lectura de lo por pagar (`por_pagar.de_varios`),
    leída con los candados tomados: el de una factura es su saldo, que ya descuenta lo que le
    tocó de los pagos sin factura de su pedido; el de un pedido, lo que le queda por facturar. El
    rechazo dice el tope solo a quien ve costos en la obra del pedido."""
    lecturas = por_pagar.de_varios({r.pedido.pk: r.pedido for r in tomados}.values())
    for r in tomados:
        lectura = lecturas[r.pedido.pk]
        ve_costos = puede(quien, Accion.VER_COSTOS, r.pedido.obra)
        if r.factura is not None:
            saldo = next((d.saldo for d in lectura.facturas if d.factura.pk == r.factura.pk), CERO)
            if r.monto > saldo:
                raise RenglonRechazado(
                    r.documento,
                    rebasa_el_saldo(
                        f"factura {r.factura.folio_mostrado}",
                        saldo,
                        ve_costos=ve_costos,
                        femenino=True,
                    ),
                )
            continue
        saldo = lectura.por_facturar.saldo if lectura.por_facturar else CERO
        if r.monto > saldo:
            cuanto = f": {pesos(saldo)}" if ve_costos else ""
            raise RenglonRechazado(
                r.documento,
                f"El pago rebasa lo que le queda por facturar al {r.pedido}{cuanto}.",
            )


def _validar_los_renglones(renglones: list[tuple[Comprobante | Pedido, Decimal]]) -> None:
    """Lo que todo renglón lleva: al menos uno, y cada uno un monto mayor que cero a centavos."""
    if not renglones:
        raise PagoRechazado("Marca lo que paga la transferencia: alguna factura o algún pedido.")
    for documento, cuanto in renglones:
        if cuanto is None:
            raise RenglonRechazado(documento, f"Escribe el monto de {_nombre(documento)}.")
        if cuanto <= 0:
            raise RenglonRechazado(
                documento, f"El monto de {_nombre(documento)} debe ser mayor que cero."
            )
        if cuanto != cuanto.quantize(CENTAVO):
            raise RenglonRechazado(
                documento, f"El monto de {_nombre(documento)} va en pesos y centavos."
            )


def _exigir_que_sumen(
    monto: Decimal, renglones: list[tuple[Comprobante | Pedido, Decimal]]
) -> None:
    """Los renglones suman el monto de la transferencia, ni un centavo más ni uno menos."""
    aplicado = sum((cuanto for _, cuanto in renglones), CERO)
    if aplicado < monto:
        raise PagoRechazado(
            f"Faltan {pesos(monto - aplicado)} por aplicar: los renglones deben sumar el monto "
            "de la transferencia."
        )
    if aplicado > monto:
        raise PagoRechazado(
            f"Sobra {pesos(aplicado - monto)}: los renglones pasan del monto de la transferencia."
        )


def _nombre(documento: Comprobante | Pedido) -> str:
    """El documento de un renglón, como lo nombran sus rechazos: «la factura F-101», «lo por
    facturar del pedido PE-12»."""
    if isinstance(documento, Pedido):
        return f"lo por facturar del {documento}"
    return f"la factura {documento.folio_mostrado}"


def _al_inicio(texto: str) -> str:
    """`texto` al inicio de una frase: con mayúscula."""
    return texto[:1].upper() + texto[1:]


def formulario_de_registrar(empresa: Empresa, proveedor: Proveedor) -> doble_envio.Formulario:
    """«Registrar pago» de `empresa` a `proveedor`, como formulario del registro común del doble
    envío. El registro guarda un solo pk: la empresa va en la clase y el proveedor es el pk."""
    return doble_envio.Formulario(f"{REGISTRAR_PAGO} de la empresa {empresa.pk}", proveedor.pk)


def para_registrar(lectura: por_pagar.PorPagar) -> str | None:
    """A dónde lleva el enlace de la página de pagos del pedido de `lectura`: «Registrar pago» de
    su empresa y su proveedor (la fuente de `REGISTRAR_PAGO_EN`) con sus documentos con saldo
    marcados, cada factura y su lo por facturar; None si el pedido no admite pagos
    (`admite_pagos`), o si no hay dónde. La página lo da solo a quien registra pagos en su obra."""
    pedido = lectura.pedido
    if not admite_pagos(pedido):
        return None
    con_saldo = [d.factura or pedido for d in lectura.documentos if d.saldo > 0]
    return next(
        (
            fuente(pedido.empresa, pedido.proveedor, *con_saldo)
            for fuente in REGISTRAR_PAGO_EN.values()
        ),
        None,
    )


def admite_pagos(pedido: Pedido) -> bool:
    """¿Se le pueden registrar pagos? Los que tienen folio y siguen vigentes: emitidos y cerrados
    (también con faltante)."""
    return pedido.numero is not None and pedido.estado in PEDIDOS_VIGENTES


def de(pedido: Pedido) -> list[RenglonDeTransferencia]:
    """Lo pagado del pedido: sus pagos sin factura y los renglones que nombran a sus facturas
    ligadas (el de una factura va al pedido de su liga de hoy: la sigue al desligarla y volverla
    a ligar), por la fecha de su transferencia, cada uno con ella y con su factura."""
    return list(
        cuadre.renglones_de([pedido.pk])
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
        obra_de_su_pedido=cuadre.de_su_pedido_en_la_base("obra"),
        empresa_de_su_pedido=cuadre.de_su_pedido_en_la_base("empresa"),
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

"""Sacar de la app un comprobante que no debió entrar: el administrador lo saca con un motivo, y
queda en el historial de cambios.

    sacar(quien, comprobante, motivo) -> ComprobanteSacado  # `SacarRechazado` si no se puede;
                                                # `YaSalio` si ya no está
    TOPE_DEL_MOTIVO                             # lo más que lleva el motivo
    sacado(uuid) -> ComprobanteSacado | None    # el registro de uno sacado (la subida)
    rechazo_del_script(sacado) -> str           # lo que se le contesta al script que lo reenvía
    volvio_a_entrar(quien, sacado, comprobante) # el que se subió otra vez a mano: sale del
                                                # registro, con su renglón del historial
    cual(comprobante) -> str                    # «la factura A1», «el egreso E1»: los mensajes

Qué se saca: una factura por ligar o marcada «no es de pedido»; la ligada se rechaza, y hay que
desligarla antes desde su pedido. La que algún pago nombra tampoco sale, ligada o no: el pago no se
borra ni se queda sin la factura que nombra (`RenglonDeTransferencia.factura`, spec #172). Un egreso
o un complemento de pago no se liga. Ninguno sale si sacarlo cambia lo facturado
(`cuadre.facturado`) o lo pagado (`cuadre.pagos_de_varios`) de algún pedido. Se comprueba en los
hechos: se leen los de los pedidos de las facturas ligadas que relacionan él y su cadena de
sustituciones de egresos (en los dos sentidos) o, de una factura, los egresos que la relacionan y
sus cadenas, y los de los pedidos de las facturas a las que ella sustituye; se borra dentro de un
savepoint, se vuelven a leer y, si algo cambió, se deshace y se rechaza. Así cuenta también lo que
mueve por su cadena: un egreso en dólares que sustituye a otro no resta, pero sin él el sustituido
vuelve a restar. Y lo que mueve una factura sin ligar: el egreso que la relaciona junto con una
ligada resta o no de ese pedido según ella esté en la app; y los pagos de una desligada a la que
ella sustituye se quedan en su último pedido solo mientras esa no cuente: sin la sustituta se irían
con ella, y el pedido volvería a deber lo ya pagado.

Sacarlo borra su fila con sus conceptos, impuestos, relacionados y documentos pagados, y su XML del
bucket al confirmarse la transacción (`archivos.borrar`, como `proveedores._sacar_de_la_app`;
si el bucket falla, queda el aviso en la bitácora). Lo que otro comprobante relaciona por UUID no
se toca. De él queda solo `ComprobanteSacado`: su UUID, quién, cuándo y el motivo; su folio y su
emisor quedan en el texto del historial. El original sigue en el equipo del script.

Que no vuelva solo: la subida (`compras.facturas`) pregunta `sacado` por cada UUID nuevo. Al
script le contesta «rechazada» con `rechazo_del_script`, que el script ya da por entregado y no
vuelve a evaluar; a mano entra como nuevo y `volvio_a_entrar` lo quita del registro.

Quién lo saca lo decide la vista (`acceso.exigir_que_suba_facturas`: el administrador).

Candados (ADR 0010): primero los pedidos de los que depende (`_pedidos_que_relaciona`, con
`pedidos.bloquear`, por pk) y luego el comprobante, solo su fila; ya con él tomado se vuelve a
leer su situación y los pedidos de los que depende. Dos que lo sacan a la vez se forman en fila y
el segundo ya no lo encuentra (`YaSalio`); ligar y sacar la misma factura a la vez, también: o se
saca y ligar ya no la encuentra, o se liga y sacar la encuentra ligada.

Doble envío (ADR 0032): no se protege, porque quita algo. El segundo envío no lo encuentra, dice
«Ese comprobante ya salió de la app.» y no deja otro renglón en el historial.
"""

import functools

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

import archivos
from compras import cuadre, pedidos
from compras.models import (
    CfdiRelacionado,
    Comprobante,
    ComprobanteSacado,
    DocumentoPagado,
    Pedido,
    Proveedor,
    RenglonDeTransferencia,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from cuentas import historial
from cuentas.fechas import fecha
from cuentas.listas import en_lista

# Lo más que lleva el motivo: el de `ComprobanteSacado`.
TOPE_DEL_MOTIVO = ComprobanteSacado._meta.get_field("motivo").max_length

SIN_MOTIVO = "Escribe el motivo."
YA_SALIO = "Ese comprobante ya salió de la app."


class SacarRechazado(Exception):
    """No se saca; el mensaje es para quien lo intentó."""


class YaSalio(Exception):
    """El comprobante ya no está en la app: otro lo sacó, o es el segundo envío."""

    def __init__(self):
        super().__init__(YA_SALIO)


@transaction.atomic
def sacar(quien, comprobante: Comprobante, motivo: str) -> ComprobanteSacado:
    """Saca `comprobante` de la app (ver arriba), con `motivo`, a nombre de `quien`: queda en
    `ComprobanteSacado` y en el historial de cambios, y su XML se borra del bucket al confirmarse.
    `SacarRechazado`, sin cambiar nada, si el motivo viene vacío o pasa de `TOPE_DEL_MOTIVO`, si
    es una factura ligada o que algún pago nombra, o si sacarlo cambiaría lo facturado o lo pagado
    de algún pedido. `YaSalio` si ya no está, también si salió mientras se esperaba su candado."""
    motivo = _motivo(motivo)
    tomados = _pedidos_que_relaciona(comprobante.pk)
    for pedido in Pedido.objects.filter(pk__in=tomados).order_by("pk"):
        pedidos.bloquear(pedido)
    tomado = Comprobante.objects.select_for_update(of=("self",)).filter(pk=comprobante.pk).first()
    if tomado is None:
        raise YaSalio
    es_factura = tomado.tipo == TipoDeComprobante.FACTURA
    if es_factura and tomado.situacion == SituacionDeLaFactura.LIGADA:
        raise SacarRechazado(_ligada(tomado))
    if RenglonDeTransferencia.objects.filter(factura=tomado).exists():
        raise SacarRechazado(
            f"La factura {tomado.folio_mostrado} tiene pagos registrados que la nombran: no sale "
            "de la app."
        )
    _borrar_si_no_mueve_a_ningun_pedido(tomado, tomados)
    sacado, _ = ComprobanteSacado.objects.update_or_create(
        uuid=tomado.uuid,
        defaults={"motivo": motivo, "sacado_por": quien, "sacado_en": timezone.now()},
    )
    historial.registrar(
        quien,
        f"Sacó de la app {cual(tomado)} de {_emisor(tomado)} (UUID {tomado.uuid}): "
        f"{_con_punto(motivo)}",
        detalle={"uuid": tomado.uuid, "motivo": motivo},
    )
    return sacado


def _motivo(motivo: str) -> str:
    """El motivo sin espacios a los lados; `SacarRechazado` si queda vacío o es muy largo."""
    motivo = (motivo or "").strip()
    if not motivo:
        raise SacarRechazado(SIN_MOTIVO)
    if len(motivo) > TOPE_DEL_MOTIVO:
        raise SacarRechazado(
            f"El motivo lleva a lo más {TOPE_DEL_MOTIVO} caracteres y este trae {len(motivo)}."
        )
    return motivo


def _ligada(factura: Comprobante) -> str:
    """Por qué no se saca una factura ligada. Nombra su pedido: el administrador lo abre en
    «Pedidos por facturar» aunque no tenga rol en su obra (`acceso.LIGAR_AL_PEDIDO`)."""
    return (
        f"La factura {factura.folio_mostrado} está ligada al {_pedido(factura.pedido_id)}: "
        "deslígala antes, en «Pedidos por facturar»."
    )


def _borrar_si_no_mueve_a_ningun_pedido(comprobante: Comprobante, tomados: set[int]) -> None:
    """Borra `comprobante` (una factura sin ligar, un egreso o un complemento de pago) dentro de
    un savepoint y, si con eso cambia lo facturado o lo pagado de algún pedido de los que depende
    (los `tomados` y los de `_pedidos_que_relaciona` ya con él tomado), lo deshace y lo rechaza
    (`SacarRechazado`)."""
    suyos = sorted(tomados | _pedidos_que_relaciona(comprobante.pk))
    facturado, pagado = cuadre.facturado(suyos), cuadre.pagos_de_varios(suyos)
    with transaction.atomic():  # el savepoint: el rechazo lo deshace
        _borrar(comprobante)
        queda_facturado, queda_pagado = cuadre.facturado(suyos), cuadre.pagos_de_varios(suyos)
        for pk in suyos:
            if facturado.get(pk, 0) != queda_facturado.get(pk, 0):
                raise SacarRechazado(_mueve_lo_facturado(comprobante, _pedido(pk)))
            se_van = _facturas_con_pagos(pagado, pk) - _facturas_con_pagos(queda_pagado, pk)
            if se_van:
                raise SacarRechazado(_mueve_lo_pagado(_pedido(pk), se_van))


def _facturas_con_pagos(pagado: dict[int, cuadre.Pagado], pk: int) -> set[int]:
    """Los pk de las facturas cuyos pagos cuentan en el pedido `pk`, en `pagado`
    (`cuadre.pagos_de_varios`)."""
    return set(pagado[pk].por_factura) if pk in pagado else set()


def _pedido(pk: int) -> Pedido:
    """El pedido `pk`, con lo que lleva su folio."""
    return Pedido.objects.select_related("empresa").get(pk=pk)


def _mueve_lo_facturado(comprobante: Comprobante, pedido: Pedido) -> str:
    """Por qué no se saca el que cambiaría lo facturado de `pedido`, y qué hacer antes."""
    if comprobante.tipo == TipoDeComprobante.FACTURA:
        return (
            f"Sacarla cambiaría lo facturado del {pedido}: desliga antes la factura de ese "
            "pedido que un egreso relaciona junto con ella."
        )
    return f"Sacarlo cambiaría lo facturado del {pedido}: desliga antes la factura que acredita."


def _mueve_lo_pagado(pedido: Pedido, se_van: set[int]) -> str:
    """Por qué no se saca la factura que sustituye a las de `se_van` (sus pk): sin ella vuelven a
    contar, y sus pagos, que se quedaron en `pedido`, se irían con ellas."""
    folios = [
        factura.folio_mostrado
        for factura in Comprobante.objects.filter(pk__in=se_van).order_by("fecha_emision", "pk")
    ]
    if len(folios) == 1:
        vuelven = f"la factura {folios[0]}, a la que sustituye, volvería a contar y se llevaría"
    else:
        vuelven = (
            f"las facturas {en_lista(folios)}, a las que sustituye, volverían a contar y se "
            "llevarían"
        )
    return f"Sacarla cambiaría lo pagado del {pedido}: {vuelven} sus pagos."


def _borrar(comprobante: Comprobante) -> None:
    """Borra su fila, con lo suyo en cascada, y su XML del bucket al confirmarse."""
    Comprobante.objects.filter(pk=comprobante.pk).delete()
    if comprobante.xml:
        transaction.on_commit(functools.partial(archivos.borrar, comprobante.xml))


def _pedidos_que_relaciona(pk: int) -> set[int]:
    """Los pk de los pedidos de los que depende lo que cambia al sacar el comprobante `pk`: de un
    egreso o un complemento de pago, los de las facturas ligadas que relacionan él y los egresos
    de su cadena de sustituciones, en los dos sentidos (`_su_cadena`); de una factura, el suyo, si
    está ligada, los de las facturas ligadas que relacionan los egresos que la relacionan a ella
    y sus cadenas (de que ella esté en la app depende que esos egresos resten), y los de las
    facturas a las que sustituye (`_pedidos_de_las_que_sustituye`). Vacío si ya no está."""
    leido = Comprobante.objects.filter(pk=pk).values("uuid", "tipo", "pedido").first()
    if leido is None:
        return set()
    if leido["tipo"] == TipoDeComprobante.FACTURA:
        la_relacionan = set(
            CfdiRelacionado.objects.filter(
                uuid=leido["uuid"], comprobante__tipo=TipoDeComprobante.EGRESO
            ).values_list("comprobante__uuid", flat=True)
        )
        return (
            ({leido["pedido"]} - {None})
            | _pedidos_de_lo_que_relacionan(_su_cadena(la_relacionan))
            | _pedidos_de_las_que_sustituye(pk)
        )
    return _pedidos_de_lo_que_relacionan(_su_cadena({leido["uuid"]}))


def _pedidos_de_las_que_sustituye(pk: int) -> set[int]:
    """Los pk de los pedidos de las facturas que la factura `pk` relaciona con `SUSTITUCION`: el
    de su liga o, sin ella, el último que tuvo (`Comprobante.ultimo_pedido`), donde se quedan los
    pagos de una desligada que ya no cuenta, y no cuenta porque `pk` está en la app. La ligada sí
    cuenta mientras `pk` siga por ligar: su pedido va para esperar a quien la esté desligando."""
    sustituye = CfdiRelacionado.objects.filter(
        comprobante=pk, tipo_relacion=cuadre.SUSTITUCION
    ).values("uuid")
    pedidos_de_cada_una = Comprobante.objects.filter(
        uuid__in=sustituye, tipo=TipoDeComprobante.FACTURA
    ).values_list("pedido", "ultimo_pedido")
    return {de_su_liga or ultimo for de_su_liga, ultimo in pedidos_de_cada_una} - {None}


def _pedidos_de_lo_que_relacionan(cadena: set[str]) -> set[int]:
    """Los pk de los pedidos de las facturas ligadas que relacionan los comprobantes con los UUID
    de `cadena`, con cualquier relación o como documentos pagados."""
    if not cadena:
        return set()
    relacionadas = set(
        CfdiRelacionado.objects.filter(comprobante__uuid__in=cadena).values_list("uuid", flat=True)
    ) | set(
        DocumentoPagado.objects.filter(comprobante__uuid__in=cadena).values_list(
            "uuid_factura", flat=True
        )
    )
    return set(
        Comprobante.objects.filter(
            uuid__in=relacionadas,
            tipo=TipoDeComprobante.FACTURA,
            situacion=SituacionDeLaFactura.LIGADA,
        ).values_list("pedido", flat=True)
    )


def _su_cadena(uuids: set[str]) -> set[str]:
    """`uuids` y los UUID de los egresos de sus cadenas de sustituciones: los que los sustituyen,
    a los que sustituyen, y así en los dos sentidos, sin volver a uno ya visto (lo que relacionan
    llega de fuera y puede dar la vuelta). Una consulta por eslabón."""
    vistos = sin_leer = set(uuids)
    while sin_leer:
        pares = CfdiRelacionado.objects.filter(
            Q(comprobante__uuid__in=sin_leer) | Q(uuid__in=sin_leer),
            tipo_relacion=cuadre.SUSTITUCION,
            comprobante__tipo=TipoDeComprobante.EGRESO,
        ).values_list("comprobante__uuid", "uuid")
        sin_leer = {u for par in pares for u in par} - vistos
        vistos = vistos | sin_leer
    return vistos


def cual(comprobante: Comprobante) -> str:
    """«la factura A1», «el egreso E1», «el complemento de pago P1»."""
    articulo = "la" if comprobante.tipo == TipoDeComprobante.FACTURA else "el"
    return f"{articulo} {comprobante.get_tipo_display().lower()} {comprobante.folio_mostrado}"


def _emisor(comprobante: Comprobante) -> str:
    """El nombre del proveedor que lo emitió, como está registrado; el del CFDI si no lo está."""
    registrado = (
        Proveedor.objects.filter(rfc=comprobante.rfc_emisor)
        .values_list("nombre", flat=True)
        .first()
    )
    return registrado or comprobante.nombre_emisor


def _con_punto(texto: str) -> str:
    """El texto con su punto final, si no termina ya en uno («.», «?», «!», «…»)."""
    return texto if texto.endswith((".", "?", "!", "…")) else f"{texto}."


def sacado(uuid: str) -> ComprobanteSacado | None:
    """El registro del comprobante con `uuid` (se compara en mayúsculas, como se guarda) si el
    administrador lo sacó de la app; None si no."""
    return ComprobanteSacado.objects.filter(uuid=uuid.upper()).first()


def rechazo_del_script(sacado: ComprobanteSacado) -> str:
    """Lo que se le contesta al script que reenvía uno sacado: «Lo sacó el administrador el
    21/12/2026: El proveedor dice que no la timbró.», con el día en que se sacó."""
    return f"Lo sacó el administrador el {fecha(sacado.sacado_en)}: {_con_punto(sacado.motivo)}"


def volvio_a_entrar(quien, sacado: ComprobanteSacado, comprobante: Comprobante) -> None:
    """`comprobante`, que el administrador había sacado (`sacado`), se volvió a subir a mano:
    sale del registro de los sacados y queda en el historial de cambios, a nombre de `quien`. Lo
    llama la subida, dentro de su transacción."""
    sacado.delete()
    historial.registrar(
        quien,
        f"Volvió a entrar el comprobante {comprobante.folio_mostrado} de {_emisor(comprobante)} "
        f"(UUID {comprobante.uuid}) que se había sacado.",
        detalle={"uuid": comprobante.uuid, "comprobante": comprobante.pk},
    )

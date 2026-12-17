"""Proveedores: empresas que venden material. No entran a la app; compras los da de alta.

    dar_de_alta(quien, nombre, correo="", rfc="") -> Proveedor
    cambiar(quien, proveedor, nombre, correo="", rfc="", confirmado=False) -> int | None
                                               # en el historial de cambios; si cambia o quita el
                                               # RFC de un validado, cuántos comprobantes salieron
                                               # de la app (`PideConfirmar` sin `confirmado`)
    todos() -> QuerySet[Proveedor]             # por nombre
    buscar(nombre) -> Proveedor | None         # sin distinguir mayúsculas ni espacios de más
    obtener_o_dar_de_alta(quien, nombre)       # para las compras previas (#43)
    comprobantes(proveedor=None) -> QuerySet[Comprobante]  # los de los proveedores (o de uno):
                                               # los que muestra la bandeja de facturas
    validar(quien, proveedor) -> bool          # en el historial de cambios; False si ya lo estaba
    quitar_la_validacion(quien, proveedor) -> int | None  # en el historial de cambios; cuántos
                                               # comprobantes salieron de la app; None si ya no
                                               # estaba validado
    pares_permitidos() -> list[(rfc_empresa, rfc_proveedor)]  # la regla del ADR 0033, por orden
    permite(rfc_empresa, rfc_emisor) -> bool   # la misma regla, para un par
    bloquear_por_rfc(rfcs)                     # los proveedores de esos RFC, con su candado,
                                               # para la subida (ver «Candados»)
    por_validar() -> QuerySet[Proveedor]       # con RFC y algún pedido emitido, sin validar
    pedidos_emitidos() -> QuerySet[Pedido]     # los que le llegaron al proveedor (con fecha de
                                               # emisión): los que cuenta la regla
    sin_comprobantes(empresa, obras=None) -> QuerySet[Proveedor]  # con pedidos emitidos de
                                               # `empresa` (en `obras`) que la regla no deja
                                               # llegar: sin RFC o sin validar, por nombre
    salieron_de_la_app(cuantos) -> str         # «salieron de la app 4 comprobantes»: el mismo
                                               # texto en el historial y en los mensajes

Son de todas las obras: quién los da de alta y los edita lo decide la vista
(`compras.acceso.exigir_proveedores`: quien edita pedidos en alguna obra y el administrador). El
nombre es único sin distinguir mayúsculas. El RFC es opcional (sin él es que no factura); se
guarda en mayúsculas y sin espacios, con la forma del SAT, y no lo comparten dos.
El proveedor de un comprobante no se guarda: es el que tiene el RFC de su emisor
(`comprobantes`). Mientras tenga facturas ligadas a sus pedidos, su RFC no se cambia ni se quita;
sin ellas, cambiarlo o quitarlo a uno validado le quita la validación y sus comprobantes salen de
la app (facturas, egresos y complementos de pago), así que no se guarda sin confirmarlo
(`PideConfirmar`).

La regla del ADR 0033 vive solo aquí (`pares_permitidos`, `permite`; la única excepción es la
consulta propia de la migración de la purga): de un emisor llegan comprobantes a una empresa si es
un proveedor validado, con RFC, al que esa empresa le emitió algún pedido. Cuenta el pedido con
fecha de emisión (`Pedido.emitido_en`, que solo llena `compras.pedidos` al emitirlo): el
emitido, el cerrado y el cancelado después de emitirse; no el por autorizar, el rechazado ni el que
se canceló estando por autorizar, que nunca le llegaron al proveedor. Los RFC se comparan limpios
(`compras.rfc.limpio`) y la respuesta es la de ese momento: validar a un proveedor o emitirle su
primer pedido la cambia al instante.

Un proveedor está validado si tiene fecha de validación (`validado_en`); `validado_por` queda
vacío en los que validó la migración del despliegue. Validar pide RFC (sin él no hay con qué
reconocer sus comprobantes) y no revisa permisos: quién puede hacerlo lo decide la vista.

Sin validación, lo del proveedor sale de la app: quitársela borra sus comprobantes (los de su RFC,
de todas las empresas) de la base, con sus conceptos, relacionados y documentos pagados, y sus XML
del bucket al confirmarse la transacción (`_sacar_de_la_app`, lo único que borra comprobantes
fuera de la purga del despliegue). Si el bucket falla, queda el aviso en la bitácora y las filas no
vuelven: un XML sin fila no lo lee nadie. Mientras tenga facturas ligadas no se le quita, para no
mover el cuadre, lo por pagar ni los pagos de sus pedidos.

Candados (ADR 0010): la fila del proveedor la bloquea solo este module, con `FOR NO KEY UPDATE`
(`_bloquear`), que no frena las altas con llave al proveedor (un pedido nuevo para él no espera).
La toman validar, quitar la validación y cambiar el proveedor, antes que sus facturas
(`_bloquear_sus_facturas`); la subida de comprobantes, la de los proveedores de sus emisores, de
una vez y por pk (`bloquear_por_rfc`), antes de guardar el primero.
"""

import functools

from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

import archivos
from compras import rfc as rfc_
from compras.models import (
    Comprobante,
    Pedido,
    Proveedor,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from cuentas import historial


class ProveedorRechazado(Exception):
    """El mensaje es para quien lo intentó; `campo`, el dato que lo causó («nombre» o «rfc»)."""

    def __init__(self, mensaje: str, *, campo: str = "nombre"):
        super().__init__(mensaje)
        self.campo = campo


@transaction.atomic
def dar_de_alta(quien, nombre: str, *, correo: str = "", rfc: str = "") -> Proveedor:
    nombre = _validar(nombre)
    return Proveedor.objects.create(
        nombre=nombre,
        correo=(correo or "").strip(),
        rfc=_validar_rfc(rfc),
        dado_de_alta_por=quien,
    )


class PideConfirmar(Exception):
    """Cambiar o quitar el RFC de un proveedor validado le quita la validación y saca de la app
    sus comprobantes: no se guarda hasta que quien lo cambia lo confirma. `saldrian`: cuántos
    comprobantes saldrían, al momento."""

    def __init__(self, saldrian: int):
        super().__init__(f"Pierde la validación y saldrían de la app {saldrian} comprobantes.")
        self.saldrian = saldrian


@transaction.atomic
def cambiar(
    quien,
    proveedor: Proveedor,
    nombre: str,
    *,
    correo: str = "",
    rfc: str = "",
    confirmado: bool = False,
) -> int | None:
    """Guarda el nombre, el correo y el RFC de `proveedor`, con su renglón en el historial. Si
    estaba validado y el RFC cambia o se quita, pierde la validación y sus comprobantes (los del
    RFC anterior) salen de la app (`_sacar_de_la_app`), con otro renglón que dice cuántos; sin
    `confirmado`, `PideConfirmar` sin cambiar nada. Devuelve cuántos salieron si perdió la
    validación; None si no. `ProveedorRechazado` si el RFC cambia o se quita y tiene facturas
    ligadas a sus pedidos (sacarlas movería su cuadre, lo por pagar y sus pagos), antes que
    `PideConfirmar`.

    Toma el proveedor (ADR 0010) y lo lee como está; si el RFC cambia, toma luego sus facturas y
    con ellas tomadas cuenta las ligadas: una que se liga a la vez ya se lee ligada, y una subida
    que espera al proveedor ya no encuentra su RFC anterior."""
    nombre = _validar(nombre, salvo=proveedor)
    rfc = _validar_rfc(rfc, salvo=proveedor)
    tomado = _bloquear(proveedor)
    anterior = tomado.rfc
    salieron = None
    if anterior and rfc != anterior:  # sin RFC no tenía comprobantes
        _rechazar_con_ligadas(tomado, _bloquear_sus_facturas(tomado))
        if tomado.validado:
            if not confirmado:
                raise PideConfirmar(comprobantes(tomado).count())
            salieron = _sacar_de_la_app(tomado)
    proveedor.nombre = nombre
    proveedor.correo = (correo or "").strip()
    proveedor.rfc = rfc
    campos = ["nombre", "correo", "rfc"]
    if salieron is not None:
        proveedor.validado_en = proveedor.validado_por = None
        campos += ["validado_en", "validado_por"]
    proveedor.save(update_fields=campos)
    con_rfc = f" (RFC {rfc})" if rfc else ""
    historial.registrar(quien, f"Cambió el proveedor «{proveedor}»{con_rfc}.")
    if salieron is not None:
        if rfc:
            al_cambiarlo = f"al cambiar su RFC de {anterior} a {rfc}"
        else:
            al_cambiarlo = f"al quitarle su RFC {anterior}"
        historial.registrar(
            quien,
            f"El proveedor «{proveedor}» perdió la validación {al_cambiarlo}: "
            f"{salieron_de_la_app(salieron)}.",
        )
    return salieron


def todos() -> QuerySet[Proveedor]:
    return Proveedor.objects.order_by("nombre", "pk")


def buscar(nombre: str) -> Proveedor | None:
    return Proveedor.objects.filter(nombre__iexact=_limpio(nombre)).first()


def obtener_o_dar_de_alta(quien, nombre: str) -> Proveedor:
    return buscar(nombre) or dar_de_alta(quien, nombre)


def comprobantes(proveedor: Proveedor | None = None) -> QuerySet[Comprobante]:
    """Los comprobantes de los proveedores con RFC, o solo los de `proveedor`, de cualquier
    empresa: los del RFC que tiene guardado su proveedor. Ninguno de uno sin RFC. En la bandeja
    de facturas, el administrador ve estos (`compras.bandeja.visibles`): con la regla del ADR
    0033, todos los que la app guarda."""
    con_rfc = Proveedor.objects.exclude(rfc="")
    if proveedor is not None:
        con_rfc = con_rfc.filter(pk=proveedor.pk)
    return Comprobante.objects.filter(rfc_emisor__in=con_rfc.values("rfc"))


@transaction.atomic
def validar(quien, proveedor: Proveedor) -> bool:
    """`quien` valida a `proveedor` para todas las empresas: queda la fecha de ahora y `quien`,
    y un renglón en el historial a su nombre. True si lo validó; validar a uno ya validado no
    cambia nada (ni la fecha, ni quién, ni el historial) y da False. `ProveedorRechazado`, del
    campo del RFC, si no tiene RFC. `proveedor` queda con su validación como está en la base."""
    tomado = _bloquear(proveedor)
    if tomado.validado:
        proveedor.validado_en, proveedor.validado_por = tomado.validado_en, tomado.validado_por
        return False
    if not tomado.rfc:
        raise ProveedorRechazado(
            f"Para validar al proveedor «{tomado}» primero captura su RFC: sin RFC no hay con qué "
            "reconocer sus comprobantes.",
            campo="rfc",
        )
    proveedor.validado_en, proveedor.validado_por = timezone.now(), quien
    proveedor.save(update_fields=["validado_en", "validado_por"])
    historial.registrar(quien, f"Validó al proveedor «{tomado}» (RFC {tomado.rfc}).")
    return True


@transaction.atomic
def quitar_la_validacion(quien, proveedor: Proveedor) -> int | None:
    """`quien` le quita la validación a `proveedor`: queda sin validar y sus comprobantes (los
    de su RFC: facturas, egresos y complementos de pago, de todas las empresas) salen de la app
    (`_sacar_de_la_app`), con un renglón en el historial a su nombre que dice cuántos. Devuelve
    cuántos salieron; None, sin cambiar nada, si ya no estaba validado (lo quitó alguien más, o es
    un segundo envío). `ProveedorRechazado` si alguna de sus facturas está ligada a un pedido:
    sacarla movería el cuadre, lo por pagar y los pagos. No revisa permisos: quién puede hacerlo lo
    decide la vista. `proveedor` queda con su validación como está en la base.

    Toma el proveedor y luego sus facturas (ADR 0010), y con ellas tomadas cuenta las ligadas: una
    que se liga a la vez ya se lee ligada, y una subida que espera al proveedor ya no lo encuentra
    validado."""
    tomado = _bloquear(proveedor)
    proveedor.validado_en, proveedor.validado_por = tomado.validado_en, tomado.validado_por
    if not tomado.validado:
        return None
    if ligadas := _ligadas(_bloquear_sus_facturas(tomado)):
        raise ProveedorRechazado(
            f"El proveedor «{tomado}» tiene {ligadas} a sus pedidos: no se le puede quitar la "
            "validación. Desliga antes las ligadas desde «Ligar facturas al pedido» de su pedido."
        )
    salieron = _sacar_de_la_app(tomado)
    proveedor.validado_en = proveedor.validado_por = None
    proveedor.save(update_fields=["validado_en", "validado_por"])
    historial.registrar(
        quien,
        f"Quitó la validación al proveedor «{tomado}» (RFC {tomado.rfc}): "
        f"{salieron_de_la_app(salieron)}.",
    )
    return salieron


def pares_permitidos() -> list[tuple[str, str]]:
    """Los pares (RFC de la empresa, RFC del proveedor) de los que llegan comprobantes: cada
    proveedor validado con RFC y cada empresa que le emitió algún pedido. Cada par una vez, por
    orden."""
    pares = _pedidos_que_permiten().values_list("empresa__rfc", "proveedor__rfc")
    return sorted(set(pares.order_by()))


def permite(rfc_empresa: str, rfc_emisor: str) -> bool:
    """¿Llegan a la empresa de `rfc_empresa` los comprobantes del emisor `rfc_emisor`? Lo mismo
    que preguntar si el par está en `pares_permitidos`, con los RFC limpios."""
    rfc_empresa, rfc_emisor = rfc_.limpio(rfc_empresa), rfc_.limpio(rfc_emisor)
    if not rfc_empresa or not rfc_emisor:
        return False
    return (
        _pedidos_que_permiten().filter(empresa__rfc=rfc_empresa, proveedor__rfc=rfc_emisor).exists()
    )


def bloquear_por_rfc(rfcs) -> None:
    """Toma, de una vez y por pk, a los proveedores con alguno de `rfcs` (se comparan limpios),
    hasta que termine la transacción de quien llama: la subida, antes de guardar el primero de sus
    comprobantes, para preguntar `permite` con ellos tomados. Mientras tanto nadie los valida,
    les quita la validación ni les cambia el RFC, y quien lo hacía ya terminó: lo que entra es de
    un proveedor validado que se queda así, y lo que sale ya no entra. Dos subidas con los mismos
    proveedores, en cualquier orden, se forman en fila sin interbloquearse."""
    limpios = {rfc_.limpio(rfc) for rfc in rfcs} - {""}
    list(
        Proveedor.objects.select_for_update(no_key=True, of=("self",))
        .filter(rfc__in=limpios)
        .order_by("pk")
    )


def por_validar() -> QuerySet[Proveedor]:
    """Los proveedores con RFC y algún pedido emitido (de cualquier empresa) que no están
    validados, por nombre: de ellos llegarían comprobantes en cuanto se validen."""
    con_pedido = pedidos_emitidos().values("proveedor")
    return todos().filter(validado_en=None, pk__in=con_pedido).exclude(rfc="")


def sin_comprobantes(empresa, obras: QuerySet | None = None) -> QuerySet[Proveedor]:
    """Los proveedores a los que `empresa` les emitió algún pedido (en alguna de `obras`, o en
    cualquier obra si es None) y de los que no le llegan comprobantes: les falta el RFC o la
    validación. Por nombre. Es lo contrario de `pares_permitidos` para esos pedidos: uno con RFC
    y validado no sale."""
    pedidos = pedidos_emitidos().filter(empresa=empresa)
    if obras is not None:
        pedidos = pedidos.filter(obra__in=obras)
    sin_pasar = Q(validado_en=None) | Q(rfc="")
    return todos().filter(sin_pasar, pk__in=pedidos.values("proveedor"))


def pedidos_emitidos() -> QuerySet[Pedido]:
    """Los pedidos que le llegaron al proveedor: los que tienen fecha de emisión."""
    return Pedido.objects.exclude(emitido_en=None)


def _pedidos_que_permiten() -> QuerySet[Pedido]:
    """Los pedidos emitidos de los proveedores validados con RFC: cada uno permite su par."""
    return pedidos_emitidos().exclude(proveedor__validado_en=None).exclude(proveedor__rfc="")


def _limpio(nombre: str) -> str:
    return " ".join((nombre or "").split())


def _validar(nombre: str, *, salvo: Proveedor | None = None) -> str:
    nombre = _limpio(nombre)
    if not nombre:
        raise ProveedorRechazado("Escribe el nombre del proveedor.")
    otro = buscar(nombre)
    if otro is not None and otro != salvo:
        raise ProveedorRechazado(f"El proveedor «{otro}» ya existe.")
    return nombre


def _ligadas(suyas: list[Comprobante]) -> str:
    """Cuántas de `suyas`, las facturas de un proveedor, están ligadas a un pedido: «1 factura
    ligada», «2 facturas ligadas»; "" si ninguna."""
    ligadas = sum(f.situacion == SituacionDeLaFactura.LIGADA for f in suyas)
    if not ligadas:
        return ""
    return "1 factura ligada" if ligadas == 1 else f"{ligadas} facturas ligadas"


def _rechazar_con_ligadas(proveedor: Proveedor, suyas: list[Comprobante]) -> None:
    """`ProveedorRechazado` si alguna de `suyas`, las facturas de `proveedor`, está ligada a un
    pedido."""
    if las_ligadas := _ligadas(suyas):
        raise ProveedorRechazado(
            f"El proveedor «{proveedor}» tiene {las_ligadas} a sus pedidos: su RFC no se cambia "
            "ni se quita. "
            "Desliga antes las ligadas desde «Ligar facturas al pedido» de su pedido, o da de alta "
            "otro proveedor para el RFC nuevo.",
            campo="rfc",
        )


def _bloquear(proveedor: Proveedor) -> Proveedor:
    """`proveedor`, releído con su candado (ADR 0010): `FOR NO KEY UPDATE`, solo su fila. Espera a
    quien lo valida, le quita la validación, le cambia el RFC o sube comprobantes de su RFC, pero
    no frena las altas con llave a él (un pedido nuevo)."""
    return Proveedor.objects.select_for_update(no_key=True, of=("self",)).get(pk=proveedor.pk)


def _sacar_de_la_app(proveedor: Proveedor) -> int:
    """Borra los comprobantes del RFC de `proveedor` (de cualquier tipo y empresa), con sus
    conceptos, impuestos, relacionados y documentos pagados en cascada, y, al confirmarse la
    transacción, sus XML del bucket, uno por uno (`archivos.borrar`: si uno falla, deja el aviso y
    sigue con los demás). Cuántos borró. Lo que otro comprobante relaciona por UUID no se toca: un
    egreso de otro proveedor que relaciona una de estas facturas se queda.

    Vive aquí y no en `compras.facturas`, como proponía la spec #110: este module no importa
    `compras.facturas` (ADR 0010, enmienda del 2026-11-14; ADR 0033). La purga del despliegue
    repite este borrado con sus modelos históricos (migración 0038)."""
    suyos = Comprobante.objects.filter(rfc_emisor=proveedor.rfc)
    claves = dict(suyos.values_list("pk", "xml"))
    Comprobante.objects.filter(pk__in=claves).delete()
    for clave in filter(None, claves.values()):
        transaction.on_commit(functools.partial(archivos.borrar, clave))
    return len(claves)


def salieron_de_la_app(cuantos: int) -> str:
    """«salieron de la app 4 comprobantes», «salió de la app 1 comprobante»."""
    if cuantos == 1:
        return "salió de la app 1 comprobante"
    return f"salieron de la app {cuantos} comprobantes"


def _bloquear_sus_facturas(proveedor: Proveedor) -> list[Comprobante]:
    """Las facturas del RFC de `proveedor`, de cualquier empresa y situación, con su candado, por
    pk (ADR 0010): mientras tanto ninguna se liga (`facturas.ligar` espera la factura) y una que
    se estaba ligando ya se lee ligada. No toca un pedido."""
    return list(
        Comprobante.objects.select_for_update(of=("self",))
        .filter(rfc_emisor=proveedor.rfc, tipo=TipoDeComprobante.FACTURA)
        .order_by("pk")
    )


def _validar_rfc(rfc: str, *, salvo: Proveedor | None = None) -> str:
    """El RFC limpio, o "" si no trae: sin él es que no factura."""
    rfc = rfc_.limpio(rfc)
    if not rfc:
        return ""
    if not rfc_.tiene_la_forma(rfc):
        raise ProveedorRechazado(rfc_.SIN_LA_FORMA.format(rfc), campo="rfc")
    otros = Proveedor.objects.exclude(pk=salvo.pk) if salvo else Proveedor.objects.all()
    otro = otros.filter(rfc=rfc).first()
    if otro is not None:
        raise ProveedorRechazado(f"El RFC {rfc} ya es del proveedor «{otro}».", campo="rfc")
    return rfc

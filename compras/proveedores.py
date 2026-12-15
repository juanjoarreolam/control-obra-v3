"""Proveedores: empresas que venden material. No entran a la app; compras los da de alta.

    dar_de_alta(quien, nombre, correo="", rfc="") -> Proveedor
    cambiar(quien, proveedor, nombre, correo="", rfc="") -> {TipoDeComprobante: int}
                                               # en el historial de cambios; cuántos comprobantes
                                               # de cada tipo dejan de mostrarse
    todos() -> QuerySet[Proveedor]             # por nombre
    buscar(nombre) -> Proveedor | None         # sin distinguir mayúsculas ni espacios de más
    obtener_o_dar_de_alta(quien, nombre)       # para las compras previas (#43)
    sin_rfc(nombre) -> Proveedor | None        # el de ese nombre, si aún no tiene RFC
    ponerle_el_rfc(quien, proveedor, rfc)      # el de un emisor sin registrar: un `cambiar`
    comprobantes(proveedor=None) -> QuerySet[Comprobante]  # los de los proveedores (o de uno):
                                               # los que muestra la bandeja de facturas
    validar(quien, proveedor) -> bool          # en el historial de cambios; False si ya lo estaba
    pares_permitidos() -> list[(rfc_empresa, rfc_proveedor)]  # la regla del ADR 0033, por orden
    permite(rfc_empresa, rfc_emisor) -> bool   # la misma regla, para un par
    por_validar() -> QuerySet[Proveedor]       # con RFC y algún pedido emitido, sin validar
    sin_comprobantes(empresa, obras=None) -> QuerySet[Proveedor]  # con pedidos emitidos de
                                               # `empresa` (en `obras`) que la regla no deja
                                               # llegar: sin RFC o sin validar, por nombre

Son de todas las obras: quién los da de alta y los edita lo decide la vista
(`compras.acceso.exigir_proveedores`: quien edita pedidos en alguna obra y el administrador, que
desde la bandeja de facturas registra un emisor o le pone su RFC al proveedor sin RFC de su
nombre). El nombre es único sin distinguir mayúsculas. El RFC es opcional (sin él es que no
factura); se guarda en mayúsculas y sin espacios, con la forma del SAT, y no lo comparten dos.
El proveedor de un comprobante no se guarda: es el que tiene el RFC de su emisor
(`comprobantes`). Mientras tenga facturas ligadas a sus pedidos, su RFC no se cambia ni se quita;
sin ellas, sus comprobantes (facturas, egresos y complementos de pago) dejan de mostrarse en la
bandeja de facturas.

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
"""

from django.db import transaction
from django.db.models import Count, Q, QuerySet
from django.utils import timezone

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


@transaction.atomic
def cambiar(
    quien, proveedor: Proveedor, nombre: str, *, correo: str = "", rfc: str = ""
) -> dict[TipoDeComprobante, int]:
    """Devuelve cuántos comprobantes de su RFC anterior dejan de mostrarse en la bandeja de
    facturas, por tipo (los tres tipos, en el orden de `TipoDeComprobante`): todo en 0 si el RFC
    se queda. `ProveedorRechazado` si el RFC cambia o se quita y tiene facturas ligadas a sus
    pedidos: seguirían contando en su cuadre sin mostrarse ni poderse desligar."""
    nombre = _validar(nombre, salvo=proveedor)
    rfc = _validar_rfc(rfc, salvo=proveedor)
    ocultos = dict.fromkeys(TipoDeComprobante, 0)
    if proveedor.rfc and rfc != proveedor.rfc:  # sin RFC no tenía comprobantes
        # Con el candado de sus facturas: una que se liga a la vez no pasa entre revisar las
        # ligadas, contar y guardar el RFC.
        _rechazar_con_ligadas(proveedor, _bloquear_sus_facturas(proveedor))
        ocultos |= _mostrados_por_tipo(proveedor)
    proveedor.nombre = nombre
    proveedor.correo = (correo or "").strip()
    proveedor.rfc = rfc
    proveedor.save(update_fields=["nombre", "correo", "rfc"])
    con_rfc = f" (RFC {rfc})" if rfc else ""
    historial.registrar(quien, f"Cambió el proveedor «{proveedor}»{con_rfc}.")
    return ocultos


def todos() -> QuerySet[Proveedor]:
    return Proveedor.objects.order_by("nombre", "pk")


def buscar(nombre: str) -> Proveedor | None:
    return Proveedor.objects.filter(nombre__iexact=_limpio(nombre)).first()


def obtener_o_dar_de_alta(quien, nombre: str) -> Proveedor:
    return buscar(nombre) or dar_de_alta(quien, nombre)


def sin_rfc(nombre: str) -> Proveedor | None:
    """El proveedor de ese nombre, si aún no tiene RFC: al registrar un emisor con su nombre se le
    ofrece ponerle el del emisor en lugar de dar de alta otro."""
    proveedor = buscar(nombre)
    return proveedor if proveedor is not None and not proveedor.rfc else None


def ponerle_el_rfc(quien, proveedor: Proveedor, rfc: str) -> None:
    """El RFC de un emisor para un proveedor que no lo tenía; el nombre y el correo, como están.
    Es una edición más (`cambiar`)."""
    cambiar(quien, proveedor, proveedor.nombre, correo=proveedor.correo, rfc=rfc)


def comprobantes(proveedor: Proveedor | None = None) -> QuerySet[Comprobante]:
    """Los comprobantes de los proveedores registrados, o solo los de `proveedor`, de cualquier
    empresa: los del RFC que tiene guardado su proveedor. Ninguno de uno sin RFC. En la bandeja
    de facturas, el administrador ve estos (`compras.bandeja.mostrados`)."""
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
    tomado = Proveedor.objects.select_for_update(no_key=True, of=("self",)).get(pk=proveedor.pk)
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


def por_validar() -> QuerySet[Proveedor]:
    """Los proveedores con RFC y algún pedido emitido (de cualquier empresa) que no están
    validados, por nombre: de ellos llegarían comprobantes en cuanto se validen."""
    con_pedido = _pedidos_emitidos().values("proveedor")
    return todos().filter(validado_en=None, pk__in=con_pedido).exclude(rfc="")


def sin_comprobantes(empresa, obras: QuerySet | None = None) -> QuerySet[Proveedor]:
    """Los proveedores a los que `empresa` les emitió algún pedido (en alguna de `obras`, o en
    cualquier obra si es None) y de los que no le llegan comprobantes: les falta el RFC o la
    validación. Por nombre. Es lo contrario de `pares_permitidos` para esos pedidos: uno con RFC
    y validado no sale."""
    pedidos = _pedidos_emitidos().filter(empresa=empresa)
    if obras is not None:
        pedidos = pedidos.filter(obra__in=obras)
    sin_pasar = Q(validado_en=None) | Q(rfc="")
    return todos().filter(sin_pasar, pk__in=pedidos.values("proveedor"))


def _pedidos_emitidos() -> QuerySet[Pedido]:
    """Los pedidos que le llegaron al proveedor: los que tienen fecha de emisión."""
    return Pedido.objects.exclude(emitido_en=None)


def _pedidos_que_permiten() -> QuerySet[Pedido]:
    """Los pedidos emitidos de los proveedores validados con RFC: cada uno permite su par."""
    return _pedidos_emitidos().exclude(proveedor__validado_en=None).exclude(proveedor__rfc="")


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


def _rechazar_con_ligadas(proveedor: Proveedor, suyas: list[Comprobante]) -> None:
    """`ProveedorRechazado` si alguna de `suyas`, las facturas de `proveedor`, está ligada a un
    pedido."""
    ligadas = sum(f.situacion == SituacionDeLaFactura.LIGADA for f in suyas)
    if ligadas:
        las_ligadas = "1 factura ligada" if ligadas == 1 else f"{ligadas} facturas ligadas"
        raise ProveedorRechazado(
            f"El proveedor «{proveedor}» tiene {las_ligadas} a sus pedidos: su RFC no se cambia "
            "ni se quita. "
            "Desliga antes las ligadas en la bandeja de facturas, o da de alta otro proveedor "
            "para el RFC nuevo.",
            campo="rfc",
        )


def _mostrados_por_tipo(proveedor: Proveedor) -> dict[TipoDeComprobante, int]:
    """Cuántos comprobantes de `proveedor` muestra la bandeja de facturas (`comprobantes`), de
    cada tipo que tenga: con otro RFC dejan de mostrarse."""
    por_tipo = comprobantes(proveedor).values("tipo").annotate(n=Count("pk")).order_by()
    return {TipoDeComprobante(fila["tipo"]): fila["n"] for fila in por_tipo}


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

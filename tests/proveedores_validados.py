"""Un proveedor validado con un pedido emitido de una empresa (ADR 0033), para que una prueba que
sube comprobantes cumpla la regla de `compras.proveedores.permite` en una línea. Vive en la raíz
de las pruebas porque la usan las pruebas de varias apps, y ninguna importa los ayudantes de
pruebas de otra.

    proveedor_validado(empresa, rfc, nombre="", *, quien=None, obra=None) -> Proveedor
"""

from django.contrib.auth import get_user_model
from django.utils import timezone

from compras import proveedores
from compras import rfc as rfc_
from compras.models import EstadoDePedido, Pedido, Proveedor
from obras.models import Obra
from obras.tests.utiles import crear_obra, crear_usuario

# El motivo del pedido que arma `proveedor_validado`.
MOTIVO = "Lo armó la prueba para que lleguen los comprobantes de su proveedor."


def proveedor_validado(empresa, rfc: str, nombre: str = "", *, quien=None, obra=None) -> Proveedor:
    """El proveedor de `rfc`, validado y con un pedido emitido de `empresa`: sus comprobantes a
    `empresa` llegan a la app.

    Si ya hay un proveedor con ese RFC lo usa (o el de `nombre`, si aún no tiene RFC: se lo
    pone); si no, lo da de alta con `nombre` (o «Proveedor <RFC>»). Si no está validado, lo
    valida directo en la base a nombre de `quien`, sin renglón en el historial de cambios, para
    no mover lo que las pruebas cuentan de él. Si `empresa` aún no le emitió un pedido, arma uno
    en `obra` (o en la primera obra, o en una nueva si no hay): emitido ahora y cancelado sin
    folio ni renglones, para que no cuente en el cuadre, lo por pagar, los folios ni lo que se
    propone ligar. Llamarlo otra vez para el mismo par no cambia nada. `quien`, por omisión, el
    primer usuario (o uno nuevo, si no hay)."""
    rfc = rfc_.limpio(rfc)
    quien = quien or get_user_model().objects.order_by("pk").first() or crear_usuario("proveedores")
    proveedor = _el_de(rfc, nombre) or proveedores.dar_de_alta(
        quien, nombre or f"Proveedor {rfc}", rfc=rfc
    )
    if not proveedor.validado:
        Proveedor.objects.filter(pk=proveedor.pk).update(
            validado_en=timezone.now(), validado_por=quien
        )
        proveedor.refresh_from_db()
    if not proveedores.permite(empresa.rfc, rfc):
        Pedido.objects.create(
            obra=obra or Obra.objects.order_by("pk").first() or crear_obra("Obra del proveedor"),
            proveedor=proveedor,
            empresa=empresa,
            estado=EstadoDePedido.CANCELADO,
            emitido_en=timezone.now(),
            motivo=MOTIVO,
            creado_por=quien,
        )
    return proveedor


def _el_de(rfc: str, nombre: str) -> Proveedor | None:
    """El proveedor que ya tiene `rfc`, o el de `nombre` sin RFC, ya con `rfc`."""
    proveedor = Proveedor.objects.filter(rfc=rfc).first()
    if proveedor is not None or not nombre:
        return proveedor
    proveedor = proveedores.buscar(nombre)
    if proveedor is None:
        return None
    assert not proveedor.rfc, f"«{proveedor}» ya tiene otro RFC: {proveedor.rfc}"
    Proveedor.objects.filter(pk=proveedor.pk).update(rfc=rfc)
    proveedor.refresh_from_db()
    return proveedor

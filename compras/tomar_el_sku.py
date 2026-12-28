"""Tomar como SKU de una línea del pedido el número de identificación de un concepto de la
factura (spec #129, ticket #145), desde la barra de «Pedidos por facturar» (ticket #159).

    tomar(quien, pedido, clave_de_la_linea, numero) -> SkuTomado

Es la corrección de SKU de hoy (`pedidos.corregir_sku`), tal como está: deja el cambio en el
historial de cambios, el PDF del pedido sale con el SKU y se recuerda para el proveedor, salvo en
un artículo de la bolsa. Antes de llamarla, con el candado del pedido ya tomado, pregunta si la
línea ya tiene SKU: si tiene cualquiera (el mismo número u otro), rechaza con `YA_TIENE_SKU` y no
cambia nada (ni el SKU, ni el historial, ni el PDF, ni lo recordado). Ese rechazo cubre el segundo
envío del mismo «Tomar», el «Tomar» de otro número en la misma línea y el SKU que otra persona le
puso entre tanto. La corrección desde la página del pedido no pasa por aquí: sigue corrigiendo un
SKU que ya existe.

Candados (ADR 0010): toma el del pedido (`pedidos.bloquear`) y ningún otro; no aparta un token
(ADR 0032: fija un valor en una línea sin SKU y no registra dinero ni existencia).

Se guarda el SKU y no la pareja: la comparación por línea se calcula al consultar (ADR 0034). Con
el SKU nuevo puede emparejar distinto un concepto de una ligada; `SkuTomado.cambiaron` nombra esas
ligadas, para que la pantalla lo avise. Las compara con la regla completa, la de quien ve costos
(`ve_costos=True`): solo toma un SKU quien liga, y quien liga siempre ve costos en la obra.
"""

from dataclasses import dataclass

from django.db import transaction

from compras import comparacion_por_linea, pedidos, skus
from compras.models import Comprobante, Pedido

YA_TIENE_SKU = "esa línea ya tiene SKU"


@dataclass(frozen=True)
class SkuTomado:
    """La corrección que hizo `pedidos.corregir_sku` y las ligadas del pedido con algún concepto
    que, con el SKU nuevo, cambió de pareja (en el orden de la comparación)."""

    correccion: pedidos.CorreccionDeSku
    cambiaron: tuple[Comprobante, ...]


@transaction.atomic
def tomar(quien, pedido: Pedido, clave_de_la_linea: str, numero: str) -> SkuTomado:
    """Pone `numero` como SKU de la línea de `pedido` cuya clave es `clave_de_la_linea`
    (`InsumoDelPedido.clave`), si no tiene SKU. `pedidos.PedidoRechazado` si ya tiene uno, si
    el número viene vacío o si la corrección lo rechaza (el estado del pedido, el tope del SKU, una
    línea que no es del pedido)."""
    numero = skus.limpio(numero)
    pedidos.bloquear(pedido)
    if not numero:
        raise pedidos.PedidoRechazado("Falta el número de identificación que se toma como SKU.")
    antes = comparacion_por_linea.de(pedido, ve_costos=True)
    linea = next((x for x in antes.lineas if x.linea.clave == clave_de_la_linea), None)
    if linea is not None and linea.sku:
        raise pedidos.PedidoRechazado(
            f"No se tomó {numero} como SKU de «{linea.descripcion}»: {YA_TIENE_SKU}."
        )
    correccion = pedidos.corregir_sku(quien, pedido, clave_de_la_linea, numero)
    despues = comparacion_por_linea.de(pedido, ve_costos=True)
    return SkuTomado(correccion, _cambiaron(antes, despues))


def _cambiaron(antes, despues) -> tuple[Comprobante, ...]:
    """Las ligadas de `antes` con algún concepto cuya pareja (su tipo y sus líneas) no es la
    misma en `despues`."""
    ahora = {c.concepto.pk: _pareja(c) for f in despues.ligadas for c in f.conceptos}
    return tuple(
        f.factura
        for f in antes.ligadas
        if any(ahora.get(c.concepto.pk) != _pareja(c) for c in f.conceptos)
    )


def _pareja(concepto) -> tuple:
    return (concepto.pareja, tuple(linea.linea.clave for linea in concepto.lineas))

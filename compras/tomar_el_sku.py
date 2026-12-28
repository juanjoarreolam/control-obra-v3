"""Tomar como SKU de una línea del pedido el número de identificación de un concepto de la
factura (spec #129, ticket #145), desde la barra de «Pedidos por facturar» (ticket #159): cuáles se
ofrecen y la operación que lo toma.

    que_se_toma(comparacion, pulsado) -> QueSeToma   # lo que se ofrece y el que se va a confirmar
    tomar(quien, pedido, clave_de_la_linea, numero) -> SkuTomado

**Lo que se ofrece** sale de la comparación por línea de las marcadas, sin consultar nada: solo en
líneas sin SKU y con un número que quepa en el SKU (`TOPE_DEL_SKU`); si no se ofrece, por qué. Quién
lo ve (solo quien liga), dónde sale en la barra y su liga son de `estado_de_la_pestana`.

**Tomarlo** es la corrección de SKU de hoy (`pedidos.corregir_sku`), tal como está: deja el cambio
en el historial de cambios, el PDF del pedido sale con el SKU y se recuerda para el proveedor, salvo
en un artículo de la bolsa. Antes de llamarla, con el candado del pedido ya tomado, pregunta si la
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
from compras.comparacion_por_linea import Comparacion, Pareja, PorQue
from compras.models import TOPE_DEL_SKU, Comprobante, Pedido

YA_TIENE_SKU = "esa línea ya tiene SKU"

# Por qué no se ofrece «Tomar».
PASA_DEL_TOPE = (
    f"El número de identificación pasa de {TOPE_DEL_SKU} caracteres, el tope del SKU: no se toma."
)
TODAS_CON_SKU = "Todas las líneas del pedido ya tienen SKU: no se toma."


@dataclass(frozen=True)
class Pulsado:
    """El «Tomar … como SKU» que se pulsó, como llegó: el concepto (su pk) y la clave de la línea
    ("" si no llegó)."""

    concepto: int
    linea: str


@dataclass(frozen=True)
class NoEstaConTomar:
    """Un concepto de una marcada que no está en el pedido: el número que se ofrece tomar como SKU
    de una línea sin SKU ("" si no se ofrece) y por qué no ("" si no hay por qué)."""

    numero: str
    motivo: str


@dataclass(frozen=True)
class PorConfirmar:
    """El «Tomar» que se pulsó, antes de confirmarlo: el concepto (su pk), el número, la línea y si
    es de la bolsa (el aviso cambia: ahí no se recuerda)."""

    concepto: int
    numero: str
    clave: str
    descripcion: str
    de_la_bolsa: bool


@dataclass(frozen=True)
class QueSeToma:
    """Lo que se ofrece tomar como SKU en la comparación de las marcadas."""

    no_estan: tuple[NoEstaConTomar, ...]  # en el orden de `Comparacion.no_estan_en_el_pedido`
    por_confirmar: PorConfirmar | None
    # (concepto, línea): el número que se ofrece tomar; en una línea, el primer concepto de cada
    # número; de uno que no está en el pedido, en cada línea sin SKU.
    ofrecidos: dict[tuple[int, str], str]
    # (concepto, línea) de los que no se ofrecen porque su número pasa del tope del SKU.
    del_tope: frozenset[tuple[int, str]]


def que_se_toma(comparacion: Comparacion, pulsado: Pulsado | None) -> QueSeToma:
    """Los «Tomar … como SKU» de la comparación de las marcadas que se ligan (`comparacion`, la
    misma de los pares): en la línea sin SKU que recibe un concepto por otra regla que el SKU, uno
    por número distinto, y en cada concepto «no está en el pedido», en cada línea sin SKU. No se
    ofrece con un número de más de `TOPE_DEL_SKU` caracteres ni en una línea con SKU. Con
    `pulsado`, si es de los que se ofrecen, el que se va a confirmar."""
    ofrecidos: dict[tuple[int, str], str] = {}  # (concepto, línea): el número
    del_tope: set[tuple[int, str]] = set()
    for linea in comparacion.lineas:
        if linea.sku:
            continue
        clave = linea.linea.clave
        tomados: set[str] = set()
        for concepto in linea.conceptos_de_esta_factura:
            numero = skus.limpio(concepto.numero)
            if concepto.pareja != Pareja.LINEA or concepto.por_que == PorQue.SKU or not numero:
                continue
            if len(numero) > TOPE_DEL_SKU:
                del_tope.add((concepto.concepto.pk, clave))
            elif numero not in tomados:
                tomados.add(numero)
                ofrecidos[(concepto.concepto.pk, clave)] = numero
    sin_sku = [x.linea.clave for x in comparacion.lineas if not x.sku]
    no_estan = []
    for concepto in comparacion.no_estan_en_el_pedido:
        numero, motivo = skus.limpio(concepto.numero), ""
        if len(numero) > TOPE_DEL_SKU:
            numero, motivo = "", PASA_DEL_TOPE
        elif numero and not sin_sku:
            numero, motivo = "", TODAS_CON_SKU
        for clave in sin_sku if numero else ():
            ofrecidos[(concepto.concepto.pk, clave)] = numero
        no_estan.append(NoEstaConTomar(numero, motivo))
    return QueSeToma(
        no_estan=tuple(no_estan),
        por_confirmar=_por_confirmar(comparacion, ofrecidos, pulsado),
        ofrecidos=ofrecidos,
        del_tope=frozenset(del_tope),
    )


def _por_confirmar(
    comparacion: Comparacion, ofrecidos: dict[tuple[int, str], str], pulsado: Pulsado | None
) -> PorConfirmar | None:
    """El «Tomar» que se pulsó, si es uno de los que se ofrecen; si no, ninguno."""
    if pulsado is None:
        return None
    clave = pulsado.linea
    numero = ofrecidos.get((pulsado.concepto, clave))
    if not numero:
        return None
    linea = next(x.linea for x in comparacion.lineas if x.linea.clave == clave)
    return PorConfirmar(pulsado.concepto, numero, clave, linea.descripcion, linea.es_de_la_bolsa)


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

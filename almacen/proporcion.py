"""Dividir una cantidad en proporción a unos pesos sin perder ni un decimal. Una sola regla, sin la
base; el redondeo de cada parte lo pone quien la usa.

    en_proporcion(total, pesos, redondea) -> [parte]   # una por peso, en su orden; suman `total`

La usan el reparto del inventario inicial entre las obras (`almacen.reparto.repartir`, hacia
abajo), el excedente del pedido entre sus renglones (`compras.reparto.en_proporcion`, al más cercano
a diez decimales) y lo que se descuenta a las compras previas de un insumo
(`compras.previas.importes`, al más cercano a los decimales de su importe).
"""

from collections.abc import Callable, Iterable
from decimal import Decimal, localcontext

CERO = Decimal(0)
# Dígitos para dividir sin redondear antes de tiempo: con los 28 de siempre, una parte podría llegar
# ya redondeada hacia arriba a `redondea`.
_PRECISION = 80


def en_proporcion(
    total: Decimal, pesos: Iterable[Decimal], redondea: Callable[[Decimal], Decimal]
) -> list[Decimal]:
    """`total`, que no es negativo, dividido en proporción a `pesos`: cada parte pasa por
    `redondea` y la última se lleva el resto, así que suman `total` exacto. Ninguna se lleva más de
    lo que queda, así que el resto nunca es negativo, se redondee como se redondee. Un peso negativo
    cuenta como cero; si todos son cero, todo es de la última. Sin pesos, nada."""
    pesos = [max(peso, CERO) for peso in pesos]
    if not pesos:
        return []
    with localcontext(prec=_PRECISION):
        suma = sum(pesos, CERO)
        queda, partes = total, []
        for peso in pesos[:-1]:
            parte = min(redondea(total * peso / suma), queda) if suma else CERO
            partes.append(parte)
            queda -= parte
    return [*partes, queda]

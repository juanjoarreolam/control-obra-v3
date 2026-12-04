"""El reparto en orden (spec #667, ADR 0027): cuánto le toca a cada renglón de una cantidad que se
escribió para todo el insumo del pedido. Una sola regla, sin la base: la usan el pedido nuevo (lo
que compras pide del insumo, sobre lo por pedir de cada renglón), Recibir (lo que llegó, sobre lo
que falta por recibir) y Devolver (lo devuelto, sobre lo que queda por devolver).

    en_orden(cantidad, admiten) -> [(renglón, lo que le toca)]
    en_orden_inverso(cantidad, admiten) -> [(renglón, lo que le toca)]   # la devolución

`admiten` son pares (renglón, lo que admite), **ya en el orden del reparto**: el de
`InsumoDelPedido.renglones` (`compras.insumo_del_pedido`), primero la requisición más antigua y,
en ella, el orden del árbol (lote y luego concepto). El renglón puede ser cualquier cosa: aquí
solo se pasa de regreso.

- Cada renglón se llena hasta lo que admite antes de pasar al siguiente (lo que admite menos de
  cero cuenta como cero).
- Lo que sobra después de llenarlos todos va al último renglón en el orden.
- `en_orden_inverso` es la misma regla desde el último hacia el primero, así que lo que sobra va
  al primero. Quien devuelve topa antes lo devuelto con lo que queda por devolver.
- Regresan todos los renglones, en el orden en que llegaron, también los que quedan en cero.
- Una cantidad negativa, o algo que repartir sin renglones, es `ValueError`: quien reparte
  valida antes lo que se escribió.
"""

from collections.abc import Iterable
from decimal import Decimal

CERO = Decimal(0)


def en_orden[T](cantidad: Decimal, admiten: Iterable[tuple[T, Decimal]]) -> list[tuple[T, Decimal]]:
    """`cantidad` repartida entre `admiten`, del primero al último."""
    return _repartir(cantidad, list(admiten))


def en_orden_inverso[T](
    cantidad: Decimal, admiten: Iterable[tuple[T, Decimal]]
) -> list[tuple[T, Decimal]]:
    """`cantidad` repartida entre `admiten` del último al primero; regresan en el orden en que
    llegaron."""
    return list(reversed(_repartir(cantidad, list(reversed(list(admiten))))))


def _repartir[T](cantidad: Decimal, admiten: list[tuple[T, Decimal]]) -> list[tuple[T, Decimal]]:
    if cantidad < 0:
        raise ValueError(f"No se reparte una cantidad negativa: {cantidad}.")
    if not admiten:
        if cantidad:
            raise ValueError(f"No hay renglones entre los que repartir {cantidad}.")
        return []
    queda = cantidad
    repartido = []
    for renglon, admite in admiten:
        toca = min(queda, max(admite, CERO))
        repartido.append([renglon, toca])
        queda -= toca
    repartido[-1][1] += queda
    return [(renglon, toca) for renglon, toca in repartido]

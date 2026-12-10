"""El reparto en orden (spec #667, ADR 0027): cuánto le toca a cada renglón de una cantidad que se
escribió para todo el insumo del pedido. Una sola regla, sin la base: la usan el pedido nuevo (lo
que compras pide del insumo, sobre lo por pedir de cada renglón), Recibir (lo que llegó, sobre lo
que falta por recibir) y Devolver (lo devuelto, sobre lo que queda por devolver).

    en_orden(cantidad, admiten) -> [(renglón, lo que le toca)]
    en_orden_inverso(cantidad, admiten) -> [(renglón, lo que le toca)]   # la devolución
    con_excedente(cantidad, admiten) -> [(renglón, lo que le toca, su excedente)]   # el pedido
    en_proporcion(cantidad, admiten) -> [(renglón, lo que le toca)]   # el excedente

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

`con_excedente` es el reparto del pedido nuevo (spec #78, enmienda del 2026-12-10 al ADR 0027):
si la cantidad no completa a todos los renglones, es `en_orden`, sin excedente; si los completa,
cada renglón se llena hasta lo que admite y lo que pasa de ahí (el **excedente del pedido**) se
divide entre todos con `en_proporcion`: en proporción a lo que admite cada uno, cada parte a la
precisión de las cantidades del renglón de pedido (10 decimales, al más cercano), y el residuo de
decimales va al último en el orden, así que la suma da exactamente la cantidad. Un renglón que no
admite nada no recibe excedente; si ninguno admite nada, todo va al último.
"""

from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal

CERO = Decimal(0)

# La precisión de las cantidades del renglón de pedido (`RenglonDePedido.cantidad`).
PRECISION = Decimal("1E-10")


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


def con_excedente[T](
    cantidad: Decimal, admiten: Iterable[tuple[T, Decimal]]
) -> list[tuple[T, Decimal, Decimal]]:
    """`cantidad` repartida entre `admiten`: (renglón, lo que le toca, su parte del excedente).
    Sin excedente si no los completa a todos (`en_orden`)."""
    admiten = list(admiten)
    completa = sum((max(admite, CERO) for _, admite in admiten), CERO)
    if cantidad <= completa:
        return [(renglon, toca, CERO) for renglon, toca in en_orden(cantidad, admiten)]
    excedentes = en_proporcion(cantidad - completa, admiten)
    return [
        (renglon, max(admite, CERO) + excedente, excedente)
        for (renglon, admite), (_, excedente) in zip(admiten, excedentes, strict=True)
    ]


def en_proporcion[T](
    cantidad: Decimal, admiten: Iterable[tuple[T, Decimal]]
) -> list[tuple[T, Decimal]]:
    """`cantidad` dividida entre `admiten` en proporción a lo que admite cada uno, a 10
    decimales; el residuo va al último."""
    admiten = list(admiten)
    if cantidad < 0:
        raise ValueError(f"No se divide una cantidad negativa: {cantidad}.")
    if not admiten:
        if cantidad:
            raise ValueError(f"No hay renglones entre los que dividir {cantidad}.")
        return []
    pesos = [max(admite, CERO) for _, admite in admiten]
    suma = sum(pesos, CERO)
    queda = cantidad
    repartido = []
    for (renglon, _), peso in zip(admiten[:-1], pesos, strict=False):
        toca = (cantidad * peso / suma).quantize(PRECISION, ROUND_HALF_UP) if suma else CERO
        toca = min(toca, queda)  # al más cercano, el residuo del último no baja de cero
        repartido.append((renglon, toca))
        queda -= toca
    repartido.append((admiten[-1][0], queda))
    return repartido

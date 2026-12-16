"""Lo que se pide en el pedido nuevo (spec #92, ticket #99): una sola tabla de casos corre contra
la cuenta del servidor (`compras.forms_pedidos._lo_que_se_pide`), sin base, y contra la del
navegador (`window.loQueSePide`, static/js/lo-que-se-pide.js) en la página real del pedido nuevo,
para que lo que la pantalla dice en vivo (lo que se pide de cada renglón, el excedente y el total)
no se separe de lo que decide el servidor, con cantidades de cualquier tamaño.

Cada caso: los campos del insumo (sus partidas), cada uno con lo escrito y sus renglones (su turno
en el reparto del insumo y lo que tiene por pedir); lo escrito en el «Total» («»: vacío); y lo que
toca a cada renglón con su parte del excedente del pedido. Lo que se pide del insumo es la suma de
lo que toca a sus renglones, y el excedente, la suma de sus partes.

Las cifras entran a la página como texto: Playwright manda un entero de Python (la cifra en
diezmilmillonésimas) como Number, que pierde cifras pasado 2^53 (989394.89 ya pasa):
1000000.0000000001 llegaría como 1000000, sin excedente. Como número decimal ese total todavía
cabe en un doble (17 cifras); el de 18, 10000000.0000000001, ya no: llegaría como 10000000, sin
excedente, y su caso sale rojo. Lo que la cuenta del navegador regresa en BigInt llega como entero.
"""

from decimal import Decimal as D
from types import SimpleNamespace
from typing import NamedTuple

import pytest

from compras.forms_pedidos import _lo_que_se_pide
from compras.tests import test_pedido_nuevo_por_insumo_en_navegador as nuevo
from tests.navegador import LAPTOP, abrir


class Renglon(NamedTuple):
    """Un renglón de un campo: su turno en el reparto del insumo, lo que tiene por pedir, lo que
    le toca y, de eso, su parte del excedente del pedido."""

    turno: int
    por_pedir: str
    toca: str
    excedente: str = "0"


class Campo(NamedTuple):
    escrito: str  # «»: vacío
    renglones: tuple[Renglon, ...]


class Caso(NamedTuple):
    id: str
    campos: tuple[Campo, ...]
    total: str  # «»: vacío

    @property
    def se_pide(self) -> D:
        return sum((D(r.toca) for c in self.campos for r in c.renglones), D(0))

    @property
    def excedente(self) -> D:
        return sum((D(r.excedente) for c in self.campos for r in c.renglones), D(0))


def campo(escrito: str, *renglones: Renglon) -> Campo:
    return Campo(escrito, renglones)


def _a_y_b(escrito_a: str, escrito_b: str, total: str, a, b, id: str) -> Caso:
    """La partida **A**, con un renglón de 3 por pedir (turno 0), y **B**, con uno de 1 (turno 1).
    `a` y `b`: lo que toca a cada uno y su excedente."""
    return Caso(
        id,
        (campo(escrito_a, Renglon(0, "3", *a)), campo(escrito_b, Renglon(1, "1", *b))),
        total,
    )


def _grandes(total: str, toca_a, toca_b, id: str) -> Caso:
    """Una partida con dos renglones de 666666.6666666667 y 333333.3333333333; escrito 0."""
    return Caso(
        id,
        (
            campo(
                "0",
                Renglon(0, "666666.6666666667", *toca_a),
                Renglon(1, "333333.3333333333", *toca_b),
            ),
        ),
        total,
    )


def _lotes_4_6_5(total: str, e1, e2, e3, id: str) -> Caso:
    """Tres lotes de 4, 6 y 5 por pedir, cada uno con lo suyo escrito."""
    return Caso(
        id,
        (
            campo("4", Renglon(0, "4", *e1)),
            campo("6", Renglon(1, "6", *e2)),
            campo("5", Renglon(2, "5", *e3)),
        ),
        total,
    )


def _x_e_y(total: str, x0, x2, y1, id: str) -> Caso:
    """La partida **X**, con dos renglones (turno 0 con 4 y turno 2 con 5), escrito 6, y la **Y**,
    con uno (turno 1 con 6), escrito 0."""
    return Caso(
        id,
        (
            campo("6", Renglon(0, "4", *x0), Renglon(2, "5", *x2)),
            campo("0", Renglon(1, "6", *y1)),
        ),
        total,
    )


CASOS = [
    _a_y_b("3", "1", "", ("3",), ("1",), id="sin total mandan los campos"),
    _a_y_b("3", "1", "5", ("3.75", "0.75"), ("1.25", "0.25"), id="el total de más reparte"),
    _a_y_b("3", "1", "4", ("3",), ("1",), id="el total que dice lo mismo"),
    _a_y_b("3", "1", "4.00", ("3",), ("1",), id="el total que dice lo mismo con ceros"),
    _a_y_b("3", "1", "3.5", ("3",), ("0.5",), id="el total de menos va en orden"),
    _a_y_b("3", "1", "0", ("0",), ("0",), id="el total en cero"),
    # Ticket #80: la partida puesta en cero a mano no recibe excedente.
    _a_y_b("3", "0", "3.4", ("3.4", "0.4"), ("0",), id="ticket 80"),
    _a_y_b("3", "", "3.4", ("3.4", "0.4"), ("0",), id="ticket 80 con B vacio"),
    _a_y_b("0", "0", "5", ("3.75", "0.75"), ("1.25", "0.25"), id="ninguna lleva: van todos"),
    Caso(
        "2.5 y 1.2 a diez decimales",
        (
            campo("2.5", Renglon(0, "2.5", "2.7027027027", "0.2027027027")),
            campo("1.2", Renglon(1, "1.2", "1.2972972973", "0.0972972973")),
        ),
        "4",
    ),
    Caso(
        "el residuo al ultimo",
        (
            campo("1", Renglon(0, "1", "1.3333333333", "0.3333333333")),
            campo("1", Renglon(1, "1", "1.3333333333", "0.3333333333")),
            campo("1", Renglon(2, "1", "1.3333333334", "0.3333333334")),
        ),
        "4",
    ),
    Caso(
        "el residuo no baja de cero",
        (
            campo("1", Renglon(0, "1", "1.0000000001", "0.0000000001")),
            campo("1", Renglon(1, "1", "1")),
        ),
        "2.0000000001",
    ),
    _lotes_4_6_5("7", ("4",), ("3",), ("0",), id="tres lotes con 7"),
    _lotes_4_6_5(
        "17",
        ("4.5333333333", "0.5333333333"),
        ("6.8", "0.8"),
        ("5.6666666667", "0.6666666667"),
        id="tres lotes con 17",
    ),
    _x_e_y("", ("4",), ("2",), ("0",), id="X e Y sin total"),
    _x_e_y(
        "12",
        ("5.3333333333", "1.3333333333"),
        ("6.6666666667", "1.6666666667"),
        ("0",),
        id="X e Y con 12",
    ),
    _x_e_y("5", ("4",), ("1",), ("0",), id="X e Y con 5"),
    _grandes(
        "1000001",
        ("666667.3333333334", "0.6666666667"),
        ("333333.6666666666", "0.3333333333"),
        id="grandes con 1000001",
    ),
    _grandes("700000.5", ("666666.6666666667",), ("33333.8333333333",), id="grandes con 700000.5"),
    _grandes(
        "1000000.0000000001",
        ("666666.6666666668", "0.0000000001"),
        ("333333.3333333333",),
        id="grandes con 1000000.0000000001",
    ),
    Caso(
        "dos partidas de 545617.68 y 443777.21",
        (
            campo("545617.68", Renglon(0, "545617.68", "545617.68")),
            campo("443777.21", Renglon(1, "443777.21", "443777.21")),
        ),
        "",
    ),
    Caso(
        "una partida de 545617.68 y 443777.21",
        (
            campo(
                "989394.89",
                Renglon(0, "545617.68", "545617.6855146604", "0.0055146604"),
                Renglon(1, "443777.21", "443777.2144853396", "0.0044853396"),
            ),
        ),
        "989394.9",
    ),
    Caso(
        "A sin nada por pedir",
        (campo("0", Renglon(0, "0", "0")), campo("4", Renglon(1, "4", "5", "1"))),
        "5",
    ),
    Caso(
        "A sin nada por pedir y las dos vacias",
        (campo("", Renglon(0, "0", "0")), campo("", Renglon(1, "4", "5", "1"))),
        "5",
    ),
    Caso("la partida de mas", (campo("5", Renglon(0, "3", "5")),), ""),
    # Los bordes de `test_reparto_en_orden`. Sin total, cada campo se reparte en orden entre sus
    # renglones: el que no admite nada se salta salvo si es el último, lo que admite menos de cero
    # cuenta como cero, y con decimales justos no queda residuo.
    Caso(
        "en orden el que no admite nada se salta salvo el ultimo",
        (campo("3", Renglon(0, "0", "0"), Renglon(1, "2", "2"), Renglon(2, "0", "1")),),
        "",
    ),
    Caso(
        "en orden lo que admite menos de cero cuenta como cero",
        (campo("3", Renglon(0, "-2", "0"), Renglon(1, "2", "3")),),
        "",
    ),
    Caso(
        "en orden con decimales justos sin residuo",
        (campo("1.3", Renglon(0, "0.8", "0.8"), Renglon(1, "0.75", "0.5")),),
        "",
    ),
    # Con un total de más, el excedente se divide en proporción a lo que admite cada renglón: lo
    # que admite menos de cero no recibe nada, y si ninguno admite nada, va todo al último.
    Caso(
        "en proporcion lo que admite menos de cero no recibe nada",
        (campo("0", Renglon(0, "-2", "0")), campo("0", Renglon(1, "2", "3", "1"))),
        "3",
    ),
    Caso(
        "en proporcion si ninguno admite nada va todo al ultimo",
        (campo("", Renglon(0, "0", "0")), campo("", Renglon(1, "0", "1", "1"))),
        "1",
    ),
    # 18 cifras: como número decimal llegaría 10000000, sin excedente.
    Caso(
        "diez millones y una diezmilmillonesima",
        (campo("10000000", Renglon(0, "10000000", "10000000.0000000001", "0.0000000001")),),
        "10000000.0000000001",
    ),
]


def test_la_tabla_nombra_cada_caso_una_vez():
    """Las cuentas del navegador se juntan por el nombre del caso: dos con el mismo se pisarían."""
    assert len({caso.id for caso in CASOS}) == len(CASOS)


# ───── La cuenta del servidor, sin base ─────


def _en_el_servidor(caso: Caso) -> list[list[tuple[D, D]]]:
    """Lo que la cuenta del servidor da a cada renglón de cada campo: (lo que toca, su
    excedente). Cada renglón, un doble con lo que la cuenta lee de él: su origen del pedido (el
    turno) y lo que tiene por pedir."""
    del_turno = {
        r.turno: SimpleNamespace(
            origen_del_pedido=SimpleNamespace(clave=f"turno-{r.turno}"), cantidad=D(r.por_pedir)
        )
        for c in caso.campos
        for r in c.renglones
    }
    renglones = [del_turno[turno] for turno in sorted(del_turno)]
    escritos = [
        (tuple(del_turno[r.turno] for r in c.renglones), D(c.escrito or "0")) for c in caso.campos
    ]
    partes = _lo_que_se_pide(renglones, escritos, D(caso.total) if caso.total else None)
    de_cada_turno = dict(zip(sorted(del_turno), partes, strict=True))
    return [[de_cada_turno[r.turno] for r in c.renglones] for c in caso.campos]


def _esperado(caso: Caso) -> list[list[tuple[D, D]]]:
    return [[(D(r.toca), D(r.excedente)) for r in c.renglones] for c in caso.campos]


@pytest.mark.parametrize("caso", CASOS, ids=[caso.id for caso in CASOS])
def test_la_cuenta_del_servidor(caso):
    partes = _en_el_servidor(caso)

    assert partes == _esperado(caso)
    assert sum((toca for c in partes for toca, _ in c), D(0)) == caso.se_pide
    assert sum((excedente for c in partes for _, excedente in c), D(0)) == caso.excedente


# ───── La cuenta del navegador, en una sola carga del pedido nuevo ─────


# La Arboleda y la ruta de su pedido nuevo a Cemex, con el cemento en dos requisiciones: la página
# real, con sus scripts.
a_3_y_1 = nuevo.a_3_y_1


# Arma la sección de cada caso como las del pedido nuevo ([data-de-insumo]): un campo por partida
# ([data-campo-del-pedido] input[name^=cantidad], con su data-reparto) y el «Total»
# ([data-total-a-pedir] input), y le pide su cuenta a `window.loQueSePide`. Todo llega como
# texto; lo que regresa, en diezmilmillonésimas (BigInt).
_EN_EL_NAVEGADOR = """casos => casos.map(caso => {
    const seccion = document.createElement("div");
    seccion.setAttribute("data-de-insumo", "");
    function campo(envoltura, nombre, valor) {
        const lugar = document.createElement("div");
        lugar.setAttribute(envoltura, "");
        const input = document.createElement("input");
        input.type = "number";
        input.name = nombre;
        input.value = valor;
        lugar.append(input);
        seccion.append(lugar);
        return input;
    }
    const campos = caso.campos.map((c, i) => {
        const input = campo("data-campo-del-pedido", "cantidad-" + i, c.escrito);
        input.dataset.reparto = JSON.stringify(c.renglones);
        return input;
    });
    campo("data-total-a-pedir", "total", caso.total);
    const cuenta = window.loQueSePide(seccion);
    return {
        total: cuenta.total,
        excedente: cuenta.excedente,
        partes: campos.map(c => cuenta.partesDe(c)),
    };
})"""


def _diezmilmillonesimas(entero: int) -> D:
    return D(entero).scaleb(-10)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_la_cuenta_del_navegador(navegador, a_3_y_1):
    g, ruta = a_3_y_1
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)

    cuentas = pagina.evaluate(
        _EN_EL_NAVEGADOR,
        [
            {
                "campos": [
                    {
                        "escrito": c.escrito,
                        "renglones": [[r.turno, r.por_pedir] for r in c.renglones],
                    }
                    for c in caso.campos
                ],
                "total": caso.total,
            }
            for caso in CASOS
        ],
    )

    dieron = {
        caso.id: (
            [[_diezmilmillonesimas(p) for p in partes] for partes in cuenta["partes"]],
            _diezmilmillonesimas(cuenta["excedente"]),
            _diezmilmillonesimas(cuenta["total"]),
        )
        for caso, cuenta in zip(CASOS, cuentas, strict=True)
    }
    esperado = {
        caso.id: (
            [[D(r.toca) for r in c.renglones] for c in caso.campos],
            caso.excedente,
            caso.se_pide,
        )
        for caso in CASOS
    }
    assert dieron == esperado

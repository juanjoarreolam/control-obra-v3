"""El cuadre en la lista de pagos de la obra (#458): lo recibido y lo facturado de cada pedido, la
marca de sus diferencias y los filtros «con diferencia» (por tipo) y «sin factura».

Los pedidos son los de `test_cuadre` (cemento a 215.37 el bulto con IVA de 16 %, arena a 433.335
el m3 con IVA de 0 % y guantes de la bolsa a 18.57 el par con IVA de 16 %), a María Rosales y a
nombre de la Constructora Obra Demo, en este orden:

|   | Total    | Recibido          | Facturado   | Pagado   | Diferencias                   |
|---|----------|-------------------|-------------|----------|-------------------------------|
| A | 4,056.79 | 10 bultos:        | 2,499.80    | 2,481.61 | sobre lo recibido 1.51;       |
|   |          | 2,498.29          |             |          | pagado sobre facturado 8.75   |
| B | 4,056.79 | 3 bultos: 749.49  | sin factura | 500.00   | ninguna                       |
| C | 2,245.07 | todo: 2,245.07    | 1,740.00    |          | ninguna                       |
| D |   704.71 | 1 m3 de arena:    | 1,160.00    |          | sobre el pedido 455.29;       |
|   |          | 433.34            |             |          | sobre lo recibido 726.66      |

La factura de A retiene 26.94: el total de su CFDI, contra los pagos, es 2,472.86. C: 5 bultos
(1,076.85 + 172.30), 2 m3 (866.67) y 6 pares (111.42 + 17.83). D: un bulto (215.37 + 34.46),
un m3 (433.34) y un par (18.57 + 2.97).
"""

import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from compras import recepciones
from compras.tests import test_cuadre as base
from compras.tests.cfdis import factura_por
from cuentas.acciones import Accion
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.asignaciones import asignar_rol
from obras.tests.utiles import crear_usuario
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

g, almacenista, foto, admin, contabilidad, demo, rosales = (
    base.g,
    base.almacenista,
    base.foto,
    base.admin,
    base.contabilidad,
    base.demo,
    base.rosales,
)


@pytest.fixture
def pedidos(g, admin, almacenista, contabilidad, demo, rosales, foto, archivos_en_memoria):
    """Los pedidos A, B, C y D de arriba, por su letra."""
    a = base._pedido(g, rosales, demo)
    base._recibir_el_cemento(almacenista, a, foto)
    base._ligar(g, admin, a, factura_por(1532, "2155.00", "344.80", retenido="26.94"))
    base._pagar(contabilidad, a, "2481.61")

    b = base._pedido(g, rosales, demo)
    cemento, _, _ = base._renglones(b)
    recepciones.recibir(almacenista, b, {cemento: D("3")}, ficha_de_la_foto=foto(b))
    base._pagar(contabilidad, b, "500.00")

    c = base._pedido(g, rosales, demo, cemento="5", arena="2", guantes="6")
    cemento, arena, guantes = base._renglones(c)
    recepciones.recibir(
        almacenista,
        c,
        {cemento: D("5"), arena: D("2"), guantes: D("6")},
        ficha_de_la_foto=foto(c),
    )
    base._ligar(g, admin, c, factura_por(1, "1500.00", "240.00"))

    d = base._pedido(g, rosales, demo, cemento="1", arena="1", guantes="1")
    _, arena, _ = base._renglones(d)
    recepciones.recibir(almacenista, d, {arena: D("1")}, ficha_de_la_foto=foto(d))
    base._ligar(g, admin, d, factura_por(2, "1000.00", "160.00"))

    return {"A": a, "B": b, "C": c, "D": d}


def _texto(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _lista(client, quien, g, **filtros) -> str:
    client.force_login(quien)
    return client.get(reverse("compras:pagos", args=[g.obra.pk]), filtros).text


def _renglon(html: str, pedido) -> str:
    return elemento(html, f"[data-pedido={pedido.folio}]")


def test_cada_pedido_muestra_lo_recibido_y_lo_facturado_de_su_cuadre(
    client, g, contabilidad, pedidos
):
    html = _lista(client, contabilidad, g)

    cifras = {
        letra: tuple(
            _texto(elemento(_renglon(html, pedido), f"[data-cifra={cifra}]"))
            for cifra in ("recibido", "facturado")
        )
        for letra, pedido in pedidos.items()
    }
    assert cifras == {
        "A": ("$2,498.29", "$2,499.80"),
        "B": ("$749.49", "sin factura"),
        "C": ("$2,245.07", "$1,740.00"),
        "D": ("$433.34", "$1,160.00"),
    }


def test_un_pedido_con_diferencia_lleva_su_marca_en_su_renglon(client, g, contabilidad, pedidos):
    html = _lista(client, contabilidad, g)

    marcas = {
        letra: [_texto(d) for d in elementos(_renglon(html, pedido), "[data-diferencia]")]
        for letra, pedido in pedidos.items()
    }
    assert marcas == {
        "A": [
            "Facturado mayor que lo recibido por $1.51",
            "Pagado mayor que lo facturado por $8.75",
        ],
        "B": [],
        "C": [],
        "D": [
            "Facturado mayor que el pedido por $455.29",
            "Facturado mayor que lo recibido por $726.66",
        ],
    }


def _que_salen(html: str, pedidos) -> list[str]:
    """Las letras de los pedidos de la lista, en su orden (del más reciente al más antiguo)."""
    letras = {pedido.folio: letra for letra, pedido in pedidos.items()}
    return [letras[folio] for folio in re.findall(r'data-pedido="([^"]+)"', html)]


@pytest.mark.parametrize(
    ("filtro", "salen"),
    [
        ("", ["D", "C", "B", "A"]),  # control: sin filtro, todos
        ("con_diferencia", ["D", "A"]),
        ("facturado_sobre_pedido", ["D"]),
        ("facturado_sobre_recibido", ["D", "A"]),
        ("pagado_sobre_facturado", ["A"]),
        ("sin_factura", ["B"]),
    ],
)
def test_los_filtros_del_cuadre_dejan_solo_sus_pedidos(
    client, g, contabilidad, pedidos, filtro, salen
):
    html = _lista(client, contabilidad, g, cuadre=filtro)

    assert _que_salen(html, pedidos) == salen


def test_un_filtro_que_no_deja_ningun_pedido_lo_dice_y_se_puede_quitar(
    client, g, contabilidad, demo, rosales, archivos_en_memoria
):
    pedido = base._pedido(g, rosales, demo)  # sin facturas ni diferencias

    html = _lista(client, contabilidad, g, cuadre="con_diferencia")

    assert not elementos(html, "[data-pedido]")
    assert _texto(elemento(html, "[data-vacio]")) == "Ningún pedido con ese filtro."
    assert elemento(html, "#filtro-del-cuadre")
    # Control: con el filtro que sí lo deja, sale.
    html = _lista(client, contabilidad, g, cuadre="sin_factura")
    assert elemento(html, f"[data-pedido={pedido.folio}]")


def test_el_cuadre_de_todos_los_pedidos_sale_en_un_numero_fijo_de_consultas(
    client, g, admin, almacenista, contabilidad, demo, rosales, foto, archivos_en_memoria
):
    folios = iter(range(100, 200))

    def agregar(cuantos: int):
        """Pedidos con todo lo que lee su cuadre: renglones, una recepción, una factura ligada
        y un pago."""
        for _ in range(cuantos):
            pedido = base._pedido(g, rosales, demo)
            base._recibir_el_cemento(almacenista, pedido, foto)
            base._ligar(g, admin, pedido, factura_por(next(folios), "1000.00", "160.00"))
            base._pagar(contabilidad, pedido, "100.00")

    def consultas(cuantos: int) -> int:
        with CaptureQueriesContext(connection) as hechas:
            html = client.get(reverse("compras:pagos", args=[g.obra.pk])).text
        # Control: salen todos, cada uno con su cuadre.
        renglones = elementos(html, "[data-pedido]")
        assert len(renglones) == cuantos
        assert all(_texto(elemento(r, "[data-cifra=facturado]")) == "$1,160.00" for r in renglones)
        return len(hechas)

    client.force_login(contabilidad)
    agregar(3)
    con_3 = consultas(3)
    agregar(9)
    con_12 = consultas(12)

    assert con_12 == con_3


@pytest.fixture
def auditor(g, admin):
    """Ve pedidos y pagos, pero no costos (ningún rol de serie es así)."""
    usuario = crear_usuario("auditor")
    auditoria = Rol.objects.create(
        nombre="Auditoría", permisos=[Accion.VER_PEDIDOS, Accion.VER_PAGOS]
    )
    asignar_rol(admin, usuario, auditoria, g.obra)
    return usuario


# Lo recibido, lo facturado y las diferencias de A, B, C y D.
MONTOS_DEL_CUADRE = [
    D(m)
    for m in (
        "2498.29",
        "2499.80",
        "1.51",
        "8.75",
        "749.49",
        "2245.07",
        "1740.00",
        "433.34",
        "1160.00",
        "455.29",
        "726.66",
    )
]


def test_quien_no_ve_costos_no_ve_el_cuadre_de_la_lista_ni_lo_filtra(
    client, g, contabilidad, auditor, pedidos
):
    client.force_login(auditor)
    url = reverse("compras:pagos", args=[g.obra.pk])
    respuesta = client.get(url, {"cuadre": "pagado_sobre_facturado"})

    assert respuesta.status_code == 200
    # Que un pedido tenga una diferencia dice algo de sus montos: el filtro no le aplica.
    assert _que_salen(respuesta.text, pedidos) == ["D", "C", "B", "A"]
    assert not elementos(respuesta.text, "[data-cifra]")
    assert not elementos(respuesta.text, "[data-diferencia]")
    assert not elementos(respuesta.text, "#filtro-del-cuadre")
    assert "sin factura" not in respuesta.text
    for monto in MONTOS_DEL_CUADRE:
        assert not muestra_monto(respuesta, monto), monto

    # Control: en la misma pantalla y con el mismo filtro, quien ve costos sí lee el cuadre.
    client.force_login(contabilidad)
    respuesta = client.get(url, {"cuadre": "pagado_sobre_facturado"})

    assert _que_salen(respuesta.text, pedidos) == ["A"]
    assert elemento(respuesta.text, "#filtro-del-cuadre")
    for monto in ("2498.29", "2499.80", "1.51", "8.75"):
        assert muestra_monto(respuesta, D(monto)), monto
    respuesta = client.get(url)
    for monto in MONTOS_DEL_CUADRE:
        assert muestra_monto(respuesta, monto), monto
    assert "sin factura" in elemento(respuesta.text, f"[data-pedido={pedidos['B'].folio}]")

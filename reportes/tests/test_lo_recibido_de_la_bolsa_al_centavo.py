"""Lo recibido de la bolsa de la obra se cuenta como lo pedido (spec #94, ticket #105): por renglón
del pedido, su cantidad neta (lo llegado menos lo devuelto, juntos si son del mismo día) por su
precio, sin IVA, al centavo con la mitad hacia arriba. Cada día vale su acumulado menos el del día
anterior, así que una semana es el acumulado a su fin menos el de la semana anterior: las semanas
suman el total, y una puede diferir un centavo de su cantidad por el precio.

En Arboleda la semana de la obra empieza en lunes: los lunes 5, 12 y 19 de octubre de 2026 abren
las suyas, y hoy es el martes 20. El caso: un artículo de la bolsa de 3 pza que compras pide a
$33.3334, un renglón que vale $100.00 (3 × 33.3334 son 100.0002).
"""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from compras import bolsa, devoluciones, pedidos, recepciones
from obras import avisos
from reportes.tests import test_costo as base
from reportes.tests.test_excel import _filas, _libro
from reportes.tests.test_reporte_de_la_bolsa import ARTICULOS, _tabla, _url, _url_del_excel
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

_hoy, g = base._hoy, base.g
almacenista, cemex, robledo, foto = base.almacenista, base.cemex, base.robledo, base.foto

HOY = base.HOY  # martes 20 de octubre


def _octubre(dia: int) -> datetime.date:
    return datetime.date(2026, 10, dia)


LUNES = (5, 12, 19)  # los de octubre, que abren las semanas de la obra


class Entregas:
    """Lo que llega y se devuelve de un pedido de la bolsa (`pedido`). Cada entrega y cada
    devolución va a las 9 h de la obra del día que se da (o a la hora en UTC que se da), y el
    reloj vuelve a hoy."""

    def __init__(self, g, almacenista, foto, time_machine, pedido):
        self.g, self.almacenista, self.foto = g, almacenista, foto
        self.time_machine = time_machine
        self.pedido = pedido
        self.recibidas = []

    def llegan(self, cantidades: dict, dia: datetime.date | None = None, *, en_utc=None) -> None:
        """`cantidades`: {artículo: cantidad}, de sus renglones en este pedido."""
        self._al(dia, en_utc)
        de_cada_renglon = {
            self.pedido.renglones.get(articulo=articulo): D(cantidad)
            for articulo, cantidad in cantidades.items()
        }
        self.recibidas.append(
            recepciones.recibir(
                self.almacenista,
                self.pedido,
                de_cada_renglon,
                ficha_de_la_foto=self.foto(self.pedido),
            )
        )
        base._el_dia(self.time_machine, HOY)

    def se_devuelven(self, cantidades: dict, dia: datetime.date) -> None:
        """De la última entrega: `cantidades`, {artículo: cantidad}."""
        self._al(dia, None)
        recepcion = self.recibidas[-1]
        devoluciones.devolver(
            self.almacenista,
            recepcion,
            {
                recepcion.renglones.get(renglon__articulo=articulo): D(cantidad)
                for articulo, cantidad in cantidades.items()
            },
            motivo="Vienen rotos",
        )
        base._el_dia(self.time_machine, HOY)

    def _al(self, dia, en_utc) -> None:
        if en_utc is not None:
            self.time_machine.move_to(en_utc, tick=False)
        else:
            base._el_dia(self.time_machine, dia)


@pytest.fixture
def pedir(g, almacenista, cemex, robledo, foto, time_machine):
    """Compras pide a Cemex, el jueves 1, los renglones dados: [(artículo, cantidad, precio)] o
    con el excedente y su motivo al final."""

    def pedido(*renglones) -> Entregas:
        base._el_dia(time_machine, _octubre(1))
        creado = pedidos.crear(
            g.compras,
            g.obra,
            cemex,
            robledo,
            [
                pedidos.Renglon(
                    articulo,
                    D(cantidad),
                    D(precio),
                    excedente=D(excedente[0]) if excedente else D(0),
                    motivo_del_excedente=excedente[1] if excedente else "",
                )
                for articulo, cantidad, precio, *excedente in renglones
            ],
        )
        base._el_dia(time_machine, HOY)
        return Entregas(g, almacenista, foto, time_machine, creado)

    return pedido


@pytest.fixture
def conectores(g):
    """El artículo de la bolsa: 3 pza de conectores de cobre."""
    return bolsa.pedir(g.residente, g.obra, "Conectores de cobre", "pza", D("3"))


@pytest.fixture
def tres_pza(pedir, conectores):
    """El pedido de las 3 pza a $33.3334."""
    return pedir((conectores, "3", "33.3334"))


def _recibido(html: str) -> str:
    return texto(elemento(html, "[data-etiqueta=Recibido]"))


def _monto(leido: str) -> D:
    """Un monto leído en la pantalla («$1,234.56», o con el signo menos delante) como Decimal."""
    return D(leido.replace("\N{MINUS SIGN}", "-").replace("$", "").replace(",", ""))


class Pantalla:
    """Lo que dice el reporte de la bolsa a una fecha: cada semana (el día y mes en que empieza,
    y lo recibido en ella), el total recibido y cada artículo (folio, pedido y recibido)."""

    def __init__(self, html: str):
        self.html = html
        self.semanas = [
            (re.search(r"Del (\d\d/\d\d)/", fila)[1], _recibido(fila))
            for fila in elementos(html, "[data-semana-de-la-bolsa]")
        ]
        total = elementos(html, "[data-total-recibido]")
        self.total = _recibido(total[0]) if total else None
        self.articulos = [
            (
                re.search(r"B-\d+", fila)[0],
                texto(elemento(fila, "[data-etiqueta=Pedido]")),
                _recibido(fila),
            )
            for fila in elementos(html, "[data-articulo-de-la-bolsa]")
        ]


@pytest.fixture
def pantalla(client, g):
    """El reporte de la bolsa que ve compras al día dado (hoy, sin él)."""

    def al(dia: datetime.date = HOY) -> Pantalla:
        client.force_login(g.compras)
        respuesta = client.get(_url(g.obra, al=dia.isoformat()))
        assert respuesta.status_code == 200
        return Pantalla(respuesta.text)

    return al


# Un pedido recibido en varias entregas vale su subtotal.


def test_tres_entregas_una_por_semana_valen_el_subtotal_y_cada_semana_lo_suyo(
    tres_pza, conectores, pantalla
):
    for lunes in LUNES:
        tres_pza.llegan({conectores: "1"}, _octubre(lunes))

    reporte = pantalla()

    # Antes de la spec #94 decían $33.33 tres veces.
    assert reporte.semanas == [("05/10", "$33.33"), ("12/10", "$33.34"), ("19/10", "$33.33")]
    assert reporte.total == "$100.00"
    assert reporte.articulos == [("B-1", "$100.00", "$100.00")]


def test_las_tres_juntas_valen_lo_mismo_en_su_semana(tres_pza, conectores, pantalla):
    tres_pza.llegan({conectores: "3"}, _octubre(5))

    reporte = pantalla()

    assert reporte.semanas == [("05/10", "$100.00"), ("12/10", "$0.00"), ("19/10", "$0.00")]
    assert reporte.total == "$100.00"


# Cambiar la fecha de «Recibido al» no cambia lo de una semana ya pasada.


@pytest.mark.parametrize(
    ("al", "semanas", "total"),
    [
        (_octubre(12), [("05/10", "$33.33"), ("12/10", "$33.34")], "$66.67"),
        (_octubre(11), [("05/10", "$33.33")], "$33.33"),
        # Control: a hoy, la semana del 5 sigue en lo suyo.
        (HOY, [("05/10", "$33.33"), ("12/10", "$33.34"), ("19/10", "$33.33")], "$100.00"),
    ],
    ids=["al-lunes-12", "al-domingo-11", "a-hoy"],
)
def test_lo_de_una_semana_pasada_no_cambia_con_la_fecha(
    tres_pza, conectores, pantalla, al, semanas, total
):
    for lunes in LUNES:
        tres_pza.llegan({conectores: "1"}, _octubre(lunes))

    reporte = pantalla(al)

    assert (reporte.semanas, reporte.total) == (semanas, total)


# Dos entregas de la misma semana van en una fila; una semana sin entregas, en cero.


def test_dos_entregas_de_la_misma_semana_salen_en_una_fila(tres_pza, conectores, pantalla):
    for dia in (5, 7, 12):  # lunes, miércoles y lunes
        tres_pza.llegan({conectores: "1"}, _octubre(dia))

    reporte = pantalla()

    assert reporte.semanas == [("05/10", "$66.67"), ("12/10", "$33.33"), ("19/10", "$0.00")]
    assert reporte.total == "$100.00"


def test_una_semana_sin_entregas_dice_cero_sin_mover_las_demas(tres_pza, conectores, pantalla):
    tres_pza.llegan({conectores: "1"}, _octubre(5))
    tres_pza.llegan({conectores: "2"}, _octubre(19))

    reporte = pantalla()

    assert reporte.semanas == [("05/10", "$33.33"), ("12/10", "$0.00"), ("19/10", "$66.67")]
    assert reporte.total == "$100.00"


def test_lo_del_domingo_en_la_noche_es_de_su_semana_en_la_hora_de_la_obra(
    tres_pza, conectores, pantalla
):
    tres_pza.llegan({conectores: "1"}, _octubre(5))
    # Domingo 11 a las 23:30 en la hora de la obra (UTC-6): en UTC ya es el lunes 12.
    tres_pza.llegan(
        {conectores: "1"}, en_utc=datetime.datetime(2026, 10, 12, 5, 30, tzinfo=datetime.UTC)
    )
    tres_pza.llegan({conectores: "1"}, _octubre(19))

    reporte = pantalla()

    assert reporte.semanas == [("05/10", "$66.67"), ("12/10", "$0.00"), ("19/10", "$33.33")]
    assert reporte.total == "$100.00"


# Lo devuelto al proveedor.


def test_una_devolucion_parcial_baja_lo_recibido_al_centavo_y_las_filas_suman_el_total(
    tres_pza, conectores, pantalla
):
    tres_pza.llegan({conectores: "1"}, _octubre(5))
    tres_pza.llegan({conectores: "1"}, _octubre(12))
    tres_pza.se_devuelven({conectores: "1"}, _octubre(14))  # miércoles
    tres_pza.llegan({conectores: "1"}, _octubre(19))

    reporte = pantalla()

    # Antes de la spec #94, las filas sumaban $66.66 contra un pie de $66.67.
    assert reporte.semanas == [("05/10", "$33.33"), ("12/10", "$0.00"), ("19/10", "$33.34")]
    assert reporte.total == "$66.67"
    # Lo devuelto vuelve a quedar por pedir: lo pedido baja a 2 pza, igual que lo recibido.
    assert reporte.articulos == [("B-1", "$66.67", "$66.67")]


def test_una_recepcion_y_una_devolucion_del_mismo_dia_cuentan_juntas(
    tres_pza, conectores, pantalla
):
    tres_pza.llegan({conectores: "2"}, _octubre(5))
    tres_pza.se_devuelven({conectores: "1"}, _octubre(5))
    tres_pza.llegan({conectores: "1"}, _octubre(12))

    reporte = pantalla()

    # Contarlas por separado daría $33.34 y $33.33.
    assert reporte.semanas == [("05/10", "$33.33"), ("12/10", "$33.34"), ("19/10", "$0.00")]
    assert reporte.total == "$66.67"
    assert reporte.articulos == [("B-1", "$66.67", "$66.67")]


# Lo que llegó de más y el excedente del pedido.


def test_lo_que_llego_de_mas_cuenta_a_su_precio_sin_tope_y_devolverlo_lo_baja(
    g, tres_pza, conectores, pantalla
):
    tres_pza.llegan({conectores: "4"}, _octubre(5))  # una de más

    con_la_de_mas = pantalla()

    assert any("llegó más de lo pedido" in r.aviso.texto for r in avisos.bandeja(g.compras))
    assert con_la_de_mas.total == "$133.33"
    assert con_la_de_mas.articulos == [("B-1", "$100.00", "$133.33")]

    tres_pza.se_devuelven({conectores: "1"}, _octubre(14))

    devuelta = pantalla()

    assert devuelta.semanas == [
        ("05/10", "$133.33"),
        ("12/10", "\N{MINUS SIGN}$33.33"),
        ("19/10", "$0.00"),
    ]
    assert devuelta.total == "$100.00"
    assert devuelta.articulos == [("B-1", "$100.00", "$100.00")]


def test_un_pedido_con_excedente_recibido_completo_vale_lo_pedido(g, pedir, pantalla):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    del_pedido = pedir((guantes, "3", "33.3334", "1", "Vienen en caja de 3"))
    del_pedido.llegan({guantes: "3"}, _octubre(5))

    reporte = pantalla()

    assert reporte.articulos == [("B-1", "$100.00", "$100.00")]
    assert reporte.total == "$100.00"


# Lo recibido por artículo va al centavo por renglón del pedido y suma el total. Las pijas van en
# dos pedidos de 3 a $1.005 ($3.02 cada renglón, $6.04 las 6) y las 2 brocas, a $88.40 en el
# primero.


@pytest.fixture
def pijas(g):
    return bolsa.pedir(g.residente, g.obra, "Pijas", "pieza", D("6"))


@pytest.fixture
def brocas(g):
    return bolsa.pedir(g.residente, g.obra, "Brocas", "pieza", D("2"))


@pytest.fixture
def de_las_pijas(pedir, pijas, brocas):
    """Los dos pedidos: el primero con 3 pijas y las brocas, el segundo con las otras 3."""
    return (
        pedir((pijas, "3", "1.005"), (brocas, "2", "88.40")),
        pedir((pijas, "3", "1.005")),
    )


def _suma_por_articulo(reporte: Pantalla) -> D:
    return sum((_monto(recibido) for *_, recibido in reporte.articulos), D(0))


def test_las_pijas_de_un_renglon_una_por_semana_valen_lo_que_ese_renglon(
    de_las_pijas, pijas, pantalla
):
    primero, _ = de_las_pijas
    for lunes in LUNES:
        primero.llegan({pijas: "1"}, _octubre(lunes))

    reporte = pantalla()

    assert reporte.semanas == [("05/10", "$1.01"), ("12/10", "$1.00"), ("19/10", "$1.01")]
    assert reporte.articulos == [("B-1", "$6.04", "$3.02"), ("B-2", "$176.80", "$0.00")]
    assert reporte.total == "$3.02"
    assert _suma_por_articulo(reporte) == _monto(reporte.total)


def test_una_pija_de_cada_pedido_vale_lo_suyo_en_cada_renglon(de_las_pijas, pijas, pantalla):
    for del_pedido in de_las_pijas:
        del_pedido.llegan({pijas: "1"}, _octubre(5))

    reporte = pantalla()

    # 1.01 de cada renglón: redondear por artículo o por día daría $2.01 (2.010).
    assert reporte.articulos == [("B-1", "$6.04", "$2.02"), ("B-2", "$176.80", "$0.00")]
    assert reporte.semanas[0] == ("05/10", "$2.02")
    assert reporte.total == "$2.02"
    assert _suma_por_articulo(reporte) == _monto(reporte.total)


# El Excel dice las mismas cifras que la pantalla.


def test_el_excel_dice_lo_recibido_por_semana_y_por_articulo_al_centavo(
    client, g, tres_pza, conectores
):
    for lunes in LUNES:
        tres_pza.llegan({conectores: "1"}, _octubre(lunes))
    client.force_login(g.compras)

    filas = _filas(_libro(client.get(_url_del_excel(g.obra))))

    assert [(fila[0], fila[2]) for fila in _tabla(filas, "Semana del", "Al", "Recibido")] == [
        (datetime.datetime(2026, 10, 5), D("33.33")),
        (datetime.datetime(2026, 10, 12), D("33.34")),
        (datetime.datetime(2026, 10, 19), D("33.33")),
        ("Total", D("100.00")),
    ]
    assert [(fila[0], *fila[-2:]) for fila in _tabla(filas, *ARTICULOS)] == [
        ("B-1", D("100.00"), D("100.00")),
        ("Total", D("100.00"), D("100.00")),
    ]


# El reporte no consulta por renglón, por día ni por semana.


@pytest.mark.parametrize("url", [_url, _url_del_excel], ids=["pantalla", "excel"])
def test_no_consulta_por_renglon_por_dia_ni_por_semana(client, g, pedir, tres_pza, conectores, url):
    client.force_login(g.compras)

    def consultas() -> int:
        with CaptureQueriesContext(connection) as hechas:
            assert client.get(url(g.obra)).status_code == 200
        return len(hechas)

    tres_pza.llegan({conectores: "1"}, _octubre(5))
    consultas()  # lo que se queda en la sesión
    con_uno = consultas()
    casco = bolsa.pedir(g.residente, g.obra, "Casco blanco", "pieza", D("3"))
    lentes = bolsa.pedir(g.residente, g.obra, "Lentes de seguridad", "pieza", D("10"))
    otro = pedir((casco, "3", "45.5050"), (lentes, "10", "17.3333"))
    otro.llegan({casco: "3", lentes: "10"}, _octubre(12))
    otro.se_devuelven({lentes: "2"}, _octubre(14))
    tres_pza.llegan({conectores: "1"}, _octubre(19))

    assert consultas() == con_uno


# La nota de las semanas.

NOTA_DE_LAS_SEMANAS = (
    "Cada semana lleva lo recibido en ella menos lo devuelto al proveedor en ella, al centavo como "
    "su pedido: una semana puede diferir un centavo de su cantidad por el precio."
)


def test_la_nota_de_las_semanas_dice_que_van_al_centavo_como_su_pedido(
    tres_pza, conectores, pantalla
):
    tres_pza.llegan({conectores: "1"}, _octubre(5))

    html = pantalla().html

    assert texto(elemento(html, "[data-nota-de-las-semanas]")) == NOTA_DE_LAS_SEMANAS


def test_sin_nada_recibido_a_la_fecha_no_sale_la_nota_de_las_semanas(
    tres_pza, conectores, pantalla
):
    tres_pza.llegan({conectores: "1"}, _octubre(5))

    html = pantalla(_octubre(3)).html

    assert texto(elemento(html, "[data-sin-recibido]")) == (
        "No se ha recibido nada de la bolsa al 03/10/2026."
    )
    assert elementos(html, "[data-nota-de-las-semanas]") == []

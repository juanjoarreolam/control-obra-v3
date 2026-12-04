"""Los folios del insumo en el pedido nuevo (spec #745, ticket #747): el encabezado de cada insumo
dice una sola vez los folios de las requisiciones de las que viene, de la más antigua a la más
nueva, y junto al «Total» de un insumo que viene de más de una requisición una línea dice que
primero se surte la más antigua. El PDF lee la misma regla y dice lo mismo que antes.

El caso base es `cemento_en_dos_requisiciones`: R-1, la más antigua, pide cemento 4 bultos en
Muros E1 y 6 en Muros E2, y arena 0.8 m3 en Muros E1; R-2 pide cemento 2 en Cimentación E1, 1 en
Muros E1, 2 en Muros E2 y 3 en Muros E3. Cemex cotiza el cemento a $195 el bulto, la arena a $380
el m3 y los guantes de carnaza de la bolsa (2 par, B-1) a $85."""

import pytest

from compras import pedidos, proveedores
from compras.tests import test_pdf_del_pedido_por_insumo as pdf_por_insumo
from compras.tests import test_pedido_nuevo_por_insumo as nuevo
from compras.tests import test_pedido_nuevo_por_lote_y_partida as por_lote
from compras.tests.utiles import arboleda, cemento_en_dos_requisiciones
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

robledo = nuevo.robledo
_url = nuevo._url
_seccion, _partidas = por_lote._seccion, por_lote._partidas

LA_MAS_ANTIGUA = "Si pides menos, se surte primero la requisición más antigua."


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def html(client, g, cemex, robledo):
    cemento_en_dos_requisiciones(g, cemex)
    client.force_login(g.compras)
    return client.get(_url(g, cemex)).text


def _encabezado(html: str, nombre: str) -> str:
    return elemento(_seccion(html, nombre), "[data-encabezado-del-insumo]")


def _folios(html: str, nombre: str) -> str:
    return texto(elemento(_encabezado(html, nombre), "[data-folios-del-insumo]"))


def _total(html: str, nombre: str) -> str:
    return elemento(_seccion(html, nombre), "[data-total-a-pedir]")


# Los folios en el encabezado del insumo.


def test_el_encabezado_del_cemento_dice_cada_folio_una_vez(html):
    # La R-1 trae dos renglones del cemento y la R-2 cuatro.
    assert _folios(html, "Cemento gris") == "R-1, R-2"


def test_el_encabezado_va_de_la_requisicion_mas_antigua_aunque_el_primer_renglon_sea_de_la_otra(
    html,
):
    # El primer renglón en la pantalla es Cimentación del Edificio 1, que solo pide la R-2.
    [(_, primeros), *_] = _partidas(html, "Cemento gris")
    assert primeros[0][0] == "Cimentación"
    assert _folios(html, "Cemento gris").startswith("R-1")


def test_el_encabezado_de_la_arena_dice_solo_su_requisicion(html):
    assert _folios(html, "Arena") == "R-1"


def test_el_articulo_de_la_bolsa_lleva_su_folio_y_ningun_folio_de_requisicion(html):
    encabezado = _encabezado(html, "Guantes de carnaza")

    assert "B-1" in texto(encabezado)
    assert "data-folios-del-insumo" not in encabezado
    assert "R-1" not in texto(encabezado) and "R-2" not in texto(encabezado)
    # Control: el cemento sí los lleva.
    assert "data-folios-del-insumo" in _encabezado(html, "Cemento gris")


def test_los_renglones_de_las_partidas_siguen_sin_folio(html):
    tabla = elemento(_seccion(html, "Cemento gris"), "[data-partidas]")

    renglones = [texto(r) for r in elementos(tabla, "[data-campo-del-pedido]")]
    assert len(renglones) == 4
    for renglon in renglones:
        assert "R-1" not in renglon and "R-2" not in renglon
    # Control: el encabezado del mismo insumo sí los dice.
    assert _folios(html, "Cemento gris") == "R-1, R-2"


# El PDF lee la misma regla.


def test_el_pdf_del_pedido_dice_los_mismos_folios(g, cemex, robledo):
    cemento_en_dos_requisiciones(g, cemex)
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))

    tabla = pdf_por_insumo._tabla(pedidos.pdf(pedido))

    assert [(descripcion, origen) for _, descripcion, origen, *_ in tabla] == [
        ("Arena", "R-1"),
        ("Cemento gris", "R-1, R-2"),
        ("Guantes de carnaza", "B-1 · bolsa de la obra"),
    ]


# La línea junto al «Total».


def test_junto_al_total_del_cemento_una_linea_dice_que_se_surte_primero_la_mas_antigua(html):
    total = _total(html, "Cemento gris")

    assert texto(elemento(total, "[data-orden-del-reparto]")) == LA_MAS_ANTIGUA


@pytest.mark.parametrize("nombre", ["Arena", "Guantes de carnaza"])
def test_sin_la_linea_cuando_el_insumo_viene_de_una_sola_requisicion_o_de_la_bolsa(html, nombre):
    assert "data-orden-del-reparto" not in _seccion(html, nombre)
    assert LA_MAS_ANTIGUA not in texto(_seccion(html, nombre))
    # Control: el mismo bloque del «Total» sí sale, con su «Por pedir».
    assert "Por pedir" in texto(_total(html, nombre))

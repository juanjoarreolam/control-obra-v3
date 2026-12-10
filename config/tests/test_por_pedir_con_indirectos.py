"""El pendiente «Renglones por pedir» cuenta aparte los artículos de indirectos (spec #36, ticket
#52), y su título nombra «Bolsa» e «Indirectos». Los datos, en `compras.tests.indirectos`: R pide
B-1 a la bolsa de la obra y B-2 y B-3 a la de indirectos; CA-1 lleva el cemento, B-1 y B-2."""

import pytest

from compras import bolsa
from compras.tests import indirectos as datos
from compras.tests.utiles import requisitar
from config import pendientes

pytestmark = pytest.mark.django_db

g, cemex, robledo, caso = datos.g, datos.cemex, datos.robledo, datos.caso


def _por_pedir(g) -> tuple[str, str, str, str]:
    """(título, detalle, cifra, unidad) del pendiente de compras."""
    (pendiente,) = [p for p in pendientes.de(g.compras) if p.que == "Renglones por pedir"]
    return pendiente.titulo, pendiente.detalle, pendiente.cifra, pendiente.unidad


def test_cuenta_aparte_los_de_indirectos_y_su_titulo_los_nombra(caso):
    assert _por_pedir(caso.g) == (
        "Bolsa y Indirectos",
        "1 de la bolsa de la obra · 2 de la bolsa de indirectos",
        "3",
        "renglones",
    )


def test_emitido_ca_1_solo_quedan_los_de_indirectos(caso):
    caso.cotizar()

    caso.ca_1()

    assert _por_pedir(caso.g) == ("Indirectos", "1 de la bolsa de indirectos", "1", "renglón")


def test_con_renglones_de_requisicion_por_pedir_los_cuenta_primero(caso):
    g = caso.g
    requisitar(g, (g.muros(1), "MAT-CEM", "10"), (g.muros(1), "MAT-ARE", "1"))

    assert _por_pedir(g) == (
        "R-1, Bolsa y Indirectos",
        "2 de requisición · 1 de la bolsa de la obra · 2 de la bolsa de indirectos",
        "5",
        "renglones",
    )


def test_el_cancelado_sale_del_pendiente(caso):
    bolsa.cancelar(caso.g.residente, caso.b3, "Ya hay tóner en la oficina")

    assert _por_pedir(caso.g) == (
        "Bolsa y Indirectos",
        "1 de la bolsa de la obra · 1 de la bolsa de indirectos",
        "2",
        "renglones",
    )

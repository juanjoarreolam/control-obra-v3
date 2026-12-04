"""Salidas y devoluciones al almacén a la vez, con el arnés de hilos: la primera se detiene al
entrar a la unidad de trabajo del almacén, con su insumo ya bloqueado, y la otra espera."""

from decimal import Decimal as D

import pytest

from almacen import libro, salidas
from almacen.tests.test_salidas import obra_con_almacen
from obras.tests.utiles import crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def primera_detenida(monkeypatch):
    return hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")


def test_dos_salidas_a_la_vez_que_juntas_rebasan_la_explosion_marcan_la_que_la_rebasa(
    primera_detenida,
):
    """La segunda decide si queda «fuera de explosión» viendo ya cargada a la primera."""
    g = obra_con_almacen()
    cuadrilla = crear_usuario("cabo")
    cemento = g.entra("MAT-CEM", "10")
    muros = g.muros(1)  # lleva 4 bultos de cemento

    def sale_3():
        return salidas.registrar(g.almacenista, cemento, muros, D("3"), recibe=cuadrilla)

    uno, otro = hilos.la_segunda_espera(primera_detenida, sale_3, sale_3)

    assert [h.resultado().fuera_de_explosion for h in (uno, otro)] == [False, True]
    assert libro.existencia(cemento) == D("4")
    assert libro.cargado([muros]) == {(muros.pk, cemento.pk): D("6")}


def test_dos_salidas_a_la_vez_del_mismo_insumo_nunca_rebasan_la_existencia(primera_detenida):
    g = obra_con_almacen()
    cuadrilla = crear_usuario("cabo")
    cemento = g.entra("MAT-CEM", "10")

    def sale_6():
        return salidas.registrar(g.almacenista, cemento, g.muros(1), D("6"), recibe=cuadrilla)

    uno, otro = hilos.la_segunda_espera(primera_detenida, sale_6, sale_6)

    uno.resultado()
    with pytest.raises(libro.MovimientoRechazado, match="hay 4 bulto"):
        otro.resultado()
    assert libro.existencia(cemento) == D("4")


def test_dos_devoluciones_a_la_vez_de_la_misma_salida_no_devuelven_mas_de_lo_que_salio(
    primera_detenida,
):
    g = obra_con_almacen()
    cuadrilla = crear_usuario("cabo")
    cemento = g.entra("MAT-CEM", "10")
    muros = g.muros(1)
    salida = salidas.registrar(g.almacenista, cemento, muros, D("3"), recibe=cuadrilla)

    def regresan_2():
        return salidas.devolver(g.almacenista, salida, D("2"))

    uno, otro = hilos.la_segunda_espera(primera_detenida, regresan_2, regresan_2)

    uno.resultado()
    with pytest.raises(salidas.SalidaRechazada, match="Quedan 1 bulto"):
        otro.resultado()
    assert libro.existencia(cemento) == D("9")
    assert libro.cargado([muros]) == {(muros.pk, cemento.pk): D("1")}

"""Desde dos obras de un mismo almacén, a la vez (spec #210, ticket #215): el cemento de Cumbres no
queda con dos ajustes por autorizar, ni Cumbres con dos conteos abiertos."""

from decimal import Decimal as D

import pytest

from almacen import ajustes, conteos, libro
from almacen.models import Ajuste, Conteo
from almacen.tests.test_salidas import obra_con_almacen
from tests import hilos
from tests.almacen_compartido import comparten

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def etapas():
    uno, dos = obra_con_almacen("Cumbres Etapa 1"), obra_con_almacen("Cumbres Etapa 2")
    comparten(dos.obra, con=uno.obra)
    uno.entra("MAT-CEM", "10")
    return uno, dos


def test_dos_solicitudes_del_mismo_insumo_desde_dos_obras_dejan_un_ajuste(monkeypatch, etapas):
    def solicita(g):
        cemento = g.insumo("MAT-CEM")
        return lambda: ajustes.solicitar(
            g.almacenista, cemento, D("1"), en_mas=False, motivo="merma"
        )

    detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")

    primera, segunda = hilos.la_segunda_espera(detenida, *(solicita(g) for g in etapas))

    ajuste = primera.resultado()
    with pytest.raises(ajustes.AjusteRechazado, match="ya tiene un ajuste por autorizar"):
        segunda.resultado()
    assert Ajuste.objects.get() == ajuste


def test_dos_conteos_abiertos_a_la_vez_desde_dos_obras_dejan_uno(etapas):
    hechos = hilos.a_la_vez(
        *(lambda g=g: conteos.crear(g.almacenista, g.obra, todos=True) for g in etapas)
    )

    abiertos, rechazos = [], []
    for hecho in hechos:
        try:
            abiertos.append(hecho.resultado())
        except conteos.ConteoRechazado as error:
            rechazos.append(str(error))

    assert len(abiertos) == len(rechazos) == 1
    assert "Ya hay un conteo físico abierto en el almacén" in rechazos[0]
    assert Conteo.objects.get() == abiertos[0]

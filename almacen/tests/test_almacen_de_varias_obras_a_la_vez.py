"""Dos obras que comparten almacén lo mueven a la vez: se forman en fila en la existencia común, con
el arnés de hilos."""

from decimal import Decimal as D

import pytest

from almacen import libro, salidas
from almacen.models import Existencia
from almacen.tests.almacen_comun import compartir
from almacen.tests.test_salidas import obra_con_almacen
from almacen.unidades import Cantidad
from obras.tests.utiles import crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

CEMENTO, ARENA = "MAT-CEM", "MAT-ARE"


@pytest.fixture
def etapas():
    una, otra = obra_con_almacen("Etapa 1"), obra_con_almacen("Etapa 2")
    compartir(una.obra, otra.obra)
    return una, otra


@pytest.fixture
def detenida(monkeypatch):
    return hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")


def test_dos_salidas_de_6_desde_dos_obras_con_10_pasa_una_y_la_otra_dice_hay_4(etapas, detenida):
    una, otra = etapas
    cabo = crear_usuario("cabo")
    una.entra(CEMENTO, "10")

    def sale_6(de):
        return lambda: salidas.registrar(
            de.almacenista, de.insumo(CEMENTO), de.muros(1), D("6"), recibe=cabo
        )

    primera, segunda = hilos.la_segunda_espera(detenida, sale_6(una), sale_6(otra))

    primera.resultado()
    with pytest.raises(libro.MovimientoRechazado, match="hay 4 bulto"):
        segunda.resultado()
    assert libro.existencia(una.insumo(CEMENTO)) == D("4")


def test_cemento_y_arena_en_distinto_orden_desde_dos_obras_terminan_las_dos(etapas, detenida):
    una, otra = etapas
    una.entra(CEMENTO, "10")
    una.entra(ARENA, "10")

    def saca(de, *claves):
        def sacar():
            insumos = [de.insumo(clave) for clave in claves]
            with libro.unidad_de_trabajo(insumos) as trabajo:
                for insumo in insumos:
                    trabajo.salida(insumo, Cantidad(D("1")), origen=de.obra, quien=de.almacenista)

        return sacar

    primera, segunda = hilos.la_segunda_espera(
        detenida, saca(una, CEMENTO, ARENA), saca(otra, ARENA, CEMENTO)
    )

    primera.resultado()
    segunda.resultado()
    assert libro.existencias(una.obra) == {
        una.insumo(CEMENTO).pk: D("8"),
        una.insumo(ARENA).pk: D("8"),
    }


def test_las_primeras_entradas_de_las_mismas_claves_a_la_vez_dejan_una_sola_existencia(
    etapas, detenida
):
    """Ninguna de las dos tiene fila todavía: la segunda espera a que la primera las confirme."""
    una, otra = etapas

    def entra(de, *claves):
        def entrar():
            insumos = [de.insumo(clave) for clave in claves]
            with libro.unidad_de_trabajo(insumos) as trabajo:
                for insumo in insumos:
                    trabajo.entrada(
                        insumo,
                        Cantidad(D("3")),
                        costo_unitario=D("200"),
                        origen=de.obra,
                        quien=de.almacenista,
                    )

        return entrar

    primera, segunda = hilos.la_segunda_espera(
        detenida, entra(una, CEMENTO, ARENA), entra(otra, ARENA, CEMENTO)
    )

    primera.resultado()
    segunda.resultado()
    assert sorted(Existencia.objects.values_list("clave", flat=True)) == [ARENA, CEMENTO]
    assert list(libro.existencias(otra.obra).values()) == [D("6"), D("6")]

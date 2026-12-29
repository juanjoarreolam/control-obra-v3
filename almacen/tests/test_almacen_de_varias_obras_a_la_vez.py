"""Dos obras que comparten almacén lo mueven a la vez: se forman en fila en la existencia común, con
el arnés de hilos."""

from decimal import Decimal as D

import pytest
from django.db import transaction

from almacen import almacenes, libro, salidas
from almacen.models import Existencia, ObraDelAlmacen
from almacen.tests.almacen_comun import compartir
from almacen.tests.test_salidas import obra_con_almacen
from almacen.unidades import Cantidad
from obras import parametros
from obras.tests.utiles import crear_administrador, crear_usuario
from presupuesto.models import Insumo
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


def test_mover_el_insumo_de_la_otra_obra_que_entro_espera_a_quien_le_cambia_la_unidad(etapas):
    """La unidad se abrió con el cemento de Etapa 1 para darlo de alta en Etapa 2: cubre también el
    de esta, así que espera a la publicación que se lo está cambiando a TON."""
    una, otra = etapas
    una.entra(CEMENTO, "10")
    cemento_1, cemento_2 = una.insumo(CEMENTO), otra.insumo(CEMENTO)

    def saca():
        with libro.unidad_de_trabajo([cemento_1], altas_en=[otra.obra]) as trabajo:
            trabajo.salida(cemento_2, Cantidad(D("1")), origen=otra.obra, quien=otra.almacenista)
            return Insumo.objects.get(pk=cemento_2.pk).unidad

    with transaction.atomic():
        Insumo.objects.filter(pk=cemento_2.pk).update(unidad="TON")
        sale = hilos.en_otro_hilo(saca)
        hilos.esperan_un_candado(1)

    assert sale.resultado() == "TON"
    assert libro.existencia(cemento_1) == D("9")


def test_la_primera_entrada_de_una_clave_no_espera_al_almacen_que_se_renombra_con_su_obra(
    monkeypatch,
):
    """El almacén se renombra con la obra ya soltada: quien lo mueve no espera a ese cambio. Con la
    obra todavía tomada, los dos se podrían trabar (ADR 0010)."""
    torre = obra_con_almacen("Torre Norte")
    administrador = crear_administrador()
    detenida = hilos.detener(monkeypatch, almacenes, "renombrar_con_la_obra")

    renombra = hilos.en_otro_hilo(
        lambda: parametros.cambiar(
            administrador,
            torre.obra,
            nombre="Torre Sur",
            fecha_de_corte=torre.obra.fecha_de_corte,
            umbral_de_autorizacion=torre.obra.umbral_de_autorizacion,
        )
    )
    detenida.esperar()
    try:
        entra = hilos.en_otro_hilo(lambda: torre.entra(CEMENTO, "10"))
        assert entra.termina_en(5), "la entrada espera a quien renombra la obra"
    finally:
        detenida.soltar()

    renombra.resultado()
    entra.resultado()
    assert almacenes.de(torre.obra).nombre == "Torre Sur"
    assert libro.existencia(torre.insumo(CEMENTO)) == D("10")


def test_dos_primeras_entradas_de_una_obra_sin_almacen_le_dan_uno_solo(monkeypatch):
    """La que dio de alta la versión anterior durante el despliegue lo recibe al moverse."""
    torre = obra_con_almacen("Torre Norte")
    suyo = almacenes.de(torre.obra)
    ObraDelAlmacen.objects.all().delete()
    suyo.delete()
    assert libro.existencias(torre.obra) == {}
    detenida = hilos.detener(monkeypatch, almacenes, "nace_con")

    primera, segunda = hilos.la_segunda_espera(
        detenida, lambda: torre.entra(CEMENTO, "10"), lambda: torre.entra(CEMENTO, "5")
    )

    primera.resultado()
    segunda.resultado()
    assert almacenes.de(torre.obra).nombre == "Torre Norte"
    assert ObraDelAlmacen.objects.count() == 1
    assert libro.existencia(torre.insumo(CEMENTO)) == D("15")

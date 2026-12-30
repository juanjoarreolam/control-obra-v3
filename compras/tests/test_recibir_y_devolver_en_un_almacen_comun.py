"""Recibir y devolver al proveedor en un almacén que surte a varias obras (spec #210, ticket #213):
cada obra recibe su pedido como siempre, lo recibido entra a la existencia común y solo se devuelve
lo que sigue en la bodega. La pantalla de Existencias, en
`almacen/tests/test_existencias_de_un_almacen_comun.py`.

El almacén de Cumbres Etapa 1 surte también a Cumbres Etapa 2; el de Los Fresnos, solo a ella."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro
from almacen.unidades import Cantidad
from compras import recepciones
from compras.tests.utiles import envio_de_devolver
from tests import hilos
from tests.cumbres_con_compras import CumbresEnPantalla, con_sesion
from tests.elementos import elemento, texto


@pytest.fixture
def m(archivos_en_memoria):
    return CumbresEnPantalla(archivos_en_memoria)


COMUN = ["120 bulto", "$205.00 / bulto", "$24,600.00"]


@pytest.mark.django_db
def test_lo_que_recibe_cada_obra_entra_a_la_existencia_y_al_costo_comunes(m):
    m.recibe_el_pedido(m.uno, "100", "200")
    m.recibe_el_pedido(m.dos, "20", "230")
    m.recibe_el_pedido(m.fresnos, "15", "190")

    assert m.lee(m.uno) == m.lee(m.dos) == COMUN
    assert m.lee(m.fresnos) == ["15 bulto", "$190.00 / bulto", "$2,850.00"]


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
@pytest.mark.parametrize("primero", ["etapa-1", "etapa-2"])
@pytest.mark.parametrize("es_nueva", [True, False], ids=["existencia-nueva", "existencia-de-antes"])
def test_recibir_en_las_dos_obras_a_la_vez_no_pierde_nada(monkeypatch, m, primero, es_nueva):
    if not es_nueva:  # la fila ya está, sin movimientos: la segunda no espera a que se inserte
        with libro.unidad_de_trabajo([m.uno.insumo("MAT-CEM")]):
            pass
    por_recibir = [(m.pide(m.uno, "100", "200"), "100"), (m.pide(m.dos, "20", "230"), "20")]
    if primero == "etapa-2":
        por_recibir.reverse()

    def recibe(pedido, bultos):
        cliente = con_sesion(m.tomas)
        envio = m.envio(cliente, pedido, bultos)
        return lambda: cliente.post(reverse("compras:recibir", args=[pedido.pk]), envio)

    operaciones = [recibe(*uno) for uno in por_recibir]
    detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")

    recepciones_a_la_vez = hilos.la_segunda_espera(detenida, *operaciones)

    assert [r.resultado().status_code for r in recepciones_a_la_vez] == [302, 302]
    assert m.lee(m.uno) == m.lee(m.dos) == COMUN


@pytest.mark.django_db
def test_solo_se_devuelve_lo_que_queda_en_la_bodega_aunque_lo_haya_sacado_la_otra_obra(m):
    recepcion = m.recibe_el_pedido(m.uno, "100", "200")
    de_la_otra = m.recibe_el_pedido(m.dos, "20", "230")
    libro.registrar_salida(
        m.dos.insumo("MAT-CEM"), Cantidad(D("110")), origen=de_la_otra, quien=m.tomas
    )
    cliente, url = con_sesion(m.tomas), reverse("compras:devolver", args=[recepcion.pk])

    def devuelve(bultos):
        return cliente.post(
            url, envio_de_devolver(cliente, recepcion, {"Cemento gris": bultos}, motivo="Rotos")
        )

    def por_pedir() -> list[D]:
        """Lo que quedó por pedir en la requisición de Etapa 1 y en la de Etapa 2."""
        renglones = [r.pedido.renglones.get() for r in (recepcion, de_la_otra)]
        return [renglon.renglon_de_requisicion.por_pedir for renglon in renglones]

    rechazada = devuelve("11")

    assert rechazada.status_code == 200
    assert "hay 10 bulto" in texto(elemento(rechazada.text, "[data-errores-de-la-devolucion]"))
    assert not recepcion.devoluciones.exists()
    assert (por_pedir(), m.lee(m.dos)[0]) == ([0, 0], "10 bulto")

    assert devuelve("10").status_code == 302

    assert por_pedir() == [10, 0]
    assert libro.existencias(m.uno.obra) == libro.existencias(m.dos.obra) == {}
    # El pedido de Etapa 2 sigue con sus 20 recibidos.
    assert not de_la_otra.devoluciones.exists()
    recibidos = recepciones.recibido(de_la_otra.pedido)
    assert list(recibidos.values()) == [20]

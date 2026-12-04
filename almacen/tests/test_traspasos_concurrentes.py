"""Traspasos a la vez que otros movimientos de los mismos insumos, con el arnés de hilos: la
operación se detiene al entrar a la unidad de trabajo del almacén, con sus insumos ya
bloqueados."""

from decimal import Decimal as D

import pytest

from almacen import libro, traspasos
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from obras.tests.utiles import crear_obra, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def almacenista():
    return crear_usuario("almacenista")


@pytest.fixture
def detenida(monkeypatch):
    return hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")


def _con_existencia(insumo, quien, cantidad="10"):
    libro.registrar_entrada(
        insumo, Cantidad(D(cantidad)), costo_unitario=D("100"), origen=insumo.obra, quien=quien
    )
    return insumo


def test_el_envio_bloquea_de_entrada_el_insumo_que_ya_existe_en_el_destino(almacenista, detenida):
    """Así compara su unidad de Opus contra una fila que nadie cambia mientras tanto."""
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento = _con_existencia(_insumo(arboleda), almacenista)
    cemento_de_alameda = _con_existencia(_insumo(alameda), almacenista)

    envio, salida_en_alameda = hilos.la_segunda_espera(
        detenida,
        lambda: traspasos.enviar(
            almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D("1"))]
        ),
        lambda: libro.registrar_salida(
            cemento_de_alameda, Cantidad(D("1")), origen=alameda, quien=almacenista
        ),
    )

    (renglon,) = envio.resultado().renglones.all()
    salida_en_alameda.resultado()
    assert renglon.insumo_destino == cemento_de_alameda
    assert libro.existencia(cemento_de_alameda) == D("9")


def test_recibir_un_traspaso_mientras_sale_material_del_mismo_insumo_en_el_destino(
    almacenista, detenida
):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento = _con_existencia(_insumo(arboleda), almacenista)
    cemento_de_alameda = _con_existencia(_insumo(alameda), almacenista, "2")
    traspaso = traspasos.enviar(
        almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D("3"))]
    )
    (renglon,) = traspaso.renglones.all()

    recibe, sale = hilos.la_segunda_espera(  # sale espera lo que llega: con 2 no le alcanzaría
        detenida,
        lambda: traspasos.recibir(almacenista, traspaso, {renglon: D("3")}),
        lambda: libro.registrar_salida(
            cemento_de_alameda, Cantidad(D("4")), origen=alameda, quien=almacenista
        ),
    )

    recibe.resultado()
    sale.resultado()
    assert libro.existencia(cemento_de_alameda) == D("1")

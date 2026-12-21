"""Dos operaciones que tocan los mismos insumos en distinto orden se forman en fila en vez de
quedar en deadlock: la unidad de trabajo del almacén los bloquea todos de entrada, siempre por
pk, y el traspaso da de alta al final, por clave, los insumos que el destino no tiene.

La primera operación se detiene al entrar a la unidad (con sus insumos ya bloqueados) y la
segunda espera a que termine completa.
"""

from decimal import Decimal as D

import pytest

from almacen import conteos, libro, traspasos
from almacen.models import Traspaso
from almacen.tests.inventario_inicial import direccion_de
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from obras.tests.utiles import crear_obra, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

CEMENTO, ARENA = "MAT-CEM", "MAT-ARE"


@pytest.fixture
def almacenista():
    return crear_usuario("almacenista")


@pytest.fixture
def detenida(monkeypatch):
    return hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")


def _con_existencia(obra, quien, *claves):
    insumos = []
    for clave in claves:
        insumo = _insumo(obra, clave=clave)
        libro.registrar_entrada(
            insumo, Cantidad(D("10")), costo_unitario=D("100"), origen=obra, quien=quien
        )
        insumos.append(insumo)
    return insumos


def _envio(quien, origen, destino, insumos):
    return lambda: traspasos.enviar(
        quien, origen, destino, [traspasos.PorEnviar(insumo, D("1")) for insumo in insumos]
    )


def test_dos_traspasos_con_los_mismos_insumos_en_distinto_orden_se_forman_en_fila(
    almacenista, detenida
):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento, arena = _con_existencia(arboleda, almacenista, CEMENTO, ARENA)
    for clave in (CEMENTO, ARENA):
        _insumo(alameda, clave=clave)

    primero, segundo = hilos.la_segunda_espera(
        detenida,
        _envio(almacenista, arboleda, alameda, [cemento, arena]),
        _envio(almacenista, arboleda, alameda, [arena, cemento]),
    )

    assert isinstance(primero.resultado(), Traspaso)
    assert isinstance(segundo.resultado(), Traspaso)
    assert libro.existencia(cemento) == libro.existencia(arena) == D("8")


def test_dos_origenes_que_dan_de_alta_las_mismas_claves_en_el_destino_terminan_los_dos(
    almacenista, detenida
):
    """Las altas no entran a la unidad: el segundo no espera al primero, que al seguir encuentra
    las claves ya dadas de alta y las usa."""
    arboleda, sauces, alameda = crear_obra(), crear_obra("Sauces"), crear_obra("Alameda")
    cemento_g, arena_g = _con_existencia(arboleda, almacenista, CEMENTO, ARENA)
    cemento_s, arena_s = _con_existencia(sauces, almacenista, CEMENTO, ARENA)

    primero = hilos.en_otro_hilo(_envio(almacenista, arboleda, alameda, [cemento_g, arena_g]))
    detenida.esperar()
    segundo = hilos.en_otro_hilo(_envio(almacenista, sauces, alameda, [arena_s, cemento_s]))

    assert segundo.termina_en(5)  # con el primero detenido
    assert isinstance(segundo.resultado(), Traspaso)
    detenida.soltar()
    assert isinstance(primero.resultado(), Traspaso)
    assert sorted(alameda.insumos.values_list("clave", flat=True)) == [ARENA, CEMENTO]
    destinos = {
        r.insumo_destino_id for t in (primero, segundo) for r in t.resultado().renglones.all()
    }
    assert destinos == set(alameda.insumos.values_list("pk", flat=True))


def test_autorizar_el_inventario_inicial_y_un_traspaso_con_los_mismos_insumos_se_forman_en_fila(
    almacenista, detenida
):
    """El inventario inicial ajusta primero la arena (su renglón va antes por descripción, y su
    ajuste también) aunque su pk es mayor; los dos bloquean por pk: primero el cemento."""
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento, arena = _con_existencia(arboleda, almacenista, CEMENTO, ARENA)
    assert cemento.pk < arena.pk
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    for renglon in conteo.renglones.all():
        conteos.contar(renglon.conteo.creado_por, renglon, D("9"))
    assert [r.insumo for r in conteo.renglones.all()] == [arena, cemento]
    conteos.terminar(almacenista, conteo)
    direccion = direccion_de(arboleda)

    cierre, envio = hilos.la_segunda_espera(
        detenida,
        lambda: conteos.autorizar(direccion, conteo),
        _envio(almacenista, arboleda, alameda, [cemento, arena]),
    )

    cierre.resultado()
    envio.resultado()
    assert libro.existencia(cemento) == libro.existencia(arena) == D("8")

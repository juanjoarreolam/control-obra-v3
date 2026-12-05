"""Salidas con fotos opcionales (spec #1, ticket #5): de cero a cinco, de la obra de la salida,
las mismas en cada salida de un envío y confirmadas en la misma transacción.

Caso base: Bosques Arboleda (`obra_con_almacen`), con cemento gris en existencia.
"""

from decimal import Decimal as D

import pytest

from almacen import libro, salidas
from almacen.models import FotoDeSalida, Movimiento
from almacen.tests.fotos_de_salidas import foto_de_salida
from almacen.tests.test_salidas import obra_con_almacen

pytestmark = pytest.mark.django_db

RECIBE = "Don Chuy"


@pytest.fixture
def g():
    return obra_con_almacen()


def _fichas(archivos_en_memoria, obra, cuantas: int) -> list[str]:
    return [foto_de_salida(archivos_en_memoria, obra, f"foto {i}".encode()) for i in range(cuantas)]


def test_sin_fotos_se_registra_sin_fotos(g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")

    salida = salidas.registrar(g.almacenista, cemento, g.muros(1), D("3"), recibe=RECIBE, fotos=[])

    assert list(salida.fotos.all()) == []
    assert salidas.de_la_obra(g.obra).count() == 1


def _claves(salida) -> list[str]:
    return [foto.clave for foto in salida.fotos.all()]


def _sin_rastro(g, cemento, movimientos_antes: int) -> None:
    """Ni salida, ni movimiento del almacén, ni foto."""
    assert not salidas.de_la_obra(g.obra).exists()
    assert Movimiento.objects.filter(insumo=cemento).count() == movimientos_antes
    assert not FotoDeSalida.objects.exists()


def test_con_cinco_fotos_se_registra_con_las_cinco(g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    fichas = _fichas(archivos_en_memoria, g.obra, 5)

    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("3"), recibe=RECIBE, fotos=fichas
    )

    assert _claves(salida) == list(archivos_en_memoria.objetos)
    assert len(_claves(salida)) == 5


def test_con_seis_fotos_se_rechaza_y_no_queda_salida_ni_movimiento(g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    movimientos = Movimiento.objects.filter(insumo=cemento).count()
    fichas = _fichas(archivos_en_memoria, g.obra, 6)

    with pytest.raises(salidas.SalidaRechazada, match="a lo más 5 fotos"):
        salidas.registrar(g.almacenista, cemento, g.muros(1), D("3"), recibe=RECIBE, fotos=fichas)
    with pytest.raises(salidas.SalidaRechazada, match="a lo más 5 fotos"):
        salidas.registrar_envio(
            g.almacenista,
            cemento,
            {g.muros(1): D("3"), g.muros(2): D("2")},
            recibe=RECIBE,
            fotos=fichas,
        )

    _sin_rastro(g, cemento, movimientos)
    assert libro.existencia(cemento) == D("10")


def test_una_foto_subida_para_otra_obra_no_se_usa(g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    movimientos = Movimiento.objects.filter(insumo=cemento).count()
    b = obra_con_almacen("Bosques Encino")
    cemento_de_b = b.entra("MAT-CEM", "10")
    de_b = foto_de_salida(archivos_en_memoria, b.obra)

    with pytest.raises(salidas.SalidaRechazada, match="La foto no es válida"):
        salidas.registrar(g.almacenista, cemento, g.muros(1), D("3"), recibe=RECIBE, fotos=[de_b])
    _sin_rastro(g, cemento, movimientos)

    # Control positivo: la misma ficha en una salida de la obra B sí se registra.
    en_b = salidas.registrar(
        b.almacenista, cemento_de_b, b.muros(1), D("3"), recibe=RECIBE, fotos=[de_b]
    )
    assert _claves(en_b) == list(archivos_en_memoria.objetos)


def test_un_envio_lleva_las_mismas_fotos_en_todas_sus_salidas(g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    fichas = _fichas(archivos_en_memoria, g.obra, 2)

    envio = salidas.registrar_envio(
        g.almacenista,
        cemento,
        {g.muros(1): D("3"), g.cimentacion(2): D("2")},
        recibe=RECIBE,
        fotos=fichas,
    )

    claves = list(archivos_en_memoria.objetos)
    assert [(s.partida, _claves(s)) for s in envio] == [
        (g.muros(1), claves),
        (g.cimentacion(2), claves),
    ]
    assert len(set(claves)) == 2


def test_un_envio_rechazado_no_deja_salidas_ni_fotos_y_la_ficha_sirve_en_el_siguiente(
    g, archivos_en_memoria
):
    cemento = g.entra("MAT-CEM", "10")
    movimientos = Movimiento.objects.filter(insumo=cemento).count()
    (ficha,) = _fichas(archivos_en_memoria, g.obra, 1)

    with pytest.raises(salidas.SalidaRechazada, match="no se registró ninguna"):
        salidas.registrar_envio(
            g.almacenista,
            cemento,
            {g.muros(1): D("6"), g.muros(2): D("5")},
            recibe=RECIBE,
            fotos=[ficha],
        )
    _sin_rastro(g, cemento, movimientos)

    envio = salidas.registrar_envio(
        g.almacenista,
        cemento,
        {g.muros(1): D("6"), g.muros(2): D("4")},
        recibe=RECIBE,
        fotos=[ficha],
    )

    claves = list(archivos_en_memoria.objetos)
    assert [(s.cantidad, _claves(s)) for s in envio] == [(D("6"), claves), (D("4"), claves)]
    assert libro.existencia(cemento) == D("0")


def test_una_foto_que_ya_uso_otra_salida_o_que_va_dos_veces_se_rechaza(g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    usada, nueva = _fichas(archivos_en_memoria, g.obra, 2)
    primera = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("1"), recibe=RECIBE, fotos=[usada]
    )

    with pytest.raises(salidas.SalidaRechazada, match="ya se usó en otra salida"):
        salidas.registrar(
            g.almacenista, cemento, g.muros(2), D("1"), recibe=RECIBE, fotos=[nueva, usada]
        )
    with pytest.raises(salidas.SalidaRechazada, match="va dos veces"):
        salidas.registrar(
            g.almacenista, cemento, g.muros(2), D("1"), recibe=RECIBE, fotos=[nueva, nueva]
        )

    assert list(salidas.de_la_obra(g.obra)) == [primera]
    # Control positivo: la nueva, sola, sí sirve.
    segunda = salidas.registrar(
        g.almacenista, cemento, g.muros(2), D("1"), recibe=RECIBE, fotos=[nueva]
    )
    assert len(_claves(segunda)) == 1


def test_si_el_almacenamiento_no_responde_no_se_registra(g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    (ficha,) = _fichas(archivos_en_memoria, g.obra, 1)
    archivos_en_memoria.caido = True

    with pytest.raises(salidas.SinAlmacenamiento, match="intenta de nuevo"):
        salidas.registrar(g.almacenista, cemento, g.muros(1), D("1"), recibe=RECIBE, fotos=[ficha])

    assert not salidas.de_la_obra(g.obra).exists()
    assert libro.existencia(cemento) == D("10")

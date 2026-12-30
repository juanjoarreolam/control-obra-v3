"""Salidas con fotos opcionales (spec #1, ticket #5): de cero a cinco, de la obra de la salida,
las mismas en cada salida de un envío y confirmadas en la misma transacción, antes de bloquear
el insumo.

Caso base: Bosques Arboleda (`obra_con_almacen`), con cemento gris en existencia.
"""

from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

import archivos
from almacen import libro, salidas
from almacen.models import Almacen, Existencia, FotoDeSalida, Movimiento
from almacen.tests.fotos_de_salidas import foto_de_salida
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas import obra_con_almacen
from almacen.unidades import Cantidad
from tests.almacen_compartido import comparten

pytestmark = pytest.mark.django_db

RECIBE = "Don Chuy"


@pytest.fixture
def g():
    return obra_con_almacen()


def _subir(archivos_en_memoria, obra, cuantas: int) -> list[str]:
    """Las fichas de `cuantas` fotos distintas subidas para las salidas de la obra."""
    return [foto_de_salida(archivos_en_memoria, obra, f"foto {i}".encode()) for i in range(cuantas)]


def _claves_de(salida) -> list[str]:
    """Las claves de las fotos que guardó la salida, en su orden."""
    return [foto.clave for foto in salida.fotos.all()]


def _sin_rastro(g, cemento, movimientos_antes: int) -> None:
    """Ni salida, ni movimiento del almacén, ni foto."""
    assert not salidas.de_la_obra(g.obra).exists()
    assert Movimiento.objects.filter(insumo=cemento).count() == movimientos_antes
    assert not FotoDeSalida.objects.exists()


def test_sin_fotos_se_registra_sin_fotos(g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")

    salida = salidas.registrar(g.almacenista, cemento, g.muros(1), D("3"), recibe=RECIBE, fotos=[])

    assert list(salida.fotos.all()) == []
    assert salidas.de_la_obra(g.obra).count() == 1


def test_con_cinco_fotos_se_registra_con_las_cinco(g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    fichas = _subir(archivos_en_memoria, g.obra, 5)

    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("3"), recibe=RECIBE, fotos=fichas
    )

    assert _claves_de(salida) == list(archivos_en_memoria.objetos)
    assert len(_claves_de(salida)) == 5


def test_las_fichas_vacias_no_cuentan_para_el_tope_ni_se_confirman(g, archivos_en_memoria):
    """Un campo «foto» que llega vacío no es una foto: con cinco de verdad, la salida va."""
    cemento = g.entra("MAT-CEM", "10")
    fichas = _subir(archivos_en_memoria, g.obra, 5)

    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("3"), recibe=RECIBE, fotos=["", *fichas, ""]
    )

    assert _claves_de(salida) == list(archivos_en_memoria.objetos)
    assert len(_claves_de(salida)) == 5


def test_con_seis_fotos_se_rechaza_y_no_queda_salida_ni_movimiento(g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    movimientos = Movimiento.objects.filter(insumo=cemento).count()
    fichas = _subir(archivos_en_memoria, g.obra, 6)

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
    assert _claves_de(en_b) == list(archivos_en_memoria.objetos)


def test_un_envio_lleva_las_mismas_fotos_en_todas_sus_salidas(g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    fichas = _subir(archivos_en_memoria, g.obra, 2)

    envio = salidas.registrar_envio(
        g.almacenista,
        cemento,
        {g.muros(1): D("3"), g.cimentacion(2): D("2")},
        recibe=RECIBE,
        fotos=fichas,
    )

    claves = list(archivos_en_memoria.objetos)
    assert [(s.partida, _claves_de(s)) for s in envio] == [
        (g.muros(1), claves),
        (g.cimentacion(2), claves),
    ]
    assert len(set(claves)) == 2


def test_un_envio_rechazado_no_deja_salidas_ni_fotos_y_la_ficha_sirve_en_el_siguiente(
    g, archivos_en_memoria
):
    cemento = g.entra("MAT-CEM", "10")
    movimientos = Movimiento.objects.filter(insumo=cemento).count()
    (ficha,) = _subir(archivos_en_memoria, g.obra, 1)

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
    assert [(s.cantidad, _claves_de(s)) for s in envio] == [(D("6"), claves), (D("4"), claves)]
    assert libro.existencia(cemento) == D("0")


def test_una_foto_que_ya_uso_otra_salida_sirve_en_la_siguiente(g, archivos_en_memoria):
    """Las fotos nunca impiden sacar material (spec #1): la misma foto en otra salida se registra
    igual. La ficha no hace de token: lo que evita registrar dos veces el mismo formulario es su
    token (spec #61)."""
    cemento = g.entra("MAT-CEM", "10")
    (ficha,) = _subir(archivos_en_memoria, g.obra, 1)
    primera = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("1"), recibe=RECIBE, fotos=[ficha]
    )

    segunda = salidas.registrar(
        g.almacenista, cemento, g.muros(2), D("2"), recibe=RECIBE, fotos=[ficha]
    )
    envio = salidas.registrar_envio(
        g.almacenista,
        cemento,
        {g.muros(1): D("3"), g.cimentacion(2): D("4")},
        recibe=RECIBE,
        fotos=[ficha],
    )

    (clave,) = archivos_en_memoria.objetos
    registradas = [primera, segunda, *envio]
    assert [(s.cantidad, _claves_de(s)) for s in registradas] == [
        (D("1"), [clave]),
        (D("2"), [clave]),
        (D("3"), [clave]),
        (D("4"), [clave]),
    ]
    assert libro.existencia(cemento) == D("0")


def test_una_foto_que_va_dos_veces_se_guarda_una_vez(g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    una, otra = _subir(archivos_en_memoria, g.obra, 2)

    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("3"), recibe=RECIBE, fotos=[una, otra, una]
    )
    envio = salidas.registrar_envio(
        g.almacenista,
        cemento,
        {g.muros(1): D("2"), g.muros(2): D("1")},
        recibe=RECIBE,
        fotos=[otra, otra],
    )

    clave_de_una, clave_de_otra = archivos_en_memoria.objetos
    assert _claves_de(salida) == [clave_de_una, clave_de_otra]
    assert [_claves_de(s) for s in envio] == [[clave_de_otra], [clave_de_otra]]


def test_cinco_fotos_y_una_repetida_caben(g, archivos_en_memoria):
    """El tope es de fotos, no de campos: la repetida es la misma foto."""
    cemento = g.entra("MAT-CEM", "10")
    fichas = _subir(archivos_en_memoria, g.obra, 5)

    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("3"), recibe=RECIBE, fotos=[*fichas, fichas[2]]
    )

    assert _claves_de(salida) == list(archivos_en_memoria.objetos)
    assert len(_claves_de(salida)) == 5


def test_si_el_almacenamiento_no_responde_no_se_registra(g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    (ficha,) = _subir(archivos_en_memoria, g.obra, 1)
    archivos_en_memoria.caido = True

    with pytest.raises(salidas.SinAlmacenamiento, match="intenta de nuevo"):
        salidas.registrar(g.almacenista, cemento, g.muros(1), D("1"), recibe=RECIBE, fotos=[ficha])

    assert not salidas.de_la_obra(g.obra).exists()
    assert libro.existencia(cemento) == D("10")


# Con la existencia bloqueada no se llama a la red (ADR 0010): cada foto se confirma con el
# almacenamiento antes de tomar la unidad de trabajo.


@pytest.mark.parametrize("como", ["salida", "envio"])
def test_las_fotos_se_confirman_antes_de_bloquear_la_existencia(
    g, archivos_en_memoria, monkeypatch, como
):
    cemento = g.entra("MAT-CEM", "10")
    fichas = _subir(archivos_en_memoria, g.obra, 3)
    confirmar = archivos.confirmar
    confirmaciones = []  # cuántas consultas a la base iban hechas al confirmar cada ficha

    with CaptureQueriesContext(connection) as consultas:

        def anotada(*args, **kwargs):
            confirmaciones.append(len(consultas))
            return confirmar(*args, **kwargs)

        monkeypatch.setattr(archivos, "confirmar", anotada)
        if como == "salida":
            registradas = [
                salidas.registrar(
                    g.almacenista, cemento, g.muros(1), D("3"), recibe=RECIBE, fotos=fichas
                )
            ]
        else:
            registradas = salidas.registrar_envio(
                g.almacenista,
                cemento,
                {g.muros(1): D("3"), g.muros(2): D("2")},
                recibe=RECIBE,
                fotos=fichas,
            )

    sql = [consulta["sql"] for consulta in consultas]
    (candado,) = [i for i, texto in enumerate(sql) if "FOR NO KEY UPDATE" in texto]
    assert f'"{Existencia._meta.db_table}"' in sql[candado]  # es el de la existencia
    # El primer candado de la unidad es el compartido de la liga y la ficha.
    primero = next(i for i, texto in enumerate(sql) if "FOR SHARE" in texto)
    assert primero < candado
    assert len(confirmaciones) == 3
    assert all(hechas <= primero for hechas in confirmaciones)
    # Control: cada salida guarda las 3.
    claves = list(archivos_en_memoria.objetos)
    assert [_claves_de(salida) for salida in registradas] == [claves] * len(registradas)
    assert len(claves) == 3


@pytest.mark.parametrize("como", ["salida", "envio"])
def test_la_clave_que_la_obra_no_tiene_se_da_de_alta_despues_de_confirmar_las_fotos(
    g, archivos_en_memoria, monkeypatch, como
):
    """El alta toma el almacén (spec #210, ticket #214): con él tomado tampoco se llama a la red."""
    otra = obra_con_almacen("Cumbres Etapa 1")
    comparten(g.obra, con=otra.obra)
    clavo = _insumo(otra.obra, "MAT-CLA", "kg")
    libro.registrar_entrada(
        clavo, Cantidad(D("10")), costo_unitario=D("40"), origen=otra.obra, quien=g.almacenista
    )
    fichas = _subir(archivos_en_memoria, g.obra, 3)
    confirmar, confirmaciones = archivos.confirmar, []

    with CaptureQueriesContext(connection) as consultas:

        def anotada(*args, **kwargs):
            confirmaciones.append(len(consultas))
            return confirmar(*args, **kwargs)

        monkeypatch.setattr(archivos, "confirmar", anotada)
        opciones = {"obra": g.obra, "recibe": RECIBE, "fotos": fichas}
        if como == "salida":
            registradas = [salidas.registrar(g.almacenista, clavo, g.muros(1), D("3"), **opciones)]
        else:
            registradas = salidas.registrar_envio(
                g.almacenista, clavo, {g.muros(1): D("3"), g.muros(2): D("2")}, **opciones
            )

    sql = [consulta["sql"] for consulta in consultas]
    tablas = f'"{Almacen._meta.db_table}"', f'"{Existencia._meta.db_table}"'
    candados = [t for t in sql if "FOR NO KEY UPDATE" in t]
    assert [tabla in candado for tabla, candado in zip(tablas, candados, strict=True)] == [True] * 2
    del_almacen = sql.index(candados[0])
    (alta,) = [i for i, t in enumerate(sql) if t.startswith('INSERT INTO "presupuesto_insumo"')]
    assert del_almacen < alta < sql.index(candados[1])
    assert len(confirmaciones) == 3
    assert all(hechas <= del_almacen for hechas in confirmaciones)
    # Las fotos son de la obra de la salida, que ya tiene la clave.
    assert {s.insumo.obra for s in registradas} == {g.obra}
    assert all(len(_claves_de(s)) == 3 for s in registradas)

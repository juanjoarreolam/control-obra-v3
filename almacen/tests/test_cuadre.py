"""Las cifras del cuadre del almacén de una obra a una fecha (#240, ADR 0016): comprado, traspasos
netos, ajustes netos y en almacén. Con el consumo del libro (`libro.consumo`, la otra mitad, que
se calcula aparte), comprado + traspasos + ajustes - en almacén = consumido, exacto.

Todo se valúa con la cantidad y el costo de cada movimiento, sin IVA, y cuenta lo registrado
hasta el día del corte inclusive. `almacen` no conoce a compras: aquí la obra hace de recepción
(`Almacen.entra`).
"""

import datetime
from decimal import Decimal as D

import pytest

from almacen import ajustes, conteos, libro, salidas, traspasos
from almacen.models import MotivoDeAjuste
from almacen.tests.almacen_comun import cumbres
from almacen.tests.inventario_inicial import hacer_inventario_inicial
from almacen.tests.test_salidas import obra_con_almacen
from obras.tests.utiles import asignar, crear_usuario

pytestmark = pytest.mark.django_db

HOY = datetime.date(2026, 10, 20)


def el_dia(time_machine, dia: datetime.date) -> None:
    """Mueve el reloj a ese día a las 9 h de México: lo que se registre lleva esa fecha."""
    time_machine.move_to(
        datetime.datetime.combine(dia, datetime.time(15), tzinfo=datetime.UTC), tick=False
    )


def consumido(obra, al: datetime.date) -> D:
    """Lo consumido según el libro: todas las imputaciones, con el faltante del inventario
    inicial."""
    return sum(libro.consumo(obra, al=al).values(), D(0))


def cierra(cuadre, obra, al: datetime.date) -> bool:
    return cuadre.comprado + cuadre.traspasos + cuadre.ajustes - cuadre.en_almacen == consumido(
        obra, al
    )


@pytest.fixture
def g(time_machine):
    el_dia(time_machine, HOY)
    return obra_con_almacen()


@pytest.fixture
def cabo():
    return crear_usuario("cabo")


@pytest.fixture
def direccion(g):
    usuario = crear_usuario("direccion")
    asignar(usuario, "direccion", g.obra)
    return usuario


@pytest.fixture
def arena_previa_a_120(g):
    """El precio de las compras previas de la arena es 120 (lo da `compras`, que está arriba)."""
    anterior = conteos.registrar_precios_previos(lambda obra: {g.insumo("MAT-ARE").pk: D("120")})
    yield
    conteos.registrar_precios_previos(anterior)


def test_lo_que_sale_a_las_partidas_no_es_comprado_ni_queda_en_almacen(g, cabo):
    cemento = g.entra("MAT-CEM", "10", costo="200")
    a_muros = salidas.registrar(g.almacenista, cemento, g.muros(1), D("3"), recibe=cabo)
    salidas.registrar(g.almacenista, cemento, g.cimentacion(2), D("2"), recibe=cabo)
    salidas.devolver(g.almacenista, a_muros, D("1"))

    cuadre = libro.cuadre(g.obra, HOY)

    assert (cuadre.comprado, cuadre.traspasos, cuadre.ajustes) == (D("2000"), 0, 0)
    assert cuadre.en_almacen == D("1200")  # 6 bultos a 200
    assert consumido(g.obra, HOY) == D("800")  # 400 a cada partida
    assert cierra(cuadre, g.obra, HOY)


def test_el_cuadre_cierra_exacto_con_traspasos_ajustes_e_inventario_inicial(
    g, cabo, direccion, arena_previa_a_120
):
    cemento = g.entra("MAT-CEM", "10", costo="300")
    arena = g.entra("MAT-ARE", "5", costo="100")
    conteo = conteos.crear_inventario_inicial(g.almacenista, g.obra)
    conteos.contar(
        conteo.creado_por, conteo.renglones.get(insumo=cemento), D("8")
    )  # faltan 2: consumo previo
    conteos.contar(conteo.creado_por, conteo.renglones.get(insumo=arena), D("6"))  # sobra 1, a 120
    hacer_inventario_inicial(g.almacenista, conteo)
    a_muros = salidas.registrar(g.almacenista, cemento, g.muros(1), D("4"), recibe=cabo)
    salidas.devolver(g.almacenista, a_muros, D("1"))
    merma = ajustes.solicitar(
        g.almacenista, cemento, D("1"), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )
    ajustes.autorizar(direccion, merma)
    alameda = obra_con_almacen("Alameda")
    traspaso = traspasos.enviar(
        g.almacenista, g.obra, alameda.obra, [traspasos.PorEnviar(cemento, D("2"))]
    )

    cuadre = libro.cuadre(g.obra, HOY)

    assert cuadre.comprado == D("3500")
    assert cuadre.traspasos == D("-600")
    assert cuadre.ajustes == D("-180")  # el sobrante (+120) y la merma (-300); el faltante, no
    assert cuadre.en_almacen == D("1220")  # 2 de cemento a 300 y 6 de arena por 620
    # 900 a Muros 1 y 600 del faltante del inventario inicial.
    assert consumido(g.obra, HOY) == D("1500")
    assert cierra(cuadre, g.obra, HOY)

    (renglon,) = traspaso.renglones.all()
    traspasos.recibir(alameda.almacenista, traspaso, {renglon: D("2")})
    del_destino = libro.cuadre(alameda.obra, HOY)
    assert (del_destino.comprado, del_destino.traspasos, del_destino.en_almacen) == (
        0,
        D("600"),
        D("600"),
    )
    assert cierra(del_destino, alameda.obra, HOY)


def test_el_cuadre_cierra_exacto_con_un_costo_promedio_que_no_es_redondo(g, cabo):
    cemento = g.entra("MAT-CEM", "1", costo="100")
    g.entra("MAT-CEM", "2", costo="200")  # 500 / 3: 166.6666666667 por bulto
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("1"), recibe=cabo)
    salidas.registrar(g.almacenista, cemento, g.muros(2), D("2"), recibe=cabo)

    cuadre = libro.cuadre(g.obra, HOY)

    assert cuadre.comprado == D("500")
    assert consumido(g.obra, HOY) == D("500.0000000001")  # 166.6666666667 + 333.3333333334
    assert cuadre.en_almacen == D("-0.0000000001")  # el residuo del promedio, a la vista
    assert cierra(cuadre, g.obra, HOY)


def test_lo_registrado_despues_del_corte_no_cuenta(g, cabo, time_machine):
    cemento = g.entra("MAT-CEM", "10", costo="200")
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("3"), recibe=cabo)
    manana = HOY + datetime.timedelta(days=1)
    el_dia(time_machine, manana)
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("2"), recibe=cabo)
    g.entra("MAT-CEM", "1", costo="200")

    al_corte = libro.cuadre(g.obra, HOY)
    despues = libro.cuadre(g.obra, manana)

    assert (al_corte.comprado, al_corte.en_almacen) == (D("2000"), D("1400"))
    assert (despues.comprado, despues.en_almacen) == (D("2200"), D("1200"))
    assert cierra(al_corte, g.obra, HOY)
    assert cierra(despues, g.obra, manana)


def test_lo_consumido_por_cada_obra_de_un_almacen_comun_cierra_su_cuadre(g, cabo):
    """Lo que suma `consumo` de cada una, junto, es lo que falta en el cuadre de cualquiera."""
    c = cumbres()
    una, otra = c.etapa_1, c.etapa_2
    salidas.registrar(una.almacenista, una.insumo("MAT-CEM"), una.muros(1), D("60"), recibe=cabo)
    salida = salidas.registrar(
        otra.almacenista, otra.insumo("MAT-CEM"), otra.muros(1), D("52"), recibe=cabo
    )
    salidas.devolver(otra.almacenista, salida, D("2"))

    consumieron = libro.consumido([una.obra, otra.obra], al=HOY)

    assert consumieron == {una.obra.pk: D("12300"), otra.obra.pk: D("10250")}
    assert consumieron == {e.obra.pk: consumido(e.obra, HOY) for e in (una, otra)}
    cuadre = libro.cuadre(otra.obra, HOY)
    assert cuadre.comprado - cuadre.en_almacen == sum(consumieron.values())
    assert libro.consumido([c.fresnos.obra], al=HOY) == {c.fresnos.obra.pk: 0}


def test_entro_y_uso_van_por_clave_y_obra_hasta_el_corte(g, cabo, time_machine):
    c = cumbres()
    otra = c.etapa_2
    el_dia(time_machine, HOY + datetime.timedelta(days=1))
    salidas.registrar(otra.almacenista, otra.insumo("MAT-CEM"), otra.muros(1), D("50"), recibe=cabo)

    def de_otra(al):
        return libro.entro_y_uso([otra.obra], al=al)

    entro = libro.EntroYUso(D("20"), D("4600"))
    arena = libro.EntroYUso(D("16"), D("4800"))
    pk = otra.obra.pk
    assert de_otra(HOY) == {("MAT-CEM", pk): entro, ("MAT-ARE", pk): arena}
    assert de_otra(HOY + datetime.timedelta(days=1)) == {
        ("MAT-CEM", pk): entro + libro.EntroYUso(uso=D("50"), importe_de_lo_que_uso=D("10250")),
        ("MAT-ARE", pk): arena,
    }

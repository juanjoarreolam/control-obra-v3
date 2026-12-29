"""Inventario inicial frente a salidas, traspasos y ajustes (las entregas directas se prueban en
`compras`).

El faltante es contra la existencia registrada al capturar cada insumo: una salida registrada
antes de contar no es consumo previo, y lo que sale entre la captura y la autorización se
descuenta aparte. Lo que está en tránsito de un traspaso no está en ningún almacén. Y siguen las
reglas de los conteos: no se cuenta un insumo con un ajuste por autorizar, ni se pide un ajuste
suelto de uno que está en el inventario inicial.
"""

from decimal import Decimal as D

import pytest

from almacen import ajustes, almacenes, conteos, libro, salidas, traspasos
from almacen.models import EstadoDeAjuste, EstadoDeConteo, MotivoDeAjuste
from almacen.tests.inventario_inicial import direccion_de, hacer_inventario_inicial
from almacen.tests.test_salidas import obra_con_almacen
from obras.tests.utiles import asignar, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def cuadrilla():
    return crear_usuario("cabo")


def _enviar_a_alameda(g, insumo, cantidad):
    alameda = crear_obra("Alameda")
    return traspasos.enviar(
        g.almacenista, g.obra, alameda, [traspasos.PorEnviar(insumo, D(cantidad))]
    )


def test_una_salida_registrada_antes_de_contar_no_es_consumo_previo(g, cuadrilla):
    cemento = g.entra("MAT-CEM", "50")
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("15"), recibe=cuadrilla)
    conteo = conteos.crear_inventario_inicial(g.almacenista, g.obra)

    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("30"))
    hacer_inventario_inicial(g.almacenista, conteo)

    consumo = conteo.ajustes.get()
    assert (consumo.en_mas, consumo.cantidad_en_opus) == (False, D("5"))  # 50 - 15 - 30
    assert libro.existencia(cemento) == D("30")
    assert libro.cargado([g.muros(1)]) == {(g.muros(1).pk, cemento.pk): D("15")}


def test_lo_que_sale_entre_la_captura_y_la_autorizacion_se_descuenta_aparte(g, cuadrilla):
    cemento = g.entra("MAT-CEM", "50")
    conteo = conteos.crear_inventario_inicial(g.almacenista, g.obra)
    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("30"))
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("4"), recibe=cuadrilla)
    _enviar_a_alameda(g, cemento, "6")

    hacer_inventario_inicial(g.almacenista, conteo)

    assert conteo.ajustes.get().cantidad_en_opus == D("20")  # contra los 50 de la captura
    assert libro.existencia(cemento) == D("20")  # 30 contados - 4 de salida - 6 enviados


def test_si_el_consumo_previo_ya_no_alcanza_no_se_autoriza_y_no_aplica_nada(g, cuadrilla):
    cemento = g.entra("MAT-CEM", "10")
    arena = g.entra("MAT-ARE", "5")
    conteo = conteos.crear_inventario_inicial(g.almacenista, g.obra)
    renglones = {r.insumo_id: r for r in conteo.renglones.all()}
    conteos.contar(renglones[cemento.pk].conteo.creado_por, renglones[cemento.pk], D("2"))
    conteos.contar(renglones[arena.pk].conteo.creado_por, renglones[arena.pk], D("7"))
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("5"), recibe=cuadrilla)
    conteos.terminar(g.almacenista, conteo)

    with pytest.raises(libro.MovimientoRechazado, match=r"Cemento.*hay 5 bulto"):
        conteos.autorizar(direccion_de(g.obra), conteo)

    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    assert not libro.de_los_origenes(list(conteo.ajustes.all())).exists()
    assert libro.existencias(g.obra) == {cemento.pk: D("5"), arena.pk: D("5")}


def test_lo_que_esta_en_transito_no_cuenta_en_el_inventario_inicial_de_ninguna_obra(g):
    cemento = g.entra("MAT-CEM", "10")
    traspaso = _enviar_a_alameda(g, cemento, "4")
    (alameda,) = almacenes.obras(traspaso.destino)
    (renglon_de_traspaso,) = traspasos.renglones(traspaso)
    en_alameda = renglon_de_traspaso.insumo_destino

    en_origen = conteos.crear_inventario_inicial(g.almacenista, g.obra)
    conteos.contar(en_origen.creado_por, en_origen.renglones.get(), D("6"))
    hacer_inventario_inicial(g.almacenista, en_origen)
    assert not en_origen.ajustes.exists()  # los 4 ya salieron de Arboleda

    almacenista_de_alameda = crear_usuario("almacenista-alameda")
    asignar(almacenista_de_alameda, "almacenista", alameda)
    en_destino = conteos.crear_inventario_inicial(almacenista_de_alameda, alameda)
    assert not en_destino.renglones.exists()  # aún no entran a Alameda
    conteos.contar(
        en_destino.creado_por,
        conteos.agregar(en_destino.creado_por, en_destino, en_alameda),
        D("0"),
    )
    hacer_inventario_inicial(almacenista_de_alameda, en_destino)
    assert not en_destino.ajustes.exists()

    traspasos.recibir(almacenista_de_alameda, traspaso, {renglon_de_traspaso: D("4")})
    assert (libro.existencia(cemento), libro.existencia(en_alameda)) == (D("6"), D("4"))


def test_no_se_cuenta_un_insumo_con_un_ajuste_por_autorizar(g):
    cemento = g.entra("MAT-CEM", "10")
    ajuste = ajustes.solicitar(
        g.almacenista, cemento, D("2"), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )
    conteo = conteos.crear_inventario_inicial(g.almacenista, g.obra)
    renglon = conteo.renglones.get()

    with pytest.raises(ajustes.AjusteRechazado, match="ajuste por autorizar"):
        conteos.contar(renglon.conteo.creado_por, renglon, D("7"))

    renglon.refresh_from_db()
    assert renglon.contado is None
    ajuste.refresh_from_db()
    assert ajuste.estado == EstadoDeAjuste.POR_AUTORIZAR


def test_no_se_pide_un_ajuste_suelto_de_un_insumo_del_inventario_inicial(g):
    cemento = g.entra("MAT-CEM", "10")
    conteo = conteos.crear_inventario_inicial(g.almacenista, g.obra)

    with pytest.raises(ajustes.AjusteRechazado, match="conteo físico abierto"):
        ajustes.solicitar(g.almacenista, cemento, D("1"), en_mas=False, motivo=MotivoDeAjuste.ROBO)

    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("9"))
    hacer_inventario_inicial(g.almacenista, conteo)
    assert libro.existencia(cemento) == D("9")

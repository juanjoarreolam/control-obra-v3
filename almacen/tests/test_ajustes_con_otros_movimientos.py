"""Ajustes y conteos físicos frente a lo que se mueve mientras esperan autorización: salidas a
la obra y traspasos a otra obra (las devoluciones a proveedor y las entregas directas se prueban
en `compras`).

Regla: la diferencia queda fija al capturar (o al solicitar el ajuste) y se aplica sobre la
existencia del momento de autorizar. Si un ajuste en menos ya no alcanza, se rechaza al
autorizar (el conteo, completo) y la existencia nunca queda negativa.
"""

from decimal import Decimal as D

import pytest

from almacen import ajustes, almacenes, conteos, libro, salidas, traspasos
from almacen.models import EstadoDeAjuste, EstadoDeConteo, MotivoDeAjuste
from almacen.tests.test_salidas import obra_con_almacen
from obras.tests.utiles import asignar, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def direccion(g):
    usuario = crear_usuario("direccion")
    asignar(usuario, "direccion", g.obra)
    return usuario


@pytest.fixture
def cuadrilla():
    return crear_usuario("cabo")


def _enviar_a_alameda(g, insumo, cantidad):
    alameda = crear_obra("Alameda")
    return traspasos.enviar(
        g.almacenista, g.obra, alameda, [traspasos.PorEnviar(insumo, D(cantidad))]
    )


def test_un_ajuste_en_menos_que_ya_no_alcanza_por_salidas_y_traspasos_se_rechaza_al_autorizar(
    g, direccion, cuadrilla
):
    cemento = g.entra("MAT-CEM", "10")
    ajuste = ajustes.solicitar(
        g.almacenista, cemento, D("4"), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("5"), recibe=cuadrilla)
    _enviar_a_alameda(g, cemento, "2")

    with pytest.raises(libro.MovimientoRechazado, match="hay 3 bulto"):
        ajustes.autorizar(direccion, ajuste)

    ajuste.refresh_from_db()
    assert ajuste.estado == EstadoDeAjuste.POR_AUTORIZAR
    assert libro.existencia(cemento) == D("3")


def test_el_conteo_se_aplica_sobre_lo_que_salio_mientras_se_autorizaba(g, direccion, cuadrilla):
    cemento = g.entra("MAT-CEM", "10")
    conteo = conteos.crear(g.almacenista, g.obra, todos=True)
    (renglon,) = conteo.renglones.all()
    conteos.contar(renglon.conteo.creado_por, renglon, D("8"))
    conteos.terminar(g.almacenista, conteo)
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("3"), recibe=cuadrilla)
    _enviar_a_alameda(g, cemento, "1")

    conteos.autorizar(direccion, conteo)

    assert libro.existencia(cemento) == D("4")  # 10 - 2 de diferencia - 3 de salida - 1 enviado


def test_un_conteo_que_ya_no_alcanza_por_salidas_y_traspasos_se_rechaza_completo(
    g, direccion, cuadrilla
):
    cemento = g.entra("MAT-CEM", "10")
    arena = g.entra("MAT-ARE", "5")
    conteo = conteos.crear(g.almacenista, g.obra, todos=True)
    renglones = {r.insumo_id: r for r in conteo.renglones.all()}
    conteos.contar(renglones[cemento.pk].conteo.creado_por, renglones[cemento.pk], D("8"))
    conteos.contar(renglones[arena.pk].conteo.creado_por, renglones[arena.pk], D("6"))
    conteos.terminar(g.almacenista, conteo)
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("5"), recibe=cuadrilla)
    _enviar_a_alameda(g, cemento, "4")

    with pytest.raises(libro.MovimientoRechazado, match=r"Cemento.*hay 1 bulto"):
        conteos.autorizar(direccion, conteo)

    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    assert libro.existencias(g.obra) == {cemento.pk: D("1"), arena.pk: D("5")}


def test_lo_que_esta_en_transito_no_cuenta_en_ninguna_de_las_dos_obras(g, direccion):
    cemento = g.entra("MAT-CEM", "10")
    traspaso = _enviar_a_alameda(g, cemento, "4")
    (alameda,) = almacenes.obras(traspaso.destino)
    (renglon_de_traspaso,) = traspasos.renglones(traspaso)
    en_alameda = renglon_de_traspaso.insumo_destino

    en_origen = conteos.crear(g.almacenista, g.obra, todos=True)
    (renglon,) = en_origen.renglones.all()
    conteos.contar(renglon.conteo.creado_por, renglon, D("6"))
    conteos.terminar(g.almacenista, en_origen)
    assert en_origen.estado == EstadoDeConteo.CERRADO  # sin diferencias: los 4 ya salieron

    almacenista_de_alameda = crear_usuario("almacenista-alameda")
    asignar(almacenista_de_alameda, "almacenista", alameda)
    en_destino = conteos.crear(almacenista_de_alameda, alameda, todos=True)
    assert not en_destino.renglones.exists()  # aún no entra a Alameda
    conteos.contar(
        en_destino.creado_por,
        conteos.agregar(en_destino.creado_por, en_destino, en_alameda),
        D("0"),
    )
    conteos.terminar(almacenista_de_alameda, en_destino)
    assert en_destino.estado == EstadoDeConteo.CERRADO

    traspasos.recibir(almacenista_de_alameda, traspaso, {renglon_de_traspaso: D("4")})
    assert (libro.existencia(cemento), libro.existencia(en_alameda)) == (D("6"), D("4"))

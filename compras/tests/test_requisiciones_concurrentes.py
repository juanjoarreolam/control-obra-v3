"""Dos residentes que envían a la vez requisiciones de la misma obra reciben folios consecutivos
y distintos, sin error (#55), y el segundo ve lo que requisitó el primero al comparar con el
saldo por requisitar (#56).

El primer envío se detiene dentro de su transacción (en cuanto avisa del exceso, ya con su folio,
o en cuanto calcula el saldo) mientras el segundo corre en otro hilo con su propia conexión.
"""

from decimal import Decimal as D

import pytest

from compras import requisiciones, saldo
from compras.tests.utiles import arboleda
from obras import avisos
from obras.tests.utiles import asignar, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _borrador_que_rebasa(g, residente, partida):
    """Un borrador que rebasa el saldo (con motivo): al enviarlo se avisa del exceso."""
    requisicion = requisiciones.crear(residente, g.obra)
    requisiciones.agregar(
        requisicion, [partida], g.insumo("MAT-CEM"), D("5"), motivo="Se desperdició"
    )
    return requisicion


def _enviar_a_la_vez(g, monkeypatch) -> list:
    """Envía a la vez el borrador de un residente y el de otro de la misma obra; el primero se
    detiene en cuanto avisa del exceso, ya con su folio. Cada uno va a una partida distinta
    (Muros del Edificio 1 y del 2): el segundo no espera el candado de la partida, solo el de la
    obra, que toma antes de leer el último folio."""
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    mia = _borrador_que_rebasa(g, g.residente, g.muros(1))
    suya = _borrador_que_rebasa(g, otro, g.muros(2))

    primero_detenido = hilos.detener(monkeypatch, avisos, "avisar")
    primero, segundo = hilos.la_segunda_espera(
        primero_detenido,
        lambda: requisiciones.enviar(g.residente, mia),
        lambda: requisiciones.enviar(otro, suya),
    )
    primero.resultado()
    segundo.resultado()

    mia.refresh_from_db()
    suya.refresh_from_db()
    return [mia.folio, suya.folio]


def test_las_dos_primeras_requisiciones_enviadas_a_la_vez_quedan_como_1_y_2(monkeypatch):
    g = arboleda()

    assert _enviar_a_la_vez(g, monkeypatch) == ["R-1", "R-2"]


def test_dos_requisiciones_enviadas_a_la_vez_reciben_folios_consecutivos(monkeypatch):
    g = arboleda()
    anterior = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(anterior, [g.muros(2)], g.insumo("MAT-CEM"), D("1"))
    requisiciones.enviar(g.residente, anterior)  # R-1

    assert _enviar_a_la_vez(g, monkeypatch) == ["R-2", "R-3"]


def _enviar_dos_que_juntas_rebasan(g, monkeypatch, *, motivo_del_segundo=""):
    """Con saldo de 4 bultos de cemento en Muros del Edificio 1, dos borradores de 3 (cada uno
    cabe; juntos rebasan por 2) enviados a la vez: el del residente primero, que se detiene en
    cuanto calcula el saldo, y el de otro después. Devuelve (el del primero, el del segundo, su
    renglón, lo que obtuvo el segundo: la requisición o `FaltaMotivo`)."""
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    mia = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(mia, [g.muros(1)], g.insumo("MAT-CEM"), D("3"))
    suya = requisiciones.crear(otro, g.obra)
    (renglon,) = requisiciones.agregar(
        suya, [g.muros(1)], g.insumo("MAT-CEM"), D("3"), motivo=motivo_del_segundo
    )

    primero_detenido = hilos.detener(monkeypatch, saldo, "saldos")
    primero, segundo = hilos.la_segunda_espera(
        primero_detenido,
        lambda: requisiciones.enviar(g.residente, mia),
        lambda: requisiciones.enviar(otro, suya),
    )
    primero.resultado()
    try:
        obtenido = segundo.resultado()
    except requisiciones.FaltaMotivo as falta:
        obtenido = falta

    for objeto in (mia, suya, renglon):
        objeto.refresh_from_db()
    return mia, suya, renglon, obtenido


def test_si_dos_envios_a_la_vez_rebasan_juntos_el_saldo_el_segundo_pide_motivo(monkeypatch):
    g = arboleda()

    mia, suya, renglon, resultado = _enviar_dos_que_juntas_rebasan(g, monkeypatch)

    assert isinstance(resultado, requisiciones.FaltaMotivo)
    assert resultado.renglones == [renglon]
    assert suya.es_borrador
    assert mia.folio == "R-1"


def test_si_el_segundo_ya_traia_motivo_se_envia_con_su_exceso_y_aviso(monkeypatch):
    g = arboleda()

    mia, suya, renglon, resultado = _enviar_dos_que_juntas_rebasan(
        g, monkeypatch, motivo_del_segundo="Urge"
    )

    assert not isinstance(resultado, Exception)
    assert (mia.folio, suya.folio) == ("R-1", "R-2")
    assert renglon.exceso == D("2")
    aviso = "R-2 de otro-residente rebasa el saldo por requisitar en 1 renglón."
    for usuario in (g.compras, g.direccion):
        assert [r.aviso.texto for r in avisos.bandeja(usuario)] == [aviso]


def test_dos_capturas_de_golpe_al_mismo_borrador_se_forman_y_la_segunda_ve_a_la_primera(
    monkeypatch,
):
    """El mismo formulario de varios insumos enviado dos veces (doble toque): 3 bultos de
    cemento cada uno, de 4 de saldo. El segundo espera al primero y, al ver sus renglones, pide
    motivo en vez de agregar sin él."""
    g = arboleda()
    borrador = requisiciones.crear(g.residente, g.obra)
    por_agregar = [
        requisiciones.PorAgregar(g.insumo("MAT-CEM"), D("3")),
        requisiciones.PorAgregar(g.insumo("MAT-ARE"), D("0.5")),
    ]

    def agregar():
        return requisiciones.agregar_varios(borrador, [g.muros(1)], por_agregar)

    primero_detenido = hilos.detener(monkeypatch, saldo, "saldos")
    primero, segundo = hilos.la_segunda_espera(primero_detenido, agregar, agregar)
    primero.resultado()

    with pytest.raises(requisiciones.FaltaMotivo) as error:
        segundo.resultado()
    assert set(error.value.por_insumo) == {g.insumo("MAT-CEM").pk, g.insumo("MAT-ARE").pk}
    assert borrador.renglones.count() == 2


def test_dos_envios_de_las_celdas_al_mismo_borrador_se_forman_y_el_segundo_ve_al_primero(
    monkeypatch,
):
    """«Agregar por insumo» enviado dos veces (doble toque): 3 bultos de cemento en los Muros del
    Edificio 1 (le faltan 4) y 0.5 m3 de arena en los del 2 (le faltan 0.8). El segundo espera al
    primero y, al ver sus renglones, pide motivo en vez de sumar sin él."""
    g = arboleda()
    borrador = requisiciones.crear(g.residente, g.obra)
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    por_insumo = [
        requisiciones.EnCeldas(cemento, {g.muros(1): D("3")}),
        requisiciones.EnCeldas(arena, {g.muros(2): D("0.5")}),
    ]

    def agregar():
        return requisiciones.agregar_en_celdas(borrador, por_insumo)

    primero_detenido = hilos.detener(monkeypatch, saldo, "saldos")
    primero, segundo = hilos.la_segunda_espera(primero_detenido, agregar, agregar)
    primero.resultado()

    with pytest.raises(requisiciones.FaltaMotivo) as error:
        segundo.resultado()
    assert set(error.value.por_insumo) == {cemento.pk, arena.pk}
    assert sorted((r.insumo.clave, r.cantidad) for r in borrador.renglones.all()) == [
        ("MAT-ARE", D("0.5")),
        ("MAT-CEM", D("3")),
    ]

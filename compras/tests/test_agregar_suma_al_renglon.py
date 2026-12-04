"""Un insumo lleva a lo más un renglón por partida de control y lote (ADR 0026): agregarlo donde
ya tiene renglón suma a ese renglón, en la operación de agregar de `compras.requisiciones`.

En la obra sintética «Muros» pide por lote 4 bulto de cemento gris (MAT-CEM) y 0.8 m3 de arena
(MAT-ARE); «Cimentación», 61.20204 bulto de cemento."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from compras import propuestas, requisiciones
from compras.propuestas import Propuesto
from compras.requisiciones import PorAgregar
from compras.tests.utiles import (
    arboleda,
    cemento_en_ton_con_pza,
    pza_deja_de_aplicar,
    renglon_repetido,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _renglones(requisicion, insumo):
    """(lote, partida, cantidad, unidad) de cada renglón del insumo, por pk."""
    return [
        (r.partida.lote.nombre, r.partida.renglon.descripcion, r.cantidad, r.unidad)
        for r in requisicion.renglones.filter(insumo=insumo).order_by("pk")
    ]


def test_agregar_por_partida_donde_ya_tiene_renglon_deja_uno_con_la_suma(g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))

    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1.5"))

    assert _renglones(borrador, cemento) == [("Entrega de Edificio 1", "Muros", D("2.5"), "bulto")]


def test_en_varios_lotes_suma_donde_ya_hay_renglon_y_crea_donde_no(g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))

    # Al Edificio 1 le faltan 3 y al 2, 4: el reparto les da eso.
    requisiciones.agregar(borrador, [g.muros(1), g.muros(2)], cemento, D("7"))

    assert _renglones(borrador, cemento) == [
        ("Entrega de Edificio 1", "Muros", D("4"), "bulto"),
        ("Entrega de Edificio 2", "Muros", D("4"), "bulto"),
    ]


def test_otro_insumo_en_la_misma_partida_lleva_su_renglon_aparte(g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))

    requisiciones.agregar(borrador, [g.muros(1)], arena, D("0.5"))

    assert _renglones(borrador, cemento) == [("Entrega de Edificio 1", "Muros", D("1"), "bulto")]
    assert _renglones(borrador, arena) == [("Entrega de Edificio 1", "Muros", D("0.5"), "m3")]


# ───────────── Lo sumado va en la unidad del renglón que ya existe ─────────────


def _en_opus(requisicion, insumo):
    """(cantidad, unidad, cantidad en unidad de Opus) de cada renglón del insumo, por pk."""
    return [
        (r.cantidad, r.unidad, r.cantidad_en_opus)
        for r in requisicion.renglones.filter(insumo=insumo).order_by("pk")
    ]


def test_un_bulto_sumado_a_un_renglon_en_kilos_va_en_kilos(g):
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("100"), unidad=kilo)

    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))

    assert _en_opus(borrador, cemento) == [(D("150"), "kilo", D("3"))]


def test_kilos_sumados_a_un_renglon_en_bultos_van_en_bultos(g):
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("2"))

    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("50"), unidad=kilo)

    assert _en_opus(borrador, cemento) == [(D("3"), "bulto", D("3"))]


def test_lo_sumado_en_otra_unidad_se_redondea_a_los_decimales_de_la_captura(g):
    cemento = g.insumo("MAT-CEM")
    caja = unidades.definir(g.compras, cemento, "caja", D("7"))
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.cimentacion(1)], cemento, D("1"), unidad=caja)

    # 3 bulto son 0.428571… caja: 0.4286 a 4 decimales.
    requisiciones.agregar(borrador, [g.cimentacion(1)], cemento, D("3"))

    assert _en_opus(borrador, cemento) == [(D("1.4286"), "caja", D("10.0002"))]


def test_sumar_el_max_en_otra_unidad_no_pide_motivo_por_el_redondeo(g):
    """La regla del máx: lo que no pasa de lo que le falta al lote tampoco pasa de eso en la
    unidad del renglón. 1 bulto son 0.666666… bolsa de 1.5: al medio hacia arriba, 0.6667 (1.00005
    bulto) rebasaría; con el tope, 0.6666."""
    cemento = g.insumo("MAT-CEM")
    bolsa = unidades.definir(g.compras, cemento, "bolsa", D("1.5"))
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("2"), unidad=bolsa)  # 3 bulto

    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))  # lo que le falta

    assert _en_opus(borrador, cemento) == [(D("2.6666"), "bolsa", D("3.9999"))]
    # Control: lo que sí pasa de lo que le falta pide motivo.
    with pytest.raises(requisiciones.FaltaMotivo):
        requisiciones.agregar(borrador, [g.muros(1)], cemento, D("0.0003"))


def test_no_se_suma_a_un_renglon_cuya_unidad_ya_no_aplica(g):
    """Su factor va contra la unidad de Opus anterior (ADR 0019): lo nuevo no se convierte."""
    pza = cemento_en_ton_con_pza(g)
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], g.insumo("MAT-CEM"), D("12"), unidad=pza)
    pza_deja_de_aplicar(g, pza)
    en_kg = g.insumo("MAT-CEM")

    with pytest.raises(requisiciones.RequisicionRechazada) as error:
        requisiciones.agregar(borrador, [g.muros(1)], en_kg, D("1"))

    assert str(error.value) == (
        f"«Cemento gris» ya está en {g.muros(1)} en «PZA», que ya no aplica: pásalo a otra "
        "unidad con «Editar cantidades» antes de agregarle."
    )
    assert _en_opus(borrador, en_kg) == [(D("12"), "PZA", D("0.08064"))]
    # Control: donde no tiene renglón, sí se agrega.
    requisiciones.agregar(borrador, [g.muros(2)], en_kg, D("1"))
    assert len(_en_opus(borrador, en_kg)) == 2


def test_no_se_suma_lo_que_en_la_unidad_del_renglon_queda_en_cero(g):
    cemento = g.insumo("MAT-CEM")
    tonelada = unidades.definir(g.compras, cemento, "tonelada", D("20"))
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("0.1"), unidad=tonelada)

    # 0.0001 bulto son 0.000005 tonelada: 0 a 4 decimales.
    with pytest.raises(requisiciones.RequisicionRechazada) as error:
        requisiciones.agregar(borrador, [g.muros(1)], cemento, D("0.0001"))

    assert str(error.value) == (
        f"«Cemento gris» ya está en {g.muros(1)} en tonelada, y en ella lo que agregas queda en "
        "0: escribe más."
    )
    assert _en_opus(borrador, cemento) == [(D("0.1"), "tonelada", D("2"))]
    # Control: lo que en tonelada no queda en 0 sí se suma.
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("0.002"))
    assert _en_opus(borrador, cemento) == [(D("0.1001"), "tonelada", D("2.002"))]


# ───────────── El exceso se compara con la suma ─────────────


def _motivos(requisicion, insumo):
    """(cantidad, motivo de exceso) de cada renglón del insumo, por pk."""
    return [
        (r.cantidad, r.motivo_de_exceso)
        for r in requisicion.renglones.filter(insumo=insumo).order_by("pk")
    ]


@pytest.fixture
def con_3(g):
    """Un borrador con 3 bulto de cemento en «Muros» del Edificio 1, que pide 4."""
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], g.insumo("MAT-CEM"), D("3"))
    return borrador


def test_si_la_suma_no_rebasa_el_saldo_no_pide_motivo(g, con_3):
    requisiciones.agregar(con_3, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))

    assert _motivos(con_3, g.insumo("MAT-CEM")) == [(D("4"), "")]


def test_si_la_suma_rebasa_el_saldo_sin_motivo_no_suma_nada(g, con_3):
    with pytest.raises(requisiciones.FaltaMotivo) as error:
        requisiciones.agregar(con_3, [g.muros(1)], g.insumo("MAT-CEM"), D("1.0001"))

    assert str(error.value) == "Rebasa el saldo por requisitar por 0.0001 bulto: escribe el motivo."
    assert _motivos(con_3, g.insumo("MAT-CEM")) == [(D("3"), "")]


def test_si_la_suma_rebasa_el_saldo_con_motivo_lo_guarda(g, con_3):
    requisiciones.agregar(con_3, [g.muros(1)], g.insumo("MAT-CEM"), D("1.0001"), motivo="Merma")

    assert _motivos(con_3, g.insumo("MAT-CEM")) == [(D("4.0001"), "Merma")]


@pytest.fixture
def con_5_por_merma(g):
    """Un borrador con 5 bulto de cemento en «Muros» del Edificio 1, que pide 4: rebasa con
    «Merma»."""
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], g.insumo("MAT-CEM"), D("5"), motivo="Merma")
    return borrador


def test_el_motivo_escrito_reemplaza_al_que_tenia_el_renglon(g, con_5_por_merma):
    requisiciones.agregar(
        con_5_por_merma, [g.muros(1)], g.insumo("MAT-CEM"), D("1"), motivo="Desperdicio"
    )

    assert _motivos(con_5_por_merma, g.insumo("MAT-CEM")) == [(D("6"), "Desperdicio")]


def test_sin_escribir_motivo_vale_el_que_tenia_el_renglon(g, con_5_por_merma):
    requisiciones.agregar(con_5_por_merma, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))

    assert _motivos(con_5_por_merma, g.insumo("MAT-CEM")) == [(D("6"), "Merma")]


def test_el_exceso_se_mide_con_lo_sumado_en_la_unidad_del_renglon(g):
    """«Muros» del Edificio 1 pide 4 bulto; con 0.05 tonelada (1 bulto) le faltan 3. 3.0001 bulto
    rebasarían en bulto, pero sumados en tonelada son 0.150005: 0.15 a 4 decimales, 3 bulto, que
    no rebasa."""
    cemento = g.insumo("MAT-CEM")
    tonelada = unidades.definir(g.compras, cemento, "tonelada", D("20"))
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("0.05"), unidad=tonelada)

    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("3.0001"))

    assert _motivos(borrador, cemento) == [(D("0.2"), "")]
    # Control: lo que en tonelada sí rebasa (0.0001 más, 0.002 bulto) pide motivo.
    with pytest.raises(requisiciones.FaltaMotivo):
        requisiciones.agregar(borrador, [g.muros(1)], cemento, D("0.002"))


def test_sumar_a_lo_propuesto_sin_pasar_de_lo_propuesto_vale_el_motivo_de_la_app(g, time_machine):
    """ADR 0013: el renglón propuesto que rebasa el saldo lleva el motivo de la app mientras no
    pase de lo propuesto. El programa propuso 6 bulto en «Muros» del Edificio 1, que pide 4; el
    residente lo baja a 2 y agrega 3: 5 rebasa el saldo, pero no lo propuesto."""
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    cemento = g.insumo("MAT-CEM")
    propuesta = propuestas.crear(
        g.obra,
        datetime.date(2026, 10, 26),
        [Propuesto(cemento, g.muros(1), D("6"))],
        necesidades={},
    )
    (renglon,) = propuesta.renglones.all()
    requisiciones.editar_cantidades(g.residente, propuesta, cemento, {renglon.pk: D("2")})

    requisiciones.agregar(propuesta, [g.muros(1)], cemento, D("3"))

    (renglon,) = propuesta.renglones.all()
    assert (renglon.cantidad, renglon.motivo_de_exceso) == (D("5"), "")
    assert requisiciones.motivo_de_la_app(propuesta, renglon).startswith("programa de la semana")
    # Control: lo que pasa de lo propuesto (6.0001) sí pide motivo.
    with pytest.raises(requisiciones.FaltaMotivo):
        requisiciones.agregar(propuesta, [g.muros(1)], cemento, D("1.0001"))


# ───────────── Lo ya capturado se conserva; agregar es todo o nada ─────────────


def test_con_dos_renglones_en_la_celda_se_conservan_y_suma_al_capturado_primero(g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    renglon_repetido(borrador, g.muros(1), cemento, D("2"))
    renglon_repetido(borrador, g.muros(1), cemento, D("0.5"))

    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))

    assert _motivos(borrador, cemento) == [(D("3"), ""), (D("0.5"), "")]


def test_si_uno_de_los_insumos_rebasa_sin_motivo_no_se_suma_ni_se_agrega_ninguno(g, con_3):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")

    with pytest.raises(requisiciones.FaltaMotivo) as error:
        requisiciones.agregar_varios(
            con_3,
            [g.muros(1)],
            [PorAgregar(cemento, D("1.5")), PorAgregar(arena, D("0.5"))],
        )

    assert error.value.por_insumo == {
        cemento.pk: "Rebasa el saldo por requisitar por 0.5 bulto: escribe el motivo."
    }
    assert _motivos(con_3, cemento) == [(D("3"), "")]
    assert _motivos(con_3, arena) == []


def test_una_requisicion_enviada_no_acepta_agregar_y_no_cambia(g, con_3):
    cemento = g.insumo("MAT-CEM")
    requisiciones.enviar(g.residente, con_3)

    with pytest.raises(requisiciones.RequisicionRechazada, match="ya se envió"):
        requisiciones.agregar(con_3, [g.muros(1)], cemento, D("1"))

    assert _motivos(con_3, cemento) == [(D("3"), "")]


# ───────────── Por pantalla, en «Agregar por partida» ─────────────


def _paso_4(requisicion, partidas, insumo) -> str:
    consulta = "&".join(f"p={p.pk}" for p in partidas)
    return f"{reverse('compras:agregar', args=[requisicion.pk])}?{consulta}&insumo={insumo.pk}"


def _partidas_en_pantalla(client, requisicion, insumo, lote) -> list[tuple[str, str]]:
    """(partida, cantidad) de cada renglón del insumo en el lote, como los lee la requisición."""
    url = reverse("compras:requisicion", args=[requisicion.pk])
    html = client.get(url, {"insumo": insumo.pk, "lote": lote.pk}).text
    return [
        (texto(elemento(fila, "[data-nombre]")), texto(elemento(fila, "[data-cantidad]")))
        for fila in elementos(elemento(html, "[data-partidas]"), "[data-partida]")
    ]


def test_por_pantalla_agregar_donde_ya_hay_renglon_deja_uno_con_la_suma(client, g):
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("100"), unidad=kilo)
    requisiciones.agregar(borrador, [g.cimentacion(1)], cemento, D("2"))
    client.force_login(g.residente)

    respuesta = client.post(
        _paso_4(borrador, [g.muros(1)], cemento),
        {f"cantidad-{cemento.pk}": "1", f"unidad-{cemento.pk}": ""},
    )

    assert respuesta.status_code == 302
    # Control: «Cimentación», que no se tocó, sigue igual.
    assert _partidas_en_pantalla(client, borrador, cemento, g.muros(1).lote) == [
        ("Cimentación", "2 bulto"),
        ("Muros", "150 kilo = 3 bulto"),
    ]


def test_por_pantalla_la_enviada_no_acepta_agregar_y_el_borrador_si(client, g, con_3):
    cemento = g.insumo("MAT-CEM")
    requisiciones.enviar(g.residente, con_3)
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(2)], cemento, D("3"))
    client.force_login(g.residente)
    datos = {f"cantidad-{cemento.pk}": "1", f"unidad-{cemento.pk}": ""}

    enviada = client.post(_paso_4(con_3, [g.muros(1)], cemento), datos)
    del_borrador = client.post(_paso_4(borrador, [g.muros(2)], cemento), datos)

    assert enviada.status_code == 404
    assert _motivos(con_3, cemento) == [(D("3"), "")]
    assert del_borrador.status_code == 302
    assert _motivos(borrador, cemento) == [(D("4"), "")]

"""El borrador de estimación al cliente (#204): a lo más uno por contrato, con número consecutivo
y el periodo propuesto; lo que se le captura (conceptos a mano, unidades excluidas) y lo que
propone (las unidades estimables al fin de su periodo que no están en una estimación emitida)."""

import datetime
from decimal import Decimal as D

import pytest

from cobro import borradores, emision, estimaciones
from cobro.tests.utiles import a_mano, capturar, contrato, emitir, ligado
from presupuesto import partidas, viviendas

pytestmark = pytest.mark.django_db


def _hoy(time_machine, dia, mes=10):
    time_machine.move_to(datetime.datetime(2026, mes, dia, 18, tzinfo=datetime.UTC), tick=False)


# Crear.


def test_no_se_crea_un_segundo_borrador_en_el_contrato_y_si_en_otro_de_la_obra(
    obra, control, del_valle
):
    a_mano(del_valle, control)
    otro = contrato(obra, "INF-0002", quien=control)
    a_mano(otro, control)

    primero = borradores.crear(control, del_valle)

    with pytest.raises(borradores.EstimacionRechazada, match="ya tiene un borrador"):
        borradores.crear(control, del_valle)
    del_otro = borradores.crear(control, otro)
    assert (primero.numero, del_otro.numero) == (1, 1)


def test_el_numero_sigue_a_la_ultima_emitida_y_el_borrador_cierra_el_catalogo(control, del_valle):
    a_mano(del_valle, control)
    assert del_valle.catalogo_abierto

    primera = borradores.crear(control, del_valle)
    del_valle.refresh_from_db()
    assert not del_valle.catalogo_abierto
    emitir(primera)

    assert borradores.crear(control, del_valle).numero == 2


def test_un_contrato_sin_conceptos_no_tiene_borrador(control, del_valle):
    with pytest.raises(borradores.EstimacionRechazada, match="conceptos"):
        borradores.crear(control, del_valle)


def test_la_primera_propone_la_quincena_en_curso_y_las_siguientes_la_que_sigue(
    control, del_valle, time_machine
):
    a_mano(del_valle, control)
    _hoy(time_machine, 20)

    primera = borradores.crear(control, del_valle)
    assert (primera.inicio, primera.fin) == (
        datetime.date(2026, 10, 16),
        datetime.date(2026, 10, 31),
    )
    emitir(primera)
    segunda = borradores.crear(control, del_valle)
    assert (segunda.inicio, segunda.fin) == (
        datetime.date(2026, 11, 1),
        datetime.date(2026, 11, 15),
    )
    emitir(segunda)
    tercera = borradores.crear(control, del_valle)
    assert (tercera.inicio, tercera.fin) == (
        datetime.date(2026, 11, 16),
        datetime.date(2026, 11, 30),
    )


def test_el_periodo_se_cambia_y_su_fin_no_va_antes_del_inicio(control, del_valle):
    a_mano(del_valle, control)
    borrador = borradores.crear(control, del_valle)

    borradores.cambiar(
        borrador, inicio=datetime.date(2026, 10, 1), fin=datetime.date(2026, 10, 15), viviendas=12
    )
    borrador.refresh_from_db()
    assert (borrador.inicio, borrador.fin, borrador.viviendas) == (
        datetime.date(2026, 10, 1),
        datetime.date(2026, 10, 15),
        12,
    )
    with pytest.raises(borradores.EstimacionRechazada, match="fin del periodo"):
        borradores.cambiar(
            borrador,
            inicio=datetime.date(2026, 10, 15),
            fin=datetime.date(2026, 10, 1),
            viviendas=None,
        )


# Unidades estimables.


def _unidades(borrador):
    borrador.refresh_from_db()
    contenido = estimaciones.de(borrador)
    return {
        c.concepto.clave: [(u.lote.nombre, u.etiqueta, u.orientacion) for u in c.unidades]
        for c in contenido.conceptos
        if c.unidades
    }


def test_la_azotea_terminada_el_14_entra_en_el_1_al_15_y_no_en_el_16_al_fin(
    obra, control, del_valle, lotes, muros, time_machine, archivos_en_memoria
):
    ligado(del_valle, control, "edificio", [muros["Muro N3"]], clave="AZ")
    _hoy(time_machine, 14)
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro N3"]])
    _hoy(time_machine, 17)
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro N3"]])
    _hoy(time_machine, 20)

    borrador = borradores.crear(control, del_valle)
    borradores.cambiar(
        borrador, inicio=datetime.date(2026, 10, 1), fin=datetime.date(2026, 10, 15), viviendas=None
    )

    # La del 17 no entra en el 1 al 15 aunque el borrador se arme el 20.
    assert _unidades(borrador) == {"AZ": [("Entrega de Edificio 1", "", "")]}
    emitir(borrador)
    segunda = borradores.crear(control, del_valle)
    assert (segunda.inicio, segunda.fin) == (
        datetime.date(2026, 10, 16),
        datetime.date(2026, 10, 31),
    )
    assert _unidades(segunda) == {"AZ": [("Entrega de Edificio 2", "", "")]}


def test_una_excluida_se_propone_en_la_siguiente(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    concepto = ligado(del_valle, control, "nivel", [muros["Muro PB"], muros["Muro N1"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"], muros["Muro N1"]])
    primera = borradores.crear(control, del_valle)

    borradores.elegir_unidades(primera, concepto, excluidas=[(lotes[0], "N1", "")])

    assert _unidades(primera) == {"4.2.1": [("Entrega de Edificio 1", "PB", "")]}
    (del_concepto,) = estimaciones.de(primera).conceptos
    assert [(u.lote, u.etiqueta) for u in del_concepto.excluidas] == [(lotes[0], "N1")]
    emitir(primera)
    segunda = borradores.crear(control, del_valle)
    assert _unidades(segunda) == {"4.2.1": [("Entrega de Edificio 1", "N1", "")]}


def test_una_excluida_vuelve_a_incluirse(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    concepto = ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    borrador = borradores.crear(control, del_valle)

    borradores.elegir_unidades(borrador, concepto, excluidas=[(lotes[0], "", "")])
    assert _unidades(borrador) == {}
    borradores.elegir_unidades(borrador, concepto, incluidas=[(lotes[0], "", "")])
    assert _unidades(borrador) == {"4.2.1": [("Entrega de Edificio 1", "", "")]}


def test_una_estimada_no_se_vuelve_a_proponer_aunque_baje_y_el_borrador_lo_avisa(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    emitir(borradores.crear(control, del_valle))

    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]], 75)
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]], 100)
    segunda = borradores.crear(control, del_valle)
    assert _unidades(segunda) == {}
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]], 75)

    (del_concepto,) = estimaciones.de(segunda).conceptos
    assert del_concepto.unidades == []
    assert [(u.nombre_del_lote, u.estimacion.numero) for u in del_concepto.bajaron] == [
        ("Entrega de Edificio 1", 1)
    ]


def test_una_unidad_de_una_estimacion_cancelada_vuelve_a_proponerse(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    primera = borradores.crear(control, del_valle)
    emitir(primera)

    otra = emision.cancelar(control, primera, "Periodo equivocado")

    assert otra.numero == 1
    assert _unidades(otra) == {"4.2.1": [("Entrega de Edificio 1", "", "")]}
    # Entra porque la cancelada ya no cuenta como estimada, no solo porque viene precargada: si
    # contara, entraría igual, pero avisada como precargada sin terminar (y sigue al 100 %).
    (del_concepto,) = estimaciones.de(otra).conceptos
    assert del_concepto.precargadas_sin_terminar == []


def test_renombrar_el_nivel_no_vuelve_a_proponer_lo_ya_estimado(
    obra, control, presupuesto, del_valle, lotes, muros, archivos_en_memoria
):
    ligado(del_valle, control, "nivel", [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    emitir(borradores.crear(control, del_valle))
    rama_modelo = next(p for p in muros["Muro PB"].partidas if p.pk == muros["Muro PB"].clave)

    partidas.etiquetar(control, presupuesto, {rama_modelo: "N4"})

    (del_concepto,) = estimaciones.de(borradores.crear(control, del_valle)).conceptos
    assert del_concepto.unidades == []
    assert del_concepto.bajaron == []
    assert [
        (hoy.texto, antes.texto) for hoy, antes in del_concepto.ya_estimadas_con_otro_nombre
    ] == [("N4", "PB")]


def test_cambiar_la_orientacion_de_una_vivienda_no_la_vuelve_a_proponer(
    obra, control, presupuesto, del_valle, lotes, muros, archivos_en_memoria
):
    viviendas.guardar_prototipo(
        control, presupuesto, {nivel: ["Norte", "Sur"] for nivel in ("PB", "N1", "N2", "N3")}
    )
    ligado(del_valle, control, "vivienda", [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    emitir(borradores.crear(control, del_valle))
    (norte,) = [
        v for v in viviendas.del_lote(lotes[0]).niveles[0].viviendas if v.orientacion == "Norte"
    ]

    viviendas.orientar(norte, "Oriente")

    (del_concepto,) = estimaciones.de(borradores.crear(control, del_valle)).conceptos
    assert del_concepto.unidades == []
    assert [
        (hoy.texto, antes.texto) for hoy, antes in del_concepto.ya_estimadas_con_otro_nombre
    ] == [("PB Oriente", "PB Norte")]


def test_una_vivienda_nueva_en_un_nivel_ya_estimado_si_se_propone(
    obra, control, presupuesto, del_valle, lotes, muros, archivos_en_memoria
):
    viviendas.guardar_prototipo(
        control, presupuesto, {nivel: ["Norte", "Sur"] for nivel in ("PB", "N1", "N2", "N3")}
    )
    ligado(del_valle, control, "vivienda", [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    emitir(borradores.crear(control, del_valle))

    viviendas.agregar(lotes[0], "PB", "Oriente")

    (del_concepto,) = estimaciones.de(borradores.crear(control, del_valle)).conceptos
    assert [u.texto for u in del_concepto.unidades] == ["PB Oriente"]
    assert del_concepto.ya_estimadas_con_otro_nombre == []


def test_el_acumulado_que_rebasa_la_cantidad_contractual_avisa(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    ligado(del_valle, control, "edificio", [muros["Muro PB"]], cantidad=D("2"))
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro PB"]])
    emitir(borradores.crear(control, del_valle))
    capturar(archivos_en_memoria, obra, control, lotes[2], [muros["Muro PB"]])

    (del_concepto,) = estimaciones.de(borradores.crear(control, del_valle)).conceptos

    assert (del_concepto.acumulado_anterior, del_concepto.de_esta) == (2, 1)
    assert del_concepto.acumulado == 3
    assert del_concepto.rebasa


# A mano.


def test_un_concepto_a_mano_guarda_su_volumen_si_los_renglones_lo_suman(control, del_valle):
    banqueta = a_mano(del_valle, control)
    borrador = borradores.crear(control, del_valle)

    borradores.a_mano(
        borrador,
        banqueta,
        volumen=D("120.5"),
        renglones=[("Calle Pino, tramo 1", D("100")), ("Calle Pino, tramo 2", D("20.5"))],
    )

    (del_concepto,) = estimaciones.de(borrador).conceptos
    assert del_concepto.de_esta == D("120.5")
    assert del_concepto.importe == D("42175.00")
    assert [(r.texto, r.cantidad) for r in del_concepto.generador_a_mano] == [
        ("Calle Pino, tramo 1", D("100")),
        ("Calle Pino, tramo 2", D("20.5")),
    ]


def test_un_concepto_a_mano_cuyos_renglones_suman_distinto_no_se_guarda(control, del_valle):
    banqueta = a_mano(del_valle, control)
    borrador = borradores.crear(control, del_valle)

    with pytest.raises(borradores.EstimacionRechazada, match="suman 100"):
        borradores.a_mano(
            borrador, banqueta, volumen=D("120.5"), renglones=[("Calle Pino", D("100"))]
        )

    (del_concepto,) = estimaciones.de(borrador).conceptos
    assert del_concepto.de_esta == 0


def test_a_mano_avisa_al_rebasar_la_cantidad_contractual(control, del_valle):
    banqueta = a_mano(del_valle, control, cantidad=D("100"))
    borrador = borradores.crear(control, del_valle)

    borradores.a_mano(borrador, banqueta, volumen=D("101"), renglones=[("Calle Pino", D("101"))])

    (del_concepto,) = estimaciones.de(borrador).conceptos
    assert del_concepto.rebasa


def test_un_concepto_ligado_no_se_estima_a_mano(control, del_valle, muros):
    concepto = ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    borrador = borradores.crear(control, del_valle)

    with pytest.raises(borradores.EstimacionRechazada, match="posiciones ligadas"):
        borradores.a_mano(borrador, concepto, volumen=D("1"), renglones=[("Lote 1", D("1"))])


def test_una_emitida_no_se_cambia(control, del_valle):
    banqueta = a_mano(del_valle, control)
    borrador = borradores.crear(control, del_valle)
    emitir(borrador)

    with pytest.raises(borradores.EstimacionRechazada, match="borrador"):
        borradores.a_mano(borrador, banqueta, volumen=D("1"), renglones=[("Calle", D("1"))])


# Viviendas a construir.


def test_las_viviendas_propuestas_son_las_que_tienen_alguna_unidad(
    obra, control, presupuesto, del_valle, lotes, muros, archivos_en_memoria
):
    viviendas.guardar_prototipo(
        control, presupuesto, {nivel: ["Norte", "Sur"] for nivel in ("PB", "N1", "N2", "N3")}
    )
    ligado(del_valle, control, "nivel", [muros["Muro PB"]])
    ligado(del_valle, control, "edificio", [muros["Muro N3"]], clave="AZ")
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro PB"], muros["Muro N3"]])

    borrador = borradores.crear(control, del_valle)

    # Edificio 1: las 2 de PB; Edificio 2: sus 8 (la azotea es del edificio completo).
    assert estimaciones.de(borrador).viviendas_propuestas == 10


# Con el % libre (#22), solo el 100 exacto hace estimable una unidad: el 99 no la completa.


def test_por_edificio_con_una_partida_al_99_no_se_propone_y_al_100_si(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    ligado(del_valle, control, "edificio", [pb, n1])
    capturar(archivos_en_memoria, obra, control, lotes[0], [pb], 100)
    capturar(archivos_en_memoria, obra, control, lotes[0], [n1], 99)
    borrador = borradores.crear(control, del_valle)

    assert _unidades(borrador) == {}

    capturar(archivos_en_memoria, obra, control, lotes[0], [n1], 100)
    assert _unidades(borrador) == {"4.2.1": [("Entrega de Edificio 1", "", "")]}


def test_por_nivel_el_nivel_al_99_no_cuenta_y_el_del_100_si(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    n1, n2 = muros["Muro N1"], muros["Muro N2"]
    ligado(del_valle, control, "nivel", [n1, n2])
    capturar(archivos_en_memoria, obra, control, lotes[0], [n1], 99)
    capturar(archivos_en_memoria, obra, control, lotes[0], [n2], 100)

    borrador = borradores.crear(control, del_valle)

    assert _unidades(borrador) == {"4.2.1": [("Entrega de Edificio 1", "N2", "")]}

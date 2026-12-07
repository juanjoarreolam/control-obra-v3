"""Cumplimiento semanal calculado (#215): una actividad de una semana congelada se cumple si la
partida alcanzó en su lote el paso esperado con capturas de fecha hasta el fin de la semana
(ADR 0013). El % de un lote o un presupuesto y las cifras de la obra cuentan actividades: cumplidas
/ programadas.

Hoy es el martes 20/10/2026 (`conftest`); la semana en curso es la del 19/10 (inicio en lunes) y
sus actividades se programaron el martes anterior (`en_el_tiempo.programada_antes`)."""

import datetime
import zoneinfo

import pytest

from avance.tests.utiles import el_maistro
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, partidas, vigente
from presupuesto.tests.utiles import (
    de_otro_archivo,
    modificado_en_opus,
    muros_dentro_de_la_cimentacion,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
    renglon_de_opus,
)
from programa import cumplimiento, semanas
from programa.reglas import Marca
from programa.tests.en_el_tiempo import (
    DEL_12,
    DEL_19,
    HOY,
    capturado_el,
    el_dia,
    programada_antes,
)
from programa.tests.utiles import de_un_contratista, programar
from subcontratos.tests.utiles import BLOCK
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

MEXICO = zoneinfo.ZoneInfo("America/Mexico_City")


def _dia(n: int) -> datetime.date:
    return datetime.date(2026, 10, n)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def del_19(g):
    return semanas.de(g.obra, DEL_19)


@pytest.mark.parametrize(
    ("capturas", "alcanzado", "cumplida"),
    [
        ([(20, 50), (24, 75)], 75, True),
        ([(26, 75)], 0, False),  # capturada después del fin de la semana (domingo 25)
        ([(23, 100)], 100, True),
    ],
)
def test_se_cumple_con_las_capturas_de_la_semana_o_anteriores(
    time_machine, g, del_19, capturas, alcanzado, cumplida, archivos_en_memoria
):
    muros = g.muros(1)
    programada_antes(time_machine, g.residente, g.obra, muros, DEL_19, 75)
    for dia, paso in capturas:
        capturado_el(
            time_machine, archivos_en_memoria, _dia(dia), g.residente, g.obra, [muros], paso
        )

    lote = cumplimiento.del_lote(g.presupuesto, muros.lote, del_19)

    (actividad,) = lote.actividades
    assert (actividad.paso, actividad.alcanzado, actividad.cumplida) == (75, alcanzado, cumplida)
    assert lote.cumplimiento == cumplimiento.Cumplimiento(int(cumplida), 1)


def test_lo_de_un_contratista_capturado_cumple_como_lo_propio(
    time_machine, g, del_19, archivos_en_memoria
):
    """Lo de un contratista se captura sin maistro y cuenta igual que lo propio."""
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    de_un_contratista(g, BLOCK, muros)
    for partida in (muros, cimentacion):
        programada_antes(time_machine, g.residente, g.obra, partida, DEL_19, 100)
    el_dia(time_machine, _dia(24))
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 100)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [cimentacion], 75, maistro=el_maistro(g.obra)
    )
    el_dia(time_machine, HOY)

    lote = cumplimiento.del_lote(g.presupuesto, muros.lote, del_19)

    assert {e.partida.nombre: e.cumplida for e in lote.actividades} == {
        "Muros": True,
        "Cimentación": False,
    }


def test_cuenta_la_captura_del_ultimo_minuto_de_la_semana_y_no_la_del_primero_de_la_siguiente(
    time_machine, g, del_19, archivos_en_memoria
):
    """La semana del 19 termina el domingo 25 a medianoche, hora de la app, y ahí queda fija."""
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    for partida in (muros, cimentacion):
        programada_antes(time_machine, g.residente, g.obra, partida, DEL_19, 75)
    maistro = el_maistro(g.obra)
    for partida, instante in [
        (muros, datetime.datetime(2026, 10, 25, 23, 59, tzinfo=MEXICO)),
        (cimentacion, datetime.datetime(2026, 10, 26, 0, 0, tzinfo=MEXICO)),
    ]:
        time_machine.move_to(instante, tick=False)
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [partida], 75, maistro=maistro)
    el_dia(time_machine, HOY)

    lote = cumplimiento.del_lote(g.presupuesto, muros.lote, del_19)

    assert {e.partida.nombre: (e.alcanzado, e.cumplida) for e in lote.actividades} == {
        "Muros": (75, True),
        "Cimentación": (0, False),
    }


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def vivienda(obra, control):
    """Dos edificios con cuatro muros cada uno (PB a N3)."""
    return prototipo_de_cuatro_niveles(obra, control, edificios=2)


@pytest.fixture
def urbanizacion(obra, control):
    """Sin lotes: los tres «Entrega de Edificio n» son sus partidas."""
    presupuesto = publicar_sintetico(obra, de_otro_archivo()).presupuesto
    elegidos = [renglon_de_opus(presupuesto, opus_id) for opus_id in (10, 20, 30)]
    partidas.elegir(control, presupuesto, elegidos)
    return presupuesto


def _muros(presupuesto, edificio: int):
    return [
        p
        for p in vigente.partidas(presupuesto)
        if p.lote.nombre == f"Entrega de Edificio {edificio}"
    ]


def test_el_lote_el_presupuesto_y_la_obra_cuentan_actividades(
    time_machine, obra, control, vivienda, urbanizacion, archivos_en_memoria
):
    uno, dos = _muros(vivienda, 1), _muros(vivienda, 2)
    edificios = vigente.partidas(urbanizacion)
    for partida in [*uno, *dos, *edificios]:
        programada_antes(time_machine, control, obra, partida, DEL_19, 50)
    capturado_el(
        time_machine,
        archivos_en_memoria,
        _dia(21),
        control,
        obra,
        [*uno[:3], dos[0], edificios[0]],
        50,
    )

    de_la_obra = cumplimiento.de_la_obra(obra, semanas.de(obra, DEL_19))

    del_vivienda, de_urbanizacion = de_la_obra.presupuestos
    assert del_vivienda.presupuesto == vivienda
    assert [(f.lote.nombre, f.cumplimiento.porcentaje) for f in del_vivienda.lotes] == [
        ("Entrega de Edificio 1", 75),
        ("Entrega de Edificio 2", 25),
    ]
    assert del_vivienda.cumplimiento == cumplimiento.Cumplimiento(4, 8)
    assert del_vivienda.cumplimiento.porcentaje == 50
    assert de_urbanizacion.cumplimiento == cumplimiento.Cumplimiento(1, 3)
    assert [f.lote for f in de_urbanizacion.lotes] == [None]
    # Arriba se leen aparte: juntas darían 5 de 11.
    assert de_la_obra.vivienda == cumplimiento.Cumplimiento(4, 8)
    assert de_la_obra.urbanizacion == cumplimiento.Cumplimiento(1, 3)


def test_la_obra_lista_la_vivienda_antes_que_una_urbanizacion_de_nombre_anterior(
    obra, control, vivienda
):
    """«Accesos y vialidades» va antes en el alfabeto que la vivienda: por nombre iría primero."""
    accesos = publicar_sintetico(obra, de_otro_archivo("Accesos y vialidades")).presupuesto
    assert accesos.nombre < vivienda.nombre

    de_la_obra = cumplimiento.de_la_obra(obra, semanas.de(obra, DEL_19))

    assert [p.presupuesto for p in de_la_obra.presupuestos] == [vivienda, accesos]


def test_los_filtros_de_etapa_y_manzana_eligen_los_lotes(
    time_machine, obra, control, vivienda, urbanizacion, archivos_en_memoria
):
    uno, dos = _muros(vivienda, 1), _muros(vivienda, 2)
    edificios = vigente.partidas(urbanizacion)
    for partida in [uno[0], dos[0], *edificios]:
        programada_antes(time_machine, control, obra, partida, DEL_19, 50)
    primera = ficha_del_lote.nueva_etapa(obra, "Primera etapa")
    ficha_del_lote.cambiar(uno[0].lote, manzana=None, etapa=primera)
    capturado_el(
        time_machine, archivos_en_memoria, _dia(21), control, obra, [uno[0], edificios[0]], 50
    )

    de_la_primera = cumplimiento.de_la_obra(obra, semanas.de(obra, DEL_19), etapa=primera)
    con_manzana = cumplimiento.de_la_obra(
        obra, semanas.de(obra, DEL_19), manzana=ficha_del_lote.nueva_manzana(obra, "M1")
    )

    assert [f.lote.nombre for f in de_la_primera.presupuestos[0].lotes] == ["Entrega de Edificio 1"]
    assert de_la_primera.vivienda == cumplimiento.Cumplimiento(1, 1)
    assert con_manzana.vivienda == cumplimiento.Cumplimiento()
    assert con_manzana.vivienda.porcentaje is None


def test_con_un_filtro_lo_de_urbanizacion_no_cuenta_ni_sale(
    time_machine, obra, control, vivienda, urbanizacion, archivos_en_memoria
):
    """ADR 0024: las tres áreas, cumplidas, no tienen etapa ni manzana. Si contaran, «Sin etapa»
    daría 3 de 4 y «Sin manzana» 4 de 5."""
    uno, dos = _muros(vivienda, 1)[0], _muros(vivienda, 2)[0]
    edificios = vigente.partidas(urbanizacion)
    for partida in [uno, dos, *edificios]:
        programada_antes(time_machine, control, obra, partida, DEL_19, 50)
    primera = ficha_del_lote.nueva_etapa(obra, "Primera etapa")
    ficha_del_lote.cambiar(uno.lote, manzana=None, etapa=primera)
    capturado_el(time_machine, archivos_en_memoria, _dia(21), control, obra, [uno, *edificios], 50)
    semana = semanas.de(obra, DEL_19)

    de_la_primera = cumplimiento.de_la_obra(obra, semana, etapa=primera)
    sin_etapa = cumplimiento.de_la_obra(obra, semana, etapa=ficha_del_lote.SIN)
    sin_manzana = cumplimiento.de_la_obra(obra, semana, manzana=ficha_del_lote.SIN)
    sin_filtro = cumplimiento.de_la_obra(obra, semana)

    assert de_la_primera.vivienda == cumplimiento.Cumplimiento(1, 1)
    assert sin_etapa.vivienda == cumplimiento.Cumplimiento(0, 1)
    assert sin_manzana.vivienda == cumplimiento.Cumplimiento(1, 2)
    for filtrado in (de_la_primera, sin_etapa, sin_manzana):
        assert [p.presupuesto for p in filtrado.presupuestos] == [vivienda]
        assert filtrado.urbanizacion is None
    # Control: sin filtro, urbanización sí sale, con su propia cifra.
    assert sin_filtro.vivienda == cumplimiento.Cumplimiento(1, 2)
    assert sin_filtro.urbanizacion == cumplimiento.Cumplimiento(3, 3)
    assert [p.presupuesto for p in sin_filtro.presupuestos] == [vivienda, urbanizacion]
    assert sin_filtro.presupuestos[1].cumplimiento == cumplimiento.Cumplimiento(3, 3)


def test_lo_retirado_o_pendiente_no_cuenta_ni_arriba_ni_abajo(
    time_machine, g, del_19, archivos_en_memoria
):
    muros_3, muros_1 = g.muros(3), g.muros(1)
    for partida in (muros_3, muros_1):
        programada_antes(time_machine, g.residente, g.obra, partida, DEL_19, 50)
    capturado_el(time_machine, archivos_en_memoria, _dia(21), g.residente, g.obra, [muros_3], 50)

    publicar_sintetico(g.obra, modificado_en_opus())  # Edificio 3 pierde «Muros»

    de_la_obra = cumplimiento.de_la_obra(g.obra, del_19)
    edificio_3 = cumplimiento.del_lote(g.presupuesto, muros_3.lote, del_19)
    assert de_la_obra.vivienda == cumplimiento.Cumplimiento(0, 1)
    assert edificio_3.cumplimiento == cumplimiento.Cumplimiento()
    (marcada,) = edificio_3.actividades
    assert (marcada.marca, marcada.cumplida) == (Marca.RETIRADA, False)


def test_lo_pendiente_para_control_de_obra_tampoco_cuenta(time_machine, g, del_19):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    for partida in (muros, cimentacion):
        programada_antes(time_machine, g.residente, g.obra, partida, DEL_19, 50)

    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())  # las dos quedan pendientes

    assert cumplimiento.de_la_obra(g.obra, del_19).vivienda == cumplimiento.Cumplimiento()


def test_solo_se_ofrecen_las_semanas_congeladas_con_actividades(time_machine, g):
    muros = g.muros(1)
    programada_antes(time_machine, g.residente, g.obra, muros, DEL_12, 25)
    programada_antes(time_machine, g.residente, g.obra, muros, DEL_19, 50)
    programar(g.residente, g.obra, muros, 1, 75)  # la del 26/10: aún se edita

    assert [s.inicio for s in cumplimiento.semanas(g.obra)] == [DEL_19, DEL_12]


def test_la_hoja_de_un_lote_ordena_sus_actividades_como_el_presupuesto(
    time_machine, obra, control, vivienda
):
    # Programadas al revés del presupuesto, de N3 a PB; tampoco es el orden alfabético.
    muros = _muros(vivienda, 2)
    for partida in reversed(muros):
        programada_antes(time_machine, control, obra, partida, DEL_19, 50)

    lote = cumplimiento.del_lote(vivienda, muros[0].lote, semanas.de(obra, DEL_19))

    assert [a.partida.nombre for a in lote.actividades] == [
        "Muro PB",
        "Muro N1",
        "Muro N2",
        "Muro N3",
    ]


@pytest.mark.parametrize(
    ("de_a", "cumplidas", "porcentaje"),
    [(40, 1, 50), (49, 1, 50), (50, 2, 100)],
    ids=["a_al_40", "a_al_49", "a_al_50"],
)
def test_el_porcentaje_libre_se_compara_contra_el_paso_programado(
    time_machine, g, del_19, archivos_en_memoria, de_a, cumplidas, porcentaje
):
    """A (Muros) programada al 50 % y B (Cimentación) al 25 %, las dos capturadas dentro de la
    semana: B al 40 % se cumple; A, solo si llega al 50 (#22)."""
    a, b = g.muros(1), g.cimentacion(1)
    programada_antes(time_machine, g.residente, g.obra, a, DEL_19, 50)
    programada_antes(time_machine, g.residente, g.obra, b, DEL_19, 25)
    capturado_el(time_machine, archivos_en_memoria, _dia(22), g.residente, g.obra, [a], de_a)
    capturado_el(time_machine, archivos_en_memoria, _dia(22), g.residente, g.obra, [b], 40)

    lote = cumplimiento.del_lote(g.presupuesto, a.lote, del_19)

    assert {e.partida.nombre: e.cumplida for e in lote.actividades} == {
        "Muros": de_a >= 50,
        "Cimentación": True,
    }
    assert lote.cumplimiento == cumplimiento.Cumplimiento(cumplidas, 2)
    assert lote.cumplimiento.porcentaje == porcentaje

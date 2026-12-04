"""Las unidades de conteo terminadas de cada concepto del contrato (#202; ADR 0006, 0011 y
0012): una unidad cuenta cuando todas sus partidas ligadas están al 100 % en ese lote.

El prototipo sintético (`prototipo_de_cuatro_niveles`) tiene un «Muro PB» a «Muro N3» por
edificio: cuatro posiciones con su etiqueta, replicadas en cada lote."""

import datetime
from decimal import Decimal as D

import pytest

from avance.tests.utiles import muro_partido
from cobro import catalogo, contratos, unidades
from cobro.tests.utiles import capturar, contrato
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente, viviendas
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    con_edificios,
    edificio_1_rehecho,
    prototipo_con_menos_replicas_en_el_2,
    prototipo_con_replicas_salteadas,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def presupuesto(obra, control):
    return prototipo_de_cuatro_niveles(obra, control, edificios=3)


@pytest.fixture
def lotes(presupuesto):
    return vigente.lotes(presupuesto)


@pytest.fixture
def muros(presupuesto):
    """Las posiciones por nombre: «Muro PB» … «Muro N3»."""
    return {p.nombre: p for p in vigente.posiciones(presupuesto)}


@pytest.fixture
def del_valle(obra, control, lotes):
    elegido = contrato(obra, quien=control)
    contratos.agregar_lotes(elegido, lotes)
    return elegido


def ligado(elegido, quien, unidad_de_conteo, posiciones, cantidad=D("100")):
    concepto = catalogo.agregar(
        quien,
        elegido,
        clave="4.2.1",
        grupo="4.2 Obra civil",
        descripcion="Muros",
        unidad=unidad_de_conteo.upper(),
        cantidad=cantidad,
        precio_alzado=D("1000"),
        unidad_de_conteo=unidad_de_conteo,
    )
    catalogo.ligar(concepto, [p.clave for p in posiciones])
    return concepto


def por_lote(del_concepto):
    return {lote.nombre: len(suyas) for lote, suyas in del_concepto.por_lote}


def test_un_edificio_cuenta_solo_con_sus_tres_partidas_ligadas_al_100(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    tres = [muros["Muro PB"], muros["Muro N1"], muros["Muro N2"]]
    ligado(del_valle, control, "edificio", tres)
    capturar(archivos_en_memoria, obra, control, lotes[0], tres)
    capturar(archivos_en_memoria, obra, control, lotes[1], tres)
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro N2"]], 75)
    capturar(
        archivos_en_memoria, obra, control, lotes[2], [muros["Muro N3"]]
    )  # no está ligada: no cuenta

    (edificios,) = unidades.terminadas(del_valle)

    assert por_lote(edificios) == {"Entrega de Edificio 1": 1}
    assert edificios.terminadas == 1
    assert [(u.lote, u.etiqueta, u.orientacion) for u in edificios.unidades] == [(lotes[0], "", "")]


def test_por_nivel_un_edificio_completo_cuenta_cuatro_y_con_pb_y_n1_dos(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    ligado(del_valle, control, "nivel", muros.values())
    capturar(archivos_en_memoria, obra, control, lotes[0], muros.values())
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro PB"], muros["Muro N1"]])

    (niveles,) = unidades.terminadas(del_valle)

    assert por_lote(niveles) == {"Entrega de Edificio 1": 4, "Entrega de Edificio 2": 2}
    assert [(u.lote.nombre, u.etiqueta) for u in niveles.unidades][4:] == [
        ("Entrega de Edificio 2", "PB"),
        ("Entrega de Edificio 2", "N1"),
    ]


def test_por_vivienda_un_nivel_completo_cuenta_sus_dos_viviendas(
    obra, control, presupuesto, del_valle, lotes, muros, archivos_en_memoria
):
    por_nivel = {nivel: ["Norte", "Sur"] for nivel in ("PB", "N1", "N2", "N3")}
    viviendas.guardar_prototipo(control, presupuesto, por_nivel)
    ligado(del_valle, control, "vivienda", muros.values())
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])

    (de_viviendas,) = unidades.terminadas(del_valle)

    assert de_viviendas.terminadas == 2
    assert [(u.lote, u.etiqueta, u.orientacion) for u in de_viviendas.unidades] == [
        (lotes[0], "PB", "Norte"),
        (lotes[0], "PB", "Sur"),
    ]


def test_las_posiciones_sin_etiqueta_no_forman_nivel_y_se_avisan(
    obra, control, presupuesto, del_valle, lotes, muros, archivos_en_memoria
):
    rama_modelo_n3 = next(p for p in muros["Muro N3"].partidas if p.pk == muros["Muro N3"].clave)
    partidas.etiquetar(control, presupuesto, {rama_modelo_n3: ""})
    ligado(del_valle, control, "nivel", [muros["Muro PB"], muros["Muro N3"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"], muros["Muro N3"]])

    (niveles,) = unidades.terminadas(del_valle)

    assert [(u.lote, u.etiqueta) for u in niveles.unidades] == [(lotes[0], "PB")]
    assert niveles.sin_etiqueta == ["Muro N3"]


def test_la_etiqueta_de_la_posicion_se_lee_en_la_que_manda_no_en_la_clave_que_llego_con_su_lote(
    obra, control, presupuesto, del_valle, muros
):
    """El Edificio 1, la rama modelo, entra al 2, que no tiene «Muro N1»: la clave llega con su lote
    y sale primera en el árbol, y la posición se edita en el 3, el sucesor. Sin etiqueta ahí, ya no
    forma nivel, aunque la clave siga con la suya."""
    partidas.quitar(control, PartidaDeControl.objects.get(renglon__opus_id=2020))
    ligado(del_valle, control, "nivel", [muros["Muro PB"], muros["Muro N1"]])
    publicar_sintetico(obra, con_edificios(3, movidos={1000: 2000}))
    clave = PartidaDeControl.objects.get(renglon__opus_id=1020)
    assert vigente.posicion(clave).partidas[0] == clave

    partidas.etiquetar(
        control, presupuesto, {PartidaDeControl.objects.get(renglon__opus_id=3020): ""}
    )

    clave.refresh_from_db()
    assert clave.etiqueta == "N1"
    (niveles,) = unidades.terminadas(del_valle)
    assert niveles.sin_etiqueta == ["Muro N1"]


def test_por_nivel_el_lote_que_volvio_cuenta_con_la_etiqueta_que_la_posicion_tiene_hoy(
    obra, control, presupuesto, del_valle, lotes, muros, archivos_en_memoria
):
    """El Edificio 1 se retira, en el 2 (el sucesor) «Muro N1» pasa a ser el nivel «N5» y el 1
    vuelve. La unidad cuenta las partidas del lote con esa etiqueta: con la de antes, «N1», el nivel
    «N5» no tendría partidas en el 1. Control: el «PB» del 2, que nadie cambió."""
    ligado(del_valle, control, "nivel", [muros["Muro PB"], muros["Muro N1"]])
    publicar_sintetico(obra, con_edificios(3, sin=(1,)))
    del_sucesor = PartidaDeControl.objects.get(renglon__opus_id=2020)
    partidas.etiquetar(control, presupuesto, {del_sucesor: "N5"})
    publicar_sintetico(obra, con_edificios(3))
    hoy = {p.nombre: p for p in vigente.posiciones(presupuesto)}
    capturar(archivos_en_memoria, obra, control, lotes[0], [hoy["Muro N1"]])
    capturar(archivos_en_memoria, obra, control, lotes[1], [hoy["Muro PB"]])

    (niveles,) = unidades.terminadas(del_valle)

    assert [(u.lote, u.etiqueta) for u in niveles.unidades] == [(lotes[0], "N5"), (lotes[1], "PB")]


def test_solo_cuentan_los_lotes_del_contrato(
    obra, control, presupuesto, lotes, muros, archivos_en_memoria
):
    del_valle = contrato(obra, quien=control)
    contratos.agregar_lotes(del_valle, lotes[1:])
    ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[2], [muros["Muro PB"]])

    (edificios,) = unidades.terminadas(del_valle)

    assert por_lote(edificios) == {"Entrega de Edificio 3": 1}


def test_un_concepto_a_mano_no_cuenta_unidades(control, del_valle):
    catalogo.agregar(
        control,
        del_valle,
        clave="9.1",
        grupo="9 Urbanización",
        descripcion="Banqueta",
        unidad="M2",
        cantidad=D("250.5"),
        precio_alzado=D("350"),
    )

    assert unidades.terminadas(del_valle) == []


def test_a_una_fecha_cuentan_las_capturas_de_ese_dia_o_antes(
    obra, control, del_valle, lotes, muros, time_machine, archivos_en_memoria
):
    def hoy(dia):
        time_machine.move_to(datetime.datetime(2026, 10, dia, 15, tzinfo=datetime.UTC), tick=False)

    ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    hoy(14)
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    hoy(16)
    capturar(archivos_en_memoria, obra, control, lotes[2], [muros["Muro PB"]])
    hoy(17)
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro PB"]])

    def al(dia):
        (edificios,) = unidades.terminadas(del_valle, al=datetime.date(2026, 10, dia))
        return edificios.terminadas

    assert (al(13), al(14), al(15), al(16), al(17)) == (0, 1, 1, 2, 3)
    assert unidades.terminadas(del_valle)[0].terminadas == 3  # hoy


def test_rebasar_la_cantidad_contractual_avisa(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    ligado(del_valle, control, "nivel", muros.values(), cantidad=D("5"))
    capturar(archivos_en_memoria, obra, control, lotes[0], muros.values())
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro PB"]])

    (niveles,) = unidades.terminadas(del_valle)

    assert niveles.terminadas == 5
    assert not niveles.rebasa
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro N1"]])
    (niveles,) = unidades.terminadas(del_valle)
    assert (niveles.terminadas, niveles.rebasa) == (6, True)


@pytest.mark.parametrize(
    ("unidad_de_conteo", "esperadas"),
    [
        ("nivel", {"Entrega de Edificio 3": 2, "Entrega de Edificio 4": 1}),
        ("vivienda", {"Entrega de Edificio 3": 5, "Entrega de Edificio 4": 1}),
    ],
)
def test_una_version_que_retira_la_rama_modelo_no_cambia_lo_que_cuenta_en_un_lote_que_sigue(
    obra, control, archivos_en_memoria, unidad_de_conteo, esperadas
):
    """Sin niveles del prototipo, cada edificio contaría como una vivienda y un concepto por nivel
    no propondría ninguna unidad. PB (2 viviendas) y N1 (3) en el Edificio 3; N2 (1) en el 4."""
    presupuesto = prototipo_con_menos_replicas_en_el_2(obra, control)
    viviendas.guardar_prototipo(
        control,
        presupuesto,
        {"PB": ["Norte", "Sur"], "N1": ["Norte", "Sur", "Oriente"], "N2": ["Norte"], "N3": ["Sur"]},
    )
    lotes = vigente.lotes(presupuesto)
    muros = {p.nombre: p for p in vigente.posiciones(presupuesto)}
    del_valle = contrato(obra, quien=control)
    contratos.agregar_lotes(del_valle, lotes)
    ligado(del_valle, control, unidad_de_conteo, muros.values())
    capturar(archivos_en_memoria, obra, control, lotes[2], [muros["Muro PB"], muros["Muro N1"]])
    capturar(archivos_en_memoria, obra, control, lotes[3], [muros["Muro N2"]])
    (antes,) = unidades.terminadas(del_valle)
    assert por_lote(antes) == esperadas

    publicar_sintetico(obra, edificio_1_rehecho())

    (despues,) = unidades.terminadas(del_valle)
    assert por_lote(despues) == esperadas
    assert [u.clave for u in despues.unidades] == [u.clave for u in antes.unidades]


@pytest.mark.parametrize(
    ("unidad_de_conteo", "esperadas"),
    [("nivel", {4000: 1}), ("vivienda", {4000: 4})],
)
def test_el_nivel_que_se_edita_en_otro_lote_sigue_contando_en_cada_lote(
    obra, control, archivos_en_memoria, unidad_de_conteo, esperadas
):
    """«Muro N3» no tiene partida en el sucesor y se edita en el Edificio 2. Cada muro es su propio
    nivel: sin contarlo, el nivel desaparecería y el 4, con su «Muro N3» al 100, no contaría sus
    cuatro viviendas."""
    presupuesto = prototipo_con_replicas_salteadas(obra, control)
    viviendas.guardar_prototipo(
        control,
        presupuesto,
        {
            "PB": ["Norte"],
            "N1": ["Norte", "Sur"],
            "N2": ["Norte", "Sur", "Oriente"],
            "N3": ["Norte", "Sur", "Oriente", "Poniente"],
        },
    )
    del_valle = contrato(obra, quien=control)
    contratos.agregar_lotes(del_valle, vigente.lotes(presupuesto))
    ligado(del_valle, control, unidad_de_conteo, vigente.posiciones(presupuesto))

    publicar_sintetico(obra, edificio_1_rehecho(5))

    lotes = {lote.renglon.opus_id: lote for lote in vigente.lotes(presupuesto)}
    muros = {p.nombre: p for p in vigente.posiciones(presupuesto)}
    capturar(archivos_en_memoria, obra, control, lotes[4000], [muros["Muro N3"]])
    (terminadas,) = unidades.terminadas(del_valle)
    assert {lote.renglon.opus_id: len(suyas) for lote, suyas in terminadas.por_lote} == esperadas


def test_el_lote_nuevo_recibe_las_viviendas_del_prototipo_y_no_entra_solo_al_contrato(
    obra, control
):
    presupuesto = prototipo_con_menos_replicas_en_el_2(obra, control)
    viviendas.guardar_prototipo(
        control,
        presupuesto,
        {"PB": ["Norte", "Sur"], "N1": ["Norte", "Sur", "Oriente"], "N2": ["Norte"], "N3": ["Sur"]},
    )
    del_valle = contrato(obra, quien=control)
    contratos.agregar_lotes(del_valle, vigente.lotes(presupuesto))

    publicar_sintetico(obra, edificio_1_rehecho())

    # El mismo nombre que el retirado: lo distingue su renglón, el del edificio rehecho.
    (nuevo,) = [lote for lote in vigente.lotes(presupuesto) if lote.renglon.opus_id == 51000]
    assert vigente.cuantas_viviendas([nuevo]) == 7
    assert nuevo not in [fila.lote for fila in contratos.lotes(del_valle)]
    assert [fila.lote for fila in contratos.lotes_por_agregar(del_valle)] == [nuevo]


def test_un_nivel_de_un_muro_partido_cuenta_solo_con_el_fierro_el_molde_y_el_colado_al_100(
    obra, control, archivos_en_memoria
):
    # «MURO N1» partido en sus tres conceptos (ADR 0018), replicado en tres edificios.
    muro = muro_partido(obra, control, edificios=3)
    lotes = vigente.lotes(muro.presupuesto)
    del_valle = contrato(obra, quien=control)
    contratos.agregar_lotes(del_valle, lotes)
    ligado(del_valle, control, "nivel", muro.los_tres)
    capturar(archivos_en_memoria, obra, control, lotes[0], muro.los_tres)
    capturar(archivos_en_memoria, obra, control, lotes[1], [muro.molde, muro.fierro])
    capturar(archivos_en_memoria, obra, control, lotes[1], [muro.colado], 75)
    capturar(archivos_en_memoria, obra, control, lotes[2], [muro.colado])

    (niveles,) = unidades.terminadas(del_valle)

    # Los tres conceptos son de N1: el Edificio 1 cuenta un nivel, no tres.
    assert por_lote(niveles) == {"Entrega de Edificio 1": 1}
    assert [(u.lote.nombre, u.etiqueta) for u in niveles.unidades] == [
        ("Entrega de Edificio 1", "N1")
    ]
    capturar(archivos_en_memoria, obra, control, lotes[1], [muro.colado])
    (niveles,) = unidades.terminadas(del_valle)
    assert por_lote(niveles) == {"Entrega de Edificio 1": 1, "Entrega de Edificio 2": 1}

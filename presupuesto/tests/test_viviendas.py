"""Las viviendas de un prototipo: se capturan por nivel, se replican en sus lotes vigentes y cada
lote las ajusta como excepción (spec #207, ticket #203)."""

import pytest

from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto import lotificacion, partidas, vigente, viviendas
from presupuesto.models import Renglon
from presupuesto.tests.utiles import (
    NIVELES_DE_CUATRO,
    con_edificios,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
)

pytestmark = pytest.mark.django_db

NORTE_Y_SUR = {nivel: ["Norte", "Sur"] for nivel in NIVELES_DE_CUATRO}


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def control(arboleda):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", arboleda)
    return usuario


def _cuantas_por_lote(lotes) -> list[int]:
    por_lote = vigente.viviendas(lotes)
    return [len(por_lote[lote.pk]) for lote in lotes]


def test_dos_por_nivel_en_cuatro_niveles_son_8_por_lote_y_376_en_los_47_lotes(arboleda, control):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=47)
    lotes = vigente.lotes(presupuesto)

    viviendas.guardar_prototipo(control, presupuesto, NORTE_Y_SUR)

    assert len(lotes) == 47
    assert _cuantas_por_lote(lotes) == [8] * 47
    assert vigente.cuantas_viviendas(lotes) == 376
    assert [(v.etiqueta, v.orientacion) for v in vigente.viviendas(lotes[:1])[lotes[0].pk]] == [
        ("PB", "Norte"),
        ("PB", "Sur"),
        ("N1", "Norte"),
        ("N1", "Sur"),
        ("N2", "Norte"),
        ("N2", "Sur"),
        ("N3", "Norte"),
        ("N3", "Sur"),
    ]


def test_dos_viviendas_norte_en_el_mismo_nivel_se_rechazan(arboleda, control):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=2)
    viviendas.guardar_prototipo(control, presupuesto, NORTE_Y_SUR)
    repetida = {**NORTE_Y_SUR, "N1": ["Norte", " norte "]}

    with pytest.raises(viviendas.ViviendasRechazadas, match="Dos viviendas «norte» en N1"):
        viviendas.guardar_prototipo(control, presupuesto, repetida)

    assert viviendas.prototipo(presupuesto).por_lote == 8
    assert vigente.cuantas_viviendas(vigente.lotes(presupuesto)) == 16


def test_un_nivel_lleva_a_lo_mas_50_viviendas(arboleda, control):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=2)
    lotes = vigente.lotes(presupuesto)
    cincuenta = [f"Vista {n}" for n in range(1, 51)]
    # El tope es de cada nivel, no del prototipo, y los textos vacíos no cuentan.
    viviendas.guardar_prototipo(
        control, presupuesto, {"PB": cincuenta, "N1": ["", *cincuenta, " "], "N3": ["Norte"]}
    )
    assert _cuantas_por_lote(lotes) == [101, 101]

    with pytest.raises(viviendas.ViviendasRechazadas) as rechazo:
        viviendas.guardar_prototipo(
            control, presupuesto, {"PB": ["Sur"], "N1": [*cincuenta, "Vista 51"]}
        )

    assert str(rechazo.value) == "N1 trae más de 50 viviendas: un nivel lleva a lo más 50."
    # No se guardó nada, tampoco lo del nivel que sí cabía.
    assert viviendas.prototipo(presupuesto).por_lote == 101
    assert _cuantas_por_lote(lotes) == [101, 101]


def test_de_un_nivel_con_viviendas_de_mas_solo_se_dice_eso_y_se_deja_de_leer(arboleda, control):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=2)
    leidas = []

    def muchas():
        for _ in range(3000):
            leidas.append("Norte")
            yield "Norte"

    with pytest.raises(viviendas.ViviendasRechazadas) as rechazo:
        viviendas.guardar_prototipo(control, presupuesto, {"N2": muchas(), "N3": ["Sur", "sur"]})

    # Sin un aviso por cada repetida; lo del otro nivel sí se dice.
    assert str(rechazo.value) == (
        "N2 trae más de 50 viviendas: un nivel lleva a lo más 50; Dos viviendas «sur» en N3: la "
        "orientación es única dentro del nivel."
    )
    assert len(leidas) == 51


def _la_de(lote, etiqueta, orientacion):
    (vivienda,) = [
        v
        for nivel in viviendas.del_lote(lote).niveles
        for v in nivel.viviendas
        if (v.etiqueta, v.orientacion) == (etiqueta, orientacion)
    ]
    return vivienda


def test_quitar_una_vivienda_en_uno_de_10_lotes_lo_deja_en_7_y_el_prototipo_da_12_a_los_otros_9(
    arboleda, control
):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=10)
    lotes = vigente.lotes(presupuesto)
    viviendas.guardar_prototipo(control, presupuesto, NORTE_Y_SUR)
    excepcion, otro = lotes[5], lotes[6]

    viviendas.quitar(_la_de(excepcion, "N3", "Sur"))
    antes = _cuantas_por_lote(lotes)
    tres_por_nivel = {nivel: ["Norte", "Sur", "Oriente"] for nivel in NIVELES_DE_CUATRO}
    replica = viviendas.guardar_prototipo(control, presupuesto, tres_por_nivel)

    assert len(lotes) == 10
    assert antes == [8] * 5 + [7] + [8] * 4
    assert _cuantas_por_lote(lotes) == [12] * 5 + [7] + [12] * 4
    assert (replica.replicados, replica.con_excepcion) == (9, [excepcion])
    assert vigente.cuantas_viviendas(lotes) == 12 * 9 + 7
    assert viviendas.del_lote(excepcion).con_excepcion
    assert not viviendas.del_lote(otro).con_excepcion


def test_agregar_o_cambiar_orientacion_en_un_lote_no_repite_la_del_nivel_y_volver_lo_deshace(
    arboleda, control
):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=2)
    uno, dos = vigente.lotes(presupuesto)
    viviendas.guardar_prototipo(control, presupuesto, NORTE_Y_SUR)

    viviendas.agregar(uno, "N2", "Oriente")
    viviendas.orientar(_la_de(uno, "PB", "Sur"), "Poniente")
    with pytest.raises(viviendas.ViviendasRechazadas, match="Ya hay una vivienda «norte» en N2"):
        viviendas.agregar(uno, "N2", "norte")
    with pytest.raises(viviendas.ViviendasRechazadas, match="Ya hay una vivienda «Norte» en PB"):
        viviendas.orientar(_la_de(uno, "PB", "Poniente"), "Norte")
    with pytest.raises(viviendas.ViviendasRechazadas, match="«N5» no es un nivel"):
        viviendas.agregar(uno, "N5", "Norte")
    ajustadas = vigente.viviendas([uno])[uno.pk]
    viviendas.volver_al_prototipo(uno)

    assert [(v.etiqueta, v.orientacion) for v in ajustadas][:2] == [
        ("PB", "Norte"),
        ("PB", "Poniente"),
    ]
    assert [v.orientacion for v in ajustadas if v.etiqueta == "N2"] == ["Norte", "Sur", "Oriente"]
    assert _cuantas_por_lote([uno, dos]) == [8, 8]
    assert not viviendas.del_lote(uno).con_excepcion


def test_los_lotes_retirados_no_reciben_viviendas_y_los_nuevos_de_una_version_si(arboleda, control):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=3)
    viviendas.guardar_prototipo(control, presupuesto, NORTE_Y_SUR)
    *_, tres = vigente.lotes(presupuesto)

    publicar_sintetico(arboleda, con_edificios(4, sin=(3,)))  # Opus quitó el 3 y trajo el 4
    *_, cuatro = vigente.lotes(presupuesto)
    del_cuatro = len(vigente.viviendas([cuatro])[cuatro.pk])
    sin_el_tres = viviendas.guardar_prototipo(
        control, presupuesto, {nivel: ["Norte"] for nivel in NIVELES_DE_CUATRO}
    )
    vigentes = vigente.lotes(presupuesto)
    with pytest.raises(viviendas.ViviendasRechazadas, match="está retirado"):
        viviendas.agregar(tres, "PB", "Sur")
    retirado = viviendas.del_lote(tres)

    assert (cuatro.nombre, del_cuatro) == ("Entrega de Edificio 4", 8)  # las del prototipo
    assert sin_el_tres.replicados == 3  # los edificios 1, 2 y 4
    assert tres not in vigentes
    assert vigente.viviendas([tres]) == {tres.pk: []}
    assert vigente.cuantas_viviendas([*vigentes, tres]) == 12
    assert (retirado.retirado, retirado.cuantas) == (True, 0)


def test_los_lotes_nuevos_de_una_version_reciben_las_viviendas_del_prototipo(arboleda, control):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=2)
    viviendas.guardar_prototipo(control, presupuesto, NORTE_Y_SUR)

    publicar_sintetico(arboleda, con_edificios(3))
    *_, nuevo = vigente.lotes(presupuesto)

    assert nuevo.nombre == "Entrega de Edificio 3"
    assert len(vigente.viviendas([nuevo])[nuevo.pk]) == 8


def test_cambiar_el_nivel_de_lotificacion_rehace_los_lotes_con_las_viviendas_del_prototipo(
    arboleda, control
):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=2)
    viviendas.guardar_prototipo(control, presupuesto, NORTE_Y_SUR)
    uno, _ = vigente.lotes(presupuesto)
    viviendas.quitar(_la_de(uno, "PB", "Sur"))
    for partida in vigente.partidas(presupuesto):
        if partida.lote_id == uno.pk:
            partidas.quitar(control, partida)  # y sus réplicas
    admin = crear_administrador("otro-admin")

    lotificacion.cambiar_nivel(admin, presupuesto, 3)  # cada muro es un lote: sin niveles
    sin_niveles = vigente.cuantas_viviendas(vigente.lotes(presupuesto))
    lotificacion.cambiar_nivel(admin, presupuesto, 2)
    partidas.elegir(
        control,
        presupuesto,
        [
            p
            for p in Renglon.objects.filter(
                presupuesto=presupuesto, opus_id__in=[1010, 1020, 1030, 1040]
            )
        ],
    )

    assert sin_niveles == 8  # cuatro muros en cada uno de los dos edificios
    assert _cuantas_por_lote(vigente.lotes(presupuesto)) == [8, 8]


def test_sin_niveles_cada_lote_es_una_vivienda_con_la_orientacion_de_su_ficha(arboleda, control):
    presupuesto = publicar_sintetico(arboleda, nivel_de_lotificacion=2).presupuesto
    uno, dos, tres = vigente.lotes(presupuesto)

    viviendas.orientar_el_lote(uno, "  Norte ")
    with pytest.raises(viviendas.ViviendasRechazadas, match="no tiene niveles"):
        viviendas.guardar_prototipo(control, presupuesto, {"PB": ["Norte"]})
    with pytest.raises(viviendas.ViviendasRechazadas, match="no tiene niveles"):
        viviendas.agregar(dos, "PB", "Norte")
    por_lote = vigente.viviendas([uno, dos, tres])

    assert [
        [(v.etiqueta, v.orientacion) for v in por_lote[lote.pk]] for lote in (uno, dos, tres)
    ] == [
        [("", "Norte")],
        [("", "")],
        [("", "")],
    ]
    assert vigente.cuantas_viviendas([uno, dos, tres]) == 3
    assert viviendas.prototipo(presupuesto).sin_niveles

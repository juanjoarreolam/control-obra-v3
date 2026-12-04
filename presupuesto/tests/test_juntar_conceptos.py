"""Control de obra junta varios conceptos de un agrupador en una partida de control (ADR 0020,
spec #375): `presupuesto.partidas.juntar`, que la replica en los lotes por la posición de sus
conceptos.

Los datos son la cimentación y las losas de `con_cimentacion_y_losas`: las cuatro contraligas
de «CIMENTACION EDIFICIO», de importes distintos y con la losa plana entre la primera y las otras
tres, y el fierro de cada losa (malla, anclaje y trabes), con la cimbra entre la malla y el
anclaje."""

from decimal import Decimal as D

import pytest

from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import Renglon
from presupuesto.tests.utiles import (
    ANCLAJE,
    CIMBRA_DE_LOSA,
    CONTRALIGAS,
    CT0_25X35,
    CT0_25X40,
    CT2_25X35,
    CT3_25X40,
    EXCAVACION,
    FIERRO,
    LOSA_PLANA,
    MALLA_DE_LOSA,
    TRABES,
    cimentacion,
    con_cimentacion_y_losas,
    concepto_de_la_cimentacion,
    concepto_de_la_losa,
    losa,
    prototipo_de_cimentacion_y_losas,
    publicar_sintetico,
    renglon_de_opus,
    usos_dobles,
)

pytestmark = pytest.mark.django_db

EDIFICIO = {n: f"Entrega de Edificio {n}" for n in (1, 2, 3, 4)}
CONTRALIGAS_DE = "CIMENTACION EDIFICIO › Contraligas"


@pytest.fixture
def control():
    return crear_usuario("control")


def _renglones(presupuesto, *opus_ids) -> list[Renglon]:
    return [renglon_de_opus(presupuesto, opus_id) for opus_id in opus_ids]


def _contraligas(edificio, cuales=CONTRALIGAS) -> list[int]:
    return [concepto_de_la_cimentacion(edificio, cual) for cual in cuales]


def _conceptos_de_cada_una(presupuesto) -> dict[str, list[int]]:
    """Los ID de Opus de los renglones que ocupa cada partida vigente, por la partida
    («nombre · lote»), en el orden de `vigente.partidas`."""
    vigentes = vigente.partidas(presupuesto)
    ocupados = vigente.renglones_ocupados(vigentes)
    opus = dict(Renglon.objects.filter(pk__in=ocupados).values_list("pk", "opus_id"))
    resultado: dict[str, list[int]] = {str(p): [] for p in vigentes}
    for renglon, partida in ocupados.items():
        resultado[str(partida)].append(opus[renglon])
    return {nombre: sorted(conceptos) for nombre, conceptos in resultado.items()}


def test_juntar_las_contraligas_en_la_rama_modelo_las_replica_con_las_que_casan_en_cada_lote(
    control,
):
    # El Edificio 3 no trae la CT-2; el Edificio 4 no trae ninguna contraliga.
    presupuesto = prototipo_de_cimentacion_y_losas(
        crear_obra(),
        edificios=4,
        sin_conceptos=[concepto_de_la_cimentacion(3, CT2_25X35), *_contraligas(4)],
    )

    eleccion = partidas.juntar(
        control,
        presupuesto,
        _renglones(presupuesto, *_contraligas(1)),
        "Contraligas",
        etiqueta="PB",
    )

    modelo = eleccion.creadas[0]
    assert [(str(p), p.nombre_corto, p.etiqueta, p.modelo) for p in eleccion.creadas] == [
        (f"{CONTRALIGAS_DE} · {EDIFICIO[1]}", "Contraligas", "PB", None),
        (f"{CONTRALIGAS_DE} · {EDIFICIO[2]}", "Contraligas", "PB", modelo),
        (f"{CONTRALIGAS_DE} · {EDIFICIO[3]}", "Contraligas", "PB", modelo),
    ]
    # Cada una con las contraligas de su lote; la del Edificio 3, con las tres que trae.
    assert _conceptos_de_cada_una(presupuesto) == {
        f"{CONTRALIGAS_DE} · {EDIFICIO[1]}": _contraligas(1),
        f"{CONTRALIGAS_DE} · {EDIFICIO[2]}": _contraligas(2),
        f"{CONTRALIGAS_DE} · {EDIFICIO[3]}": _contraligas(3, (CT0_25X40, CT0_25X35, CT3_25X40)),
    }
    # $157,133 + $4,976 + $2,832 + $11,818; sin la CT-2, $2,832 menos.
    assert list(vigente.importes(presupuesto).partidas.values()) == [
        D("176759"),
        D("176759"),
        D("173927"),
    ]
    # En el Edificio 4 no casa ninguna: queda sin casar.
    assert [(lote.nombre, str(p)) for lote, p in eleccion.sin_casar] == [
        (EDIFICIO[4], f"{CONTRALIGAS_DE} · {EDIFICIO[1]}")
    ]


def _fierro(edificio, nivel) -> list[int]:
    return [concepto_de_la_losa(edificio, nivel, cual) for cual in FIERRO]


def test_sin_etiqueta_lleva_la_propuesta_de_su_agrupador_y_sus_replicas_tambien(control):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)

    for nivel in (1, 2):
        partidas.juntar(control, presupuesto, _renglones(presupuesto, *_fierro(1, nivel)), "Fierro")

    # El nivel de cada losa, como el que se propone para cualquiera de sus conceptos.
    assert [(str(p), p.etiqueta) for p in vigente.partidas(presupuesto)] == [
        (f"LOSA N1 › Fierro · {EDIFICIO[1]}", "N1"),
        (f"LOSA N2 › Fierro · {EDIFICIO[1]}", "N2"),
        (f"LOSA N1 › Fierro · {EDIFICIO[2]}", "N1"),
        (f"LOSA N2 › Fierro · {EDIFICIO[2]}", "N2"),
    ]


def test_juntar_a_mano_en_otro_lote_deja_la_partida_solo_ahi(control):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=3)
    # El Edificio 1 queda de rama modelo con el fierro de su «LOSA N1».
    partidas.juntar(control, presupuesto, _renglones(presupuesto, *_fierro(1, 1)), "Fierro")

    eleccion = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_contraligas(2)), "Contraligas"
    )

    assert [(str(p), p.modelo) for p in eleccion.creadas] == [
        (f"{CONTRALIGAS_DE} · {EDIFICIO[2]}", None)
    ]
    assert eleccion.sin_casar == []
    # Ni la rama modelo ni el Edificio 3 tienen las contraligas; el fierro, todos.
    assert [str(p) for p in vigente.partidas(presupuesto)] == [
        f"LOSA N1 › Fierro · {EDIFICIO[1]}",
        f"{CONTRALIGAS_DE} · {EDIFICIO[2]}",
        f"LOSA N1 › Fierro · {EDIFICIO[2]}",
        f"LOSA N1 › Fierro · {EDIFICIO[3]}",
    ]


def test_sin_rama_modelo_el_lote_donde_se_junta_queda_de_rama_modelo(control):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    edificio_2 = vigente.lotes(presupuesto)[1]

    eleccion = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_contraligas(2)), "Contraligas"
    )

    presupuesto.refresh_from_db()
    assert presupuesto.rama_modelo == edificio_2
    modelo = eleccion.creadas[0]
    assert [(str(p), p.modelo) for p in eleccion.creadas] == [
        (f"{CONTRALIGAS_DE} · {EDIFICIO[2]}", None),
        (f"{CONTRALIGAS_DE} · {EDIFICIO[1]}", modelo),
    ]


def test_sin_lotes_no_hay_replicas(control):
    presupuesto = publicar_sintetico(crear_obra(), con_cimentacion_y_losas(2)).presupuesto

    eleccion = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_contraligas(1)), "Contraligas"
    )

    # Con el lugar de su agrupador como etiqueta propuesta, sin lote.
    assert [(p.nombre, p.lote, p.etiqueta) for p in eleccion.creadas] == [
        (CONTRALIGAS_DE, None, EDIFICIO[1])
    ]
    assert eleccion.sin_casar == []
    # Las contraligas del Edificio 2 siguen sin partida; las del 1, ya no.
    sin_partida = [c.nodo.opus_id for c in partidas.conceptos_sin_partida(presupuesto)]
    assert set(_contraligas(2)) <= set(sin_partida)
    assert not set(_contraligas(1)) & set(sin_partida)


# La réplica no ocupa un renglón que ya ocupa otra partida en su lote, ni uno dentro de ella.


def _a_mano_en_el_edificio_2(control, presupuesto, opus_id):
    """La excavación del Edificio 1 deja la rama modelo ahí; `opus_id`, del Edificio 2, se elige a
    mano en él."""
    excavacion = concepto_de_la_cimentacion(1, EXCAVACION)
    partidas.elegir(control, presupuesto, _renglones(presupuesto, excavacion))
    (a_mano,) = partidas.elegir(control, presupuesto, _renglones(presupuesto, opus_id)).creadas
    assert a_mano.modelo is None
    return a_mano


def test_la_replica_de_un_concepto_no_cae_dentro_de_otra_partida_de_su_lote(control):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    _a_mano_en_el_edificio_2(control, presupuesto, losa(2, 1))

    eleccion = partidas.elegir(
        control,
        presupuesto,
        _renglones(presupuesto, *(concepto_de_la_losa(1, n, MALLA_DE_LOSA) for n in (1, 2))),
    )

    malla_n1, malla_n2 = (f"LOSA N{n} › Malla electrosoldada en losa" for n in (1, 2))
    # La malla de «LOSA N1» del Edificio 2 está dentro de esa losa, que ya es partida: no casa.
    assert [(lote.nombre, str(p)) for lote, p in eleccion.sin_casar] == [
        (EDIFICIO[2], f"{malla_n1} · {EDIFICIO[1]}")
    ]
    # Control: la de «LOSA N2», que no está en ninguna, sí se replica.
    assert [str(p) for p in eleccion.creadas] == [
        f"{malla_n1} · {EDIFICIO[1]}",
        f"{malla_n2} · {EDIFICIO[1]}",
        f"{malla_n2} · {EDIFICIO[2]}",
    ]
    # Sin réplica no hay concepto que quede fuera de ella: lo dice `sin_casar`.
    assert eleccion.ya_ocupados == []


CT2_DE = "CIMENTACION EDIFICIO › Contraliga perimetral CT-2, 25x35"


def test_la_replica_de_varios_conceptos_no_lleva_el_que_ya_es_partida_en_su_lote_y_lo_avisa(
    control,
):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    ct2 = _a_mano_en_el_edificio_2(control, presupuesto, concepto_de_la_cimentacion(2, CT2_25X35))

    eleccion = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_contraligas(1)), "Contraligas"
    )

    assert eleccion.sin_casar == []
    # No es un rechazo: se avisa el concepto, el lote y la partida que ya lo ocupa.
    assert [(a.lote.nombre, a.concepto.opus_id, a.ocupado_por) for a in eleccion.ya_ocupados] == [
        (EDIFICIO[2], concepto_de_la_cimentacion(2, CT2_25X35), ct2)
    ]
    assert [str(a) for a in eleccion.ya_ocupados] == [
        f"«{CT2_DE}» en «{EDIFICIO[2]}» ya es partida de control: la réplica de «{CONTRALIGAS_DE}»"
        " queda sin él"
    ]
    # La réplica del Edificio 2 lleva las otras tres; la CT-2 sigue en su partida.
    assert _conceptos_de_cada_una(presupuesto) == {
        f"CIMENTACION EDIFICIO › Excavación de cimentación · {EDIFICIO[n]}": [
            concepto_de_la_cimentacion(n, EXCAVACION)
        ]
        for n in (1, 2)
    } | {
        f"{CONTRALIGAS_DE} · {EDIFICIO[1]}": _contraligas(1),
        f"{CONTRALIGAS_DE} · {EDIFICIO[2]}": _contraligas(2, (CT0_25X40, CT0_25X35, CT3_25X40)),
        str(ct2): [concepto_de_la_cimentacion(2, CT2_25X35)],
    }


def test_cambiar_sus_conceptos_avisa_los_que_en_el_lote_de_una_replica_estan_en_otra_partida(
    control,
):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    dos_ct0 = (CT0_25X40, CT0_25X35)
    modelo, _ = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_contraligas(1, dos_ct0)), "Contraligas"
    ).creadas
    # En el Edificio 2, la CT-2 y la CT-3 se juntan a mano.
    partidas.juntar(
        control,
        presupuesto,
        _renglones(presupuesto, *_contraligas(2, (CT2_25X35, CT3_25X40))),
        "Las otras",
    )

    cambio = partidas.cambiar_conceptos(
        control,
        modelo,
        _renglones(presupuesto, *_contraligas(1, (CT0_25X40, CT2_25X35, CT3_25X40))),
    )

    assert cambio.sin_casar == []
    assert [str(a) for a in cambio.ya_ocupados] == [
        f"«CIMENTACION EDIFICIO › Contraliga perimetral {cual}» en «{EDIFICIO[2]}» ya está en"
        f" «CIMENTACION EDIFICIO › Las otras»: la réplica de «{CONTRALIGAS_DE}» queda sin él"
        for cual in ("CT-2, 25x35", "CT-3, 25x40")
    ]
    # La réplica queda con la CT-0 de 25x40, la que cabe; la juntada a mano, con las suyas.
    conceptos = _conceptos_de_cada_una(presupuesto)
    assert conceptos[f"{CONTRALIGAS_DE} · {EDIFICIO[2]}"] == _contraligas(2, (CT0_25X40,))
    assert conceptos[f"CIMENTACION EDIFICIO › Las otras · {EDIFICIO[2]}"] == _contraligas(
        2, (CT2_25X35, CT3_25X40)
    )


# Los rechazos: todo o nada, con el porqué, y cada uno con su control.


def _vistas(presupuesto) -> list[str]:
    return [str(p) for p in vigente.partidas(presupuesto)]


def test_juntar_un_solo_concepto_se_rechaza_y_dos_se_juntan(control):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    ct0_25x40, ct0_25x35 = _renglones(presupuesto, *_contraligas(1, (CT0_25X40, CT0_25X35)))

    # Uno solo, o el mismo dos veces.
    for conceptos in ([ct0_25x40], [ct0_25x40, ct0_25x40]):
        with pytest.raises(partidas.EleccionRechazada) as rechazo:
            partidas.juntar(control, presupuesto, conceptos, "Contraligas")
        assert str(rechazo.value) == (
            "Se juntan al menos dos conceptos: uno solo se elige como partida."
        )
    assert _vistas(presupuesto) == []

    # Control: con dos, sí.
    partidas.juntar(control, presupuesto, [ct0_25x40, ct0_25x35], "Contraligas")
    assert _vistas(presupuesto) == [
        f"{CONTRALIGAS_DE} · {EDIFICIO[1]}",
        f"{CONTRALIGAS_DE} · {EDIFICIO[2]}",
    ]


def test_juntar_un_agrupador_o_un_concepto_retirado_se_rechaza_y_los_vigentes_se_juntan(control):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=2)
    # Una versión retira la CT-2 del Edificio 1.
    publicar_sintetico(
        obra, con_cimentacion_y_losas(2, sin_conceptos=_contraligas(1, (CT2_25X35,)))
    )
    la_cimentacion, ct2, *vigentes = _renglones(
        presupuesto, cimentacion(1), *_contraligas(1, (CT2_25X35, CT0_25X40, CT0_25X35))
    )

    with pytest.raises(partidas.EleccionRechazada) as rechazo:
        partidas.juntar(control, presupuesto, [la_cimentacion, ct2, *vigentes], "Contraligas")

    assert str(rechazo.value) == (
        "«CIMENTACION EDIFICIO» no es un concepto; «CIMENTACION EDIFICIO › Contraliga perimetral"
        " CT-2, 25x35» no está en la versión vigente."
    )
    assert _vistas(presupuesto) == []
    # Control: sus contraligas vigentes, sí.
    partidas.juntar(control, presupuesto, vigentes, "Contraligas")
    assert _vistas(presupuesto) == [
        f"{CONTRALIGAS_DE} · {EDIFICIO[1]}",
        f"{CONTRALIGAS_DE} · {EDIFICIO[2]}",
    ]


def test_juntar_conceptos_de_dos_agrupadores_se_rechaza_y_los_de_uno_se_juntan(control):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    fierro_n1 = _renglones(presupuesto, *_fierro(1, 1))
    malla_n2 = renglon_de_opus(presupuesto, concepto_de_la_losa(1, 2, MALLA_DE_LOSA))
    ct0_25x40, ct0_25x35 = (
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(edificio, cual))
        for edificio, cual in ((1, CT0_25X40), (2, CT0_25X35))
    )

    # La malla de «LOSA N2», con el mismo texto que la de «LOSA N1»; y dos contraligas de
    # cimentaciones que se llaman igual, en dos lotes: se nombran con su lote.
    for conceptos, agrupadores in (
        ([*fierro_n1[:2], malla_n2], "«LOSA N1» y «LOSA N2»"),
        (
            [ct0_25x40, ct0_25x35],
            f"«CIMENTACION EDIFICIO · {EDIFICIO[1]}» y «CIMENTACION EDIFICIO · {EDIFICIO[2]}»",
        ),
    ):
        with pytest.raises(partidas.EleccionRechazada) as rechazo:
            partidas.juntar(control, presupuesto, conceptos, "Fierro")
        assert str(rechazo.value) == (
            f"Se juntan conceptos de un solo agrupador, no de {agrupadores}."
        )
    assert _vistas(presupuesto) == []

    # Control: los tres de «LOSA N1», sí.
    partidas.juntar(control, presupuesto, fierro_n1, "Fierro")
    assert _vistas(presupuesto) == [
        f"LOSA N1 › Fierro · {EDIFICIO[1]}",
        f"LOSA N1 › Fierro · {EDIFICIO[2]}",
    ]


def test_juntar_sin_nombre_corto_se_rechaza_y_con_el_se_junta(control):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    contraligas = _renglones(presupuesto, *_contraligas(1))

    for en_blanco in ("", "  \n "):
        with pytest.raises(partidas.EleccionRechazada) as rechazo:
            partidas.juntar(control, presupuesto, contraligas, en_blanco)
        assert str(rechazo.value) == (
            "Falta el nombre corto de la partida: Opus no le da nombre a una de varios conceptos."
        )
    assert _vistas(presupuesto) == []

    # Control: con él, sí, como se guarda un nombre corto (su primera línea, sin espacios de más).
    partidas.juntar(control, presupuesto, contraligas, "  Contraligas \n perimetrales")
    assert _vistas(presupuesto) == [
        f"{CONTRALIGAS_DE} · {EDIFICIO[1]}",
        f"{CONTRALIGAS_DE} · {EDIFICIO[2]}",
    ]


def test_en_un_prototipo_una_etiqueta_que_no_es_nivel_se_rechaza(control):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    contraligas = _renglones(presupuesto, *_contraligas(1))

    with pytest.raises(partidas.EleccionRechazada) as rechazo:
        partidas.juntar(control, presupuesto, contraligas, "Contraligas", etiqueta="Azotea")

    assert str(rechazo.value) == (
        "«Azotea» no es un nivel del edificio (PB, N1…N9, o ninguno: todo el edificio)."
    )
    assert _vistas(presupuesto) == []
    # Control: un nivel sí; sus réplicas lo llevan.
    partidas.juntar(control, presupuesto, contraligas, "Contraligas", etiqueta="N2")
    assert [p.etiqueta for p in vigente.partidas(presupuesto)] == ["N2", "N2"]


def test_juntar_un_concepto_que_esta_en_otra_partida_se_rechaza_nombrandola_y_otros_se_juntan(
    control,
):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    # La «LOSA N2» es partida, y el fierro de «LOSA N1» está junto.
    partidas.elegir(control, presupuesto, _renglones(presupuesto, losa(1, 2)))
    partidas.juntar(control, presupuesto, _renglones(presupuesto, *_fierro(1, 1)), "Fierro")
    antes = _vistas(presupuesto)

    for conceptos, motivo in (
        (
            _fierro(1, 2)[:2],
            "«LOSA N2 › Malla electrosoldada en losa» está dentro de la partida «LOSA N2»;"
            " «LOSA N2 › Anclaje de losa» está dentro de la partida «LOSA N2».",
        ),
        (
            [concepto_de_la_losa(1, 1, cual) for cual in (MALLA_DE_LOSA, CIMBRA_DE_LOSA)],
            "«LOSA N1 › Malla electrosoldada en losa» está en la partida «LOSA N1 › Fierro».",
        ),
    ):
        with pytest.raises(partidas.EleccionRechazada) as rechazo:
            partidas.juntar(control, presupuesto, _renglones(presupuesto, *conceptos), "Otra")
        assert str(rechazo.value) == motivo
    assert _vistas(presupuesto) == antes

    # Control: las contraligas, que no están en ninguna, sí.
    partidas.juntar(control, presupuesto, _renglones(presupuesto, *_contraligas(1)), "Contraligas")
    assert f"{CONTRALIGAS_DE} · {EDIFICIO[2]}" in _vistas(presupuesto)


# Sustituir: juntar conceptos que ya son partidas las quita con sus réplicas, mientras ni ellas
# ni sus réplicas tengan nada cargado.

LOSA_PLANA_DE = "CIMENTACION EDIFICIO › Losa plana de cimentación"


def _elegidas_por_separado(control):
    """Tres edificios con las cuatro contraligas y la losa plana del Edificio 1 elegidas como
    partidas de concepto, replicadas en los otros dos."""
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=3)
    partidas.elegir(
        control,
        presupuesto,
        _renglones(presupuesto, *_contraligas(1), concepto_de_la_cimentacion(1, LOSA_PLANA)),
    )
    return presupuesto


def test_juntar_contraligas_que_ya_son_partidas_las_sustituye_con_sus_replicas(control):
    presupuesto = _elegidas_por_separado(control)

    eleccion = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_contraligas(1)), "Contraligas"
    )

    modelo = eleccion.creadas[0]
    assert [(str(p), p.modelo) for p in eleccion.creadas] == [
        (f"{CONTRALIGAS_DE} · {EDIFICIO[1]}", None),
        (f"{CONTRALIGAS_DE} · {EDIFICIO[2]}", modelo),
        (f"{CONTRALIGAS_DE} · {EDIFICIO[3]}", modelo),
    ]
    assert eleccion.sin_casar == []
    # Ya no queda ninguna contraliga como partida propia, en ningún edificio; la losa plana, que
    # no se juntó, sigue.
    assert _vistas(presupuesto) == [
        nombre
        for n in (1, 2, 3)
        for nombre in (f"{CONTRALIGAS_DE} · {EDIFICIO[n]}", f"{LOSA_PLANA_DE} · {EDIFICIO[n]}")
    ]
    # Cada réplica, con las cuatro contraligas de su edificio.
    assert _conceptos_de_cada_una(presupuesto) == {
        **{f"{CONTRALIGAS_DE} · {EDIFICIO[n]}": _contraligas(n) for n in (1, 2, 3)},
        **{
            f"{LOSA_PLANA_DE} · {EDIFICIO[n]}": [concepto_de_la_cimentacion(n, LOSA_PLANA)]
            for n in (1, 2, 3)
        },
    }


@pytest.fixture
def cargadas():
    """Dobles del avance y de las requisiciones: los pk de las partidas con algo cargado."""
    with usos_dobles("partidas", "avance", "requisiciones") as cargadas:
        yield cargadas


def _partida_de(presupuesto, edificio, cual):
    return renglon_de_opus(presupuesto, concepto_de_la_cimentacion(edificio, cual)).partida


def test_juntar_contraligas_con_algo_cargado_se_rechaza_diciendo_que_tienen_y_sin_nada_se_juntan(
    control, cargadas
):
    presupuesto = _elegidas_por_separado(control)
    # Avance en la réplica de la CT-2 del Edificio 3; requisiciones en la CT-3 de la rama modelo.
    cargadas["avance"].add(_partida_de(presupuesto, 3, CT2_25X35).pk)
    cargadas["requisiciones"].add(_partida_de(presupuesto, 1, CT3_25X40).pk)
    antes = _vistas(presupuesto)

    with pytest.raises(partidas.EleccionRechazada) as rechazo:
        partidas.juntar(
            control, presupuesto, _renglones(presupuesto, *_contraligas(1)), "Contraligas"
        )

    ct2, ct3 = (
        f"CIMENTACION EDIFICIO › Contraliga perimetral {cual}"
        for cual in ("CT-2, 25x35", "CT-3, 25x40")
    )
    assert str(rechazo.value) == (
        f"«{ct2}» ya es partida de control y no se puede sustituir: «{ct2} · {EDIFICIO[3]}»"
        f" tiene avance; «{ct3}» ya es partida de control y no se puede sustituir:"
        f" «{ct3} · {EDIFICIO[1]}» tiene requisiciones."
    )
    assert _vistas(presupuesto) == antes

    # Control: el mismo caso, sin nada cargado, sí se junta.
    for pks in cargadas.values():
        pks.clear()
    partidas.juntar(control, presupuesto, _renglones(presupuesto, *_contraligas(1)), "Contraligas")
    assert _vistas(presupuesto) == [
        nombre
        for n in (1, 2, 3)
        for nombre in (f"{CONTRALIGAS_DE} · {EDIFICIO[n]}", f"{LOSA_PLANA_DE} · {EDIFICIO[n]}")
    ]


# Sin anidar: elegir no toma lo que ya está en una partida de varios conceptos.


def test_elegir_rechaza_un_concepto_suyo_y_su_agrupador_nombrandola_y_elige_un_hermano(control):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    partidas.juntar(control, presupuesto, _renglones(presupuesto, *_contraligas(1)), "Contraligas")

    for opus_id, motivo in (
        (
            concepto_de_la_cimentacion(1, CT2_25X35),
            "«CIMENTACION EDIFICIO › Contraliga perimetral CT-2, 25x35» está en la partida"
            f" «{CONTRALIGAS_DE}».",
        ),
        (
            cimentacion(1),
            f"«CIMENTACION EDIFICIO» contiene la partida «{CONTRALIGAS_DE}».",
        ),
    ):
        with pytest.raises(partidas.EleccionRechazada) as rechazo:
            partidas.elegir(control, presupuesto, _renglones(presupuesto, opus_id))
        assert str(rechazo.value) == motivo

    # Control: la losa plana, que va entre las contraligas, sí.
    partidas.elegir(
        control, presupuesto, _renglones(presupuesto, concepto_de_la_cimentacion(1, LOSA_PLANA))
    )
    assert _vistas(presupuesto) == [
        f"{CONTRALIGAS_DE} · {EDIFICIO[1]}",
        f"CIMENTACION EDIFICIO › Losa plana de cimentación · {EDIFICIO[1]}",
        f"{CONTRALIGAS_DE} · {EDIFICIO[2]}",
        f"CIMENTACION EDIFICIO › Losa plana de cimentación · {EDIFICIO[2]}",
    ]


def test_elegir_de_una_vez_se_salta_sus_conceptos_y_elige_los_demas_sin_partida(control):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    contraligas = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_contraligas(1)), "Contraligas"
    ).creadas

    eleccion = partidas.elegir_los_conceptos_sin_partida(control, presupuesto)

    # La excavación, la losa plana y los cuatro conceptos de cada losa, en los dos edificios.
    assert sorted(p.renglon.opus_id for p in eleccion.creadas) == sorted(
        concepto
        for edificio in (1, 2)
        for concepto in (
            concepto_de_la_cimentacion(edificio, EXCAVACION),
            concepto_de_la_cimentacion(edificio, LOSA_PLANA),
            *(
                concepto_de_la_losa(edificio, nivel, cual)
                for nivel in (1, 2)
                for cual in (MALLA_DE_LOSA, CIMBRA_DE_LOSA, ANCLAJE, TRABES)
            ),
        )
    )
    assert eleccion.sin_casar == []
    assert partidas.conceptos_sin_partida(presupuesto) == []
    # Las contraligas siguen juntas, con las cuatro.
    importes = vigente.importes(presupuesto).partidas
    assert [importes[p.pk] for p in contraligas] == [D("176759"), D("176759")]


# Cambiar sus conceptos: en la rama modelo, mientras ni ella ni sus réplicas tengan nada cargado.

TRES_CONTRALIGAS = (CT0_25X40, CT0_25X35, CT2_25X35)


def _sin_partida(presupuesto) -> set[int]:
    return {c.nodo.opus_id for c in partidas.conceptos_sin_partida(presupuesto)}


def _tres_contraligas_en_cuatro_edificios(control):
    """Cuatro edificios con la CT-0 de 25x40, la CT-0 de 25x35 y la CT-2 del Edificio 1 juntas:
    el Edificio 3 no trae la CT-2 y el Edificio 4 solo trae la CT-2, así que su réplica lleva
    solo esa. Devuelve (el presupuesto, la partida de la rama modelo)."""
    presupuesto = prototipo_de_cimentacion_y_losas(
        crear_obra(),
        edificios=4,
        sin_conceptos=[
            concepto_de_la_cimentacion(3, CT2_25X35),
            *_contraligas(4, (CT0_25X40, CT0_25X35, CT3_25X40)),
        ],
    )
    eleccion = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_contraligas(1, TRES_CONTRALIGAS)), "CT"
    )
    assert _conceptos_de_cada_una(presupuesto)[f"CIMENTACION EDIFICIO › CT · {EDIFICIO[4]}"] == (
        _contraligas(4, (CT2_25X35,))
    )
    return presupuesto, eleccion.creadas[0]


def test_cambiar_sus_conceptos_en_la_rama_modelo_los_lleva_a_sus_replicas_y_quita_la_que_no_casa(
    control,
):
    presupuesto, modelo = _tres_contraligas_en_cuatro_edificios(control)
    replicas = [p.pk for p in vigente.partidas(presupuesto)][1:3]

    # Sin la CT-2 y con la CT-3.
    cambio = partidas.cambiar_conceptos(
        control,
        modelo,
        _renglones(presupuesto, *_contraligas(1, (CT0_25X40, CT0_25X35, CT3_25X40))),
    )

    nombre = "CIMENTACION EDIFICIO › CT"
    # La misma partida y las mismas réplicas, con las contraligas que casan en su edificio; la del
    # Edificio 4, que solo tenía la CT-2, se quita y no casa.
    assert [p.pk for p in vigente.partidas(presupuesto)] == [modelo.pk, *replicas]
    assert _conceptos_de_cada_una(presupuesto) == {
        f"{nombre} · {EDIFICIO[n]}": _contraligas(n, (CT0_25X40, CT0_25X35, CT3_25X40))
        for n in (1, 2, 3)
    }
    assert [(lote.nombre, str(p)) for lote, p in cambio.sin_casar] == [
        (EDIFICIO[4], f"{nombre} · {EDIFICIO[1]}")
    ]
    assert [str(p) for p in cambio.cambiadas] == [f"{nombre} · {EDIFICIO[n]}" for n in (1, 2, 3)]
    # $157,133 + $4,976 + $11,818, en los tres.
    assert list(vigente.importes(presupuesto).partidas.values()) == [D("173927")] * 3
    # La CT-2 vuelve a quedar sin partida en cada edificio que la trae; la CT-3, ya no.
    sin_partida = _sin_partida(presupuesto)
    assert {concepto_de_la_cimentacion(n, CT2_25X35) for n in (1, 2, 4)} <= sin_partida
    assert not {concepto_de_la_cimentacion(n, CT3_25X40) for n in (1, 2, 3)} & sin_partida


def test_cambiar_sus_conceptos_avisa_el_lote_donde_no_casa_ninguno_y_le_replica_donde_ahora_casa(
    control,
):
    presupuesto, modelo = _tres_contraligas_en_cuatro_edificios(control)
    nombre = "CIMENTACION EDIFICIO › CT"
    no_casa_en_el_4 = [(EDIFICIO[4], f"{nombre} · {EDIFICIO[1]}")]

    def cambiar(*cuales):
        return partidas.cambiar_conceptos(
            control, modelo, _renglones(presupuesto, *_contraligas(1, cuales))
        )

    def sin_casar(cambio):
        return [(lote.nombre, str(p)) for lote, p in cambio.sin_casar]

    # Sin la CT-2, la única que trae el Edificio 4: pierde su réplica.
    assert sin_casar(cambiar(CT0_25X40, CT0_25X35, CT3_25X40)) == no_casa_en_el_4

    # Tampoco casan estas, y ya no tiene réplica que quitar: se avisa igual. Las réplicas de los
    # Edificios 2 y 3 sí cambian.
    assert sin_casar(cambiar(CT0_25X40, CT3_25X40)) == no_casa_en_el_4
    assert _conceptos_de_cada_una(presupuesto) == {
        f"{nombre} · {EDIFICIO[n]}": _contraligas(n, (CT0_25X40, CT3_25X40)) for n in (1, 2, 3)
    }

    # Con la CT-2 de vuelta, el Edificio 4 recupera su réplica, con ella sola; el 3 no la trae.
    partidas.etiquetar(control, presupuesto, {modelo.pk: "PB"})
    vuelve = cambiar(*TRES_CONTRALIGAS)
    assert vuelve.sin_casar == []
    assert vuelve.ya_ocupados == []
    assert _conceptos_de_cada_una(presupuesto) == {
        f"{nombre} · {EDIFICIO[1]}": _contraligas(1, TRES_CONTRALIGAS),
        f"{nombre} · {EDIFICIO[2]}": _contraligas(2, TRES_CONTRALIGAS),
        f"{nombre} · {EDIFICIO[3]}": _contraligas(3, (CT0_25X40, CT0_25X35)),
        f"{nombre} · {EDIFICIO[4]}": _contraligas(4, (CT2_25X35,)),
    }
    # La nueva cuenta entre las cambiadas y lleva lo de cualquier réplica.
    assert [str(p) for p in vuelve.cambiadas] == [f"{nombre} · {EDIFICIO[n]}" for n in (1, 2, 3, 4)]
    nueva = vuelve.cambiadas[-1]
    assert (nueva.modelo, nueva.nombre_corto, nueva.etiqueta, nueva.creada_por) == (
        modelo,
        "CT",
        "PB",
        control,
    )


DOS_CT0 = (CT0_25X40, CT0_25X35)


def test_en_una_replica_nueva_el_concepto_que_ya_es_partida_queda_fuera_y_no_se_sustituye(control):
    # El Edificio 3 no trae las CT-0: se queda sin réplica, y su CT-3 se elige a mano.
    presupuesto = prototipo_de_cimentacion_y_losas(
        crear_obra(), edificios=3, sin_conceptos=_contraligas(3, DOS_CT0)
    )
    modelo, _ = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_contraligas(1, DOS_CT0)), "CT"
    ).creadas
    (a_mano,) = partidas.elegir(
        control, presupuesto, _renglones(presupuesto, *_contraligas(3, (CT3_25X40,)))
    ).creadas

    cambio = partidas.cambiar_conceptos(
        control,
        modelo,
        _renglones(presupuesto, *_contraligas(1, (CT0_25X40, CT2_25X35, CT3_25X40))),
    )

    nombre = "CIMENTACION EDIFICIO › CT"
    assert cambio.sin_casar == []
    assert [str(a) for a in cambio.ya_ocupados] == [
        f"«CIMENTACION EDIFICIO › Contraliga perimetral CT-3, 25x40» en «{EDIFICIO[3]}» ya es"
        f" partida de control: la réplica de «{nombre}» queda sin él"
    ]
    conceptos = _conceptos_de_cada_una(presupuesto)
    assert conceptos[f"{nombre} · {EDIFICIO[3]}"] == _contraligas(3, (CT2_25X35,))
    assert conceptos[str(a_mano)] == _contraligas(3, (CT3_25X40,))
    # Control: en el Edificio 2, donde nadie la ocupa, la réplica sí lleva la CT-3.
    assert conceptos[f"{nombre} · {EDIFICIO[2]}"] == _contraligas(
        2, (CT0_25X40, CT2_25X35, CT3_25X40)
    )


def test_cambiar_sus_conceptos_no_replica_la_que_una_version_saco_de_la_rama_modelo(control):
    obra = crear_obra()
    # Los Edificios 3 y 4 no traen las CT-0, y el 4 tampoco la malla ni el anclaje de «LOSA N1».
    faltan = [
        *_contraligas(3, DOS_CT0),
        *_contraligas(4, DOS_CT0),
        concepto_de_la_losa(4, 1, MALLA_DE_LOSA),
        concepto_de_la_losa(4, 1, ANCLAJE),
    ]
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=4, sin_conceptos=faltan)
    sacada, _ = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_contraligas(1, DOS_CT0)), "Contraligas"
    ).creadas
    fierro = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_fierro(1, 1)[:2]), "Fierro"
    ).creadas[0]
    # La versión nueva pasa la cimentación del Edificio 1 (la rama modelo) al 3, y la del 3 al 4:
    # en el 3 es la primera, así que sus contraligas casan por posición con las del 4.
    publicar_sintetico(
        obra,
        con_cimentacion_y_losas(
            4, sin_conceptos=faltan, movidos={cimentacion(3): 4000, cimentacion(1): 3000}
        ),
    )

    cambio = partidas.cambiar_conceptos(
        control, sacada, _renglones(presupuesto, *_contraligas(1, (CT0_25X40, CT3_25X40)))
    )

    # Sigue su réplica del Edificio 2, con los conceptos nuevos, y el 4 se queda sin ella ni aviso.
    assert [str(p) for p in cambio.cambiadas] == [
        f"{CONTRALIGAS_DE} · {EDIFICIO[n]}" for n in (3, 2)
    ]
    assert cambio.sin_casar == []
    conceptos = _conceptos_de_cada_una(presupuesto)
    assert conceptos[f"{CONTRALIGAS_DE} · {EDIFICIO[2]}"] == _contraligas(2, (CT0_25X40, CT3_25X40))
    assert f"{CONTRALIGAS_DE} · {EDIFICIO[4]}" not in conceptos

    # Control: la que sigue en la rama modelo sí recibe su réplica en el Edificio 4.
    partidas.cambiar_conceptos(
        control,
        fierro,
        _renglones(presupuesto, *(concepto_de_la_losa(1, 1, c) for c in (MALLA_DE_LOSA, TRABES))),
    )
    assert _conceptos_de_cada_una(presupuesto)[f"LOSA N1 › Fierro · {EDIFICIO[4]}"] == [
        concepto_de_la_losa(4, 1, TRABES)
    ]


def test_cambiar_sus_conceptos_sin_rama_modelo_no_la_vuelve_a_poner_y_juntar_si(control):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=3)
    # La rama modelo queda en el Edificio 1, sin nada que replique en otro lote; las contraligas
    # se juntan a mano en el 2.
    excavacion = partidas.elegir(
        control, presupuesto, _renglones(presupuesto, concepto_de_la_cimentacion(1, EXCAVACION))
    ).creadas[0]
    partidas.quitar(control, excavacion)
    (a_mano,) = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_contraligas(2)), "Contraligas"
    ).creadas
    # Una versión sin el Edificio 1: ningún lote tiene sus réplicas, y nadie la sucede.
    publicar_sintetico(obra, con_cimentacion_y_losas(3, sin_edificios=(1,)))
    assert vigente.rama_modelo(presupuesto).lote is None

    cambio = partidas.cambiar_conceptos(
        control, a_mano, _renglones(presupuesto, *_contraligas(2, DOS_CT0))
    )

    assert vigente.rama_modelo(presupuesto).lote is None
    assert cambio.cambiadas == [a_mano]
    assert cambio.sin_casar == []
    assert _conceptos_de_cada_una(presupuesto) == {
        f"{CONTRALIGAS_DE} · {EDIFICIO[2]}": _contraligas(2, DOS_CT0)
    }
    # Control: juntar sí deja de rama modelo el lote donde se junta, y sí replica.
    partidas.juntar(control, presupuesto, _renglones(presupuesto, *_fierro(2, 1)), "Fierro")
    assert vigente.rama_modelo(presupuesto).lote.nombre == EDIFICIO[2]
    assert _conceptos_de_cada_una(presupuesto)[f"LOSA N1 › Fierro · {EDIFICIO[3]}"] == _fierro(3, 1)


def test_cambiar_sus_conceptos_con_algo_cargado_se_rechaza_diciendo_que_tiene_y_sin_nada_se_cambian(
    control, cargadas
):
    presupuesto, modelo = _tres_contraligas_en_cuatro_edificios(control)
    replica_3, replica_4 = vigente.partidas(presupuesto)[2:]
    # Avance en la réplica del Edificio 3; avance y requisiciones en la del Edificio 4.
    cargadas["avance"].update({replica_3.pk, replica_4.pk})
    cargadas["requisiciones"].add(replica_4.pk)
    antes = _conceptos_de_cada_una(presupuesto)
    con_la_ct3 = _renglones(presupuesto, *_contraligas(1, (CT0_25X40, CT3_25X40)))

    with pytest.raises(partidas.EleccionRechazada) as rechazo:
        partidas.cambiar_conceptos(control, modelo, con_la_ct3)

    nombre = "CIMENTACION EDIFICIO › CT"
    assert str(rechazo.value) == (
        f"No se pueden cambiar los conceptos de «{nombre} · {EDIFICIO[1]}»:"
        f" «{nombre} · {EDIFICIO[3]}» tiene avance;"
        f" «{nombre} · {EDIFICIO[4]}» tiene avance y requisiciones."
    )
    assert _conceptos_de_cada_una(presupuesto) == antes

    # Control: sin nada cargado, sí se cambian.
    for pks in cargadas.values():
        pks.clear()
    partidas.cambiar_conceptos(control, modelo, con_la_ct3)
    assert _conceptos_de_cada_una(presupuesto)[f"{nombre} · {EDIFICIO[2]}"] == _contraligas(
        2, (CT0_25X40, CT3_25X40)
    )


def test_cambiar_los_conceptos_de_una_replica_o_dejarle_uno_se_rechaza_y_a_mano_en_otro_lote_no(
    control,
):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    # Las contraligas en la rama modelo, con su réplica; el fierro de «LOSA N1», a mano en el
    # Edificio 2; la excavación, partida de concepto.
    modelo, replica = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_contraligas(1)), "Contraligas"
    ).creadas
    (a_mano,) = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_fierro(2, 1)), "Fierro"
    ).creadas
    excavacion = partidas.elegir(
        control, presupuesto, _renglones(presupuesto, concepto_de_la_cimentacion(1, EXCAVACION))
    ).creadas[0]
    antes = _conceptos_de_cada_una(presupuesto)
    ct0_25x40, ct3 = _renglones(presupuesto, *_contraligas(1, (CT0_25X40, CT3_25X40)))
    malla_n1, anclaje_n1 = _renglones(presupuesto, *_fierro(1, 1)[:2])
    # Con uno de su agrupador o con ninguno, el mensaje dice de cuál es la partida.
    de_otro_agrupador = (
        f"Los conceptos de «{CONTRALIGAS_DE} · {EDIFICIO[1]}» son de «CIMENTACION EDIFICIO», no"
        " de «LOSA N1»."
    )

    for partida, conceptos, motivo in (
        (
            replica,
            _renglones(presupuesto, *_contraligas(2, (CT0_25X40, CT3_25X40))),
            f"Los conceptos de «{CONTRALIGAS_DE} · {EDIFICIO[2]}» se cambian en la rama modelo.",
        ),
        (modelo, [ct0_25x40], "Se juntan al menos dos conceptos: uno solo se elige como partida."),
        (modelo, [ct0_25x40, malla_n1], de_otro_agrupador),
        (modelo, [malla_n1, anclaje_n1], de_otro_agrupador),
        (
            excavacion,
            [ct0_25x40, ct3],
            f"«CIMENTACION EDIFICIO › Excavación de cimentación · {EDIFICIO[1]}» no es una partida"
            " de varios conceptos.",
        ),
    ):
        with pytest.raises(partidas.EleccionRechazada) as rechazo:
            partidas.cambiar_conceptos(control, partida, conceptos)
        assert str(rechazo.value) == motivo
    assert _conceptos_de_cada_una(presupuesto) == antes

    # Control: la juntada a mano en el Edificio 2 sí se cambia, y solo ahí; la de la rama modelo,
    # con dos conceptos, también.
    partidas.cambiar_conceptos(control, a_mano, _renglones(presupuesto, *_fierro(2, 1)[:2]))
    partidas.cambiar_conceptos(control, modelo, [ct0_25x40, ct3])
    despues = _conceptos_de_cada_una(presupuesto)
    assert despues[f"LOSA N1 › Fierro · {EDIFICIO[2]}"] == _fierro(2, 1)[:2]
    assert despues[f"{CONTRALIGAS_DE} · {EDIFICIO[2]}"] == _contraligas(2, (CT0_25X40, CT3_25X40))
    assert len(despues) == len(antes)


def test_cambiar_los_conceptos_de_una_retirada_con_su_agrupador_se_rechaza_y_de_una_vigente_no(
    control,
):
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, con_cimentacion_y_losas(2)).presupuesto
    del_1, del_2 = (
        partidas.juntar(
            control, presupuesto, _renglones(presupuesto, *_contraligas(n)), "Contraligas"
        ).creadas[0]
        for n in (1, 2)
    )
    # Una versión sin el Edificio 2: la cimentación de la del Edificio 2 ya no está.
    publicar_sintetico(obra, con_cimentacion_y_losas(1))

    with pytest.raises(partidas.EleccionRechazada) as rechazo:
        partidas.cambiar_conceptos(control, del_2, _renglones(presupuesto, *_contraligas(2)[:2]))

    assert str(rechazo.value) == (
        f"«{CONTRALIGAS_DE}» es una partida retirada: su agrupador no está en la versión vigente."
    )
    assert len(vigente.renglones_ocupados([del_2])) == 4
    # Control: la del Edificio 1, vigente, sí se cambia.
    partidas.cambiar_conceptos(control, del_1, _renglones(presupuesto, *_contraligas(1)[:2]))
    assert len(vigente.renglones_ocupados([del_1])) == 2


# Quitarla y nombrarla.


def test_quitarla_quita_sus_replicas_y_sus_conceptos_quedan_sin_partida_salvo_con_requisiciones(
    control, cargadas
):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=3)
    modelo, replica_2, _ = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_contraligas(1)), "Contraligas"
    ).creadas
    partidas.elegir(
        control, presupuesto, _renglones(presupuesto, concepto_de_la_cimentacion(1, LOSA_PLANA))
    )
    cargadas["requisiciones"].add(replica_2.pk)
    antes = _vistas(presupuesto)

    with pytest.raises(partidas.QuitarRechazado) as rechazo:
        partidas.quitar(control, modelo)

    assert str(rechazo.value) == (
        f"No se puede quitar «{CONTRALIGAS_DE} · {EDIFICIO[1]}»:"
        f" «{CONTRALIGAS_DE} · {EDIFICIO[2]}» tiene requisiciones."
    )
    assert _vistas(presupuesto) == antes
    assert not {c for n in (1, 2, 3) for c in _contraligas(n)} & _sin_partida(presupuesto)

    # Control: sin requisiciones, se quita con sus réplicas, y la losa plana sigue.
    cargadas["requisiciones"].clear()
    quitadas = partidas.quitar(control, modelo)

    assert [str(p) for p in quitadas] == [f"{CONTRALIGAS_DE} · {EDIFICIO[n]}" for n in (1, 2, 3)]
    assert _vistas(presupuesto) == [f"{LOSA_PLANA_DE} · {EDIFICIO[n]}" for n in (1, 2, 3)]
    assert {c for n in (1, 2, 3) for c in _contraligas(n)} <= _sin_partida(presupuesto)


def test_nombrarla_no_la_deja_sin_nombre_corto_y_con_avance_se_lo_cambia(control, cargadas):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    modelo, replica = partidas.juntar(
        control, presupuesto, _renglones(presupuesto, *_contraligas(1)), "Contraligas"
    ).creadas
    losa_plana = partidas.elegir(
        control,
        presupuesto,
        _renglones(presupuesto, concepto_de_la_cimentacion(1, LOSA_PLANA)),
        nombres={renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, LOSA_PLANA)): "Losa"},
    ).creadas[0]
    cargadas["avance"].update({modelo.pk, replica.pk})
    antes = _vistas(presupuesto)

    for en_blanco in ("", "  \n "):
        with pytest.raises(partidas.NombreRechazado) as rechazo:
            partidas.nombrar(control, presupuesto, {modelo: en_blanco})
        assert str(rechazo.value) == (
            f"«{CONTRALIGAS_DE}» no se queda sin nombre corto: Opus no le da nombre a una de varios"
            " conceptos."
        )
    assert _vistas(presupuesto) == antes

    # Control: la de un concepto sí se queda sin él; y la de varios conceptos, con avance, cambia
    # de nombre con su réplica.
    partidas.nombrar(control, presupuesto, {losa_plana: ""})
    partidas.nombrar(control, presupuesto, {modelo: "Contraligas perimetrales"})
    assert _vistas(presupuesto) == [
        nombre
        for n in (1, 2)
        for nombre in (
            f"CIMENTACION EDIFICIO › Contraligas perimetrales · {EDIFICIO[n]}",
            f"{LOSA_PLANA_DE} · {EDIFICIO[n]}",
        )
    ]

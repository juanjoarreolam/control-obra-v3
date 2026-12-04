"""Un concepto también puede ser partida de control (ADR 0018, spec #320): control de obra elige
los tres conceptos de un muro en la rama modelo y la app los replica por su posición."""

from decimal import Decimal as D

import pytest

from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    CIMBRA,
    CONCRETO,
    MALLA,
    con_muros_de_conceptos,
    concepto_del_muro,
    muro,
    prototipo_de_muros,
    publicar_sintetico,
    renglon_de_opus,
    usos_dobles,
)

pytestmark = pytest.mark.django_db

EDIFICIO = {n: f"Entrega de Edificio {n}" for n in (1, 2, 3)}


@pytest.fixture
def control():
    return crear_usuario("control")


def _renglones(presupuesto, *opus_ids):
    return [renglon_de_opus(presupuesto, opus_id) for opus_id in opus_ids]


def _conceptos(edificio, nivel=1, cuales=(CIMBRA, MALLA, CONCRETO)):
    return [concepto_del_muro(edificio, nivel, cual) for cual in cuales]


def _vistas(presupuesto):
    """(lote, opus_id, nombre) de cada partida vigente, en el orden del árbol."""
    return [
        (p.lote.nombre if p.lote else None, p.renglon.opus_id, p.nombre)
        for p in vigente.partidas(presupuesto)
    ]


def _partida(opus_id):
    return PartidaDeControl.objects.get(renglon__opus_id=opus_id)


def test_elegir_los_tres_conceptos_de_un_muro_los_replica_en_cada_lote_y_lo_que_no_casa_no(
    control,
):
    # El «MURO N1» del Edificio 3 no tiene malla: su réplica no casa ahí, y su concreto sí casa
    # en el concreto (no en el renglón que ocupa el lugar de la malla).
    presupuesto = prototipo_de_muros(crear_obra(), sin_malla_en=(3,))

    eleccion = partidas.elegir(control, presupuesto, _renglones(presupuesto, *_conceptos(1)))

    cimbra, malla, concreto = (
        f"MURO N1 › {t}"
        for t in ("Cimbra de muro", "Malla electrosoldada en muro", "Concreto en muro")
    )
    assert _vistas(presupuesto) == [
        (EDIFICIO[1], concepto_del_muro(1, 1, CIMBRA), cimbra),
        (EDIFICIO[1], concepto_del_muro(1, 1, MALLA), malla),
        (EDIFICIO[1], concepto_del_muro(1, 1, CONCRETO), concreto),
        (EDIFICIO[2], concepto_del_muro(2, 1, CIMBRA), cimbra),
        (EDIFICIO[2], concepto_del_muro(2, 1, MALLA), malla),
        (EDIFICIO[2], concepto_del_muro(2, 1, CONCRETO), concreto),
        (EDIFICIO[3], concepto_del_muro(3, 1, CIMBRA), cimbra),
        (EDIFICIO[3], concepto_del_muro(3, 1, CONCRETO), concreto),
    ]
    assert [(lote.nombre, str(p)) for lote, p in eleccion.sin_casar] == [
        (EDIFICIO[3], f"{malla} · {EDIFICIO[1]}")
    ]
    # Las réplicas son de la partida de su misma posición en la rama modelo.
    assert _partida(concepto_del_muro(3, 1, CONCRETO)).modelo == _partida(
        concepto_del_muro(1, 1, CONCRETO)
    )


@pytest.fixture
def requisiciones():
    """Doble de las requisiciones de compras: los pk de las partidas con algo requisitado."""
    with usos_dobles("partidas", "requisiciones") as cargadas:
        yield cargadas["requisiciones"]


def test_un_concepto_dentro_de_una_partida_no_se_elige_y_el_mismo_del_otro_muro_si(control):
    presupuesto = prototipo_de_muros(crear_obra())
    partidas.elegir(control, presupuesto, _renglones(presupuesto, muro(1, 2)))

    with pytest.raises(
        partidas.EleccionRechazada,
        match="«MURO N2 › Cimbra de muro» está dentro de la partida «MURO N2»",
    ):
        partidas.elegir(control, presupuesto, _renglones(presupuesto, *_conceptos(1, 2, [CIMBRA])))

    # Control: el mismo concepto del otro muro sí se elige.
    partidas.elegir(control, presupuesto, _renglones(presupuesto, *_conceptos(1, 1, [CIMBRA])))
    assert [opus_id for _, opus_id, _ in _vistas(presupuesto)][:2] == [
        concepto_del_muro(1, 1, CIMBRA),
        muro(1, 2),
    ]


def test_un_agrupador_que_contiene_un_concepto_elegido_no_se_elige_y_un_concepto_hermano_si(
    control,
):
    presupuesto = prototipo_de_muros(crear_obra())
    partidas.elegir(control, presupuesto, _renglones(presupuesto, *_conceptos(1, 1, [MALLA])))

    with pytest.raises(
        partidas.EleccionRechazada,
        match="«MURO N1» contiene la partida «MURO N1 › Malla electrosoldada en muro»",
    ):
        partidas.elegir(control, presupuesto, _renglones(presupuesto, muro(1, 1)))
    with pytest.raises(
        partidas.EleccionRechazada,
        match="«MURO N1 › Malla electrosoldada en muro» ya es partida de control",
    ):
        partidas.elegir(control, presupuesto, _renglones(presupuesto, *_conceptos(1, 1, [MALLA])))

    partidas.elegir(control, presupuesto, _renglones(presupuesto, *_conceptos(1, 1, [CIMBRA])))

    assert [(lote, opus_id) for lote, opus_id, _ in _vistas(presupuesto)] == [
        (EDIFICIO[n], concepto_del_muro(n, 1, cual)) for n in (1, 2, 3) for cual in (CIMBRA, MALLA)
    ]


def test_al_elegir_un_agrupador_con_un_concepto_de_la_misma_eleccion_nombra_su_texto_de_opus(
    control,
):
    presupuesto = prototipo_de_muros(crear_obra())
    colado = _renglones(presupuesto, *_conceptos(1, 1, [CIMBRA, CONCRETO]))
    partidas.juntar(control, presupuesto, colado, "Colado")

    # La malla, elegida antes en la misma elección, todavía no tiene partida.
    with pytest.raises(partidas.EleccionRechazada) as rechazo:
        partidas.elegir(
            control, presupuesto, _renglones(presupuesto, *_conceptos(1, 1, [MALLA]), muro(1, 1))
        )

    assert str(rechazo.value) == (
        "«MURO N1» contiene las partidas «MURO N1 › Colado» y «MURO N1 › Malla electrosoldada en"
        " muro»."
    )
    # Control: nada se eligió; la malla sola sí se elige.
    assert PartidaDeControl.objects.filter(renglon__isnull=False).count() == 0
    partidas.elegir(control, presupuesto, _renglones(presupuesto, *_conceptos(1, 1, [MALLA])))
    assert _partida(concepto_del_muro(1, 1, MALLA)).nombre == (
        "MURO N1 › Malla electrosoldada en muro"
    )


def test_un_concepto_elegido_se_quita_con_sus_replicas_mientras_no_tenga_requisiciones(
    control, requisiciones
):
    presupuesto = prototipo_de_muros(crear_obra())
    partidas.elegir(control, presupuesto, _renglones(presupuesto, *_conceptos(1)))
    malla = _partida(concepto_del_muro(1, 1, MALLA))
    requisiciones.add(_partida(concepto_del_muro(2, 1, MALLA)).pk)

    with pytest.raises(
        partidas.QuitarRechazado,
        match=f"«MURO N1 › Malla electrosoldada en muro · {EDIFICIO[2]}» tiene requisiciones",
    ):
        partidas.quitar(control, malla)
    assert len(vigente.partidas(presupuesto)) == 9

    requisiciones.clear()
    partidas.quitar(control, malla)

    assert [(lote, opus_id) for lote, opus_id, _ in _vistas(presupuesto)] == [
        (EDIFICIO[n], concepto_del_muro(n, 1, cual))
        for n in (1, 2, 3)
        for cual in (CIMBRA, CONCRETO)
    ]
    # La malla vuelve a ser un concepto sin partida en cada lote; la cimbra, no.
    sueltos = {(c.lote.nombre, c.nodo.opus_id) for c in partidas.conceptos_sin_partida(presupuesto)}
    assert {(EDIFICIO[n], concepto_del_muro(n, 1, MALLA)) for n in (1, 2, 3)} <= sueltos
    assert (EDIFICIO[1], concepto_del_muro(1, 1, CIMBRA)) not in sueltos


@pytest.fixture
def avance():
    """Doble del avance: los pk de las partidas con avance capturado."""
    with usos_dobles("partidas", "avance") as cargadas:
        yield cargadas["avance"]


def test_un_concepto_con_avance_en_una_replica_no_se_quita_y_uno_sin_avance_si(control, avance):
    presupuesto = prototipo_de_muros(crear_obra())
    partidas.elegir(control, presupuesto, _renglones(presupuesto, *_conceptos(1)))
    avance.add(_partida(concepto_del_muro(3, 1, CONCRETO)).pk)

    with pytest.raises(
        partidas.QuitarRechazado,
        match=f"«MURO N1 › Concreto en muro · {EDIFICIO[3]}» tiene avance",
    ):
        partidas.quitar(control, _partida(concepto_del_muro(1, 1, CONCRETO)))
    assert len(vigente.partidas(presupuesto)) == 9

    # Control: la cimbra, sin avance en ningún lote, se quita con sus réplicas.
    partidas.quitar(control, _partida(concepto_del_muro(1, 1, CIMBRA)))
    assert [(lote, opus_id) for lote, opus_id, _ in _vistas(presupuesto)] == [
        (EDIFICIO[n], concepto_del_muro(n, 1, cual))
        for n in (1, 2, 3)
        for cual in (MALLA, CONCRETO)
    ]


def test_un_concepto_elegido_a_mano_en_otro_lote_queda_solo_ahi(control):
    presupuesto = prototipo_de_muros(crear_obra())
    partidas.elegir(control, presupuesto, _renglones(presupuesto, *_conceptos(1, 1, [MALLA])))

    eleccion = partidas.elegir(
        control, presupuesto, _renglones(presupuesto, concepto_del_muro(2, 2, CIMBRA))
    )

    assert [p.renglon.opus_id for p in eleccion.creadas] == [concepto_del_muro(2, 2, CIMBRA)]
    assert eleccion.sin_casar == []
    # Ni la rama modelo ni el Edificio 3 tienen partida en su posición; la malla, en todos.
    assert [(lote, opus_id) for lote, opus_id, _ in _vistas(presupuesto)] == [
        (EDIFICIO[1], concepto_del_muro(1, 1, MALLA)),
        (EDIFICIO[2], concepto_del_muro(2, 1, MALLA)),
        (EDIFICIO[2], concepto_del_muro(2, 2, CIMBRA)),
        (EDIFICIO[3], concepto_del_muro(3, 1, MALLA)),
    ]


def _etiquetas(presupuesto):
    return [(p.renglon.opus_id, p.etiqueta) for p in vigente.partidas(presupuesto)]


def test_con_lotes_la_etiqueta_propuesta_de_un_concepto_es_el_nivel_de_su_agrupador(control):
    presupuesto = prototipo_de_muros(crear_obra(), edificios=2)

    partidas.elegir(
        control,
        presupuesto,
        _renglones(presupuesto, concepto_del_muro(1, 1, CIMBRA), concepto_del_muro(1, 2, MALLA)),
    )

    assert _etiquetas(presupuesto) == [
        (concepto_del_muro(1, 1, CIMBRA), "N1"),
        (concepto_del_muro(1, 2, MALLA), "N2"),
        (concepto_del_muro(2, 1, CIMBRA), "N1"),
        (concepto_del_muro(2, 2, MALLA), "N2"),
    ]


def test_sin_lotes_la_etiqueta_propuesta_de_un_concepto_es_el_lugar_de_su_agrupador(control):
    presupuesto = publicar_sintetico(crear_obra(), con_muros_de_conceptos(2)).presupuesto

    partidas.elegir(
        control,
        presupuesto,
        _renglones(presupuesto, concepto_del_muro(1, 1, CIMBRA), concepto_del_muro(2, 2, MALLA)),
    )

    assert _etiquetas(presupuesto) == [
        (concepto_del_muro(1, 1, CIMBRA), EDIFICIO[1]),
        (concepto_del_muro(2, 2, MALLA), EDIFICIO[2]),
    ]


def test_control_de_obra_corrige_la_etiqueta_de_un_concepto_en_la_rama_modelo(control):
    presupuesto = prototipo_de_muros(crear_obra(), edificios=2)
    partidas.elegir(control, presupuesto, _renglones(presupuesto, *_conceptos(1, 1, [CIMBRA])))
    replica = _partida(concepto_del_muro(2, 1, CIMBRA))

    with pytest.raises(
        partidas.EtiquetaRechazada,
        match="«MURO N1 › Cimbra de muro · Entrega de Edificio 2» se cambia en la rama modelo",
    ):
        partidas.etiquetar(control, presupuesto, {replica: "N3"})
    partidas.etiquetar(control, presupuesto, {_partida(concepto_del_muro(1, 1, CIMBRA)): "N3"})

    assert _etiquetas(presupuesto) == [
        (concepto_del_muro(1, 1, CIMBRA), "N3"),
        (concepto_del_muro(2, 1, CIMBRA), "N3"),
    ]


def test_el_importe_de_cada_concepto_que_es_partida_es_el_suyo_y_el_no_elegido_no_esta_cubierto(
    control,
):
    presupuesto = prototipo_de_muros(crear_obra())
    partidas.elegir(
        control, presupuesto, _renglones(presupuesto, *_conceptos(1, 1, [CIMBRA, MALLA]))
    )

    importes = vigente.importes(presupuesto)

    assert [importes.partidas[p.pk] for p in vigente.partidas(presupuesto)] == [
        D("97000"),
        D("133000"),
    ] * 3
    # Sin partida: el concreto de N1 y todo N2, en los tres edificios.
    assert importes.no_cubierto == 3 * (D("215000") + D("48500") + D("66500") + D("107500"))

    partidas.elegir(control, presupuesto, _renglones(presupuesto, *_conceptos(1, 1, [CONCRETO])))

    importes = vigente.importes(presupuesto)
    del_edificio_1 = [
        importes.partidas[p.pk]
        for p in vigente.partidas(presupuesto)
        if p.lote.nombre == EDIFICIO[1]
    ]
    assert del_edificio_1 == [D("97000"), D("133000"), D("215000")]
    assert sum(del_edificio_1) == D("445000")  # el del «MURO N1»
    assert importes.no_cubierto == 3 * (D("48500") + D("66500") + D("107500"))


def _explosion(partida):
    return [
        (i.insumo.clave, i.cantidad, i.importe)
        for i in vigente.explosion_por_partida([partida])[partida]
    ]


def test_la_explosion_de_un_concepto_que_es_partida_es_solo_la_suya(control):
    presupuesto = prototipo_de_muros(crear_obra(), edificios=2)
    partidas.elegir(control, presupuesto, _renglones(presupuesto, *_conceptos(1)))

    # La malla no trae concreto ni cimbrero, aunque cuelguen del mismo muro.
    assert _explosion(_partida(concepto_del_muro(2, 1, MALLA))) == [
        ("MAT-MALLA", D("100"), D("133000"))
    ]
    assert _explosion(_partida(concepto_del_muro(2, 1, CONCRETO))) == [
        ("MAT-CONC", D("100"), D("215000"))
    ]
    assert _explosion(_partida(concepto_del_muro(1, 1, CIMBRA))) == [
        ("MO-CIMB", D("100"), D("97000"))
    ]


def test_un_concepto_que_es_partida_dentro_de_otra_queda_anidado_y_no_cuenta_dos_veces(control):
    # Como si una versión dejara la malla (partida) dentro de «MURO N1» (partida): se arma directo.
    presupuesto = prototipo_de_muros(crear_obra(), edificios=1)
    partidas.elegir(control, presupuesto, _renglones(presupuesto, muro(1, 1)))
    muro_n1 = _partida(muro(1, 1))
    malla = PartidaDeControl.objects.create(
        renglon=renglon_de_opus(presupuesto, concepto_del_muro(1, 1, MALLA)),
        presupuesto=presupuesto,
        lote=muro_n1.lote,
        creada_por=control,
    )

    anidadas = partidas.pendientes(presupuesto).anidadas
    assert [(str(a.partida), str(a.contenedora)) for a in anidadas] == [
        (f"MURO N1 › Malla electrosoldada en muro · {EDIFICIO[1]}", f"MURO N1 · {EDIFICIO[1]}")
    ]
    assert _explosion(muro_n1) == [
        ("MAT-CONC", D("100"), D("215000")),
        ("MO-CIMB", D("100"), D("97000")),
    ]
    assert _explosion(malla) == [("MAT-MALLA", D("100"), D("133000"))]


def _opciones(rama):
    return [
        (
            o.nodo.opus_id,
            o.profundidad,
            o.es_concepto,
            o.partida is not None,
            o.motivo,
            o.propuesta,
        )
        for o in rama.opciones
    ]


def test_la_rama_trae_cada_concepto_debajo_de_su_agrupador_con_su_motivo_y_su_propuesta(control):
    presupuesto = prototipo_de_muros(crear_obra(), edificios=2)
    partidas.elegir(control, presupuesto, _renglones(presupuesto, *_conceptos(1, 1, [MALLA])))
    contiene = "contiene la partida «MURO N1 › Malla electrosoldada en muro»"

    rama = partidas.rama(presupuesto)

    assert rama.es_modelo
    assert _opciones(rama) == [
        (1000, 0, False, False, f"«{EDIFICIO[1]}» {contiene}", ""),
        (muro(1, 1), 1, False, False, f"«MURO N1» {contiene}", ""),
        (concepto_del_muro(1, 1, CIMBRA), 2, True, False, None, "N1"),
        (concepto_del_muro(1, 1, MALLA), 2, True, True, None, ""),
        (concepto_del_muro(1, 1, CONCRETO), 2, True, False, None, "N1"),
        (muro(1, 2), 1, False, False, None, "N2"),
        (concepto_del_muro(1, 2, CIMBRA), 2, True, False, None, "N2"),
        (concepto_del_muro(1, 2, MALLA), 2, True, False, None, "N2"),
        (concepto_del_muro(1, 2, CONCRETO), 2, True, False, None, "N2"),
    ]
    # La rama de otro lote trae sus propios conceptos, debajo de sus muros.
    otro = partidas.rama(presupuesto, _partida(concepto_del_muro(2, 1, MALLA)).lote)
    assert [o.nodo.opus_id for o in otro.opciones] == [
        2000,
        *(renglon for nivel in (1, 2) for renglon in (muro(2, nivel), *_conceptos(2, nivel))),
    ]


def test_elegir_los_conceptos_sin_partida_completa_la_rama_modelo_y_los_replica(control):
    # En la rama modelo ya son partida el «MURO N2» y la cimbra del «MURO N1»: faltan su malla y
    # su concreto. El «MURO N1» del Edificio 3 no tiene malla: esa réplica no casa.
    presupuesto = prototipo_de_muros(crear_obra(), sin_malla_en=(3,))
    partidas.elegir(
        control, presupuesto, _renglones(presupuesto, muro(1, 2), concepto_del_muro(1, 1, CIMBRA))
    )

    eleccion = partidas.elegir_los_conceptos_sin_partida(control, presupuesto)

    assert sorted(p.renglon.opus_id for p in eleccion.creadas) == sorted(
        [
            *_conceptos(1, 1, [MALLA, CONCRETO]),
            *_conceptos(2, 1, [MALLA, CONCRETO]),
            concepto_del_muro(3, 1, CONCRETO),
        ]
    )
    assert [(lote.nombre, p.renglon.opus_id) for lote, p in eleccion.sin_casar] == [
        (EDIFICIO[3], concepto_del_muro(1, 1, MALLA))
    ]
    # Cada concepto lleva la etiqueta propuesta: el nivel de su muro.
    assert _etiquetas(presupuesto) == [
        *((c, "N1") for c in _conceptos(1)),
        (muro(1, 2), "N2"),
        *((c, "N1") for c in _conceptos(2)),
        (muro(2, 2), "N2"),
        *((c, "N1") for c in _conceptos(3, 1, [CIMBRA, CONCRETO])),
        (muro(3, 2), "N2"),
    ]


def test_sin_lotes_los_conceptos_sin_partida_son_los_de_todo_el_arbol_y_luego_no_falta_ninguno(
    control,
):
    presupuesto = publicar_sintetico(crear_obra(), con_muros_de_conceptos(2)).presupuesto
    muro_n2 = renglon_de_opus(presupuesto, muro(1, 2))
    partidas.elegir(control, presupuesto, [muro_n2])

    partidas.elegir_los_conceptos_sin_partida(control, presupuesto)

    # Cada concepto, con el lugar de su agrupador como etiqueta.
    assert _etiquetas(presupuesto) == [
        *((c, EDIFICIO[1]) for c in _conceptos(1, 1)),
        (muro(1, 2), EDIFICIO[1]),
        *((c, EDIFICIO[2]) for c in [*_conceptos(2, 1), *_conceptos(2, 2)]),
    ]
    with pytest.raises(partidas.EleccionRechazada, match="Ningún concepto queda sin partida"):
        partidas.elegir_los_conceptos_sin_partida(control, presupuesto)


def test_sin_rama_modelo_los_conceptos_sin_partida_se_eligen_en_el_lote_que_se_ve(control):
    presupuesto = prototipo_de_muros(crear_obra())
    edificio_2 = vigente.lotes(presupuesto)[1]

    partidas.elegir_los_conceptos_sin_partida(control, presupuesto, edificio_2)

    # El Edificio 2 queda de rama modelo: sus conceptos son los modelos y los demás, réplicas.
    presupuesto.refresh_from_db()
    assert presupuesto.rama_modelo == edificio_2
    concreto_n2 = _partida(concepto_del_muro(2, 2, CONCRETO))
    assert concreto_n2.modelo is None
    assert _partida(concepto_del_muro(1, 2, CONCRETO)).modelo == concreto_n2
    # Ya con rama modelo, otro lote no elige de una vez.
    with pytest.raises(partidas.EleccionRechazada, match="solo en la rama modelo"):
        partidas.elegir_los_conceptos_sin_partida(
            control, presupuesto, vigente.lotes(presupuesto)[0]
        )

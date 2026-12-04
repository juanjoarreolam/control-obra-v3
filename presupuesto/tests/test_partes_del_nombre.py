"""El nombre de una partida en sus dos partes (`partes_del_nombre`), que dibujan las listas en
cascada, y `en_cascada`, que dice cuántas filas seguidas abarca cada agrupador. El nombre entero
no cambia: sigue siendo «agrupador › propio» (ADR 0018, 0020)."""

from types import SimpleNamespace

import pytest

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.models import TipoDeRenglon, nombre_de_la_partida, partes_del_nombre
from presupuesto.templatetags.cascada import consulta, en_cascada, ofrecidas
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    LOSA_PLANA,
    concepto_de_la_cimentacion,
    losa,
    prototipo_de_cimentacion_y_losas,
    renglon_de_opus,
)


def _renglon(tipo, descripcion, clave="C-1", opus_id=7):
    return SimpleNamespace(tipo=tipo, descripcion=descripcion, clave=clave, opus_id=opus_id)


CONCEPTO, AGRUPADOR = TipoDeRenglon.CONCEPTO, TipoDeRenglon.AGRUPADOR


@pytest.mark.parametrize(
    ("nombre_corto", "renglon", "agrupador", "partes"),
    [
        # Un concepto: su agrupador y su nombre corto o, sin él, su descripción.
        ("Malla", _renglon(CONCEPTO, "Malla electrosoldada"), "MURO N1", ("MURO N1", "Malla")),
        (
            "",
            _renglon(CONCEPTO, "Malla electrosoldada"),
            "MURO N1",
            ("MURO N1", "Malla electrosoldada"),
        ),
        # Sin agrupador, o sin nada propio: el nombre entero va solo.
        ("", _renglon(CONCEPTO, "Malla electrosoldada"), None, ("", "Malla electrosoldada")),
        ("", _renglon(CONCEPTO, ""), "MURO N1", ("", "MURO N1")),
        ("", _renglon(CONCEPTO, ""), None, ("", "C-1")),
        # Un agrupador: su nombre corto o el de Opus con su clave, sin «›».
        ("Escaleras", _renglon(AGRUPADOR, "ESCALERA PB"), None, ("", "Escaleras")),
        ("", _renglon(AGRUPADOR, "ESCALERA PB", clave="E-1"), None, ("", "E-1 ESCALERA PB")),
    ],
)
def test_las_partes_juntas_dan_el_nombre_de_siempre(nombre_corto, renglon, agrupador, partes):
    assert partes_del_nombre(nombre_corto, renglon, agrupador) == partes
    assert nombre_de_la_partida(nombre_corto, renglon, agrupador) == " › ".join(
        p for p in partes if p
    )


@pytest.mark.django_db
def test_las_partes_de_cada_clase_de_partida_dan_su_nombre():
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=1)
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)

    def de_opus(*ids):
        return [renglon_de_opus(presupuesto, i) for i in ids]

    cimentacion = [concepto_de_la_cimentacion(1, c) for c in CONTRALIGAS]
    (contraligas,) = partidas.juntar(
        control, presupuesto, de_opus(*cimentacion), "Contraligas"
    ).creadas
    (losa_plana,) = partidas.elegir(
        control, presupuesto, de_opus(concepto_de_la_cimentacion(1, LOSA_PLANA))
    ).creadas
    (losa_n2,) = partidas.elegir(control, presupuesto, de_opus(losa(1, 2))).creadas

    assert contraligas.partes_del_nombre == ("CIMENTACION EDIFICIO", "Contraligas")
    agrupador, propio = losa_plana.partes_del_nombre
    assert agrupador == "CIMENTACION EDIFICIO"
    assert propio == losa_plana.renglon.descripcion
    assert losa_n2.partes_del_nombre == ("", losa_n2.nombre)
    for partida in (contraligas, losa_plana, losa_n2):
        assert partida.nombre == " › ".join(p for p in partida.partes_del_nombre if p)


def _con(agrupador, propio):
    return SimpleNamespace(partes_del_nombre=(agrupador, propio))


def test_cada_agrupador_abarca_sus_filas_seguidas_y_se_repite_si_vuelve():
    filas = [
        _con("MURO N1", "Malla"),
        _con("MURO N1", "Cimbra"),
        _con("", "ESCALERAS"),
        _con("", "PRETIL"),
        _con("LOSA N1", "Malla"),
        _con("MURO N1", "Colado"),
    ]

    cascada = en_cascada(filas)

    assert [(c.agrupador, c.propio, c.abarca) for c in cascada] == [
        ("MURO N1", "Malla", 2),
        ("MURO N1", "Cimbra", 0),
        ("", "ESCALERAS", 1),
        ("", "PRETIL", 1),
        ("LOSA N1", "Malla", 1),
        ("MURO N1", "Colado", 1),
    ]
    assert [c.nombre for c in cascada][:3] == ["MURO N1 › Malla", "MURO N1 › Cimbra", "ESCALERAS"]
    assert cascada[0].fila is filas[0]


def test_la_partida_puede_venir_en_un_atributo_de_la_fila():
    filas = [SimpleNamespace(renglon=SimpleNamespace(partida=_con("MURO N1", "Malla")))]

    (fila,) = en_cascada(filas, "renglon.partida")

    assert (fila.agrupador, fila.propio, fila.fila) == ("MURO N1", "Malla", filas[0])


def test_las_filas_ofrecidas_llevan_su_nombre_y_el_agrupador_abarca_las_de_una_posicion():
    """Un selector de partida (`ofrecidas`, ticket #731): la posición con todas sus partidas
    fuera de los lotes da una fila por cada una, con su nombre, y el agrupador abarca las dos; la
    que tiene alguna en un lote, una fila con el nombre de la posición."""
    primera, segunda = _con("MURO N1", "Malla"), _con("MURO N1", "Castillo")
    toda_fuera = SimpleNamespace(se_ofrecen_sin_lote=[primera, segunda])
    con_lotes = SimpleNamespace(se_ofrecen_sin_lote=[], partes_del_nombre=("MURO N1", "Losa"))

    cascada = en_cascada(ofrecidas([toda_fuera, con_lotes]))

    assert [(c.fila.posicion, c.fila.partida) for c in cascada] == [
        (toda_fuera, primera),
        (toda_fuera, segunda),
        (con_lotes, None),
    ]
    assert [(c.agrupador, c.propio, c.abarca) for c in cascada] == [
        ("MURO N1", "Malla", 3),
        ("MURO N1", "Castillo", 0),
        ("MURO N1", "Losa", 0),
    ]


def test_la_consulta_arma_la_liga_del_renglon():
    assert consulta(insumo=3, p=8) == "?insumo=3&p=8"

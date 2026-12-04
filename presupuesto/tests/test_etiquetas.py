"""Etiquetas de ubicación de las partidas de control (#193, ADR 0011): el nivel del edificio o el
área de urbanización, que la app propone, control de obra confirma en la rama modelo y se
replica por posición."""

import pytest
from django.core.exceptions import FieldDoesNotExist

from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    con_nombres,
    edificio_4_en_lugar_del_3,
    publicar_sintetico,
    renglon_de_opus,
)

pytestmark = pytest.mark.django_db

# Edificio 1 = 20 (Muros 21, Cimentación 23), Edificio 2 = 10 (11, 13), Edificio 3 = 30 (31, 33).


@pytest.fixture
def control():
    return crear_usuario("control")


def _etiquetas(presupuesto):
    """(opus_id, etiqueta) de cada partida vigente, en el orden del árbol."""
    return [(p.renglon.opus_id, p.etiqueta) for p in vigente.partidas(presupuesto)]


def test_al_elegir_en_un_prototipo_se_propone_el_nivel_del_nombre_de_opus(control):
    contenido = con_nombres(muros="Muro N1", cimentacion="Escalera PB")
    presupuesto = publicar_sintetico(crear_obra(), contenido, nivel_de_lotificacion=2).presupuesto

    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 23)])

    assert _etiquetas(presupuesto) == [
        (23, "PB"),
        (21, "N1"),
        (13, "PB"),
        (11, "N1"),
        (33, "PB"),
        (31, "N1"),
    ]


@pytest.mark.parametrize(
    ("nombre", "nivel"),
    [
        ("Muro N1", "N1"),
        ("Escalera PB", "PB"),
        ("Instalación hidráulica", ""),
        ("MURO PLANTA BAJA", "PB"),
        ("LOSA N3 (AZOTEA) CON PRETIL", "N3"),
        ("losa N 3", "N3"),
        ("ESLAERA PB", "PB"),
        ("Losa nivel 2", "N2"),
        ("Muro N.2", "N2"),
        ("PBX de la caseta", ""),
        ("Muro N10", ""),
        ("Pintura en fachada", ""),
    ],
)
def test_el_nivel_se_propone_del_nombre_de_opus(nombre, nivel):
    assert partidas.nivel_propuesto(nombre) == nivel


def test_control_de_obra_corrige_la_propuesta_al_elegir_y_se_replica(control):
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    muros, cimentacion = (renglon_de_opus(presupuesto, i) for i in (21, 23))

    partidas.elegir(control, presupuesto, [muros, cimentacion], etiquetas={muros: " N2 "})

    assert _etiquetas(presupuesto) == [
        (23, ""),
        (21, "N2"),
        (13, ""),
        (11, "N2"),
        (33, ""),
        (31, "N2"),
    ]


def test_en_un_prototipo_la_etiqueta_es_un_nivel_del_edificio(control):
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    muros = renglon_de_opus(presupuesto, 21)

    with pytest.raises(partidas.EleccionRechazada, match="«Azotea» no es un nivel del edificio"):
        partidas.elegir(control, presupuesto, [muros], etiquetas={muros.pk: "Azotea"})

    assert vigente.partidas(presupuesto) == []


def test_cambiar_la_etiqueta_en_la_rama_modelo_cambia_la_de_sus_replicas(control):
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 23)])
    muros = vigente.partidas(presupuesto)[1]

    partidas.etiquetar(control, presupuesto, {muros: "N3"})

    assert _etiquetas(presupuesto) == [
        (23, ""),
        (21, "N3"),
        (13, ""),
        (11, "N3"),
        (33, ""),
        (31, "N3"),
    ]


def test_la_etiqueta_de_una_replica_no_se_cambia_lote_por_lote(control):
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 21)])
    replica = vigente.partidas(presupuesto)[1]

    with pytest.raises(partidas.EtiquetaRechazada, match="se cambia en la rama modelo"):
        partidas.etiquetar(control, presupuesto, {replica.pk: "N1"})

    assert [etiqueta for _, etiqueta in _etiquetas(presupuesto)] == ["", "", ""]


def test_la_partida_elegida_a_mano_en_otro_lote_lleva_su_propia_etiqueta(control):
    contenido = con_nombres(cimentacion="Escalera PB")
    presupuesto = publicar_sintetico(crear_obra(), contenido, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 21)])
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 33)])
    a_mano = next(p for p in vigente.partidas(presupuesto) if p.renglon.opus_id == 33)
    assert a_mano.etiqueta == "PB"

    partidas.etiquetar(control, presupuesto, {a_mano: "N1"})

    assert _etiquetas(presupuesto) == [(21, ""), (11, ""), (33, "N1"), (31, "")]


def test_un_lote_nuevo_recibe_las_partidas_de_la_rama_modelo_con_su_etiqueta(control):
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    muros = renglon_de_opus(presupuesto, 21)
    partidas.elegir(control, presupuesto, [muros], etiquetas={muros: "N2"})

    publicar_sintetico(presupuesto.obra, edificio_4_en_lugar_del_3())

    assert _etiquetas(presupuesto) == [(21, "N2"), (11, "N2"), (51, "N2")]


def test_los_niveles_del_prototipo_son_las_etiquetas_de_su_rama_modelo_en_orden(control):
    contenido = con_nombres(muros="Muro N1", cimentacion="Escalera PB")
    presupuesto = publicar_sintetico(crear_obra(), contenido, nivel_de_lotificacion=2).presupuesto
    assert vigente.etiquetas(presupuesto) == []
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 21)])
    # Elegida a mano en el Edificio 3: no es de la rama modelo.
    a_mano = renglon_de_opus(presupuesto, 33)
    partidas.elegir(control, presupuesto, [a_mano], etiquetas={a_mano: "N5"})
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 23)])

    assert vigente.etiquetas(presupuesto) == ["PB", "N1"]


def test_sin_lotes_las_etiquetas_son_las_areas_de_todas_sus_partidas(control):
    presupuesto = publicar_sintetico(crear_obra()).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 13, 23)])

    assert vigente.etiquetas(presupuesto) == ["Entrega de Edificio 1", "Entrega de Edificio 2"]


def test_sin_lotes_se_propone_el_nombre_del_lugar_de_la_partida(control):
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] == 20:
            renglon["Descripcion"] = "Calle sur: Vialidad principal\r\nde 12 m de sección"
    presupuesto = publicar_sintetico(
        crear_obra(), archivo_sintetico(renglones=renglones)
    ).presupuesto  # sin lotes: urbanización

    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 13, 30)])

    assert _etiquetas(presupuesto) == [
        (21, "Calle sur: Vialidad principal"),  # solo la primera línea
        (13, "Entrega de Edificio 2"),
        (30, "Vivienda vertical"),
    ]


def test_la_partida_no_lleva_etapa_y_se_elige_y_se_etiqueta_sin_ella(control):
    """ADR 0024: la etapa es solo de lotes; el área de urbanización lleva solo su etiqueta."""
    presupuesto = publicar_sintetico(crear_obra()).presupuesto
    calle, pozo = (renglon_de_opus(presupuesto, i) for i in (21, 13))

    with pytest.raises(FieldDoesNotExist):
        PartidaDeControl._meta.get_field("etapa")

    # Control: sin etapa sí elige, con su área propuesta, y cambia la etiqueta.
    partidas.elegir(control, presupuesto, [calle, pozo])
    assert _etiquetas(presupuesto) == [(21, "Entrega de Edificio 1"), (13, "Entrega de Edificio 2")]
    calle_, _ = vigente.partidas(presupuesto)
    assert partidas.etiquetar(control, presupuesto, {calle_: "Calle sur"}) == [calle_]
    assert _etiquetas(presupuesto) == [(21, "Calle sur"), (13, "Entrega de Edificio 2")]

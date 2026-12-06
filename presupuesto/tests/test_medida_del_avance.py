"""La medida del avance de una partida de control en un lote (#23, spec #20, ADR 0031): la cantidad
y la unidad contra las que se mide su avance, en la versión vigente y en el lote de la captura
(`vigente.medidas`). Una partida que es concepto se mide con su renglón; una de varios conceptos,
con la suma de sus conceptos vigentes, si todos van en la misma unidad según la regla de unidades
de Opus. Un agrupador no tiene medida, ni el total en cero, la unidad vacía, el concepto en
porcentaje o el que ya no está en la vigente.

Los datos son la cimentación y las losas de `con_cimentacion_y_losas` en tres edificios (un lote
por edificio); la cantidad y la unidad de cada concepto se ponen en su renglón de la vigente, como
si Opus las trajera."""

from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto import partidas, unidad_de_opus, vigente
from presupuesto.models import PartidaDeControl, Presupuesto, RenglonDeVersion
from presupuesto.tests.utiles import (
    ANCLAJE,
    CIMBRA_DE_LOSA,
    CT0_25X35,
    CT0_25X40,
    CT2_25X35,
    CT3_25X40,
    EXCAVACION,
    LOSA_PLANA,
    MALLA_DE_LOSA,
    TRABES,
    con_cimentacion_y_losas,
    concepto_de_la_cimentacion,
    concepto_de_la_losa,
    losa,
    prototipo_de_cimentacion_y_losas,
    publicar_sintetico,
    renglon_de_opus,
)

pytestmark = pytest.mark.django_db

Medida = vigente.Medida
CIMBRA = concepto_de_la_losa(1, 1, CIMBRA_DE_LOSA)
CIMBRA_DEL_2 = concepto_de_la_losa(2, 1, CIMBRA_DE_LOSA)
CONTRALIGAS = (concepto_de_la_cimentacion(1, CT0_25X40), concepto_de_la_cimentacion(1, CT0_25X35))
ANCLAS = (concepto_de_la_losa(1, 1, ANCLAJE), concepto_de_la_losa(1, 1, TRABES))


def _medir(presupuesto, opus_id: int, cantidad: str, unidad: str) -> None:
    """La cantidad y la unidad del renglón en la versión vigente, como si Opus las trajera."""
    la_vigente = Presupuesto.objects.get(pk=presupuesto.pk).vigente_id
    RenglonDeVersion.objects.filter(
        version=la_vigente, renglon=renglon_de_opus(presupuesto, opus_id)
    ).update(cantidad=D(cantidad), unidad=unidad)


def _de(opus_id: int) -> PartidaDeControl:
    """La partida (de concepto o de agrupador) de ese renglón."""
    return PartidaDeControl.objects.get(renglon__opus_id=opus_id)


def _de_varios(opus_id: int) -> PartidaDeControl:
    """La partida de varios conceptos de la que es ese concepto."""
    return PartidaDeControl.objects.get(conceptos__renglon__opus_id=opus_id)


def _par(partida) -> tuple[int, int | None]:
    return partida.pk, partida.lote_id


@pytest.fixture
def p():
    """En el Edificio 1, y replicadas en los otros dos: «Cimbra de losa» (concepto de «LOSA N1»);
    las «Contraligas» (CT-0 25x40 y CT-0 25x35 de la cimentación) y las «Anclas» (anclaje y trabes
    de «LOSA N1»), de varios conceptos; el agrupador «LOSA N2», llamado «CIMENTACION»; y como
    conceptos sueltos la excavación, la losa plana, la CT-2 y la CT-3. «Cimbra de losa» va con
    40 M2 y su réplica del Edificio 2 con 36 M2."""
    control = crear_usuario("control")
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=3)
    sueltos = [
        CIMBRA,
        losa(1, 2),
        *(concepto_de_la_cimentacion(1, c) for c in (EXCAVACION, LOSA_PLANA, CT2_25X35, CT3_25X40)),
    ]
    partidas.elegir(
        control,
        presupuesto,
        [renglon_de_opus(presupuesto, opus_id) for opus_id in sueltos],
        nombres={renglon_de_opus(presupuesto, losa(1, 2)): "CIMENTACION"},
    )
    for conceptos, nombre in ((CONTRALIGAS, "Contraligas"), (ANCLAS, "Anclas")):
        partidas.juntar(
            control, presupuesto, [renglon_de_opus(presupuesto, c) for c in conceptos], nombre
        )
    _medir(presupuesto, CIMBRA, "40", "M2")
    _medir(presupuesto, CIMBRA_DEL_2, "36", "M2")
    return SimpleNamespace(
        presupuesto=presupuesto,
        cimbra=_de(CIMBRA),
        cimbra_del_2=_de(CIMBRA_DEL_2),
        contraligas=_de_varios(CONTRALIGAS[0]),
        anclas=_de_varios(ANCLAS[0]),
        agrupador=_de(losa(1, 2)),
    )


def test_la_partida_que_es_concepto_se_mide_con_su_renglon_en_el_lote_de_la_captura(p):
    medidas = vigente.medidas([p.cimbra, (p.cimbra_del_2, p.cimbra_del_2.lote_id)])

    assert medidas == {
        _par(p.cimbra): Medida(D("40"), "M2"),
        _par(p.cimbra_del_2): Medida(D("36"), "M2"),
    }
    assert p.cimbra.lote_id != p.cimbra_del_2.lote_id


def test_en_un_lote_que_no_es_el_suyo_la_partida_no_tiene_medida(p):
    medidas = vigente.medidas([(p.cimbra, p.cimbra_del_2.lote_id), p.cimbra])

    assert medidas == {
        (p.cimbra.pk, p.cimbra_del_2.lote_id): None,
        _par(p.cimbra): Medida(D("40"), "M2"),  # control: en el suyo sí
    }


def test_la_medida_es_la_de_la_version_vigente_no_la_de_la_primera(p):
    publicar_sintetico(p.presupuesto.obra, con_cimentacion_y_losas(3))
    _medir(p.presupuesto, CIMBRA, "36", "M2")

    assert vigente.medidas([p.cimbra]) == {_par(p.cimbra): Medida(D("36"), "M2")}
    # La versión 1 sigue con sus 40 M2.
    assert RenglonDeVersion.objects.filter(
        version__numero=1, renglon__opus_id=CIMBRA, version__presupuesto=p.presupuesto
    ).values_list("cantidad", flat=True).get() == D("40")


def test_un_concepto_en_un_presupuesto_sin_lotes_se_mide_sin_lote():
    obra = crear_obra("Urbanización")
    presupuesto = publicar_sintetico(obra).presupuesto
    assert presupuesto.nivel_de_lotificacion is None
    partidas.elegir(
        crear_usuario("control"),
        presupuesto,
        [renglon_de_opus(presupuesto, 22)],
        nombres={renglon_de_opus(presupuesto, 22): "Guarnición"},
    )
    _medir(presupuesto, 22, "250.50", "ML")
    guarnicion = PartidaDeControl.objects.get(presupuesto=presupuesto)

    assert vigente.medidas([(guarnicion, None)]) == {
        (guarnicion.pk, None): Medida(D("250.50"), "ML")
    }


@pytest.mark.parametrize(
    ("primero", "segundo", "medida"),
    [
        (("12.50", "M2"), ("27.50", "m2"), Medida(D("40"), "M2")),
        (("12.50", "M2"), ("3", "PZA"), None),
        (("12.50", "M2"), ("27.50", ""), None),
        (("1", "%"), ("1", "%"), None),  # la misma unidad no basta si es porcentaje
        (("0", "M2"), ("0", "M2"), None),  # total cero
    ],
    ids=["M2_y_m2", "M2_y_PZA", "M2_y_vacia", "porcentaje", "total_cero"],
)
def test_la_de_varios_conceptos_tiene_medida_solo_si_todos_van_en_la_misma_unidad(
    p, primero, segundo, medida
):
    for opus_id, (cantidad, unidad) in zip(CONTRALIGAS, (primero, segundo), strict=True):
        _medir(p.presupuesto, opus_id, cantidad, unidad)
    for opus_id, (cantidad, unidad) in zip(ANCLAS, (("12.50", "M2"), ("27.50", "m2")), strict=True):
        _medir(p.presupuesto, opus_id, cantidad, unidad)

    medidas = vigente.medidas([p.contraligas, p.anclas])

    assert medidas[_par(p.contraligas)] == medida
    # Control en la misma consulta: las de 12.50 «M2» y 27.50 «m2» sí la tienen.
    assert medidas[_par(p.anclas)] == Medida(D("40"), "M2")


def test_las_piezas_escritas_distinto_son_la_misma_unidad_y_se_suman(p):
    _medir(p.presupuesto, ANCLAS[0], "12", "Pza.")
    _medir(p.presupuesto, ANCLAS[1], "3", "PZA")

    medida = vigente.medidas([p.anclas])[_par(p.anclas)]

    assert medida.total == D("15")
    assert unidad_de_opus.misma(medida.unidad, "PZA")


def test_la_de_varios_conceptos_se_mide_solo_con_los_vigentes(p):
    publicar_sintetico(
        p.presupuesto.obra, con_cimentacion_y_losas(3, sin_conceptos=[CONTRALIGAS[1]])
    )
    _medir(p.presupuesto, CONTRALIGAS[0], "12.50", "M2")

    assert vigente.medidas([p.contraligas]) == {_par(p.contraligas): Medida(D("12.50"), "M2")}


def test_un_agrupador_no_tiene_medida(p):
    for cual in (MALLA_DE_LOSA, CIMBRA_DE_LOSA, ANCLAJE, TRABES):
        _medir(p.presupuesto, concepto_de_la_losa(1, 2, cual), "10", "M2")  # 40 M2 entre todos

    medidas = vigente.medidas([p.agrupador, p.cimbra])

    assert p.agrupador.nombre == "CIMENTACION"
    assert medidas == {_par(p.agrupador): None, _par(p.cimbra): Medida(D("40"), "M2")}


@pytest.mark.parametrize(
    ("cual", "cantidad", "unidad", "medida"),
    [
        (EXCAVACION, "0", "M2", None),
        (EXCAVACION, "0.000001", "M2", Medida(D("0.000001"), "M2")),
        (LOSA_PLANA, "40", "", None),
        (CT2_25X35, "1", "%", None),
    ],
    ids=["total_cero", "total_minimo", "unidad_vacia", "en_porcentaje"],
)
def test_un_concepto_sin_total_sin_unidad_o_en_porcentaje_no_tiene_medida(
    p, cual, cantidad, unidad, medida
):
    opus_id = concepto_de_la_cimentacion(1, cual)
    _medir(p.presupuesto, opus_id, cantidad, unidad)

    medidas = vigente.medidas([_de(opus_id), p.cimbra])

    assert medidas == {_par(_de(opus_id)): medida, _par(p.cimbra): Medida(D("40"), "M2")}


def test_un_concepto_que_la_version_vigente_ya_no_trae_no_tiene_medida(p):
    retirado = concepto_de_la_cimentacion(1, CT3_25X40)
    _medir(p.presupuesto, retirado, "40", "M2")
    publicar_sintetico(p.presupuesto.obra, con_cimentacion_y_losas(3, sin_conceptos=[retirado]))
    _medir(p.presupuesto, CIMBRA, "40", "M2")

    medidas = vigente.medidas([_de(retirado), p.cimbra])

    assert medidas == {_par(_de(retirado)): None, _par(p.cimbra): Medida(D("40"), "M2")}


def test_la_medida_de_muchos_pares_sale_con_las_mismas_consultas_que_la_de_dos(p):
    unas = [p.contraligas, p.anclas, p.agrupador]
    todas = unas + list(
        PartidaDeControl.objects.filter(presupuesto=p.presupuesto).exclude(
            pk__in=[u.pk for u in unas]
        )
    )
    assert len({partida.lote_id for partida in todas[:20]}) == 3
    assert len(todas) >= 20

    with CaptureQueriesContext(connection) as de_dos:
        dos = vigente.medidas([p.cimbra, p.contraligas])
    with CaptureQueriesContext(connection) as de_veinte:
        veinte = vigente.medidas(todas[:20])

    assert len(dos) == 2 and len(veinte) == 20
    assert {p.contraligas.pk, p.anclas.pk, p.agrupador.pk} <= {pk for pk, _ in veinte}
    assert len(de_veinte.captured_queries) == len(de_dos.captured_queries)

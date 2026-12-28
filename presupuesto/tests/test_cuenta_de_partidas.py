"""La página del presupuesto cuenta en la base las partidas de control de la vigente, sin armarlas
(spec #544): una de varios conceptos cuenta una vez, las retiradas y las de otro presupuesto de la
obra no cuentan. Junto a ellas dice cuántos conceptos están sin partida, contados igual."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl, Presupuesto
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    EXCAVACION,
    con_cimentacion_y_losas,
    concepto_de_la_cimentacion,
    de_otro_archivo,
    losa,
    prototipo_de_cimentacion_y_losas,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

_DE_PARTIDAS = 'FROM "presupuesto_partidadecontrol"'


def _contraligas(edificio) -> list[int]:
    return [concepto_de_la_cimentacion(edificio, cual) for cual in CONTRALIGAS]


def _obra_con_partidas(control):
    """Dos edificios con, cada uno, «Contraligas» (de cuatro conceptos) y la excavación (un
    concepto) en su cimentación, y su «LOSA N1» (un agrupador): seis partidas. Una versión nueva
    retira del Edificio 2 las contraligas y la excavación: quedan cuatro. Otro presupuesto de la
    obra trae las suyas."""
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    renglones = [renglon_de_opus(presupuesto, i) for i in _contraligas(1)]
    partidas.juntar(control, presupuesto, renglones, "Contraligas")
    elegidos = [concepto_de_la_cimentacion(1, EXCAVACION), losa(1, 1)]
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in elegidos])
    retirados = [*_contraligas(2), concepto_de_la_cimentacion(2, EXCAVACION)]
    publicar_sintetico(obra, con_cimentacion_y_losas(sin_conceptos=retirados))
    otro = publicar_sintetico(obra, de_otro_archivo()).presupuesto
    partidas.elegir_los_conceptos_sin_partida(control, otro)
    return obra, presupuesto, otro


def _pagina(client, control, obra, presupuesto) -> str:
    asignar(control, "control-de-obra", obra)
    client.force_login(control)
    return client.get(reverse("presupuesto:presupuesto", args=[presupuesto.pk])).text


def test_la_pagina_del_presupuesto_cuenta_las_partidas_de_su_vigente(client):
    control = crear_usuario("control")
    obra, presupuesto, otro = _obra_con_partidas(control)

    pagina = _pagina(client, control, obra, presupuesto)

    assert texto(elemento(pagina, "[data-cuantas-partidas]")) == "4"
    # Control: las dos retiradas existen, la de varios conceptos y la de un concepto (con su
    # renglón propio), y el otro presupuesto tiene las suyas; ninguna cuenta aquí.
    retiradas = vigente.partidas_retiradas(presupuesto)
    assert sorted(p.renglon_id is None for p in retiradas) == [False, True]
    assert PartidaDeControl.objects.filter(presupuesto=presupuesto).count() == 6
    assert PartidaDeControl.objects.filter(presupuesto=otro).count() > 0


def test_la_pagina_cuenta_las_partidas_en_la_base_sin_traerlas(client):
    control = crear_usuario("control")
    obra, presupuesto, _ = _obra_con_partidas(control)

    with CaptureQueriesContext(connection) as consultas:
        pagina = _pagina(client, control, obra, presupuesto)

    assert texto(elemento(pagina, "[data-cuantas-partidas]")) == "4"
    de_partidas = [c["sql"] for c in consultas if _DE_PARTIDAS in c["sql"].split(" WHERE ")[0]]
    # Una sola consulta le pregunta a la tabla de las partidas, y es la cuenta.
    assert [sql.split(" FROM ")[0] for sql in de_partidas] == ['SELECT COUNT(*) AS "__count"']


def test_la_pagina_dice_cuantos_conceptos_estan_sin_partida(client):
    control = crear_usuario("control")
    obra, presupuesto, otro = _obra_con_partidas(control)
    sin_partida = len(partidas.conceptos_sin_partida(presupuesto))
    assert sin_partida > 1

    pagina = _pagina(client, control, obra, presupuesto)

    assert texto(elemento(pagina, "[data-conceptos-sin-partida]")) == (
        f"{sin_partida} conceptos sin partida: sus insumos no se pueden requisitar."
    )
    # Control: el otro presupuesto tiene partidas y ningún concepto suelto, y no dice nada.
    del_otro = client.get(reverse("presupuesto:presupuesto", args=[otro.pk])).text
    assert int(texto(elemento(del_otro, "[data-cuantas-partidas]"))) > 0
    assert "data-conceptos-sin-partida" not in del_otro


def test_los_conceptos_sin_partida_se_cuentan_como_su_lista():
    control = crear_usuario("control")
    _, presupuesto, otro = _obra_con_partidas(control)
    sin_ninguna = publicar_sintetico(crear_obra("Otra obra")).presupuesto

    cuentas = [
        vigente.cuantos_conceptos_sin_partida(cual) for cual in (presupuesto, otro, sin_ninguna)
    ]

    assert cuentas == [
        len(partidas.conceptos_sin_partida(cual)) for cual in (presupuesto, otro, sin_ninguna)
    ]
    assert cuentas[0] > 1 and cuentas[1] == 0 and cuentas[2] > 1
    Presupuesto.objects.filter(pk=presupuesto.pk).update(vigente=None)
    assert vigente.cuantos_conceptos_sin_partida(presupuesto) == 0


def test_un_concepto_de_un_agrupador_dentro_de_otra_partida_no_queda_suelto():
    """Con una partida dentro de otra (la que deja una versión que mueve un agrupador), lo que
    sigue a la de adentro sigue cubierto por la de afuera."""
    _, presupuesto, _ = _obra_con_partidas(crear_usuario("control"))
    antes = vigente.cuantos_conceptos_sin_partida(presupuesto)
    adentro = concepto_de_la_cimentacion(1, EXCAVACION)
    afuera = renglon_de_opus(presupuesto, adentro).filas.get(version=presupuesto.vigente).padre
    suya = PartidaDeControl.objects.get(renglon=renglon_de_opus(presupuesto, adentro))
    PartidaDeControl.objects.create(
        presupuesto=presupuesto, renglon=afuera, lote=suya.lote, creada_por=suya.creada_por
    )

    ahora = vigente.cuantos_conceptos_sin_partida(presupuesto)

    assert ahora == len(partidas.conceptos_sin_partida(presupuesto)) < antes


def test_la_cuenta_es_la_de_la_lista_de_partidas_vigentes():
    control = crear_usuario("control")
    _, presupuesto, otro = _obra_con_partidas(control)

    assert vigente.cuantas_partidas(presupuesto) == len(vigente.partidas(presupuesto)) == 4
    assert vigente.cuantas_partidas(otro) == len(vigente.partidas(otro)) > 0


def test_las_partidas_se_cuentan_en_una_consulta_ademas_de_la_que_lee_la_vigente(
    django_assert_num_queries,
):
    _, presupuesto, _ = _obra_con_partidas(crear_usuario("control"))

    with django_assert_num_queries(2):
        assert vigente.cuantas_partidas(presupuesto) == 4


def test_un_presupuesto_sin_vigente_tiene_cero_partidas_y_no_se_las_pregunta_a_la_base(
    django_assert_num_queries,
):
    _, presupuesto, _ = _obra_con_partidas(crear_usuario("control"))
    Presupuesto.objects.filter(pk=presupuesto.pk).update(vigente=None)

    with django_assert_num_queries(1):  # La que lee la vigente.
        assert vigente.cuantas_partidas(presupuesto) == 0
    # Control: sus partidas siguen ahí; es la vigente la que falta.
    assert PartidaDeControl.objects.filter(presupuesto=presupuesto).count() == 6

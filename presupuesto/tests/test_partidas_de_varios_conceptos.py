"""Una partida de control puede juntar varios conceptos de un mismo agrupador (ADR 0020, spec
#375): lo que responde `presupuesto.vigente` de ella, como de cualquier partida.

La partida se crea directo en la base (`_juntada`), sin réplicas, en el lote que pida la prueba;
`partidas.juntar` se prueba en `test_juntar_conceptos.py`.
Los datos son la cimentación y las losas de `con_cimentacion_y_losas`: las cuatro contraligas
de «CIMENTACION EDIFICIO», con la losa plana entre la primera y las otras tres, y el fierro de
cada losa (malla, anclaje y trabes), con la cimbra entre la malla y el anclaje."""

import re
from decimal import Decimal as D

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import ConceptoDeLaPartida, PartidaDeControl
from presupuesto.tests.utiles import (
    ANCLAJE,
    CIMBRA_DE_LOSA,
    CONTRALIGAS,
    CT2_25X35,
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
)
from presupuesto.vigente import Cargo
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

EDIFICIO_1, EDIFICIO_2 = "Entrega de Edificio 1", "Entrega de Edificio 2"


@pytest.fixture
def control():
    return crear_usuario("control")


def _juntada(presupuesto, agrupador: int, conceptos, nombre_corto: str, quien):
    """Una partida de varios conceptos (ID de Opus de su agrupador y de sus conceptos) creada
    directo en la base, en el lote de su agrupador."""
    agrupador = renglon_de_opus(presupuesto, agrupador)
    partida = PartidaDeControl.objects.create(
        agrupador=agrupador,
        presupuesto=presupuesto,
        lote=renglon_de_opus(presupuesto, agrupador.opus_id // 1000 * 1000).lote,
        nombre_corto=nombre_corto,
        creada_por=quien,
    )
    ConceptoDeLaPartida.objects.bulk_create(
        ConceptoDeLaPartida(partida=partida, renglon=renglon_de_opus(presupuesto, concepto))
        for concepto in conceptos
    )
    return partida


def _contraligas(edificio):
    return [concepto_de_la_cimentacion(edificio, cual) for cual in CONTRALIGAS]


def _fierro(edificio, nivel):
    return [concepto_de_la_losa(edificio, nivel, cual) for cual in FIERRO]


def _elegidos(presupuesto, quien, *opus_ids) -> list[PartidaDeControl]:
    """Elige esos conceptos como partidas de concepto; devuelve las suyas, sin las réplicas."""
    renglones = [renglon_de_opus(presupuesto, i) for i in opus_ids]
    return partidas.elegir(quien, presupuesto, renglones).creadas[: len(renglones)]


def test_sale_una_vez_en_el_lugar_de_su_primer_concepto_con_su_agrupador_en_el_nombre(
    control, django_assert_num_queries
):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    # En el Edificio 1, partidas de concepto antes y después de las contraligas, y entre la malla
    # y el anclaje; se replican en el Edificio 2.
    _elegidos(
        presupuesto,
        control,
        concepto_de_la_cimentacion(1, EXCAVACION),
        concepto_de_la_cimentacion(1, LOSA_PLANA),
        concepto_de_la_losa(1, 1, CIMBRA_DE_LOSA),
    )
    _juntada(presupuesto, cimentacion(1), _contraligas(1), "Contraligas", control)
    _juntada(presupuesto, losa(1, 2), _fierro(1, 2), "Fierro", control)
    _juntada(presupuesto, losa(1, 1), _fierro(1, 1), "Fierro", control)
    _juntada(presupuesto, losa(2, 1), _fierro(2, 1), "Fierro", control)

    with django_assert_num_queries(2):  # la versión vigente y sus partidas
        vistas = [str(p) for p in vigente.partidas(presupuesto)]

    assert vistas == [
        f"CIMENTACION EDIFICIO › Excavación de cimentación · {EDIFICIO_1}",
        f"CIMENTACION EDIFICIO › Contraligas · {EDIFICIO_1}",
        f"CIMENTACION EDIFICIO › Losa plana de cimentación · {EDIFICIO_1}",
        f"LOSA N1 › Fierro · {EDIFICIO_1}",
        f"LOSA N1 › Cimbra de losa · {EDIFICIO_1}",
        f"LOSA N2 › Fierro · {EDIFICIO_1}",
        f"CIMENTACION EDIFICIO › Excavación de cimentación · {EDIFICIO_2}",
        f"CIMENTACION EDIFICIO › Losa plana de cimentación · {EDIFICIO_2}",
        f"LOSA N1 › Fierro · {EDIFICIO_2}",
        f"LOSA N1 › Cimbra de losa · {EDIFICIO_2}",
    ]


def test_la_base_exige_su_renglon_o_su_agrupador_y_nunca_los_dos(control):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=1)
    agrupador = renglon_de_opus(presupuesto, cimentacion(1))
    excavacion = renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, EXCAVACION))

    for renglones in ({}, {"renglon": excavacion, "agrupador": agrupador}):
        with pytest.raises(IntegrityError), transaction.atomic():
            PartidaDeControl.objects.create(
                presupuesto=presupuesto, creada_por=control, **renglones
            )

    # Control: con uno solo, sí.
    for renglones in ({"renglon": excavacion}, {"agrupador": agrupador}):
        PartidaDeControl.objects.create(presupuesto=presupuesto, creada_por=control, **renglones)
    assert PartidaDeControl.objects.filter(presupuesto=presupuesto).count() == 2


def test_su_importe_es_el_de_sus_conceptos_y_ya_no_estan_sin_partida(control):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=1)
    contraligas = _juntada(presupuesto, cimentacion(1), _contraligas(1), "Contraligas", control)

    importes = vigente.importes(presupuesto)

    # $157,133 + $4,976 + $2,832 + $11,818; la losa plana, que va entre ellas, no.
    assert importes.partidas == {contraligas.pk: D("176759")}
    # La excavación ($38,000), la losa plana ($244,023) y las dos losas ($72,000 y $36,000).
    assert importes.no_cubierto == D("390023")
    sin_partida = [c.nodo.opus_id for c in partidas.conceptos_sin_partida(presupuesto)]
    assert sin_partida == [
        concepto_de_la_cimentacion(1, EXCAVACION),
        concepto_de_la_cimentacion(1, LOSA_PLANA),
        *(
            concepto_de_la_losa(1, nivel, cual)
            for nivel in (1, 2)
            for cual in (MALLA_DE_LOSA, CIMBRA_DE_LOSA, ANCLAJE, TRABES)
        ),
    ]


def _insumos(explosiones, partida):
    return [(i.insumo.clave, i.cantidad, i.importe) for i in explosiones[partida]]


def test_su_explosion_suma_la_de_sus_conceptos_uno_por_uno_sin_lo_que_va_entre_ellos(control):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=1)
    (cimbra,) = _elegidos(presupuesto, control, concepto_de_la_losa(1, 1, CIMBRA_DE_LOSA))
    fierro_n1 = _juntada(presupuesto, losa(1, 1), _fierro(1, 1), "Fierro", control)
    fierro_n2 = _juntada(presupuesto, losa(1, 2), _fierro(1, 2), "Fierro", control)

    explosiones = vigente.explosion_por_partida([fierro_n1, cimbra, fierro_n2])

    # La malla (200 m2), el anclaje (40 pzas: 80 kg de varilla y 8 de epóxico) y las trabes
    # (1,000 kg: 1,050 de varilla y 100 de alambre): la varilla de los dos se suma.
    assert _insumos(explosiones, fierro_n1) == [
        ("MAT-ALAMBRE", D("100"), D("3750")),
        ("MAT-EPOXICO", D("8"), D("2000")),
        ("MAT-MALLA-6X6", D("200"), D("8000")),
        ("MAT-VARILLA", D("1130"), D("28250")),
    ]
    # Lo de la cimbra, que va entre la malla y el anclaje, es solo de su partida.
    assert _insumos(explosiones, cimbra) == [
        ("MAT-TRIPLAY", D("20"), D("10000")),
        ("MO-CIMBRERO", D("20"), D("20000")),
    ]
    # El fierro de «LOSA N2», con la mitad de cada concepto, es otra partida.
    assert _insumos(explosiones, fierro_n2) == [
        ("MAT-ALAMBRE", D("50"), D("1875")),
        ("MAT-EPOXICO", D("4"), D("1000")),
        ("MAT-MALLA-6X6", D("100"), D("4000")),
        ("MAT-VARILLA", D("565"), D("14125")),
    ]


def test_admite_cargos_mientras_le_quede_un_concepto_en_la_vigente_y_sin_ninguno_es_retirada(
    control,
):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=1)
    assert not vigente.hay_partidas(obra)
    contraligas = _juntada(presupuesto, cimentacion(1), _contraligas(1), "Contraligas", control)
    assert vigente.hay_partidas(obra)
    (losa_plana,) = _elegidos(presupuesto, control, concepto_de_la_cimentacion(1, LOSA_PLANA))

    # Una versión retira las tres primeras contraligas: queda la CT-3, después de la losa plana.
    publicar_sintetico(obra, con_cimentacion_y_losas(1, sin_conceptos=_contraligas(1)[:3]))

    assert vigente.admite_cargos(obra, [contraligas]) == {contraligas: Cargo.ADMITE}
    assert vigente.importes(presupuesto).partidas[contraligas.pk] == D("11818")
    assert vigente.partidas(presupuesto) == [losa_plana, contraligas]

    # Otra retira la CT-3: ya no le queda ningún concepto.
    publicar_sintetico(obra, con_cimentacion_y_losas(1, sin_conceptos=_contraligas(1)))

    assert vigente.admite_cargos(obra, [contraligas, losa_plana]) == {
        contraligas: Cargo.PARTIDA_RETIRADA,
        losa_plana: Cargo.ADMITE,
    }
    assert list(vigente.partidas_retiradas(presupuesto)) == [contraligas]
    assert vigente.partidas(presupuesto) == [losa_plana]
    assert vigente.posicion(contraligas) is None


def test_su_ruta_en_el_lote_es_la_de_su_agrupador(control):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=1)
    fierro = _juntada(presupuesto, losa(1, 1), _fierro(1, 1), "Fierro", control)
    (malla_n2,) = _elegidos(presupuesto, control, concepto_de_la_losa(1, 2, MALLA_DE_LOSA))

    rutas = vigente.rutas_en_el_lote(presupuesto)

    assert {p: [n.descripcion for n in ruta] for p, ruta in rutas.items()} == {
        fierro: ["LOSA N1"],
        # Control: la de un concepto termina en él.
        malla_n2: ["LOSA N2", "Malla electrosoldada en losa"],
    }


# El visor del presupuesto: el renglón y su explosión.


@pytest.fixture
def cimentacion_partida(client, control):
    """El Edificio 1 con las contraligas juntas y la losa plana, que va entre ellas, elegida como
    partida de concepto; la excavación queda sin partida. Control de obra abre el visor.
    Devuelve el presupuesto y las dos partidas."""
    obra = crear_obra()
    asignar(control, "control-de-obra", obra)
    client.force_login(control)
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=1)
    (losa_plana,) = _elegidos(presupuesto, control, concepto_de_la_cimentacion(1, LOSA_PLANA))
    contraligas = _juntada(presupuesto, cimentacion(1), _contraligas(1), "Contraligas", control)
    return presupuesto, contraligas, losa_plana


def _pantalla(client, cual: str, presupuesto, opus_id: int) -> str:
    renglon = renglon_de_opus(presupuesto, opus_id)
    respuesta = client.get(reverse(f"presupuesto:{cual}", args=[presupuesto.pk, renglon.pk]))
    assert respuesta.status_code == 200
    return respuesta.text


def _fila(html, presupuesto, opus_id: int) -> str:
    return elemento(html, f"[data-fila={renglon_de_opus(presupuesto, opus_id).pk}]")


def test_el_visor_marca_cada_concepto_suyo_con_ella(client, cimentacion_partida):
    presupuesto, _, _ = cimentacion_partida

    html = _pantalla(client, "renglon", presupuesto, cimentacion(1))

    for contraliga in _contraligas(1):
        marca = elemento(_fila(html, presupuesto, contraliga), "[data-en-partida]")
        assert "CIMENTACION EDIFICIO › Contraligas" in marca
    # Control: la losa plana, entre ellas, es su propia partida, y la excavación no tiene.
    losa_plana = _fila(html, presupuesto, concepto_de_la_cimentacion(1, LOSA_PLANA))
    assert "data-es-partida" in losa_plana
    assert "Contraligas" not in losa_plana
    assert "data-sin-partida" in _fila(html, presupuesto, concepto_de_la_cimentacion(1, EXCAVACION))
    # La página de una contraliga dice en qué partida está.
    contraliga = _pantalla(client, "renglon", presupuesto, concepto_de_la_cimentacion(1, CT2_25X35))
    titulo = elemento(contraliga, "[data-partida-del-titulo]")
    assert "En la partida de control CIMENTACION EDIFICIO › Contraligas" in titulo


def _cantidades(html) -> list[tuple[str, str]]:
    """(clave, cantidad) de cada insumo del elemento, en orden."""
    return [
        (_texto(elemento(fila, "[data-clave]")), _texto(elemento(fila, "[data-cantidad]")))
        for fila in elementos(html, "[data-insumo]")
    ]


def _texto(html) -> str:
    return re.sub(r"<[^>]*>", "", html).strip()


def test_la_explosion_de_su_agrupador_la_lista_una_vez_con_su_explosion_sumada(
    client, cimentacion_partida
):
    presupuesto, contraligas, losa_plana = cimentacion_partida

    renglon = renglon_de_opus(presupuesto, cimentacion(1))
    url = reverse("presupuesto:explosion", args=[presupuesto.pk, renglon.pk])
    respuesta = client.get(f"{url}?division=partida-de-control")
    assert respuesta.status_code == 200
    html = respuesta.text

    # Las CT-0 25x40 y CT-3 (337.902 m: 0.1 m3 y 10 kg el metro) y las CT-0 25x35 y CT-2
    # (19.52 m: 0.08 m3 y 8 kg): una sola sección, con lo de las cuatro.
    (de_las_contraligas,) = elementos(html, f"[data-partida={contraligas.pk}]")
    assert "CIMENTACION EDIFICIO › Contraligas" in elemento(de_las_contraligas, "[data-banda]")
    assert _cantidades(de_las_contraligas) == [
        ("MAT-CONCRETO", "35.3518"),
        ("MAT-VARILLA", "3,535.1800"),
    ]
    # Control: la losa plana (305.02875 m2: 0.2 m3 y 12 kg el m2), que va entre ellas, es de su
    # partida, y la excavación (190 m3 × 0.4 jor), sin partida.
    assert _cantidades(elemento(html, f"[data-partida={losa_plana.pk}]")) == [
        ("MAT-CONCRETO", "61.0058"),
        ("MAT-VARILLA", "3,660.3450"),
    ]
    assert _cantidades(elemento(html, "[data-sin-partida-de-control]")) == [("MO-EXCAVADOR", "76")]

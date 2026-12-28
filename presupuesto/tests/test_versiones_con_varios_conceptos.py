"""Versiones nuevas de un presupuesto con partidas de varios conceptos (ADR 0020, spec #375):
al publicar, el concepto que sale de su agrupador se desliga de su partida y queda donde caiga;
el retirado sigue ligado; el nuevo queda pendiente, y la que se queda sin conceptos vigentes
queda retirada. Un lote nuevo recibe su réplica; dentro de una partida que es agrupador queda
anidada, y cambia de lote con su agrupador. La revisión antes de publicar lo avisa, y quien
publica ve lo que la réplica en los lotes nuevos no pudo hacer (spec #390).

Los datos son la cimentación y las losas de `con_cimentacion_y_losas`, con dos edificios: las
cuatro contraligas de «CIMENTACION EDIFICIO» del Edificio 1 (la rama modelo) se juntan en
«Contraligas» y se replican en el Edificio 2."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.publicacion import revisar, subir
from presupuesto.tests.utiles import (
    CONTRALIGA_NUEVA,
    CONTRALIGAS,
    CT0_25X35,
    CT0_25X40,
    CT2_25X35,
    CT3_25X40,
    EXCAVACION,
    FIERRO,
    LOSA_PLANA,
    administrador_que_publica,
    cimentacion,
    con_cimentacion_y_losas,
    concepto_de_la_cimentacion,
    concepto_de_la_losa,
    losa,
    prototipo_de_cimentacion_y_losas,
    publicacion_sintetica,
    publicar_sintetico,
    renglon_de_opus,
    usos_dobles,
)
from presupuesto.vigente import Cargo
from tests.elementos import elemento, elementos, mensajes

pytestmark = pytest.mark.django_db

EDIFICIO = {n: f"Entrega de Edificio {n}" for n in (1, 2, 3, 4)}
CONTRALIGAS_DE = "CIMENTACION EDIFICIO › Contraligas"
CT2_DE = "CIMENTACION EDIFICIO › Contraliga perimetral CT-2, 25x35"
# $157,133 + $4,976 + $2,832 + $11,818.
LAS_CUATRO = D("176759")


@pytest.fixture
def control():
    return crear_usuario("control")


def _contraligas(edificio) -> list[int]:
    return [concepto_de_la_cimentacion(edificio, cual) for cual in CONTRALIGAS]


def _juntar_las_contraligas(control, presupuesto):
    """Junta las del Edificio 1 en la rama modelo; devuelve la suya y su réplica del Edificio 2."""
    renglones = [renglon_de_opus(presupuesto, i) for i in _contraligas(1)]
    return partidas.juntar(control, presupuesto, renglones, "Contraligas").creadas


def _pendientes(presupuesto) -> list[tuple[str, int]]:
    """(lote, ID de Opus) de cada concepto sin partida, en el orden del árbol."""
    return [(c.lote.nombre, c.nodo.opus_id) for c in partidas.pendientes(presupuesto).conceptos]


def test_un_concepto_que_pasa_a_otro_agrupador_sale_de_la_partida_y_queda_sin_partida(control):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    del_1, del_2 = _juntar_las_contraligas(control, presupuesto)
    partidas.elegir_los_conceptos_sin_partida(control, presupuesto)  # todo lo demás
    assert _pendientes(presupuesto) == []
    ct2 = concepto_de_la_cimentacion(1, CT2_25X35)

    # La versión nueva pasa la CT-2 del Edificio 1 a su «LOSA N1», que no es partida.
    publicar_sintetico(obra, con_cimentacion_y_losas(movidos={ct2: losa(1, 1)}))

    assert vigente.importes(presupuesto).partidas[del_1.pk] == LAS_CUATRO - D("2832")
    assert _pendientes(presupuesto) == [(EDIFICIO[1], ct2)]
    # Control: la del Edificio 2 sigue con sus cuatro.
    assert vigente.importes(presupuesto).partidas[del_2.pk] == LAS_CUATRO

    # Otra versión la regresa a la cimentación: ya no es de la partida, sigue sin partida.
    publicar_sintetico(obra, con_cimentacion_y_losas())

    assert vigente.importes(presupuesto).partidas[del_1.pk] == LAS_CUATRO - D("2832")
    assert _pendientes(presupuesto) == [(EDIFICIO[1], ct2)]
    assert cimentacion(1) == renglon_de_opus(presupuesto, ct2).padre.opus_id


def test_un_concepto_que_pasa_a_un_agrupador_que_es_partida_cuenta_en_ella_sin_anidarla(control):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    del_1, _ = _juntar_las_contraligas(control, presupuesto)
    losa_n2 = [renglon_de_opus(presupuesto, losa(1, 2))]
    losa_n2_del_1, losa_n2_del_2 = partidas.elegir(control, presupuesto, losa_n2).creadas
    ct3 = concepto_de_la_cimentacion(1, CT3_25X40)

    # La versión nueva pasa la CT-3 del Edificio 1 a su «LOSA N2», que es partida.
    publicar_sintetico(obra, con_cimentacion_y_losas(movidos={ct3: losa(1, 2)}))

    importes = vigente.importes(presupuesto).partidas
    # La losa ($36,000) gana los $11,818 de la CT-3, y las contraligas los pierden.
    assert importes[losa_n2_del_1.pk] == D("47818")
    assert importes[del_1.pk] == LAS_CUATRO - D("11818")
    assert importes[losa_n2_del_2.pk] == D("36000")  # Control: la del Edificio 2, igual.
    pendientes = partidas.pendientes(presupuesto)
    assert ct3 not in [c.nodo.opus_id for c in pendientes.conceptos]
    assert pendientes.anidadas == []


def test_un_concepto_retirado_sale_de_su_importe_y_vuelve_a_contar_si_regresa(control):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    del_1, del_2 = _juntar_las_contraligas(control, presupuesto)
    partidas.elegir_los_conceptos_sin_partida(control, presupuesto)
    ct0 = concepto_de_la_cimentacion(1, CT0_25X35)

    # La versión nueva retira la CT-0 25x35 del Edificio 1 ($4,976).
    publicar_sintetico(obra, con_cimentacion_y_losas(sin_conceptos=[ct0]))

    importes = vigente.importes(presupuesto).partidas
    assert importes[del_1.pk] == LAS_CUATRO - D("4976")
    assert importes[del_2.pk] == LAS_CUATRO  # Control: la del Edificio 2, completa.

    # Otra versión la regresa a la cimentación: sigue ligada y vuelve a contar.
    publicar_sintetico(obra, con_cimentacion_y_losas())

    assert vigente.importes(presupuesto).partidas[del_1.pk] == LAS_CUATRO
    assert _pendientes(presupuesto) == []


@pytest.mark.parametrize(
    "sin_las_del_2",
    [
        con_cimentacion_y_losas(sin_conceptos=_contraligas(2)),
        con_cimentacion_y_losas(movidos=dict.fromkeys(_contraligas(2), losa(2, 1))),
    ],
    ids=["las retira", "las pasa a la losa"],
)
def test_la_que_se_queda_sin_conceptos_vigentes_queda_retirada_y_pendiente(control, sin_las_del_2):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    del_1, del_2 = _juntar_las_contraligas(control, presupuesto)

    publicar_sintetico(obra, sin_las_del_2)

    assert partidas.pendientes(presupuesto).retiradas == [del_2]
    assert [str(p) for p in vigente.partidas_retiradas(presupuesto)] == [
        f"CIMENTACION EDIFICIO › Contraligas · {EDIFICIO[2]}"
    ]
    assert vigente.admite_cargos(obra, [del_1, del_2]) == {
        del_1: Cargo.ADMITE,  # Control: la del Edificio 1 sigue con las suyas.
        del_2: Cargo.PARTIDA_RETIRADA,
    }


def test_una_contraliga_nueva_queda_sin_partida_y_no_entra_a_la_de_varios_conceptos(control):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    del_1, _ = _juntar_las_contraligas(control, presupuesto)
    partidas.elegir_los_conceptos_sin_partida(control, presupuesto)

    # La versión nueva le agrega una contraliga a la cimentación del Edificio 1.
    publicar_sintetico(obra, con_cimentacion_y_losas(con_contraliga_nueva_en=[1]))

    assert _pendientes(presupuesto) == [
        (EDIFICIO[1], concepto_de_la_cimentacion(1, CONTRALIGA_NUEVA))
    ]
    assert vigente.importes(presupuesto).partidas[del_1.pk] == LAS_CUATRO


def _de_contraligas(presupuesto) -> dict[str, PartidaDeControl]:
    """Las partidas vigentes de las contraligas por su nombre con su lote, en el orden del árbol."""
    return {str(p): p for p in vigente.partidas(presupuesto) if p.nombre_corto == "Contraligas"}


def test_un_lote_nuevo_recibe_su_replica_con_las_contraligas_que_casan(control):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    contraligas = [renglon_de_opus(presupuesto, i) for i in _contraligas(1)]
    del_1, _ = partidas.juntar(control, presupuesto, contraligas, "Contraligas", "PB").creadas
    partidas.elegir_los_conceptos_sin_partida(control, presupuesto)  # todo lo demás

    # La versión nueva agrega el Edificio 3, sin la CT-2, y el 4, sin ninguna contraliga.
    ct2_del_3 = concepto_de_la_cimentacion(3, CT2_25X35)
    publicada = publicacion_sintetica(
        obra, con_cimentacion_y_losas(4, sin_conceptos=[ct2_del_3, *_contraligas(4)])
    )

    de_contraligas = _de_contraligas(presupuesto)
    assert [(nombre, p.etiqueta, p.modelo) for nombre, p in de_contraligas.items()] == [
        (f"{CONTRALIGAS_DE} · {EDIFICIO[1]}", "PB", None),
        (f"{CONTRALIGAS_DE} · {EDIFICIO[2]}", "PB", del_1),
        (f"{CONTRALIGAS_DE} · {EDIFICIO[3]}", "PB", del_1),
    ]
    # La del Edificio 3 lleva las tres que trae: $2,832 menos.
    del_3 = de_contraligas[f"{CONTRALIGAS_DE} · {EDIFICIO[3]}"]
    assert vigente.importes(presupuesto).partidas[del_3.pk] == LAS_CUATRO - D("2832")
    # En el Edificio 4 no casa ninguna, y la publicación lo dice; lo demás de los dos lotes nuevos
    # tiene su partida.
    assert [(lote.nombre, p) for lote, p in publicada.replica.sin_casar] == [(EDIFICIO[4], del_1)]
    assert publicada.replica.ya_ocupados == []
    assert _pendientes(presupuesto) == []


def test_un_lote_nuevo_avisa_el_concepto_que_ya_es_partida_ahi_y_su_replica_queda_sin_el(control):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    excavacion = renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, EXCAVACION))
    partidas.elegir(control, presupuesto, [excavacion])  # el Edificio 1 queda de rama modelo
    ct2 = concepto_de_la_cimentacion(2, CT2_25X35)
    (a_mano,) = partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, ct2)]).creadas
    _juntar_las_contraligas(control, presupuesto)

    # La versión nueva agrega el Edificio 3 sin su CT-2, y le pasa la del Edificio 2, que es
    # partida: queda en el lugar de la suya.
    publicada = publicacion_sintetica(
        obra,
        con_cimentacion_y_losas(
            3,
            sin_conceptos=[concepto_de_la_cimentacion(3, CT2_25X35)],
            movidos={ct2: cimentacion(3)},
        ),
    )

    avisos = publicada.replica.ya_ocupados
    assert [(a.lote.nombre, a.concepto.opus_id, a.ocupado_por) for a in avisos] == [
        (EDIFICIO[3], ct2, a_mano)
    ]
    assert [str(a) for a in avisos] == [
        f"«{CT2_DE}» en «{EDIFICIO[3]}» ya es partida de control: la réplica de"
        f" «{CONTRALIGAS_DE}» queda sin él"
    ]
    # La réplica del Edificio 3 lleva las otras tres: $2,832 menos.
    del_3 = _de_contraligas(presupuesto)[f"{CONTRALIGAS_DE} · {EDIFICIO[3]}"]
    assert vigente.importes(presupuesto).partidas[del_3.pk] == LAS_CUATRO - D("2832")


def _anidadas(anidadas) -> list[tuple[str, str]]:
    return [(str(a.partida), str(a.contenedora)) for a in anidadas]


def _concreto(partida):
    """Los m3 de concreto de la explosión de la partida."""
    explosion = vigente.explosion_por_partida([partida])[partida]
    return next(i.cantidad for i in explosion if i.insumo.clave == "MAT-CONCRETO")


def test_dentro_de_una_partida_que_es_agrupador_las_dos_quedan_pendientes_y_cuenta_en_la_suya(
    control,
):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    del_1, del_2 = _juntar_las_contraligas(control, presupuesto)
    losa_n1 = [renglon_de_opus(presupuesto, losa(1, 1))]
    losa_del_1, losa_del_2 = partidas.elegir(control, presupuesto, losa_n1).creadas
    # La versión nueva cuelga la cimentación del Edificio 1 de su «LOSA N1», que es partida.
    archivo = con_cimentacion_y_losas(movidos={cimentacion(1): losa(1, 1)})
    revision = revisar(subir(crear_administrador(), obra, "anidada.json.gz", archivo), presupuesto)

    publicar_sintetico(obra, archivo)

    anidada = [(f"{CONTRALIGAS_DE} · {EDIFICIO[1]}", f"LOSA N1 · {EDIFICIO[1]}")]
    assert _anidadas(revision.anidadas) == anidada
    assert _anidadas(partidas.pendientes(presupuesto).anidadas) == anidada
    # Las del Edificio 2 no quedan pendientes.
    assert vigente.pendientes([del_1, losa_del_1, del_2, losa_del_2]) == {del_1.pk, losa_del_1.pk}
    importes = vigente.importes(presupuesto).partidas
    assert importes[del_1.pk] == LAS_CUATRO
    # La losa ($72,000) gana la excavación ($38,000) y la losa plana ($244,023), que no tienen
    # partida, y no las contraligas. La del Edificio 2, igual.
    assert importes[losa_del_1.pk] == D("354023")
    assert importes[losa_del_2.pk] == D("72000")
    # Las contraligas: 314.266 m de CT-0 25x40 y 23.636 de CT-3 a 0.1 m3, y 12.44 de CT-0 25x35 y
    # 7.08 de CT-2 a 0.08. En la losa, solo el de los 305.02875 m2 de losa plana, a 0.2 m3.
    assert _concreto(del_1) == D("35.3518")
    assert _concreto(losa_del_1) == D("61.00575")


def test_si_su_agrupador_cambia_de_lote_cambia_con_el_y_la_de_la_rama_modelo_queda_pendiente(
    control,
):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    del_1, del_2 = _juntar_las_contraligas(control, presupuesto)
    losa_n1 = [renglon_de_opus(presupuesto, losa(1, 1))]
    losa_del_1, _ = partidas.elegir(control, presupuesto, losa_n1).creadas
    # La versión nueva pasa la cimentación del Edificio 1 (la rama modelo) al Edificio 2.
    archivo = con_cimentacion_y_losas(movidos={cimentacion(1): 2000})
    revision = revisar(subir(crear_administrador(), obra, "movida.json.gz", archivo), presupuesto)

    publicar_sintetico(obra, archivo)

    # La revisión la avisa; la losa del Edificio 1, que no se mueve, no.
    assert [str(p) for p in revision.fuera_de_la_rama_modelo] == [
        f"{CONTRALIGAS_DE} · {EDIFICIO[1]}"
    ]
    lotes = {p: p.lote.nombre for p in vigente.partidas(presupuesto)}
    assert (lotes[del_1], lotes[losa_del_1]) == (EDIFICIO[2], EDIFICIO[1])
    # Queda pendiente, con réplicas; su réplica del Edificio 2 no.
    assert partidas.pendientes(presupuesto).fuera_de_la_rama_modelo == [del_1]
    assert vigente.pendientes([del_1, del_2, losa_del_1]) == {del_1.pk}


# Entre las demás, por su renglón, una de varios conceptos va en el lugar de su primer concepto.

DE_25X35, DE_25X40 = (f"CIMENTACION EDIFICIO › De {cual}" for cual in ("25x35", "25x40"))
LOSA_PLANA_DE = "CIMENTACION EDIFICIO › Losa plana de cimentación"


def _tres_en_la_cimentacion(control, presupuesto, edificio):
    """En la cimentación de ese edificio, en este orden: las dos contraligas de 25x35 juntas, la
    losa plana (que va entre la CT-0 de 25x40 y las otras tres) y la CT-0 de 25x40 junta con la
    CT-3. Por su renglón van al revés de como se crearon."""

    def renglones(*cuales):
        return [
            renglon_de_opus(presupuesto, concepto_de_la_cimentacion(edificio, c)) for c in cuales
        ]

    partidas.juntar(control, presupuesto, renglones(CT0_25X35, CT2_25X35), "De 25x35")
    partidas.elegir(control, presupuesto, renglones(LOSA_PLANA))
    partidas.juntar(control, presupuesto, renglones(CT0_25X40, CT3_25X40), "De 25x40")


def test_la_revision_avisa_las_que_salen_de_la_rama_modelo_en_el_orden_de_su_renglon(control):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    _tres_en_la_cimentacion(control, presupuesto, 1)
    # La versión nueva pasa la cimentación del Edificio 1 (la rama modelo) al Edificio 2.
    archivo = con_cimentacion_y_losas(movidos={cimentacion(1): 2000})

    revision = revisar(subir(crear_administrador(), obra, "movida.json.gz", archivo), presupuesto)

    assert [str(p) for p in revision.fuera_de_la_rama_modelo] == [
        f"{nombre} · {EDIFICIO[1]}" for nombre in (DE_25X40, LOSA_PLANA_DE, DE_25X35)
    ]


def test_las_retiradas_y_sus_usos_van_en_el_orden_de_su_renglon(control):
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, con_cimentacion_y_losas(2)).presupuesto
    _tres_en_la_cimentacion(control, presupuesto, 2)
    publicar_sintetico(obra, con_cimentacion_y_losas(1))  # sin el Edificio 2

    retiradas = list(vigente.partidas_retiradas(presupuesto))
    with usos_dobles("partidas", "avance") as cargadas:
        cargadas["avance"].update(p.pk for p in retiradas)
        usadas = list(partidas.usos(presupuesto))

    assert [str(p) for p in retiradas] == [DE_25X40, LOSA_PLANA_DE, DE_25X35]
    assert usadas == retiradas


# La revisión antes de publicar.


def _cambiado(edificio_1_sin=(), de_la_cimentacion_del_1=None) -> bytes:
    """El archivo de la versión nueva: el Edificio 2 se queda sin contraligas; en el Edificio 1,
    retira las de `edificio_1_sin` y pasa a otro agrupador las de `de_la_cimentacion_del_1`."""
    return con_cimentacion_y_losas(
        sin_conceptos=[*edificio_1_sin, *_contraligas(2)], movidos=de_la_cimentacion_del_1
    )


def _texto(html) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _salen(revision) -> list[tuple[str, list[int], bool]]:
    return [
        (str(c.partida), [n.opus_id for n in c.conceptos], c.retirada)
        for c in revision.conceptos_que_salen
    ]


def test_la_revision_avisa_los_conceptos_que_salen_de_cada_partida_y_las_que_quedan_retiradas(
    control,
):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    _juntar_las_contraligas(control, presupuesto)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, losa(1, 2))])
    ct0, ct2, ct3 = (concepto_de_la_cimentacion(1, c) for c in (CT0_25X35, CT2_25X35, CT3_25X40))
    # En el Edificio 1, la CT-2 pasa a su «LOSA N1», la CT-3 a su «LOSA N2», que es partida, y
    # la CT-0 25x35 se retira: sigue en la partida.
    archivo = _cambiado([ct0], {ct3: losa(1, 2), ct2: losa(1, 1)})
    administrador = crear_administrador()

    revision = revisar(subir(administrador, obra, "contraligas.json.gz", archivo), presupuesto)

    assert _salen(revision) == [
        (f"{CONTRALIGAS_DE} · {EDIFICIO[1]}", [ct2, ct3], False),
        (f"{CONTRALIGAS_DE} · {EDIFICIO[2]}", [], True),
    ]
    # La CT-3 sale de las contraligas: la losa no queda con una partida dentro.
    assert revision.anidadas == []
    assert revision.errores == []

    # Ya publicado, el mismo archivo no las vuelve a avisar.
    publicar_sintetico(obra, archivo)
    otra_vez = subir(administrador, obra, "otra-vez.json.gz", archivo)
    assert revisar(otra_vez, presupuesto).conceptos_que_salen == []


def test_a_la_que_ya_esta_retirada_la_revision_la_avisa_si_le_saca_alguno(control):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    _juntar_las_contraligas(control, presupuesto)
    publicar_sintetico(obra, _cambiado())  # la del Edificio 2 queda retirada
    ct2 = concepto_de_la_cimentacion(2, CT2_25X35)

    # La CT-2 del Edificio 2 regresa, pero en su «LOSA N1».
    archivo = con_cimentacion_y_losas(
        sin_conceptos=[c for c in _contraligas(2) if c != ct2], movidos={ct2: losa(2, 1)}
    )
    revision = revisar(subir(crear_administrador(), obra, "regresa.json.gz", archivo), presupuesto)

    assert _salen(revision) == [(f"{CONTRALIGAS_DE} · {EDIFICIO[2]}", [ct2], True)]


def test_la_pantalla_de_revision_avisa_lo_que_sale_y_lo_que_queda_retirado(client, control):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    _juntar_las_contraligas(control, presupuesto)
    ct2 = concepto_de_la_cimentacion(1, CT2_25X35)
    administrador = crear_administrador()
    archivo = subir(administrador, obra, "contraligas.json.gz", _cambiado([], {ct2: losa(1, 1)}))
    client.force_login(administrador)

    pantalla = client.get(reverse("presupuesto:revisar", args=[archivo.pk]))

    aviso = elemento(pantalla.text, "[data-conceptos-que-salen]")
    # La del Edificio 2 no pierde ninguno: el título dice también que quedan retiradas.
    assert _texto(elemento(aviso, "#conceptos-que-salen")) == (
        "2 partidas de varios conceptos pierden conceptos o quedan retiradas"
    )
    del_1, del_2 = elementos(aviso, "[data-partida]")
    assert f"{CONTRALIGAS_DE} · {EDIFICIO[1]}" in del_1
    assert "Contraliga perimetral CT-2, 25x35" in elemento(del_1, "[data-salen]")
    assert "Vigente" in elemento(del_1, "[data-retirada]")
    assert f"{CONTRALIGAS_DE} · {EDIFICIO[2]}" in del_2
    assert "Queda retirada" in elemento(del_2, "[data-retirada]")
    # Dice cuáles perdió: los que el archivo ya no trae, en el orden de la vigente.
    assert _texto(elemento(del_2, "[data-ya-no-trae]")) == (
        "El archivo ya no trae: Contraliga perimetral CT-0, 25x40; Contraliga perimetral CT-0, "
        "25x35; Contraliga perimetral CT-2, 25x35; Contraliga perimetral CT-3, 25x40"
    )
    # La que sigue vigente no los nombra.
    assert elementos(del_1, "[data-ya-no-trae]") == []


def test_los_que_pasan_a_otro_agrupador_no_se_dicen_entre_los_que_el_archivo_ya_no_trae(
    client, control
):
    """Las dos partidas quedan retiradas: la del Edificio 1, porque sus cuatro pasan a su «LOSA
    N1»; la del 2, porque dos pasan a la suya y las otras dos ya no vienen."""
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    _juntar_las_contraligas(control, presupuesto)
    ct0_de_40, ct0_de_35, ct2, ct3 = _contraligas(2)
    archivo = con_cimentacion_y_losas(
        sin_conceptos=[ct0_de_35, ct3],
        movidos={c: losa(1, 1) for c in _contraligas(1)}
        | {c: losa(2, 1) for c in (ct0_de_40, ct2)},
    )
    administrador = crear_administrador()
    subido = subir(administrador, obra, "contraligas.json.gz", archivo)
    client.force_login(administrador)

    pantalla = client.get(reverse("presupuesto:revisar", args=[subido.pk]))

    aviso = elemento(pantalla.text, "[data-conceptos-que-salen]")
    del_1, del_2 = elementos(aviso, "[data-partida]")
    for renglon in (del_1, del_2):
        assert _texto(elemento(renglon, "[data-retirada]")) == "Queda retirada"
    assert _texto(elemento(del_1, "[data-salen]")) == (
        "Contraliga perimetral CT-0, 25x40; Contraliga perimetral CT-0, 25x35; "
        "Contraliga perimetral CT-2, 25x35; Contraliga perimetral CT-3, 25x40"
    )
    assert elementos(del_1, "[data-ya-no-trae]") == []
    # Control: de la del Edificio 2, los dos que de verdad faltan en el archivo.
    assert _texto(elemento(del_2, "[data-ya-no-trae]")) == (
        "El archivo ya no trae: Contraliga perimetral CT-0, 25x35; Contraliga perimetral CT-3, "
        "25x40"
    )


# La pantalla a la que llega quien publica: lo que la réplica en los lotes nuevos no pudo hacer,
# con los mismos avisos que la pantalla de partidas.


def _publicar_en_la_pantalla(client, obra, contenido: bytes):
    """Sube `contenido` y lo publica desde la pantalla de revisión, como el administrador que
    publica en las pruebas; devuelve la pantalla a la que llega."""
    administrador = administrador_que_publica()
    archivo = subir(administrador, obra, "replica.json.gz", contenido)
    client.force_login(administrador)
    return client.post(reverse("presupuesto:revisar", args=[archivo.pk]), {}, follow=True)


def test_quien_publica_ve_lo_que_no_caso_y_lo_que_ya_era_de_otra_partida_en_el_lote_nuevo(
    client, control
):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    losa_plana = renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, LOSA_PLANA))
    partidas.elegir(control, presupuesto, [losa_plana])  # el Edificio 1 queda de rama modelo
    ct2 = concepto_de_la_cimentacion(2, CT2_25X35)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, ct2)])
    _juntar_las_contraligas(control, presupuesto)

    # La versión nueva agrega el Edificio 3 sin losa plana ni CT-2, y le pasa la del Edificio 2,
    # que es partida.
    pantalla = _publicar_en_la_pantalla(
        client,
        obra,
        con_cimentacion_y_losas(
            3,
            sin_conceptos=[concepto_de_la_cimentacion(3, c) for c in (LOSA_PLANA, CT2_25X35)],
            movidos={ct2: cimentacion(3)},
        ),
    )

    assert pantalla.request["PATH_INFO"] == reverse(
        "presupuesto:presupuesto", args=[presupuesto.pk]
    )
    publicada, *de_la_replica = mensajes(pantalla.text)
    assert publicada.startswith(f"Versión 2 de {presupuesto} publicada: ")
    assert de_la_replica == [
        f"No casó: «{LOSA_PLANA_DE}» en «{EDIFICIO[3]}». Lo que haga falta se elige a mano en"
        " ese lote.",
        f"«{CT2_DE}» en «{EDIFICIO[3]}» ya es partida de control: la réplica de"
        f" «{CONTRALIGAS_DE}» queda sin él.",
    ]


def test_con_mas_de_cinco_avisos_de_cada_uno_quien_publica_solo_los_ve_contados(client, control):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=3)
    # El fierro de la «LOSA N1» del Edificio 1, que queda de rama modelo; en los Edificios 2 y 3,
    # las tres contraligas que no son la CT-0 de 25x40, cada una a mano.
    fierro = [renglon_de_opus(presupuesto, concepto_de_la_losa(1, 1, c)) for c in FIERRO]
    partidas.elegir(control, presupuesto, fierro)
    tres = CONTRALIGAS[1:]
    for edificio in (2, 3):
        a_mano = [concepto_de_la_cimentacion(edificio, c) for c in tres]
        partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in a_mano])
    _juntar_las_contraligas(control, presupuesto)

    # La versión nueva agrega los Edificios 4 y 5 sin fierro en su «LOSA N1» y sin esas tres
    # contraligas, y les pasa las del 2 y el 3, que son partida.
    nuevos = (4, 5)
    pantalla = _publicar_en_la_pantalla(
        client,
        obra,
        con_cimentacion_y_losas(
            5,
            sin_conceptos=[
                *(concepto_de_la_losa(e, 1, c) for e in nuevos for c in FIERRO),
                *(concepto_de_la_cimentacion(e, c) for e in nuevos for c in tres),
            ],
            movidos={
                concepto_de_la_cimentacion(de, c): cimentacion(a)
                for de, a in zip((2, 3), nuevos, strict=True)
                for c in tres
            },
        ),
    )

    publicada, *de_la_replica = mensajes(pantalla.text)
    assert publicada.startswith(f"Versión 2 de {presupuesto} publicada: ")
    assert de_la_replica == [
        "No casaron 6 réplicas, en 2 lotes. Lo que haga falta se elige a mano en esos lotes.",
        "6 conceptos ya son de otra partida en su lote, en 2 lotes: sus réplicas quedan sin ellos.",
    ]


@pytest.mark.parametrize(
    ("archivo", "avisos"),
    [
        # El Edificio 2 pierde su losa plana: su réplica queda retirada, no es un lote nuevo.
        (con_cimentacion_y_losas(sin_conceptos=[concepto_de_la_cimentacion(2, LOSA_PLANA)]), []),
        # El Edificio 3 trae todo: casan la losa plana y las cuatro contraligas.
        (con_cimentacion_y_losas(3), []),
        # Control: el mismo Edificio 3, sin su losa plana.
        (
            con_cimentacion_y_losas(3, sin_conceptos=[concepto_de_la_cimentacion(3, LOSA_PLANA)]),
            [
                f"No casó: «{LOSA_PLANA_DE}» en «{EDIFICIO[3]}». Lo que haga falta se elige a"
                " mano en ese lote."
            ],
        ),
    ],
    ids=["sin lotes nuevos", "todo casa en el lote nuevo", "una no casa en el lote nuevo"],
)
def test_sin_lotes_nuevos_o_si_todo_casa_quien_publica_no_ve_avisos_de_la_replica(
    client, control, archivo, avisos
):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    losa_plana = renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, LOSA_PLANA))
    partidas.elegir(control, presupuesto, [losa_plana])  # el Edificio 1 queda de rama modelo
    _juntar_las_contraligas(control, presupuesto)

    pantalla = _publicar_en_la_pantalla(client, obra, archivo)

    publicada, *de_la_replica = mensajes(pantalla.text)
    assert publicada.startswith(f"Versión 2 de {presupuesto} publicada: ")
    assert de_la_replica == avisos

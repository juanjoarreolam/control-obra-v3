"""El estado de cada partida vigente en su posición (spec #581, ticket #584): qué queda pendiente
para control de obra lo responde `vigente` sin armar el árbol ni leer todas las partidas del
presupuesto, y dice lo mismo que antes.

Las pruebas de caracterización (`_ESCENARIOS`) se vieron verdes contra el código de antes del
cambio, que lo decidía con el árbol (`partidas.pendientes`): fijan, por ID de Opus, cuáles quedan
pendientes en cada estado y qué lista «Por revisar», en la pantalla Partidas de control (los tres
de la revisión, «movida a otro lote, sin réplicas», «el último renglón de otra» y «tres, una
dentro de otra», entraron después: de los dos últimos responde `Arbol.anidadas`). En el
sintético, Edificio 1 = 20 (Muros 21, Cimentación 23), Edificio 2 = 10 (11, 13), Edificio 3 = 30
(31, 33); en `con_edificios`, «Muro PB» a «Muro N3» del Edificio n son 1000·n + 10 a + 40."""

import re
from collections import Counter

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto import partidas, versiones, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests import opus_sintetico
from presupuesto.tests.test_revision_por_causa import _sin_los_muros_del_1
from presupuesto.tests.utiles import (
    CT0_25X35,
    CT0_25X40,
    LOSA_PLANA,
    archivo_sintetico,
    arriba_de_los_lotes,
    con_control_de_obra,
    con_edificios,
    con_el_firme_en_su_edificio,
    concepto_de_la_cimentacion,
    muros_del_edificio_1_al_2,
    muros_dentro_de_la_cimentacion,
    pantalla_de_partidas,
    partida_de_opus,
    prototipo_de_cimentacion_y_losas,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
    rama_modelo_dentro_del_1,
    rama_modelo_rehecha,
    renglon_de_opus,
    subir_arriba_de_los_lotes,
    sucesor_sin_muro_n3,
)
from tests.consultas import Conteo, anotar_consultas, contar, partidas_leidas
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def control():
    return crear_usuario("control")


def _opus(partida: PartidaDeControl) -> int:
    """El ID de Opus de la partida: el de su renglón o, si es de varios conceptos, su agrupador."""
    return (partida.renglon or partida.agrupador).opus_id


def _elegidas(obra, control, *opus_ids):
    """El sintético con lotes y esas partidas elegidas en el Edificio 1, la rama modelo."""
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in opus_ids])
    return presupuesto


def _movida_sola(obra, control):
    """«Muros» del Edificio 1, de la rama modelo y con réplicas, pasa sola al Edificio 2."""
    presupuesto = _elegidas(obra, control, 23, 21)
    publicar_sintetico(obra, muros_del_edificio_1_al_2())
    return presupuesto


def _movida_sin_replicas(obra, control):
    """Como `_movida_sola`, pero a «Muros» se le quitaron antes sus réplicas: en el Edificio 2
    queda como una elegida ahí, sin nada que revisar."""
    presupuesto = _elegidas(obra, control, 23, 21)
    for replica in PartidaDeControl.objects.filter(renglon__opus_id__in=[11, 31]):
        partidas.quitar(control, replica)
    publicar_sintetico(obra, muros_del_edificio_1_al_2())
    return presupuesto


def _llego_con_su_lote(obra, control):
    """El Edificio 3, la rama modelo, entra con sus dos partidas al Edificio 1, que ya tiene las
    suyas (`rama_modelo_dentro_del_1`)."""
    return rama_modelo_dentro_del_1(obra, control)


def _de_mas(obra, control):
    """«Muro N1» del sucesor (3020) sale solo al Edificio 1 rehecho, que ya tiene la suya (51020):
    las dos quedan de más (como en `test_partidas_con_usos`)."""
    presupuesto = rama_modelo_rehecha(obra, control)
    publicar_sintetico(obra, con_edificios(4, rehechos=(1,), movidos={3020: 51000}))
    return presupuesto


def _la_clave_entro_a_la_rama(obra, control):
    """Se retira el Edificio 1, la rama modelo (lo sucede el 2), y vuelve sin su «Muro N1»
    (1020), la clave, que pasa al lote de la rama modelo, que ya tiene el suyo (como en
    `test_lote_que_vuelve`)."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    publicar_sintetico(obra, con_edificios(3, sin=(1,)))
    publicar_sintetico(obra, con_edificios(3, movidos={1020: 2000}))
    return presupuesto


def _fuera_de_los_lotes(obra, control):
    """La «Cimentación» del Edificio 1 (de la rama modelo) y la del 2 (su réplica) suben arriba de
    los lotes."""
    presupuesto = _elegidas(obra, control, 23, 21)
    publicar_sintetico(obra, arriba_de_los_lotes(23, 13))
    return presupuesto


def _dentro_de_otra(obra, control):
    """«Muros» del Edificio 1 entra a su «Cimentación»; las dos son partidas
    (`muros_dentro_de_la_cimentacion`)."""
    presupuesto = _elegidas(obra, control, 23, 21)
    publicar_sintetico(obra, muros_dentro_de_la_cimentacion())
    return presupuesto


def _el_ultimo_renglon_de_otra(obra, control):
    """El concepto de «Muros» del Edificio 1 (22) es partida por su cuenta, y «Muros» entra a la
    «Cimentación» (23), que también lo es: la partida es el último renglón de la que la contiene
    (su `orden` es el `fin` de la otra)."""
    presupuesto = _elegidas(obra, control, 23, 22)
    publicar_sintetico(obra, muros_dentro_de_la_cimentacion())
    return presupuesto


def _tres_una_dentro_de_otra(obra, control):
    """«Muros» del Edificio 1 (21) entra a su «Cimentación» (23) y «Muros» del Edificio 2 (11), su
    réplica, entra a «Muros» del 1: la más cercana que contiene a la del 2 es «Muros», no la
    «Cimentación»."""
    presupuesto = _elegidas(obra, control, 23, 21)
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        rid = renglon["RenglonDePresupuestoId"]
        if rid == 21:
            renglon.update(RenglonPadreId=23, Indice=2, Nivel=4)
        if rid == 11:
            renglon.update(RenglonPadreId=21, Indice=2, Nivel=5)
        if rid == 22:
            renglon.update(Nivel=5)
        if rid == 12:
            renglon.update(Nivel=6)
    publicar_sintetico(obra, archivo_sintetico(renglones=renglones))
    return presupuesto


def _el_lote_que_vuelve(obra, control):
    """Se retira el Edificio 1, la rama modelo, y vuelve con los mismos ID: sus partidas quedan de
    réplica, sin pendientes (como en `test_lote_que_vuelve`)."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    publicar_sintetico(obra, con_edificios(3, sin=(1,)))
    publicar_sintetico(obra, con_edificios(3))
    return presupuesto


# La de varios conceptos que abraza, en el preorden, a un concepto que es partida por su cuenta.
_ABRAZADA = concepto_de_la_cimentacion(1, LOSA_PLANA)
_ABRAZAN = [concepto_de_la_cimentacion(1, cual) for cual in (CT0_25X40, CT0_25X35)]


def _de_varios_conceptos_que_abraza_a_otra(obra, control):
    """La losa plana del Edificio 1 es partida, y las dos contraligas que la rodean en su
    cimentación, la CT-0 de 25x40 (antes) y la de 25x35 (después), se juntan en otra: las dos se
    replican en el Edificio 2."""
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, _ABRAZADA)])
    partidas.juntar(
        control, presupuesto, [renglon_de_opus(presupuesto, i) for i in _ABRAZAN], "Contraligas"
    )
    return presupuesto


# (escenario, las pendientes, unas vigentes que no lo están), por ID de Opus.
_ESCENARIOS = {
    "movida sola a otro lote": (_movida_sola, {21}, {23, 11, 31}),
    "movida a otro lote, sin réplicas": (_movida_sin_replicas, set(), {21, 23, 13}),
    "llegada con su lote a otro lote": (_llego_con_su_lote, {31, 33}, {21, 23, 11}),
    "de más en su posición": (_de_mas, {51020, 3020}, {4020, 51010}),
    "la clave que entró al lote de la rama modelo": (
        _la_clave_entro_a_la_rama,
        {1020},
        {2020, 3020, 1010},
    ),
    "fuera de los lotes, de la rama modelo y réplica": (_fuera_de_los_lotes, {23, 13}, {33, 21}),
    "dentro de otra, con su contenedora": (_dentro_de_otra, {21, 23}, {11, 13}),
    "el último renglón de otra": (_el_ultimo_renglon_de_otra, {22, 23}, {12, 13}),
    "tres, una dentro de otra": (_tres_una_dentro_de_otra, {11, 21, 23}, {13, 31}),
    "el lote que vuelve": (_el_lote_que_vuelve, set(), {1020, 2020}),
    "la posición sin partida en la rama modelo": (sucesor_sin_muro_n3, set(), {2040, 3030}),
    "la de varios conceptos que abraza a otra": (
        _de_varios_conceptos_que_abraza_a_otra,
        set(),
        {1100, _ABRAZADA},
    ),
}


@pytest.mark.parametrize(
    ("escenario", "esperadas", "no_pendientes"), _ESCENARIOS.values(), ids=_ESCENARIOS
)
def test_en_cada_estado_quedan_pendientes_las_mismas_partidas(
    control, escenario, esperadas, no_pendientes
):
    presupuesto = escenario(crear_obra(), control)
    vigentes = vigente.partidas(presupuesto)

    pendientes = vigente.pendientes(vigentes)

    assert {_opus(p) for p in vigentes if p.pk in pendientes} == esperadas
    # Control: las que no quedan pendientes siguen vigentes, así que se preguntó por ellas.
    assert no_pendientes <= {_opus(p) for p in vigentes if p.pk not in pendientes}


def _preguntas(vigentes: list[PartidaDeControl]) -> dict[str, list[PartidaDeControl]]:
    """Las preguntas por unas partidas, cada una con su nombre: las de cada lote (y las que quedaron
    fuera de los lotes), las de cada posición y cada partida sola."""
    por_lote: dict[int | None, list[PartidaDeControl]] = {}
    por_posicion: dict[int, list[PartidaDeControl]] = {}
    for partida in vigentes:
        por_lote.setdefault(partida.lote_id, []).append(partida)
        por_posicion.setdefault(vigente.clave_de_posicion(partida), []).append(partida)

    def nombre(que: str, suyas: list[PartidaDeControl]) -> str:
        return f"{que} {sorted(_opus(p) for p in suyas)}"

    return {
        **{nombre("del lote", suyas): suyas for suyas in por_lote.values()},
        **{nombre("de la posición", suyas): suyas for suyas in por_posicion.values()},
        **{nombre("sola", [p]): [p] for p in vigentes},
    }


def _llego_y_se_edita_en_otro_lote(obra, control):
    """Al 1 le falta «Cimentación» y al 2 «Muros»: lo sucede el 1, que recibe las del Edificio 3
    con su lote, y «Cimentación» se edita en la réplica del 2 (13). Que la clave (33) quedó de más
    lo dice una partida de otro lote (como en `test_posicion_sin_partida_en_la_rama`)."""
    return rama_modelo_dentro_del_1(obra, control, sin=(23, 11))


# Los doce estados y, con un lote retirado que sigue en la versión vigente, uno en que quién manda
# en una posición lo dice una partida de un lote por el que no se pregunta.
_POR_PARTIDAS = {
    **{nombre: (escenario, esperadas) for nombre, (escenario, esperadas, _) in _ESCENARIOS.items()},
    "llegada con su lote, se edita en otro lote": (_llego_y_se_edita_en_otro_lote, {31, 33}),
}


def _llego_con_su_lote_a_un_lote_sin_otra(obra, control):
    """`prototipo_de_cuatro_niveles` sin la réplica de «Muro N1» del Edificio 2 (2020: control de
    obra la quitó), tras una versión que mete el Edificio 3 dentro del 2: «Muro N1» del 3 (3020)
    llega a un lote sin otra de su posición, y los otros tres muros del 3, a uno que tiene la
    suya."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    partidas.quitar(control, partida_de_opus(2020))
    publicar_sintetico(obra, con_edificios(3, movidos={3000: 2000}))
    return presupuesto


def _el_firme_del_3_sin_lote(elegido_en: int):
    """El sintético con el Firme colgando directo de cada edificio (`con_el_firme_en_su_edificio`),
    elegido en el Edificio `elegido_en` (la rama modelo; 24 en el 1, 34 en el 3), con réplicas en
    los otros dos, tras la versión que sube el Edificio 3 arriba del nivel de lotificación: su
    Firme (34) llega con su lote y queda sin lote."""

    def escenario(obra, control):
        presupuesto = publicar_sintetico(
            obra, con_el_firme_en_su_edificio(), nivel_de_lotificacion=2
        ).presupuesto
        firme = {1: 24, 3: 34}[elegido_en]
        partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, firme)])
        publicar_sintetico(obra, con_el_firme_en_su_edificio(edificio_3_arriba=True))
        return presupuesto

    return escenario


def _la_del_2_al_1_y_la_del_1_arriba() -> bytes:
    """El sintético tras pasar en Opus la «Cimentación» del Edificio 2 (13, con su concepto 14) al
    Edificio 1 (20), como `_las_dos_al_edificio_2`, y subir la del 1 (23) arriba de los lotes."""
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] == 13:
            renglon.update(RenglonPadreId=20, Indice=renglon["Indice"] + 2)
    subir_arriba_de_los_lotes(renglones, 23)
    return archivo_sintetico(renglones=renglones)


def la_clave_sube_y_su_replica_entra_a_la_rama(obra, control):
    """«Muros» y «Cimentación» elegidas en el Edificio 1, la rama modelo, con réplicas en el 2 y en
    el 3, tras la versión que sube la «Cimentación» del 1 (23), la clave, arriba de los lotes y
    pasa la del 2 (13) al Edificio 1: manda la del 2, que está en la rama modelo."""
    presupuesto = _elegidas(obra, control, 23, 21)
    publicar_sintetico(obra, _la_del_2_al_1_y_la_del_1_arriba())
    return presupuesto


def la_clave_retirada_vuelve_arriba(obra, control):
    """«Muros» y «Cimentación» elegidas en el Edificio 1, la rama modelo, con réplicas en el 2 y en
    el 3: una versión retira «Muros» del 1 (21), la clave, y la siguiente la trae de vuelta, con su
    mismo ID, arriba de los lotes. Manda en su posición: la rama modelo no tiene otra de ella."""
    presupuesto = _elegidas(obra, control, 23, 21)
    publicar_sintetico(obra, _sin_los_muros_del_1())
    publicar_sintetico(obra, arriba_de_los_lotes(21))
    return presupuesto


_C = vigente.Causa
# Por qué quedó pendiente cada partida (`vigente.Causa`), por ID de Opus: en los doce estados y en
# los que separan las causas. Las de una dentro de otra van aparte: sin otra causa, no tienen.
_CAUSAS = {
    "movida sola a otro lote": (_movida_sola, {21: _C.SALIO_DE_LA_RAMA_MODELO}),
    "movida a otro lote, sin réplicas": (_movida_sin_replicas, {}),
    "llegada con su lote a otro lote": (
        _llego_con_su_lote,
        {33: _C.COMPARTE_LOTE, 31: _C.COMPARTE_LOTE},
    ),
    "de más en su posición": (_de_mas, {51020: _C.COMPARTE_LOTE, 3020: _C.COMPARTE_LOTE}),
    "la clave que entró al lote de la rama modelo": (
        _la_clave_entro_a_la_rama,
        {1020: _C.COMPARTE_LOTE},
    ),
    "fuera de los lotes, de la rama modelo y réplica": (
        _fuera_de_los_lotes,
        {23: _C.SALIO_DE_LA_RAMA_MODELO_SIN_LOTE, 13: _C.FUERA_DE_LOS_LOTES},
    ),
    "dentro de otra, con su contenedora": (_dentro_de_otra, {}),
    "el último renglón de otra": (_el_ultimo_renglon_de_otra, {}),
    "tres, una dentro de otra": (_tres_una_dentro_de_otra, {21: _C.COMPARTE_LOTE}),
    "el lote que vuelve": (_el_lote_que_vuelve, {}),
    "la posición sin partida en la rama modelo": (sucesor_sin_muro_n3, {}),
    "la de varios conceptos que abraza a otra": (_de_varios_conceptos_que_abraza_a_otra, {}),
    "llegada con su lote a un lote sin otra de su posición": (
        _llego_con_su_lote_a_un_lote_sin_otra,
        {
            3010: _C.COMPARTE_LOTE,
            3020: _C.LLEGO_CON_SU_LOTE,
            3030: _C.COMPARTE_LOTE,
            3040: _C.COMPARTE_LOTE,
        },
    ),
    # Las dos son claves que ya no mandan en el lote de la rama modelo; la «Cimentación» no tiene
    # ahí otra de su posición.
    "la clave que llegó con su lote al sucesor, sin otra de su posición": (
        _llego_y_se_edita_en_otro_lote,
        {33: _C.LLEGO_CON_SU_LOTE, 31: _C.COMPARTE_LOTE},
    ),
    "la réplica que llegó con su lote y quedó sin lote": (
        _el_firme_del_3_sin_lote(elegido_en=1),
        {34: _C.FUERA_DE_LOS_LOTES},
    ),
    # La que quedó sin lote salió de la rama modelo solo si manda en su posición (#729): la que
    # llegó con su lote no manda (manda la del sucesor, que tiene su réplica), ni la clave en cuyo
    # lugar entró al lote de la rama modelo otra de su posición: las dos quedaron fuera de los
    # lotes.
    "la de la rama modelo que llegó con su lote y quedó sin lote": (
        _el_firme_del_3_sin_lote(elegido_en=3),
        {34: _C.FUERA_DE_LOS_LOTES},
    ),
    "la clave que sube arriba de los lotes y otra de su posición entra a la rama modelo": (
        la_clave_sube_y_su_replica_entra_a_la_rama,
        {23: _C.FUERA_DE_LOS_LOTES},
    ),
    "la clave retirada que vuelve arriba de los lotes": (
        la_clave_retirada_vuelve_arriba,
        {21: _C.SALIO_DE_LA_RAMA_MODELO_SIN_LOTE},
    ),
}


@pytest.mark.parametrize(("escenario", "causas"), _CAUSAS.values(), ids=_CAUSAS)
def test_la_regla_dice_por_que_quedo_pendiente_cada_partida(control, escenario, causas):
    presupuesto = escenario(crear_obra(), control)
    vigentes = vigente.partidas(presupuesto)

    estado = vigente.estado_de_las_partidas(presupuesto)

    assert {_opus(p): causa for p, causa in estado.causas.items()} == causas
    # En el orden del árbol, y cada una queda pendiente.
    assert list(estado.causas) == [p for p in vigentes if p in estado.causas]
    assert {p.pk for p in estado.causas} <= estado.pendientes(vigentes)


@pytest.mark.parametrize(("escenario", "esperadas"), _POR_PARTIDAS.values(), ids=_POR_PARTIDAS)
def test_las_pendientes_de_unas_partidas_son_las_de_la_respuesta_completa(
    control, escenario, esperadas
):
    presupuesto = escenario(crear_obra(), control)
    vigentes = vigente.partidas(presupuesto)
    completa = vigente.estado_de_las_partidas(presupuesto)
    preguntas = _preguntas(vigentes)

    def en_opus(pks: set[int]) -> set[int]:
        return {_opus(p) for p in vigentes if p.pk in pks}

    respuestas = {cual: en_opus(vigente.pendientes(suyas)) for cual, suyas in preguntas.items()}

    assert respuestas == {
        cual: en_opus(completa.pendientes(suyas)) for cual, suyas in preguntas.items()
    }
    # Control: la respuesta completa es la de cada estado, y alguna pregunta trae una pendiente y
    # una que no lo está, así que la comparación no pasa con respuestas todas vacías o todas llenas.
    assert en_opus(completa.pendientes(vigentes)) == esperadas
    if esperadas:
        assert any(
            respuestas[cual] and len(respuestas[cual]) < len(suyas)
            for cual, suyas in preguntas.items()
        )


_LISTAS = (
    "[data-fuera-de-la-rama-modelo]",
    "[data-de-la-rama-sin-lote]",
    "[data-fuera-de-los-lotes]",
    "[data-comparten-lote]",
    "[data-llegaron-con-su-lote]",
    "[data-anidadas]",
    "[data-retiradas]",
    "[data-sin-partida-en-la-rama]",
)


def _listas(html: str) -> dict[str, list[tuple[int, str]]]:
    """Cada renglón de cada lista de «Por revisar», en orden: el ID de Opus de su
    partida y lo que dice (su nombre y su ubicación). Sin la lista, nada."""
    por_pk = {
        p.pk: _opus(p) for p in PartidaDeControl.objects.select_related("renglon", "agrupador")
    }

    def renglon(html_del_renglon: str) -> tuple[int, str]:
        pk = int(re.search(r'data-partida="(\d+)"', html_del_renglon).group(1))
        return por_pk[pk], texto(html_del_renglon)

    return {
        lista: [renglon(r) for r in elementos(elemento(html, lista), "[data-partida]")]
        for lista in _LISTAS
        if elementos(html, lista)
    }


(
    FUERA_DE_LA_RAMA,
    DE_LA_RAMA_SIN_LOTE,
    FUERA_DE_LOS_LOTES,
    COMPARTEN_LOTE,
    LLEGARON_CON_SU_LOTE,
    ANIDADAS,
    RETIRADAS,
    SIN_PARTIDA_EN_LA_RAMA,
) = _LISTAS
# Las retiradas del Edificio 1 rehecho con otros ID (`edificio_1_rehecho`).
_DEL_1_REHECHO = [
    (
        1000 + 10 * i,
        f"Muro {nivel} Entrega de Edificio 1 · {nivel} su agrupador ya no está retirada",
    )
    for i, nivel in enumerate(("PB", "N1", "N2", "N3"), start=1)
]
# Lo que listaba cada escenario antes del cambio. Desde #708, la llegada con su lote, las de más,
# la clave que entró al lote de la rama modelo y la de «Muros» de las tres una dentro de otra
# comparten lote con otra de su posición: dejaron la primera lista por la suya, con su «Quitar».
_PANTALLAS = {
    "movida sola a otro lote": {
        FUERA_DE_LA_RAMA: [(21, "Muros Entrega de Edificio 2 · Todo el edificio")],
    },
    "llegada con su lote a otro lote": {
        COMPARTEN_LOTE: [
            (33, "Cimentación Entrega de Edificio 1 · Todo el edificio Quitar"),
            (31, "Muros Entrega de Edificio 1 · Todo el edificio Quitar"),
        ],
    },
    "de más en su posición": {
        COMPARTEN_LOTE: [
            (51020, "Muro N1 Entrega de Edificio 1 · N1 Quitar"),
            (3020, "Muro N1 Entrega de Edificio 1 · N1 Quitar"),
        ],
        RETIRADAS: _DEL_1_REHECHO,
        SIN_PARTIDA_EN_LA_RAMA: [(51020, "Muro N1 Entrega de Edificio 1")],
    },
    "la clave que entró al lote de la rama modelo": {
        COMPARTEN_LOTE: [(1020, "Muro N1 Entrega de Edificio 2 · N1 Quitar")],
    },
    # La de la rama modelo, que manda en su posición, sale en su lista, sin «Quitar» (hasta #729,
    # entre las que salieron de la rama modelo, con «Sin área»); la réplica, entre las que quedaron
    # fuera de los lotes.
    "fuera de los lotes, de la rama modelo y réplica": {
        DE_LA_RAMA_SIN_LOTE: [(23, "Cimentación Fuera de los lotes")],
        FUERA_DE_LOS_LOTES: [(13, "Cimentación Fuera de los lotes Quitar")],
    },
    "dentro de otra, con su contenedora": {
        ANIDADAS: [(21, "Muros Entrega de Edificio 1 · Todo el edificio Cimentación")],
    },
    "movida a otro lote, sin réplicas": {},
    "el último renglón de otra": {
        ANIDADAS: [
            (22, "Muros › Muro de block Entrega de Edificio 1 · Todo el edificio Cimentación")
        ],
    },
    # Cada una con la más cercana que la contiene: la del Edificio 2, con «Muros», no con la
    # «Cimentación».
    "tres, una dentro de otra": {
        COMPARTEN_LOTE: [(21, "Muros Entrega de Edificio 1 · Todo el edificio Quitar")],
        ANIDADAS: [
            (21, "Muros Entrega de Edificio 1 · Todo el edificio Cimentación"),
            (11, "Muros Entrega de Edificio 1 · Todo el edificio Muros"),
        ],
    },
    "el lote que vuelve": {},
    "la posición sin partida en la rama modelo": {
        RETIRADAS: _DEL_1_REHECHO,
        SIN_PARTIDA_EN_LA_RAMA: [(2040, "Muro N3 Entrega de Edificio 2")],
    },
    "la de varios conceptos que abraza a otra": {},
}


@pytest.mark.parametrize(
    ("escenario", "listas"),
    [(_ESCENARIOS[nombre][0], listas) for nombre, listas in _PANTALLAS.items()],
    ids=list(_PANTALLAS),
)
def test_la_pantalla_de_partidas_lista_los_mismos_pendientes(client, escenario, listas):
    presupuesto, _ = con_control_de_obra(client, escenario)

    html = client.get(pantalla_de_partidas(presupuesto)).text

    assert _listas(html) == listas


def test_las_pendientes_de_un_lote_se_saben_sin_armar_el_arbol(control):
    """Con tres edificios y «Muros» dentro de la «Cimentación» del Edificio 1."""
    presupuesto = _dentro_de_otra(crear_obra(), control)
    muros, cimentacion = partida_de_opus(21), partida_de_opus(23)
    del_lote = [p for p in vigente.partidas(presupuesto) if p.lote_id == muros.lote_id]
    assert {_opus(p) for p in del_lote} == {21, 23}

    with anotar_consultas() as consultas:
        pendientes = vigente.pendientes(del_lote)

    assert pendientes == {muros.pk, cimentacion.pk}
    # Ni las vigentes de los otros dos edificios: solo lo que las de este lote necesitan.
    assert contar(consultas) == Conteo(arboles=0, lecturas=0)


def test_las_pendientes_de_un_lote_preguntan_cada_cosa_una_vez(control):
    """La versión vigente, los lotes retirados, la rama modelo y las partidas que deciden: ninguna
    consulta se repite (antes, la versión y los lotes retirados se preguntaban dos veces)."""
    presupuesto = _dentro_de_otra(crear_obra(), control)
    muros, cimentacion = partida_de_opus(21), partida_de_opus(23)
    del_lote = [p for p in vigente.partidas(presupuesto) if p.lote_id == muros.lote_id]

    with anotar_consultas() as consultas:
        pendientes = vigente.pendientes(del_lote)

    assert [sql for sql, n in Counter(c.sql for c in consultas).items() if n > 1] == []
    assert pendientes == {muros.pk, cimentacion.pk}  # control: respondió de la lectura acotada
    assert contar(consultas) == Conteo(arboles=0, lecturas=0)


def test_las_pendientes_de_todas_preguntan_cada_cosa_una_vez(control):
    """Preguntadas todas, lee todas: tampoco entonces se repite ninguna consulta (antes, la versión
    vigente se preguntaba otra vez para leerlas, y por eso el detalle de un contrato que pregunta
    por todas hacía una consulta más que el de uno que pregunta por unas)."""
    presupuesto = _dentro_de_otra(crear_obra(), control)
    muros, cimentacion = partida_de_opus(21), partida_de_opus(23)
    todas = vigente.partidas(presupuesto)

    with anotar_consultas() as consultas:
        pendientes = vigente.pendientes(todas)

    assert [sql for sql, n in Counter(c.sql for c in consultas).items() if n > 1] == []
    assert pendientes == {muros.pk, cimentacion.pk}
    assert contar(consultas) == Conteo(arboles=0, lecturas=1)  # control: leyó todas


def _muro_n1_movido_al_2(obra, control, muros_por_edificio: int):
    """`con_edificios(3)` con los primeros `muros_por_edificio` muros del Edificio 1 elegidos (la
    rama modelo, con sus réplicas en el 2 y el 3), tras mover en Opus su «Muro N1» (1020), la
    clave de su posición, al Edificio 2: sale de la rama modelo y queda pendiente."""
    presupuesto = publicar_sintetico(obra, con_edificios(3), nivel_de_lotificacion=2).presupuesto
    muros = [1000 + 10 * i for i in range(1, muros_por_edificio + 1)]
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in muros])
    publicar_sintetico(obra, con_edificios(3, movidos={1020: 2000}))
    return presupuesto


def test_una_posicion_en_todos_los_lotes_se_sabe_sin_leer_las_demas_partidas_de_cada_lote(control):
    leidas, cuantas = {}, {}
    for muros_por_edificio in (2, 4):
        obra = crear_obra(f"Con {muros_por_edificio} muros por edificio")
        presupuesto = _muro_n1_movido_al_2(obra, control, muros_por_edificio)
        vigentes = vigente.partidas(presupuesto)
        muro_n1 = [p for p in vigentes if _opus(p) % 1000 == 20]
        movido = next(p for p in muro_n1 if _opus(p) == 1020)
        assert len(muro_n1) == 3 and len({p.lote_id for p in muro_n1}) == 2

        with anotar_consultas() as consultas:
            pendientes = vigente.pendientes(muro_n1)

        # Control: la respuesta trae la que salió de la rama modelo y no las otras dos.
        assert pendientes == {movido.pk}
        assert contar(consultas) == Conteo(arboles=0, lecturas=0)
        leidas[muros_por_edificio] = partidas_leidas(consultas)
        cuantas[muros_por_edificio] = len(vigentes)

    # Con el doble de partidas en cada lote lee las mismas: las de la posición, no las de sus lotes.
    assert cuantas == {2: 6, 4: 12}
    assert leidas[4] == leidas[2]


def test_la_respuesta_ya_armada_se_vuelve_a_preguntar_sin_ir_a_la_base(control):
    presupuesto = _dentro_de_otra(crear_obra(), control)
    muros, otra = partida_de_opus(21), partida_de_opus(11)
    estado = vigente.estado_de_las_partidas(presupuesto)

    with CaptureQueriesContext(connection) as consultas:
        de_muros = estado.pendientes([muros])
        de_la_otra = estado.pendientes([otra.pk])

    assert len(consultas) == 0
    assert de_muros == {muros.pk}
    # Control: la «Muros» de otro edificio no queda pendiente.
    assert de_la_otra == set()


def test_una_dentro_de_otra_se_sabe_preguntando_solo_por_una_de_las_dos(control):
    _dentro_de_otra(crear_obra(), control)
    muros, cimentacion, otra = (partida_de_opus(i) for i in (21, 23, 13))

    assert vigente.pendientes([muros]) == {muros.pk}
    assert vigente.pendientes([cimentacion]) == {cimentacion.pk}
    # Control: la «Cimentación» de otro edificio, que no contiene a nadie, no.
    assert vigente.pendientes([otra]) == set()


def test_la_de_varios_conceptos_no_contiene_al_concepto_que_abrazan_los_suyos(control):
    presupuesto = _de_varios_conceptos_que_abraza_a_otra(crear_obra(), control)
    por_opus = {_opus(p): p for p in vigente.partidas(presupuesto)}
    juntada, abrazada = por_opus[1100], por_opus[_ABRAZADA]
    # Su lugar en el preorden sí abraza al de la otra.
    assert juntada.orden < abrazada.orden <= juntada.fin

    assert vigente.pendientes([juntada, abrazada]) == set()
    assert partidas.pendientes(presupuesto).anidadas == []


@pytest.mark.parametrize(
    "escenario",
    [
        _dentro_de_otra,
        _el_ultimo_renglon_de_otra,
        _tres_una_dentro_de_otra,
        _llego_con_su_lote,
        _de_varios_conceptos_que_abraza_a_otra,
    ],
    ids=[
        "dentro de otra",
        "el último renglón de otra",
        "tres, una dentro de otra",
        "llegada con su lote",
        "de varios conceptos que abraza a otra",
    ],
)
def test_una_dentro_de_otra_por_su_lugar_es_lo_que_dice_el_arbol_completo(control, escenario):
    presupuesto = escenario(crear_obra(), control)
    vigentes = vigente.partidas(presupuesto)
    ocupados = vigente.renglones_ocupados(vigentes)
    arbol = versiones.arbol_de(versiones.vigente_de(presupuesto))
    del_arbol = {
        ocupados[adentro]: ocupados[contenedora]
        for adentro, contenedora in arbol.anidadas(ocupados).items()
    }

    por_su_lugar = versiones.Arbol.anidadas_por_su_lugar(
        {p: (p.orden, p.fin) for p in vigentes},
        {p for p in vigentes if p.es_de_varios_conceptos},
    )

    assert list(por_su_lugar.items()) == list(del_arbol.items())

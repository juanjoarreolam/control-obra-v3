"""La revisión antes de publicar pone la partida de la rama modelo que quedará fuera de los lotes
y mandará en su posición entre las que quedan fuera de los lotes, en su propia parte, y no entre
las que salen de la rama modelo (spec #728, ticket #730); las demás que quedarán sin lote van en la
otra parte. Si la obra tiene abierto su saldo inicial de avance, la parte de la rama modelo lo
dice. Y «No tiene réplicas en los demás lotes» sale solo de la que no tendrá otra partida de su
posición: la del sucesor dice que su posición queda sin partida en la rama modelo.

Los datos: el sintético (`_muros_y_cimentacion`: «Muros» 21 y «Cimentación» 23 elegidas en el
Edificio 1, la rama modelo, con réplicas en el 2, 11 y 13, y en el 3, 31 y 33), el Firme colgando
directo de cada edificio (`con_el_firme_en_su_edificio`: 14, 24 y 34) y el sucesor
(`rama_modelo_rehecha`: cuatro edificios, la rama modelo en el Edificio 3, el 1 rehecho). La
fuente del saldo inicial se sustituye (`saldo_inicial_doble`): las pruebas de presupuesto no
pueden importar el avance; con el saldo abierto de verdad, en
`avance/tests/test_pantallas_del_saldo_inicial.py`."""

import re

import pytest

from presupuesto import partidas
from presupuesto.tests.test_estado_de_las_partidas import _la_del_2_al_1_y_la_del_1_arriba
from presupuesto.tests.test_pendientes_por_causa import (
    LISTAS_DE_PENDIENTES,
    SIN_PARTIDA_EN_LA_RAMA,
    _por_que,
)
from presupuesto.tests.test_replica_fuera_de_los_lotes import _pendientes, _revisar_y_publicar
from presupuesto.tests.test_revision_de_la_rama_modelo import (
    QUEDARA,
    _anunciadas,
    _cada_una_en_una_sola,
    _en_una_obra,
    _muro_n1_del_3_al_4,
    _muros_y_cimentacion,
    _pendientes_de,
    _porque,
    _sin_replicas,
)
from presupuesto.tests.test_revision_por_causa import QUEDA_FUERA, _sin_los_muros_del_1
from presupuesto.tests.utiles import (
    arriba_de_los_lotes,
    con_edificios,
    con_el_firme_en_su_edificio,
    muros_del_edificio_1_al_2,
    partida_de_opus,
    publicar_sintetico,
    rama_modelo_rehecha,
    renglon_de_opus,
    saldo_inicial_doble,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

# Las marcas de la revisión.
SALEN = "[data-fuera-de-la-rama-modelo]"
FUERA = "[data-fuera-de-los-lotes]"
DE_LA_RAMA = "[data-de-la-rama-sin-lote]"
DEMAS = "[data-demas-sin-lote]"
SIN_REPLICAS = "[data-sin-pendiente]"
SIN_PARTIDA = "[data-sin-partida-en-la-rama]"

ES_LA_DE_LA_RAMA = (
    "Es la partida de la rama modelo de su posición y su agrupador sube arriba del nivel de "
    "lotificación. No impide publicar: quedará pendiente para control de obra, que no la puede "
    "quitar sin llevarse su posición de todos los lotes; se resuelve con otra versión de Opus que "
    "regrese su agrupador a su lote. Mientras tanto su avance no se captura y su posición ya no se "
    "replica en los lotes nuevos. Lo que ya se le cargó conserva su lote."
)
SON_LAS_DE_LA_RAMA = (
    "Son las partidas de la rama modelo de su posición y sus agrupadores suben arriba del nivel de "
    "lotificación. No impide publicar: quedarán pendientes para control de obra, que no las puede "
    "quitar sin llevarse sus posiciones de todos los lotes; se resuelven con otra versión de Opus "
    "que regrese sus agrupadores a su lote. Mientras tanto su avance no se captura y sus "
    "posiciones ya no se replican en los lotes nuevos. Lo que ya se les cargó conserva su lote."
)
SALDO_DE_UNA = (
    "La obra tiene abierto su saldo inicial de avance: no se podrá cerrar hasta otra versión que "
    "la regrese a su lote."
)
SALDO_DE_DOS = (
    "La obra tiene abierto su saldo inicial de avance: no se podrá cerrar hasta otra versión que "
    "las regrese a su lote."
)
SIN_PARTIDA_EN_LA_RAMA_UNA = (
    "Su posición tiene partidas en otros lotes: al publicar queda sin partida en la rama modelo, "
    "se edita en el primer lote del árbol que la tenga y ya no se replica en los lotes nuevos, sin "
    "quedar pendiente para control de obra. Lo que ya se le cargó conserva su lote."
)
SIN_PARTIDA_EN_LA_RAMA_DOS = (
    "Sus posiciones tienen partidas en otros lotes: al publicar quedan sin partida en la rama "
    "modelo, se editan en el primer lote del árbol que las tenga y ya no se replican en los lotes "
    "nuevos, sin quedar pendientes para control de obra. Lo que ya se les cargó conserva su lote."
)
POSICION_SIN_PARTIDA_EN_LA_RAMA = (
    "1 posición sin partida en la rama modelo: se edita en su lote, el primero del árbol que la "
    "tiene, y no se replica en los lotes nuevos. Su avance se sigue capturando."
)


def _renglones(parte: str) -> list[str]:
    """Lo que dice cada renglón de la parte, en orden."""
    return [texto(r) for r in elementos(parte, "[data-partida]")]


def _pks(html: str) -> set[int]:
    return {int(pk) for pk in re.findall(r'data-partida="(-?\d+)"', html)}


def _revisar(client, escenario, contenido) -> tuple:
    """El presupuesto de `escenario` en una obra nueva y el HTML de revisar y publicar
    `contenido`."""
    presupuesto = _en_una_obra(escenario)
    return presupuesto, _revisar_y_publicar(client, presupuesto, contenido)


def _lo_cumple(client, presupuesto, revision) -> None:
    """Ninguna partida sale en dos partes, y lo anunciado es lo que «Por revisar» lista después."""
    _cada_una_en_una_sola(revision)
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto)


# --- La de la rama modelo que mandará, en su parte de «quedan fuera de los lotes» ----------------


def test_la_de_la_rama_modelo_que_sube_sale_en_su_parte_de_las_que_quedan_fuera(client):
    presupuesto, revision = _revisar(client, _muros_y_cimentacion, arriba_de_los_lotes(23))
    cimentacion = partida_de_opus(23)

    seccion = elemento(revision, FUERA)
    assert "1 partida de control queda fuera de los lotes" in texto(seccion)
    parte = elemento(seccion, DE_LA_RAMA)
    assert _porque(parte) == ES_LA_DE_LA_RAMA
    assert _renglones(parte) == ["Cimentación · Entrega de Edificio 1"]
    assert DEMAS.strip("[]") not in revision
    assert SALEN.strip("[]") not in revision
    assert "sale de la rama modelo" not in texto(revision)
    # Tras publicar, «Por revisar» la lista entre las de la rama modelo que quedaron fuera (#729).
    html = _pendientes(client, presupuesto)
    assert f'data-partida="{cimentacion.pk}"' in elemento(html, DE_LA_RAMA)
    _lo_cumple(client, presupuesto, revision)


def test_las_de_la_rama_modelo_que_suben_van_en_plural(client):
    presupuesto, revision = _revisar(client, _muros_y_cimentacion, arriba_de_los_lotes(21, 23))

    seccion = elemento(revision, FUERA)
    assert "2 partidas de control quedan fuera de los lotes" in texto(seccion)
    parte = elemento(seccion, DE_LA_RAMA)
    assert _porque(parte) == SON_LAS_DE_LA_RAMA
    assert sorted(_renglones(parte)) == [
        "Cimentación · Entrega de Edificio 1",
        "Muros · Entrega de Edificio 1",
    ]
    assert SALEN.strip("[]") not in revision
    _lo_cumple(client, presupuesto, revision)


def _retirada(obra, control):
    """El sintético tras la versión que retira «Muros» del Edificio 1 (21), la clave."""
    presupuesto = _muros_y_cimentacion(obra, control)
    publicar_sintetico(obra, _sin_los_muros_del_1())
    return presupuesto


def test_la_clave_retirada_que_vuelve_arriba_de_los_lotes_sale_en_la_parte_de_la_rama(client):
    """La siguiente versión trae «Muros» del 1 de vuelta, con su mismo ID, arriba de los lotes."""
    presupuesto, revision = _revisar(client, _retirada, arriba_de_los_lotes(21))
    muros = partida_de_opus(21)

    parte = elemento(elemento(revision, FUERA), DE_LA_RAMA)
    assert _renglones(parte) == ["Muros · Entrega de Edificio 1"]
    assert _porque(parte) == ES_LA_DE_LA_RAMA
    assert DEMAS.strip("[]") not in revision
    html = _pendientes(client, presupuesto)
    assert f'data-partida="{muros.pk}"' in elemento(html, DE_LA_RAMA)
    _lo_cumple(client, presupuesto, revision)


def test_la_que_pasa_a_otro_lote_sigue_saliendo_de_la_rama_modelo(client):
    """Control: «Muros» del 1 pasa al 2, con lote."""
    presupuesto, revision = _revisar(client, _muros_y_cimentacion, muros_del_edificio_1_al_2())

    seccion = elemento(revision, SALEN)
    assert "1 partida de control sale de la rama modelo" in texto(seccion)
    quedaran = elemento(seccion, "[data-quedaran-pendientes]")
    assert _renglones(quedaran) == ["Muros · Entrega de Edificio 1"]
    assert _porque(quedaran) == QUEDARA
    assert "queda fuera de los lotes" not in texto(revision)
    assert FUERA.strip("[]") not in revision
    _lo_cumple(client, presupuesto, revision)


# --- Las demás que quedarán sin lote, en la otra parte ------------------------------------------


def test_con_la_de_la_rama_y_su_replica_cada_una_va_en_su_parte(client):
    presupuesto, revision = _revisar(client, _muros_y_cimentacion, arriba_de_los_lotes(13, 23))
    del_1, del_2 = partida_de_opus(23), partida_de_opus(13)

    seccion = elemento(revision, FUERA)
    assert "2 partidas de control quedan fuera de los lotes" in texto(seccion)
    de_la_rama, demas = elemento(seccion, DE_LA_RAMA), elemento(seccion, DEMAS)
    assert _renglones(de_la_rama) == ["Cimentación · Entrega de Edificio 1"]
    assert _porque(demas) == QUEDA_FUERA
    assert _renglones(demas) == ["Cimentación · Entrega de Edificio 2"]
    assert _pks(de_la_rama) == {del_1.pk}
    assert _pks(demas) == {del_2.pk}
    assert SALEN.strip("[]") not in revision
    # Tras publicar: la del 1 entre las de la rama modelo, la del 2 entre las que quedaron fuera.
    html = _pendientes(client, presupuesto)
    assert _pks(elemento(html, DE_LA_RAMA)) == {del_1.pk}
    assert _pks(elemento(html, FUERA)) == {del_2.pk}
    _lo_cumple(client, presupuesto, revision)


def _sin_replicas_de_la_cimentacion(obra, control):
    """El sintético sin las réplicas de la «Cimentación» (13 y 33): control de obra las quitó."""
    presupuesto = _muros_y_cimentacion(obra, control)
    _sin_replicas(13, 33)
    return presupuesto


def test_la_de_la_rama_modelo_sin_replicas_va_con_las_demas(client):
    presupuesto, revision = _revisar(
        client, _sin_replicas_de_la_cimentacion, arriba_de_los_lotes(23)
    )
    cimentacion = partida_de_opus(23)

    seccion = elemento(revision, FUERA)
    assert "1 partida de control queda fuera de los lotes" in texto(seccion)
    demas = elemento(seccion, DEMAS)
    assert _renglones(demas) == ["Cimentación · Entrega de Edificio 1"]
    assert _porque(demas) == QUEDA_FUERA
    assert DE_LA_RAMA.strip("[]") not in revision
    assert "sale de la rama modelo" not in texto(revision)
    (fila,) = elementos(elemento(_pendientes(client, presupuesto), FUERA), "[data-partida]")
    assert f'data-partida="{cimentacion.pk}"' in fila
    assert "Quitar" in texto(fila)
    _lo_cumple(client, presupuesto, revision)


def test_la_clave_en_cuyo_lugar_entra_otra_a_la_rama_modelo_va_con_las_demas(client):
    """El archivo sube la «Cimentación» del 1 y pasa la del 2 al Edificio 1: la del 1 es la clave,
    pero no mandará, porque la del 2 quedará en la rama modelo. Con el saldo abierto, tampoco
    lleva la frase del saldo."""
    with saldo_inicial_doble(abierto=True):
        presupuesto, revision = _revisar(
            client, _muros_y_cimentacion, _la_del_2_al_1_y_la_del_1_arriba()
        )
    clave = partida_de_opus(23)

    seccion = elemento(revision, FUERA)
    assert "1 partida de control queda fuera de los lotes" in texto(seccion)
    demas = elemento(seccion, DEMAS)
    assert _renglones(demas) == ["Cimentación · Entrega de Edificio 1"]
    assert _porque(demas) == QUEDA_FUERA
    assert DE_LA_RAMA.strip("[]") not in revision
    assert "saldo inicial" not in texto(revision)
    assert "sale de la rama modelo" not in texto(revision)
    (fila,) = elementos(elemento(_pendientes(client, presupuesto), FUERA), "[data-partida]")
    assert f'data-partida="{clave.pk}"' in fila
    assert "Quitar" in texto(fila)
    _lo_cumple(client, presupuesto, revision)


def _el_firme_en_el_edificio_3(obra, control):
    """El sintético con el Firme colgando directo de cada edificio, elegido en el Edificio 3, la
    rama modelo, con réplicas en el 1 y el 2."""
    presupuesto = publicar_sintetico(
        obra, con_el_firme_en_su_edificio(), nivel_de_lotificacion=2
    ).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 34)])
    return presupuesto


def test_la_de_la_rama_modelo_que_llega_con_su_lote_va_con_las_demas(client):
    """El archivo sube el Edificio 3 arriba del nivel de lotificación: su Firme llega con su lote
    y queda sin lote, y la rama modelo pasa al Edificio 1."""
    presupuesto, revision = _revisar(
        client, _el_firme_en_el_edificio_3, con_el_firme_en_su_edificio(edificio_3_arriba=True)
    )
    firme = partida_de_opus(34)

    assert (
        "La rama modelo «Entrega de Edificio 3» sale de esta versión; pasa a «Entrega de "
        "Edificio 1»."
    ) in texto(elemento(revision, "[data-sucesion]"))
    demas = elemento(elemento(revision, FUERA), DEMAS)
    assert _renglones(demas) == [f"{firme.nombre} · Entrega de Edificio 3"]
    assert DE_LA_RAMA.strip("[]") not in revision
    assert SALEN.strip("[]") not in revision
    (fila,) = elementos(elemento(_pendientes(client, presupuesto), FUERA), "[data-partida]")
    assert f'data-partida="{firme.pk}"' in fila
    _lo_cumple(client, presupuesto, revision)


# --- El saldo inicial abierto ---------------------------------------------------------------------


def test_con_el_saldo_abierto_la_parte_de_la_rama_lo_dice(client):
    with saldo_inicial_doble(abierto=True):
        _, revision = _revisar(client, _muros_y_cimentacion, arriba_de_los_lotes(23))

    parte = elemento(revision, DE_LA_RAMA)
    assert _porque(parte) == f"{ES_LA_DE_LA_RAMA} {SALDO_DE_UNA}"


def test_con_el_saldo_abierto_dos_de_la_rama_lo_dicen_en_plural(client):
    with saldo_inicial_doble(abierto=True):
        _, revision = _revisar(client, _muros_y_cimentacion, arriba_de_los_lotes(21, 23))

    parte = elemento(revision, DE_LA_RAMA)
    assert _porque(parte) == f"{SON_LAS_DE_LA_RAMA} {SALDO_DE_DOS}"


@pytest.mark.parametrize("abierto", [False, None], ids=["saldo cerrado", "sin fuente"])
def test_sin_el_saldo_abierto_la_parte_de_la_rama_no_lo_dice(client, abierto):
    with saldo_inicial_doble(abierto=abierto):
        _, revision = _revisar(client, _muros_y_cimentacion, arriba_de_los_lotes(23))

    parte = elemento(revision, DE_LA_RAMA)
    assert _porque(parte) == ES_LA_DE_LA_RAMA
    assert "saldo inicial" not in texto(revision)


def test_con_el_saldo_abierto_la_replica_que_sube_no_lo_dice(client):
    """Se resuelve con «Quitar»."""
    with saldo_inicial_doble(abierto=True):
        _, revision = _revisar(client, _muros_y_cimentacion, arriba_de_los_lotes(13))

    demas = elemento(elemento(revision, FUERA), DEMAS)
    assert _porque(demas) == QUEDA_FUERA
    assert _renglones(demas) == ["Cimentación · Entrega de Edificio 2"]
    assert "saldo inicial" not in texto(revision)


def test_con_el_saldo_abierto_y_las_dos_la_frase_sale_una_vez_en_la_de_la_rama(client):
    with saldo_inicial_doble(abierto=True):
        _, revision = _revisar(client, _muros_y_cimentacion, arriba_de_los_lotes(13, 23))

    seccion = elemento(revision, FUERA)
    assert _porque(elemento(seccion, DE_LA_RAMA)) == f"{ES_LA_DE_LA_RAMA} {SALDO_DE_UNA}"
    assert _porque(elemento(seccion, DEMAS)) == QUEDA_FUERA
    assert texto(revision).count("saldo inicial") == 1


# --- «No tiene réplicas» solo cuando es verdad -------------------------------------------------


def _el_sucesor_sin(*quitadas: int):
    """El sucesor (la rama modelo en el Edificio 3) sin esas partidas del Edificio 4: control de
    obra las quitó."""

    def escenario(obra, control):
        presupuesto = rama_modelo_rehecha(obra, control)
        _sin_replicas(*quitadas)
        return presupuesto

    return escenario


def test_la_del_sucesor_que_sale_sin_quedar_pendiente_dice_que_su_posicion_queda_sin_partida(
    client,
):
    presupuesto, revision = _revisar(client, _el_sucesor_sin(4020), _muro_n1_del_3_al_4())
    del_3 = partida_de_opus(3020)

    seccion = elemento(revision, SALEN)
    assert "1 partida de control sale de la rama modelo" in texto(seccion)
    parte = elemento(seccion, SIN_PARTIDA)
    assert _porque(parte) == SIN_PARTIDA_EN_LA_RAMA_UNA
    assert _renglones(parte) == ["Muro N1 · Entrega de Edificio 3"]
    assert "No tiene réplicas en los demás lotes" not in texto(revision)
    assert SIN_REPLICAS.strip("[]") not in revision
    # Tras publicar, «Por revisar» lista su posición sin partida en la rama modelo, que se edita en
    # el Edificio 1, y ninguna lista de partidas pendientes la nombra.
    html = _pendientes(client, presupuesto)
    assert _por_que(html, SIN_PARTIDA_EN_LA_RAMA) == POSICION_SIN_PARTIDA_EN_LA_RAMA
    assert _renglones(elemento(html, SIN_PARTIDA_EN_LA_RAMA)) == ["Muro N1 Entrega de Edificio 1"]
    for lista in LISTAS_DE_PENDIENTES:
        for parte in elementos(html, lista):
            assert f'data-partida="{del_3.pk}"' not in parte, lista
    _lo_cumple(client, presupuesto, revision)


def test_dos_del_sucesor_que_salen_sin_quedar_pendientes_van_en_plural(client):
    presupuesto, revision = _revisar(
        client,
        _el_sucesor_sin(4020, 4030),
        con_edificios(4, rehechos=(1,), movidos={3020: 4000, 3030: 4000}),
    )

    seccion = elemento(revision, SALEN)
    assert "2 partidas de control salen de la rama modelo" in texto(seccion)
    parte = elemento(seccion, SIN_PARTIDA)
    assert _porque(parte) == SIN_PARTIDA_EN_LA_RAMA_DOS
    assert _renglones(parte) == [
        "Muro N1 · Entrega de Edificio 3",
        "Muro N2 · Entrega de Edificio 3",
    ]
    assert SIN_REPLICAS.strip("[]") not in revision
    _lo_cumple(client, presupuesto, revision)

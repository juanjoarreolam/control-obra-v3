"""«Por revisar» lista aparte la partida de la rama modelo que manda en su posición y una versión
dejó fuera de los lotes (spec #728, ticket #729): con su texto, «Fuera de los lotes» y sin «Quitar»,
porque quitarla se llevaría su posición de todos los lotes. La que quedó sin lote y no manda (la
clave en cuyo lugar manda otra, la que llegó con su lote) sigue en «quedaron fuera de los lotes»,
con su «Quitar», que quita solo esa. La causa la dice la regla (`vigente.Causa`, que fija
`test_estado_de_las_partidas`).

Los datos: el sintético (`_muros_y_cimentacion`: «Muros» 21 y «Cimentación» 23 elegidas en el
Edificio 1, la rama modelo, con réplicas en el 2, 11 y 13, y en el 3, 31 y 33) y el Firme colgando
directo de cada edificio (`con_el_firme_en_su_edificio`: 14, 24 y 34)."""

import pytest

from obras.tests.utiles import asignar, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests.test_estado_de_las_partidas import (
    la_clave_retirada_vuelve_arriba,
    la_clave_sube_y_su_replica_entra_a_la_rama,
)
from presupuesto.tests.test_pendientes_por_causa import (
    DE_LA_RAMA,
    FUERA,
    QUEDO_FUERA,
    QUEDO_FUERA_DE_LA_RAMA,
    SALIERON,
    SALIO,
    SIN_PARTIDA_EN_LA_RAMA,
    _con,
    _opus,
    _pendientes,
    _por_que,
    _quitar,
    _renglones,
)
from presupuesto.tests.test_revision_de_la_rama_modelo import _muros_y_cimentacion
from presupuesto.tests.utiles import (
    arriba_de_los_lotes,
    con_control_de_obra,
    con_el_firme_en_su_edificio,
    con_etiqueta,
    muros_del_edificio_1_al_2,
    pantalla_de_partidas,
    partida_de_opus,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.consultas import Conteo, anotar_consultas, contar
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db

QUEDARON_FUERA_DE_LA_RAMA = (
    "2 partidas de control de la rama modelo quedaron fuera de los lotes: una versión subió sus "
    "agrupadores arriba del nivel de lotificación, así que su avance no se captura mientras sigan "
    "así y sus posiciones ya no se replican en los lotes nuevos; lo capturado en su lote de antes "
    "se conserva. No se quitan aquí, porque quitarlas se llevaría sus posiciones de todos los "
    "lotes: se resuelven con otra versión de Opus que regrese sus agrupadores a su lote."
)


def _la_cimentacion_con_pb_arriba(obra, control):
    """El sintético con «Muros» y «Cimentación» elegidas en el Edificio 1, la «Cimentación» con la
    etiqueta «PB», tras la versión que la sube arriba de los lotes."""
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    muros, cimentacion = (renglon_de_opus(presupuesto, i) for i in (21, 23))
    partidas.elegir(control, presupuesto, [muros, cimentacion], etiquetas={cimentacion: "PB"})
    publicar_sintetico(obra, arriba_de_los_lotes(23))
    return presupuesto


def _sin_replicas_de_la_cimentacion_arriba(obra, control):
    """El sintético sin las réplicas de la «Cimentación» (13 y 33: control de obra las quitó), tras
    la versión que sube la del Edificio 1 arriba de los lotes."""
    presupuesto = _muros_y_cimentacion(obra, control)
    for opus_id in (13, 33):
        partidas.quitar(control, partida_de_opus(opus_id))
    publicar_sintetico(obra, arriba_de_los_lotes(23))
    return presupuesto


def _el_firme_pb_del_3_arriba(obra, control):
    """El sintético con el Firme colgando directo de cada edificio, elegido en el Edificio 3, la
    rama modelo, con la etiqueta «PB» y réplicas en el 1 y el 2, tras la versión que sube el
    Edificio 3 arriba del nivel de lotificación: su Firme llega con su lote y queda sin lote, y la
    rama modelo pasa al Edificio 1."""
    presupuesto = publicar_sintetico(
        obra, con_el_firme_en_su_edificio(), nivel_de_lotificacion=2
    ).presupuesto
    firme = renglon_de_opus(presupuesto, 34)
    partidas.elegir(control, presupuesto, [firme], etiquetas={firme: "PB"})
    publicar_sintetico(obra, con_el_firme_en_su_edificio(edificio_3_arriba=True))
    return presupuesto


def _quitar_en(client, presupuesto, partida) -> list[str]:
    """Los mensajes de quitar esa partida desde «Por revisar»."""
    respuesta = client.post(pantalla_de_partidas(presupuesto), {"quitar": partida.pk}, follow=True)
    return mensajes(respuesta.text)


# --- La de la rama modelo que manda, en su lista ------------------------------------------------


def test_la_de_la_rama_modelo_que_sube_arriba_de_los_lotes_sale_en_su_lista_sin_quitar(client):
    presupuesto, _ = con_control_de_obra(client, _con(arriba_de_los_lotes(23)))

    html = _pendientes(client, presupuesto)

    assert _por_que(html, DE_LA_RAMA) == QUEDO_FUERA_DE_LA_RAMA
    assert _renglones(html, DE_LA_RAMA) == [(23, "Cimentación Fuera de los lotes")]
    assert 'name="quitar"' not in elemento(html, DE_LA_RAMA)
    assert elementos(html, SALIERON) == []
    assert elementos(html, FUERA) == []
    assert "Sin área" not in texto(html)
    # Control: quien la ve es control de obra, que sí quita en las demás listas (la de la prueba
    # del cruce) y edita la rama modelo.
    rama = elemento(client.get(pantalla_de_partidas(presupuesto)).text, "[data-rama]")
    assert 'name="quitar"' in rama


def test_las_de_la_rama_modelo_que_suben_arriba_de_los_lotes_lo_dicen_en_plural(client):
    presupuesto, _ = con_control_de_obra(client, _con(arriba_de_los_lotes(21, 23)))

    html = _pendientes(client, presupuesto)

    assert _por_que(html, DE_LA_RAMA) == QUEDARON_FUERA_DE_LA_RAMA
    assert sorted(_renglones(html, DE_LA_RAMA)) == [
        (21, "Muros Fuera de los lotes"),
        (23, "Cimentación Fuera de los lotes"),
    ]
    assert 'name="quitar"' not in elemento(html, DE_LA_RAMA)
    assert elementos(html, SALIERON) == []
    assert elementos(html, FUERA) == []


def test_con_etiqueta_su_ubicacion_la_lleva(client):
    presupuesto, _ = con_control_de_obra(client, _la_cimentacion_con_pb_arriba)

    html = _pendientes(client, presupuesto)

    assert _renglones(html, DE_LA_RAMA) == [(23, "Cimentación Fuera de los lotes · PB")]


def test_la_clave_retirada_que_vuelve_arriba_de_los_lotes_sale_en_su_lista(client):
    """«Muros» del Edificio 1: una versión la retira y la siguiente la trae de vuelta, con su mismo
    ID, arriba de los lotes."""

    presupuesto, _ = con_control_de_obra(client, la_clave_retirada_vuelve_arriba)
    muros = partida_de_opus(21)
    assert muros in vigente.partidas(presupuesto)

    html = _pendientes(client, presupuesto)

    assert _por_que(html, DE_LA_RAMA) == QUEDO_FUERA_DE_LA_RAMA
    assert _renglones(html, DE_LA_RAMA) == [(21, "Muros Fuera de los lotes")]
    assert elementos(html, SALIERON) == []
    assert elementos(html, SIN_PARTIDA_EN_LA_RAMA) == []
    assert "1 posición sin partida en la rama modelo" not in texto(html)


def test_la_que_pasa_a_otro_lote_sigue_entre_las_que_salieron(client):
    presupuesto, _ = con_control_de_obra(client, _con(muros_del_edificio_1_al_2()))

    html = _pendientes(client, presupuesto)

    assert _por_que(html, SALIERON) == SALIO
    assert _renglones(html, SALIERON) == [(21, "Muros Entrega de Edificio 2 · Todo el edificio")]
    assert elementos(html, DE_LA_RAMA) == []


def _no_se_quita(nombre: str) -> str:
    return (
        f"No se puede quitar «{nombre}»: es de la rama modelo y quitarla se llevaría su posición "
        "de todos los lotes; se resuelve con otra versión de Opus que regrese su agrupador a su "
        "lote."
    )


@pytest.mark.parametrize(
    ("escenario", "opus_id", "nombre"),
    [
        (_con(arriba_de_los_lotes(23)), 23, "Cimentación"),
        (la_clave_retirada_vuelve_arriba, 21, "Muros"),
    ],
    ids=["la-que-sube", "la-clave-retirada-que-vuelve"],
)
def test_quitarla_con_un_envio_armado_se_rechaza_y_su_posicion_sigue_en_sus_lotes(
    client, escenario, opus_id, nombre
):
    """La pantalla no le pinta «Quitar», y `quitar` tampoco la quita: quien manda un envío
    armado (o una página de antes de la versión) no se lleva su posición de todos los lotes."""
    presupuesto, _ = con_control_de_obra(client, escenario)
    antes = sorted(_opus(p) for p in vigente.partidas(presupuesto))

    assert _quitar_en(client, presupuesto, partida_de_opus(opus_id)) == [_no_se_quita(nombre)]

    assert sorted(_opus(p) for p in vigente.partidas(presupuesto)) == antes
    assert opus_id in antes
    assert [i for i, _ in _renglones(_pendientes(client, presupuesto), DE_LA_RAMA)] == [opus_id]


def test_sin_replicas_la_que_sube_se_quita(client):
    """Control de la anterior: sin réplicas no está en la lista de la rama modelo, y se quita."""
    presupuesto, _ = con_control_de_obra(client, _sin_replicas_de_la_cimentacion_arriba)

    assert _quitar_en(client, presupuesto, partida_de_opus(23)) == ["Cimentación quitada."]

    assert sorted(_opus(p) for p in vigente.partidas(presupuesto)) == [11, 21, 31]


# --- Las que no mandan, entre las que quedaron fuera, con su «Quitar» ---------------------------


def test_con_la_de_la_rama_y_su_replica_fuera_cada_una_va_en_su_lista(client):
    presupuesto, _ = con_control_de_obra(client, _con(arriba_de_los_lotes(23, 13)))
    del_2 = partida_de_opus(13)

    html = _pendientes(client, presupuesto)

    assert _por_que(html, DE_LA_RAMA) == QUEDO_FUERA_DE_LA_RAMA
    assert _renglones(html, DE_LA_RAMA) == [(23, "Cimentación Fuera de los lotes")]
    assert _por_que(html, FUERA) == QUEDO_FUERA
    assert _renglones(html, FUERA) == [(13, "Cimentación Fuera de los lotes Quitar")]
    assert _quitar(elemento(html, FUERA)) == [False]

    assert _quitar_en(client, presupuesto, del_2) == ["Cimentación quitada."]

    assert sorted(_opus(p) for p in vigente.partidas(presupuesto)) == [11, 21, 23, 31, 33]
    despues = _pendientes(client, presupuesto)
    assert _renglones(despues, DE_LA_RAMA) == [(23, "Cimentación Fuera de los lotes")]
    assert elementos(despues, FUERA) == []
    assert partida_de_opus(33).lote.nombre == "Entrega de Edificio 3"


def test_con_etiqueta_la_replica_que_quedo_fuera_la_lleva_tras_fuera_de_los_lotes(client):
    """En «quedaron fuera de los lotes», la «Cimentación» del Edificio 2, una réplica, con «PB»
    (ticket #817)."""
    presupuesto, _ = con_control_de_obra(client, _con(arriba_de_los_lotes(23, 13)))
    con_etiqueta(partida_de_opus(13), "PB")

    html = _pendientes(client, presupuesto)

    assert _renglones(html, FUERA) == [(13, "Cimentación Fuera de los lotes · PB Quitar")]
    # Control: la del Edificio 1, sin etiqueta, sigue en la suya sin rótulo.
    assert _renglones(html, DE_LA_RAMA) == [(23, "Cimentación Fuera de los lotes")]


def test_sin_replicas_la_que_sube_sigue_entre_las_que_quedaron_fuera(client):
    presupuesto, _ = con_control_de_obra(client, _sin_replicas_de_la_cimentacion_arriba)

    html = _pendientes(client, presupuesto)

    assert _por_que(html, FUERA) == QUEDO_FUERA
    assert _renglones(html, FUERA) == [(23, "Cimentación Fuera de los lotes Quitar")]
    assert elementos(html, DE_LA_RAMA) == []


def test_la_clave_en_cuyo_lugar_manda_la_que_entra_a_la_rama_modelo_se_quita_sola(client):
    """Lo que decide es si manda, no si es la clave ni si llegó con su lote."""
    presupuesto, _ = con_control_de_obra(client, la_clave_sube_y_su_replica_entra_a_la_rama)
    clave, del_2 = partida_de_opus(23), partida_de_opus(13)
    la_rama = vigente.rama_modelo(presupuesto)
    assert la_rama.manda(del_2) and not la_rama.manda(clave)
    assert del_2.lote.nombre == "Entrega de Edificio 1"

    html = _pendientes(client, presupuesto)

    assert _por_que(html, FUERA) == QUEDO_FUERA
    assert _renglones(html, FUERA) == [(23, "Cimentación Fuera de los lotes Quitar")]
    assert elementos(html, DE_LA_RAMA) == []
    assert elementos(html, SALIERON) == []

    assert _quitar_en(client, presupuesto, clave) == ["Cimentación quitada."]

    assert sorted(_opus(p) for p in vigente.partidas(presupuesto)) == [11, 13, 21, 31, 33]
    assert partida_de_opus(13).lote.nombre == "Entrega de Edificio 1"
    assert partida_de_opus(33).lote.nombre == "Entrega de Edificio 3"


def test_la_de_la_rama_modelo_que_llega_con_su_lote_y_queda_sin_lote_se_quita_sola(client):
    presupuesto, _ = con_control_de_obra(client, _el_firme_pb_del_3_arriba)
    firme_del_3, firme_del_1 = partida_de_opus(34), partida_de_opus(24)
    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 20

    html = _pendientes(client, presupuesto)

    assert _por_que(html, FUERA) == QUEDO_FUERA
    assert _renglones(html, FUERA) == [(34, f"{firme_del_3.nombre} Fuera de los lotes · PB Quitar")]
    assert elementos(html, DE_LA_RAMA) == []
    assert elementos(html, SALIERON) == []

    assert _quitar_en(client, presupuesto, firme_del_3) == [f"{firme_del_3.nombre} quitada."]

    assert sorted(_opus(p) for p in vigente.partidas(presupuesto)) == [14, 24]
    # El del 1 sigue mandando (ahora es la clave de la posición) y el del 2 sigue.
    assert vigente.rama_modelo(presupuesto).manda(partida_de_opus(24))
    assert partida_de_opus(24).pk == firme_del_1.pk


# --- Quien solo ve, y lo que se lee ---------------------------------------------------------------


def test_el_residente_lee_las_dos_listas_sin_quitar_y_control_de_obra_quita_solo_en_una(client):
    presupuesto, _ = con_control_de_obra(client, _con(arriba_de_los_lotes(23, 13)))
    residente = crear_usuario("residente")
    asignar(residente, "residente", presupuesto.obra)

    control = _pendientes(client, presupuesto)
    client.force_login(residente)
    html = _pendientes(client, presupuesto)

    assert _por_que(html, DE_LA_RAMA) == QUEDO_FUERA_DE_LA_RAMA
    assert _renglones(html, DE_LA_RAMA) == [(23, "Cimentación Fuera de los lotes")]
    assert _por_que(html, FUERA) == QUEDO_FUERA
    assert _renglones(html, FUERA) == [(13, "Cimentación Fuera de los lotes")]
    assert 'name="quitar"' not in html
    # Control de obra, en la misma pantalla, ve «Quitar» solo en la de la del 2.
    assert _quitar(elemento(control, FUERA)) == [False]
    assert 'name="quitar"' not in elemento(control, DE_LA_RAMA)


# Abrir «Por revisar» con la «Cimentación» del 1 fuera, antes del cambio (#729): 42 consultas, 43
# desde la liga «Por pagar a contratistas» de General (#909), que cuenta toda página con menú, 44
# desde la de «Pagos» (#41), otra vez 43 desde que control de obra perdió «Ver pagos» (#46): sin
# «Ver pagos» ni «Registrar pagos» en ninguna obra, la liga «Pagos» ya no pregunta a la base; y 42
# desde que la pantalla sin `?lote=` no lo busca (`cuentas.enviados.elegido`, revisión del 9 dic);
# y 41 desde que los ajustes y los conteos por autorizar son del almacén (#215): «Pendientes» ya no
# lee aparte en qué obras puede autorizarlos, lo pregunta en su misma consulta.
CONSULTAS_ANTES = 41


def test_abrir_pendientes_con_la_de_la_rama_fuera_no_lee_mas(client):
    """Las cuentas se tomaron antes del cambio (#729), con la «Cimentación» entre las que salieron
    de la rama modelo."""
    presupuesto, _ = con_control_de_obra(client, _con(arriba_de_los_lotes(23)))

    with anotar_consultas() as consultas:
        html = client.get(pantalla_de_partidas(presupuesto)).text

    assert (len(consultas), contar(consultas)) == (CONSULTAS_ANTES, Conteo(arboles=1, lecturas=1))
    # Control: la pantalla sí la lista, en la suya.
    assert "Cimentación" in texto(elemento(html, DE_LA_RAMA))


def test_la_lista_nueva_cuenta_como_pendiente():
    assert partidas.Pendientes(de_la_rama_sin_lote=[object()])
    assert not partidas.Pendientes()

"""«Por revisar» dice por qué quedó pendiente cada partida (spec #707, ticket #708): además de las
que salieron de la rama modelo, las de ella que quedaron fuera de los lotes (#729, con sus pruebas
en `test_pendientes_de_la_rama_sin_lote`), las demás que quedaron fuera y las de una dentro de otra,
cada una en su lista, las que comparten lote con otra de su posición y las que llegaron con su lote
a otro, con la liga a su renglón en el árbol de su lote y su «Quitar». Qué queda pendiente no
cambia; la causa la dice la regla (`vigente.Causa`, que fija `test_estado_de_las_partidas`).

Los datos: el prototipo (`prototipo_de_cuatro_niveles`: tres edificios con «Muro PB» a «Muro N3»,
1000·n + 10 a + 40, cada uno con su m2 de muro en el renglón siguiente, elegidos en el Edificio 1,
la rama modelo, con réplicas en el 2 y en el 3) y el sintético (`_muros_y_cimentacion`: «Muros»
21 y «Cimentación» 23 elegidas en el Edificio 1, con réplicas en el 2, 11 y 13, y en el 3, 31 y
33)."""

import re
from html import unescape

import pytest

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl, Renglon
from presupuesto.tests import opus_sintetico
from presupuesto.tests.test_estado_de_las_partidas import _el_firme_del_3_sin_lote
from presupuesto.tests.test_revision_de_la_rama_modelo import _muros_y_cimentacion
from presupuesto.tests.utiles import (
    archivo_sintetico,
    arriba_de_los_lotes,
    con_control_de_obra,
    con_edificios,
    edificio_3_dentro_del_1,
    muros_del_edificio_1_al_2,
    muros_dentro_de_la_cimentacion,
    pantalla_de_partidas,
    partida_de_opus,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
    rama_modelo_dentro_del_1,
    renglon_de_opus,
    usos_dobles,
)
from tests.consultas import Conteo, anotar_consultas, contar
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def control():
    return crear_usuario("control")


SALIERON = "[data-fuera-de-la-rama-modelo]"
DE_LA_RAMA = "[data-de-la-rama-sin-lote]"
FUERA = "[data-fuera-de-los-lotes]"
COMPARTEN = "[data-comparten-lote]"
LLEGARON = "[data-llegaron-con-su-lote]"
ANIDADAS = "[data-anidadas]"
SIN_PARTIDA_EN_LA_RAMA = "[data-sin-partida-en-la-rama]"
# Las listas de partidas pendientes; la de las posiciones sin partida en la rama modelo solo avisa.
LISTAS_DE_PENDIENTES = (SALIERON, DE_LA_RAMA, FUERA, COMPARTEN, LLEGARON, ANIDADAS)

COMPARTE = (
    "1 partida de control comparte lote con otra de su posición: una versión dejó dos partidas de "
    "la misma posición en un mismo lote, así que su avance no se captura ni se programa mientras "
    "siga así; lo que ya se le cargó conserva su lote. Quita la que sobra: quitar una de esta "
    "lista quita solo esa."
)
COMPARTEN_LAS = (
    "{} partidas de control comparten lote con otra de su posición: una versión dejó dos "
    "partidas de la misma posición en un mismo lote, así que su avance no se captura ni se "
    "programa mientras sigan así; lo que ya se les cargó conserva su lote. Quita la que sobra: "
    "quitar una de esta lista quita solo esa."
)
LLEGO = (
    "1 partida de control llegó con su lote a otro: una versión metió su lote dentro de otro lote "
    "y su posición tiene partidas en otros lotes, así que su avance no se captura ni se programa "
    "mientras siga así; lo que ya se le cargó conserva su lote. Decide si se queda así o si la "
    "quitas: quitarla quita solo esa."
)
LLEGARON_LAS = (
    "{} partidas de control llegaron con su lote a otro: una versión metió su lote dentro de otro "
    "lote y su posición tiene partidas en otros lotes, así que su avance no se captura ni se "
    "programa mientras sigan así; lo que ya se les cargó conserva su lote. Decide si se quedan así "
    "o si las quitas: quitar una quita solo esa."
)
SALIO = (
    "1 partida de control salió de la rama modelo: una versión movió su agrupador a otro lote y ya "
    "no se replica en los lotes nuevos. Sigue pendiente hasta que otra versión de Opus regrese su "
    "agrupador a la rama modelo. Quitarla, en las partidas de su lote, quita también su posición "
    "de todos los lotes si es la que manda en ella, y hay que elegirla otra vez."
)
QUEDO_FUERA_DE_LA_RAMA = (
    "1 partida de control de la rama modelo quedó fuera de los lotes: una versión subió su "
    "agrupador arriba del nivel de lotificación, así que su avance no se captura mientras siga así "
    "y su posición ya no se replica en los lotes nuevos; lo capturado en su lote de antes se "
    "conserva. No se quita aquí, porque quitarla se llevaría su posición de todos los lotes: se "
    "resuelve con otra versión de Opus que regrese su agrupador a su lote."
)
QUEDO_FUERA = (
    "1 partida de control quedó fuera de los lotes: una versión subió su agrupador arriba del "
    "nivel de lotificación, así que su avance no se captura mientras siga así; lo capturado en su "
    "lote de antes se conserva. Decide si se queda así o si la quitas."
)
QUEDO_DENTRO = (
    "1 partida de control quedó dentro de otra: una versión movió su agrupador. Mientras siga así, "
    "sus conceptos cuentan solo en la de adentro y el saldo por requisitar no los ofrece dos "
    "veces. Quita una de las dos."
)


def _opus(partida: PartidaDeControl) -> int:
    return (partida.renglon or partida.agrupador).opus_id


def _pendientes(client, presupuesto, lote=None) -> str:
    """La sección «Por revisar» de Partidas de control, como quien tenga la sesión."""
    return elemento(client.get(pantalla_de_partidas(presupuesto, lote)).text, "[data-pendientes]")


def _por_que(html: str, lista: str) -> str:
    """El párrafo que encabeza la lista (su marca, `[data-cuantas-…]`), como se lee."""
    return texto(elemento(html, lista.replace("[data-", "[data-cuantas-")))


def _renglones(html: str, lista: str) -> list[tuple[int, str]]:
    """Cada renglón de la lista, en orden: el ID de Opus de su partida y lo que dice."""
    por_pk = {
        p.pk: _opus(p) for p in PartidaDeControl.objects.select_related("renglon", "agrupador")
    }
    return [
        (por_pk[int(re.search(r'data-partida="(\d+)"', renglon).group(1))], texto(renglon))
        for renglon in elementos(elemento(html, lista), "[data-partida]")
    ]


def _enlace(html: str, lista: str, partida: PartidaDeControl) -> str:
    """La liga de la ubicación del renglón de esa partida en la lista."""
    renglon = elemento(elemento(html, lista), f"[data-partida={partida.pk}]")
    (enlace,) = re.findall(r'href="([^"]*)"', elemento(renglon, "[data-ubicacion]"))
    return unescape(enlace)


def _quitar(renglon: str) -> list[bool]:
    """De cada «Quitar» del renglón, si sale desactivado."""
    botones = re.findall(r'<button[^>]*name="quitar"[^>]*>', renglon)
    return [bool(re.search(r"\bdisabled\b", b)) for b in botones]


def _sin_partida_en(html: str, lote) -> tuple[str, list[int]]:
    """Del lote, en los conceptos sin partida de «Por revisar»: cuántos dice que tiene y los ID de
    Opus de sus conceptos."""
    del_lote = elemento(html, f"[data-lote-sin-partida={lote.pk}]")
    renglones = re.findall(r'data-concepto-sin-partida="(\d+)"', del_lote)
    ids = sorted(Renglon.objects.filter(pk__in=renglones).values_list("opus_id", flat=True))
    return texto(elemento(del_lote, "[data-cuenta-del-lote]")), ids


def _muro_n1_del_2_al(edificio: int):
    """El prototipo tras la versión que pasa «Muro N1» del Edificio 2 (2020) al `edificio`, que
    tiene el suyo, al final de él."""

    def escenario(obra, control):
        presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
        publicar_sintetico(obra, con_edificios(3, movidos={2020: 1000 * edificio}))
        return presupuesto

    return escenario


def _el_3_dentro_del_2(*quitadas: int):
    """El prototipo sin las réplicas `quitadas` del Edificio 2 (control de obra las quitó), tras la
    versión que mete el Edificio 3 dentro del 2, al final de él."""

    def escenario(obra, control):
        presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
        for opus_id in quitadas:
            partidas.quitar(control, partida_de_opus(opus_id))
        publicar_sintetico(obra, con_edificios(3, movidos={3000: 2000}))
        return presupuesto

    return escenario


def _el_3_dentro_del_2_sin_sus_muros(obra, control):
    """El prototipo con el Edificio 2 sin muros (`formas={2: ()}`), tras la versión que mete el
    Edificio 3 dentro del 2, al final de él: sus cuatro muros llegan con su lote a uno sin otra de
    su posición, y nada más queda pendiente."""
    sin_muros = {2: ()}
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3, formas=sin_muros)
    publicar_sintetico(obra, con_edificios(3, formas=sin_muros, movidos={3000: 2000}))
    return presupuesto


def _sin_el_edificio_1_con_sus_muros_arriba() -> bytes:
    """El sintético tras subir en Opus «Muros» del Edificio 1 (21, con su concepto 22) a
    «Presupuesto», arriba de los lotes, y quitar lo demás del Edificio 1 (20, «Cimentación» 23 y su
    concepto 24): el lote de la rama modelo se retira."""
    renglones = opus_sintetico.renglones()
    (cimentacion,) = [r for r in renglones if r["RenglonDePresupuestoId"] == 23]
    renglones = [r for r in renglones if r["RenglonDePresupuestoId"] not in (20, 23, 24)]
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] == 21:
            renglon.update(RenglonPadreId=2, Indice=0, Nivel=1)
        if renglon["RenglonDePresupuestoId"] == 22:
            renglon.update(Nivel=2)
    proyecto = opus_sintetico.tablas().proyecto
    return archivo_sintetico(
        renglones=renglones,
        proyecto={**proyecto, "ImporteTotal": proyecto["ImporteTotal"] - cimentacion["Total"]},
    )


def _la_rama_modelo_sin_lote(obra, control):
    """El sintético sin las réplicas de «Cimentación» (13 y 33), tras subir «Muros» del Edificio 1
    (21), la clave, arriba de los lotes, y tras la versión que retira el Edificio 1: ningún lote
    tiene réplicas de lo que se editaba en él, así que la rama modelo queda sin lote, y «Muros»
    sigue sin lote, con sus réplicas en el 2 y en el 3."""
    presupuesto = _muros_y_cimentacion(obra, control)
    for opus_id in (13, 33):
        partidas.quitar(control, partida_de_opus(opus_id))
    publicar_sintetico(obra, arriba_de_los_lotes(21))
    publicar_sintetico(obra, _sin_el_edificio_1_con_sus_muros_arriba())
    return presupuesto


def _con(contenido):
    """El sintético tras publicar `contenido` (los bytes del archivo)."""

    def escenario(obra, control):
        presupuesto = _muros_y_cimentacion(obra, control)
        publicar_sintetico(obra, contenido)
        return presupuesto

    return escenario


# --- Dos de una posición en un mismo lote ------------------------------------------------------


def test_las_dos_de_una_posicion_en_un_lote_salen_en_su_lista_y_no_entre_las_que_salieron(client):
    presupuesto, _ = con_control_de_obra(client, _muro_n1_del_2_al(3))

    html = _pendientes(client, presupuesto)

    assert _por_que(html, COMPARTEN) == COMPARTEN_LAS.format(2)
    # Primero el del 3, después el que llegó del 2.
    assert _renglones(html, COMPARTEN) == [
        (3020, "Muro N1 Entrega de Edificio 3 · N1 Quitar"),
        (2020, "Muro N1 Entrega de Edificio 3 · N1 Quitar"),
    ]
    assert elementos(html, SALIERON) == []


def test_la_clave_que_comparte_el_lote_de_la_rama_modelo_sale_sola_en_esa_lista(client):
    presupuesto, _ = con_control_de_obra(client, _muro_n1_del_2_al(1))

    html = _pendientes(client, presupuesto)

    assert _por_que(html, COMPARTEN) == COMPARTE
    assert _renglones(html, COMPARTEN) == [(1020, "Muro N1 Entrega de Edificio 1 · N1 Quitar")]
    # Control: el que llegó del 2 no sale, porque manda en su posición.
    assert f'data-partida="{partida_de_opus(2020).pk}"' not in html
    assert vigente.rama_modelo(presupuesto).manda(partida_de_opus(2020))


def test_las_que_llegan_con_su_lote_al_que_tiene_las_suyas_comparten_lote(client):
    presupuesto, _ = con_control_de_obra(client, _con(edificio_3_dentro_del_1()))

    html = _pendientes(client, presupuesto)

    assert _por_que(html, COMPARTEN) == COMPARTEN_LAS.format(2)
    assert _renglones(html, COMPARTEN) == [
        (33, "Cimentación Entrega de Edificio 1 · Todo el edificio Quitar"),
        (31, "Muros Entrega de Edificio 1 · Todo el edificio Quitar"),
    ]
    # Control: las del Edificio 1 no salen.
    for opus_id in (21, 23):
        assert f'data-partida="{partida_de_opus(opus_id).pk}"' not in html
    assert elementos(html, SALIERON) == []


# --- Llegó con su lote a otro ------------------------------------------------------------------


def test_la_que_llega_con_su_lote_a_uno_sin_otra_de_su_posicion_sale_en_su_lista(client):
    presupuesto, _ = con_control_de_obra(client, _el_3_dentro_del_2(2020))

    html = _pendientes(client, presupuesto)

    assert _por_que(html, LLEGARON) == LLEGO
    assert _renglones(html, LLEGARON) == [(3020, "Muro N1 Entrega de Edificio 2 · N1 Quitar")]
    # Las demás que llegaron del 3, en la misma pantalla, comparten lote con las del 2.
    assert _por_que(html, COMPARTEN) == COMPARTEN_LAS.format(3)
    assert _renglones(html, COMPARTEN) == [
        (3010, "Muro PB Entrega de Edificio 2 · PB Quitar"),
        (3030, "Muro N2 Entrega de Edificio 2 · N2 Quitar"),
        (3040, "Muro N3 Entrega de Edificio 2 · N3 Quitar"),
    ]
    # Control: los tres muros del Edificio 2 no salen en ninguna lista, y ninguna dice que una
    # salió de la rama modelo.
    for opus_id in (2010, 2030, 2040):
        assert f'data-partida="{partida_de_opus(opus_id).pk}"' not in html
    assert elementos(html, SALIERON) == []
    assert "de la rama modelo:" not in texto(html)


def test_las_que_llegan_con_su_lote_a_uno_sin_otra_de_su_posicion_lo_dicen_en_plural(client):
    presupuesto, _ = con_control_de_obra(client, _el_3_dentro_del_2(2020, 2030))

    html = _pendientes(client, presupuesto)

    assert _por_que(html, LLEGARON) == LLEGARON_LAS.format(2)
    assert _renglones(html, LLEGARON) == [
        (3020, "Muro N1 Entrega de Edificio 2 · N1 Quitar"),
        (3030, "Muro N2 Entrega de Edificio 2 · N2 Quitar"),
    ]
    assert _por_que(html, COMPARTEN) == COMPARTEN_LAS.format(2)
    assert [opus_id for opus_id, _ in _renglones(html, COMPARTEN)] == [3010, 3040]


def test_la_pantalla_lista_las_que_llegaron_con_su_lote_aunque_sean_lo_unico_pendiente(client):
    """La sección «Por revisar» las cuenta como pendientes, como `Pendientes.__bool__`: si no, diría
    que no hay nada pendiente y control de obra no las vería."""
    presupuesto, _ = con_control_de_obra(client, _el_3_dentro_del_2_sin_sus_muros)
    pendientes = partidas.pendientes(presupuesto)
    # Lo único pendiente: ni conceptos sin partida, ni retiradas, ni las demás listas.
    assert pendientes == partidas.Pendientes(llegaron_con_su_lote=pendientes.llegaron_con_su_lote)

    html = _pendientes(client, presupuesto)

    assert texto(html).startswith(f"Por revisar {LLEGARON_LAS.format(4)}")
    assert _renglones(html, LLEGARON) == [
        (3010, "Muro PB Entrega de Edificio 2 · PB Quitar"),
        (3020, "Muro N1 Entrega de Edificio 2 · N1 Quitar"),
        (3030, "Muro N2 Entrega de Edificio 2 · N2 Quitar"),
        (3040, "Muro N3 Entrega de Edificio 2 · N3 Quitar"),
    ]
    assert [elementos(html, lista) for lista in (SALIERON, FUERA, COMPARTEN, ANIDADAS)] == [[]] * 4


def test_las_claves_que_llegan_con_su_lote_al_sucesor_se_separan_por_si_tiene_otra_de_su_posicion(
    client,
):
    """«Muros» y «Cimentación» elegidas en el Edificio 3, la rama modelo, sin la réplica de
    «Cimentación» del 1 (23) ni la de «Muros» del 2 (11); la versión mete el 3 dentro del 1, que
    lo sucede. Las dos son claves que ya no mandan en el lote de la rama modelo."""
    presupuesto, _ = con_control_de_obra(
        client, lambda obra, control: rama_modelo_dentro_del_1(obra, control, sin=(23, 11))
    )

    html = _pendientes(client, presupuesto)

    assert _por_que(html, COMPARTEN) == COMPARTE
    assert _renglones(html, COMPARTEN) == [
        (31, "Muros Entrega de Edificio 1 · Todo el edificio Quitar")
    ]
    assert _por_que(html, LLEGARON) == LLEGO
    assert _renglones(html, LLEGARON) == [
        (33, "Cimentación Entrega de Edificio 1 · Todo el edificio Quitar")
    ]
    # Control: «Muros» del Edificio 1 no sale en ninguna lista, y «Cimentación» del 2 sale solo
    # entre las posiciones sin partida en la rama modelo, que se edita en su lote.
    assert f'data-partida="{partida_de_opus(21).pk}"' not in html
    assert _por_que(html, SIN_PARTIDA_EN_LA_RAMA).startswith("1 posición sin partida en la rama")
    assert _renglones(html, SIN_PARTIDA_EN_LA_RAMA) == [(13, "Cimentación Entrega de Edificio 2")]
    assert html.count(f'data-partida="{partida_de_opus(13).pk}"') == 1


# --- La liga a su renglón y «Quitar» -----------------------------------------------------------


def test_cada_una_liga_a_su_renglon_en_el_arbol_de_su_lote(client):
    presupuesto, lotes = con_control_de_obra(client, _muro_n1_del_2_al(3))
    html = _pendientes(client, presupuesto)
    enlaces = {}

    for opus_id in (2020, 3020):
        enlace = _enlace(html, COMPARTEN, partida_de_opus(opus_id))
        agrupador = renglon_de_opus(presupuesto, opus_id)
        assert enlace == (
            f"{pantalla_de_partidas(presupuesto, lotes[3000])}#rama-agrupador-{agrupador.pk}"
        )
        enlaces[opus_id] = enlace

    # Cada una en el renglón de su agrupador: dos anclas en la rama del mismo lote.
    assert enlaces[2020] != enlaces[3020]
    for opus_id, enlace in enlaces.items():
        pantalla, ancla = enlace.split("#")
        rama = elemento(client.get(pantalla).text, "[data-rama]")
        assert 'id="la-rama">Entrega de Edificio 3</h2>' in rama
        fila = elemento(rama, f"#{ancla}")
        assert elementos(fila, f"[data-opcion={renglon_de_opus(presupuesto, opus_id).pk}]")


@pytest.mark.parametrize(
    ("quitada", "sigue"), [(2020, 3020), (3020, 2020)], ids=["la que llegó", "la que ya estaba"]
)
def test_quitar_una_de_las_dos_que_comparten_lote_quita_solo_esa(client, quitada, sigue):
    presupuesto, lotes = con_control_de_obra(client, _muro_n1_del_2_al(3))
    html = _pendientes(client, presupuesto)
    nombre = partida_de_opus(quitada).nombre
    assert f'name="quitar" value="{partida_de_opus(quitada).pk}"' in elemento(html, COMPARTEN)

    respuesta = client.post(
        pantalla_de_partidas(presupuesto), {"quitar": partida_de_opus(quitada).pk}, follow=True
    )

    assert mensajes(respuesta.text) == [f"{nombre} quitada."]
    html = elemento(respuesta.text, "[data-pendientes]")
    assert [elementos(html, lista) for lista in LISTAS_DE_PENDIENTES] == [[]] * 6
    vigentes = vigente.partidas(presupuesto)
    assert vigente.pendientes(vigentes) == set()
    assert sigue in {_opus(p) for p in vigentes}
    assert quitada not in {_opus(p) for p in vigentes}
    # Su m2 de muro queda sin partida en el Edificio 3.
    assert _sin_partida_en(html, lotes[3000]) == ("1 concepto sin partida", [quitada + 1])


def test_quitar_la_clave_que_comparte_el_lote_de_la_rama_modelo_pasa_la_clave_a_la_que_llego(
    client,
):
    presupuesto, lotes = con_control_de_obra(client, _muro_n1_del_2_al(1))

    respuesta = client.post(
        pantalla_de_partidas(presupuesto), {"quitar": partida_de_opus(1020).pk}, follow=True
    )

    assert mensajes(respuesta.text) == ["Muro N1 quitada."]
    llego = partida_de_opus(2020)
    posicion = vigente.posicion(llego)
    assert [_opus(p) for p in posicion.partidas] == [2020, 3020]
    assert posicion.clave == llego.pk
    assert vigente.rama_modelo(presupuesto).manda(llego)
    html = elemento(respuesta.text, "[data-pendientes]")
    assert [elementos(html, lista) for lista in LISTAS_DE_PENDIENTES] == [[]] * 6
    assert vigente.pendientes(vigente.partidas(presupuesto)) == set()
    assert _sin_partida_en(html, lotes[1000]) == ("1 concepto sin partida", [1021])


def test_quitar_la_que_llego_con_su_lote_quita_solo_esa(client):
    presupuesto, lotes = con_control_de_obra(client, _el_3_dentro_del_2(2020))
    # El m2 de muro del «Muro N1» que control de obra quitó antes.
    assert _sin_partida_en(_pendientes(client, presupuesto), lotes[2000]) == (
        "1 concepto sin partida",
        [2021],
    )

    respuesta = client.post(
        pantalla_de_partidas(presupuesto), {"quitar": partida_de_opus(3020).pk}, follow=True
    )

    assert mensajes(respuesta.text) == ["Muro N1 quitada."]
    vigentes = {_opus(p) for p in vigente.partidas(presupuesto)}
    assert 3020 not in vigentes
    assert 1020 in vigentes
    html = elemento(respuesta.text, "[data-pendientes]")
    assert _sin_partida_en(html, lotes[2000]) == ("2 conceptos sin partida", [2021, 3021])
    assert elementos(html, LLEGARON) == []
    # Control: las otras que llegaron del 3 siguen pendientes.
    assert [opus_id for opus_id, _ in _renglones(html, COMPARTEN)] == [3010, 3030, 3040]


def test_la_que_llego_con_su_lote_con_avance_sale_con_quitar_desactivado(client):
    presupuesto, lotes = con_control_de_obra(client, _el_3_dentro_del_2(2020))
    con_avance = partida_de_opus(3020)

    with usos_dobles("partidas", "avance") as cargadas:
        cargadas["avance"].add(con_avance.pk)
        # En la rama de su lote, donde también sale con su «Quitar».
        pagina = client.get(pantalla_de_partidas(presupuesto, lotes[2000])).text

    html = elemento(pagina, "[data-pendientes]")
    renglon = elemento(elemento(html, LLEGARON), f"[data-partida={con_avance.pk}]")
    assert _quitar(renglon) == [True]
    assert texto(elemento(renglon, "[data-usos]")) == "Tiene avance"
    # El porqué lleva su propio id: la rama, que también la trae con su «Quitar», tiene el suyo.
    (describe,) = re.findall(r'aria-describedby="([^"]+)"', renglon)
    assert f'id="{describe}"' in renglon
    assert f'id="usos-{con_avance.pk}"' in elemento(pagina, "[data-rama]")
    ids = re.findall(r'\bid="([^"]+)"', pagina)
    assert len(ids) == len(set(ids))
    # Control: en la otra lista, «Muro PB» del 3, sin nada cargado, se puede quitar.
    libre = elemento(elemento(html, COMPARTEN), f"[data-partida={partida_de_opus(3010).pk}]")
    assert _quitar(libre) == [False]
    assert "data-usos" not in libre


def test_quien_solo_ve_los_presupuestos_ve_las_dos_listas_con_sus_ligas_y_sin_quitar(client):
    presupuesto, _ = con_control_de_obra(client, _el_3_dentro_del_2(2020))
    de_control = _pendientes(client, presupuesto)
    residente = crear_usuario("residente")
    asignar(residente, "residente", presupuesto.obra)
    client.force_login(residente)

    html = _pendientes(client, presupuesto)

    assert _renglones(html, COMPARTEN) == [
        (3010, "Muro PB Entrega de Edificio 2 · PB"),
        (3030, "Muro N2 Entrega de Edificio 2 · N2"),
        (3040, "Muro N3 Entrega de Edificio 2 · N3"),
    ]
    assert _renglones(html, LLEGARON) == [(3020, "Muro N1 Entrega de Edificio 2 · N1")]
    for lista, opus_ids in ((COMPARTEN, (3010, 3030, 3040)), (LLEGARON, (3020,))):
        for opus_id in opus_ids:
            partida = partida_de_opus(opus_id)
            assert _enlace(html, lista, partida) == _enlace(de_control, lista, partida)
        assert 'name="quitar"' not in elemento(html, lista)
        # Control: a control de obra, en la misma pantalla, sí le sale.
        assert 'name="quitar"' in elemento(de_control, lista)


def test_abrir_la_pantalla_con_las_dos_que_comparten_lote_no_lee_de_mas(client):
    """Antes del cambio, abrirla como control de obra hacía 42 consultas, con 1 árbol y 1 lectura de
    todas las partidas: las ligas y el porqué de «Quitar» salen de lo que la pantalla ya leyó. Las
    consultas, a lo más esas, más la de la liga «Por pagar a contratistas» de General (#909), que
    cuenta toda página con menú, y la de «Pagos» de General (#41): 44. Otro ticket de la spec puede
    bajarlas."""
    presupuesto, _ = con_control_de_obra(client, _muro_n1_del_2_al(3))

    with anotar_consultas() as consultas:
        html = client.get(pantalla_de_partidas(presupuesto)).text

    assert len(consultas) <= 44
    assert contar(consultas) == Conteo(arboles=1, lecturas=1)
    # Control: la lista trae sus dos renglones, con su liga y su «Quitar».
    lista = elemento(html, COMPARTEN)
    assert len(elementos(lista, "[data-partida]")) == 2
    assert len(re.findall(r'href="[^"]*#rama-agrupador-\d+"', lista)) == 2
    assert lista.count('name="quitar"') == 2


def test_las_dos_listas_nuevas_cuentan_como_pendientes(control):
    presupuesto = _muro_n1_del_2_al(1)(crear_obra(), control)

    pendientes = partidas.pendientes(presupuesto)

    # Solo esa: ni conceptos sin partida, ni retiradas, ni las demás listas.
    assert pendientes == partidas.Pendientes(comparten_lote=pendientes.comparten_lote)
    assert [_opus(f.partida) for f in pendientes.comparten_lote] == [1020]
    assert pendientes
    assert partidas.Pendientes(llegaron_con_su_lote=pendientes.comparten_lote)
    # Control: sin ninguna, no hay pendientes.
    assert not partidas.Pendientes()


# --- Las demás causas --------------------------------------------------------------------------


def test_la_que_salio_sola_de_la_rama_modelo_sigue_en_su_lista_aunque_comparta_lote(client):
    presupuesto, _ = con_control_de_obra(client, _con(muros_del_edificio_1_al_2()))

    html = _pendientes(client, presupuesto)

    assert _por_que(html, SALIERON) == SALIO
    assert _renglones(html, SALIERON) == [(21, "Muros Entrega de Edificio 2 · Todo el edificio")]
    # Llega a un lote con su réplica (11), pero gana la primera causa.
    assert elementos(html, COMPARTEN) == []


def test_la_replica_que_sube_arriba_de_los_lotes_sigue_fuera_de_los_lotes(client):
    presupuesto, _ = con_control_de_obra(client, _con(arriba_de_los_lotes(13)))

    html = _pendientes(client, presupuesto)

    assert _por_que(html, FUERA) == QUEDO_FUERA
    assert _renglones(html, FUERA) == [(13, "Cimentación Fuera de los lotes Quitar")]
    assert elementos(html, SALIERON) == []


def test_la_de_la_rama_modelo_fuera_de_los_lotes_sigue_en_su_lista_sin_rama_modelo(client):
    """Una versión retira el lote de la rama modelo y ningún lote la sucede: la clave que ya había
    salido de ella arriba de los lotes manda en su posición, así que sigue en su lista, sin
    «Quitar» (quitarla se llevaría sus réplicas), y no pasa a las que quedaron fuera de los lotes
    (#729; antes, entre las que salieron de la rama modelo, con «Sin área»)."""
    presupuesto, _ = con_control_de_obra(client, _la_rama_modelo_sin_lote)
    muros = partida_de_opus(21)
    assert vigente.rama_modelo(presupuesto).lote is None
    assert vigente.rama_modelo(presupuesto).manda(muros)

    html = _pendientes(client, presupuesto)

    assert _por_que(html, DE_LA_RAMA) == QUEDO_FUERA_DE_LA_RAMA
    assert _renglones(html, DE_LA_RAMA) == [(21, "Muros Fuera de los lotes")]
    assert elementos(html, SALIERON) == []
    assert elementos(html, FUERA) == []
    assert vigente.estado_de_las_partidas(presupuesto).causas == {
        muros: vigente.Causa.SALIO_DE_LA_RAMA_MODELO_SIN_LOTE
    }
    # Control: sus réplicas siguen vigentes en el 2 y en el 3, y no quedan pendientes.
    assert sorted(_opus(p) for p in vigente.partidas(presupuesto)) == [11, 21, 31]


def test_la_que_queda_dentro_de_otra_sigue_en_su_lista(client):
    presupuesto, _ = con_control_de_obra(client, _con(muros_dentro_de_la_cimentacion()))

    html = _pendientes(client, presupuesto)

    assert _por_que(html, ANIDADAS) == QUEDO_DENTRO
    assert _renglones(html, ANIDADAS) == [
        (21, "Muros Entrega de Edificio 1 · Todo el edificio Cimentación")
    ]


def test_la_replica_que_llega_con_su_lote_y_queda_sin_lote_queda_fuera_de_los_lotes(client):
    presupuesto, _ = con_control_de_obra(client, _el_firme_del_3_sin_lote(elegido_en=1))
    firme = partida_de_opus(34)

    html = _pendientes(client, presupuesto)

    assert _por_que(html, FUERA) == QUEDO_FUERA
    assert _renglones(html, FUERA) == [(34, f"{firme.nombre} Fuera de los lotes Quitar")]
    assert elementos(html, SALIERON) == []

    respuesta = client.post(pantalla_de_partidas(presupuesto), {"quitar": firme.pk}, follow=True)

    assert mensajes(respuesta.text) == [f"{firme.nombre} quitada."]
    assert sorted(_opus(p) for p in vigente.partidas(presupuesto)) == [14, 24]
    assert elementos(elemento(respuesta.text, "[data-pendientes]"), FUERA) == []

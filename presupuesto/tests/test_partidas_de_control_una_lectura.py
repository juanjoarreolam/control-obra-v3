"""Partidas de control arma el árbol y lee todas las partidas vigentes una vez por petición, y
dice lo mismo que antes (spec #581, ticket #587); «Guardar sus conceptos» no revive una partida
retirada (ADR 0020: sin conceptos, queda retirada).

Al abrir, desde #705, una sola lectura de las partidas: de ella y del árbol salen las vigentes
con su lugar. Lo que la pantalla dice en una partida dentro de otra y en una de varios conceptos
con su réplica se fijó contra el código de antes de #705.

Los conteos de #587, con `tests.consultas`: antes de ese cambio, abrir armaba 2 árboles y leía 2
veces las partidas; guardar etiqueta y nombre corto, 1 árbol y 3 lecturas, y marcando además un
agrupador, 2 y 3 (con #587, 1 y 1: los avisos no vuelven a preguntar quién manda). Lo que la
pantalla dice (la rama, los pendientes, los mensajes) se fijó contra el código de antes de #587.

Al guardar en la rama modelo, desde #706, una sola lectura con el presupuesto ya bloqueado, que
comparten quién manda, la etiqueta, el nombre corto y, si se marcó algo, la elección: sin marcar,
0 árboles y 1 lectura (antes, 0 y 3); marcando, 1 y 1 (antes, 1 y 4). Las pruebas envían el
formulario de la rama modelo entero. Lo que guardar cambia y dice (las réplicas, también las
retiradas, y la clave retirada, que no cambia) se fijó contra el código de antes de #706.

Desde #601 el contador cuenta por lo que cada consulta trae y ve lecturas de todas las partidas
que antes no veía (la ligera de `partidas._Contexto` y las réplicas de la rama). #599 las dejó
como estaban; las de abrir las quitó #705, y las de guardar, #706. Cada prueba dice cuántas
había."""

import re
from html import unescape

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import ConceptoDeLaPartida, PartidaDeControl, Presupuesto
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    EXCAVACION,
    LOSA_PLANA,
    MALLA_DE_LOSA,
    con_cimentacion_y_losas,
    con_control_de_obra,
    con_edificios,
    concepto_de_la_cimentacion,
    concepto_de_la_losa,
    etiqueta_y_nombre_corto,
    losa,
    muros_dentro_de_la_cimentacion,
    pantalla_de_partidas,
    partida_de_opus,
    prototipo_de_cimentacion_y_losas,
    publicar_sintetico,
    rama_modelo_rehecha,
    renglon_de_opus,
)
from tests.consultas import (
    Conteo,
    alrededor_del_candado,
    anotar_consultas,
    contar,
    partidas_leidas,
)
from tests.elementos import elegida, elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db

_NIVELES = "Todo el edificio PB N1 N2 N3 N4 N5 N6 N7 N8 N9"


def _con_su_quitar(nombre: str, lotes: str) -> str:
    """Los niveles que se pueden elegir y «Quitar», con lo que pregunta su ventana."""
    return (
        f"{_NIVELES} Quitar Quitar la partida de control Se quita «{nombre}» en {lotes}. Sus"
        " insumos no se podrán requisitar hasta que elijas otra partida. Lo que escribiste en la"
        " rama sin guardar se pierde. Quitar Volver"
    )


def _rama(html: str) -> list[str]:
    return [texto(fila) for fila in elementos(elemento(html, "[data-rama]"), "[data-opcion]")]


def _abrir(client, url: str):
    """(conteo, las consultas, el html) de abrir la pantalla."""
    with anotar_consultas() as consultas:
        html = client.get(url).text
    return contar(consultas), consultas, html


def _con_partidas(consultas) -> list:
    """Las consultas que trajeron alguna partida, todas o unas cuantas."""
    return [c for c in consultas if partidas_leidas([c])]


# --- Abrir ---------------------------------------------------------------------------------


def test_abrir_arma_el_arbol_una_vez_y_dice_lo_mismo(client):
    # El Edificio 1, la rama modelo, se rehízo en Opus: lo sucede el 3, al Edificio 2 le falta su
    # «Muro PB», y las cuatro del 1 quedan retiradas.
    presupuesto, _ = con_control_de_obra(client, rama_modelo_rehecha)

    with anotar_consultas() as consultas:
        html = client.get(pantalla_de_partidas(presupuesto)).text

    assert _rama(html) == [
        "Entrega de Edificio 3 «Entrega de Edificio 3» contiene las partidas «Muro PB»,"
        " «Muro N1», «Muro N2» y «Muro N3»",
        *(
            linea
            # En uno de los cuatro lotes, el Edificio 2, no hay «Muro PB».
            for nivel, lotes in (
                ("PB", "3 lotes"),
                ("N1", "los 4 lotes"),
                ("N2", "los 4 lotes"),
                ("N3", "los 4 lotes"),
            )
            for linea in (
                f"partida Muro {nivel} {_con_su_quitar(f'Muro {nivel}', lotes)}",
                f"C-MURO Muro de block «Muro {nivel} › Muro de block» está dentro de la partida"
                f" «Muro {nivel}»",
            )
        ),
    ]
    assert texto(elemento(html, "[data-pendientes]")) == (
        "Por revisar 1 concepto sin partida: sus insumos no se pueden requisitar."
        " Entrega de Edificio 2 1 concepto sin partida Clave Concepto Unidad Muro PB 1 C-MURO"
        " Muro de block m2 4 partidas retiradas: ya no están en la versión vigente."
        " Partida de control Ubicación Por qué Estado"
        " Muro PB Entrega de Edificio 1 · PB su agrupador ya no está retirada"
        " Muro N1 Entrega de Edificio 1 · N1 su agrupador ya no está retirada"
        " Muro N2 Entrega de Edificio 1 · N2 su agrupador ya no está retirada"
        " Muro N3 Entrega de Edificio 1 · N3 su agrupador ya no está retirada"
    )
    # Una lectura (hasta #705, dos: `vigente.partidas` para quién manda y los pendientes, y la
    # de `partidas._Contexto`, vigentes y retiradas): las vigentes con su lugar salen de ella y del
    # árbol. Ninguna consulta de más: antes del cambio eran 100, 3 de ellas con partidas; con #705 y
    # la memoria de permisos de #703, 44, 45 desde la liga «Por pagar a contratistas» de General
    # (#909), que cuenta toda página con menú, y 46 desde la de «Pagos» (#41).
    assert contar(consultas) == Conteo(arboles=1, lecturas=1)
    assert len(consultas) <= 46
    assert len(_con_partidas(consultas)) == 2


def test_abrir_como_quien_edita_pregunta_los_usos_con_una_subconsulta(client):
    """Cada fuente de usos y de ligas filtra por las partidas del presupuesto con una
    subconsulta, no con el pk de cada una (miles en una vivienda)."""
    presupuesto, _ = con_control_de_obra(client, rama_modelo_rehecha)

    with CaptureQueriesContext(connection) as consultas:
        html = client.get(pantalla_de_partidas(presupuesto)).text

    de_las_fuentes = [c["sql"] for c in consultas if re.search(r'"partida_id" IN \(', c["sql"])]
    con_cada_pk = [sql for sql in de_las_fuentes if re.search(r'"partida_id" IN \(\d', sql)]
    assert con_cada_pk == []
    # Control: las fuentes sí se preguntaron, y la pantalla ofrece quitar.
    assert len([sql for sql in de_las_fuentes if '"partida_id" IN (SELECT' in sql]) >= 3
    assert "Quitar" in _rama(html)[1]


def _tres_losas(edificios: int = 3):
    """Las tres losas (`_losas`) con `edificios` edificios."""

    def escenario(obra, control):
        presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=edificios)
        partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, losa(1, 1))])
        return presupuesto

    return escenario


def test_abrir_las_tres_losas_lee_las_partidas_una_vez(client):
    presupuesto, _ = con_control_de_obra(client, _tres_losas())

    conteo, _, html = _abrir(client, pantalla_de_partidas(presupuesto))

    assert conteo == Conteo(arboles=1, lecturas=1)
    assert _rama(html)[0] == (
        "Entrega de Edificio 1 «Entrega de Edificio 1» contiene la partida «LOSA N1»"
    )
    assert "Quitar" in elemento(html, "[data-rama]")


def test_quien_solo_consulta_abre_las_tres_losas_con_una_lectura_y_sin_quitar(client):
    presupuesto, _ = con_control_de_obra(client, _tres_losas())
    # Control: a control de obra sí le sale «Quitar».
    assert "Quitar" in elemento(client.get(pantalla_de_partidas(presupuesto)).text, "[data-rama]")
    residente = crear_usuario("residente")
    asignar(residente, "residente", presupuesto.obra)
    client.force_login(residente)

    conteo, _, html = _abrir(client, pantalla_de_partidas(presupuesto))

    assert conteo == Conteo(arboles=1, lecturas=1)
    assert _rama(html)[0] == "Entrega de Edificio 1"
    assert "Quitar" not in html


def test_abrir_las_tres_losas_en_la_rama_del_edificio_2_lee_las_partidas_una_vez(client):
    presupuesto, lotes = con_control_de_obra(client, _tres_losas())

    conteo, _, html = _abrir(client, pantalla_de_partidas(presupuesto, lotes[2000]))

    assert conteo == Conteo(arboles=1, lecturas=1)
    assert _rama(html)[0] == (
        "Entrega de Edificio 2 «Entrega de Edificio 2» contiene la partida «LOSA N1»"
    )


def _sin_lotes(obra, control):
    """El sintético sin lotes con «Muros» (21) y «Cimentación» (13) elegidas."""
    presupuesto = publicar_sintetico(obra).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 13)])
    return presupuesto


def test_abrir_un_presupuesto_sin_lotes_lee_las_partidas_una_vez(client):
    presupuesto, _ = con_control_de_obra(client, _sin_lotes)

    conteo, _, html = _abrir(client, pantalla_de_partidas(presupuesto))

    assert conteo == Conteo(arboles=1, lecturas=1)
    assert _rama(html)[0] == (
        "Presupuesto «Presupuesto» contiene las partidas «Muros» y «Cimentación»"
    )


def test_sin_lotes_abrir_no_hace_una_consulta_por_partida(client):
    """Sin lotes, `PartidaDeControl.fuera_de_los_lotes` lee el presupuesto de cada vigente (no
    trae lote): la lectura única lo trae con ella. Con una partida elegida y con dos, las mismas
    consultas."""
    control = crear_usuario("control")
    de_cada_una = {}
    for elegidas in ((21,), (21, 13)):
        obra = crear_obra(f"Con {len(elegidas)} elegidas")
        asignar(control, "control-de-obra", obra)
        presupuesto = publicar_sintetico(obra).presupuesto
        partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in elegidas])
        de_cada_una[len(elegidas)] = presupuesto
    client.force_login(control)
    _, con_1, html_1 = _abrir(client, pantalla_de_partidas(de_cada_una[1]))
    _, con_2, html_2 = _abrir(client, pantalla_de_partidas(de_cada_una[2]))

    assert len(con_2) == len(con_1)
    # Control: en las dos se abrió la rama, con una partida y con dos.
    assert _rama(html_1)[0] == "Presupuesto «Presupuesto» contiene la partida «Muros»"
    assert _rama(html_2)[0] == (
        "Presupuesto «Presupuesto» contiene las partidas «Muros» y «Cimentación»"
    )


def test_abrir_no_hace_una_consulta_por_partida(client):
    """Con 3 edificios y con 6, el mismo número de consultas, y de las que traen partidas
    (antes del cambio ya era así: 98 y 2 en los dos)."""
    control = crear_usuario("control")
    de_cada_uno = {}
    for edificios in (3, 6):
        obra = crear_obra(f"De {edificios} edificios")
        asignar(control, "control-de-obra", obra)
        de_cada_uno[edificios] = _tres_losas(edificios)(obra, control)
    de_3, de_6 = de_cada_uno[3], de_cada_uno[6]
    client.force_login(control)
    _, con_3, html_3 = _abrir(client, pantalla_de_partidas(de_3))
    _, con_6, html_6 = _abrir(client, pantalla_de_partidas(de_6))

    assert len(con_6) == len(con_3)
    assert len(_con_partidas(con_6)) == len(_con_partidas(con_3))
    # Control: en las dos se abrió la rama con su partida, y las 6 tienen el doble de réplicas.
    assert _rama(html_3)[0] == _rama(html_6)[0]
    assert partidas_leidas(con_6, de=de_6) == 2 * partidas_leidas(con_3, de=de_3)


# Lo que la pantalla decía antes de #705 en los escenarios que ninguna otra prueba afirma
# completo: una partida que una versión dejó dentro de otra, y una de varios conceptos con su
# réplica.


def _anidada(obra, control):
    """El sintético con «Cimentación» (23) y «Muros» (21) del Edificio 1 elegidas, tras la versión
    que mete «Muros» dentro de «Cimentación» (`muros_dentro_de_la_cimentacion`)."""
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (23, 21)])
    publicar_sintetico(obra, muros_dentro_de_la_cimentacion())
    return presupuesto


def test_la_partida_dentro_de_otra_dice_lo_mismo(client):
    presupuesto, _ = con_control_de_obra(client, _anidada)

    conteo, _, html = _abrir(client, pantalla_de_partidas(presupuesto))

    assert _rama(html) == [
        "Entrega de Edificio 1 «Entrega de Edificio 1» contiene las partidas «Cimentación» y"
        " «Muros»",
        f"partida Cimentación {_con_su_quitar('Cimentación', 'los 3 lotes')}",
        "C-FIRME Firme de concreto «Cimentación › Firme de concreto» está dentro de la partida"
        " «Cimentación»",
        f"partida Muros {_con_su_quitar('Muros', 'los 3 lotes')}",
        "C-MURO Muro de block «Muros › Muro de block» está dentro de la partida «Muros»",
    ]
    assert texto(elemento(html, "[data-pendientes]")) == (
        "Por revisar 1 partida de control quedó dentro de otra: una versión movió su agrupador."
        " Mientras siga así, sus conceptos cuentan solo en la de adentro y el saldo por requisitar"
        " no los ofrece dos veces. Quita una de las dos. Partida de control Ubicación Dentro de"
        " Muros Entrega de Edificio 1 · Todo el edificio Cimentación"
    )
    assert conteo == Conteo(arboles=1, lecturas=1)


def _sin_partida_en(edificio: int) -> str:
    """Lo que dicen los pendientes de los conceptos sin partida de un edificio de
    `_con_contraligas`."""
    losas = " ".join(
        f"LOSA N{n} 4 C-MALLA-LOSA Malla electrosoldada en losa m2 C-CIMBRA-LOSA Cimbra de losa m2"
        " C-ANCLAJE Anclaje de losa pza C-TRABES Acero en trabes de losa kg"
        for n in (1, 2)
    )
    return (
        f"Entrega de Edificio {edificio} 10 conceptos sin partida Clave Concepto Unidad"
        " CIMENTACION EDIFICIO 2 C-EXCAVACION Excavación de cimentación m3 C-LOSA-PLANA Losa plana"
        f" de cimentación m2 {losas}"
    )


def test_la_partida_de_varios_conceptos_y_su_replica_dicen_lo_mismo(client):
    presupuesto, lotes = con_control_de_obra(client, _con_contraligas)
    modelo, replica = sorted(_contraligas_de(presupuesto), key=lambda p: p.lote.renglon.opus_id)

    conteo, _, html = _abrir(client, pantalla_de_partidas(presupuesto))
    otra = client.get(pantalla_de_partidas(presupuesto, lotes[2000])).text

    en_la_partida = "en «CIMENTACION EDIFICIO › Contraligas»"
    sin_las_contraligas = [
        f"CIMENTACION EDIFICIO «CIMENTACION EDIFICIO» contiene la partida {en_la_partida[3:]}",
        f"C-EXCAVACION Excavación de cimentación {_NIVELES}",
        f"C-CT0-25X40 Contraliga perimetral CT-0, 25x40 {en_la_partida}",
        f"C-LOSA-PLANA Losa plana de cimentación {_NIVELES}",
        f"C-CT0-25X35 Contraliga perimetral CT-0, 25x35 {en_la_partida}",
        f"C-CT2-25X35 Contraliga perimetral CT-2, 25x35 {en_la_partida}",
        f"C-CT3-25X40 Contraliga perimetral CT-3, 25x40 {en_la_partida}",
        *(
            f"{fila} {_NIVELES}"
            for n in (1, 2)
            for fila in (
                f"LOSA N{n}",
                "C-MALLA-LOSA Malla electrosoldada en losa",
                "C-CIMBRA-LOSA Cimbra de losa",
                "C-ANCLAJE Anclaje de losa",
                "C-TRABES Acero en trabes de losa",
            )
        ),
    ]
    for edificio, pantalla in ((1, html), (2, otra)):
        assert _rama(pantalla) == [
            f"Entrega de Edificio {edificio} «Entrega de Edificio {edificio}» contiene la partida"
            " «CIMENTACION EDIFICIO › Contraligas»",
            *sin_las_contraligas,
        ]
        assert texto(elemento(pantalla, "[data-pendientes]")) == (
            "Por revisar 20 conceptos sin partida: sus insumos no se pueden requisitar."
            f" {_sin_partida_en(1)} {_sin_partida_en(2)}"
        )
    contraligas = (
        "C-CT0-25X40 Contraliga perimetral CT-0, 25x40 C-CT0-25X35 Contraliga perimetral CT-0,"
        " 25x35 C-CT2-25X35 Contraliga perimetral CT-2, 25x35 C-CT3-25X40 Contraliga perimetral"
        " CT-3, 25x40"
    )
    de_la_partida = "[data-partida-de-varios-conceptos={}]"
    assert texto(elemento(elemento(html, "[data-rama]"), de_la_partida.format(modelo.pk))) == (
        f"partida {contraligas} Agregarle otros conceptos de «CIMENTACION EDIFICIO»"
        " C-EXCAVACION Excavación de cimentación C-LOSA-PLANA Losa plana de cimentación"
        " Guardar sus conceptos"
        f" {_con_su_quitar('CIMENTACION EDIFICIO › Contraligas', 'los 2 lotes')}"
    )
    assert texto(elemento(elemento(otra, "[data-rama]"), de_la_partida.format(replica.pk))) == (
        f"partida Contraligas {contraligas} Todo el edificio · se cambia en la rama modelo"
    )
    assert conteo == Conteo(arboles=1, lecturas=1)


def test_las_vigentes_de_la_lectura_tienen_su_lugar_como_las_da_vigente():
    """Las vigentes con su lugar salen de la lectura y del árbol (`Lectura.la_rama.vigentes`): en
    el orden del árbol y con el `orden` y el `fin` que da `vigente.partidas`. Una de varios
    conceptos ocupa renglones salteados: su `orden` es el del primero, y su `fin`, el del último."""
    obra, control = crear_obra(), crear_usuario("control")
    presupuesto = _con_contraligas(obra, control)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, losa(1, 1))])

    lectura = partidas.Lectura(presupuesto)

    esperadas = [(p, p.orden, p.fin) for p in vigente.partidas(presupuesto)]
    assert [(p, p.orden, p.fin) for p in lectura.la_rama.vigentes] == esperadas
    # Control: «Contraligas» y su réplica, de varios conceptos, ocupan más de un renglón, y la
    # «LOSA N1» del 1 y su réplica también se compararon.
    assert len(esperadas) == 4
    assert [orden < fin for p, orden, fin in esperadas if p.es_de_varios_conceptos] == [True] * 2


# --- Guardar en la rama modelo ----------------------------------------------------------------


def _losas(obra, control):
    """Tres edificios con «CIMENTACION EDIFICIO», «LOSA N1» y «LOSA N2»; la «LOSA N1» del 1, la
    rama modelo, es partida, con su réplica en el 2 y en el 3."""
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=3)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, losa(1, 1))])
    return presupuesto


def _lo_que_envia(client, presupuesto, cambios: dict, marcados=(), *, a_mano=False) -> dict:
    """Lo que manda «Guardar partidas, etiquetas y nombres cortos» desde la rama modelo: cada
    `<select>` del formulario con su opción elegida y cada campo de texto con su valor, como los
    deja la pantalla, con `cambios` ({campo: valor}) y los renglones `marcados` (sus ID de Opus)
    marcados. Los campos de `cambios` son del formulario; con `a_mano`, pueden no serlo."""
    html = client.get(pantalla_de_partidas(presupuesto)).text
    formulario = elemento(html, "[data-formulario-de-la-rama]")
    datos = {
        nombre: elegida(select)
        for nombre, select in re.findall(
            r'<select name="([^"]+)"[^>]*>(.*?)</select>', formulario, re.S
        )
    }
    campos = re.findall(r'<input type="text" name="([^"]+)" value="([^"]*)"', formulario)
    datos |= {nombre: unescape(valor) for nombre, valor in campos}
    assert a_mano or set(cambios) <= set(datos), "el formulario no trae esos campos"
    if marcados:
        datos["renglon"] = [renglon_de_opus(presupuesto, i).pk for i in marcados]
    return datos | cambios


def _enviar(client, presupuesto, datos: dict):
    """Envía el formulario con esos datos y abre la pantalla a la que vuelve: (lo anotado al
    guardar, lo anotado al volver, el html de esa pantalla)."""
    with anotar_consultas() as al_guardar:
        respuesta = client.post(pantalla_de_partidas(presupuesto), datos)
    with anotar_consultas() as al_volver:
        html = client.get(respuesta.url).text
    return al_guardar, al_volver, html


def _de_la_rama(partida: PartidaDeControl, etiqueta: str, nombre_corto: str) -> dict:
    """Los campos de una partida de la rama modelo en el formulario, con esos valores."""
    return {
        f"etiqueta-partida-{partida.pk}": etiqueta,
        f"nombre-partida-{partida.pk}": nombre_corto,
    }


def _guardar(client, presupuesto, *, etiqueta="N3", nombre_corto="Losa del primero", marca=False):
    """En las tres losas, guarda con la etiqueta y el nombre corto de la «LOSA N1» del Edificio 1
    y, con `marca`, la «LOSA N2» marcada. (lo anotado al guardar, al volver, el html al volver)."""
    cambios = _de_la_rama(partida_de_opus(losa(1, 1)), etiqueta, nombre_corto)
    datos = _lo_que_envia(client, presupuesto, cambios, [losa(1, 2)] if marca else ())
    return _enviar(client, presupuesto, datos)


def _de_la_losa(nivel: int) -> list[tuple[int, int, str, str]]:
    """(edificio, su ID de Opus, etiqueta, nombre corto) de las partidas de esa losa."""
    return sorted(
        (p.lote.renglon.opus_id // 1000, p.renglon.opus_id, p.etiqueta, p.nombre_corto)
        for p in PartidaDeControl.objects.filter(
            renglon__opus_id__in=[losa(e, nivel) for e in (1, 2, 3)]
        ).select_related("lote__renglon", "renglon")
    )


def test_guardar_etiqueta_y_nombre_corto_lee_las_partidas_una_vez_sin_el_arbol(client):
    presupuesto, _ = con_control_de_obra(client, _losas)

    al_guardar, _, html = _guardar(client, presupuesto)

    # Una lectura, compartida por quién manda, la etiqueta y el nombre corto. Hasta #706, tres:
    # `vigente.partidas` al preguntar quién manda, y las réplicas de las partidas de la rama al
    # etiquetar y al nombrar (`partidas._con_sus_replicas`), que en un prototipo son todas.
    assert contar(al_guardar) == Conteo(arboles=0, lecturas=1)
    # Y ninguna otra consulta trae partidas: ni las pedidas ni sus réplicas.
    assert len(_con_partidas(al_guardar)) == 1
    assert _de_la_losa(1) == [
        (1, losa(1, 1), "N3", "Losa del primero"),
        (2, losa(2, 1), "N3", "Losa del primero"),
        (3, losa(3, 1), "N3", "Losa del primero"),
    ]
    assert mensajes(html) == [
        "1 etiqueta de ubicación cambiada y 2 réplicas en los demás lotes.",
        "1 nombre corto cambiado y 2 réplicas en los demás lotes.",
    ]
    assert _rama(html)[0] == (
        "Entrega de Edificio 1 «Entrega de Edificio 1» contiene la partida «Losa del primero»"
    )


def test_guardar_solo_la_etiqueta_lee_las_partidas_una_vez(client):
    presupuesto, _ = con_control_de_obra(client, _losas)

    # El nombre corto va como estaba, en blanco: `nombrar` corre y no cambia nada.
    al_guardar, _, html = _guardar(client, presupuesto, nombre_corto="")

    assert contar(al_guardar) == Conteo(arboles=0, lecturas=1)
    assert len(_con_partidas(al_guardar)) == 1
    assert _de_la_losa(1) == [
        (1, losa(1, 1), "N3", ""),
        (2, losa(2, 1), "N3", ""),
        (3, losa(3, 1), "N3", ""),
    ]
    assert mensajes(html) == ["1 etiqueta de ubicación cambiada y 2 réplicas en los demás lotes."]


def test_sin_lotes_guardar_lo_de_todas_las_partidas_las_lee_una_vez(client):
    """Sin lotes, el formulario trae la etiqueta y el nombre corto de todas las partidas: las
    pedidas salen de la lectura, como sus réplicas, y no de otra consulta."""
    presupuesto, _ = con_control_de_obra(client, _sin_lotes)
    muros, cimentacion = partida_de_opus(21), partida_de_opus(13)
    cambios = {**_de_la_rama(muros, "Norte", "Bardas"), **_de_la_rama(cimentacion, "Sur", "")}
    datos = _lo_que_envia(client, presupuesto, cambios)

    al_guardar, _, html = _enviar(client, presupuesto, datos)

    assert contar(al_guardar) == Conteo(arboles=0, lecturas=1)
    assert len(_con_partidas(al_guardar)) == 1
    assert etiqueta_y_nombre_corto(21, 13) == [("Norte", "Bardas"), ("Sur", "")]
    assert mensajes(html) == ["2 etiquetas de ubicación cambiadas.", "1 nombre corto cambiado."]


def test_guardar_y_marcar_un_agrupador_lee_las_partidas_una_vez(client):
    presupuesto, _ = con_control_de_obra(client, _losas)

    al_guardar, _, html = _guardar(client, presupuesto, marca=True)

    # Un árbol y una lectura, la de la pantalla, que `elegir` recibe. Hasta #706, cuatro lecturas:
    # las tres de guardar etiqueta y nombre corto, y la de `partidas._Contexto` al elegir.
    assert contar(al_guardar) == Conteo(arboles=1, lecturas=1)
    assert _de_la_losa(1) == [
        (1, losa(1, 1), "N3", "Losa del primero"),
        (2, losa(2, 1), "N3", "Losa del primero"),
        (3, losa(3, 1), "N3", "Losa del primero"),
    ]
    assert _de_la_losa(2) == [
        (1, losa(1, 2), "N2", ""),
        (2, losa(2, 2), "N2", ""),
        (3, losa(3, 2), "N2", ""),
    ]
    assert mensajes(html) == [
        "1 etiqueta de ubicación cambiada y 2 réplicas en los demás lotes.",
        "1 nombre corto cambiado y 2 réplicas en los demás lotes.",
        "1 partida de control elegida y 2 réplicas en los demás lotes.",
    ]
    assert _rama(html)[0] == (
        "Entrega de Edificio 1 «Entrega de Edificio 1» contiene las partidas «Losa del primero»"
        " y «LOSA N2»"
    )


def test_la_pantalla_a_la_que_vuelve_lee_las_partidas_otra_vez(client):
    presupuesto, _ = con_control_de_obra(client, _losas)

    al_guardar, al_volver, html = _guardar(client, presupuesto, marca=True)

    assert contar(al_volver) == Conteo(arboles=1, lecturas=1)
    assert _rama(html)[0] == (
        "Entrega de Edificio 1 «Entrega de Edificio 1» contiene las partidas «Losa del primero»"
        " y «LOSA N2»"
    )
    # Hasta #706, seis lecturas de todas las partidas: cuatro al guardar y dos al volver.
    assert contar(al_guardar).lecturas + contar(al_volver).lecturas == 2


def test_solo_marcar_un_agrupador_lee_las_partidas_una_vez(client):
    presupuesto, _ = con_control_de_obra(client, _losas)
    # La etiqueta y el nombre corto de la «LOSA N1» van como estaban: `etiquetar` y `nombrar`
    # corren y no cambian nada.
    datos = _lo_que_envia(client, presupuesto, {}, [losa(1, 2)])
    assert f"nombre-partida-{partida_de_opus(losa(1, 1)).pk}" in datos  # control

    al_guardar, _, html = _enviar(client, presupuesto, datos)

    assert contar(al_guardar) == Conteo(arboles=1, lecturas=1)
    assert mensajes(html) == ["1 partida de control elegida y 2 réplicas en los demás lotes."]
    assert _de_la_losa(2) == [
        (1, losa(1, 2), "N2", ""),
        (2, losa(2, 2), "N2", ""),
        (3, losa(3, 2), "N2", ""),
    ]
    assert _de_la_losa(1) == [
        (1, losa(1, 1), "N1", ""),
        (2, losa(2, 1), "N1", ""),
        (3, losa(3, 1), "N1", ""),
    ]


@pytest.mark.parametrize("marca", [False, True], ids=["sin-marcar", "marcando"])
def test_las_partidas_se_leen_con_el_presupuesto_ya_bloqueado(client, marca):
    presupuesto, _ = con_control_de_obra(client, _losas)

    al_guardar, _, _ = _guardar(client, presupuesto, marca=marca)

    # `etiquetar`, `nombrar` y `elegir` vuelven a pedir el candado: cuenta el primero.
    antes, bajo = alrededor_del_candado(al_guardar, de=Presupuesto)
    assert contar(antes) == Conteo(arboles=0, lecturas=0)
    assert partidas_leidas(antes) == 0
    assert contar(bajo) == Conteo(arboles=int(marca), lecturas=1)


def test_la_lectura_sin_el_arbol_no_sirve_para_elegir_ni_para_los_pendientes():
    obra, control = crear_obra(), crear_usuario("control")
    presupuesto = _losas(obra, control)
    la_losa_n2 = [renglon_de_opus(presupuesto, losa(1, 2))]

    with transaction.atomic():
        sin_el_arbol = partidas.lectura_para_guardar(presupuesto)
        with pytest.raises(ValueError, match="no armó el árbol"):
            partidas.elegir(control, presupuesto, la_losa_n2, lectura=sin_el_arbol)
        with pytest.raises(ValueError, match="no armó el árbol"):
            partidas.pendientes(presupuesto, sin_el_arbol)
        # Control: con el árbol, sí elige.
        con_el_arbol = partidas.lectura_para_guardar(presupuesto, con_el_arbol=True)
        eleccion = partidas.elegir(control, presupuesto, la_losa_n2, lectura=con_el_arbol)

    assert len(eleccion.creadas) == 3
    assert _de_la_losa(2) == [
        (1, losa(1, 2), "N2", ""),
        (2, losa(2, 2), "N2", ""),
        (3, losa(3, 2), "N2", ""),
    ]


def test_una_etiqueta_que_no_es_un_nivel_se_rechaza_y_no_guarda_nada(client):
    presupuesto, _ = con_control_de_obra(client, _losas)

    _, _, html = _guardar(client, presupuesto, etiqueta="Azotea", marca=True)

    (mensaje,) = mensajes(html)
    assert (
        "«Azotea» no es un nivel del edificio (PB, N1…N9, o ninguno: todo el edificio)" in mensaje
    )
    # Ni la etiqueta, ni el nombre corto, ni la losa marcada: la propuesta y sin nombre.
    assert _de_la_losa(1) == [
        (1, losa(1, 1), "N1", ""),
        (2, losa(2, 1), "N1", ""),
        (3, losa(3, 1), "N1", ""),
    ]
    assert _de_la_losa(2) == []


def test_si_la_eleccion_se_rechaza_no_se_guardan_la_etiqueta_ni_el_nombre_corto(client):
    """`elegir` corre después de etiquetar y nombrar, en la misma transacción: su rechazo nombra la
    partida con el nombre corto que se acaba de poner, y nada queda guardado. El concepto está
    dentro de la «LOSA N1» (el formulario de una pantalla vieja, de antes de elegirla)."""
    presupuesto, _ = con_control_de_obra(client, _losas)
    cambios = _de_la_rama(partida_de_opus(losa(1, 1)), "N3", "Losa del primero")
    datos = _lo_que_envia(client, presupuesto, cambios, [concepto_de_la_losa(1, 1, MALLA_DE_LOSA)])

    _, _, html = _enviar(client, presupuesto, datos)

    assert mensajes(html) == [
        "«LOSA N1 › Malla electrosoldada en losa» está dentro de la partida «Losa del primero»."
    ]
    assert _de_la_losa(1) == [
        (1, losa(1, 1), "N1", ""),
        (2, losa(2, 1), "N1", ""),
        (3, losa(3, 1), "N1", ""),
    ]
    assert not PartidaDeControl.objects.filter(
        renglon__opus_id=concepto_de_la_losa(1, 1, MALLA_DE_LOSA)
    ).exists()


def test_guardar_en_el_sucesor_de_la_rama_modelo_lee_las_partidas_una_vez(client):
    # El Edificio 3 sucede a la rama modelo, el Edificio 1, que se rehízo en Opus con otros ID.
    presupuesto, _ = con_control_de_obra(client, rama_modelo_rehecha)
    datos = _lo_que_envia(client, presupuesto, _de_la_rama(partida_de_opus(3020), "N5", "Muro uno"))

    al_guardar, _, html = _enviar(client, presupuesto, datos)

    # El formulario trae las cuatro de la rama: hasta #706, sus réplicas eran todas las vigentes, y
    # se leían una vez al etiquetar y otra al nombrar.
    assert contar(al_guardar) == Conteo(arboles=0, lecturas=1)
    assert len(_con_partidas(al_guardar)) == 1
    # La del 3, la del 2, la del 4 y la del Edificio 1 rehecho.
    assert etiqueta_y_nombre_corto(3020, 2020, 4020, 51020) == [("N5", "Muro uno")] * 4
    # La clave retirada, la «Muro N1» del Edificio 1 de antes, conserva lo que tenía.
    assert etiqueta_y_nombre_corto(1020) == [("N1", "")]
    assert mensajes(html) == [
        "1 etiqueta de ubicación cambiada y 3 réplicas en los demás lotes.",
        "1 nombre corto cambiado y 3 réplicas en los demás lotes.",
    ]


def test_en_la_rama_modelo_rehecha_la_etiqueta_de_una_replica_se_rechaza(client):
    presupuesto, _ = con_control_de_obra(client, rama_modelo_rehecha)
    # El campo de la réplica, que el formulario no trae, a mano.
    datos = _lo_que_envia(
        client, presupuesto, {f"etiqueta-partida-{partida_de_opus(2020).pk}": "N5"}, a_mano=True
    )

    _, _, html = _enviar(client, presupuesto, datos)

    assert mensajes(html) == [
        "La etiqueta de «Muro N1 · Entrega de Edificio 2» se cambia en la rama modelo."
    ]
    assert etiqueta_y_nombre_corto(3020, 2020, 4020, 51020, 1020) == [("N1", "")] * 5


def _rehecha_sin_el_3(obra, control):
    """La rama modelo rehecha tras otra versión que retira el Edificio 3, el sucesor: lo sucede el
    Edificio 1 rehecho, y las del 3 quedan retiradas, cada una réplica de su posición."""
    presupuesto = rama_modelo_rehecha(obra, control)
    publicar_sintetico(obra, con_edificios(4, rehechos=(1,), sin=(3,)))
    return presupuesto


def test_guardar_en_el_segundo_sucesor_cambia_la_replica_retirada_y_no_la_clave(client):
    """Las réplicas de la posición, también las retiradas, cambian con la que manda; la clave
    retirada no (spec #702: la regla de hoy)."""
    presupuesto, _ = con_control_de_obra(client, _rehecha_sin_el_3)
    retiradas = set(vigente.partidas_retiradas(presupuesto))
    assert {partida_de_opus(3020), partida_de_opus(1020)} <= retiradas  # control
    datos = _lo_que_envia(
        client, presupuesto, {f"etiqueta-partida-{partida_de_opus(51020).pk}": "N5"}
    )

    al_guardar, _, html = _enviar(client, presupuesto, datos)

    assert contar(al_guardar) == Conteo(arboles=0, lecturas=1)
    assert len(_con_partidas(al_guardar)) == 1
    assert etiqueta_y_nombre_corto(51020, 2020, 4020, 3020) == [("N5", "")] * 4
    assert etiqueta_y_nombre_corto(1020) == [("N1", "")]
    assert mensajes(html) == ["1 etiqueta de ubicación cambiada y 3 réplicas en los demás lotes."]


# --- «Guardar sus conceptos» sobre una retirada --------------------------------------------


def _contraligas(edificio: int) -> list[int]:
    return [concepto_de_la_cimentacion(edificio, cual) for cual in CONTRALIGAS]


def _con_contraligas(obra, control):
    """Las cuatro contraligas del Edificio 1, la rama modelo, juntas en «Contraligas», con su
    réplica en el 2."""
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    renglones = [renglon_de_opus(presupuesto, i) for i in _contraligas(1)]
    partidas.juntar(control, presupuesto, renglones, "Contraligas")
    return presupuesto


def _sin_contraligas(obra, control):
    """`_con_contraligas` tras una versión sin las contraligas de ningún edificio: «Contraligas» y
    su réplica quedan retiradas, y su agrupador sigue."""
    presupuesto = _con_contraligas(obra, control)
    publicar_sintetico(
        obra, con_cimentacion_y_losas(sin_conceptos=[*_contraligas(1), *_contraligas(2)])
    )
    return presupuesto


def _guardar_sus_conceptos(client, presupuesto, partida) -> str:
    """El envío de «Guardar sus conceptos» armado a mano: la excavación y la losa plana de la
    cimentación del Edificio 1, que siguen en la vigente. El html de la pantalla a la que
    vuelve."""
    conceptos = [
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, cual)).pk
        for cual in (EXCAVACION, LOSA_PLANA)
    ]
    respuesta = client.post(
        pantalla_de_partidas(presupuesto),
        {"cambiar_conceptos": partida.pk, f"conceptos-partida-{partida.pk}": conceptos},
    )
    return client.get(respuesta.url).text


def _contraligas_de(presupuesto) -> list[PartidaDeControl]:
    suyas = PartidaDeControl.objects.filter(presupuesto=presupuesto, nombre_corto="Contraligas")
    return list(suyas)


def test_guardar_sus_conceptos_no_revive_una_partida_retirada(client):
    presupuesto, _ = con_control_de_obra(client, _sin_contraligas)
    contraligas = _contraligas_de(presupuesto)
    modelo = next(p for p in contraligas if p.modelo_id is None)
    assert len(contraligas) == 2  # control: la de la rama modelo y su réplica, retiradas

    html = _guardar_sus_conceptos(client, presupuesto, modelo)

    assert mensajes(html) == [
        "«CIMENTACION EDIFICIO › Contraligas» es una partida retirada: ya no le queda ninguno de"
        " sus conceptos."
    ]
    retirada = elemento(elemento(html, "[data-retiradas]"), f"[data-partida={modelo.pk}]")
    assert "ya no le queda ninguno de sus conceptos" in texto(retirada)
    # Siguen ligadas solo a sus contraligas retiradas: ni la excavación ni la losa plana.
    assert _ligados(contraligas) == sorted([*_contraligas(1), *_contraligas(2)])
    assert not set(vigente.partidas(presupuesto)) & set(contraligas)


def _ligados(partidas_) -> list[int]:
    """Los ID de Opus de los conceptos ligados a esas partidas."""
    ligados = ConceptoDeLaPartida.objects.filter(partida__in=partidas_)
    return sorted(ligados.values_list("renglon__opus_id", flat=True))


def test_guardar_sus_conceptos_cambia_los_de_una_vigente(client):
    presupuesto, _ = con_control_de_obra(client, _con_contraligas)
    modelo = next(p for p in _contraligas_de(presupuesto) if p.modelo_id is None)

    html = _guardar_sus_conceptos(client, presupuesto, modelo)

    assert mensajes(html)[0].startswith(
        "«CIMENTACION EDIFICIO › Contraligas» queda con 2 conceptos"
    )
    assert _ligados([modelo]) == [
        concepto_de_la_cimentacion(1, EXCAVACION),
        concepto_de_la_cimentacion(1, LOSA_PLANA),
    ]

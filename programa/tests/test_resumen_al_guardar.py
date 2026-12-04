"""«Programar en varios lotes» al guardar (spec #620, ticket #629): lo guardado se dice en un solo
mensaje, lo que no se pudo en un aviso por partida con cada porqué y sus lotes, y la pantalla
vuelve con los mismos lotes y la misma semana marcados.

Los datos (`m`, de `utiles.muros_de_conceptos`): tres lotes, «Entrega de Edificio 1» (Manzana 2),
«Entrega de Edificio 2» (Manzana 10) y «Entrega de Edificio 3» (Manzana 2), y cuatro partidas:
«MURO N1 › Cimbra de muro», «MURO N1 › Malla electrosoldada en muro» (el Edificio 3 no la trae),
«MURO N1 › Concreto en muro» y «MURO N2». Con `avance`, la «Cimbra de muro» del Edificio 2 está
capturada al 100 % y la del Edificio 3 al 50 %. Hoy es el martes 20/10/2026 (`conftest`): las
semanas que se programan son las del 26/10 (1), 02/11 (2), 09/11 (3) y 16/11 (4).

La captura que vuelve con su error lleva `data-trae-lo-mandado` (spec #699, ticket #700): con ella,
`static/js/recargar-al-elegir.js` conserva lo mandado al reagrupar (lo vigila en el navegador
`test_reagrupar_en_navegador.py`)."""

import re
from urllib.parse import parse_qsl, urlsplit

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import (
    con_edificios,
    muros_dentro_de_la_cimentacion,
    partida_de_opus,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
)
from programa.tests.utiles import Muros, muros_de_conceptos, programado, programar, semana
from tests.elementos import elemento, etiqueta, mensajes, texto
from tests.fotos_de_avance import capturar_con_foto
from tests.recargar_al_elegir import TRAE_LO_MANDADO

pytestmark = pytest.mark.django_db


@pytest.fixture
def m() -> Muros:
    return muros_de_conceptos()


@pytest.fixture
def avance(m, archivos_en_memoria) -> Muros:
    maistro = el_maistro(m.obra)
    capturar_con_foto(archivos_en_memoria, m.residente, m.obra, [m.cimbra(2)], 100, maistro=maistro)
    capturar_con_foto(archivos_en_memoria, m.residente, m.obra, [m.cimbra(3)], 50, maistro=maistro)
    return m


def _envio(m, lotes, semana_n: int, **pasos) -> dict:
    """Lo que manda la pantalla sin JavaScript. `pasos`: cimbra, malla, concreto o muro_n2."""
    datos = {
        f"paso-{m.clave(getattr(m, cual)(1))}": str(pasos.get(cual, ""))
        for cual in ("cimbra", "malla", "concreto", "muro_n2")
    }
    return {**datos, "lote": [m.lote(n).pk for n in lotes], "semana": semana(semana_n).isoformat()}


def _guardar(client, m, lotes, semana_n: int, **pasos):
    client.force_login(m.residente)
    return client.post(m.url, _envio(m, lotes, semana_n, **pasos), follow=True)


# ───────────── Lo guardado, en un solo mensaje ─────────────


def test_lo_guardado_se_dice_en_un_solo_mensaje_y_lo_que_no_se_pudo_en_un_aviso_por_partida(
    client, avance
):
    m = avance

    respuesta = _guardar(client, m, (1, 2, 3), 1, cimbra=50, malla=75)

    assert [programado(m.cimbra(n)) for n in (1, 2, 3)] == [{1: 50}, {}, {}]
    assert [programado(m.malla(n)) for n in (1, 2)] == [{1: 75}, {1: 75}]
    assert mensajes(respuesta.text) == [
        "Programa guardado para la semana del 26/10/2026: 3 actividades de 2 partidas.",
        "«MURO N1 › Cimbra de muro»: no se programó en 2 de 3 lotes. Ya está al 100 %: Entrega "
        "de Edificio 2. El paso no supera su avance: Entrega de Edificio 3 (50 %).",
        "«MURO N1 › Malla electrosoldada en muro»: no se programó en 1 de 3 lotes. No está en "
        "ese lote: Entrega de Edificio 3.",
    ]


def test_con_una_actividad_lo_dice_en_singular_y_con_la_semana_elegida(client, m):
    respuesta = _guardar(client, m, (1,), 2, muro_n2=25)

    assert programado(m.muro_n2(1)) == {2: 25}
    assert mensajes(respuesta.text) == [
        "Programa guardado para la semana del 02/11/2026: 1 actividad de 1 partida."
    ]


def test_no_cuenta_ni_avisa_lo_que_ya_estaba_asi(client, m):
    programar(m.residente, m.obra, m.concreto(1), 1, 50)

    respuesta = _guardar(client, m, (1, 2), 1, concreto=50)

    assert [programado(m.concreto(n)) for n in (1, 2)] == [{1: 50}, {1: 50}]
    assert mensajes(respuesta.text) == [
        "Programa guardado para la semana del 26/10/2026: 1 actividad de 1 partida."
    ]


# ───────────── Lo que no se pudo, un aviso por partida ─────────────


def test_borde_del_avance_un_paso_arriba_del_avance_si_se_programa(client, avance):
    m = avance

    respuesta = _guardar(client, m, (1, 2, 3), 1, cimbra=75, malla=75)

    assert [programado(m.cimbra(n)) for n in (1, 2, 3)] == [{1: 75}, {}, {1: 75}]
    assert mensajes(respuesta.text) == [
        "Programa guardado para la semana del 26/10/2026: 4 actividades de 2 partidas.",
        "«MURO N1 › Cimbra de muro»: no se programó en 1 de 3 lotes. Ya está al 100 %: Entrega "
        "de Edificio 2.",
        "«MURO N1 › Malla electrosoldada en muro»: no se programó en 1 de 3 lotes. No está en "
        "ese lote: Entrega de Edificio 3.",
    ]


@pytest.mark.parametrize(
    ("paso", "esperados"),
    [
        (
            75,
            [
                "Programa guardado para la semana del 26/10/2026: 1 actividad de 1 partida.",
                "«MURO N1 › Concreto en muro»: no se programó en 1 de 2 lotes. El programa no "
                "baja de una semana a otra: Entrega de Edificio 1.",
            ],
        ),
        (50, ["Programa guardado para la semana del 26/10/2026: 2 actividades de 1 partida."]),
    ],
    ids=["sube y bajaría", "borde: igual no baja"],
)
def test_el_programa_no_baja_de_una_semana_a_otra(client, m, paso, esperados):
    programar(m.residente, m.obra, m.concreto(1), 2, 50)

    respuesta = _guardar(client, m, (1, 2), 1, concreto=paso)

    assert programado(m.concreto(2)) == {1: paso}
    assert programado(m.concreto(1)) == ({2: 50} if paso == 75 else {1: 50, 2: 50})
    assert mensajes(respuesta.text) == esperados


def test_la_pendiente_para_control_de_obra_sale_con_su_porque(client):
    g = arboleda()
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())
    client.force_login(g.residente)
    datos = {
        "lote": [lote.pk for lote in vigente.lotes(g.presupuesto)],
        "semana": semana(1).isoformat(),
        f"paso-{vigente.posicion(g.muros(1)).clave}": "50",
    }

    respuesta = client.post(
        reverse("programa:en_masa", args=[g.presupuesto.pk]), datos, follow=True
    )

    assert [programado(g.muros(n)) for n in (1, 2, 3)] == [{}, {1: 50}, {1: 50}]
    assert mensajes(respuesta.text) == [
        "Programa guardado para la semana del 26/10/2026: 2 actividades de 1 partida.",
        "«Muros»: no se programó en 1 de 3 lotes. Pendiente para control de obra: Entrega de "
        "Edificio 1.",
    ]


def test_los_avisos_no_traen_la_frase_larga_que_si_dice_la_hoja_del_lote(client, avance):
    m = avance

    avisos = mensajes(_guardar(client, m, (1, 2, 3), 1, cimbra=50).text)
    hoja = client.post(
        reverse("programa:lote", args=[m.presupuesto.pk, m.lote(2).pk]),
        {f"paso-{m.cimbra(2).pk}-{semana(1).isoformat()}": "50"},
    ).text

    assert not [aviso for aviso in avisos if "no se programa" in aviso or "debe superar" in aviso]
    assert texto(elemento(hoja, "[data-rechazo]")) == (
        "«MURO N1 › Cimbra de muro · Entrega de Edificio 2» ya está al 100 %: no se programa."
    )


def _con_el_muro_n1_del_2_en_el_1(edificios: int):
    """`prototipo_de_cuatro_niveles` de `edificios` lotes tras una versión que pasó el «Muro N1»
    del Edificio 2 (2020) al 1, que ya tenía el suyo (1020, la clave): ese queda pendiente para
    control de obra y el Edificio 2 se queda sin «Muro N1». Devuelve (obra, control, lotes y la
    clave de la posición)."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=edificios)
    publicar_sintetico(obra, con_edificios(edificios, movidos={2020: 1000}))
    return obra, control, vigente.lotes(presupuesto), vigente.posicion(partida_de_opus(1020))


def _programar_el_muro_n1(client, control, lotes, muro_n1, paso: int):
    client.force_login(control)
    url = reverse("programa:en_masa", args=[muro_n1.presupuesto.pk])
    datos = {
        "lote": [lote.pk for lote in lotes],
        "semana": semana(1).isoformat(),
        f"paso-{muro_n1.clave}": str(paso),
    }
    return client.post(url, datos, follow=True)


def test_los_cinco_porques_van_en_su_orden_y_no_en_el_de_los_lotes(client, archivos_en_memoria):
    """Un lote por porqué: el 1 pendiente (su otro «Muro N1», el que llegó del 2, sí se
    programa), el 2 sin «Muro N1», el 3 al 100 %, el 4 con avance de 75 y el 5 con la semana
    siguiente programada a 50. El paso, 75."""
    obra, control, lotes, muro_n1 = _con_el_muro_n1_del_2_en_el_1(5)
    maistro = el_maistro(obra)
    for opus_id, avance in ((3020, 100), (4020, 75)):
        capturar_con_foto(
            archivos_en_memoria, control, obra, [partida_de_opus(opus_id)], avance, maistro=maistro
        )
    programar(control, obra, partida_de_opus(5020), 2, 50)

    respuesta = _programar_el_muro_n1(client, control, lotes, muro_n1, 75)

    assert programado(partida_de_opus(2020)) == {1: 75}
    assert mensajes(respuesta.text) == [
        "Programa guardado para la semana del 26/10/2026: 1 actividad de 1 partida.",
        "«Muro N1»: no se programó en 5 de 5 lotes. No está en ese lote: Entrega de Edificio 2. "
        "Pendiente para control de obra: Entrega de Edificio 1. Ya está al 100 %: Entrega de "
        "Edificio 3. El paso no supera su avance: Entrega de Edificio 4 (75 %). El programa no "
        "baja de una semana a otra: Entrega de Edificio 5.",
    ]


def test_el_lote_con_dos_partidas_rechazadas_por_dos_porques_cuenta_una_vez(
    client, archivos_en_memoria
):
    """En el Edificio 1 la clave queda pendiente y la que llegó del 2 ya está al 100 %: el lote se
    nombra en los dos porqués y cuenta uno de los que no se programaron."""
    obra, control, lotes, muro_n1 = _con_el_muro_n1_del_2_en_el_1(3)
    capturar_con_foto(
        archivos_en_memoria, control, obra, [partida_de_opus(2020)], 100, maistro=el_maistro(obra)
    )

    respuesta = _programar_el_muro_n1(client, control, lotes, muro_n1, 50)

    assert programado(partida_de_opus(3020)) == {1: 50}
    assert mensajes(respuesta.text) == [
        "Programa guardado para la semana del 26/10/2026: 1 actividad de 1 partida.",
        "«Muro N1»: no se programó en 2 de 3 lotes. No está en ese lote: Entrega de Edificio 2. "
        "Pendiente para control de obra: Entrega de Edificio 1. Ya está al 100 %: Entrega de "
        "Edificio 1.",
    ]


# ───────────── Hasta cinco lotes por porqué ─────────────


@pytest.mark.parametrize(
    ("al_100", "guardadas", "aviso"),
    [
        (
            5,
            5,
            "«Muro PB»: no se programó en 5 de 10 lotes. Ya está al 100 %: Entrega de Edificio 1, "
            "Entrega de Edificio 2, Entrega de Edificio 3, Entrega de Edificio 4 y Entrega de "
            "Edificio 5.",
        ),
        (
            6,
            4,
            "«Muro PB»: no se programó en 6 de 10 lotes. Ya está al 100 %: Entrega de Edificio 1, "
            "Entrega de Edificio 2, Entrega de Edificio 3, Entrega de Edificio 4, Entrega de "
            "Edificio 5 y 1 más.",
        ),
        (
            2,
            8,
            "«Muro PB»: no se programó en 2 de 10 lotes. Ya está al 100 %: Entrega de Edificio 1 y "
            "Entrega de Edificio 2.",
        ),
    ],
    ids=["cinco", "seis", "dos"],
)
def test_los_lotes_de_un_porque_se_nombran_hasta_cinco(
    client, archivos_en_memoria, al_100, guardadas, aviso
):
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=10)
    muro_pb = next(p for p in vigente.posiciones(presupuesto) if p.nombre == "Muro PB")
    lotes = vigente.lotes(presupuesto)
    de_cada_lote = {p.lote_id: p for p in muro_pb.partidas}
    terminadas = [de_cada_lote[lote.pk] for lote in lotes[:al_100]]
    capturar_con_foto(archivos_en_memoria, control, obra, terminadas, 100, maistro=el_maistro(obra))
    client.force_login(control)

    respuesta = client.post(
        reverse("programa:en_masa", args=[presupuesto.pk]),
        {
            "lote": [lote.pk for lote in lotes],
            "semana": semana(1).isoformat(),
            f"paso-{muro_pb.clave}": "50",
        },
        follow=True,
    )

    assert mensajes(respuesta.text) == [
        f"Programa guardado para la semana del 26/10/2026: {guardadas} actividades de 1 partida.",
        aviso,
    ]


# ───────────── Cuando nada cambió o nada se guardó ─────────────


def test_si_ya_estaba_asi_lo_dice_y_nada_mas(client, m):
    programar(m.residente, m.obra, m.cimbra(1), 1, 50)

    respuesta = _guardar(client, m, (1,), 1, cimbra=50)

    assert mensajes(respuesta.text) == ["Ya estaba así en esos lotes: no cambió nada."]


def test_si_solo_hubo_rechazos_sale_el_aviso_y_no_dice_que_guardo(client, avance):
    m = avance

    solo_rechazos = _guardar(client, m, (2,), 1, cimbra=50)
    control = _guardar(client, m, (1, 2), 1, cimbra=50)

    assert mensajes(solo_rechazos.text) == [
        "«MURO N1 › Cimbra de muro»: no se programó en 1 de 1 lote. Ya está al 100 %: Entrega de "
        "Edificio 2."
    ]
    assert mensajes(control.text) == [
        "Programa guardado para la semana del 26/10/2026: 1 actividad de 1 partida.",
        "«MURO N1 › Cimbra de muro»: no se programó en 1 de 2 lotes. Ya está al 100 %: Entrega de "
        "Edificio 2.",
    ]


# ───────────── Tras guardar, los lotes y la semana siguen marcados ─────────────


def _elegidos(html: str, campo: str) -> list[str]:
    return re.findall(rf'name="{campo}" value="([^"]*)" checked>', html)


def _marcados(html: str) -> list[str]:
    return _elegidos(elemento(html, "[data-lotes]"), "lote")


def _semana(html: str) -> list[str]:
    return _elegidos(elemento(html, "[data-semanas]"), "semana")


def _pasos(html: str) -> list[str]:
    """El paso elegido de cada partida de la lista, en su orden («» es «—»)."""
    return re.findall(
        r'name="paso-\d+" value="([^"]*)" checked>', elemento(html, "[data-partidas]")
    )


def test_tras_guardar_vuelve_con_los_lotes_y_la_semana_marcados_y_las_partidas_sin_cambio(
    client, m
):
    respuesta = _guardar(client, m, (1, 3), 2, muro_n2=50)

    assert programado(m.muro_n2(1)) == {2: 50}
    assert _marcados(respuesta.text) == [str(m.lote(1).pk), str(m.lote(3).pk)]
    assert _semana(respuesta.text) == [semana(2).isoformat()]
    assert _pasos(respuesta.text) == ["", "", "", ""]
    # A lo más un parámetro por lote y uno de la semana.
    vuelta = urlsplit(respuesta.redirect_chain[-1][0])
    assert vuelta.path == m.url
    assert parse_qsl(vuelta.query) == [
        ("lote", str(m.lote(1).pk)),
        ("lote", str(m.lote(3).pk)),
        ("semana", semana(2).isoformat()),
    ]


def test_tambien_vuelve_con_ellos_marcados_cuando_hubo_rechazos(client, avance):
    m = avance

    respuesta = _guardar(client, m, (1, 2, 3), 1, cimbra=50, malla=75)

    assert len(mensajes(respuesta.text)) == 3
    assert _marcados(respuesta.text) == [str(m.lote(n).pk) for n in (1, 2, 3)]
    assert _semana(respuesta.text) == [semana(1).isoformat()]


def test_desde_la_lista_de_lotes_llega_sin_nada_marcado(client, m):
    guardada = _guardar(client, m, (1, 3), 2, muro_n2=50)

    lista = client.get(reverse("programa:presupuesto", args=[m.presupuesto.pk])).text
    entrada = re.search(r'href="([^"]*)" data-a-varios-lotes', lista)[1]
    html = client.get(entrada).text

    assert _marcados(html) == [] and _semana(html) == []
    # Control: la vuelta de guardar, en la misma sesión, sí los trae.
    assert _marcados(guardada.text) == [str(m.lote(1).pk), str(m.lote(3).pk)]


def _ver_agrupado_por(client, m, html: str, agrupar: str):
    """Elige `agrupar` en el «Agrupar por» y pulsa «Ver»: el formulario, sin `action`, manda a
    la misma pantalla lo que conserva."""
    formulario = elemento(html, "[data-agrupar-lotes]")
    assert '<form method="get"' in formulario and "action=" not in formulario
    datos: dict[str, list[str]] = {"agrupar": [agrupar]}
    for nombre, valor in re.findall(r'type="hidden" name="([^"]+)" value="([^"]*)"', formulario):
        datos.setdefault(nombre, []).append(valor)
    return client.get(m.url, datos)


def test_el_agrupar_por_conserva_los_lotes_y_la_semana(client, m):
    guardada = _guardar(client, m, (1, 3), 2, muro_n2=50)

    html = _ver_agrupado_por(client, m, guardada.text, "manzana").text

    lotes = elemento(html, "[data-lotes]")
    assert _elegidos(elemento(lotes, '[data-grupo="Manzana 2"]'), "lote") == [
        str(m.lote(1).pk),
        str(m.lote(3).pk),
    ]
    manzana_10 = elemento(lotes, '[data-grupo="Manzana 10"]')
    assert _elegidos(manzana_10, "lote") == []
    assert f'value="{m.lote(2).pk}"' in manzana_10  # control: el 2 está, sin marcar
    assert _semana(html) == [semana(2).isoformat()]


def test_si_falta_algo_vuelve_con_lo_mandado_y_no_con_lo_de_la_vuelta(client, m):
    """Desde la vuelta de un guardado (el 1 y el 3, la del 02/11), se manda el 2, sin semana y
    con la cimbra a 50: la pantalla vuelve con eso, pasos incluidos."""
    vuelta = _guardar(client, m, (1, 3), 2, muro_n2=50).redirect_chain[-1][0]
    datos = {**_envio(m, (2,), 1, cimbra=50), "semana": ""}

    html = client.post(vuelta, datos).text

    assert "Marca al menos un lote" in elemento(html, "[data-error]")
    assert _marcados(html) == [str(m.lote(2).pk)]
    assert _semana(html) == []
    assert _pasos(html) == ["50", "", "", ""]
    assert programado(m.cimbra(2)) == {}


def test_con_un_error_el_agrupar_por_conserva_lo_de_la_direccion_y_no_lo_mandado(client, m):
    """Lo elegido sin guardar no sobrevive al «Agrupar por», que recarga la página: tras el error
    (se mandó el 2, sin semana), «Ver» vuelve con lo de la vuelta del guardado, el 1 y el 3 y la
    del 02/11."""
    vuelta = _guardar(client, m, (1, 3), 2, muro_n2=50).redirect_chain[-1][0]
    con_error = client.post(vuelta, {**_envio(m, (2,), 1, cimbra=50), "semana": ""}).text
    assert _marcados(con_error) == [str(m.lote(2).pk)]  # control: la pantalla, con lo mandado

    html = _ver_agrupado_por(client, m, con_error, "manzana").text

    assert _marcados(html) == [str(m.lote(1).pk), str(m.lote(3).pk)]
    assert _semana(html) == [semana(2).isoformat()]


def test_la_captura_lleva_la_marca_de_la_que_volvio_con_su_error_solo_con_el_error(client, m):
    """`data-trae-lo-mandado` (ticket #700): con ella, recargar-al-elegir.js conserva al reagrupar
    lo que la captura trae, cambiado o no. Solo la lleva la pantalla que vuelve con su error."""
    client.force_login(m.residente)
    desde_la_lista = client.get(m.url).text
    de_guardar = _guardar(client, m, (1, 3), 2, muro_n2=50).text

    con_error = client.post(m.url, _envio(m, (), 1, cimbra=50)).text

    for html in (desde_la_lista, de_guardar):
        assert TRAE_LO_MANDADO not in etiqueta(html, "[data-programar]")
        assert TRAE_LO_MANDADO not in html
        assert "data-error" not in html
    assert "Marca al menos un lote" in elemento(con_error, "[data-error]")
    assert TRAE_LO_MANDADO in etiqueta(con_error, "[data-programar]")
    # Control: en esa misma respuesta, el formulario del «Agrupar por» no la lleva.
    assert TRAE_LO_MANDADO not in elemento(con_error, "[data-agrupar-lotes]")

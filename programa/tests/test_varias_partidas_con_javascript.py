"""«Programar en varios lotes» con JavaScript (ticket #630, `static/js/varias-partidas.js`), en
Chromium (fixture `navegador`): filtrar las partidas, poner el mismo paso a las de un agrupador,
marcar los lotes de todos o de un grupo, la cuenta de lo que se va a programar y lo que viaja al
guardar. Lo que viaja se lee de los campos del envío que hace el navegador.

Los datos (`m`, de `utiles.muros_de_conceptos`): tres lotes, «Entrega de Edificio 1» (Manzana 2,
Primera etapa), «Entrega de Edificio 2» (Manzana 10, sin etapa) y «Entrega de Edificio 3»
(Manzana 2, sin etapa), y cuatro partidas: con etiqueta «N1», bajo «MURO N1», «Cimbra de muro»,
«Malla electrosoldada en muro» (no está en el Edificio 3) y «Concreto en muro»; con «N2», «MURO
N2», que es su propio agrupador. El grupo «N1» llega abierto y el «N2», plegado. Hoy es el martes
20/10/2026 (`conftest`): se programan las semanas del 26/10, 02/11, 09/11 y 16/11."""

from urllib.parse import parse_qsl, urlencode

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from avance.tests.utiles import edificio_1_con_diez
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from programa.models import ActividadProgramada
from programa.tests.test_partida_de_varios_conceptos import cimentacion
from programa.tests.utiles import (
    Muros,
    muros_de_conceptos,
    programado,
    una_escalera_entre_dos_muros,
)
from tests.navegador import ESCRITORIO, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

CIMBRA = "Cimbra de muro"
MALLA = "Malla electrosoldada en muro"
CONCRETO = "Concreto en muro"
MURO_N2 = "MURO N2"
LAS_CUATRO = [CIMBRA, MALLA, CONCRETO, MURO_N2]


@pytest.fixture
def m() -> Muros:
    return muros_de_conceptos()


def _abrir(navegador, m, **consulta):
    ruta = m.url + (f"?{urlencode(consulta)}" if consulta else "")
    return abrir(navegador, m.residente, ruta, ESCRITORIO)


# ───────────── Las partidas ─────────────


def _renglon(pagina, m, cual: str):
    """El renglón de la partida del Edificio 1 `cual` (cimbra, malla, concreto o muro_n2)."""
    return pagina.locator(f"[data-partida='{m.clave(getattr(m, cual)(1))}']")


def _poner(pagina, m, cual: str, paso: str) -> None:
    """Elige el paso de la partida («» es «—»)."""
    _renglon(pagina, m, cual).locator(f"label:has(input[value='{paso}'])").click()


def _paso(pagina, m, cual: str) -> str:
    return _renglon(pagina, m, cual).locator("input:checked").get_attribute("value")


def _pasos(pagina, m) -> dict[str, str]:
    return {cual: _paso(pagina, m, cual) for cual in ("cimbra", "malla", "concreto", "muro_n2")}


def _a_la_vista(pagina) -> list[str]:
    """Lo propio de cada partida que se ve, en su orden (un grupo plegado no deja ver nada)."""
    return [
        renglon.locator("[data-propio]").inner_text()
        for renglon in pagina.locator("[data-partida]").all()
        if renglon.is_visible()
    ]


def _grupos_a_la_vista(pagina) -> list[str]:
    return [
        grupo.get_attribute("data-grupo")
        for grupo in pagina.locator("[data-partidas] [data-grupo]").all()
        if grupo.is_visible()
    ]


def _encabezado(pagina, agrupador: str):
    return pagina.locator("[data-agrupador]", has_text=agrupador)


def _filtrar(pagina, texto: str) -> None:
    pagina.locator("[data-filtro]").fill(texto)


# ───────────── El filtro ─────────────


def test_filtrar_malla_deja_solo_la_malla_bajo_su_agrupador(navegador, m):
    pagina = _abrir(navegador, m)
    assert _a_la_vista(pagina) == [CIMBRA, MALLA, CONCRETO]  # el «N2» llega plegado

    _filtrar(pagina, "malla")

    assert _a_la_vista(pagina) == [MALLA]
    assert _encabezado(pagina, "MURO N1").is_visible()
    assert _grupos_a_la_vista(pagina) == ["N1"]


@pytest.mark.parametrize(
    ("escrito", "a_la_vista"),
    [
        # En el agrupador: todas las suyas.
        ("muro n1", [CIMBRA, MALLA, CONCRETO]),
        # No busca en «— 25 50 75 100» ni en «· 3 lotes».
        ("25", []),
        ("lotes", []),
        # Control: el «N2», plegado, se abre porque trae algo a la vista.
        ("muro", LAS_CUATRO),
    ],
)
def test_el_filtro_busca_en_el_nombre_de_la_partida_y_no_en_los_controles(
    navegador, m, escrito, a_la_vista
):
    pagina = _abrir(navegador, m)

    _filtrar(pagina, escrito)

    assert _a_la_vista(pagina) == a_la_vista


def test_el_filtro_no_distingue_mayusculas_ni_acentos(navegador):
    c = cimentacion()
    pagina = abrir(
        navegador, c.control, reverse("programa:en_masa", args=[c.presupuesto.pk]), ESCRITORIO
    )

    _filtrar(pagina, "cimentación")
    en_el_agrupador = _a_la_vista(pagina)
    encabezado = _encabezado(pagina, "CIMENTACION EDIFICIO").is_visible()
    _filtrar(pagina, "LOSA")

    assert en_el_agrupador == ["Contraligas", "Losa plana de cimentación"]
    assert encabezado
    # En lo propio también, y deja fuera lo que no casa.
    assert _a_la_vista(pagina) == ["Losa plana de cimentación"]


def test_el_agrupador_que_se_queda_sin_nada_a_la_vista_se_esconde(navegador):
    """Con la escalera entre los dos «Muro N1» del mismo grupo (`una_escalera_entre_dos_muros`):
    escribir «escalera» esconde los dos encabezados «Muro N1», no solo sus partidas."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    presupuesto = una_escalera_entre_dos_muros(obra, control)
    pagina = abrir(
        navegador, control, reverse("programa:en_masa", args=[presupuesto.pk]), ESCRITORIO
    )

    def encabezados() -> list[str]:
        return [e.inner_text() for e in pagina.locator("[data-agrupador]").all() if e.is_visible()]

    assert encabezados() == ["Muro N1", "Escalera N1", "Muro N1"]

    _filtrar(pagina, "escalera")

    assert encabezados() == ["Escalera N1"]
    assert len(_a_la_vista(pagina)) == 1


def test_al_borrar_lo_escrito_vuelven_las_cuatro(navegador, m):
    pagina = _abrir(navegador, m)
    _filtrar(pagina, "malla")
    assert _a_la_vista(pagina) == [MALLA]

    _filtrar(pagina, "")

    assert _a_la_vista(pagina) == LAS_CUATRO


def test_lo_que_el_filtro_esconde_conserva_su_paso_y_se_guarda(navegador, m):
    pagina = _abrir(navegador, m)
    _poner(pagina, m, "cimbra", "50")
    _filtrar(pagina, "malla")
    _poner(pagina, m, "malla", "75")
    _lote(pagina, m, 1).check()
    _semana(pagina, "26/10")

    _guardar(pagina)

    assert programado(m.cimbra(1)) == {1: 50}
    assert programado(m.malla(1)) == {1: 75}
    assert programado(m.concreto(1)) == {} and programado(m.cimbra(2)) == {}


def test_enter_en_el_filtro_no_envia_el_formulario(navegador, m):
    pagina = _abrir(navegador, m)
    _poner(pagina, m, "cimbra", "50")
    _lote(pagina, m, 1).check()
    _semana(pagina, "26/10")
    _filtrar(pagina, "cimbra")
    # El envío se apunta y se detiene aquí: la prueba no espera una página que no llegaría.
    pagina.evaluate(
        """() => document.querySelector("form[data-programar]").addEventListener("submit", e => {
          window.enviado = true;
          e.preventDefault();
        })"""
    )

    pagina.locator("[data-filtro]").press("Enter")

    assert pagina.evaluate("window.enviado === true") is False
    assert pagina.locator("[data-filtro]").input_value() == "cimbra"
    assert _paso(pagina, m, "cimbra") == "50"
    assert ActividadProgramada.objects.count() == 0
    # Control: el botón sí envía, y se apunta.
    pagina.get_by_role("button", name="Programar en los lotes marcados").click()
    assert pagina.evaluate("window.enviado === true") is True


# ───────────── El control del agrupador ─────────────


def _poner_al_agrupador(pagina, agrupador: str, paso: str) -> None:
    pagina.locator(f"[data-poner='{agrupador}'] [data-paso='{paso}']").click()


def test_el_control_del_agrupador_pone_su_paso_a_todas_las_suyas(navegador, m):
    pagina = _abrir(navegador, m)

    _poner_al_agrupador(pagina, "MURO N1", "50")

    assert _pasos(pagina, m) == {"cimbra": "50", "malla": "50", "concreto": "50", "muro_n2": ""}


def test_despues_se_cambia_a_mano_la_que_va_distinta(navegador, m):
    pagina = _abrir(navegador, m)
    _poner_al_agrupador(pagina, "MURO N1", "50")

    _poner(pagina, m, "concreto", "75")

    assert _pasos(pagina, m) == {"cimbra": "50", "malla": "50", "concreto": "75", "muro_n2": ""}


def test_sin_cambio_en_el_control_del_agrupador_las_vuelve_a_todas(navegador, m):
    pagina = _abrir(navegador, m)
    _poner_al_agrupador(pagina, "MURO N1", "50")
    _poner(pagina, m, "concreto", "75")

    _poner_al_agrupador(pagina, "MURO N1", "")

    assert _pasos(pagina, m) == {"cimbra": "", "malla": "", "concreto": "", "muro_n2": ""}


def test_con_el_filtro_el_control_del_agrupador_solo_toca_las_que_se_ven(navegador, m):
    pagina = _abrir(navegador, m)
    _filtrar(pagina, "malla")

    _poner_al_agrupador(pagina, "MURO N1", "100")
    _filtrar(pagina, "")

    assert _pasos(pagina, m) == {"cimbra": "", "malla": "100", "concreto": "", "muro_n2": ""}


def test_la_partida_que_es_su_propio_agrupador_no_trae_el_control(navegador, m):
    pagina = _abrir(navegador, m)

    def control(cual: str):
        return pagina.locator(f"[data-bloque]:has([data-partida='{m.clave(getattr(m, cual)(1))}'])")

    assert control("muro_n2").locator("[data-poner]").count() == 0
    # Control: el de «MURO N1» sí, y a la vista.
    assert control("cimbra").locator("[data-poner]").is_visible()


# ───────────── La semana, los lotes y guardar ─────────────


def _lote(pagina, m, n: int):
    return pagina.locator(f"[data-lote='{m.lote(n).pk}'] input")


def _marcados(pagina, m) -> list[int]:
    return [n for n in (1, 2, 3) if _lote(pagina, m, n).is_checked()]


def _semana(pagina, dia: str) -> None:
    pagina.locator("[data-semanas] label", has_text=dia).click()


def _marcar_todos(pagina):
    return pagina.locator("[data-lotes] [data-marcar-todos]")


def _marcar_el_grupo(pagina, grupo: str):
    return pagina.locator(f"[data-lotes] [data-grupo='{grupo}'] [data-marcar-grupo]")


def test_marcar_los_3_lotes_los_marca_y_el_boton_pasa_a_desmarcarlos(navegador, m):
    pagina = _abrir(navegador, m)
    assert _marcar_todos(pagina).inner_text() == "Marcar los 3 lotes"

    _marcar_todos(pagina).click()
    marcados = _marcados(pagina, m)
    dice = _marcar_todos(pagina).inner_text()
    _marcar_todos(pagina).click()

    assert marcados == [1, 2, 3]
    assert dice == "Desmarcar los 3 lotes"
    assert _marcados(pagina, m) == []
    assert _marcar_todos(pagina).inner_text() == "Marcar los 3 lotes"


def test_por_manzana_marcar_los_2_de_la_manzana_2_marca_el_1_y_el_3(navegador, m):
    pagina = _abrir(navegador, m, agrupar="manzana")

    _marcar_el_grupo(pagina, "Manzana 2").click()

    assert _marcados(pagina, m) == [1, 3]
    assert _marcar_el_grupo(pagina, "Manzana 2").inner_text() == "Desmarcar los 2"
    # Control: el de la otra manzana, sin marcar, sigue ofreciendo marcar el suyo.
    assert _marcar_el_grupo(pagina, "Manzana 10").inner_text() == "Marcar los 1"


def test_sin_elegir_agrupar_por_marcar_los_2_sin_etapa_marca_el_2_y_el_3(navegador, m):
    pagina = _abrir(navegador, m)

    _marcar_el_grupo(pagina, "Sin etapa").click()

    assert _marcados(pagina, m) == [2, 3]


def test_marcar_el_grupo_no_desmarca_el_que_ya_estaba_marcado(navegador, m):
    pagina = _abrir(navegador, m, agrupar="manzana")
    _lote(pagina, m, 1).check()
    assert _marcar_el_grupo(pagina, "Manzana 2").inner_text() == "Marcar los 2"

    _marcar_el_grupo(pagina, "Manzana 2").click()

    assert _marcados(pagina, m) == [1, 3]


def test_con_agrupar_por_ninguno_solo_esta_el_de_marcar_los_3_lotes(navegador, m):
    pagina = _abrir(navegador, m, agrupar="ninguno")

    assert pagina.locator("[data-marcar-grupo]").count() == 0
    # Control: el de todos sí está, a la vista.
    assert _marcar_todos(pagina).is_visible()
    assert _marcar_todos(pagina).inner_text() == "Marcar los 3 lotes"


def test_marcar_a_mano_todos_los_suyos_cambia_el_boton_a_desmarcar(navegador, m):
    pagina = _abrir(navegador, m, agrupar="manzana")

    for n in (1, 2, 3):
        _lote(pagina, m, n).check()

    expect(_marcar_todos(pagina)).to_have_text("Desmarcar los 3 lotes")
    expect(_marcar_el_grupo(pagina, "Manzana 2")).to_have_text("Desmarcar los 2")
    _lote(pagina, m, 3).uncheck()
    expect(_marcar_todos(pagina)).to_have_text("Marcar los 3 lotes")
    expect(_marcar_el_grupo(pagina, "Manzana 2")).to_have_text("Marcar los 2")
    # Control: la Manzana 10 sigue con todos los suyos marcados.
    expect(_marcar_el_grupo(pagina, "Manzana 10")).to_have_text("Desmarcar los 1")


def test_marcar_no_recarga_la_pagina(navegador, m):
    pagina = _abrir(navegador, m)
    _poner(pagina, m, "cimbra", "50")

    _marcar_todos(pagina).click()

    assert _marcados(pagina, m) == [1, 2, 3]
    assert _paso(pagina, m, "cimbra") == "50"


def test_con_javascript_se_ven_el_filtro_el_control_del_agrupador_los_de_marcar_y_la_cuenta(
    navegador, m
):
    """El control de `test_varias_partidas.py::…_llegan_ocultos`."""
    pagina = _abrir(navegador, m, agrupar="manzana")

    assert pagina.locator("[data-filtro]").is_visible()
    assert pagina.locator("[data-poner='MURO N1']").is_visible()
    assert _marcar_todos(pagina).is_visible()
    assert _marcar_el_grupo(pagina, "Manzana 2").is_visible()
    assert _marcar_el_grupo(pagina, "Manzana 10").is_visible()
    assert pagina.locator("[data-lo-que-se-programa]").is_visible()


# ───────────── La cuenta ─────────────


def _cuenta(pagina):
    return pagina.locator("[data-lo-que-se-programa]")


def test_al_llegar_la_cuenta_dice_cero_y_se_anuncia_al_lector_de_pantalla(navegador, m):
    pagina = _abrir(navegador, m)

    expect(_cuenta(pagina)).to_have_text("0 partidas con paso × 0 lotes = 0 actividades")
    assert _cuenta(pagina).get_attribute("aria-live") == "polite"


def test_con_una_partida_y_un_lote_la_cuenta_va_en_singular(navegador, m):
    pagina = _abrir(navegador, m)

    _poner(pagina, m, "cimbra", "50")
    _lote(pagina, m, 1).check()

    expect(_cuenta(pagina)).to_have_text("1 partida con paso × 1 lote = 1 actividad")


def test_el_control_del_agrupador_y_dos_lotes_dan_seis_actividades(navegador, m):
    pagina = _abrir(navegador, m)

    _poner_al_agrupador(pagina, "MURO N1", "50")
    _lote(pagina, m, 1).check()
    _lote(pagina, m, 2).check()

    expect(_cuenta(pagina)).to_have_text("3 partidas con paso × 2 lotes = 6 actividades")


def test_el_control_del_agrupador_rehace_la_cuenta(navegador, m):
    """Con los lotes ya marcados: lo último que cambia es el paso que pone el control."""
    pagina = _abrir(navegador, m)
    _lote(pagina, m, 1).check()
    _lote(pagina, m, 2).check()
    expect(_cuenta(pagina)).to_have_text("0 partidas con paso × 2 lotes = 0 actividades")

    _poner_al_agrupador(pagina, "MURO N1", "50")

    expect(_cuenta(pagina)).to_have_text("3 partidas con paso × 2 lotes = 6 actividades")


def test_volver_una_a_sin_cambio_la_saca_de_la_cuenta(navegador, m):
    pagina = _abrir(navegador, m)
    _poner_al_agrupador(pagina, "MURO N1", "50")
    _lote(pagina, m, 1).check()
    _lote(pagina, m, 2).check()

    _poner(pagina, m, "malla", "")

    expect(_cuenta(pagina)).to_have_text("2 partidas con paso × 2 lotes = 4 actividades")


def test_la_cuenta_cuenta_lo_que_el_filtro_esconde(navegador, m):
    pagina = _abrir(navegador, m)
    _poner_al_agrupador(pagina, "MURO N1", "50")
    _lote(pagina, m, 1).check()
    _lote(pagina, m, 2).check()

    _filtrar(pagina, "malla")

    assert _a_la_vista(pagina) == [MALLA]
    expect(_cuenta(pagina)).to_have_text("3 partidas con paso × 2 lotes = 6 actividades")


def test_marcar_los_lotes_con_el_boton_rehace_la_cuenta(navegador, m):
    pagina = _abrir(navegador, m)
    _poner(pagina, m, "cimbra", "50")

    _marcar_todos(pagina).click()

    expect(_cuenta(pagina)).to_have_text("1 partida con paso × 3 lotes = 3 actividades")


def _guardar(pagina) -> list[tuple[str, str]]:
    """Pulsa el botón de guardar, espera la página de vuelta y devuelve los campos que mandó el
    navegador, en su orden."""
    with (
        pagina.expect_navigation(),
        pagina.expect_request(lambda pedido: pedido.method == "POST") as pedido,
    ):
        pagina.get_by_role("button", name="Programar en los lotes marcados").click()
    return parse_qsl(pedido.value.post_data, keep_blank_values=True)


# ───────────── Lo que viaja ─────────────


def _nombres(campos) -> list[str]:
    return [nombre for nombre, _ in campos]


def test_el_envio_lleva_el_paso_solo_de_las_que_tienen_uno(navegador, m):
    pagina = _abrir(navegador, m)
    _poner(pagina, m, "cimbra", "50")
    _lote(pagina, m, 1).check()
    _lote(pagina, m, 2).check()
    _semana(pagina, "26/10")

    campos = _guardar(pagina)

    assert len(campos) == 5
    assert sorted(c for c in campos if c[0] != "csrfmiddlewaretoken") == sorted(
        [
            (f"paso-{m.clave(m.cimbra(1))}", "50"),
            ("lote", str(m.lote(1).pk)),
            ("lote", str(m.lote(2).pk)),
            ("semana", "2026-10-26"),
        ]
    )
    assert _nombres(campos).count("csrfmiddlewaretoken") == 1
    for cual in ("malla", "concreto", "muro_n2"):
        assert f"paso-{m.clave(getattr(m, cual)(1))}" not in _nombres(campos), cual
    # Y guardó: la cimbra al 50 en los dos lotes.
    assert [programado(m.cimbra(n)) for n in (1, 2, 3)] == [{1: 50}, {1: 50}, {}]


def test_con_101_partidas_el_envio_lleva_solo_las_dos_con_paso(navegador):
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    residente = crear_usuario("residente")
    asignar(residente, "residente", obra)
    otras = [f"Partida {i:02d}" for i in range(1, 100)]
    presupuesto = edificio_1_con_diez(obra, control, otras)[0].presupuesto
    pagina = abrir(
        navegador, residente, reverse("programa:en_masa", args=[presupuesto.pk]), ESCRITORIO
    )
    assert pagina.locator("[data-partida]").count() == 101
    renglones = [r for r in pagina.locator("[data-partida]").all() if r.is_visible()][:2]
    claves = [renglon.get_attribute("data-partida") for renglon in renglones]
    for renglon in renglones:
        renglon.locator("label:has(input[value='25'])").click()
    _marcar_todos(pagina).click()
    _semana(pagina, "26/10")

    campos = _guardar(pagina)

    assert len(campos) == 7
    assert [c for c in campos if c[0].startswith("paso-")] == [
        (f"paso-{clave}", "25") for clave in claves
    ]
    assert _nombres(campos).count("lote") == 3


def test_la_que_se_pone_en_50_y_vuelve_a_sin_cambio_no_viaja(navegador, m):
    pagina = _abrir(navegador, m)
    _poner(pagina, m, "cimbra", "50")
    _poner(pagina, m, "cimbra", "")
    _poner(pagina, m, "malla", "75")
    _lote(pagina, m, 1).check()
    _semana(pagina, "26/10")

    campos = _guardar(pagina)

    assert f"paso-{m.clave(m.cimbra(1))}" not in _nombres(campos)
    # Control: la que tiene paso sí viaja.
    assert (f"paso-{m.clave(m.malla(1))}", "75") in campos


def test_al_enviar_el_formulario_queda_como_estaba(navegador, m):
    """Lo que la caché de atrás y adelante devolvería tal cual al volver con «Atrás» (el Chromium
    de las pruebas no la usa): el envío no llega (204) y la página se queda como la dejó el
    script al mandarla. Los pasos siguen elegibles y como estaban, «—» incluidos."""
    pagina = _abrir(navegador, m)
    _poner(pagina, m, "cimbra", "50")
    _lote(pagina, m, 1).check()
    _semana(pagina, "26/10")
    pagina.route(
        "**/en-masa/**",
        lambda ruta: (
            ruta.fulfill(status=204) if ruta.request.method == "POST" else ruta.continue_()
        ),
    )

    # Como el botón, pero sin esperar una página que no llega.
    with pagina.expect_request(lambda pedido: pedido.method == "POST") as pedido:
        pagina.evaluate("document.querySelector('form[data-programar]').requestSubmit()")

    assert (f"paso-{m.clave(m.cimbra(1))}", "50") in parse_qsl(pedido.value.post_data)
    assert pagina.locator("[data-partida] input[type='radio']").count() == 20
    assert pagina.locator("[data-partida] input[type='radio']:disabled").count() == 0
    assert _pasos(pagina, m) == {"cimbra": "50", "malla": "", "concreto": "", "muro_n2": ""}


def test_al_volver_con_atras_la_cuenta_y_los_grupos_dicen_lo_que_devolvio_el_navegador(
    navegador, m
):
    """Tras guardar, «Atrás» pide otra vez la página de antes y el navegador le devuelve los pasos
    y los lotes que tenía, después de que corrió el script y sin avisar: la cuenta se rehace, y
    el grupo «N2», que llega plegado, se abre porque trae a «MURO N2» en 100 (historia 20: que no
    se reprograme sin verlo)."""
    pagina = _abrir(navegador, m)
    pagina.locator("[data-partidas] [data-grupo='N2'] summary").click()
    _poner(pagina, m, "muro_n2", "100")
    _poner(pagina, m, "cimbra", "50")
    _lote(pagina, m, 1).check()
    _semana(pagina, "26/10")
    _guardar(pagina)

    pagina.go_back()
    pagina.wait_for_load_state()

    expect(_cuenta(pagina)).to_have_text("2 partidas con paso × 1 lote = 2 actividades")
    expect(_renglon(pagina, m, "muro_n2")).to_be_visible()
    assert _pasos(pagina, m) == {"cimbra": "50", "malla": "", "concreto": "", "muro_n2": "100"}
    # Control: el «N1», el primero, llega abierto como siempre.
    expect(_renglon(pagina, m, "cimbra")).to_be_visible()


def test_tras_guardar_y_volver_con_atras_los_pasos_se_pueden_elegir_otra_vez(navegador, m):
    pagina = _abrir(navegador, m)
    _poner(pagina, m, "cimbra", "50")
    _lote(pagina, m, 1).check()
    _semana(pagina, "26/10")
    _guardar(pagina)

    pagina.go_back()
    pagina.wait_for_load_state()

    assert pagina.locator("[data-partida] input[type='radio']").count() == 20
    assert pagina.locator("[data-partida] input[type='radio']:disabled").count() == 0
    pagina.locator("[data-partidas] [data-grupo='N2'] summary").click()  # llega plegado
    for cual, paso in (("cimbra", "75"), ("malla", "25"), ("concreto", "100"), ("muro_n2", "")):
        _poner(pagina, m, cual, "50")
        _poner(pagina, m, cual, paso)
    assert _pasos(pagina, m) == {"cimbra": "75", "malla": "25", "concreto": "100", "muro_n2": ""}

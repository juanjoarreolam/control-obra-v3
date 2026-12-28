"""«Agregar por insumo», paso 2 (#640): «¿En qué lotes?». Los lotes vigentes de la obra como
casillas, todos marcados, agrupados por etapa o por manzana según el «Agrupar por»; con varios
presupuestos, bajo el suyo, y el presupuesto sin lotes es una casilla con su nombre. «Continuar»
lleva al paso de cantidades con los insumos y los lotes marcados en la dirección.

En la obra sintética (`arboleda()`), los lotes «Entrega de Edificio 1», «2» y «3»; para los
grupos, el Edificio 1 en «Manzana 2» y «Etapa 1» y los otros dos sin manzana ni etapa."""

import re
from html import unescape

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from compras import requisiciones
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, vigente
from presupuesto.models import Insumo
from presupuesto.tests.utiles import (
    cimentacion_fuera_de_los_lotes,
    de_los_cuatro_presupuestos,
    unica_cimentacion_fuera_de_los_lotes,
)
from tests.consultas import anotar_consultas, contar
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _con_manzana_y_etapa(g):
    """El Edificio 1 en «Manzana 2» y «Etapa 1»; los Edificios 2 y 3, sin manzana ni etapa."""
    manzana = ficha_del_lote.nueva_manzana(g.obra, "Manzana 2")
    etapa = ficha_del_lote.nueva_etapa(g.obra, "Etapa 1")
    ficha_del_lote.cambiar(g.muros(1).lote, manzana=manzana, etapa=etapa)


def _paso(client, requisicion, en_la_direccion):
    url = reverse("compras:agregar_por_insumo", args=[requisicion.pk])
    return client.get(url, en_la_direccion)


def _a_los_lotes(client, requisicion, *insumos, **mas):
    """«Continuar» del paso 1 con esos insumos: el paso de lotes."""
    return _paso(client, requisicion, {"insumo": [i.pk for i in insumos], "lotes": "1", **mas})


def _a_las_cantidades(client, requisicion, insumos, lotes=(), presupuestos=()):
    """«Continuar» del paso 2 con esos insumos, lotes y presupuestos sin lotes marcados."""
    return _paso(
        client,
        requisicion,
        {
            "insumo": [i.pk for i in insumos],
            "lote": [lote.pk for lote in lotes],
            "presupuesto": [p.pk for p in presupuestos],
            "cantidades": "1",
        },
    )


def _limpio(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def _casillas(html: str) -> list[tuple[str, bool]]:
    """Las casillas de lotes en ese HTML, en su orden: las de cada lote ([data-lote]) y la de
    «Fuera de los lotes» de un presupuesto ([data-fuera-de-los-lotes]), cada una con su nombre y si
    va marcada."""
    return [
        (texto(elemento(casilla, "[data-nombre]")), " checked" in casilla)
        for casilla in re.findall(
            r"<label data-(?:lote|fuera-de-los-lotes)=.*?</label>", html, flags=re.S
        )
    ]


def _grupos(html: str) -> list[tuple[str, list[str], list[str]]]:
    """De la tabla de lotes, cada grupo: su banda, sus casillas y las que van marcadas."""
    tabla = elemento(html, "[data-lotes-a-elegir]")
    return [
        (
            # La etiqueta y su cuenta, sin el botón de marcar el grupo.
            _limpio(
                re.sub(r"<button.*?</button>", "", elemento(grupo, "[data-banda]"), flags=re.S)
            ),
            [nombre for nombre, _ in _casillas(grupo)],
            [nombre for nombre, marcada in _casillas(grupo) if marcada],
        )
        for grupo in elementos(tabla, "[data-grupo]")
    ]


def test_agrupado_por_etapa_salen_todos_marcados_en_su_grupo(client, g):
    _con_manzana_y_etapa(g)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _a_los_lotes(client, borrador, g.insumo("MAT-CEM"), agrupar="etapa").text

    assert texto(elemento(html, "[data-titulo-del-paso]")) == "¿En qué lotes?"
    assert _grupos(html) == [
        ("Etapa 1 1", ["Entrega de Edificio 1"], ["Entrega de Edificio 1"]),
        (
            "Sin etapa 2",
            ["Entrega de Edificio 2", "Entrega de Edificio 3"],
            ["Entrega de Edificio 2", "Entrega de Edificio 3"],
        ),
    ]


def _conservados(formulario: str, nombre: str) -> list[str]:
    return re.findall(rf'<input type="hidden" name="{nombre}" value="([^"]*)"', formulario)


def test_agrupado_por_manzana_y_los_insumos_siguen_en_la_direccion(client, g):
    _con_manzana_y_etapa(g)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")

    html = _a_los_lotes(client, borrador, arena, cemento, agrupar="manzana").text

    assert _grupos(html) == [
        ("Manzana 2 1", ["Entrega de Edificio 1"], ["Entrega de Edificio 1"]),
        (
            "Sin manzana 2",
            ["Entrega de Edificio 2", "Entrega de Edificio 3"],
            ["Entrega de Edificio 2", "Entrega de Edificio 3"],
        ),
    ]
    # El «Agrupar por» vuelve a este paso con los mismos insumos…
    agrupar = elemento(html, "[data-agrupar-lotes]")
    assert _conservados(agrupar, "insumo") == [str(arena.pk), str(cemento.pk)]
    assert _conservados(agrupar, "lotes") == ["1"]
    # …y «Continuar» los lleva a las cantidades, con el «Agrupar por».
    continuar = elemento(html, "[data-lotes-por-insumo]")
    assert _conservados(continuar, "insumo") == [str(arena.pk), str(cemento.pk)]
    assert _conservados(continuar, "agrupar") == ["manzana"]


def test_sin_manzanas_ni_etapas_los_lotes_van_en_una_lista_sin_agrupar_por(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _a_los_lotes(client, borrador, g.insumo("MAT-CEM")).text

    assert "data-agrupar-lotes" not in html
    assert "Agrupar por" not in html
    assert "data-grupo" not in elemento(html, "[data-lotes-a-elegir]")
    # Con un solo presupuesto, sus lotes no van bajo su nombre.
    assert "data-nombre-del-presupuesto" not in html
    lista = elemento(html, "[data-sin-agrupar]")
    lotes = elementos(lista, "[data-lote]")
    assert [texto(elemento(lote, "[data-nombre]")) for lote in lotes] == [
        "Entrega de Edificio 1",
        "Entrega de Edificio 2",
        "Entrega de Edificio 3",
    ]
    assert all(" checked" in lote for lote in lotes)


def test_sin_javascript_los_botones_de_marcar_no_se_muestran(client, g):
    _con_manzana_y_etapa(g)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _a_los_lotes(client, borrador, g.insumo("MAT-CEM")).text

    tabla = elemento(html, "[data-lotes-a-elegir]")
    assert re.match(r"<button[^>]*\bhidden\b", elemento(tabla, "[data-marcar-todos]"))
    botones = elementos(tabla, "[data-marcar-grupo]")
    assert len(botones) == 2
    assert all(re.match(r"<button[^>]*\bhidden\b", boton) for boton in botones)
    # Control: las casillas sí salen, marcadas.
    assert len(re.findall(r'name="lote" value="\d+" checked', tabla)) == 3


# «Continuar».


def _elegidos(html: str) -> list[str]:
    """Lo que trae el paso de cantidades (#641) de su único insumo: los lotes y los presupuestos
    sin lotes de su tabla de lotes, por nombre, sin «Todos los lotes». Qué celdas trae cada uno lo
    prueba test_agregar_por_insumo_cantidades.py."""
    assert texto(elemento(html, "[data-titulo-del-paso]")) == "Las cantidades"
    tabla = elemento(html, "[data-lotes]")
    return [
        texto(elemento(fila, "[data-nombre]"))
        for fila in elementos(tabla, "[data-lote]")
        if not fila.startswith('<tr data-lote="todos"')
    ]


def test_continuar_sin_el_edificio_3_lleva_a_las_cantidades_con_el_1_y_el_2(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _a_las_cantidades(client, borrador, [cemento], [g.muros(1).lote, g.muros(2).lote]).text

    assert _elegidos(html) == ["Entrega de Edificio 1", "Entrega de Edificio 2"]
    insumos = elementos(elemento(html, "[data-insumos]"), "[data-insumo]")
    assert [texto(elemento(i, "[data-clave]")) for i in insumos] == ["MAT-CEM"]


def _lo_marcado(html: str) -> str:
    """La línea bajo el título de «Las cantidades»: lo marcado en el paso 2 y su «cambiar»."""
    return texto(elemento(html, "[data-lo-marcado]"))


def test_las_cantidades_nombran_los_lotes_marcados_con_su_liga_para_cambiarlos(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _a_las_cantidades(client, borrador, [cemento], [g.muros(1).lote, g.muros(3).lote]).text
    todos = _a_las_cantidades(
        client, borrador, [cemento], [g.muros(n).lote for n in (1, 2, 3)]
    ).text

    assert _lo_marcado(html) == "Entrega de Edificio 1, Entrega de Edificio 3 cambiar"
    assert _lo_marcado(todos) == "Todos los lotes (3) cambiar"
    liga = re.search(r'<a href="([^"]+)">cambiar</a>', elemento(html, "[data-lo-marcado]"))
    url = reverse("compras:agregar_por_insumo", args=[borrador.pk])
    de_vuelta = client.get(url + unescape(liga.group(1))).text
    assert texto(elemento(de_vuelta, "[data-titulo-del-paso]")) == "¿En qué lotes?"
    assert _conservados(elemento(de_vuelta, "[data-lotes-por-insumo]"), "insumo") == [
        str(cemento.pk)
    ]


def test_continuar_sin_ningun_lote_se_queda_y_lo_dice(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _a_las_cantidades(client, borrador, [g.insumo("MAT-CEM")]).text

    assert texto(elemento(html, "[data-titulo-del-paso]")) == "¿En qué lotes?"
    assert texto(elemento(html, "[data-mensajes]")) == "Marca al menos un lote."
    # Control: los lotes siguen ahí, para marcarlos.
    assert len(elementos(elemento(html, "[data-lotes-a-elegir]"), "[data-lote]")) == 3


def test_abrir_el_paso_de_lotes_no_pide_marcar(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _a_los_lotes(client, borrador, g.insumo("MAT-CEM")).text

    assert "Marca al menos un lote." not in html
    assert len(elementos(elemento(html, "[data-lotes-a-elegir]"), "[data-lote]")) == 3


def test_un_lote_de_otra_obra_tecleado_no_pasa_y_el_edificio_1_si(client, g):
    fresnos = arboleda(obra="Los Fresnos", sufijo="-f")  # los mismos lotes, otra obra
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _a_las_cantidades(
        client, borrador, [cemento], [fresnos.muros(2).lote, g.muros(1).lote]
    ).text

    assert _elegidos(html) == ["Entrega de Edificio 1"]


def test_solo_un_lote_de_otra_obra_tecleado_se_queda_en_el_paso(client, g):
    fresnos = arboleda(obra="Los Fresnos", sufijo="-f")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _a_las_cantidades(client, borrador, [g.insumo("MAT-CEM")], [fresnos.muros(1).lote]).text

    assert texto(elemento(html, "[data-titulo-del-paso]")) == "¿En qué lotes?"
    assert texto(elemento(html, "[data-mensajes]")) == "Marca al menos un lote."


# Varios presupuestos.


@pytest.fixture
def vivienda_y_urbanizacion():
    """Una obra con «Prototipo 10» (vivienda, los tres edificios en lotes) y «Accesos»
    (urbanización, sin lotes), con un residente."""
    obra = crear_obra("Los Fresnos")
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    publicados = de_los_cuatro_presupuestos(obra, "Prototipo 10", "Accesos", control=control)
    residente = crear_usuario("residente")
    asignar(residente, "residente", obra)
    return obra, publicados["Prototipo 10"], publicados["Accesos"], residente


def test_con_varios_presupuestos_los_lotes_van_bajo_el_suyo_y_el_sin_lotes_es_una_casilla(
    client, vivienda_y_urbanizacion
):
    obra, vivienda, urbanizacion, residente = vivienda_y_urbanizacion
    borrador = requisiciones.crear(residente, obra)
    client.force_login(residente)
    cemento = Insumo.objects.get(obra=obra, clave="MAT-CEM")

    html = _a_los_lotes(client, borrador, cemento).text

    de_vivienda = elemento(html, f'[data-presupuesto="{vivienda.pk}"]')
    assert texto(elemento(de_vivienda, "[data-nombre-del-presupuesto]")) == "Prototipo 10"
    lotes = elementos(de_vivienda, "[data-lote]")
    assert [texto(elemento(lote, "[data-nombre]")) for lote in lotes] == [
        "Entrega de Edificio 1",
        "Entrega de Edificio 2",
        "Entrega de Edificio 3",
    ]
    assert all(" checked" in lote for lote in lotes)
    de_urbanizacion = elemento(html, f'[data-presupuesto="{urbanizacion.pk}"]')
    assert "data-lote=" not in de_urbanizacion
    casilla = elemento(de_urbanizacion, f'[data-sin-lotes="{urbanizacion.pk}"]')
    assert texto(elemento(casilla, "[data-nombre]")) == "Accesos"
    assert f'name="presupuesto" value="{urbanizacion.pk}" checked' in casilla


def test_desmarcar_la_urbanizacion_no_la_lleva_a_las_cantidades_y_marcada_si(
    client, vivienda_y_urbanizacion
):
    obra, vivienda, urbanizacion, residente = vivienda_y_urbanizacion
    borrador = requisiciones.crear(residente, obra)
    client.force_login(residente)
    cemento = Insumo.objects.get(obra=obra, clave="MAT-CEM")
    lotes = vigente.lotes(vivienda)

    sin_ella = _a_las_cantidades(client, borrador, [cemento], lotes).text
    con_ella = _a_las_cantidades(client, borrador, [cemento], lotes, [urbanizacion]).text

    edificios = ["Entrega de Edificio 1", "Entrega de Edificio 2", "Entrega de Edificio 3"]
    assert _elegidos(sin_ella) == edificios
    assert _elegidos(con_ella) == [*edificios, "Accesos"]
    assert _lo_marcado(sin_ella) == "Todos los lotes (3) cambiar"
    assert _lo_marcado(con_ella) == "Todos los lotes (3), Accesos cambiar"


def test_un_presupuesto_con_lotes_tecleado_como_casilla_no_pasa(client, vivienda_y_urbanizacion):
    """La vivienda tecleada como casilla de presupuesto sin lotes, sin ninguno de sus lotes: no
    entra entera (con todos sus lotes como uno). Con uno de sus lotes, entra ese lote."""
    obra, vivienda, urbanizacion, residente = vivienda_y_urbanizacion
    borrador = requisiciones.crear(residente, obra)
    client.force_login(residente)
    cemento = Insumo.objects.get(obra=obra, clave="MAT-CEM")
    [uno, *_] = vigente.lotes(vivienda)

    con_la_urbanizacion = _a_las_cantidades(
        client, borrador, [cemento], [], [vivienda, urbanizacion]
    ).text
    sola = _a_las_cantidades(client, borrador, [cemento], [], [vivienda]).text
    con_su_lote = _a_las_cantidades(
        client, borrador, [cemento], [uno], [vivienda, urbanizacion]
    ).text

    assert _elegidos(con_la_urbanizacion) == ["Accesos"]
    assert texto(elemento(sola, "[data-titulo-del-paso]")) == "¿En qué lotes?"
    assert texto(elemento(sola, "[data-mensajes]")) == "Marca al menos un lote."
    assert _elegidos(con_su_lote) == ["Entrega de Edificio 1", "Accesos"]


def test_sin_presupuestos_con_lotes_el_paso_1_lleva_directo_a_las_cantidades(client):
    g = arboleda(nivel_de_lotificacion=None)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _a_los_lotes(client, borrador, g.insumo("MAT-CEM")).text

    assert _elegidos(html) == [g.presupuesto.nombre]
    # No hubo lotes que marcar: no hay qué nombrar ni a dónde volver a cambiarlos.
    assert "data-lo-marcado" not in html


# «Fuera de los lotes» (#732): la casilla del presupuesto con una posición que tiene todas sus
# partidas fuera de los lotes.


def _control():
    return get_user_model().objects.get(username="control")


EDIFICIOS = ["Entrega de Edificio 1", "Entrega de Edificio 2", "Entrega de Edificio 3"]


def _del_presupuesto(html: str, presupuesto) -> list[tuple[str, bool]]:
    return _casillas(elemento(html, f'[data-presupuesto="{presupuesto.pk}"]'))


def test_con_la_cimentacion_del_1_fuera_y_sin_replicas_ofrece_fuera_de_los_lotes_al_final(
    client, g
):
    unica_cimentacion_fuera_de_los_lotes(g.obra, _control())
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _a_los_lotes(client, borrador, g.insumo("MAT-CEM")).text

    assert g.presupuesto.nombre == "Arboleda sintético"
    assert _del_presupuesto(html, g.presupuesto) == [
        ("Entrega de Edificio 1", True),
        ("Entrega de Edificio 2", True),
        ("Entrega de Edificio 3", True),
        ("Fuera de los lotes", True),
    ]
    # «Continuar» la lleva a las cantidades con su propio parámetro, como los lotes.
    casilla = elemento(html, f'[data-fuera-de-los-lotes="{g.presupuesto.pk}"]')
    assert f'name="fuera" value="{g.presupuesto.pk}" checked' in casilla
    assert casilla in elemento(html, "[data-lotes-por-insumo]")


def test_sin_nada_fuera_de_los_lotes_no_lo_ofrece(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _a_los_lotes(client, borrador, g.insumo("MAT-CEM")).text

    assert _del_presupuesto(html, g.presupuesto) == [(n, True) for n in EDIFICIOS]
    assert "data-fuera-de-los-lotes" not in html
    assert 'name="fuera"' not in html


def test_con_la_del_2_fuera_y_las_del_1_y_3_en_su_lote_no_lo_ofrece(client, g):
    """Su posición tiene lotes: la de fuera no se ofrece."""
    cimentacion_fuera_de_los_lotes(g.obra, 2)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _a_los_lotes(client, borrador, g.insumo("MAT-CEM")).text

    assert _del_presupuesto(html, g.presupuesto) == [(n, True) for n in EDIFICIOS]
    assert "data-fuera-de-los-lotes" not in html


def test_agrupado_por_etapa_fuera_de_los_lotes_va_en_su_banda_despues_de_los_grupos(client, g):
    primera = ficha_del_lote.nueva_etapa(g.obra, "Primera")
    for n in (1, 2, 3):
        ficha_del_lote.cambiar(g.muros(n).lote, manzana=None, etapa=primera)
    unica_cimentacion_fuera_de_los_lotes(g.obra, _control())
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _a_los_lotes(client, borrador, g.insumo("MAT-CEM"), agrupar="etapa").text

    assert _grupos(html) == [
        ("Primera 3", EDIFICIOS, EDIFICIOS),
        ("Fuera de los lotes 1", ["Fuera de los lotes"], ["Fuera de los lotes"]),
    ]


# Lo que lee el paso 2 antes del cambio (#732), medido en la segunda petición, con la obra sin nada
# fuera de los lotes: 30 consultas, 31 desde la liga «Por pagar a contratistas» de General
# (#909), que cuenta toda página con menú, y 32 desde la de «Pagos» (#41). La pregunta nueva suma a
# lo más una.
CONSULTAS_ANTES = 32


def _anotadas(client, borrador, cemento):
    _a_los_lotes(client, borrador, cemento)  # la primera llena lo que se guarda en la sesión
    with anotar_consultas() as consultas:
        html = _a_los_lotes(client, borrador, cemento).text
    return consultas, html


def test_sin_nada_fuera_el_paso_2_no_lee_todas_las_partidas_y_hace_a_lo_mas_una_consulta_mas(
    client, g
):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    consultas, html = _anotadas(client, borrador, g.insumo("MAT-CEM"))

    assert contar(consultas).lecturas == 0
    assert len(consultas) <= CONSULTAS_ANTES + 1
    # Control: el paso salió, con sus tres lotes.
    assert _del_presupuesto(html, g.presupuesto) == [(n, True) for n in EDIFICIOS]


def test_con_la_cimentacion_del_1_fuera_el_paso_2_tampoco_lee_todas_las_partidas(client, g):
    unica_cimentacion_fuera_de_los_lotes(g.obra, _control())
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    consultas, html = _anotadas(client, borrador, g.insumo("MAT-CEM"))

    assert contar(consultas).lecturas == 0
    # Control: sí ofrece «Fuera de los lotes».
    assert _del_presupuesto(html, g.presupuesto)[-1] == ("Fuera de los lotes", True)

"""El tope de campos por envío en el paso de cantidades de «Agregar por insumo» (#644, spec #765).
Django rechaza un envío de más de DATA_UPLOAD_MAX_NUMBER_FIELDS campos (la app acepta 10 000):
con JavaScript solo viajan las celdas llenas (`test_agregar_por_insumo_ayudas_en_navegador.py`);
sin él viajan todas, y la pantalla cuyo envío pasa del tope lo avisa en un `<noscript>`, contando
lo que viaja: las celdas, la unidad y el motivo de cada insumo, su «Agregar otra partida» y el
«Agregar» que se pulsa, y el campo del CSRF.

En la obra sintética, dos insumos (cemento gris y arena) en los tres lotes son 12 celdas: los dos
piden en «Cimentación» y en «Muros» de cada edificio."""

import re
from decimal import Decimal as D
from html import unescape
from urllib.parse import parse_qs, urlencode

import pytest
from django.urls import reverse

from compras import captura_por_insumo, requisiciones
from compras.tests import test_agregar_otra_partida as otra_partida
from compras.tests.utiles import arboleda
from tests.elementos import elemento, texto
from tests.envio import como_datos, lo_que_manda

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def insumos(g):
    return [g.insumo("MAT-CEM"), g.insumo("MAT-ARE")]


@pytest.fixture
def borrador(g):
    return requisiciones.crear(g.residente, g.obra)


def _url(g, borrador, insumos) -> str:
    consulta = {
        "insumo": [insumo.pk for insumo in insumos],
        "lote": [g.muros(n).lote.pk for n in (1, 2, 3)],
        "cantidades": "1",
    }
    ruta = reverse("compras:agregar_por_insumo", args=[borrador.pk])
    return f"{ruta}?{urlencode(consulta, doseq=True)}"


def _sin_javascript(g, insumos, llenas) -> dict:
    """El envío como lo manda el navegador sin JavaScript: las 12 celdas, la unidad y el motivo de
    cada insumo; las de `llenas`, con su cantidad."""
    celdas = {
        f"q-{insumo.pk}-{partida.pk}": ""
        for insumo in insumos
        for n in (1, 2, 3)
        for partida in (g.cimentacion(n), g.muros(n))
    }
    return {
        **celdas,
        **llenas,
        **{f"unidad-{insumo.pk}": "" for insumo in insumos},
        **{f"motivo-{insumo.pk}": "" for insumo in insumos},
    }


def test_sin_javascript_las_12_celdas_rebasan_el_tope_de_8_y_django_rechaza_el_envio(
    client, settings, g, borrador, insumos
):
    de_la_app = settings.DATA_UPLOAD_MAX_NUMBER_FIELDS
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = 8
    client.force_login(g.residente)
    cemento = insumos[0]
    llenas = {f"q-{cemento.pk}-{g.muros(1).pk}": "2", f"q-{cemento.pk}-{g.cimentacion(1).pk}": "10"}

    respuesta = client.post(_url(g, borrador, insumos), _sin_javascript(g, insumos, llenas))

    assert respuesta.status_code == 400
    assert not borrador.renglones.exists()

    # Control: con el tope de la app, el mismo envío agrega sus dos renglones.
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = de_la_app
    respuesta = client.post(_url(g, borrador, insumos), _sin_javascript(g, insumos, llenas))

    assert respuesta.status_code == 302
    assert borrador.renglones.count() == 2


def _relleno(envio: dict, campos: int) -> dict:
    """`envio` con campos de relleno hasta llevar `campos`: Django los cuenta igual que los suyos y
    la pantalla los ignora."""
    return envio | {f"relleno-{n}": "" for n in range(campos - len(envio))}


@pytest.mark.parametrize(
    ("campos", "agrega"),
    [(1175, True), (10_000, True), (10_001, False)],
)
def test_la_app_acepta_10_000_campos_por_envio(client, g, borrador, insumos, campos, agrega):
    """Lo que midió #644 en Bosques Arboleda, 1 175 campos, sin bajar el tope de la app: se
    agregan los dos renglones. Al tope pasa; uno más, «Bad Request (400)»."""
    client.force_login(g.residente)
    cemento = insumos[0]
    llenas = {f"q-{cemento.pk}-{g.muros(1).pk}": "2", f"q-{cemento.pk}-{g.cimentacion(1).pk}": "10"}
    envio = _relleno(_sin_javascript(g, insumos, llenas), campos)
    assert len(envio) == campos

    respuesta = client.post(_url(g, borrador, insumos), envio)

    if agrega:
        assert respuesta.status_code == 302
        assert sorted((r.partida_id, r.cantidad) for r in borrador.renglones.all()) == sorted(
            [(g.muros(1).pk, D("2")), (g.cimentacion(1).pk, D("10"))]
        )
    else:
        assert respuesta.status_code == 400
        assert not borrador.renglones.exists()


def _aviso(html: str) -> str:
    return elemento(html, "[data-demasiadas-celdas]")


def _lo_que_manda(client, url) -> int:
    """Cuántos campos manda sin JavaScript la pantalla en `url`, leídos de su formulario."""
    return len(lo_que_manda(client.get(url).text, "[data-captura-por-insumo]"))


def test_la_pantalla_que_pasa_del_tope_de_campos_dice_que_hay_que_marcar_menos_lotes(
    client, settings, g, borrador, insumos
):
    client.force_login(g.residente)
    url = _url(g, borrador, insumos) + "&agrupar=etapa"
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = _lo_que_manda(client, url) - 1

    html = client.get(url).text

    aviso = _aviso(html)
    assert aviso.startswith("<noscript")
    assert texto(aviso) == (
        "Sin JavaScript, sus 12 celdas no caben en un envío. Vuelve a «¿En qué lotes?» y marca "
        "menos lotes."
    )
    # «¿En qué lotes?» lleva a ese paso con los mismos insumos (en orden de clave) y el mismo
    # «Agrupar por».
    (liga,) = re.findall(r'href="\?([^"]*)"', aviso)
    cemento, arena = insumos
    assert parse_qs(unescape(liga)) == {
        "insumo": [str(arena.pk), str(cemento.pk)],
        "lotes": ["1"],
        "agrupar": ["etapa"],
    }


def test_la_pantalla_que_cabe_justo_en_el_tope_no_lo_avisa(client, settings, g, borrador, insumos):
    client.force_login(g.residente)
    url = _url(g, borrador, insumos)
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = _lo_que_manda(client, url)

    html = client.get(url).text

    assert "data-demasiadas-celdas" not in html
    # Control: la pantalla sí trae sus 12 celdas.
    assert html.count('data-celda="q-') == 12


def test_la_unidad_y_el_motivo_de_cada_insumo_tambien_cuentan(
    client, settings, g, borrador, insumos
):
    """Con el tope en 13, las 12 celdas y el campo del CSRF cabrían; con la unidad y el motivo de
    cada insumo, no."""
    client.force_login(g.residente)
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = 13

    html = client.get(_url(g, borrador, insumos)).text

    assert texto(_aviso(html)).startswith("Sin JavaScript, sus 12 celdas no caben en un envío.")


def test_al_pulsar_agregar_otra_partida_su_boton_tambien_viaja(client, settings):
    """Sin JavaScript, «Agregar» de «Agregar otra partida» manda un campo más que el formulario:
    el botón pulsado (`agregar-otra`). Con el tope en lo que manda el formulario, Django rechaza
    ese envío: la pantalla avisa. Con uno más, cabe. La malla del muro por conceptos, en los
    edificios 1 y 2, ofrece «Cimentación» y el concreto (`test_agregar_otra_partida`)."""
    m = otra_partida._Muros()
    malla = m.g.insumo("MAT-MALLA")
    borrador = requisiciones.crear(m.g.residente, m.g.obra)
    client.force_login(m.g.residente)
    url = otra_partida._url(borrador, [malla], m.lotes(1, 2))
    html = client.get(url).text
    assert 'name="agregar-otra"' in elemento(html, "[data-otra-partida]")
    formulario = lo_que_manda(html, "[data-captura-por-insumo]")
    al_pulsarlo = como_datos([*formulario, ("agregar-otra", str(malla.pk))])

    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = len(formulario) + 1

    assert "data-demasiadas-celdas" not in client.get(url).text
    assert client.post(url, al_pulsarlo).status_code == 200

    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = len(formulario)

    assert texto(_aviso(client.get(url).text)).startswith("Sin JavaScript, sus ")
    assert client.post(url, al_pulsarlo).status_code == 400


def _captura_de(celdas: int, *, otras: list | None = None) -> captura_por_insumo.Captura:
    """Una captura de un insumo con tantas celdas, sin leer nada: solo se cuentan. `otras`: lo
    que ofrece su «Agregar otra partida»."""
    celda = captura_por_insumo.Celda(
        insumo=None,
        partida=None,
        posicion=1,
        agrupador="",
        propio="Muros",
        lote="1",
        nombre_del_lote="Entrega de Edificio 1",
        falta=D("4"),
        ya=D("0"),
    )
    lote = captura_por_insumo.EnLote("1", "Entrega de Edificio 1", [celda] * celdas)
    insumo = captura_por_insumo.DeInsumo(None, [lote], [], otras=otras or [])
    return captura_por_insumo.Captura([insumo], 0)


@pytest.mark.parametrize(("celdas", "avisa"), [(900, False), (901, True)])
def test_con_el_tope_en_903_avisa_la_pantalla_de_901_celdas(settings, celdas, avisa):
    """Un insumo sin «Agregar otra partida»: sus celdas, su unidad, su motivo y el campo del CSRF.
    900 celdas mandan 903 campos; 901, uno más."""
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = 903
    assert _captura_de(celdas).demasiadas_sin_javascript is avisa


@pytest.mark.parametrize(("celdas", "avisa"), [(900, False), (901, True)])
def test_el_insumo_con_agregar_otra_partida_manda_dos_campos_mas(settings, celdas, avisa):
    """Su `<select name="otra">` viaja y, al pulsarlo, su «Agregar»: 900 celdas mandan 905
    campos."""
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = 905
    captura = _captura_de(celdas, otras=["un grupo de «Agregar otra partida»"])
    assert captura.demasiadas_sin_javascript is avisa


def test_con_el_tope_de_la_app_901_celdas_no_lo_avisan(settings):
    """Antes avisaba, por la cifra fija de 900 celdas. Se cuenta en la captura, como las dos de
    arriba: en la pantalla, 901 celdas de un insumo piden 901 partidas con saldo."""
    captura = _captura_de(901)
    assert settings.DATA_UPLOAD_MAX_NUMBER_FIELDS == 10_000

    assert not captura.demasiadas_sin_javascript
    # Control: la misma captura manda 904 campos, y con el tope en 903 sí avisa.
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = 903
    assert captura.demasiadas_sin_javascript

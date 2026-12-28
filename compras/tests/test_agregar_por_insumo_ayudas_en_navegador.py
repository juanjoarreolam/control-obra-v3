"""Las ayudas del paso de cantidades de «Agregar por insumo», en Chromium (fixture `navegador`,
#644; static/js/agregar-por-insumo-ayudas.js): «lo que falta» por
lote y por insumo, «a cada lote», la suma en vivo de la lista y del pie, el motivo que aparece
solo cuando alguna celda rebasa y el envío que lleva solo las celdas llenas.

En la obra sintética, cada «Entrega de Edificio n» lleva «Cimentación», que sugiere 61.202 bulto
de cemento gris, y «Muros», que sugiere 4."""

import datetime
from decimal import Decimal as D
from urllib.parse import urlencode

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import unidades
from compras import previas, requisiciones
from compras.tests.test_agregar_otra_partida import MALLA_N1, _Muros
from compras.tests.utiles import arboleda
from tests.navegador import ALTO_DEL_PISO, CELULAR, ESCRITORIO, LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


@pytest.fixture
def arena(g):
    return g.insumo("MAT-ARE")


@pytest.fixture
def borrador(g):
    return requisiciones.crear(g.residente, g.obra)


def _ruta(g, borrador, insumos, **mas) -> str:
    ruta = reverse("compras:agregar_por_insumo", args=[borrador.pk])
    consulta = {
        "insumo": [insumo.pk for insumo in insumos],
        "lote": [g.muros(n).lote.pk for n in (1, 2, 3)],
        "cantidades": "1",
        **mas,
    }
    return f"{ruta}?{urlencode(consulta, doseq=True)}"


def _abrir(navegador, g, borrador, insumos, **mas):
    pagina = abrir(navegador, g.residente, _ruta(g, borrador, insumos, **mas), LAPTOP)
    expect(pagina.locator("[data-captura-por-insumo]")).to_be_visible()
    return pagina


@pytest.fixture
def paso(navegador, g, borrador, cemento):
    """El paso de cantidades con el cemento en los tres lotes, en «Todos los lotes»."""
    return _abrir(navegador, g, borrador, [cemento])


@pytest.fixture
def en_el_edificio_1(navegador, g, borrador, cemento):
    """El mismo, en el Edificio 1: sus celdas a la vista."""
    return _abrir(navegador, g, borrador, [cemento], ver=cemento.pk, en=g.muros(1).lote.pk)


def _celda(pagina, insumo, partida):
    return pagina.locator(f'[data-celda="q-{insumo.pk}-{partida.pk}"] input')


def _seccion(pagina, insumo):
    return pagina.locator(f'[data-de-insumo="{insumo.pk}"]')


def _capturado(pagina, insumo):
    return pagina.locator(f'[data-insumos] [data-insumo="{insumo.pk}"] [data-capturado]')


def _pie(pagina):
    return pagina.locator("[data-resumen]")


def test_lo_que_falta_de_un_lote_llena_solo_sus_celdas(paso, g, cemento):
    seccion = _seccion(paso, cemento)

    seccion.locator(f'[data-lote="{g.muros(1).lote.pk}"] [data-llenar-lote]').click()

    expect(_celda(paso, cemento, g.cimentacion(1))).to_have_value("61.202")
    expect(_celda(paso, cemento, g.muros(1))).to_have_value("4")
    for n in (2, 3):
        expect(_celda(paso, cemento, g.cimentacion(n))).to_have_value("")
        expect(_celda(paso, cemento, g.muros(n))).to_have_value("")
    expect(_capturado(paso, cemento)).to_have_text("65.202 bulto capturado")


def test_lo_que_falta_en_todos_sus_lotes_llena_el_insumo_entero_y_agregar_no_pide_motivo(
    paso, g, borrador, cemento
):
    _seccion(paso, cemento).get_by_role("button", name="Lo que falta, en todos sus lotes").click()

    for n in (1, 2, 3):
        expect(_celda(paso, cemento, g.cimentacion(n))).to_have_value("61.202")
        expect(_celda(paso, cemento, g.muros(n))).to_have_value("4")
    expect(_capturado(paso, cemento)).to_have_text("195.606 bulto capturado")
    expect(_pie(paso)).to_have_text("6 renglones nuevos")

    paso.get_by_role("button", name="Agregar a la requisición").click()

    expect(paso.locator("[data-captura-por-insumo]")).to_have_count(0)
    renglones = borrador.renglones.all()
    assert sorted((r.partida_id, r.cantidad, r.motivo_de_exceso) for r in renglones) == sorted(
        [(g.cimentacion(n).pk, D("61.202"), "") for n in (1, 2, 3)]
        + [(g.muros(n).pk, D("4"), "") for n in (1, 2, 3)]
    )


def test_la_lista_y_el_pie_cuentan_en_vivo(en_el_edificio_1, g, cemento):
    paso = en_el_edificio_1
    capturado = _capturado(paso, cemento).locator("[data-suma]")
    expect(capturado).to_have_text("0")
    expect(_pie(paso)).to_have_text("Sin cambios")

    _celda(paso, cemento, g.muros(1)).fill("2")
    expect(capturado).to_have_text("2")
    expect(_pie(paso)).to_have_text("1 renglón nuevo")

    _celda(paso, cemento, g.cimentacion(1)).fill("10")
    expect(capturado).to_have_text("12")
    expect(_pie(paso)).to_have_text("2 renglones nuevos")

    _celda(paso, cemento, g.muros(1)).fill("")
    expect(capturado).to_have_text("10")
    expect(_pie(paso)).to_have_text("1 renglón nuevo")


def _motivo(pagina, insumo):
    return pagina.locator(f'[data-motivo-de="{insumo.pk}"]')


def test_el_motivo_aparece_solo_cuando_alguna_celda_rebasa(en_el_edificio_1, g, cemento):
    paso = en_el_edificio_1
    muros = _celda(paso, cemento, g.muros(1))
    cimentacion = _celda(paso, cemento, g.cimentacion(1))
    expect(_motivo(paso, cemento)).to_be_hidden()

    muros.fill("4")
    expect(_motivo(paso, cemento)).to_be_hidden()
    expect(muros).not_to_have_attribute("data-rebasa", "")

    muros.fill("4.0001")
    expect(_motivo(paso, cemento)).to_be_visible()
    expect(muros).to_have_attribute("data-rebasa", "")
    expect(cimentacion).not_to_have_attribute("data-rebasa", "")

    muros.fill("4")
    expect(_motivo(paso, cemento)).to_be_hidden()
    expect(muros).not_to_have_attribute("data-rebasa", "")


def test_a_cada_lote_escribe_la_misma_cantidad_en_cada_lote_de_la_partida(paso, g, cemento):
    seccion = _seccion(paso, cemento)
    expect(paso.locator("[data-vistas] [data-vista='partida']")).to_have_attribute(
        "aria-current", "page"
    )
    muros = seccion.locator('tbody[data-si-lote="todos"] tr[data-partida]', has_text="Muros")

    # «a cada lote» se queda a la vista al escribir; la cuenta, solo con algo escrito.
    a_cada_lote = muros.locator("[data-por-lote]")
    expect(muros.locator(".por-insumo__a-cada-lote")).to_have_text("a cada lote")
    expect(a_cada_lote).to_be_hidden()

    muros.locator("input[data-a-cada-lote]").fill("2")

    expect(muros.locator(".por-insumo__a-cada-lote")).to_have_text("a cada lote")
    expect(a_cada_lote).to_have_text("2 × 3 lotes = 6 bulto")
    expect(muros.locator("[data-falta]")).to_contain_text("faltan 12 bulto")
    for n in (1, 2, 3):
        expect(_celda(paso, cemento, g.muros(n))).to_have_value("2")
        expect(_celda(paso, cemento, g.cimentacion(n))).to_have_value("")
    suma = _capturado(paso, cemento).locator("[data-suma]")
    expect(suma).to_have_text("6")

    # Al Edificio 2 sin volver a abrir el paso: lo escrito sigue ahí.
    seccion.locator(f'[data-lote="{g.muros(2).lote.pk}"] a').click()
    expect(_celda(paso, cemento, g.muros(2))).to_be_visible()
    _celda(paso, cemento, g.muros(2)).fill("3")

    expect(suma).to_have_text("7")
    expect(_celda(paso, cemento, g.muros(1))).to_have_value("2")
    # Ya no va la misma cantidad a cada uno: la cuenta no se dice.
    seccion.locator('[data-lote="todos"] a').click()
    expect(muros).to_be_visible()
    expect(a_cada_lote).to_be_hidden()

    muros.locator("input[data-a-cada-lote]").fill("1,250.5")

    expect(a_cada_lote).to_have_text("1,250.5 × 3 lotes = 3,751.5 bulto")


def test_con_dos_insumos_el_motivo_aparece_solo_en_el_que_rebasa(
    navegador, g, borrador, cemento, arena
):
    lote = g.muros(1).lote.pk
    paso = _abrir(navegador, g, borrador, [cemento, arena], ver=cemento.pk, en=lote)

    _celda(paso, cemento, g.muros(1)).fill("4.0001")
    expect(_motivo(paso, cemento)).to_be_visible()
    # La arena, sin nada que rebase: su motivo, escondido aunque se vea su sección.
    paso.locator(f'[data-insumos] [data-insumo="{arena.pk}"]').click()
    _seccion(paso, arena).locator(f'[data-lote="{lote}"] a').click()
    _celda(paso, arena, g.muros(1)).fill("0.8")

    expect(_seccion(paso, arena)).to_be_visible()
    expect(_motivo(paso, arena)).to_be_hidden()
    expect(_motivo(paso, cemento)).not_to_have_attribute("hidden", "")
    expect(_capturado(paso, cemento)).to_have_text("4.0001 bulto capturado")


def test_el_envio_lleva_solo_las_celdas_llenas(navegador, settings, g, borrador, cemento, arena):
    """Con el tope de campos por envío bajado a 8, las 12 celdas de dos insumos en tres lotes no
    cabrían (`test_agregar_por_insumo_tope_de_campos.py`, sin JavaScript)."""
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = 8
    paso = _abrir(navegador, g, borrador, [cemento, arena], ver=cemento.pk, en=g.muros(1).lote.pk)
    assert paso.locator("[data-celda] input").count() == 12
    _celda(paso, cemento, g.muros(1)).fill("2")
    _celda(paso, cemento, g.cimentacion(1)).fill("10")

    paso.get_by_role("button", name="Agregar a la requisición").click()

    expect(paso.locator("[data-captura-por-insumo]")).to_have_count(0)
    assert sorted((r.partida_id, r.cantidad) for r in borrador.renglones.all()) == sorted(
        [(g.muros(1).pk, D("2")), (g.cimentacion(1).pk, D("10"))]
    )


def test_a_1280_por_600_agregar_no_tapa_las_celdas(navegador, g, borrador, cemento, arena):
    """La ventana baja: el pie se queda al final del formulario. Se da clic (de prueba) en la
    última celda y, con la página arriba o hasta abajo, el pie no se encima en las tablas."""
    ruta = _ruta(g, borrador, [cemento, arena], ver=cemento.pk, en=g.muros(1).lote.pk)
    pagina = abrir(navegador, g.residente, ruta, LAPTOP, ALTO_DEL_PISO, barras=True)
    agregar = pagina.get_by_role("button", name="Agregar a la requisición")
    expect(agregar).to_be_visible()
    expect(_pie(pagina)).to_have_text("Sin cambios")

    # `trial`: la lleva a la vista y comprueba que el clic le llega a ella y no a lo que la tape.
    _celda(pagina, cemento, g.muros(1)).click(trial=True, timeout=5000)
    for hasta in (0, 10_000):
        pagina.evaluate(f"scrollTo(0, {hasta})")
        pie = pagina.locator(".envio").bounding_box()
        for marca in (
            "[data-insumos]",
            "[data-de-insumo]:visible [data-lotes]",
            "[data-de-insumo]:visible [data-partidas]",
        ):
            assert not _se_enciman(pie, pagina.locator(marca).bounding_box()), (hasta, marca)


def _se_enciman(una, otra) -> bool:
    return (
        una["x"] < otra["x"] + otra["width"]
        and otra["x"] < una["x"] + una["width"]
        and una["y"] < otra["y"] + otra["height"]
        and otra["y"] < una["y"] + una["height"]
    )


def test_por_agrupador_cambia_en_la_pagina_sin_perder_lo_escrito(en_el_edificio_1, g, cemento):
    paso = en_el_edificio_1
    seccion = _seccion(paso, cemento)
    muros = _celda(paso, cemento, g.muros(1))
    muros.fill("2")
    lote = g.muros(1).lote.pk

    paso.locator("[data-vistas] [data-vista='agrupador']").click()

    expect(seccion.locator(f'[data-agrupadores-de="{lote}"]')).to_be_visible()
    expect(muros).to_be_hidden()
    assert "vista=agrupador" in paso.url

    paso.locator("[data-vistas] [data-vista='partida']").click()

    expect(muros).to_be_visible()
    expect(muros).to_have_value("2")
    expect(seccion.locator(f'[data-agrupadores-de="{lote}"]')).to_be_hidden()
    assert "vista=" not in paso.url


def _renglones(borrador) -> set[tuple]:
    """(partida, lote, cantidad, motivo de exceso) de cada renglón."""
    return {
        (r.partida.nombre, r.lote.nombre, r.cantidad.normalize(), r.motivo_de_exceso)
        for r in borrador.renglones.select_related("partida", "lote__renglon")
    }


def test_enter_en_una_celda_agrega_a_la_requisicion_y_no_otra_partida(navegador):
    """La malla, el primer insumo, ofrece «Agregar otra partida»; Enter en una celda del cemento
    agrega lo escrito, no pulsa el «Agregar» de la malla."""
    m = _Muros()
    malla, cemento = m.g.insumo("MAT-MALLA"), m.g.insumo("MAT-CEM")
    borrador = requisiciones.crear(m.g.residente, m.g.obra)
    del_1 = m.partida("Cimentación", 1)
    ruta = reverse("compras:agregar_por_insumo", args=[borrador.pk])
    consulta = {
        "insumo": [malla.pk, cemento.pk],
        "lote": [del_1.lote_id],
        "cantidades": "1",
        "ver": cemento.pk,
        "en": del_1.lote_id,
    }
    paso = abrir(navegador, m.g.residente, f"{ruta}?{urlencode(consulta, doseq=True)}", LAPTOP)
    # La malla sí trae el botón que Enter pulsaba.
    expect(_seccion(paso, malla).locator('button[name="agregar-otra"]')).to_have_count(1)

    _celda(paso, cemento, del_1).fill("10")
    with paso.expect_navigation():
        _celda(paso, cemento, del_1).press("Enter")

    expect(paso.locator("[data-captura-por-insumo]")).to_have_count(0)
    assert _renglones(borrador) == {("Cimentación", "Entrega de Edificio 1", D("10"), "")}


def test_tras_agregar_otra_partida_elegir_otro_lote_la_conserva(navegador):
    """La malla en «Cimentación» con «Agregar otra partida», que vuelve a abrir la pantalla en el
    Edificio 1. Elegir después el Edificio 2 en la página no pierde la partida agregada: lo escrito
    en su celda pide el motivo, la pantalla vuelve en el Edificio 2 si falta, y con él se agrega."""
    m = _Muros()
    malla = m.g.insumo("MAT-MALLA")
    borrador = requisiciones.crear(m.g.residente, m.g.obra)
    del_1, del_2 = m.partida("Cimentación", 1), m.partida("Cimentación", 2)
    ruta = reverse("compras:agregar_por_insumo", args=[borrador.pk])
    consulta = {"insumo": malla.pk, "lote": [del_1.lote_id, del_2.lote_id], "cantidades": "1"}
    paso = abrir(navegador, m.g.residente, f"{ruta}?{urlencode(consulta, doseq=True)}", LAPTOP)
    paso.locator(f"#otra-{malla.pk}").select_option(f"{malla.pk}-{del_1.pk}")
    paso.locator('[data-otra-partida] button[name="agregar-otra"]').click()
    expect(_celda(paso, malla, del_1)).to_be_visible()

    _seccion(paso, malla).locator(f'[data-lote="{del_2.lote_id}"] a').click()
    expect(_celda(paso, malla, del_2)).to_be_visible()
    expect(_motivo(paso, malla)).to_be_hidden()
    # Sin sugerencia, cualquier cantidad rebasa.
    _celda(paso, malla, del_2).fill("5")
    expect(_motivo(paso, malla)).to_be_visible()
    _celda(paso, malla, m.partida(MALLA_N1, 2)).fill("3")

    paso.get_by_role("button", name="Agregar a la requisición").click()

    expect(_motivo(paso, malla).locator("[data-falta-motivo]")).to_have_text(
        "Rebasa el saldo por requisitar por 5 pza: escribe el motivo."
    )
    expect(_celda(paso, malla, del_2)).to_be_visible()
    expect(_celda(paso, malla, del_2)).to_have_value("5")
    assert not borrador.renglones.exists()

    _motivo(paso, malla).locator("input").fill("Para el firme")
    paso.get_by_role("button", name="Agregar a la requisición").click()

    expect(paso.locator("[data-captura-por-insumo]")).to_have_count(0)
    assert _renglones(borrador) == {
        ("Cimentación", "Entrega de Edificio 2", D("5"), "Para el firme"),
        (MALLA_N1, "Entrega de Edificio 2", D("3"), ""),
    }


@pytest.mark.parametrize(("ancho", "alto"), [(CELULAR, 44), (ESCRITORIO, 36)])
def test_lo_que_falta_de_cada_lote_es_del_alto_que_se_toca(
    navegador, g, borrador, cemento, ancho, alto
):
    """«lo que falta» de cada lote mide `--tactil`: 44 px en el celular y 36 con ratón."""
    pagina = abrir(navegador, g.residente, _ruta(g, borrador, [cemento], ver=cemento.pk), ancho)
    botones = _seccion(pagina, cemento).locator("[data-llenar-lote]")
    expect(botones.first).to_be_visible()

    assert botones.count() == 3
    for boton in botones.all():
        assert boton.bounding_box()["height"] >= alto - 0.5


# El saldo de la obra en el encabezado del insumo (#723): 194 bulto de cemento comprados antes del
# corte, sin partida de control, dejan 1.60612 bulto en la obra (1.6061 bulto, 80.306 kilo, 0.2294
# caja). Lo escrito en todas las celdas del insumo que pasa de él lo avisa, sin pedir motivo.


def _compra_previa(g, **cambios):
    """Como `_compra` de test_pantallas_de_previas: 194 bulto de cemento, sin partida."""
    datos = {
        "clave": "MAT-CEM",
        "cantidad": 194,
        "unidad": "bulto",
        "precio": 200,
        "fecha": datetime.date(2026, 8, 1),
        **cambios,
    }
    return previas.guardar(g.compras, g.obra, datos)


@pytest.fixture
def previa(g):
    return _compra_previa(g)


@pytest.fixture
def kilo(g, cemento):
    return unidades.definir(g.compras, cemento, "kilo", D("0.02"))


@pytest.fixture
def caja(g, cemento, kilo):
    return unidades.definir(g.compras, cemento, "caja", D("7"))


def _aviso_de_la_obra(pagina, insumo):
    """El aviso de rebasar el saldo de la obra, en el encabezado del insumo."""
    return _seccion(pagina, insumo).locator("[data-encabezado-del-insumo] [data-rebasa-la-obra]")


def _al_lote(pagina, insumo, edificio) -> None:
    """Muestra el lote del Edificio `edificio` en la sección del insumo, en la página."""
    _seccion(pagina, insumo).locator(f'[data-lote="{edificio.lote_id}"] a').click()


def test_el_aviso_del_saldo_de_la_obra_sale_al_rebasarlo_y_se_quita_al_bajar(
    previa, en_el_edificio_1, g, cemento
):
    paso = en_el_edificio_1
    aviso = _aviso_de_la_obra(paso, cemento)

    _celda(paso, cemento, g.muros(1)).fill("1")
    expect(aviso).to_be_hidden()

    _al_lote(paso, cemento, g.muros(2))
    _celda(paso, cemento, g.muros(2)).fill("1")
    expect(aviso).to_be_visible()
    expect(aviso).to_have_text("Rebasa el saldo de la obra: 1.6061 bulto.")
    # No pide motivo: ninguna celda pasa de su sugerencia.
    expect(_motivo(paso, cemento)).to_be_hidden()

    _celda(paso, cemento, g.muros(2)).fill("")
    expect(aviso).to_be_hidden()


def test_la_suma_justo_en_el_saldo_de_la_obra_no_avisa_y_un_diezmilesimo_mas_si(
    previa, en_el_edificio_1, g, cemento
):
    """0.39 + 1.1 + 0.1161 son 1.6061; sumadas en ese orden con los decimales del navegador darían
    1.6061000000000003, que pasaría del saldo."""
    paso = en_el_edificio_1
    aviso = _aviso_de_la_obra(paso, cemento)
    _celda(paso, cemento, g.cimentacion(1)).fill("0.39")
    _celda(paso, cemento, g.muros(1)).fill("1.1")
    _al_lote(paso, cemento, g.cimentacion(2))

    _celda(paso, cemento, g.cimentacion(2)).fill("0.1161")
    expect(_capturado(paso, cemento)).to_have_text("1.6061 bulto capturado")
    expect(aviso).to_be_hidden()

    _celda(paso, cemento, g.cimentacion(2)).fill("0.1162")
    expect(aviso).to_be_visible()


def test_lo_escrito_en_un_lote_que_no_se_ve_cuenta_para_el_aviso(
    previa, en_el_edificio_1, g, cemento
):
    paso = en_el_edificio_1
    aviso = _aviso_de_la_obra(paso, cemento)
    _celda(paso, cemento, g.muros(1)).fill("1")
    _al_lote(paso, cemento, g.muros(2))

    _celda(paso, cemento, g.muros(2)).fill("1")
    expect(aviso).to_be_visible()

    _al_lote(paso, cemento, g.muros(1))
    expect(_celda(paso, cemento, g.muros(1))).to_be_visible()
    expect(_celda(paso, cemento, g.muros(2))).to_be_hidden()
    expect(aviso).to_be_visible()
    expect(aviso).to_have_text("Rebasa el saldo de la obra: 1.6061 bulto.")


def test_en_kilo_el_aviso_compara_con_el_saldo_de_la_obra_en_kilo(
    previa, navegador, g, borrador, cemento, kilo
):
    paso = _abrir(
        navegador,
        g,
        borrador,
        [cemento],
        ver=cemento.pk,
        en=g.muros(1).lote.pk,
        **{f"unidad-{cemento.pk}": kilo.pk},
    )
    aviso = _aviso_de_la_obra(paso, cemento)
    _celda(paso, cemento, g.muros(1)).fill("50")
    _al_lote(paso, cemento, g.muros(2))

    _celda(paso, cemento, g.muros(2)).fill("30.306")
    expect(aviso).to_be_hidden()

    _celda(paso, cemento, g.muros(2)).fill("30.307")
    expect(aviso).to_be_visible()
    expect(aviso).to_have_text("Rebasa el saldo de la obra: 80.306 kilo = 1.6061 bulto de Opus.")


def test_el_aviso_cuenta_lo_que_la_requisicion_ya_lleva(previa, navegador, g, borrador, cemento):
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    paso = _abrir(navegador, g, borrador, [cemento], ver=cemento.pk, en=g.muros(2).lote.pk)
    aviso = _aviso_de_la_obra(paso, cemento)

    _celda(paso, cemento, g.muros(2)).fill("0.6061")
    expect(aviso).to_be_hidden()

    _celda(paso, cemento, g.muros(2)).fill("0.6062")
    expect(aviso).to_be_visible()
    expect(aviso).to_have_text("Rebasa el saldo de la obra: 0.6061 bulto.")


def test_en_caja_el_tope_del_aviso_va_hacia_abajo(previa, navegador, g, borrador, cemento, caja):
    """0.60612 bulto son 0.086588… caja: el tope es 0.0865. Al medio hacia arriba sería 0.0866, y
    0.0866 no avisaría."""
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    paso = _abrir(
        navegador,
        g,
        borrador,
        [cemento],
        ver=cemento.pk,
        en=g.muros(2).lote.pk,
        **{f"unidad-{cemento.pk}": caja.pk},
    )
    aviso = _aviso_de_la_obra(paso, cemento)

    _celda(paso, cemento, g.muros(2)).fill("0.0865")
    expect(aviso).to_be_hidden()

    _celda(paso, cemento, g.muros(2)).fill("0.0866")
    expect(aviso).to_be_visible()
    expect(aviso).to_have_text("Rebasa el saldo de la obra: 0.0865 caja = 0.6061 bulto de Opus.")


def test_a_cada_lote_cuenta_en_sus_tres_celdas_para_el_aviso(previa, paso, g, cemento):
    """0.6 a cada lote en «Muros»: 1.8 en sus tres celdas, que pasa de 1.6061."""
    muros = _seccion(paso, cemento).locator(
        'tbody[data-si-lote="todos"] tr[data-partida]', has_text="Muros"
    )

    muros.locator("input[data-a-cada-lote]").fill("0.6")

    expect(_capturado(paso, cemento)).to_have_text("1.8 bulto capturado")
    expect(_aviso_de_la_obra(paso, cemento)).to_be_visible()


def test_agotado_cualquier_cantidad_avisa(previa, navegador, g, borrador, cemento):
    """Con 2 bulto en el borrador, el saldo de la obra es -0.39388: el tope es cero."""
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("2"))
    paso = _abrir(navegador, g, borrador, [cemento], ver=cemento.pk, en=g.muros(2).lote.pk)
    aviso = _aviso_de_la_obra(paso, cemento)
    expect(aviso).to_be_hidden()

    _celda(paso, cemento, g.muros(2)).fill("0.0001")

    expect(aviso).to_be_visible()
    expect(aviso).to_have_text("Rebasa el saldo de la obra: 0 bulto.")


def test_con_dos_insumos_el_aviso_sale_solo_en_el_que_rebasa_su_saldo_de_la_obra(
    previa, navegador, g, borrador, cemento, arena
):
    """La arena, con 3 m3 comprados antes sin partida: le quedan 0.120024 m3 en la obra."""
    _compra_previa(g, clave="MAT-ARE", unidad="m3", cantidad=3)
    lote = g.muros(1).lote.pk
    paso = _abrir(navegador, g, borrador, [cemento, arena], ver=cemento.pk, en=lote)
    _celda(paso, cemento, g.muros(1)).fill("2")
    paso.locator(f'[data-insumos] [data-insumo="{arena.pk}"]').click()
    _seccion(paso, arena).locator(f'[data-lote="{lote}"] a').click()

    _celda(paso, arena, g.muros(1)).fill("0.1")
    expect(_aviso_de_la_obra(paso, cemento)).not_to_have_attribute("hidden", "")
    expect(_aviso_de_la_obra(paso, arena)).to_be_hidden()

    _celda(paso, arena, g.muros(1)).fill("0.13")
    expect(_aviso_de_la_obra(paso, arena)).to_be_visible()
    expect(_aviso_de_la_obra(paso, arena)).to_have_text("Rebasa el saldo de la obra: 0.12 m3.")
    expect(_aviso_de_la_obra(paso, cemento)).not_to_have_attribute("hidden", "")


def test_lo_que_falta_en_todos_sus_lotes_avisa_sin_pedir_motivo_y_se_agrega(
    previa, paso, g, borrador, cemento
):
    _seccion(paso, cemento).get_by_role("button", name="Lo que falta, en todos sus lotes").click()

    for n in (1, 2, 3):
        expect(_celda(paso, cemento, g.cimentacion(n))).to_have_value("61.202")
        expect(_celda(paso, cemento, g.muros(n))).to_have_value("4")
    expect(_aviso_de_la_obra(paso, cemento)).to_be_visible()
    expect(_motivo(paso, cemento)).to_be_hidden()

    paso.get_by_role("button", name="Agregar a la requisición").click()

    expect(paso.locator("[data-mensajes] [data-mensaje]")).to_have_text(
        [
            "Cemento gris agregado.",
            "Con esto se agota el saldo de la obra de Cemento gris: las compras previas a la fecha "
            "de corte ya cubren su explosión.",
        ]
    )
    assert sum(r.cantidad for r in borrador.renglones.all()) == D("195.606")
    assert borrador.renglones.count() == 6


def test_lo_que_rebasa_su_sugerencia_avisa_y_pide_motivo_tambien_al_volver(
    previa, en_el_edificio_1, g, borrador, cemento
):
    paso = en_el_edificio_1
    _celda(paso, cemento, g.muros(1)).fill("5")
    expect(_aviso_de_la_obra(paso, cemento)).to_be_visible()
    expect(_motivo(paso, cemento)).to_be_visible()

    paso.get_by_role("button", name="Agregar a la requisición").click()

    expect(_motivo(paso, cemento).locator("[data-falta-motivo]")).to_have_text(
        "Rebasa el saldo por requisitar por 1 bulto: escribe el motivo."
    )
    expect(_celda(paso, cemento, g.muros(1))).to_have_value("5")
    expect(_aviso_de_la_obra(paso, cemento)).to_be_visible()
    assert not borrador.renglones.exists()

    _motivo(paso, cemento).locator("input").fill("Colado extra")
    paso.get_by_role("button", name="Agregar a la requisición").click()

    expect(paso.locator("[data-captura-por-insumo]")).to_have_count(0)
    assert _renglones(borrador) == {("Muros", "Entrega de Edificio 1", D("5"), "Colado extra")}


def test_la_arena_sin_compras_previas_no_avisa_del_saldo_de_la_obra(
    previa, navegador, g, borrador, cemento, arena
):
    paso = _abrir(navegador, g, borrador, [cemento, arena], ver=arena.pk)

    _seccion(paso, arena).get_by_role("button", name="Lo que falta, en todos sus lotes").click()

    expect(_celda(paso, arena, g.muros(1))).to_have_value("0.8")
    expect(_seccion(paso, arena).locator("[data-rebasa-la-obra]")).to_have_count(0)
    expect(_seccion(paso, arena).locator("[data-saldo-de-la-obra]")).to_have_count(0)
    # Control: el cemento, en la misma pantalla, sí trae el saldo de la obra y su aviso.
    expect(_seccion(paso, cemento).locator("[data-saldo-de-la-obra]")).to_have_count(1)
    expect(_aviso_de_la_obra(paso, cemento)).to_have_count(1)

    paso.get_by_role("button", name="Agregar a la requisición").click()

    expect(paso.locator("[data-mensajes] [data-mensaje]")).to_have_text(["Arena agregado."])


def test_lo_escrito_en_agregar_otra_partida_cuenta_para_el_aviso(navegador, g, borrador, cemento):
    """Con 190 bulto comprados antes y 4 en los Muros del Edificio 1 del borrador, al cemento le
    quedan 1.60612 en la obra y los Muros del Edificio 1 no son celda: «Agregar otra partida» los
    trae, y lo escrito ahí también cuenta."""
    _compra_previa(g, cantidad=190)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("4"))
    paso = _abrir(navegador, g, borrador, [cemento], ver=cemento.pk, en=g.muros(1).lote.pk)
    paso.locator(f"#otra-{cemento.pk}").select_option(f"{cemento.pk}-{g.muros(1).pk}")
    paso.locator('[data-otra-partida] button[name="agregar-otra"]').click()
    otra = _celda(paso, cemento, g.muros(1))
    expect(otra).to_be_visible()
    aviso = _aviso_de_la_obra(paso, cemento)

    otra.fill("1.6061")
    expect(aviso).to_be_hidden()

    otra.fill("2")
    expect(aviso).to_be_visible()
    expect(aviso).to_have_text("Rebasa el saldo de la obra: 1.6061 bulto.")


# El pie cuenta aparte lo que se suma a lo que la requisición ya lleva (#764, spec #753): las
# celdas que dicen «ya lleva …» suman a su renglón al agregar (ADR 0026), no crean otro.


@pytest.fixture
def con_1_en_muros(g, borrador, cemento):
    """El borrador ya lleva 1 bulto de cemento en Muros del Edificio 1."""
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    return borrador


def test_el_pie_cuenta_aparte_lo_que_se_suma_a_lo_que_ya_lleva(
    con_1_en_muros, navegador, g, cemento
):
    paso = _abrir(navegador, g, con_1_en_muros, [cemento], ver=cemento.pk, en=g.muros(1).lote.pk)
    expect(_pie(paso)).to_have_text("Sin cambios")

    _celda(paso, cemento, g.muros(1)).fill("2")
    expect(_pie(paso)).to_have_text("1 se suma a lo que ya lleva")

    _celda(paso, cemento, g.cimentacion(1)).fill("10")
    expect(_pie(paso)).to_have_text("1 renglón nuevo · 1 se suma a lo que ya lleva")

    _celda(paso, cemento, g.muros(1)).fill("")
    expect(_pie(paso)).to_have_text("1 renglón nuevo")


def test_lo_que_se_suma_va_al_renglon_que_ya_lleva_al_agregar(
    con_1_en_muros, navegador, g, cemento
):
    paso = _abrir(navegador, g, con_1_en_muros, [cemento], ver=cemento.pk, en=g.muros(1).lote.pk)
    _celda(paso, cemento, g.muros(1)).fill("2")
    _celda(paso, cemento, g.cimentacion(1)).fill("10")
    expect(_pie(paso)).to_have_text("1 renglón nuevo · 1 se suma a lo que ya lleva")

    paso.get_by_role("button", name="Agregar a la requisición").click()

    expect(paso.locator("[data-captura-por-insumo]")).to_have_count(0)
    assert _renglones(con_1_en_muros) == {
        ("Muros", "Entrega de Edificio 1", D("3"), ""),
        ("Cimentación", "Entrega de Edificio 1", D("10"), ""),
    }


def test_a_cada_lote_cuenta_aparte_la_celda_que_ya_lleva(con_1_en_muros, navegador, g, cemento):
    paso = _abrir(navegador, g, con_1_en_muros, [cemento])
    muros = _seccion(paso, cemento).locator(
        'tbody[data-si-lote="todos"] tr[data-partida]', has_text="Muros"
    )

    muros.locator("input[data-a-cada-lote]").fill("2")

    expect(_pie(paso)).to_have_text("2 renglones nuevos · 1 se suma a lo que ya lleva")


# La suma en vivo lee lo escrito como el servidor (#764): la coma de miles solo en grupos de tres en
# toda la cifra (`almacen.cifras.sin_coma_de_miles`) y después, como `Decimal`, el exponente y el
# signo, nunca junto con la coma. Lo negativo cuenta como nada (static/js/cantidad-escrita.js).


def _sin_contar(paso, cemento) -> None:
    expect(_capturado(paso, cemento)).to_have_text("0 bulto capturado")
    expect(_pie(paso)).to_have_text("Sin cambios")
    expect(_motivo(paso, cemento)).to_be_hidden()


def _cuenta_1500(paso, g, cemento) -> None:
    """Control de cada «no es cifra»: «1,500», con la coma de miles, sí lo es (pasa de 4)."""
    _celda(paso, cemento, g.muros(1)).fill("1,500")
    expect(_capturado(paso, cemento)).to_have_text("1,500 bulto capturado")
    expect(_pie(paso)).to_have_text("1 renglón nuevo")
    expect(_motivo(paso, cemento)).to_be_visible()


@pytest.mark.parametrize("escrito", ["1,5", "3,06.1", "30,60.1", ",060"])
def test_una_coma_que_no_separa_miles_no_cuenta_en_vivo(en_el_edificio_1, g, cemento, escrito):
    paso = en_el_edificio_1

    _celda(paso, cemento, g.muros(1)).fill(escrito)

    _sin_contar(paso, cemento)
    _cuenta_1500(paso, g, cemento)


@pytest.mark.parametrize("escrito", ["+1,500", "1,500e1"])
def test_el_signo_y_el_exponente_no_se_juntan_con_la_coma(en_el_edificio_1, g, cemento, escrito):
    """`sin_coma_de_miles` no les quita la coma: el servidor dice «No es una cantidad.»."""
    paso = en_el_edificio_1

    _celda(paso, cemento, g.muros(1)).fill(escrito)

    _sin_contar(paso, cemento)
    _cuenta_1500(paso, g, cemento)


@pytest.mark.parametrize(("escrito", "cuenta"), [("1e1", "10"), ("+5", "5")])
def test_el_exponente_y_el_signo_cuentan_en_vivo(en_el_edificio_1, g, cemento, escrito, cuenta):
    paso = en_el_edificio_1

    _celda(paso, cemento, g.muros(1)).fill(escrito)

    expect(_capturado(paso, cemento)).to_have_text(f"{cuenta} bulto capturado")
    expect(_pie(paso)).to_have_text("1 renglón nuevo")
    expect(_motivo(paso, cemento)).to_be_visible()


def test_1e1_se_agrega_como_10(en_el_edificio_1, g, borrador, cemento):
    paso = en_el_edificio_1
    _celda(paso, cemento, g.muros(1)).fill("1e1")
    _motivo(paso, cemento).locator("input").fill("Prueba")

    paso.get_by_role("button", name="Agregar a la requisición").click()

    expect(paso.locator("[data-captura-por-insumo]")).to_have_count(0)
    assert _renglones(borrador) == {("Muros", "Entrega de Edificio 1", D("10"), "Prueba")}


def test_lo_que_el_servidor_lee_y_rechaza_cuenta_en_vivo(en_el_edificio_1, g, borrador, cemento):
    paso = en_el_edificio_1
    _celda(paso, cemento, g.muros(1)).fill("1.12345")
    expect(_pie(paso)).to_have_text("1 renglón nuevo")

    paso.get_by_role("button", name="Agregar a la requisición").click()

    celda = paso.locator(f'[data-celda="q-{cemento.pk}-{g.muros(1).pk}"]')
    expect(celda.locator("[data-error]")).to_have_text("Lleva más de 4 decimales.")
    assert not borrador.renglones.exists()


def test_lo_negativo_no_cuenta_en_vivo(en_el_edificio_1, g, cemento):
    paso = en_el_edificio_1

    _celda(paso, cemento, g.muros(1)).fill("-1")

    expect(_capturado(paso, cemento)).to_have_text("0 bulto capturado")
    expect(_pie(paso)).to_have_text("Sin cambios")
    # Control: «1» sí cuenta.
    _celda(paso, cemento, g.muros(1)).fill("1")
    expect(_pie(paso)).to_have_text("1 renglón nuevo")


def _leidas(pagina, textos: list[str]) -> dict[str, tuple | None]:
    """Lo que `cantidadEscrita` (static/js/cantidad-escrita.js) lee de cada texto: None si no es
    cifra; si no, la cifra exacta, (entero, decimales), y el número."""
    leidas = pagina.evaluate(
        """textos => textos.map(texto => {
            const leida = window.cantidadEscrita(texto);
            return leida && [String(leida.entero), leida.decimales, leida.numero];
        })""",
        textos,
    )
    return {texto: leida and tuple(leida) for texto, leida in zip(textos, leidas, strict=True)}


def test_el_lector_da_la_cifra_exacta_de_lo_escrito(paso):
    """El contrato del lector, sin pasar por una celda: la cifra exacta es entero / 10^decimales,
    con los decimales nunca negativos («1e1» es 10 y 0, no 1 y -1), y los guiones bajos no
    cuentan, como en `Decimal`."""
    escritos = ["1.10", "1e1", "1.5e3", "1e-2", "1_000", "1_0.2_5", "1,000.5", "-1", "1,5", ""]

    assert _leidas(paso, escritos) == {
        "1.10": ("110", 2, 1.1),
        "1e1": ("10", 0, 10),
        "1.5e3": ("1500", 0, 1500),
        "1e-2": ("1", 2, 0.01),
        "1_000": ("1000", 0, 1000),
        "1_0.2_5": ("1025", 2, 10.25),
        "1,000.5": ("10005", 1, 1000.5),
        "-1": ("-1", 0, -1),
        "1,5": None,
        "": None,
    }


def test_un_exponente_enorme_se_lee_como_el_tope_y_no_detiene_la_pagina(
    en_el_edificio_1, g, cemento
):
    """Un exponente que pasa de ±9999 se lee como ±9999: «1e10000» es un 1 con 9999 ceros."""
    paso = en_el_edificio_1
    cifras = """textos => textos.map(texto => {
        const leida = window.cantidadEscrita(texto);
        return [String(leida.entero).length, leida.decimales];
    })"""

    # Control: en el tope, la cifra es la escrita.
    assert paso.evaluate(cifras, ["1e9999", "1e-9999"]) == [[10000, 0], [1, 9999]]
    assert paso.evaluate(cifras, ["1e10000", "1e-10000"]) == [[10000, 0], [1, 9999]]
    assert paso.evaluate(cifras, ["1e999999999", "1e-999999999"]) == [[10000, 0], [1, 9999]]

    # Escrito en una celda, la página sigue contando: el servidor lo lee y lo rechaza por grande.
    _celda(paso, cemento, g.muros(1)).fill("1e999999999")
    expect(_pie(paso)).to_have_text("1 renglón nuevo")
    _celda(paso, cemento, g.cimentacion(1)).fill("2")
    expect(_pie(paso)).to_have_text("2 renglones nuevos")


def test_una_coma_que_no_separa_miles_no_se_suma_a_lo_que_ya_lleva(
    con_1_en_muros, navegador, g, cemento
):
    paso = _abrir(navegador, g, con_1_en_muros, [cemento], ver=cemento.pk, en=g.muros(1).lote.pk)

    _celda(paso, cemento, g.muros(1)).fill("1,5")

    expect(_pie(paso)).to_have_text("Sin cambios")
    # Control: «2» sí se suma.
    _celda(paso, cemento, g.muros(1)).fill("2")
    expect(_pie(paso)).to_have_text("1 se suma a lo que ya lleva")


# El aviso del saldo de la obra lee lo escrito con el mismo lector: a la obra le quedan 1.6061
# bulto.


def test_el_aviso_del_saldo_de_la_obra_no_lee_una_coma_que_no_separa_miles(
    previa, en_el_edificio_1, g, cemento
):
    paso = en_el_edificio_1
    aviso = _aviso_de_la_obra(paso, cemento)

    _celda(paso, cemento, g.muros(1)).fill("1,5")
    expect(aviso).to_be_hidden()

    # Control: «1,607», con la coma de miles, son 1607.
    _celda(paso, cemento, g.muros(1)).fill("1,607")
    expect(aviso).to_be_visible()
    expect(aviso).to_have_text("Rebasa el saldo de la obra: 1.6061 bulto.")


def test_el_aviso_del_saldo_de_la_obra_lee_el_exponente(previa, en_el_edificio_1, g, cemento):
    paso = en_el_edificio_1
    aviso = _aviso_de_la_obra(paso, cemento)

    _celda(paso, cemento, g.muros(1)).fill("1.6061")
    expect(aviso).to_be_hidden()

    _celda(paso, cemento, g.muros(1)).fill("1e1")
    expect(aviso).to_be_visible()

"""«lo que falta» sin restos que se escriban «0» (#689, spec #688), en Chromium (fixture
`navegador`; static/js/agregar-por-insumo-ayudas.js). La celda cuya sugerencia, en la unidad del
insumo, es 0 (en una unidad más grande que la de Opus, lo que falta no llega a 0.0001 de ella) se
queda como está y el pie no la cuenta. La celda a la que le falta menos de 0.0001 bulto no sale
(`test_agregar_por_insumo_restos.py`): «lo que falta» y «Agregar» siguen sin ella.

En la obra sintética, en cada «Entrega de Edificio n» la Cimentación pide 61.20204 bulto de cemento
gris (sugiere 61.202) y los Muros 4. Unidades del cemento: «kilo» (1 kilo = 0.02 bulto) y «caja»
(1 caja = 7 bulto)."""

from decimal import Decimal as D
from urllib.parse import urlencode

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import unidades
from compras import requisiciones
from compras.tests.test_agregar_por_insumo_ayudas_en_navegador import (
    _celda,
    _motivo,
    _pie,
    _seccion,
)
from compras.tests.utiles import arboleda
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


@pytest.fixture
def borrador(g):
    return requisiciones.crear(g.residente, g.obra)


@pytest.fixture
def kilo(g, cemento):
    return unidades.definir(g.compras, cemento, "kilo", D("0.02"))


@pytest.fixture
def caja(g, cemento, kilo):
    return unidades.definir(g.compras, cemento, "caja", D("7"))


@pytest.fixture
def con_restos(g, borrador, cemento, caja):
    """El borrador con 8.7431 caja en cada Cimentación y 0.5714 en cada Muros: quedan 0.00034 y
    0.0002 bulto en cada celda."""
    for n in (1, 2, 3):
        requisiciones.agregar(borrador, [g.cimentacion(n)], cemento, D("8.7431"), unidad=caja)
        requisiciones.agregar(borrador, [g.muros(n)], cemento, D("0.5714"), unidad=caja)
    return borrador


def _ruta(g, borrador, cemento, **mas) -> str:
    ruta = reverse("compras:agregar_por_insumo", args=[borrador.pk])
    consulta = {
        "insumo": [cemento.pk],
        "lote": [g.muros(n).lote.pk for n in (1, 2, 3)],
        "cantidades": "1",
        **mas,
    }
    return f"{ruta}?{urlencode(consulta, doseq=True)}"


def _abrir(navegador, g, borrador, cemento, unidad=None, **mas):
    """El paso de cantidades con el cemento en los tres lotes; `unidad`: la del cemento (None, la
    de Opus)."""
    mas[f"unidad-{cemento.pk}"] = unidad.pk if unidad else ""
    pagina = abrir(navegador, g.residente, _ruta(g, borrador, cemento, **mas), LAPTOP)
    expect(pagina.locator("[data-captura-por-insumo]")).to_be_visible()
    return pagina


def _en_el_edificio(n, g, cemento) -> dict:
    return {"ver": cemento.pk, "en": g.muros(n).lote.pk}


def _todos_sus_lotes(pagina, insumo):
    _seccion(pagina, insumo).get_by_role("button", name="Lo que falta, en todos sus lotes").click()


def _lo_que_falta_del(n, pagina, g, insumo):
    lote = g.muros(n).lote.pk
    _seccion(pagina, insumo).locator(f'[data-lote="{lote}"] [data-llenar-lote]').click()


def _seis(g):
    return [p for n in (1, 2, 3) for p in (g.cimentacion(n), g.muros(n))]


def _renglones(requisicion) -> set[tuple]:
    """(partida, lote, cantidad, unidad) de cada renglón."""
    return {
        (r.partida.nombre, r.lote.nombre, r.cantidad.normalize(), r.unidad)
        for r in requisicion.renglones.select_related("partida", "lote__renglon")
    }


# Criterio 1, con JavaScript: lo requisitado con «lo que falta» ya no deja celdas.


def test_lo_que_falta_y_agregar_dejan_al_cemento_sin_celdas(navegador, g, borrador, cemento):
    paso = _abrir(navegador, g, borrador, cemento)
    _todos_sus_lotes(paso, cemento)
    paso.get_by_role("button", name="Agregar a la requisición").click()
    expect(paso.locator("[data-captura-por-insumo]")).to_have_count(0)
    assert _renglones(borrador) == {
        *(("Cimentación", f"Entrega de Edificio {e}", D("61.202"), "bulto") for e in (1, 2, 3)),
        *(("Muros", f"Entrega de Edificio {e}", D("4"), "bulto") for e in (1, 2, 3)),
    }

    paso.goto(_ruta(g, borrador, cemento))

    expect(paso.locator("[data-vacio]")).to_have_text(
        "Ninguna partida con saldo pide esos insumos en esos lotes."
    )
    expect(paso.locator("[data-sin-saldo]")).to_have_text("6 sin saldo no salen")
    expect(paso.locator("[data-celda]")).to_have_count(0)


def test_con_la_cimentacion_ya_requisitada_lo_que_falta_del_edificio_1_agrega_solo_los_muros(
    navegador, g, cemento
):
    enviada = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(enviada, [g.cimentacion(1)], cemento, D("61.202"))
    requisiciones.enviar(g.residente, enviada)
    borrador = requisiciones.crear(g.residente, g.obra)
    paso = _abrir(navegador, g, borrador, cemento, **_en_el_edificio(1, g, cemento))
    expect(_celda(paso, cemento, g.cimentacion(1))).to_have_count(0)

    _lo_que_falta_del(1, paso, g, cemento)

    expect(_celda(paso, cemento, g.muros(1))).to_have_value("4")
    expect(_pie(paso)).to_have_text("1 renglón nuevo")
    paso.get_by_role("button", name="Agregar a la requisición").click()
    expect(paso.locator("[data-mensajes]")).to_have_text("Cemento gris agregado.")
    assert paso.url.endswith(reverse("compras:requisicion", args=[borrador.pk]))
    assert _renglones(borrador) == {("Muros", "Entrega de Edificio 1", D("4"), "bulto")}


# Criterio 3: «lo que falta» deja vacía la celda cuya sugerencia, en la unidad del insumo, es 0.


def _de_nuevo_en_bulto(paso, g, borrador, cemento, **mas) -> None:
    """Control de una negativa en caja: el mismo borrador, abierto de nuevo en bulto, donde «lo
    que falta» sí tiene qué escribir."""
    paso.goto(_ruta(g, borrador, cemento, **{f"unidad-{cemento.pk}": ""}, **mas))
    expect(paso.locator("[data-captura-por-insumo]")).to_be_visible()


def test_en_caja_lo_que_falta_en_todos_sus_lotes_no_escribe_ceros(
    navegador, g, con_restos, cemento, caja
):
    paso = _abrir(navegador, g, con_restos, cemento, caja)

    _todos_sus_lotes(paso, cemento)

    for partida in _seis(g):
        expect(_celda(paso, cemento, partida)).to_have_value("")
    expect(_pie(paso)).to_have_text("Sin cambios")
    # Control: en bulto, el mismo botón escribe los restos.
    _de_nuevo_en_bulto(paso, g, con_restos, cemento)
    _todos_sus_lotes(paso, cemento)
    expect(_celda(paso, cemento, g.cimentacion(1))).to_have_value("0.0003")
    expect(_pie(paso)).to_have_text("6 se suman a lo que ya lleva")


def test_en_caja_lo_que_falta_del_edificio_2_no_escribe_ceros(
    navegador, g, con_restos, cemento, caja
):
    paso = _abrir(navegador, g, con_restos, cemento, caja, **_en_el_edificio(2, g, cemento))

    _lo_que_falta_del(2, paso, g, cemento)

    expect(_celda(paso, cemento, g.cimentacion(2))).to_have_value("")
    expect(_celda(paso, cemento, g.muros(2))).to_have_value("")
    expect(_pie(paso)).to_have_text("Sin cambios")
    # Control: en bulto, el mismo botón escribe los restos del Edificio 2.
    _de_nuevo_en_bulto(paso, g, con_restos, cemento, **_en_el_edificio(2, g, cemento))
    _lo_que_falta_del(2, paso, g, cemento)
    expect(_celda(paso, cemento, g.muros(2))).to_have_value("0.0002")
    expect(_pie(paso)).to_have_text("2 se suman a lo que ya lleva")


def test_lo_que_falta_deja_como_esta_lo_escrito_a_mano_donde_sugiere_0(
    navegador, g, con_restos, cemento, caja
):
    paso = _abrir(navegador, g, con_restos, cemento, caja, **_en_el_edificio(1, g, cemento))
    _celda(paso, cemento, g.muros(1)).fill("0.0001")

    _todos_sus_lotes(paso, cemento)

    expect(_celda(paso, cemento, g.muros(1))).to_have_value("0.0001")
    for partida in _seis(g):
        if partida != g.muros(1):  # las otras cinco
            expect(_celda(paso, cemento, partida)).to_have_value("")
    expect(_pie(paso)).to_have_text("1 se suma a lo que ya lleva")


@pytest.mark.parametrize(
    ("en", "cimentacion", "muros"), [("bulto", "0.0003", "0.0002"), ("kilo", "0.017", "0.01")]
)
def test_donde_la_sugerencia_no_es_0_lo_que_falta_escribe_los_restos(
    navegador, g, con_restos, cemento, kilo, en, cimentacion, muros
):
    paso = _abrir(navegador, g, con_restos, cemento, kilo if en == "kilo" else None)

    _todos_sus_lotes(paso, cemento)

    for n in (1, 2, 3):
        expect(_celda(paso, cemento, g.cimentacion(n))).to_have_value(cimentacion)
        expect(_celda(paso, cemento, g.muros(n))).to_have_value(muros)
    expect(_pie(paso)).to_have_text("6 se suman a lo que ya lleva")


def test_sin_restos_en_caja_lo_que_falta_del_edificio_1_escribe_y_se_agrega(
    navegador, g, borrador, cemento, caja
):
    paso = _abrir(navegador, g, borrador, cemento, caja, **_en_el_edificio(1, g, cemento))

    _lo_que_falta_del(1, paso, g, cemento)

    expect(_celda(paso, cemento, g.cimentacion(1))).to_have_value("8.7431")
    expect(_celda(paso, cemento, g.muros(1))).to_have_value("0.5714")
    expect(_pie(paso)).to_have_text("2 renglones nuevos")
    paso.get_by_role("button", name="Agregar a la requisición").click()
    expect(paso.locator("[data-mensajes]")).to_have_text("Cemento gris agregado.")
    assert _renglones(borrador) == {
        ("Cimentación", "Entrega de Edificio 1", D("8.7431"), "caja"),
        ("Muros", "Entrega de Edificio 1", D("0.5714"), "caja"),
    }


def test_lo_escrito_a_mano_donde_sugiere_0_pide_motivo(navegador, g, con_restos, cemento, caja):
    """0.0001 caja son 0.0007 bulto; a los Muros del Edificio 1 les faltan 0.0002."""
    paso = _abrir(navegador, g, con_restos, cemento, caja, **_en_el_edificio(1, g, cemento))
    expect(_motivo(paso, cemento)).to_be_hidden()

    _celda(paso, cemento, g.muros(1)).fill("0.0001")

    expect(_motivo(paso, cemento)).to_be_visible()
    expect(_pie(paso)).to_have_text("1 se suma a lo que ya lleva")
    _celda(paso, cemento, g.muros(1)).fill("")
    expect(_motivo(paso, cemento)).to_be_hidden()

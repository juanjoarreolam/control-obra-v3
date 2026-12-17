"""La tabla de la comparación por línea en «Ligar facturas al pedido», en Chromium (fixture
`navegador`, ticket #143): al marcar con la casilla, la respuesta parcial trae la tabla; desplegar
una candidata sin marcarla enseña sus líneas sin cambiar la suma, y «Ver las 12 líneas del pedido»
enseña todas, que siguen a la vista al marcar otra casilla. Los datos son los del ticket
(`compras.tests.comparacion_al_ligar`)."""

import itertools
import re

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.tests.comparacion_al_ligar import caso
from tests.navegador import CELULAR, LAPTOP, abrir, ancho_de_la_pagina, se_desborda

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _ruta(pedido) -> str:
    return reverse("compras:ligar_facturas", args=[pedido.pk])


def _casilla(pagina, factura):
    return pagina.locator(f"[data-candidata='{factura.pk}'] [data-casilla]")


def _a_la_vista(pagina):
    return pagina.locator("[data-lineas] [data-linea]:visible")


def _descripciones(pagina) -> list[str]:
    return _a_la_vista(pagina).locator("[data-de-linea=descripcion]").all_inner_texts()


def test_con_f4_marcada_desplegar_f2_ensena_l1_y_l2_sin_cambiar_la_suma(navegador):
    c = caso()
    pagina = abrir(navegador, c.marta, _ruta(c.pe412), LAPTOP)
    expect(_a_la_vista(pagina)).to_have_count(12)  # nada marcado: todas

    _casilla(pagina, c.f4).check()
    expect(_a_la_vista(pagina)).to_have_count(1)
    assert _descripciones(pagina) == ["Cemento gris 50 kg"]
    suma = pagina.locator("[data-suma]").inner_text()
    boton = pagina.locator("[data-ligar-marcadas]").inner_text()

    pagina.locator(f"[data-candidata='{c.f2.pk}'] [data-desplegar]").click()

    pagina.wait_for_url(re.compile(r"desplegada="))
    expect(_a_la_vista(pagina)).to_have_count(3)
    assert _descripciones(pagina) == [
        "Tubo PVC sanitario 4 pulg",
        "Codo PVC 90° 4 pulg",
        "Cemento gris 50 kg",
    ]
    expect(pagina.locator(f"[data-candidata='{c.f2.pk}'] [data-cuerpo]")).to_be_visible()
    expect(_casilla(pagina, c.f4)).to_be_checked()
    expect(_casilla(pagina, c.f2)).not_to_be_checked()
    assert pagina.locator("[data-suma]").inner_text() == suma
    assert pagina.locator("[data-ligar-marcadas]").inner_text() == boton


def test_ver_las_12_lineas_del_pedido_ensena_todas(navegador):
    c = caso()
    pagina = abrir(navegador, c.marta, _ruta(c.pe412), LAPTOP)
    _casilla(pagina, c.f4).check()
    expect(_a_la_vista(pagina)).to_have_count(1)
    ver_todas = pagina.locator("[data-ver-todas]")
    expect(ver_todas).to_have_text("Ver las 12 líneas del pedido")

    ver_todas.click()

    expect(_a_la_vista(pagina)).to_have_count(12)
    expect(pagina.locator("[data-ver-todas]")).to_have_count(0)
    expect(_casilla(pagina, c.f4)).to_be_checked()
    expect(pagina.locator("[data-lineas] [data-no-viene]:visible")).to_have_count(11)

    # Con las 12 a la vista, marcar otra casilla no vuelve a plegar la tabla.
    _casilla(pagina, c.f2).check()
    expect(pagina.locator("[data-lineas] [data-no-viene]:visible")).to_have_count(9)  # F2: L1 y L2
    expect(_a_la_vista(pagina)).to_have_count(12)
    assert "lineas=todas" in pagina.url


def test_marcar_otra_con_una_marcada_al_abrir_no_deja_errores_en_la_consola(navegador):
    """La respuesta parcial de las casillas manda, fuera de su lugar, la liga de desplegar de cada
    candidata. La que llegó marcada (F4) no la lleva a la vista, porque no se pliega: su liga
    también tiene dónde caer, y htmx no deja en la consola un `htmx:oobErrorNoTarget`."""
    c = caso()
    pagina = abrir(navegador, c.marta, f"{_ruta(c.pe412)}?marcada={c.f4.pk}", LAPTOP)
    errores = []
    pagina.on("console", lambda m: errores.append(m.text) if m.type == "error" else None)
    de_f3 = pagina.locator(f"[data-candidata='{c.f3.pk}'] [data-desplegar]")
    de_f4 = pagina.locator(f"[data-candidata='{c.f4.pk}'] [data-desplegar]:visible")
    assert f"marcada={c.f2.pk}" not in de_f3.get_attribute("href")
    expect(de_f4).to_have_count(0)

    _casilla(pagina, c.f2).check()

    # Control: la respuesta parcial se aplicó, y la liga de F3 lleva ya a F2 marcada.
    expect(de_f3).to_have_attribute("href", re.compile(rf"marcada={c.f2.pk}\b"))
    expect(pagina.locator("[data-ligar-marcadas]")).to_contain_text("Ligar 2 facturas")
    assert errores == []
    # F4 sigue desplegada y sin liga que la pliegue.
    expect(de_f4).to_have_count(0)
    expect(pagina.locator(f"[data-candidata='{c.f4.pk}'] [data-cuerpo]")).to_be_visible()


# En el celular (< 40rem) las dos tablas de la pantalla se leen: DESIGN.md, «Tablas en el celular».

# De una fila, cada celda que se ve: su etiqueta (la pone el CSS antes del dato), su texto y dónde
# queda (px).
_CELDAS = """fila => [...fila.querySelectorAll('td')]
  .filter(td => td.getClientRects().length)
  .map(td => {
    const antes = getComputedStyle(td, '::before').content;
    const caja = td.getBoundingClientRect();
    return {
      etiqueta: antes === 'none' || antes === 'normal' ? '' : antes.replaceAll('"', ''),
      texto: td.innerText.trim(),
      arriba: Math.round(caja.top),
      abajo: Math.round(caja.bottom),
    };
  })"""


def _con_la_seleccion(navegador, c, ancho):
    """Marta, con F4 marcada y F3 desplegada: a la vista L2 (por F3) y L3 (por F4)."""
    ruta = f"{_ruta(c.pe412)}?marcada={c.f4.pk}&desplegada={c.f3.pk}"
    return abrir(navegador, c.marta, ruta, ancho)


def test_en_el_celular_cada_linea_del_pedido_se_lee(navegador):
    c = caso()
    pagina = _con_la_seleccion(navegador, c, CELULAR)

    filas = _a_la_vista(pagina)
    expect(filas).to_have_count(2)
    descripcion, cantidad, precio, importe, recibido, comparacion, conceptos = filas.nth(
        1
    ).evaluate(_CELDAS)  # el SKU, vacío, no ocupa lugar
    # Arriba, la descripción y su importe, en un renglón.
    assert (descripcion["etiqueta"], descripcion["texto"]) == ("", "Cemento gris 50 kg")
    assert (importe["etiqueta"], importe["texto"]) == ("", "$43,240.00")
    assert abs(importe["arriba"] - descripcion["arriba"]) <= 4
    # Debajo, cada dato con su etiqueta, la comparación y los conceptos.
    assert [(d["etiqueta"], d["texto"]) for d in (cantidad, precio, recibido)] == [
        ("Cantidad", "188 bulto"),
        ("Precio", "$230.00"),
        ("Recibido", "—"),
    ]
    assert "esta factura 188 bulto, $43,240.00" in comparacion["texto"]
    assert "Cemento gris 50 kg · 38 bulto · $8,740.00" in conceptos["texto"]
    debajo = (cantidad, precio, recibido, comparacion, conceptos)
    assert [d["arriba"] >= descripcion["abajo"] for d in debajo] == [True] * 5
    assert [a["abajo"] <= b["arriba"] for a, b in itertools.pairwise(debajo)] == [True] * 4
    # La cabecera no ocupa lugar, las que no se ven siguen sin verse y nada se sale de lado.
    expect(pagina.locator("[data-lineas] [data-linea]")).to_have_count(12)
    assert pagina.locator("[data-lineas] thead").bounding_box()["height"] <= 1
    assert ancho_de_la_pagina(pagina) <= CELULAR


def test_en_el_celular_cada_concepto_de_la_candidata_desplegada_se_lee(navegador):
    c = caso()
    pagina = _con_la_seleccion(navegador, c, CELULAR)

    conceptos = pagina.locator(f"[data-candidata='{c.f3.pk}'] [data-concepto]")
    expect(conceptos).to_have_count(2)
    # De cada concepto, la descripción y su importe arriba y la cantidad debajo, como en la bandeja.
    for concepto, se_lee in zip(
        conceptos.all(),
        (('Codos y coples 4"', "1 lote", "$2,000.00"), ("Flete", "1 servicio", "$350.00")),
        strict=True,
    ):
        descripcion, cantidad, importe = concepto.evaluate(_CELDAS)
        assert (descripcion["texto"], cantidad["texto"], importe["texto"]) == se_lee
        assert abs(importe["arriba"] - descripcion["arriba"]) <= 4
        assert cantidad["arriba"] >= descripcion["abajo"]
    assert ancho_de_la_pagina(pagina) <= CELULAR


def test_en_la_laptop_las_dos_tablas_siguen_con_todas_sus_columnas(navegador):
    """Control de las dos de arriba: lo del celular no esconde ni rotula nada en el escritorio, y
    la tabla de líneas sigue cabiendo en su caja."""
    c = caso()
    pagina = _con_la_seleccion(navegador, c, LAPTOP)

    cemento = _a_la_vista(pagina).nth(1).evaluate(_CELDAS)
    assert [d["etiqueta"] for d in cemento] == [""] * 8
    assert len({d["arriba"] for d in cemento}) == 1  # las ocho, en un renglón
    expect(pagina.locator("[data-lineas] thead th:visible")).to_have_count(8)
    assert not se_desborda(pagina.locator("[data-lineas] .tabla"))
    flete = pagina.locator(f"[data-candidata='{c.f3.pk}'] [data-concepto]").nth(1)
    assert [d["texto"] for d in flete.evaluate(_CELDAS)] == [
        "BV-1303-2",
        "Flete",
        "1 servicio",
        "$350.00",
        "$350.00",
    ]

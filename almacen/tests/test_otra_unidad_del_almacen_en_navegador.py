"""La ventana «Otra unidad…» en la salida y el envío de traspaso, en Chromium (fixture
`navegador`): dar de alta una unidad sin salir de la pantalla la deja elegida en la captura desde
la que se dio de alta y convierte lo escrito en ella sin pasar de la existencia, sin cambiar nada
más del formulario (quién recibe y la nota de la salida; el destino, las demás cantidades y la nota
del envío).

La arena MAT-ARE tiene 1.5 m3 en existencia y ninguna unidad de compra: 1.5 m3 son
223.2142857142|857… PZA de 0.00672 m3; a los 10 decimales de la captura, 223.2142857143, que pasa
de la existencia, cuyo máx, hacia abajo, es 223.2142857142."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import almacenes, libro, salidas, traspasos, unidades
from almacen.tests.test_salidas import obra_con_almacen
from obras.tests.utiles import asignar, crear_usuario

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

TODA_EN_PZA = "223.2142857142"


@pytest.fixture
def g():
    return obra_con_almacen()


def _dar_de_alta_pza(pagina, captura):
    captura.locator("[data-otra-unidad]").click()
    ventana = pagina.locator("dialog[data-ventana-de-unidad]")
    expect(ventana).to_be_visible()
    ventana.locator("[data-ventana-nombre]").fill("PZA")
    ventana.locator("[data-ventana-factor]").fill("0.00672")
    ventana.locator("[data-ventana-agregar]").click()
    expect(ventana).to_be_hidden()


def test_la_salida_da_de_alta_pza_sin_perder_quien_recibe_ni_la_nota(navegador, g):
    arena = g.entra("MAT-ARE", "1.5")
    cabo = crear_usuario("cabo", first_name="Lalo")
    asignar(cabo, "residente", g.obra)
    url = reverse("almacen:nueva_salida", args=[g.obra.pk])
    pagina = navegador(g.almacenista)
    pagina.goto(f"{url}?insumo={arena.pk}&p={g.muros(1).pk}")
    captura = pagina.locator("[data-captura]")
    cantidad = captura.locator("input[name=cantidad]")
    cantidad.fill("1.5")
    captura.locator("select[name=recibe]").select_option(f"u{cabo.pk}")
    captura.locator("textarea[name=nota]").fill("Firme del patio")

    _dar_de_alta_pza(pagina, captura)

    (pza,) = unidades.de(arena)
    expect(captura.locator("select[name=unidad]")).to_have_value(str(pza.pk))
    expect(cantidad).to_have_value(TODA_EN_PZA)
    expect(captura.locator("[data-muestra=cifra]")).to_have_text("223.2143")
    expect(captura.locator("[data-muestra=nombre]")).to_have_text("PZA")
    expect(captura.locator("[data-muestra=opus]")).to_have_text("= 1.5 m3 de Opus")
    expect(captura.locator("select[name=recibe]")).to_have_value(f"u{cabo.pk}")
    expect(captura.locator("textarea[name=nota]")).to_have_value("Firme del patio")
    captura.get_by_role("button", name="Registrar salida").click()

    pagina.wait_for_url(lambda url: "/salidas/nueva/" not in url)
    (salida,) = salidas.de_la_obra(g.obra)
    assert (salida.cantidad, salida.unidad, salida.recibe, salida.nota) == (
        D(TODA_EN_PZA),
        "PZA",
        cabo,
        "Firme del patio",
    )
    assert libro.existencia(arena) == 0


def test_el_envio_da_de_alta_pza_en_un_renglon_sin_unidades_y_deja_lo_demas(navegador, g):
    cemento, arena = g.entra("MAT-CEM", "10"), g.entra("MAT-ARE", "1.5")
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    alameda = obra_con_almacen("Alameda")
    pagina = navegador(g.almacenista)
    pagina.goto(reverse("almacen:enviar_traspaso", args=[g.obra.pk]))

    def renglon(insumo):
        selector = pagina.locator(f"[data-selector-de-unidad='{insumo.pk}']")
        return pagina.locator("tr[data-captura]").filter(has=selector)

    del_cemento, de_la_arena = renglon(cemento), renglon(arena)
    pagina.locator("select[name=destino]").select_option(str(almacenes.de(alameda.obra).pk))
    del_cemento.locator("select").select_option(str(kilo.pk))
    del_cemento.locator("input[name^=cantidad]").fill("150")
    de_la_arena.locator("input[name^=cantidad]").fill("1.5")
    pagina.locator("textarea[name=nota]").fill("Para la losa")

    _dar_de_alta_pza(pagina, de_la_arena)

    (pza,) = unidades.de(arena)
    expect(de_la_arena.locator("select")).to_have_value(str(pza.pk))
    expect(de_la_arena.locator("input[name^=cantidad]")).to_have_value(TODA_EN_PZA)
    expect(de_la_arena.locator("[data-muestra=cifra]")).to_have_text("223.2143")
    expect(de_la_arena.locator("[data-muestra=nombre]")).to_have_text("PZA")
    # El cemento queda como estaba, y sin PZA: es de otra clave.
    expect(del_cemento.locator("select")).to_have_value(str(kilo.pk))
    expect(del_cemento.locator(f"option[value='{pza.pk}']")).to_have_count(0)
    expect(del_cemento.locator("input[name^=cantidad]")).to_have_value("150")
    expect(pagina.locator("select[name=destino]")).to_have_value(str(almacenes.de(alameda.obra).pk))
    expect(pagina.locator("textarea[name=nota]")).to_have_value("Para la losa")
    # Cambiar de unidad también convierte: 150 kilo son 3 bulto.
    del_cemento.locator("select").select_option("")
    expect(del_cemento.locator("input[name^=cantidad]")).to_have_value("3")
    pagina.get_by_role("button", name="Enviar").click()

    pagina.wait_for_url(lambda url: "/traspasos/enviar/" not in url)
    (traspaso,) = traspasos.en_transito(g.obra)
    enviados = {r.insumo: (r.enviada, r.nombre_de_unidad) for r in traspaso.renglones.all()}
    assert enviados == {cemento: (D("3"), "bulto"), arena: (D(TODA_EN_PZA), "PZA")}
    assert (traspaso.destino, traspaso.nota) == (almacenes.de(alameda.obra), "Para la losa")
    assert (libro.existencia(cemento), libro.existencia(arena)) == (D("7"), 0)

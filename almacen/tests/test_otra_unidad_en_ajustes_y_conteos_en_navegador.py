"""El selector de unidad del conteo y del ajuste en Chromium (fixture `navegador`): dar de alta
una unidad desde la ventana «Otra unidad…» la deja elegida en el renglón de origen y convierte lo
escrito en él, sin borrar lo escrito sin guardar en los demás renglones; cambiar de unidad
convierte lo escrito, también para quien solo solicita ajustes y no da de alta unidades.

En Arboleda, el cemento MAT-CEM va en ton, con su kilo de 0.001 ton, y la arena MAT-ARE en m3,
sin unidades de compra: 1.5 m3 son 223.2142857142|857… PZA de 0.00672 m3; a los 10 decimales de
lo contado, 223.2142857143, y a los 4 de la cantidad del ajuste, 223.2143."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import conteos, unidades
from almacen.models import Ajuste
from almacen.tests.test_libro import _insumo
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def almacenista(arboleda):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    return usuario


def test_dar_de_alta_en_un_renglon_del_conteo_no_borra_lo_escrito_en_los_demas(
    navegador, arboleda, almacenista
):
    cemento, arena = _insumo(arboleda, "MAT-CEM", "ton"), _insumo(arboleda, "MAT-ARE", "m3")
    kilo = unidades.definir(almacenista, cemento, "kilo", D("0.001"))
    conteo = conteos.crear(almacenista, arboleda)
    del_cemento, de_la_arena = (
        conteos.agregar(conteo.creado_por, conteo, cemento),
        conteos.agregar(conteo.creado_por, conteo, arena),
    )
    pagina = navegador(almacenista)
    pagina.goto(conteos.enlace(conteo))

    def renglon(insumo):
        selector = pagina.locator(f"[data-selector-de-unidad='{insumo.pk}']")
        return pagina.locator("tr[data-captura]").filter(has=selector)

    cemento_en_pantalla, arena_en_pantalla = renglon(cemento), renglon(arena)
    cemento_en_pantalla.locator("select").select_option(str(kilo.pk))
    cemento_en_pantalla.locator("input[data-cantidad]").fill("250")
    arena_en_pantalla.locator("input[data-cantidad]").fill("1.5")

    arena_en_pantalla.locator("[data-otra-unidad]").click()
    ventana = pagina.locator("dialog[data-ventana-de-unidad]")
    expect(ventana).to_be_visible()
    ventana.locator("[data-ventana-nombre]").fill("PZA")
    ventana.locator("[data-ventana-factor]").fill("0.00672")
    ventana.locator("[data-ventana-agregar]").click()
    expect(ventana).to_be_hidden()

    (pza,) = unidades.de(arena)
    expect(arena_en_pantalla.locator("select")).to_have_value(str(pza.pk))
    expect(arena_en_pantalla.locator("input[data-cantidad]")).to_have_value("223.2142857143")
    # El cemento queda como estaba, y sin PZA: es de otra clave.
    expect(cemento_en_pantalla.locator("select")).to_have_value(str(kilo.pk))
    expect(cemento_en_pantalla.locator(f"option[value='{pza.pk}']")).to_have_count(0)
    expect(cemento_en_pantalla.locator("input[data-cantidad]")).to_have_value("250")
    # Cambiar de unidad también convierte: 250 kilo son 0.25 ton.
    cemento_en_pantalla.locator("select").select_option("")
    expect(cemento_en_pantalla.locator("input[data-cantidad]")).to_have_value("0.25")
    pagina.get_by_role("button", name="Guardar").click()

    expect(pagina.get_by_text("Se guardó lo contado.")).to_be_visible()
    for renglon_de_conteo in (del_cemento, de_la_arena):
        renglon_de_conteo.refresh_from_db()
    assert (del_cemento.contado, del_cemento.unidad_de_compra) == (D("0.25"), None)
    assert (de_la_arena.contado, de_la_arena.unidad_de_compra) == (D("223.2142857143"), pza)


def test_con_una_coma_que_no_es_de_miles_el_selector_del_conteo_regresa_sin_convertir(
    navegador, arboleda, almacenista
):
    """«12,5» en «Contado» no es una cantidad: al cambiar de ton a kilo la ruta responde el error y
    el selector regresa a ton, con lo escrito tal cual (antes lo convertía como 125)."""
    cemento = _insumo(arboleda, "MAT-CEM", "ton")
    kilo = unidades.definir(almacenista, cemento, "kilo", D("0.001"))
    conteo = conteos.crear(almacenista, arboleda)
    conteos.agregar(conteo.creado_por, conteo, cemento)
    pagina = navegador(almacenista)
    pagina.goto(conteos.enlace(conteo))
    renglon = pagina.locator("tr[data-captura]").filter(
        has=pagina.locator(f"[data-selector-de-unidad='{cemento.pk}']")
    )
    contado, selector = renglon.locator("input[data-cantidad]"), renglon.locator("select")
    contado.fill("12,5")

    with pagina.expect_response(lambda r: "convertir" in r.url) as respuesta:
        selector.select_option(str(kilo.pk))

    assert respuesta.value.status == 400
    expect(selector).to_have_value("")
    expect(contado).to_have_value("12,5")
    # Control: «12.5» sí se convierte, a 12500 kilo.
    contado.fill("12.5")
    selector.select_option(str(kilo.pk))
    expect(contado).to_have_value("12500")


def test_quien_solo_solicita_ajustes_cambia_de_unidad_y_se_convierte_lo_escrito(
    navegador, arboleda, almacenista
):
    solicita = con_rol(
        crear_administrador(), crear_usuario("solicita"), arboleda, Accion.SOLICITAR_AJUSTES
    )
    arena = _insumo(arboleda, "MAT-ARE", "m3")
    pza = unidades.definir(almacenista, arena, "PZA", D("0.00672"))
    pagina = navegador(solicita)
    pagina.goto(reverse("almacen:solicitar_ajuste", args=[arena.pk]))
    captura = pagina.locator("form[data-captura]")
    captura.locator("input[name=en_mas][value='1']").check()
    captura.locator("input[name=cantidad]").fill("1.5")
    captura.locator("select[name=motivo]").select_option("merma")

    captura.locator("select[name=unidad]").select_option(str(pza.pk))

    expect(captura.locator("input[name=cantidad]")).to_have_value("223.2143")
    expect(captura.locator("[data-otra-unidad]")).to_have_count(0)
    captura.get_by_role("button", name="Solicitar ajuste").click()
    pagina.wait_for_url(lambda url: "/ajuste/" not in url)
    ajuste = Ajuste.objects.get()
    assert (ajuste.cantidad, ajuste.unidad_de_compra, ajuste.en_mas) == (D("223.2143"), pza, True)

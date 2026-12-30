"""La salida a una partida, «Enviar a otro almacén» y «Solicitar ajuste» no se envían mientras
convierten la unidad, en Chromium (fixture `navegador`): junto al selector se lee «Convirtiendo
las cantidades…» hasta que llega o falla la conversión del último cambio (static/js/capturas.js);
después se envían al primer clic. Una respuesta vieja no termina la espera; si la conversión falla,
el selector regresa; sin nada que convertir no hay espera. También espera la unidad recién dada de
alta en «Otra unidad…», que pide sus cifras aunque no haya nada escrito.

El cemento gris MAT-CEM (bulto) tiene 20 bulto de existencia y las unidades «caja» (1 caja = 7
bulto) y «kilo» (1 kilo = 0.02 bulto): 2 caja son 14 bulto y 700 kilo."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import almacenes, salidas, traspasos, unidades
from almacen.models import Ajuste
from almacen.tests.test_salidas import obra_con_almacen
from tests.conversion_detenida import (
    detener,
    escuchar,
    esperar,
    marcar,
    no_se_recargo,
    soltar,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

CONVIRTIENDO = "Convirtiendo las cantidades…"


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def cemento(g):
    return g.entra("MAT-CEM", "20")


@pytest.fixture
def caja(g, cemento):
    return unidades.definir(g.almacenista, cemento, "caja", D("7"))


@pytest.fixture
def kilo(g, cemento):
    return unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))


@pytest.fixture
def salida(navegador, g, cemento, caja, kilo):
    """La captura de la salida del cemento a Muros del Edificio 1, abierta por el almacenista."""
    pagina = navegador(g.almacenista)
    url = reverse("almacen:nueva_salida", args=[g.obra.pk])
    pagina.goto(f"{url}?insumo={cemento.pk}&p={g.muros(1).pk}")
    pagina.locator("[data-captura] input[name=otro]").fill("Lalo")
    marcar(pagina)
    return pagina


def _cantidad(pagina):
    return pagina.locator("[data-captura] input[name=cantidad]")


def _selector(pagina):
    return pagina.locator("[data-captura] select[name=unidad]")


def _aviso(pagina, insumo):
    """«Convirtiendo las cantidades…», junto al selector del insumo."""
    return pagina.locator(f"[data-selector-de-unidad='{insumo.pk}'] [data-convirtiendo-la-unidad]")


def _en_caja(pagina, caja, cifra="2"):
    """Elige caja con el campo vacío (no hay qué convertir) y escribe `cifra`."""
    _selector(pagina).select_option(str(caja.pk))
    _cantidad(pagina).fill(cifra)


def _registrar(pagina):
    pagina.get_by_role("button", name="Registrar salida").click()


def _salio(pagina, texto) -> None:
    """Se registró la salida y su detalle dice `texto` en «Salió»."""
    _registrar(pagina)
    expect(pagina.locator("[data-salio]")).to_have_text(texto)


def test_mientras_convierte_registrar_no_envia_y_al_llegar_registra_lo_convertido(
    salida, g, cemento, caja
):
    _en_caja(salida, caja)
    detenidas = detener(salida)
    _selector(salida).select_option("")
    esperar(salida, detenidas, 1)

    _registrar(salida)

    expect(_aviso(salida, cemento)).to_have_text(CONVIRTIENDO)
    assert no_se_recargo(salida)
    assert list(salidas.de_la_obra(g.obra)) == []
    soltar(salida, detenidas[0])
    expect(_aviso(salida, cemento)).to_be_hidden()
    expect(_cantidad(salida)).to_have_value("14")
    assert no_se_recargo(salida)  # no se envía solo

    _salio(salida, "14 bulto")


def test_una_respuesta_vieja_no_termina_la_espera_de_la_nueva(salida, cemento, caja, kilo):
    _en_caja(salida, caja)
    detenidas = detener(salida)
    _selector(salida).select_option("")
    esperar(salida, detenidas, 1)
    _selector(salida).select_option(str(kilo.pk))
    esperar(salida, detenidas, 2)

    soltar(salida, detenidas[0])  # la de bulto

    expect(_aviso(salida, cemento)).to_have_text(CONVIRTIENDO)
    expect(_cantidad(salida)).to_have_value("2")
    _registrar(salida)
    assert no_se_recargo(salida)

    soltar(salida, detenidas[1])  # la de kilo

    expect(_aviso(salida, cemento)).to_be_hidden()
    expect(_cantidad(salida)).to_have_value("700")
    _salio(salida, "700 kilo = 14 bulto")


def test_si_la_conversion_falla_el_selector_regresa_y_se_registra_en_caja(salida, cemento, caja):
    _en_caja(salida, caja)
    detenidas = detener(salida)
    _selector(salida).select_option("")
    esperar(salida, detenidas, 1)
    expect(_aviso(salida, cemento)).to_be_visible()

    detenidas[0].fulfill(status=500, body="")

    expect(_aviso(salida, cemento)).to_be_hidden()
    expect(_selector(salida)).to_have_value(str(caja.pk))
    expect(_cantidad(salida)).to_have_value("2")
    _salio(salida, "2 caja = 14 bulto")


def test_volver_a_la_unidad_de_lo_escrito_quita_la_espera_al_momento(salida, cemento, caja):
    _en_caja(salida, caja)
    detenidas = detener(salida)
    _selector(salida).select_option("")
    esperar(salida, detenidas, 1)
    expect(_aviso(salida, cemento)).to_be_visible()

    _selector(salida).select_option(str(caja.pk))

    # La de bulto sigue detenida: caja no pide nada y se registra al primer clic.
    expect(_aviso(salida, cemento)).to_be_hidden()
    assert len(detenidas) == 1
    _salio(salida, "2 caja = 14 bulto")


def test_con_el_campo_vacio_cambiar_de_unidad_no_pide_nada_ni_espera(salida, cemento, caja, kilo):
    pedidas = escuchar(salida)
    _selector(salida).select_option(str(caja.pk))

    _selector(salida).select_option(str(kilo.pk))

    expect(_aviso(salida, cemento)).to_be_hidden()
    assert pedidas == []
    _cantidad(salida).fill("3")
    _salio(salida, "3 kilo = 0.06 bulto")


def test_al_volver_con_atras_lo_escrito_sigue_en_la_unidad_que_dice_el_selector(
    salida, g, cemento, caja, kilo
):
    """El navegador repone la cantidad y la unidad con que se dejó la captura: las cifras son de
    esa unidad, y cambiarla convierte desde ella."""
    leyenda = salida.locator("[data-captura] [data-muestra=nombre]").first
    expect(leyenda).to_have_text("bulto")
    _selector(salida).select_option(str(kilo.pk))
    _cantidad(salida).fill("150")
    expect(leyenda).to_have_text("kilo")

    salida.goto(reverse("almacen:existencias", args=[g.obra.pk]))
    salida.go_back()

    expect(_cantidad(salida)).to_have_value("150")
    expect(_selector(salida)).to_have_value(str(kilo.pk))
    expect(leyenda).to_have_text("kilo")
    _selector(salida).select_option("")
    expect(_cantidad(salida)).to_have_value("3")  # 150 kilo, no 150 bulto
    expect(leyenda).to_have_text("bulto")
    _salio(salida, "3 bulto")


# ───── La unidad recién dada de alta ─────


def _dar_de_alta_bolsa(pagina):
    pagina.locator("[data-captura] [data-otra-unidad]").click()
    ventana = pagina.locator("dialog[data-ventana-de-unidad]")
    expect(ventana).to_be_visible()
    ventana.locator("[data-ventana-nombre]").fill("bolsa")
    ventana.locator("[data-ventana-factor]").fill("0.5")
    ventana.locator("[data-ventana-agregar]").click()
    expect(ventana).to_be_hidden()


def test_mientras_llegan_las_cifras_de_la_unidad_dada_de_alta_no_se_registra(salida, cemento):
    _cantidad(salida).fill("2")
    detenidas = detener(salida)

    _dar_de_alta_bolsa(salida)

    esperar(salida, detenidas, 1)
    expect(_aviso(salida, cemento)).to_have_text(CONVIRTIENDO)
    _registrar(salida)
    assert no_se_recargo(salida)
    soltar(salida, detenidas[0])
    expect(_aviso(salida, cemento)).to_be_hidden()
    expect(_cantidad(salida)).to_have_value("4")
    _salio(salida, "4 bolsa = 2 bulto")


def test_la_unidad_dada_de_alta_con_el_campo_vacio_tambien_espera_sus_cifras(salida, g, cemento):
    detenidas = detener(salida)

    _dar_de_alta_bolsa(salida)

    esperar(salida, detenidas, 1)
    expect(_aviso(salida, cemento)).to_have_text(CONVIRTIENDO)
    # Lo que se escribe mientras ya va en bolsa, pero las cifras de bolsa aún no llegan.
    _cantidad(salida).fill("3")
    _registrar(salida)
    assert no_se_recargo(salida)
    assert list(salidas.de_la_obra(g.obra)) == []
    soltar(salida, detenidas[0])
    expect(_aviso(salida, cemento)).to_be_hidden()
    expect(_cantidad(salida)).to_have_value("3")
    _salio(salida, "3 bolsa = 1.5 bulto")


# ───── «Enviar a otro almacén» y «Solicitar ajuste» ─────


def test_enviar_a_otro_almacen_no_envia_mientras_convierte_y_envia_lo_convertido(
    navegador, g, cemento, caja
):
    alameda = obra_con_almacen("Alameda")
    pagina = navegador(g.almacenista)
    pagina.goto(reverse("almacen:enviar_traspaso", args=[g.obra.pk]))
    marcar(pagina)
    renglon = pagina.locator("tr[data-captura]").filter(
        has=pagina.locator(f"[data-selector-de-unidad='{cemento.pk}']")
    )
    pagina.locator("select[name=almacen]").select_option(str(almacenes.de(alameda.obra).pk))
    renglon.locator("select").select_option(str(caja.pk))
    renglon.locator("input[name^=cantidad]").fill("2")
    detenidas = detener(pagina)
    renglon.locator("select").select_option("")
    esperar(pagina, detenidas, 1)

    pagina.get_by_role("button", name="Enviar").click()

    expect(_aviso(pagina, cemento)).to_have_text(CONVIRTIENDO)
    assert no_se_recargo(pagina)
    assert list(traspasos.en_transito(g.obra)) == []
    soltar(pagina, detenidas[0])
    expect(_aviso(pagina, cemento)).to_be_hidden()
    expect(renglon.locator("input[name^=cantidad]")).to_have_value("14")

    pagina.get_by_role("button", name="Enviar").click()
    pagina.wait_for_url(lambda url: "/traspasos/enviar/" not in url)
    (traspaso,) = traspasos.en_transito(g.obra)
    enviados = [(r.insumo, r.enviada, r.nombre_de_unidad) for r in traspaso.renglones.all()]
    assert enviados == [(cemento, D("14"), "bulto")]  # no 2 bulto


def test_solicitar_ajuste_no_envia_mientras_convierte_y_solicita_lo_convertido(
    navegador, g, cemento, caja
):
    pagina = navegador(g.almacenista)
    pagina.goto(reverse("almacen:solicitar_ajuste", args=[cemento.pk]))
    marcar(pagina)
    captura = pagina.locator("form[data-captura]")
    captura.locator("input[name=en_mas][value='1']").check()
    captura.locator("select[name=motivo]").select_option("merma")
    captura.locator("select[name=unidad]").select_option(str(caja.pk))
    captura.locator("input[name=cantidad]").fill("2")
    detenidas = detener(pagina)
    captura.locator("select[name=unidad]").select_option("")
    esperar(pagina, detenidas, 1)

    captura.get_by_role("button", name="Solicitar ajuste").click()

    expect(_aviso(pagina, cemento)).to_have_text(CONVIRTIENDO)
    assert no_se_recargo(pagina)
    assert not Ajuste.objects.exists()
    soltar(pagina, detenidas[0])
    expect(_aviso(pagina, cemento)).to_be_hidden()
    expect(captura.locator("input[name=cantidad]")).to_have_value("14")

    captura.get_by_role("button", name="Solicitar ajuste").click()
    pagina.wait_for_url(lambda url: "/ajuste/" not in url)
    ajuste = Ajuste.objects.get()
    assert (ajuste.cantidad, ajuste.unidad_de_compra, ajuste.en_mas) == (D("14"), None, True)

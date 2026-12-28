"""La ventana «Otra unidad…» del paso 4 de la requisición, en Chromium (fixture `navegador`): dar
de alta una unidad sin salir de la pantalla la deja elegida en el bloque desde el que se dio de
alta, convierte lo escrito en él y muestra su saldo y su máx en ella, sin cambiar nada más; la
equivalencia se escribe en cualquier sentido y se lee al revés antes de guardar; buscar en el
catálogo dice si el insumo ya la tiene. Cambiar de unidad convierte lo escrito (el servidor) sin
pasar del máx.

Dos insumos en el paso 4 (Muros del edificio 1): el cemento MAT-CEM (4 bulto por requisitar, con
su unidad «kilo» de 0.02 bulto) y la arena MAT-ARE (0.8 m3)."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import unidades
from compras import requisiciones
from compras.tests.utiles import arboleda

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

_EL_ALTA = re.compile(r"/unidades/alta/$")  # la petición con que la ventana da de alta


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
def kilo(g, cemento):
    return unidades.definir(g.compras, cemento, "kilo", D("0.02"))


@pytest.fixture
def paso_4(navegador, g, cemento, arena, kilo):
    """El paso 4 con los dos insumos, abierto por el residente."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    url = reverse("compras:agregar", args=[requisicion.pk])
    pagina = navegador(g.residente)
    pagina.goto(f"{url}?p={g.muros(1).pk}&insumo={cemento.pk}&insumo={arena.pk}")
    return pagina


def _bloque(pagina, insumo):
    return pagina.locator(f"[data-bloque][data-insumo='{insumo.pk}']")


def _ventana(pagina):
    return pagina.locator("dialog[data-ventana-de-unidad]")


def _aviso(bloque):
    return bloque.locator("[data-aviso]:not([data-en-unidad])")


def test_dar_de_alta_pza_desde_la_ventana_convierte_lo_escrito_y_deja_lo_demas(
    paso_4, g, cemento, arena, kilo
):
    # Ya van 0.3 m3 de arena en el borrador: quedan 0.5 por requisitar de 0.8 de la explosión.
    borrador = requisiciones.borrador_de(g.residente, g.obra)
    ya_van = [requisiciones.PorAgregar(arena, D("0.3"))]
    requisiciones.agregar_varios(borrador, [g.muros(1)], ya_van)
    paso_4.reload()
    del_cemento, de_la_arena = _bloque(paso_4, cemento), _bloque(paso_4, arena)
    # 300 kilo rebasan lo por requisitar (200 kilo), y 1.5 m3 rebasan 0.5: los dos piden motivo.
    del_cemento.locator("select").select_option(str(kilo.pk))
    del_cemento.locator("input[name^=cantidad]").fill("300")
    del_cemento.locator("textarea").fill("Merma del colado")
    del_cemento.locator("[data-siguiente]").click()
    de_la_arena.locator("input[name^=cantidad]").fill("1.5")
    de_la_arena.locator("textarea").fill("Firme del patio")

    de_la_arena.locator("[data-otra-unidad]").click()
    ventana = _ventana(paso_4)
    expect(ventana).to_be_visible()
    expect(ventana.locator("[data-ventana-insumo]")).to_have_text(arena.descripcion)
    ventana.locator("[data-ventana-nombre]").fill("PZA")
    ventana.locator("[data-ventana-factor]").fill("0.00672")
    ventana.locator("[data-ventana-agregar]").click()
    expect(ventana).to_be_hidden()

    (pza,) = unidades.de(arena)
    selector = de_la_arena.locator("select")
    expect(selector).to_have_value(str(pza.pk))
    expect(selector.locator("option:checked")).to_have_text("1 PZA = 0.00672 m3")
    # 1.5 m3 son 223.2142857… PZA, a los 4 decimales del campo.
    expect(de_la_arena.locator("input[name^=cantidad]")).to_have_value("223.2143")
    # Lo por requisitar y la explosión, en PZA: 0.5 / 0.00672 = 74.4047619… y 0.8 / 0.00672 =
    # 119.047619…; el máx, hacia abajo: 74.4047.
    expect(de_la_arena.locator("[data-muestra=cifra]")).to_have_text("74.4048")
    expect(de_la_arena.locator("[data-muestra=nombre]")).to_have_text("PZA")
    expect(de_la_arena.locator("[data-muestra=opus]")).to_have_text("= 0.5 m3 de Opus")
    expect(de_la_arena.locator("[data-muestra=leyenda]")).to_have_text(
        "74.4048 PZA de 119.0476 de la explosión"
    )
    expect(_aviso(de_la_arena)).to_have_text(
        "Te pasas por 148.8096 PZA: pides 223.2143 y quedan 74.4047 PZA = 0.5 m3 de Opus. "
        "Escribe el motivo."
    )
    expect(de_la_arena.locator("textarea")).to_be_visible()
    expect(de_la_arena.locator("textarea")).to_have_value("Firme del patio")
    de_la_arena.locator("[data-maximo]").click()
    expect(de_la_arena.locator("input[name^=cantidad]")).to_have_value("74.4047")
    expect(_aviso(de_la_arena)).to_be_hidden()
    # El cemento queda como estaba, y sin PZA: es de otra clave.
    expect(del_cemento.locator("select")).to_have_value(str(kilo.pk))
    expect(del_cemento.locator(f"option[value='{pza.pk}']")).to_have_count(0)
    expect(del_cemento.locator("input[name^=cantidad]")).to_have_value("300")
    expect(del_cemento.locator("textarea")).to_have_value("Merma del colado")


def test_el_max_de_la_recien_dada_de_alta_en_dos_lotes_no_pide_un_motivo_de_mas(
    navegador, g, arena
):
    """Quedan 0.33335 m3 en cada uno de dos lotes: en PZA = 0.00672 m3, el máx es 99.2112, el de la
    página recargada. Con el de hoy (99.1964), 99.2 pedía un motivo que el servidor no pide."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    for lote in (1, 2):
        ya_van = [requisiciones.PorAgregar(arena, D("0.46665"))]
        requisiciones.agregar_varios(requisicion, [g.muros(lote)], ya_van)
    url = reverse("compras:agregar", args=[requisicion.pk])
    pagina = navegador(g.residente)
    pagina.goto(f"{url}?p={g.muros(1).pk}&p={g.muros(2).pk}&insumo={arena.pk}")
    bloque = _bloque(pagina, arena)
    campo = bloque.locator("input[name^=cantidad]")

    bloque.locator("[data-otra-unidad]").click()
    ventana = _ventana(pagina)
    ventana.locator("[data-ventana-nombre]").fill("PZA")
    ventana.locator("[data-ventana-factor]").fill("0.00672")
    ventana.locator("[data-ventana-agregar]").click()
    expect(ventana).to_be_hidden()
    expect(bloque.locator("[data-muestra=nombre]")).to_have_text("PZA")

    bloque.locator("[data-maximo]").click()
    expect(campo).to_have_value("99.2112")
    expect(_aviso(bloque)).to_be_hidden()
    campo.fill("99.2")
    expect(_aviso(bloque)).to_be_hidden()
    expect(bloque.locator("[data-motivo]")).to_be_hidden()
    # Control: 99.22 sí lo pide.
    campo.fill("99.22")
    expect(_aviso(bloque)).to_have_text(
        "Te pasas por 0.0088 PZA: pides 99.22 y quedan 99.2112 PZA = 0.6667 m3 de Opus. "
        "Escribe el motivo."
    )
    expect(bloque.locator("[data-motivo]")).to_be_visible()


def test_la_ventana_busca_en_el_catalogo_y_elige_la_que_el_insumo_ya_tiene(paso_4, cemento, arena):
    # Fresnos da de alta el costal de su cemento con la página ya abierta: aplica a este.
    fresnos = arboleda(obra="Fresnos", sufijo="-f")
    costal = unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "costal", D("0.5"))
    del_cemento = _bloque(paso_4, cemento)
    del_cemento.locator("input[name^=cantidad]").fill("3")

    del_cemento.locator("[data-otra-unidad]").click()
    ventana = _ventana(paso_4)
    ventana.locator("[data-ventana-nombre]").fill("o")
    catalogo = ventana.locator("[data-ventana-catalogo]")
    # Las unidades de Opus también están: la hora de la revolvedora y el bulto del cemento.
    expect(catalogo.locator("[data-nombre='hora']")).to_be_visible()
    expect(catalogo.locator("[data-nombre='bulto']")).to_contain_text(
        "Ya la tiene: bulto (de Opus)"
    )
    encontrado = catalogo.locator("[data-nombre='costal']")
    expect(encontrado).to_contain_text("Ya la tiene: 1 costal = 0.5 bulto")
    encontrado.get_by_role("button", name="Elegir").click()

    expect(ventana).to_be_hidden()
    expect(del_cemento.locator("select")).to_have_value(str(costal.pk))
    expect(del_cemento.locator("option:checked")).to_have_text("1 costal = 0.5 bulto")
    # 3 bulto son 6 costal, y los 4 bulto por requisitar, 8.
    expect(del_cemento.locator("input[name^=cantidad]")).to_have_value("6")
    expect(del_cemento.locator("[data-muestra=cifra]")).to_have_text("8")
    expect(_bloque(paso_4, arena).locator(f"option[value='{costal.pk}']")).to_have_count(0)


def test_la_equivalencia_se_escribe_al_reves_y_se_lee_antes_de_guardar(paso_4, cemento, arena):
    de_la_arena = _bloque(paso_4, arena)
    _bloque(paso_4, cemento).locator("[data-siguiente]").click()
    de_la_arena.locator("input[name^=cantidad]").fill("1.5")
    de_la_arena.locator("[data-otra-unidad]").click()
    ventana = _ventana(paso_4)
    ventana.locator("[data-ventana-nombre]").fill("PZA")
    lectura = ventana.locator("[data-ventana-lectura]")

    ventana.locator("[data-ventana-factor]").fill("0.00672")
    expect(lectura).to_have_text("Es decir, 1 m3 = 148.8095238095 PZA.")
    ventana.locator("[data-ventana-sentido][value=al_reves]").check()
    expect(ventana.locator("label[for=ventana-de-unidad-factor]")).to_have_text(
        "1 m3 equivale a (en PZA)"
    )
    ventana.locator("[data-ventana-factor]").fill("148.8")
    # Lo que se guarda: 1/148.8 a diez decimales.
    expect(lectura).to_have_text("Es decir, 1 PZA = 0.0067204301 m3.")
    ventana.locator("[data-ventana-agregar]").click()

    expect(ventana).to_be_hidden()
    expect(de_la_arena.locator("option:checked")).to_have_text("1 PZA = 0.0067204301 m3")
    (pza,) = unidades.de(arena)
    assert pza.factor == D("0.0067204301")
    expect(de_la_arena.locator("input[name^=cantidad]")).to_have_value("223.2")


def test_cambiar_de_unidad_convierte_lo_escrito_sin_pasar_del_max(paso_4, g, cemento, arena, kilo):
    unidades.definir(g.compras, arena, "cubeta", D("0.003"))
    paso_4.reload()
    del_cemento, de_la_arena = _bloque(paso_4, cemento), _bloque(paso_4, arena)
    campo_del_cemento = del_cemento.locator("input[name^=cantidad]")
    campo_de_la_arena = de_la_arena.locator("input[name^=cantidad]")
    # 300 kilo rebasan el máx de 200 kilo: pasan tal cual a 6 bulto, no al máx de 4.
    del_cemento.locator("select").select_option(str(kilo.pk))
    campo_del_cemento.fill("300")
    del_cemento.locator("select").select_option("")
    expect(campo_del_cemento).to_have_value("6")
    del_cemento.locator("[data-siguiente]").click()

    # En el máx de 0.8 m3: 0.8 / 0.003 = 266.666…, HALF_UP 266.6667, pero el máx es 266.6666.
    de_la_arena.locator("[data-maximo]").click()
    expect(campo_de_la_arena).to_have_value("0.8")
    de_la_arena.locator("select").select_option(label="1 cubeta = 0.003 m3")
    expect(campo_de_la_arena).to_have_value("266.6666")
    expect(de_la_arena.locator("[data-muestra=nombre]")).to_have_text("cubeta")
    expect(_aviso(de_la_arena)).to_be_hidden()
    de_la_arena.locator("select").select_option("")
    expect(campo_de_la_arena).to_have_value("0.8")


def test_un_nombre_que_se_parece_a_otro_se_agrega_de_todos_modos(paso_4, cemento, arena, kilo):
    del_cemento, de_la_arena = _bloque(paso_4, cemento), _bloque(paso_4, arena)
    del_cemento.locator("[data-siguiente]").click()
    de_la_arena.locator("[data-otra-unidad]").click()
    ventana = _ventana(paso_4)
    ventana.locator("[data-ventana-nombre]").fill("kilos")
    ventana.locator("[data-ventana-factor]").fill("0.0005")
    ventana.locator("[data-ventana-agregar]").click()

    parecidos = ventana.locator("[data-ventana-parecidos]")
    expect(parecidos.locator("[data-nombre]")).to_have_text(["kilo"])
    assert unidades.de(arena) == []
    ventana.locator("[data-ventana-de-todos-modos]").click()

    expect(ventana).to_be_hidden()
    (kilos,) = unidades.de(arena)
    assert (kilos.nombre, kilos.factor) == ("kilos", D("0.0005"))
    expect(de_la_arena.locator("select")).to_have_value(str(kilos.pk))
    expect(del_cemento.locator("select")).to_have_value("")


def test_cancelar_la_ventana_no_cambia_nada(paso_4, cemento, arena, kilo):
    del_cemento = _bloque(paso_4, cemento)
    del_cemento.locator("select").select_option(str(kilo.pk))
    del_cemento.locator("input[name^=cantidad]").fill("150")

    del_cemento.locator("[data-otra-unidad]").click()
    ventana = _ventana(paso_4)
    ventana.locator("[data-ventana-nombre]").fill("PZA")
    ventana.locator("[data-ventana-factor]").fill("0.00672")
    ventana.locator("[data-ventana-cancelar]").click()

    expect(ventana).to_be_hidden()
    expect(del_cemento.locator("select")).to_have_value(str(kilo.pk))
    expect(del_cemento.locator("option")).to_have_count(2)
    expect(del_cemento.locator("input[name^=cantidad]")).to_have_value("150")
    assert [u.nombre for u in unidades.de(cemento)] == ["kilo"]
    # Control: la misma ventana, abierta otra vez, sí da de alta.
    del_cemento.locator("[data-otra-unidad]").click()
    expect(ventana.locator("[data-ventana-nombre]")).to_have_value("")
    ventana.locator("[data-ventana-nombre]").fill("PZA")
    ventana.locator("[data-ventana-factor]").fill("0.00672")
    ventana.locator("[data-ventana-agregar]").click()
    expect(ventana).to_be_hidden()
    expect(del_cemento.locator("option")).to_have_count(3)


def _agregar_y_cancelar(pagina, bloque, nombre: str, factor: str):
    """Da de alta la unidad desde el `bloque` y cancela la ventana con el alta en camino. Devuelve
    cómo hacerla llegar, o fallar con `falla`: espera a que la página reciba la respuesta."""
    detenidas = []
    pagina.route(_EL_ALTA, lambda ruta: detenidas.append(ruta), times=1)
    bloque.locator("[data-otra-unidad]").click()
    ventana = _ventana(pagina)
    ventana.locator("[data-ventana-nombre]").fill(nombre)
    ventana.locator("[data-ventana-factor]").fill(factor)
    with pagina.expect_request(_EL_ALTA):
        ventana.locator("[data-ventana-agregar]").click()
    ventana.locator("[data-ventana-cancelar]").click()
    expect(ventana).to_be_hidden()

    def llega(*, falla=False):
        (detenida,) = detenidas
        evento = "requestfailed" if falla else "requestfinished"
        with pagina.expect_event(evento, lambda p: _EL_ALTA.search(p.url)):
            detenida.abort() if falla else detenida.continue_()
        pagina.wait_for_timeout(300)  # lo que la página haga con la respuesta

    return llega


def test_cancelar_con_el_alta_en_camino_no_cambia_la_unidad(paso_4, cemento):
    del_cemento = _bloque(paso_4, cemento)
    del_cemento.locator("input[name^=cantidad]").fill("3")

    llega = _agregar_y_cancelar(paso_4, del_cemento, "saco", "0.5")
    llega()

    expect(del_cemento.locator("select")).to_have_value("")
    expect(del_cemento.locator("input[name^=cantidad]")).to_have_value("3")
    # Control: el alta sí se guardó, y desde la ventana se elige.
    (saco,) = [u for u in unidades.de(cemento) if u.nombre == "saco"]
    del_cemento.locator("[data-otra-unidad]").click()
    ventana = _ventana(paso_4)
    ventana.locator("[data-ventana-nombre]").fill("saco")
    encontrado = ventana.locator("[data-ventana-catalogo] [data-nombre='saco']")
    encontrado.get_by_role("button", name="Elegir").click()
    expect(del_cemento.locator("select")).to_have_value(str(saco.pk))
    expect(del_cemento.locator("input[name^=cantidad]")).to_have_value("6")


def test_el_alta_que_se_cancelo_no_cae_en_la_ventana_de_otro_insumo(paso_4, cemento, arena):
    del_cemento, de_la_arena = _bloque(paso_4, cemento), _bloque(paso_4, arena)
    llega = _agregar_y_cancelar(paso_4, del_cemento, "saco", "0.5")
    del_cemento.locator("[data-siguiente]").click()
    de_la_arena.locator("[data-otra-unidad]").click()
    ventana = _ventana(paso_4)
    ventana.locator("[data-ventana-nombre]").fill("PZA")
    # La que está en camino no detiene a esta.
    expect(ventana.locator("[data-ventana-agregar]")).to_be_enabled()

    llega()

    expect(ventana).to_be_visible()
    expect(ventana.locator("[data-ventana-nombre]")).to_have_value("PZA")
    expect(de_la_arena.locator("select")).to_have_value("")
    expect(del_cemento.locator("select")).to_have_value("")
    # Control: la de la arena sí se da de alta y queda elegida en ella.
    ventana.locator("[data-ventana-factor]").fill("0.00672")
    ventana.locator("[data-ventana-agregar]").click()
    expect(ventana).to_be_hidden()
    expect(de_la_arena.locator("option:checked")).to_have_text("1 PZA = 0.00672 m3")
    expect(del_cemento.locator("select")).to_have_value("")


def test_el_alta_que_se_cancelo_y_falla_no_toca_la_ventana_de_otro_insumo(paso_4, cemento, arena):
    """Falla con la de la arena también en camino: ni avisa en su ventana ni deja agregarla otra
    vez."""
    del_cemento, de_la_arena = _bloque(paso_4, cemento), _bloque(paso_4, arena)
    llega = _agregar_y_cancelar(paso_4, del_cemento, "saco", "0.5")
    del_cemento.locator("[data-siguiente]").click()
    de_la_arena_en_camino = []
    paso_4.route(_EL_ALTA, lambda ruta: de_la_arena_en_camino.append(ruta))
    de_la_arena.locator("[data-otra-unidad]").click()
    ventana = _ventana(paso_4)
    ventana.locator("[data-ventana-nombre]").fill("PZA")
    ventana.locator("[data-ventana-factor]").fill("0.00672")
    agregar, aviso = (ventana.locator(f"[data-ventana-{cual}]") for cual in ("agregar", "aviso"))
    with paso_4.expect_request(_EL_ALTA):
        agregar.click()
    expect(agregar).to_be_disabled()

    llega(falla=True)

    expect(aviso).to_be_hidden()
    expect(agregar).to_be_disabled()
    # Control: si falla la suya, sí avisa y deja intentar de nuevo.
    (suya,) = de_la_arena_en_camino
    suya.abort()
    expect(aviso).to_have_text(
        "No se pudo dar de alta la unidad. Revisa la conexión e intenta de nuevo."
    )
    expect(agregar).to_be_enabled()
    paso_4.unroute(_EL_ALTA)
    agregar.click()
    expect(ventana).to_be_hidden()
    expect(de_la_arena.locator("option:checked")).to_have_text("1 PZA = 0.00672 m3")

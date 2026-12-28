"""La barra plegada de «Pedidos por facturar», en Chromium (fixture `navegador`, ticket
#155): sale con la primera marcada, se repinta con cada casilla sin pedir la página (htmx pide la
barra al servidor; el navegador no calcula) y se va con la última. En el celular ocupa dos
renglones sobre la navegación inferior, y en la ventana baja sigue fija al pie, a diferencia de la
barra de envío. Sus avisos van en un bloque con tope: con los que sean, no tapa lo último de la
pantalla ni lo que toma el foco. Los datos son los comunes de la spec #150
(`compras.tests.ligar_en_facturas`): Tomás, con el PE-412 elegido; los de lo que deja de contar, los
de `tests.pagos_por_factura`."""

import datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.tests.ligar_en_facturas import encinal, pestana_del_pedido
from tests.navegador import (
    ALTO_DEL_PISO,
    CELULAR,
    ESCRITORIO_CHICO,
    LAPTOP,
    abrir,
    en_la_ventana,
    se_desplaza_por_dentro,
)
from tests.pagos_por_factura import DatosComunes, transferencia

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Una ventana baja de escritorio (`DESIGN.md`, «Layout»): menos de 700 px de alto.
ALTO_BAJO = 650
# Un celular acostado: poco alto entre la barra de arriba y las de abajo.
ACOSTADO = (844, 390)


def _ruta(e, *marcadas: str) -> str:
    return pestana_del_pedido(e["PE-412"], [("marcada", e[f].pk) for f in marcadas])


def _casilla(pagina, e, folio: str):
    return pagina.locator(f"[data-candidata='{e[folio].pk}'] [data-casilla]")


def test_la_barra_sale_con_la_primera_se_repinta_y_se_va_con_la_ultima(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e), LAPTOP)
    barra = pagina.locator("[data-barra]")
    falta = barra.locator("[data-renglon=falta]")
    expect(barra).to_have_count(0)
    pagina.evaluate("window.sigueLaMisma = true")

    _casilla(pagina, e, "BV-2001").check()
    expect(falta).to_have_text("falta por facturar $75,360.56")
    expect(barra.locator("[data-ligar-marcadas]")).to_have_text("Ligar 1 factura")

    _casilla(pagina, e, "BV-2002").check()
    expect(falta).to_have_text("falta por facturar $67,384.40")
    expect(barra.locator("[data-ligar-marcadas]")).to_have_text("Ligar 2 facturas")
    consulta = parse_qs(urlsplit(pagina.url).query)
    assert sorted(consulta["marcada"]) == sorted([str(e["BV-2001"].pk), str(e["BV-2002"].pk)])

    _casilla(pagina, e, "BV-2002").uncheck()
    expect(falta).to_have_text("falta por facturar $75,360.56")
    _casilla(pagina, e, "BV-2001").uncheck()
    expect(barra).to_have_count(0)
    assert pagina.evaluate("window.sigueLaMisma") is True  # no se pidió otra página


def test_marcar_con_la_sesion_terminada_lleva_a_entrar_y_regresa_al_pedido(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e), LAPTOP)
    estaba = urlsplit(pagina.url)
    pagina.context.clear_cookies(name="sessionid")

    _casilla(pagina, e, "BV-2001").click()

    pagina.wait_for_url(lambda url: urlsplit(url).path == reverse("cuentas:entrar"))
    expect(pagina.locator("[data-como-entrar]")).to_contain_text("Tu sesión terminó.")
    (regresa,) = parse_qs(urlsplit(pagina.url).query)["next"]
    assert regresa == f"{estaba.path}?{estaba.query}"


def test_ver_sus_conceptos_despues_de_marcar_conserva_las_marcadas(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e), LAPTOP)
    _casilla(pagina, e, "BV-2001").check()
    expect(pagina.locator("[data-barra] [data-renglon=falta]")).to_have_text(
        "falta por facturar $75,360.56"
    )

    with pagina.expect_navigation():
        pagina.locator(f"[data-candidata='{e['BV-2003'].pk}'] [data-desplegar]").click()

    expect(_casilla(pagina, e, "BV-2001")).to_be_checked()
    expect(pagina.locator(f"[data-candidata='{e['BV-2003'].pk}'] [data-cuerpo]")).to_have_count(1)
    expect(pagina.locator("[data-barra]")).to_have_count(1)


def test_en_el_celular_la_barra_ocupa_dos_renglones_sobre_la_navegacion_inferior(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e, "BV-2001"), CELULAR)
    barra = pagina.locator("[data-barra]")
    falta = barra.locator("[data-renglon=falta]")
    ligar = barra.locator("[data-ligar-marcadas]")
    expect(falta).to_have_text("falta por facturar $75,360.56")
    expect(ligar).to_have_text("Ligar 1 factura")

    # Arriba la falta, abajo Ligar: dos renglones, sin lo tenue ni Revisar estatus.
    de_la_falta, del_boton = falta.bounding_box(), ligar.bounding_box()
    assert de_la_falta["y"] + de_la_falta["height"] <= del_boton["y"]
    expect(barra.locator("[data-cuantas]")).to_be_hidden()
    expect(barra.locator("[data-revisar-marcadas]")).to_be_hidden()
    caja = barra.bounding_box()
    assert caja["height"] < 2 * (del_boton["y"] + del_boton["height"] - de_la_falta["y"])

    # Sin tapar la navegación inferior: la barra acaba antes de que ella empiece.
    navinf = pagina.get_by_role("navigation", name="Accesos", exact=True)
    assert caja["y"] + caja["height"] <= navinf.bounding_box()["y"]
    assert en_la_ventana(barra).entero


@pytest.mark.parametrize(
    ("pedido", "dice"),
    [
        ("PE-15", "F-501 deja de contar: la sustituye F-502"),
        ("PE-11", "F-501, del PE-15, deja de contar: la sustituye F-502"),
    ],
    ids=["del_mismo_pedido", "de_otro_pedido"],
)
def test_lo_que_deja_de_contar_se_ve_en_el_celular_y_en_el_escritorio(
    navegador, archivos_en_memoria, pedido, dice
):
    """F-502 sustituye a F-501, ligada al PE-15: marcada para él o para otro pedido, la barra lo
    avisa antes de ligar, plegada y desplegada. Lo tenue sigue solo en el escritorio."""
    c = DatosComunes(archivos_en_memoria)
    f502 = c.otra_factura("502", "3200.00", dia=8, sustituye=c["F-501"])
    ruta = pestana_del_pedido(c[pedido], [("marcada", f502.pk)])

    for ancho in (CELULAR, LAPTOP):  # el escritorio, de control
        pagina = abrir(navegador, c.tomas, ruta, ancho)
        barra = pagina.locator("[data-barra]")
        aviso = barra.locator("[data-deja-de-contar]")
        expect(aviso).to_have_text(dice)
        expect(aviso).to_be_visible()
        assert en_la_ventana(aviso).entero
        assert en_la_ventana(barra).entero
        expect(barra.locator("[data-cuantas]")).to_be_visible(visible=ancho == LAPTOP)
        barra.locator("[data-ver-comparacion]").click()
        expect(barra.locator("[data-comparacion]")).to_have_attribute("open", "")
        expect(aviso).to_be_visible()
        assert en_la_ventana(aviso).entero


def _con_avisos_largos(
    archivos_en_memoria, cuantos: int, *, y_una_en_dolares: bool = False
) -> tuple[DatosComunes, str]:
    """Los datos comunes y la ruta del PE-11 con `cuantos` marcadas de $6,500.00, que lo rebasan:
    cada una sustituye a una ligada a otro pedido con $500.00 pagados, así que su aviso es de los
    largos. `y_una_en_dolares`: también marcada, para el texto más largo de Ligar."""
    c = DatosComunes(archivos_en_memoria)
    c.otra_factura("103", "1000.00", dia=6, ligada_a="PE-10")
    sustituidas = [c[folio] for folio in ("F-501", "F-101", "F-102", "F-103")[:cuantos]]
    transferencia(c.rosa, *((f, "500.00") for f in sustituidas), fecha=datetime.date(2026, 12, 9))
    marcadas = [
        c.otra_factura(f"60{n}", "6500.00", dia=9, sustituye=f) for n, f in enumerate(sustituidas)
    ]
    if y_una_en_dolares:
        marcadas.append(c.otra_factura("701", "580.00", dia=9, moneda="USD"))
    return c, pestana_del_pedido(c["PE-11"], [("marcada", f.pk) for f in marcadas])


@pytest.mark.parametrize(
    ("ancho", "cuantos", "y_una_en_dolares", "arriba_de_ligar"),
    [
        (CELULAR, 3, False, "[data-ver-comparacion]"),
        (CELULAR, 4, False, "[data-ver-comparacion]"),
        (LAPTOP, 3, False, "[data-renglon=falta]"),
        (LAPTOP, 4, False, "[data-renglon=falta]"),
        # El escritorio más angosto, con el texto más largo: Ligar va bajo los otros botones.
        (ESCRITORIO_CHICO, 4, True, "[data-ver-comparacion]"),
    ],
    ids=["celular-3", "celular-4", "escritorio-3", "escritorio-4", "escritorio_chico-4"],
)
def test_con_muchos_avisos_la_barra_no_tapa_lo_ultimo_de_la_pantalla(
    navegador, archivos_en_memoria, ancho, cuantos, y_una_en_dolares, arriba_de_ligar
):
    """Con los avisos que sean y Ligar en su propio renglón, porque dice por cuánto rebasan: al
    llegar al final de la página, «Desligar» de la última ligada queda arriba de la barra y se
    puede pulsar."""
    c, ruta = _con_avisos_largos(archivos_en_memoria, cuantos, y_una_en_dolares=y_una_en_dolares)
    pagina = abrir(navegador, c.tomas, ruta, ancho, ALTO_DEL_PISO)
    barra = pagina.locator("[data-barra]")
    expect(barra.locator("[data-deja-de-contar]")).to_have_count(cuantos)
    ligar = barra.locator("[data-ligar-marcadas]")
    expect(ligar).to_contain_text("rebasan por")
    assert en_la_ventana(barra.locator(arriba_de_ligar)).abajo <= en_la_ventana(ligar).arriba
    desligar = pagina.get_by_text("Desligar", exact=True)
    # Control: antes de recorrer la página, queda bajo la barra o más abajo.
    assert en_la_ventana(desligar).abajo > en_la_ventana(barra).arriba

    pagina.evaluate("() => scrollTo(0, document.documentElement.scrollHeight)")
    pagina.wait_for_function("() => scrollY > 0")

    assert en_la_ventana(desligar).asoma
    assert en_la_ventana(desligar).abajo <= en_la_ventana(barra).arriba
    desligar.click()
    expect(pagina.locator("[data-aviso-de-desligar]")).to_be_visible()


def _con_egresos_incompletos(archivos_en_memoria, cuantos: int) -> tuple[DatosComunes, str]:
    """Los datos comunes y la ruta del PE-11 con una marcada de $6,500.00, que lo rebasa, y
    `cuantos` egresos que la acreditan a ella y a otra sin marcar."""
    c = DatosComunes(archivos_en_memoria)
    marcada = c.otra_factura("601", "6500.00", dia=9)
    sin_marcar = c.otra_factura("602", "700.00", dia=9)
    for n in range(cuantos):
        c.egreso(901 + n, f"{100 + n}.00", marcada, sin_marcar, dia=10)
    return c, pestana_del_pedido(c["PE-11"], [("marcada", marcada.pk)])


@pytest.mark.parametrize("ancho", [ESCRITORIO_CHICO, LAPTOP])
def test_con_varios_egresos_incompletos_la_barra_no_tapa_lo_ultimo_de_la_pantalla(
    navegador, archivos_en_memoria, ancho
):
    """Los egresos que empezarían a restar con otra van en el bloque con tope de los avisos, en
    tenue: con cinco, «Desligar» de la última ligada queda arriba de la barra."""
    c, ruta = _con_egresos_incompletos(archivos_en_memoria, 5)
    pagina = abrir(navegador, c.tomas, ruta, ancho, ALTO_DEL_PISO)
    barra = pagina.locator("[data-barra]")
    avisos = barra.locator("[data-avisos-de-la-barra]")
    incompletos = avisos.locator("[data-egreso-incompleto]")
    expect(incompletos).to_have_count(5)
    expect(incompletos.first).to_contain_text("empezaría a restar si se liga también")
    assert se_desplaza_por_dentro(avisos)
    # Con el aspecto del renglón tenue de arriba, no el ámbar de un aviso.
    color = "e => getComputedStyle(e).color"
    del_tenue = barra.locator("p:has([data-cuantas])").evaluate(color)
    assert incompletos.first.evaluate(color) == del_tenue
    desligar = pagina.get_by_text("Desligar", exact=True)

    pagina.evaluate("() => scrollTo(0, document.documentElement.scrollHeight)")
    pagina.wait_for_function("() => scrollY > 0")

    assert en_la_ventana(desligar).asoma
    assert en_la_ventana(desligar).abajo <= en_la_ventana(barra).arriba
    desligar.click()
    expect(pagina.locator("[data-aviso-de-desligar]")).to_be_visible()


def test_en_el_celular_los_egresos_incompletos_no_salen_ni_dejan_lugar(
    navegador, archivos_en_memoria
):
    """Lo tenue no sale en el celular: sin avisos, el bloque tampoco, ni el lugar que se le deja al
    pie. Con uno, el bloque sale solo con él."""
    c, ruta = _con_egresos_incompletos(archivos_en_memoria, 5)
    pagina = abrir(navegador, c.tomas, ruta, CELULAR)
    barra = pagina.locator("[data-barra]")
    expect(barra).to_be_visible()
    expect(barra.locator("[data-egreso-incompleto]")).to_have_count(5)
    expect(barra.locator("[data-avisos-de-la-barra]")).to_be_hidden()
    lugar = "() => parseFloat(getComputedStyle(document.querySelector('.contenido')).paddingBottom)"
    sin_avisos = pagina.evaluate(lugar)

    f502 = c.otra_factura("502", "3200.00", dia=8, sustituye=c["F-501"])
    pagina = abrir(navegador, c.tomas, f"{ruta}&marcada={f502.pk}", CELULAR)
    avisos = pagina.locator("[data-avisos-de-la-barra]")
    expect(avisos.locator("[data-deja-de-contar]")).to_be_visible()
    expect(avisos.locator("[data-egreso-incompleto]").first).to_be_hidden()
    assert pagina.evaluate(lugar) > sin_avisos


@pytest.mark.parametrize("cuantos", [0, 4], ids=["sin_avisos", "con_cuatro_avisos"])
@pytest.mark.parametrize("ancho", [320, CELULAR])
def test_en_el_celular_el_texto_de_ligar_se_parte_sin_salirse_de_la_barra(
    navegador, archivos_en_memoria, ancho, cuantos
):
    """El texto más largo de Ligar, cuando rebasan y una va en dólares, se parte y se lee
    entero dentro de la barra, y ella no tapa lo último de la pantalla."""
    if cuantos:
        c, ruta = _con_avisos_largos(archivos_en_memoria, cuantos, y_una_en_dolares=True)
    else:
        c = DatosComunes(archivos_en_memoria)
        marcadas = [c.otra_factura(f"60{n}", "6500.00", dia=9) for n in range(4)]
        marcadas.append(c.otra_factura("701", "580.00", dia=9, moneda="USD"))
        ruta = pestana_del_pedido(c["PE-11"], [("marcada", f.pk) for f in marcadas])
    pagina = abrir(navegador, c.tomas, ruta, ancho, ALTO_DEL_PISO)
    barra = pagina.locator("[data-barra]")
    ligar = barra.locator("[data-ligar-marcadas]")
    expect(ligar).to_contain_text("Ligar 5 facturas (rebasan por $")
    expect(ligar).to_contain_text("; 1 en USD, que no se suma)")

    assert ligar.evaluate("e => e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight")
    caja, de_la_barra = ligar.bounding_box(), barra.bounding_box()
    assert de_la_barra["x"] <= caja["x"]
    assert caja["x"] + caja["width"] <= de_la_barra["x"] + de_la_barra["width"]
    assert caja["y"] + caja["height"] <= de_la_barra["y"] + de_la_barra["height"]
    # Va en su renglón, bajo «Ver comparación».
    assert (
        en_la_ventana(barra.locator("[data-ver-comparacion]")).abajo <= en_la_ventana(ligar).arriba
    )

    pagina.evaluate("() => scrollTo(0, document.documentElement.scrollHeight)")
    pagina.wait_for_function("() => scrollY > 0")
    desligar = pagina.get_by_text("Desligar", exact=True)
    assert en_la_ventana(desligar).asoma
    assert en_la_ventana(desligar).abajo <= en_la_ventana(barra).arriba


@pytest.mark.parametrize(
    ("ancho", "alto", "de_arriba"),
    [
        (CELULAR, ALTO_DEL_PISO, ".barra"),
        (*ACOSTADO, ".barra"),
        (LAPTOP, ALTO_DEL_PISO, ".cabecera"),
    ],
    ids=["celular", "celular_acostado", "escritorio"],
)
def test_con_muchos_avisos_lo_que_toma_el_foco_no_queda_bajo_la_barra(
    navegador, archivos_en_memoria, ancho, alto, de_arriba
):
    """Con Tab, de Ligar se llega a «Desligar» de la primera ligada: si estaba bajo la barra, la
    página se recorre hasta dejarlo a la vista, entre ella y la de arriba."""
    c, ruta = _con_avisos_largos(archivos_en_memoria, 4)
    pagina = abrir(navegador, c.tomas, ruta, ancho, alto)
    barra = pagina.locator("[data-barra]")
    desligar = pagina.get_by_text("Desligar", exact=True)
    barra.locator("[data-ligar-marcadas]").focus()
    # Lo deja 20 px bajo la orilla de arriba de la barra.
    baja = en_la_ventana(desligar).abajo - en_la_ventana(barra).arriba - 20
    pagina.evaluate("baja => scrollBy(0, baja)", baja)
    assert en_la_ventana(desligar).abajo > en_la_ventana(barra).arriba  # control

    pagina.keyboard.press("Tab")

    expect(desligar).to_be_focused()
    assert en_la_ventana(desligar).abajo <= en_la_ventana(barra).arriba
    assert en_la_ventana(desligar).arriba >= en_la_ventana(pagina.locator(de_arriba)).abajo


def test_los_avisos_que_no_caben_se_recorren_con_el_teclado(navegador, archivos_en_memoria):
    c, ruta = _con_avisos_largos(archivos_en_memoria, 4)
    pagina = abrir(navegador, c.tomas, ruta, CELULAR)
    avisos = pagina.get_by_role("region", name="Avisos de lo marcado", exact=True)
    primero = avisos.locator("[data-deja-de-contar]").first
    ultimo = avisos.locator("[data-deja-de-contar]").last
    assert en_la_ventana(primero).arriba >= en_la_ventana(avisos).arriba
    assert en_la_ventana(ultimo).arriba >= en_la_ventana(avisos).abajo  # control: no se ve
    # Chromium ya le da el foco a una caja que se desplaza; otros navegadores, solo con el atributo.
    expect(avisos).to_have_attribute("tabindex", "0")

    pagina.locator("[data-comparar]").focus()  # el control de antes de la barra
    pagina.keyboard.press("Tab")
    expect(avisos).to_be_focused()
    pagina.keyboard.press("End")

    # Con un píxel de holgura: las cajas se miden con decimales.
    pagina.wait_for_function(
        """([ultimo, avisos]) =>
          ultimo.getBoundingClientRect().bottom <= avisos.getBoundingClientRect().bottom + 1""",
        arg=[ultimo.element_handle(), avisos.element_handle()],
    )


def test_con_dos_avisos_la_barra_no_tapa_lo_ultimo_de_la_pantalla(navegador, archivos_en_memoria):
    """Los avisos hacen más alta la barra: al llegar al final de la página, «Desligar» de la última
    ligada queda arriba de ella. Los dos se leen completos, sin recorrerlos."""
    c = DatosComunes(archivos_en_memoria)
    f502 = c.otra_factura("502", "3200.00", dia=8, sustituye=c["F-501"])
    f202 = c.otra_factura("202", "3100.00", dia=9, sustituye=c["F-201"])
    transferencia(c.rosa, (c["F-501"], "3000.00"), fecha=datetime.date(2026, 12, 9))
    ruta = pestana_del_pedido(c["PE-11"], [("marcada", f.pk) for f in (f502, f202)])
    pagina = abrir(navegador, c.tomas, ruta, CELULAR, 600)
    barra = pagina.locator("[data-barra]")
    expect(barra.locator("[data-deja-de-contar]")).to_have_count(2)
    assert not se_desplaza_por_dentro(barra.locator("[data-avisos-de-la-barra]"))
    desligar = pagina.get_by_text("Desligar", exact=True)
    assert not en_la_ventana(desligar).asoma  # control: hay que recorrer la página para verlo

    pagina.evaluate("() => scrollTo(0, document.documentElement.scrollHeight)")
    pagina.wait_for_function("() => scrollY > 0")

    assert en_la_ventana(desligar).asoma
    assert en_la_ventana(desligar).abajo <= en_la_ventana(barra).arriba


def test_en_la_ventana_baja_la_barra_sigue_fija_al_pie_al_recorrer_las_facturas(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e, "BV-2001"), LAPTOP, ALTO_BAJO, barras=True)
    barra = pagina.locator("[data-barra]")
    expect(barra.locator("[data-renglon=falta]")).to_have_text("falta por facturar $75,360.56")
    antes = en_la_ventana(barra)
    assert antes.entero
    assert antes.abajo == pytest.approx(ALTO_BAJO - 16, abs=1)  # 1rem sobre el pie
    renglon = pagina.locator(f"[data-candidata='{e['BV-2012'].pk}']")
    donde_estaba = en_la_ventana(renglon).arriba

    pagina.mouse.move(640, 300)
    pagina.mouse.wheel(0, 400)
    pagina.wait_for_function("() => scrollY > 0")
    pagina.wait_for_timeout(200)

    # Control: las facturas sí se recorrieron con la página.
    assert en_la_ventana(renglon).arriba < donde_estaba
    despues = en_la_ventana(barra)
    assert despues.entero
    assert despues.abajo == pytest.approx(antes.abajo, abs=1)
    assert barra.evaluate("e => getComputedStyle(e).position") == "fixed"

"""La unidad del insumo al editar sus cantidades, en Chromium (fixture `navegador`): cambiar el
selector del encabezado convierte lo escrito en todos los campos del insumo con una sola petición al
almacén (static/js/convertir-cantidades.js) y nombra la unidad nueva junto a cada uno; «La de cada
renglón» los regresa a la suya; la unidad dada de alta en la ventana «Otra unidad…» queda elegida,
con lo escrito convertido y sin perder el motivo. Mientras convierte, la pantalla dice «Convirtiendo
las cantidades…» y «Guardar este insumo» no guarda; una conversión que falla o que llega tarde deja
el selector, los campos y la espera en lo último que se eligió. Lo que cabía en el saldo por
requisitar sigue cabiendo. Sin JavaScript: `test_unidad_al_editar.py`.

En el sintético, las unidades de compra del cemento gris «1 kilo = 0.02 bulto» y «1 caja = 7 bulto»,
y el borrador del residente con cemento en Muros E1 2, Muros E2 1, Muros E3 3, Cimentación E1 4,
Cimentación E2 5 y Cimentación E3 6 bulto. «Muros» pide 4 bulto por lote y «Cimentación» 61.20204:
salvo en «Lo que cabía en el saldo», nada de lo que escriben estas pruebas rebasa ni pide motivo."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import unidades
from compras import requisiciones
from compras.models import RenglonDeRequisicion
from compras.tests.utiles import arboleda, otro_residente

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Los seis renglones del cemento, en el orden en que se ven con «Todos los lotes».
SEIS = [
    ("Muros", 1),
    ("Muros", 2),
    ("Muros", 3),
    ("Cimentación", 1),
    ("Cimentación", 2),
    ("Cimentación", 3),
]
EN_BULTO = ["2", "1", "3", "4", "5", "6"]
EN_KILO = ["100", "50", "150", "200", "250", "300"]


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


@pytest.fixture
def kilo(g, cemento):
    return unidades.definir(g.compras, cemento, "kilo", D("0.02"))


@pytest.fixture
def caja(g, cemento):
    return unidades.definir(g.compras, cemento, "caja", D("7"))


def _partida(g, nombre, edificio):
    return g.muros(edificio) if nombre == "Muros" else g.cimentacion(edificio)


def _borrador(g, cemento, otro=None):
    """El borrador del residente con los seis renglones del cemento en bulto; con `otro`
    ((nombre, edificio), cantidad, unidad de compra), ese en otra unidad."""
    borrador = requisiciones.crear(g.residente, g.obra)
    for clave, cantidad in zip(SEIS, EN_BULTO, strict=True):
        nombre, edificio = clave
        unidad = None
        if otro and otro[0] == clave:
            _, cantidad, unidad = otro
        requisiciones.agregar(
            borrador, [_partida(g, nombre, edificio)], cemento, D(cantidad), unidad=unidad
        )
    return borrador


@pytest.fixture
def borrador(g, cemento, kilo, caja):
    return _borrador(g, cemento)


def _renglones(g, borrador) -> dict:
    """Los renglones del cemento del borrador: r["Muros", 1] … r["Cimentación", 3]."""
    return {
        (nombre, edificio): borrador.renglones.get(partida=_partida(g, nombre, edificio))
        for nombre, edificio in SEIS
    }


@pytest.fixture
def r(g, borrador) -> dict:
    return _renglones(g, borrador)


def _ruta(requisicion) -> str:
    return reverse("compras:requisicion", args=[requisicion.pk])


@pytest.fixture
def pedidas() -> list:
    """Las peticiones de conversión que la pantalla le hace al almacén (las dos rutas)."""
    return []


def _escuchar(pagina, pedidas: list) -> None:
    pagina.on(
        "request",
        lambda pedido: pedidas.append(pedido) if "/unidades/convertir/" in pedido.url else None,
    )


def _abrir(navegador, g, requisicion, cemento, pedidas, **en_la_direccion):
    """«Editar cantidades» del cemento abierta por el residente, con «Todos los lotes» o con lo
    que diga `en_la_direccion` (el lote)."""
    pagina = navegador(g.residente)
    _escuchar(pagina, pedidas)
    extra = "".join(f"&{k}={v}" for k, v in en_la_direccion.items())
    pagina.goto(f"{_ruta(requisicion)}?insumo={cemento.pk}{extra}")
    pagina.get_by_role("link", name="Editar cantidades").click()
    expect(pagina.locator("form[data-edicion]")).to_be_visible()
    pagina.evaluate("window.sinRecargar = true")
    return pagina


@pytest.fixture
def edicion(navegador, g, borrador, cemento, pedidas):
    """«Editar cantidades» del cemento, con «Todos los lotes», abierta por el residente."""
    return _abrir(navegador, g, borrador, cemento, pedidas)


def _selector(pagina):
    return pagina.locator("[data-insumo-elegido] select")


def _campo(pagina, renglon):
    return pagina.locator(f"#renglon-{renglon.pk} input")


def _rotulo(pagina, renglon):
    return pagina.locator(f"#renglon-{renglon.pk} [data-unidad-del-campo]")


def _aviso(pagina):
    """«Convirtiendo las cantidades…», junto al selector del insumo."""
    return pagina.locator("[data-insumo-elegido] [data-convirtiendo]")


def _dicen(pagina, r, cifras, unidad=None, cuales=SEIS) -> None:
    """Los campos de `cuales` dicen `cifras` y, si se da, la unidad `unidad` junto a cada uno."""
    for clave, cifra in zip(cuales, cifras, strict=True):
        expect(_campo(pagina, r[clave])).to_have_value(cifra)
        if unidad is not None:
            expect(_rotulo(pagina, r[clave])).to_have_text(unidad)


def _una_peticion(pedidas, entradas: int) -> None:
    """Se le pidió al almacén una sola conversión, la de varias cantidades, con `entradas`."""
    assert [(p.method, p.url.split("/unidades/")[1]) for p in pedidas] == [
        ("POST", "convertir/varias/")
    ]
    assert len(pedidas[0].post_data_json["entradas"]) == entradas
    pedidas.clear()


def _no_se_recargo(pagina) -> bool:
    return pagina.evaluate("window.sinRecargar === true")


def _guardar(pagina):
    pagina.get_by_role("button", name="Guardar este insumo").click()
    expect(pagina.locator("form[data-edicion]")).to_have_count(0)


def _guardado(pagina, mensaje) -> None:
    _guardar(pagina)
    expect(pagina.locator("[data-mensajes]")).to_have_text(f"Cemento gris: {mensaje}.")


def _en_su_lote(pagina, renglon):
    """La cantidad de `renglon`, con la requisición abierta en su insumo y su lote."""
    pagina.goto(f"{_ruta(renglon.requisicion)}?insumo={renglon.insumo_id}&lote={renglon.lote_id}")
    return pagina.locator(f"#renglon-{renglon.pk} [data-cantidad]")


def _al_lote(pagina, lote) -> None:
    pagina.locator(f'[data-lotes] [data-lote="{lote}"] a').click()
    expect(pagina.locator(f'[data-lotes] [data-lote="{lote}"]')).to_have_attribute(
        "aria-current", "true"
    )


# ───── Una sola petición por cambio de unidad ─────


def test_elegir_kilo_convierte_todos_los_campos_con_una_peticion(
    edicion, cemento, kilo, r, pedidas
):
    _dicen(edicion, r, EN_BULTO, "bulto")

    _selector(edicion).select_option(str(kilo.pk))

    _dicen(edicion, r, EN_KILO, "kilo")
    _una_peticion(pedidas, 6)
    _guardado(edicion, "6 cantidades cambiadas")
    expect(edicion.locator("[data-lote=todos] [data-cantidad]")).to_have_text("1,050 kilo")
    expect(edicion.locator(f'[data-insumo="{cemento.pk}"] [data-total]')).to_have_text("1,050 kilo")
    expect(_en_su_lote(edicion, r["Muros", 1])).to_have_text("100 kilo = 2 bulto")


def test_con_un_lote_elegido_convierte_sus_campos_y_el_servidor_los_demas(
    navegador, g, borrador, cemento, kilo, r, pedidas
):
    pagina = _abrir(navegador, g, borrador, cemento, pedidas, lote=g.muros(2).lote_id)
    edificio_2 = [("Muros", 2), ("Cimentación", 2)]
    _dicen(pagina, r, ["1", "5"], "bulto", cuales=edificio_2)

    _selector(pagina).select_option(str(kilo.pk))

    _dicen(pagina, r, ["50", "250"], "kilo", cuales=edificio_2)
    _una_peticion(pedidas, 2)
    _guardado(pagina, "6 cantidades cambiadas")
    expect(_en_su_lote(pagina, r["Muros", 1])).to_have_text("100 kilo = 2 bulto")
    expect(_en_su_lote(pagina, r["Cimentación", 3])).to_have_text("300 kilo = 6 bulto")


def test_un_campo_vacio_sigue_vacio_con_la_unidad_nueva(edicion, kilo, r, pedidas):
    _campo(edicion, r["Muros", 3]).fill("")

    _selector(edicion).select_option(str(kilo.pk))

    _dicen(edicion, r, ["100", "50", "", "200", "250", "300"], "kilo")
    _una_peticion(pedidas, 6)
    _guardado(edicion, "5 cantidades cambiadas y 1 renglón quitado")
    expect(edicion.locator("[data-lote=todos] [data-cantidad]")).to_have_text("900 kilo")


def test_la_de_cada_renglon_regresa_cada_campo_a_la_suya(navegador, g, cemento, kilo, pedidas):
    borrador = _borrador(g, cemento, otro=(("Muros", 2), "50", kilo))
    r = _renglones(g, borrador)
    pagina = navegador(g.residente)
    _escuchar(pagina, pedidas)
    pagina.goto(f"{_ruta(borrador)}?insumo={cemento.pk}&editar=1")
    selector = _selector(pagina)
    expect(selector).to_have_value("cada")
    _dicen(pagina, r, ["2", "50", "3", "4", "5", "6"])
    expect(_rotulo(pagina, r["Muros", 1])).to_have_text("bulto")
    expect(_rotulo(pagina, r["Muros", 2])).to_have_text("kilo")

    selector.select_option("")

    # Todos en bulto: el de kilo, convertido; los demás ya iban en bulto.
    _dicen(pagina, r, EN_BULTO, "bulto")
    _una_peticion(pedidas, 1)

    selector.select_option("cada")

    _dicen(pagina, r, ["2", "50", "3", "4", "5", "6"])
    expect(_rotulo(pagina, r["Muros", 2])).to_have_text("kilo")
    expect(_rotulo(pagina, r["Muros", 1])).to_have_text("bulto")
    _una_peticion(pedidas, 1)


def _ventana(pagina):
    return pagina.locator("dialog[data-ventana-de-unidad]")


def test_dar_de_alta_desde_la_edicion_la_elige_y_convierte_con_una_peticion(
    edicion, cemento, r, pedidas
):
    edicion.locator("[data-motivo] input").fill("Merma del colado")

    edicion.locator("[data-insumo-elegido] [data-otra-unidad]").click()
    ventana = _ventana(edicion)
    expect(ventana).to_be_visible()
    expect(ventana.locator("[data-ventana-insumo]")).to_have_text(cemento.descripcion)
    ventana.locator("[data-ventana-nombre]").fill("saco")
    ventana.locator("[data-ventana-factor]").fill("0.0672")
    ventana.locator("[data-ventana-agregar]").click()
    expect(ventana).to_be_hidden()

    saco = next(u for u in unidades.de(cemento) if u.nombre == "saco")
    selector = _selector(edicion)
    expect(selector).to_have_value(str(saco.pk))
    expect(selector.locator("option:checked")).to_have_text("1 saco = 0.0672 bulto")
    # 2 bulto son 29.761904… saco, 1 bulto 14.880952…: a los 4 decimales de la cantidad.
    en_saco = ["29.7619", "14.881", "44.6429", "59.5238", "74.4048", "89.2857"]
    _dicen(edicion, r, en_saco, "saco")
    _una_peticion(pedidas, 6)
    expect(edicion.locator("[data-motivo] input")).to_have_value("Merma del colado")

    _guardar(edicion)
    guardados = RenglonDeRequisicion.objects.filter(pk__in=[r[c].pk for c in SEIS])
    assert sorted((x.unidad_de_compra, x.cantidad) for x in guardados) == sorted(
        (saco, D(c)) for c in en_saco
    )


def test_elegir_kilo_y_escribir_otra_cantidad_guarda_lo_escrito(edicion, kilo, r):
    _selector(edicion).select_option(str(kilo.pk))
    expect(_campo(edicion, r["Muros", 1])).to_have_value("100")

    _campo(edicion, r["Muros", 1]).fill("120")
    _guardar(edicion)

    expect(_en_su_lote(edicion, r["Muros", 1])).to_have_text("120 kilo = 2.4 bulto")
    expect(_en_su_lote(edicion, r["Muros", 2])).to_have_text("50 kilo = 1 bulto")


def test_elegir_kilo_y_escribir_la_cifra_que_tenia_guarda_lo_escrito_en_kilo(edicion, kilo, r):
    """Muros E1 tenía 2 bulto: con «kilo» su campo dice 100 y se escribe 2. Son 2 kilo, otra
    cantidad: el resumen la cuenta y el envío la lleva."""
    _selector(edicion).select_option(str(kilo.pk))
    expect(_campo(edicion, r["Muros", 1])).to_have_value("100")

    _campo(edicion, r["Muros", 1]).fill("2")

    expect(edicion.locator("[data-edicion] [data-resumen]")).to_have_text("6 cantidades cambiadas")
    _guardado(edicion, "6 cantidades cambiadas")
    expect(_en_su_lote(edicion, r["Muros", 1])).to_have_text("2 kilo = 0.04 bulto")
    expect(_en_su_lote(edicion, r["Muros", 2])).to_have_text("50 kilo = 1 bulto")


def test_a_una_unidad_de_factor_1_las_mismas_cifras_cuentan_como_cambiadas(
    navegador, g, borrador, cemento, r, pedidas
):
    """«1 saco = 1 bulto»: al elegirlo ningún campo cambia de cifra, pero cada uno va en otra
    unidad, que es otra cantidad (static/js/editar-cantidades.js): el resumen lo cuenta al
    momento, y de vuelta a bulto dice otra vez «Sin cambios»."""
    saco = unidades.definir(g.compras, cemento, "saco", D("1"))
    pagina = _abrir(navegador, g, borrador, cemento, pedidas)
    resumen = pagina.locator("[data-edicion] [data-resumen]")
    expect(resumen).to_have_text("Sin cambios")

    _selector(pagina).select_option(str(saco.pk))

    _dicen(pagina, r, EN_BULTO, "saco")
    expect(resumen).to_have_text("6 cantidades cambiadas")

    _selector(pagina).select_option("")

    _dicen(pagina, r, EN_BULTO, "bulto")
    expect(resumen).to_have_text("Sin cambios")


# ───── Al volver con «Atrás» ─────


@pytest.mark.parametrize("cambia_la_unidad", [True, False], ids=["en-kilo", "sin-cambiarla"])
def test_al_volver_con_atras_el_selector_los_campos_y_los_rotulos_dicen_la_misma_unidad(
    edicion, g, kilo, r, cambia_la_unidad
):
    """Salir sin guardar deja la edición como la pintó el servidor: lo que se escribe junto a
    «bulto» se guarda en bulto."""
    if cambia_la_unidad:
        _selector(edicion).select_option(str(kilo.pk))
        _dicen(edicion, r, EN_KILO, "kilo")

    edicion.goto(reverse("compras:requisiciones", args=[g.obra.pk]))
    edicion.go_back()

    expect(edicion.locator("form[data-edicion]")).to_be_visible()
    expect(_selector(edicion)).to_have_value("")
    _dicen(edicion, r, EN_BULTO, "bulto")
    expect(edicion.locator("[data-edicion] [data-resumen]")).to_have_text("Sin cambios")
    _campo(edicion, r["Muros", 1]).fill("3")
    _guardado(edicion, "1 cantidad cambiada")
    assert [_guardado_en_bulto(r[clave]) for clave in SEIS] == [
        (None, D(cifra)) for cifra in ("3", "1", "3", "4", "5", "6")
    ]


# ───── Mientras convierte, no se guarda ─────


def _detener_las_conversiones(pagina) -> list:
    """Las conversiones que se le piden al almacén se detienen hasta que la prueba las suelte
    (`_soltar`) o las haga fallar."""
    detenidas = []

    def detener(ruta):
        detenidas.append(ruta)

    pagina.route("**/unidades/convertir/varias/", detener)
    return detenidas


def _esperar(pagina, detenidas, cuantas) -> None:
    for _ in range(100):
        if len(detenidas) >= cuantas:
            return
        pagina.wait_for_timeout(50)
    raise AssertionError(f"Se esperaban {cuantas} conversiones; llegaron {len(detenidas)}.")


def _soltar(pagina, una) -> None:
    """Suelta una conversión detenida y espera a que llegue su respuesta."""
    with pagina.expect_response(lambda respuesta: "/unidades/convertir/varias/" in respuesta.url):
        una.continue_()


def _guardado_en_bulto(renglon) -> tuple:
    guardado = RenglonDeRequisicion.objects.get(pk=renglon.pk)
    return (guardado.unidad_de_compra, guardado.cantidad)


def test_mientras_convierte_guardar_no_guarda_y_al_llegar_guarda_lo_convertido(edicion, kilo, r):
    cimentacion_1 = r["Cimentación", 1]
    _campo(edicion, cimentacion_1).fill("10")
    detenidas = _detener_las_conversiones(edicion)
    _selector(edicion).select_option(str(kilo.pk))
    _esperar(edicion, detenidas, 1)

    edicion.get_by_role("button", name="Guardar este insumo").click()

    expect(_aviso(edicion)).to_be_visible()
    expect(_aviso(edicion)).to_have_text("Convirtiendo las cantidades…")
    _soltar(edicion, detenidas[0])
    expect(_aviso(edicion)).to_be_hidden()
    expect(_campo(edicion, cimentacion_1)).to_have_value("500")
    assert _no_se_recargo(edicion)
    assert _guardado_en_bulto(cimentacion_1) == (None, D("4"))  # no se guardó nada

    _guardado(edicion, "6 cantidades cambiadas")
    expect(_en_su_lote(edicion, cimentacion_1)).to_have_text("500 kilo = 10 bulto")


def test_mientras_convierte_enter_en_un_campo_no_envia(edicion, kilo, r):
    cimentacion_1 = r["Cimentación", 1]
    _campo(edicion, cimentacion_1).fill("10")
    detenidas = _detener_las_conversiones(edicion)
    _selector(edicion).select_option(str(kilo.pk))
    _esperar(edicion, detenidas, 1)

    _campo(edicion, cimentacion_1).press("Enter")

    expect(_aviso(edicion)).to_have_text("Convirtiendo las cantidades…")
    _soltar(edicion, detenidas[0])
    expect(_campo(edicion, cimentacion_1)).to_have_value("500")
    assert _no_se_recargo(edicion)
    assert _guardado_en_bulto(cimentacion_1) == (None, D("4"))

    # Control: ya convertido, Enter sí envía.
    _campo(edicion, cimentacion_1).press("Enter")
    expect(edicion.locator("form[data-edicion]")).to_have_count(0)
    expect(edicion.locator("[data-mensajes]")).to_have_text("Cemento gris: 6 cantidades cambiadas.")
    expect(_en_su_lote(edicion, cimentacion_1)).to_have_text("500 kilo = 10 bulto")


def test_mientras_convierte_a_caja_no_guarda_10_caja(edicion, caja, r):
    cimentacion_1 = r["Cimentación", 1]
    _campo(edicion, cimentacion_1).fill("10")
    detenidas = _detener_las_conversiones(edicion)
    _selector(edicion).select_option(str(caja.pk))
    _esperar(edicion, detenidas, 1)

    edicion.get_by_role("button", name="Guardar este insumo").click()

    _soltar(edicion, detenidas[0])
    expect(_campo(edicion, cimentacion_1)).to_have_value("1.4286")
    assert _no_se_recargo(edicion)
    assert _guardado_en_bulto(cimentacion_1) == (None, D("4"))

    _guardar(edicion)
    assert _guardado_en_bulto(cimentacion_1) == (caja, D("1.4286"))  # no 10 caja (70 bulto)


def test_un_envio_detenido_no_apaga_los_campos_sin_cambio(edicion, kilo, r):
    detenidas = _detener_las_conversiones(edicion)
    _selector(edicion).select_option(str(kilo.pk))
    _esperar(edicion, detenidas, 1)
    edicion.get_by_role("button", name="Guardar este insumo").click()

    muros_2 = _campo(edicion, r["Muros", 2])
    expect(muros_2).to_be_editable()
    muros_2.fill("75")

    _soltar(edicion, detenidas[0])
    expect(_campo(edicion, r["Muros", 1])).to_have_value("100")
    expect(muros_2).to_have_value("75")
    expect(_rotulo(edicion, r["Muros", 2])).to_have_text("kilo")
    _guardado(edicion, "6 cantidades cambiadas")
    expect(_en_su_lote(edicion, r["Muros", 2])).to_have_text("75 kilo = 1.5 bulto")


def test_ya_convertido_guarda_al_primer_clic_sin_aviso(edicion, kilo, r):
    _selector(edicion).select_option(str(kilo.pk))
    _dicen(edicion, r, EN_KILO, "kilo")
    expect(_aviso(edicion)).to_be_hidden()

    _guardado(edicion, "6 cantidades cambiadas")
    expect(_en_su_lote(edicion, r["Cimentación", 1])).to_have_text("200 kilo = 4 bulto")


# ───── La que falla o llega tarde ─────


def test_si_la_conversion_falla_el_selector_regresa_y_ningun_campo_cambia(edicion, kilo, r):
    cimentacion_1 = r["Cimentación", 1]
    _campo(edicion, cimentacion_1).fill("10")
    detenidas = _detener_las_conversiones(edicion)
    _selector(edicion).select_option(str(kilo.pk))
    _esperar(edicion, detenidas, 1)
    expect(_aviso(edicion)).to_be_visible()

    detenidas[0].fulfill(status=500, body="")

    expect(_aviso(edicion)).to_be_hidden()
    expect(_selector(edicion)).to_have_value("")
    _dicen(edicion, r, ["2", "1", "3", "10", "5", "6"], "bulto")
    _guardado(edicion, "1 cantidad cambiada")
    expect(_en_su_lote(edicion, cimentacion_1)).to_have_text("10 bulto")


def test_regresar_a_la_de_los_campos_no_espera_y_guarda_de_inmediato(edicion, kilo, r):
    cimentacion_1 = r["Cimentación", 1]
    _campo(edicion, cimentacion_1).fill("10")
    detenidas = _detener_las_conversiones(edicion)
    _selector(edicion).select_option(str(kilo.pk))
    _esperar(edicion, detenidas, 1)
    expect(_aviso(edicion)).to_be_visible()

    _selector(edicion).select_option("")

    # La de kilo sigue detenida: bulto no pide nada y se guarda al primer clic.
    expect(_aviso(edicion)).to_be_hidden()
    _guardado(edicion, "1 cantidad cambiada")
    expect(_en_su_lote(edicion, cimentacion_1)).to_have_text("10 bulto")


def test_una_conversion_vieja_no_pisa_la_unidad_elegida_despues(edicion, kilo, r):
    detenidas = _detener_las_conversiones(edicion)
    _selector(edicion).select_option(str(kilo.pk))
    _esperar(edicion, detenidas, 1)

    # Antes de que llegue, se regresa a bulto, la suya: no hay qué convertir.
    _selector(edicion).select_option("")
    _soltar(edicion, detenidas[0])
    edicion.evaluate("() => new Promise((listo) => setTimeout(listo, 200))")

    # La respuesta de kilo llegó y no cambió nada.
    expect(_selector(edicion)).to_have_value("")
    _dicen(edicion, r, EN_BULTO, "bulto")
    expect(_aviso(edicion)).to_be_hidden()


def test_la_ultima_unidad_elegida_manda_y_su_espera_sigue_hasta_que_llega(edicion, kilo, caja, r):
    detenidas = _detener_las_conversiones(edicion)
    _selector(edicion).select_option(str(kilo.pk))
    _esperar(edicion, detenidas, 1)
    _selector(edicion).select_option(str(caja.pk))
    _esperar(edicion, detenidas, 2)

    _soltar(edicion, detenidas[0])
    edicion.evaluate("() => new Promise((listo) => setTimeout(listo, 200))")

    # Llegó la de kilo: ningún campo cambia y sigue la espera, la de caja.
    _dicen(edicion, r, EN_BULTO, "bulto")
    expect(_aviso(edicion)).to_be_visible()

    _soltar(edicion, detenidas[1])

    expect(_aviso(edicion)).to_be_hidden()
    en_caja = ["0.2857", "0.1429", "0.4286", "0.5714", "0.7143", "0.8571"]
    _dicen(edicion, r, en_caja, "caja")
    _guardado(edicion, "6 cantidades cambiadas")


def test_lo_tecleado_mientras_llega_la_conversion_no_se_pisa(edicion, kilo, r):
    detenidas = _detener_las_conversiones(edicion)
    _selector(edicion).select_option(str(kilo.pk))
    _esperar(edicion, detenidas, 1)

    # Antes de que llegue la respuesta, se escribe 120 en Muros E1: ya va en kilo.
    _campo(edicion, r["Muros", 1]).fill("120")
    _soltar(edicion, detenidas[0])

    expect(_campo(edicion, r["Muros", 2])).to_have_value("50")
    expect(_campo(edicion, r["Muros", 1])).to_have_value("120")
    expect(_rotulo(edicion, r["Muros", 1])).to_have_text("kilo")
    _guardado(edicion, "6 cantidades cambiadas")
    expect(_en_su_lote(edicion, r["Muros", 1])).to_have_text("120 kilo = 2.4 bulto")


def test_cambiar_de_lote_a_media_conversion_convierte_el_formulario_nuevo(edicion, g, kilo, r):
    detenidas = _detener_las_conversiones(edicion)
    _selector(edicion).select_option(str(kilo.pk))
    _esperar(edicion, detenidas, 1)

    _al_lote(edicion, g.muros(2).lote_id)

    # El formulario del Edificio 2 pide la suya.
    _esperar(edicion, detenidas, 2)
    expect(_aviso(edicion)).to_be_visible()
    _soltar(edicion, detenidas[1])

    # Llegó la del formulario nuevo: no espera a la del anterior, que sigue detenida.
    edificio_2 = [("Muros", 2), ("Cimentación", 2)]
    _dicen(edicion, r, ["50", "250"], "kilo", cuales=edificio_2)
    expect(_aviso(edicion)).to_be_hidden()
    _guardado(edicion, "6 cantidades cambiadas")
    expect(_en_su_lote(edicion, r["Muros", 1])).to_have_text("100 kilo = 2 bulto")


# ───── Lo que cabía en el saldo sigue cabiendo ─────


def test_lo_que_pide_todo_el_saldo_no_rebasa_al_cambiar_de_unidad(
    navegador, g, cemento, caja, pedidas
):
    """A «Muros» de los Edificios 1 y 2 le quedan 3 bulto (0.428571… caja) y el borrador los pide.
    El renglón del Edificio 1 se escribe en su lote y viaja escondido al del 2, donde se elige la
    caja: los dos se convierten a lo que cabe."""
    otro = otro_residente(g)
    suya = requisiciones.crear(otro, g.obra)
    requisiciones.agregar(suya, [g.muros(1), g.muros(2)], cemento, D("2"))
    requisiciones.enviar(otro, suya)
    borrador = requisiciones.crear(g.residente, g.obra)
    (del_1,) = requisiciones.agregar(borrador, [g.muros(1)], cemento, D("2"))
    (del_2,) = requisiciones.agregar(borrador, [g.muros(2)], cemento, D("3"))
    pagina = _abrir(navegador, g, borrador, cemento, pedidas, lote=del_1.lote_id)
    _campo(pagina, del_1).fill("3")
    _al_lote(pagina, del_2.lote_id)

    _selector(pagina).select_option(str(caja.pk))

    expect(_campo(pagina, del_2)).to_have_value("0.4285")
    expect(pagina.locator(f'input[name="cantidad-{del_1.pk}"]')).to_have_value("0.4285")
    # Escribir a mano 0.4286 (3.0002 bulto) sí pide motivo.
    _campo(pagina, del_2).fill("0.4286")
    pagina.get_by_role("button", name="Guardar este insumo").click()
    expect(pagina.locator("[data-motivo]")).to_contain_text("escribe el motivo")
    _campo(pagina, del_2).fill("0.4285")
    _guardado(pagina, "2 cantidades cambiadas")
    expect(_en_su_lote(pagina, del_1)).to_have_text("0.4285 caja = 2.9995 bulto")

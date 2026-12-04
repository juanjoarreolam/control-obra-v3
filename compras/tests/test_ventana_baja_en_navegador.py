"""La ventana baja de escritorio, en Chromium (fixture `navegador`): 64rem o más de ancho, menos
de 700 px de alto y puntero que no es grueso (`DESIGN.md`, «Layout»). En ella una tabla larga se
recorre con la página en lugar de desplazarse en su caja, y la barra de envío y el botón fijo
quedan al final de su formulario, sin flotar. En las ventanas de 700 px o más, por debajo de
64rem y con el dedo, todo sigue como antes.

Las ventanas de escritorio abren con las barras de desplazamiento a la vista, como en Windows, y
con ratón, salvo donde la prueba dice otra cosa. Los datos, los de
`test_foco_bajo_las_barras_en_navegador.py`: Arboleda con 18 renglones por pedir a Cemex. El
pedido nuevo (18 de cemento, que se ven juntos en su detalle) los captura con su barra de envío
(«Crear pedido»); recibir un pedido de 18 renglones ya emitido, con su botón fijo («Registrar
recepción»)."""

import pytest
from django.urls import reverse

from compras.tests import test_foco_bajo_las_barras_en_navegador as foco
from tests.navegador import (
    ALTO_DEL_PISO,
    BAJO_EL_ESCRITORIO,
    CELULAR,
    ESCRITORIO_CHICO,
    LAPTOP,
    UMBRAL_DE_LA_VENTANA_BAJA,
    abrir,
    cabecera_a_la_vista,
    en_la_ventana,
    girar_la_rueda,
    se_desplaza_por_dentro,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Los datos de #616, con sus mismos fixtures: pytest los toma de los nombres del módulo.
cotizado, pedido_nuevo, recibir = foco.cotizado, foco.pedido_nuevo, foco.recibir
cemento_en_18_renglones = foco.cemento_en_18_renglones
RENGLONES = foco.RENGLONES

BAJAS = [ALTO_DEL_PISO, UMBRAL_DE_LA_VENTANA_BAJA - 1]  # 600 y 699
ALTAS = [UMBRAL_DE_LA_VENTANA_BAJA, 800]

# ¿Lleva la sombra de flota (`--sombra-flota`, la de 12px 32px -8px)?
_FLOTA = "e => getComputedStyle(e).boxShadow.includes('12px 32px -8px')"


def _abrir(navegador, quien_y_ruta, alto, **como):
    """La ventana de escritorio de 1280 × `alto`, con las barras de desplazamiento a la vista."""
    return abrir(navegador, *quien_y_ruta, LAPTOP, alto, barras=True, **como)


def _alto(localizador) -> float:
    return localizador.bounding_box()["height"]


# ───── La tabla se recorre con la página ─────


@pytest.mark.parametrize("alto", BAJAS)
def test_en_la_ventana_baja_la_tabla_del_pedido_nuevo_se_recorre_con_la_pagina(
    navegador, pedido_nuevo, alto
):
    pagina = _abrir(navegador, pedido_nuevo, alto)
    tabla = pagina.locator(".tabla--captura")
    assert tabla.locator("input[type=number]").count() == RENGLONES

    assert not se_desplaza_por_dentro(tabla)
    # Mide lo que sus 18 renglones (y su orilla de 1 px), más que el 80 % de la ventana.
    assert _alto(tabla) == pytest.approx(_alto(tabla.locator("table")) + 2, abs=0.5)
    assert _alto(tabla) > 0.8 * alto

    movido = girar_la_rueda(pagina, tabla)
    assert movido.pagina > 0
    assert movido.caja == 0


@pytest.mark.parametrize("alto", ALTAS)
def test_desde_700_px_de_alto_la_tabla_del_pedido_nuevo_se_desplaza_en_su_caja(
    navegador, pedido_nuevo, alto
):
    """Nace verde: vigila que la regla no alcance a las ventanas de 700 px o más (con un umbral
    de `height <= 43.75rem`, o en px de más)."""
    pagina = _abrir(navegador, pedido_nuevo, alto)
    tabla = pagina.locator(".tabla--captura")

    assert se_desplaza_por_dentro(tabla)
    assert _alto(tabla) == pytest.approx(0.8 * alto, abs=0.5)  # 560 y 640

    # Por insumo (spec #667) la tabla abre bajo el encabezado de su insumo, a 639 px, debajo de la
    # barra de envío que flota: se sube a la vista para girar la rueda sobre ella.
    tabla.evaluate("t => t.scrollIntoView({block: 'start'})")
    movido = girar_la_rueda(pagina, tabla)
    assert movido.caja > 0
    assert movido.pagina == 0
    assert cabecera_a_la_vista(tabla)


@pytest.mark.parametrize(("alto", "por_dentro"), [(ALTO_DEL_PISO, False), (800, True)])
def test_al_recibir_la_tabla_se_desplaza_en_su_caja_solo_desde_700_px_de_alto(
    navegador, recibir, alto, por_dentro
):
    pagina = _abrir(navegador, recibir, alto)
    tabla = pagina.locator("[data-insumos-por-recibir]")
    # Un renglón por insumo del pedido: los 18 renglones son de cemento, arena y revolvedora.
    assert tabla.locator("tbody tr").count() == foco.INSUMOS
    # Con una casilla por insumo (#674) los 3 caben; con sus detalles abiertos, por lote y
    # concepto, la tabla rebasa el 80 % de la ventana.
    pagina.locator("[data-detalle-del-insumo] summary").evaluate_all(
        "s => s.forEach(e => e.click())"
    )
    assert tabla.locator("[data-renglon-del-insumo]:visible").count() == foco.RENGLONES

    assert se_desplaza_por_dentro(tabla) is por_dentro


# ───── La barra de envío y el botón fijo no flotan ─────


@pytest.mark.parametrize("alto", BAJAS)
def test_en_la_ventana_baja_la_barra_de_envio_va_al_final_del_formulario(
    navegador, pedido_nuevo, alto
):
    pagina = _abrir(navegador, pedido_nuevo, alto)
    envio = pagina.locator(".envio")
    ultimo = pagina.locator(".tabla--captura tbody tr").last

    assert not en_la_ventana(envio).asoma
    assert en_la_ventana(envio).arriba >= en_la_ventana(ultimo).abajo

    pagina.evaluate("() => scrollTo(0, document.documentElement.scrollHeight)")
    assert en_la_ventana(envio).entero
    assert envio.get_by_role("button", name="Crear pedido").is_visible()


@pytest.mark.parametrize(("alto", "abajo"), [(UMBRAL_DE_LA_VENTANA_BAJA, 684), (800, 784)])
def test_desde_700_px_de_alto_la_barra_de_envio_flota_a_16_px_del_fondo(
    navegador, pedido_nuevo, alto, abajo
):
    """Nace verde: vigila que la regla no alcance a las ventanas de 700 px o más."""
    envio = _abrir(navegador, pedido_nuevo, alto).locator(".envio")

    assert en_la_ventana(envio).abajo == pytest.approx(abajo)


@pytest.mark.parametrize(("alto", "flota"), [(ALTO_DEL_PISO, False), (800, True)])
def test_al_recibir_el_boton_fijo_flota_solo_desde_700_px_de_alto(navegador, recibir, alto, flota):
    boton = _abrir(navegador, recibir, alto).get_by_role("button", name="Registrar recepción")

    donde = en_la_ventana(boton)
    assert donde.asoma is flota
    if flota:
        assert donde.abajo == pytest.approx(784)


@pytest.mark.parametrize(("alto", "flota"), [(ALTO_DEL_PISO, False), (800, True)])
def test_la_barra_de_envio_lleva_la_sombra_de_flota_solo_cuando_flota(
    navegador, pedido_nuevo, alto, flota
):
    """Con total (el pedido nuevo), la sombra es de la caja de la barra; su botón no la lleva."""
    envio = _abrir(navegador, pedido_nuevo, alto).locator(".envio")
    boton = envio.get_by_role("button", name="Crear pedido")

    assert envio.evaluate(_FLOTA) is flota
    assert not boton.evaluate(_FLOTA)


@pytest.mark.parametrize(("alto", "flota"), [(ALTO_DEL_PISO, False), (800, True)])
def test_sin_total_el_boton_de_la_barra_lleva_la_sombra_de_flota_solo_cuando_flota(
    navegador, cotizado, alto, flota
):
    """Capturar cotización: su barra de envío va sin total, como la de la solicitud de cotización
    y la de «Corregir»; la caja desaparece y la sombra de flota es de su botón, «Guardar
    cotización». En la ventana baja el botón lleva la de un botón."""
    g, _, _ = cotizado
    ruta = reverse("compras:nueva_cotizacion", args=[g.obra.pk])
    envio = _abrir(navegador, (g.compras, ruta), alto).locator(".envio")
    boton = envio.get_by_role("button", name="Guardar cotización")

    assert boton.evaluate(_FLOTA) is flota
    assert not envio.evaluate(_FLOTA)


@pytest.mark.parametrize(("alto", "flota"), [(ALTO_DEL_PISO, False), (800, True)])
def test_el_boton_fijo_lleva_la_sombra_de_flota_solo_cuando_flota(navegador, recibir, alto, flota):
    boton = _abrir(navegador, recibir, alto).get_by_role("button", name="Registrar recepción")

    assert boton.evaluate(_FLOTA) is flota


def _de_lado(localizador) -> tuple[float, float]:
    caja = localizador.bounding_box()
    return caja["x"], caja["width"]


@pytest.mark.parametrize(
    ("datos", "barras"),
    [("pedido_nuevo", [".envio", ".envio button"]), ("recibir", [".boton--fijo"])],
    ids=["barra de envio", "boton fijo"],
)
def test_en_la_ventana_baja_la_barra_y_el_boton_fijo_quedan_alineados_como_siempre(
    navegador, request, datos, barras
):
    """La barra que deja de flotar queda donde estaba de lado: la de envío con total, a todo el
    ancho y su botón a la derecha; el botón fijo, a la derecha y de su ancho."""
    quien_y_ruta = request.getfixturevalue(datos)
    pegada = _abrir(navegador, quien_y_ruta, 800)
    como_siempre = [_de_lado(pegada.locator(b)) for b in barras]
    baja = _abrir(navegador, quien_y_ruta, ALTO_DEL_PISO)
    # Control: en la ventana baja no está pegada; se ve al final de la página.
    assert not en_la_ventana(baja.locator(barras[0])).asoma
    baja.evaluate("() => scrollTo(0, document.documentElement.scrollHeight)")
    assert en_la_ventana(baja.locator(barras[0])).entero

    for barra, (x, ancho) in zip(barras, como_siempre, strict=True):
        assert _de_lado(baja.locator(barra)) == (pytest.approx(x), pytest.approx(ancho)), barra


def test_al_imprimir_la_ventana_baja_no_alcanza_a_la_barra_de_envio(navegador, pedido_nuevo):
    """La impresión queda fuera de la regla (`screen` en su condición): con la página impresa
    emulada en la misma ventana de 1280 × 600, la barra sigue pegada a 16 px del fondo, como fuera
    de la ventana baja. En papel una barra no se pega; lo que se vigila es que la regla no cambie
    nada de la impresión. Control: en pantalla, la misma ventana sí es baja."""
    pagina = _abrir(navegador, pedido_nuevo, ALTO_DEL_PISO)
    envio = pagina.locator(".envio")
    assert not en_la_ventana(envio).asoma

    pagina.emulate_media(media="print")
    assert en_la_ventana(envio).abajo == pytest.approx(ALTO_DEL_PISO - 16)
    assert envio.evaluate(_FLOTA)


# El campo con el foco: si es una cantidad, si su centro se ve (dentro de la ventana y sin nada
# encima) y si queda debajo de la cabecera del panel, que se pega arriba.
_FOCO = """() => {
  const campo = document.activeElement;
  const suya = campo.getBoundingClientRect();
  const cabecera = document.querySelector('.cabecera').getBoundingClientRect();
  return {
    campo: campo.id,
    cantidad: campo.matches('input[type=number]'),
    se_ve: campo.contains(document.elementFromPoint(
      suya.left + suya.width / 2, suya.top + suya.height / 2)),
    bajo_la_cabecera: suya.top >= cabecera.bottom - 0.5,
  };
}"""
_TOPE = 200


def _cantidades_al_pasar(pagina, tecla: str, hasta: str) -> list[dict]:
    """Pulsa `tecla` hasta que el foco llega a `hasta` y devuelve cada cantidad que lo tomó."""
    paradas = []
    for _ in range(_TOPE):
        pagina.keyboard.press(tecla)
        parada = pagina.evaluate(_FOCO)
        if parada["cantidad"]:
            paradas.append(parada)
        if pagina.evaluate("hasta => document.activeElement.matches(hasta)", hasta):
            return paradas
    raise AssertionError(f"El foco no llegó a {hasta} en {_TOPE} pulsaciones de {tecla}.")


def test_en_la_ventana_baja_cada_cantidad_con_el_foco_se_ve_bajo_la_cabecera(
    navegador, pedido_nuevo
):
    """El cruce con el margen de foco de #616, que en la ventana baja no cambia."""
    pagina = _abrir(navegador, pedido_nuevo, ALTO_DEL_PISO)
    primero, ultimo = "select[name=empresa]", ".envio button[type=submit]"

    def ida_y_vuelta():
        pagina.evaluate("() => scrollTo(0, 0)")
        pagina.locator(primero).focus()
        baja = _cantidades_al_pasar(pagina, "Tab", ultimo)
        return baja, _cantidades_al_pasar(pagina, "Shift+Tab", primero)

    for paradas in ida_y_vuelta():
        # Cada lote, desde #670 el total del insumo y, desde #683, el ajuste de IVA de la barra.
        assert len({p["campo"] for p in paradas}) == RENGLONES + 2
        assert [p for p in paradas if not (p["se_ve"] and p["bajo_la_cabecera"])] == []

    # Control: sin el margen de arriba, al subir con Mayús+Tab sí quedan cantidades bajo la
    # cabecera. Se quita por el CSSOM, que la política de contenido deja; la hoja no se toca.
    pagina.evaluate(
        "() => document.documentElement.style.setProperty('scroll-padding-top', '0px', 'important')"
    )
    _, sube = ida_y_vuelta()
    assert [p for p in sube if not p["bajo_la_cabecera"]]


# ───── Fuera de la ventana baja de escritorio, nada cambia ─────


@pytest.mark.parametrize(
    ("ancho", "alto", "abajo"),
    [
        # Sobre la navegación inferior: sus 60 px y 12 de aire.
        (CELULAR, 844, 772),
        # El celular acostado: menos de 700 de alto, pero también menos de 64rem de ancho.
        (844, 390, 318),
        (BAJO_EL_ESCRITORIO, ALTO_DEL_PISO, 528),
    ],
)
def test_por_debajo_de_64rem_la_barra_de_envio_sigue_sobre_la_navegacion_inferior(
    navegador, pedido_nuevo, ancho, alto, abajo
):
    """Nace verde: vigila que la regla no pierda la condición del ancho."""
    pagina = abrir(navegador, *pedido_nuevo, ancho, alto, barras=ancho > CELULAR)
    # Una barra pegada no sube más allá del principio de su formulario: en el celular acostado
    # empieza a 268 px, así que al abrir la barra se queda ahí (abajo, a 334). Bajando 100 px
    # queda libre y se ve dónde la pega la regla.
    pagina.evaluate("() => scrollTo(0, 100)")

    assert en_la_ventana(pagina.locator(".envio")).abajo == pytest.approx(abajo)


def test_desde_64rem_de_ancho_a_600_de_alto_ya_es_ventana_baja(navegador, pedido_nuevo):
    pagina = abrir(navegador, *pedido_nuevo, ESCRITORIO_CHICO, ALTO_DEL_PISO, barras=True)
    envio, tabla = pagina.locator(".envio"), pagina.locator(".tabla--captura")
    assert tabla.locator("input[type=number]").count() == RENGLONES

    assert not en_la_ventana(envio).asoma
    assert not se_desplaza_por_dentro(tabla)
    # Controles: la tabla es más alta que el tope que no lleva, y la barra existe y se ve
    # entera, con su botón, al final de la página.
    assert _alto(tabla) > 0.8 * ALTO_DEL_PISO
    pagina.evaluate("() => scrollTo(0, document.documentElement.scrollHeight)")
    assert en_la_ventana(envio).entero
    assert envio.get_by_role("button", name="Crear pedido").is_visible()


@pytest.mark.parametrize("dedo", [True, False])
def test_con_el_dedo_la_ventana_de_1280_por_600_sigue_como_antes(navegador, pedido_nuevo, dedo):
    """Con el dedo nace verde: vigila que la regla no pierda la condición del puntero (una tablet
    acostada). Con ratón, el control: la misma ventana sí es baja."""
    pagina = _abrir(navegador, pedido_nuevo, ALTO_DEL_PISO, dedo=dedo)
    cantidad = pagina.locator("input[type=number]").first
    tabla = pagina.locator(".tabla--captura")
    envio = en_la_ventana(pagina.locator(".envio"))

    if dedo:
        # Primero, que el dedo se emuló: el campo crece a lo que se toca.
        assert _alto(cantidad) == pytest.approx(44)
        assert se_desplaza_por_dentro(tabla)
        assert _alto(tabla) == pytest.approx(480, abs=0.5)
        assert envio.abajo == pytest.approx(584)
    else:
        assert _alto(cantidad) == pytest.approx(36)
        assert not se_desplaza_por_dentro(tabla)
        assert not envio.asoma

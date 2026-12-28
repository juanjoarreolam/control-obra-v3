"""«Editar cantidades» con JavaScript, en Chromium (fixture `navegador`, #634): el resumen en vivo
junto a «Guardar este insumo» («Sin cambios», «1 cantidad cambiada · 1 renglón quitado»…),
«Editar cantidades» y «Cancelar» sin recargar, cambiar de lote mientras se edita sin perder lo
escrito (tampoco lo que se escribe mientras carga) y quedarse en el último lote que se pidió, y un
envío que lleva solo los campos que cambiaron (static/js/editar-cantidades.js).

El borrador del residente en Arboleda (el de `test_editar_cantidades.py`): cemento gris (MAT-CEM)
2 bulto en «Muros» del Edificio 1, 1 bulto en «Muros» del Edificio 2 y 3 bulto en «Cimentación»
del Edificio 1; arena (MAT-ARE) 0.1 m3 en «Muros» del Edificio 1."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import unidades
from compras import requisiciones
from compras.tests.utiles import arboleda, renglon_repetido
from presupuesto.models import Renglon
from tests.navegador import (
    ALTO_DEL_PISO,
    CELULAR,
    LAPTOP,
    abrir,
    ancho_de_la_pagina,
    dentro_de,
    en_la_ventana,
    en_un_renglon,
    se_desborda,
    se_lee_entero,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def borrador(g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("2"))
    requisiciones.agregar(borrador, [g.muros(2)], cemento, D("1"))
    requisiciones.agregar(borrador, [g.cimentacion(1)], cemento, D("3"))
    requisiciones.agregar(borrador, [g.muros(1)], arena, D("0.1"))
    return borrador


def _ruta(requisicion, **en_la_direccion) -> str:
    ruta = reverse("compras:requisicion", args=[requisicion.pk])
    if en_la_direccion:
        ruta += "?" + "&".join(f"{k}={v}" for k, v in en_la_direccion.items())
    return ruta


def _renglon(g, borrador, partida):
    return borrador.renglones.get(insumo=g.insumo("MAT-CEM"), partida=partida)


def _campo(pagina, renglon):
    return pagina.locator(f"#renglon-{renglon.pk} input")


def _marcar_la_pagina(pagina) -> None:
    """Una marca en `window` que una recarga borra: si sigue, la página no se recargó."""
    pagina.evaluate("window.sinRecargar = true")


def _no_se_recargo(pagina) -> bool:
    return pagina.evaluate("window.sinRecargar === true")


def _abrir_el_cemento(navegador, g, borrador, ancho=LAPTOP, **en_la_direccion):
    ruta = _ruta(borrador, insumo=g.insumo("MAT-CEM").pk, **en_la_direccion)
    return abrir(navegador, g.residente, ruta, ancho)


def _editar(pagina) -> None:
    pagina.locator("[data-editar-insumo]").click()
    expect(pagina.locator("[data-edicion]")).to_be_visible()


# ───── El resumen en vivo ─────


def test_el_resumen_cuenta_en_vivo_lo_que_cambia(navegador, g, borrador):
    muros_1 = _renglon(g, borrador, g.muros(1))
    muros_2 = _renglon(g, borrador, g.muros(2))
    pagina = _abrir_el_cemento(navegador, g, borrador)
    _editar(pagina)
    resumen = pagina.locator("[data-edicion] [data-resumen]")

    expect(resumen).to_have_text("Sin cambios")

    _campo(pagina, muros_1).fill("1.5")
    expect(resumen).to_have_text("1 cantidad cambiada")

    _campo(pagina, muros_2).fill("")
    expect(resumen).to_have_text("1 cantidad cambiada · 1 renglón quitado")

    _campo(pagina, muros_1).fill("2")
    expect(resumen).to_have_text("1 renglón quitado")


def test_dos_cantidades_cambiadas_y_dos_renglones_quitados(navegador, g, borrador):
    muros_1 = _renglon(g, borrador, g.muros(1))
    muros_2 = _renglon(g, borrador, g.muros(2))
    cimentacion_1 = _renglon(g, borrador, g.cimentacion(1))
    pagina = _abrir_el_cemento(navegador, g, borrador)
    _editar(pagina)
    resumen = pagina.locator("[data-edicion] [data-resumen]")

    _campo(pagina, muros_1).fill("1.5")
    _campo(pagina, cimentacion_1).fill("4")
    expect(resumen).to_have_text("2 cantidades cambiadas")

    _campo(pagina, muros_1).fill("")
    _campo(pagina, cimentacion_1).fill("0")
    expect(resumen).to_have_text("2 renglones quitados")
    # El del Edificio 2 no se tocó.
    expect(_campo(pagina, muros_2)).to_have_value("1")


def test_escribir_2_0_donde_decia_2_no_es_un_cambio(navegador, g, borrador):
    muros_1 = _renglon(g, borrador, g.muros(1))
    pagina = _abrir_el_cemento(navegador, g, borrador)
    _editar(pagina)
    resumen = pagina.locator("[data-edicion] [data-resumen]")
    # Control: otra cantidad sí lo es.
    _campo(pagina, muros_1).fill("2.5")
    expect(resumen).to_have_text("1 cantidad cambiada")

    _campo(pagina, muros_1).fill("2.0")

    expect(resumen).to_have_text("Sin cambios")


def test_el_campo_que_cambio_se_distingue_de_los_demas(navegador, g, borrador):
    muros_1 = _renglon(g, borrador, g.muros(1))
    muros_2 = _renglon(g, borrador, g.muros(2))
    cimentacion_1 = _renglon(g, borrador, g.cimentacion(1))
    pagina = _abrir_el_cemento(navegador, g, borrador)
    _editar(pagina)

    _campo(pagina, muros_1).fill("1.5")
    _campo(pagina, muros_2).fill("")

    cambiado = re.compile(r"\bpor-insumo__cambiado\b")
    expect(_campo(pagina, muros_1)).to_have_class(cambiado)
    expect(_campo(pagina, muros_2)).to_have_class(cambiado)
    expect(_campo(pagina, cimentacion_1)).not_to_have_class(cambiado)
    # Y se ve distinto: otro fondo.
    assert _fondo(_campo(pagina, muros_1)) != _fondo(_campo(pagina, cimentacion_1))

    _campo(pagina, muros_1).fill("2")
    expect(_campo(pagina, muros_1)).not_to_have_class(cambiado)


def _fondo(localizador) -> str:
    return localizador.evaluate("campo => getComputedStyle(campo).backgroundColor")


# ───── «Editar cantidades» y «Cancelar», sin recargar ─────


def test_cancelar_deja_todo_como_estaba_sin_guardar(navegador, g, borrador):
    muros_1 = _renglon(g, borrador, g.muros(1))
    pagina = _abrir_el_cemento(navegador, g, borrador, lote=g.muros(1).lote_id)
    _marcar_la_pagina(pagina)
    renglon = pagina.locator(f"[data-partidas] #renglon-{muros_1.pk} [data-cantidad]")
    # Control: leyendo dice 2 bulto.
    expect(renglon).to_have_text("2 bulto")
    _editar(pagina)
    _campo(pagina, muros_1).fill("1.5")
    expect(pagina.locator("[data-edicion] [data-resumen]")).to_have_text("1 cantidad cambiada")

    pagina.locator("[data-cancelar-edicion]").click()

    expect(pagina.locator("[data-edicion]")).to_have_count(0)
    expect(renglon).to_have_text("2 bulto")
    assert _no_se_recargo(pagina)
    pagina.reload()
    expect(renglon).to_have_text("2 bulto")
    muros_1.refresh_from_db()
    assert muros_1.cantidad == D("2")


@pytest.mark.parametrize("ancho", [CELULAR, LAPTOP])
def test_mientras_se_edita_el_unico_boton_principal_es_guardar_este_insumo(
    navegador, g, borrador, ancho
):
    """«Enviar a compras» no llevaría lo escrito: no sale mientras se edita."""
    pagina = _abrir_el_cemento(navegador, g, borrador, ancho=ancho)
    enviar = pagina.get_by_role("button", name="Enviar a compras")
    expect(enviar).to_be_visible()  # control: leyendo, sí

    _editar(pagina)

    expect(enviar).to_be_hidden()
    expect(pagina.locator("[data-guardar-insumo]")).to_be_visible()
    pagina.locator("[data-cancelar-edicion]").click()
    expect(pagina.locator("[data-edicion]")).to_have_count(0)
    expect(enviar).to_be_visible()


def test_editar_de_nuevo_tras_cancelar_arranca_en_lo_que_tiene(navegador, g, borrador):
    muros_1 = _renglon(g, borrador, g.muros(1))
    pagina = _abrir_el_cemento(navegador, g, borrador, lote=g.muros(1).lote_id)
    _marcar_la_pagina(pagina)
    _editar(pagina)
    assert _no_se_recargo(pagina)
    _campo(pagina, muros_1).fill("1.5")
    pagina.locator("[data-cancelar-edicion]").click()
    expect(pagina.locator("[data-edicion]")).to_have_count(0)

    _editar(pagina)

    expect(_campo(pagina, muros_1)).to_have_value("2")
    expect(pagina.locator("[data-edicion] [data-resumen]")).to_have_text("Sin cambios")
    assert _no_se_recargo(pagina)


# ───── Cambiar de lote mientras se edita ─────


def _al_lote(pagina, lote) -> None:
    pagina.locator(f'[data-lotes] [data-lote="{lote}"] a').click()
    expect(pagina.locator(f'[data-lotes] [data-lote="{lote}"]')).to_have_attribute(
        "aria-current", "true"
    )


def test_cambiar_de_lote_mientras_se_edita_conserva_lo_escrito(navegador, g, borrador):
    muros_1 = _renglon(g, borrador, g.muros(1))
    muros_2 = _renglon(g, borrador, g.muros(2))
    edificio_1, edificio_2 = g.muros(1).lote_id, g.muros(2).lote_id
    pagina = _abrir_el_cemento(navegador, g, borrador, lote=edificio_1)
    _marcar_la_pagina(pagina)
    _editar(pagina)
    resumen = pagina.locator("[data-edicion] [data-resumen]")
    _campo(pagina, muros_1).fill("1.5")

    _al_lote(pagina, edificio_2)
    # En el Edificio 2 solo se ve su campo, y el resumen sigue contando el del Edificio 1.
    expect(pagina.locator(f"#renglon-{muros_1.pk}")).to_have_count(0)
    expect(resumen).to_have_text("1 cantidad cambiada")
    _campo(pagina, muros_2).fill("2")
    _al_lote(pagina, edificio_1)

    expect(_campo(pagina, muros_1)).to_have_value("1.5")
    expect(resumen).to_have_text("2 cantidades cambiadas")
    assert _no_se_recargo(pagina)

    pagina.locator("[data-guardar-insumo]").click()

    expect(pagina.locator("[data-mensajes]")).to_have_text("Cemento gris: 2 cantidades cambiadas.")
    muros_1.refresh_from_db()
    muros_2.refresh_from_db()
    assert (muros_1.cantidad, muros_2.cantidad) == (D("1.5"), D("2"))
    # La cimentación no se tocó.
    assert _renglon(g, borrador, g.cimentacion(1)).cantidad == D("3")


def test_si_falta_el_motivo_lo_escrito_en_otro_lote_sigue_en_el_envio(navegador, g, borrador):
    """«Muros» pide 4 bulto de cemento por lote: 9 en el Edificio 2 rebasa y pide motivo. La
    pantalla que lo pide conserva el 1.5 del Edificio 1, y el envío con el motivo guarda los
    dos."""
    muros_1 = _renglon(g, borrador, g.muros(1))
    muros_2 = _renglon(g, borrador, g.muros(2))
    pagina = _abrir_el_cemento(navegador, g, borrador, lote=g.muros(1).lote_id)
    _editar(pagina)
    _campo(pagina, muros_1).fill("1.5")
    _al_lote(pagina, g.muros(2).lote_id)
    _campo(pagina, muros_2).fill("9")
    pagina.locator("[data-guardar-insumo]").click()
    motivo = pagina.locator("[data-motivo]")
    expect(motivo).to_contain_text("Rebasa el saldo por requisitar")
    expect(pagina.locator("[data-edicion] [data-resumen]")).to_have_text("2 cantidades cambiadas")
    expect(_campo(pagina, muros_2)).to_have_value("9")

    motivo.get_by_role("textbox").fill("Se cayó un muro")
    pagina.locator("[data-guardar-insumo]").click()

    expect(pagina.locator("[data-mensajes]")).to_have_text("Cemento gris: 2 cantidades cambiadas.")
    muros_1.refresh_from_db()
    muros_2.refresh_from_db()
    assert (muros_1.cantidad, muros_2.cantidad) == (D("1.5"), D("9"))
    assert muros_2.motivo_de_exceso == "Se cayó un muro"


def test_la_unidad_elegida_sigue_al_cambiar_de_lote(navegador, g, borrador):
    """Con «kilo» (1 kilo = 0.02 bulto): lo escrito en el Edificio 1 y la unidad elegida siguen
    al ir al Edificio 2, cuyo campo llega en bulto y se convierte; guardar deja los dos en kilo."""
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    muros_1 = _renglon(g, borrador, g.muros(1))
    muros_2 = _renglon(g, borrador, g.muros(2))
    cimentacion_1 = _renglon(g, borrador, g.cimentacion(1))
    edificio_1, edificio_2 = g.muros(1).lote_id, g.muros(2).lote_id
    pagina = _abrir_el_cemento(navegador, g, borrador, lote=edificio_1)
    _editar(pagina)
    selector = pagina.locator("[data-insumo-elegido] select")
    _campo(pagina, muros_1).fill("1.5")
    selector.select_option(str(kilo.pk))
    expect(_campo(pagina, muros_1)).to_have_value("75")

    _al_lote(pagina, edificio_2)

    expect(selector).to_have_value(str(kilo.pk))
    expect(_campo(pagina, muros_2)).to_have_value("50")
    expect(pagina.locator(f"#renglon-{muros_2.pk} [data-unidad-del-campo]")).to_have_text("kilo")
    _al_lote(pagina, edificio_1)
    expect(_campo(pagina, muros_1)).to_have_value("75")
    expect(pagina.locator(f"#renglon-{muros_1.pk} [data-unidad-del-campo]")).to_have_text("kilo")
    # Las tres cambian: también la cimentación del Edificio 1, de 3 bulto a 150 kilo.
    expect(pagina.locator(f"#renglon-{cimentacion_1.pk} input")).to_have_value("150")
    expect(pagina.locator("[data-edicion] [data-resumen]")).to_have_text("3 cantidades cambiadas")

    pagina.locator("[data-guardar-insumo]").click()

    expect(pagina.locator("[data-mensajes]")).to_have_text("Cemento gris: 3 cantidades cambiadas.")
    for renglon in (muros_1, muros_2, cimentacion_1):
        renglon.refresh_from_db()
    assert (muros_1.cantidad, muros_1.unidad) == (D("75"), "kilo")
    assert (muros_2.cantidad, muros_2.unidad) == (D("50"), "kilo")
    assert (cimentacion_1.cantidad, cimentacion_1.unidad) == (D("150"), "kilo")


def test_en_el_celular_se_edita_y_se_cancela_sin_salir_del_detalle(navegador, g, borrador):
    muros_1 = _renglon(g, borrador, g.muros(1))
    pagina = _abrir_el_cemento(navegador, g, borrador, ancho=CELULAR)
    _marcar_la_pagina(pagina)
    _editar(pagina)
    resumen = pagina.locator("[data-edicion] [data-resumen]")
    _campo(pagina, muros_1).fill("1.5")
    expect(resumen).to_be_visible()
    expect(resumen).to_have_text("1 cantidad cambiada")

    pagina.locator("[data-cancelar-edicion]").click()

    expect(pagina.locator("[data-editar-insumo]")).to_be_visible()
    expect(pagina.locator("[data-insumos]")).to_be_hidden()
    assert _no_se_recargo(pagina)


@pytest.mark.parametrize("ancho", [360, CELULAR])
def test_en_el_celular_con_un_lote_de_nombre_largo_la_cifra_se_ve_entera(
    navegador, g, borrador, ancho
):
    """«Partida · {lote}» se parte en dos líneas: el campo y su unidad caben en la tabla."""
    muros_1 = g.muros(1)
    renglon = _renglon(g, borrador, muros_1)
    nombre = "Lote 01 · Manzana 1 · Etapa 1"
    Renglon.objects.filter(lote=muros_1.lote_id).update(descripcion=nombre)
    pagina = _abrir_el_cemento(navegador, g, borrador, ancho=ancho, lote=muros_1.lote_id, editar=1)
    tabla = pagina.locator("[data-partidas]")
    expect(tabla.locator("thead th").first).to_contain_text(nombre)  # control

    assert not se_desborda(tabla)
    assert dentro_de(_campo(pagina, renglon), tabla)
    assert dentro_de(pagina.locator(f"#renglon-{renglon.pk} [data-unidad-del-campo]"), tabla)
    assert se_lee_entero(_campo(pagina, renglon))


def test_en_el_celular_guardar_este_insumo_va_fijo_al_pie_con_su_resumen(navegador, g, con_ocho):
    """Con ocho campos, el último queda más abajo que la pantalla: al llegar a él siguen a la vista
    el resumen, «Guardar este insumo» y «Cancelar», y la barra no lo tapa."""
    ruta = _ruta(con_ocho, insumo=g.insumo("MAT-CEM").pk, editar=1)
    pagina = abrir(navegador, g.residente, ruta, CELULAR, ALTO_DEL_PISO)
    campos = pagina.locator("[data-edicion] input[data-original]")
    ultimo = campos.last
    resumen = pagina.locator("[data-edicion] [data-resumen]")
    guardar = pagina.locator("[data-guardar-insumo]")
    cancelar = pagina.locator("[data-cancelar-edicion]")
    # Control: arriba, el último campo no se ve.
    assert en_la_ventana(ultimo).arriba > ALTO_DEL_PISO

    ultimo.focus()
    ultimo.fill("4")

    expect(resumen).to_have_text("1 cantidad cambiada")
    for de_la_barra in (resumen, guardar, cancelar):
        assert en_la_ventana(de_la_barra).entero
    assert en_un_renglon(guardar.or_(cancelar))
    navinf = pagina.get_by_role("navigation", name="Accesos", exact=True)
    assert en_la_ventana(guardar).abajo <= en_la_ventana(navinf).arriba
    assert en_la_ventana(ultimo).entero
    assert en_la_ventana(ultimo).abajo <= en_la_ventana(resumen).arriba
    # Al final de la página, tampoco tapa lo último del panel.
    pagina.evaluate("() => scrollTo(0, document.documentElement.scrollHeight)")
    lado = pagina.locator("[data-seguimiento]")
    pagina.wait_for_function(
        "e => e.getBoundingClientRect().bottom < innerHeight", arg=lado.element_handle()
    )
    assert en_la_ventana(lado).abajo <= en_la_ventana(resumen).arriba
    assert ancho_de_la_pagina(pagina) <= CELULAR

    guardar.click()

    expect(pagina.locator("[data-mensajes]")).to_have_text("Cemento gris: 1 cantidad cambiada.")


def test_en_el_escritorio_guardar_este_insumo_sigue_en_el_encabezado(navegador, g, borrador):
    pagina = _abrir_el_cemento(navegador, g, borrador, editar=1)

    guardar = en_la_ventana(pagina.locator("[data-guardar-insumo]"))
    assert guardar.abajo <= en_la_ventana(pagina.locator("[data-lotes]")).arriba
    assert guardar.arriba >= en_la_ventana(pagina.locator("[data-detalle]")).arriba


def _detener_los_lotes(pagina) -> dict[str, object]:
    """Detiene cada lote que pide la página, hasta que la prueba lo suelte (`_soltar`): por su
    dirección, en el orden en que se piden."""
    detenidos = {}

    def detener(ruta):
        if ruta.request.resource_type == "fetch":
            detenidos[ruta.request.url] = ruta
        else:
            ruta.continue_()

    pagina.route(lambda url: "lote=" in url, detener)
    return detenidos


def _pedir_el_lote(pagina, lote, detenidos: dict[str, object]) -> str:
    """Clic en el lote, sin esperar su respuesta. Regresa la dirección que se pidió."""
    ya_pedidos = len(detenidos)
    pagina.locator(f'[data-lotes] [data-lote="{lote}"] a').click()
    for _ in range(100):
        if len(detenidos) > ya_pedidos:
            direccion = list(detenidos)[-1]
            assert f"lote={lote}" in direccion
            return direccion
        pagina.wait_for_timeout(50)
    raise AssertionError(f"No se pidió el lote {lote}.")


def _soltar(pagina, direccion: str, detenidos: dict[str, object]) -> None:
    """Deja llegar la respuesta de `direccion` y corre lo que la página hace con ella."""
    with pagina.expect_response(direccion):
        detenidos[direccion].continue_()
    pagina.wait_for_timeout(200)


def test_lo_que_se_escribe_mientras_carga_otro_lote_es_lo_que_se_guarda(navegador, g, borrador):
    muros_1 = _renglon(g, borrador, g.muros(1))
    edificio_2 = g.muros(2).lote_id
    pagina = _abrir_el_cemento(navegador, g, borrador, lote=g.muros(1).lote_id)
    _marcar_la_pagina(pagina)
    _editar(pagina)
    detenidos = _detener_los_lotes(pagina)
    _campo(pagina, muros_1).fill("1.5")
    pedido = _pedir_el_lote(pagina, edificio_2, detenidos)

    _campo(pagina, muros_1).fill("1.8")
    _soltar(pagina, pedido, detenidos)

    expect(pagina.locator(f'[data-lotes] [data-lote="{edificio_2}"]')).to_have_attribute(
        "aria-current", "true"
    )
    expect(pagina.locator("[data-edicion] [data-resumen]")).to_have_text("1 cantidad cambiada")
    assert _no_se_recargo(pagina)
    pagina.locator("[data-guardar-insumo]").click()
    expect(pagina.locator("[data-mensajes]")).to_have_text("Cemento gris: 1 cantidad cambiada.")
    muros_1.refresh_from_db()
    assert muros_1.cantidad == D("1.8")


@pytest.mark.parametrize("falla", [False, True], ids=["llega", "falla"])
def test_queda_el_ultimo_lote_que_se_pidio_aunque_el_anterior_llegue_despues(
    navegador, g, con_ocho, falla
):
    """Lo escrito es lo del formulario que está en pantalla al llegar el último. El anterior, que
    llega después (o falla), no cambia la pantalla ni la dirección."""
    en_el_1 = con_ocho.renglones.get(insumo=g.insumo("MAT-CEM"), partida=g.cimentacion(1))
    edificio_2, edificio_3 = g.muros(2).lote_id, g.muros(3).lote_id
    pagina = _abrir_el_cemento(navegador, g, con_ocho, lote=g.muros(1).lote_id)
    _marcar_la_pagina(pagina)
    _editar(pagina)
    detenidos = _detener_los_lotes(pagina)
    el_segundo = _pedir_el_lote(pagina, edificio_2, detenidos)
    _campo(pagina, en_el_1).fill("2.5")
    el_tercero = _pedir_el_lote(pagina, edificio_3, detenidos)
    _campo(pagina, en_el_1).fill("2.8")
    elegido = pagina.locator('[data-lotes] [aria-current="true"]')

    _soltar(pagina, el_tercero, detenidos)
    # Control: el último que se pidió sí cambia la pantalla y la dirección.
    expect(elegido).to_have_attribute("data-lote", str(edificio_3))
    assert pagina.url == el_tercero
    if falla:
        detenidos[el_segundo].abort()
        pagina.wait_for_timeout(200)
    else:
        _soltar(pagina, el_segundo, detenidos)

    expect(elegido).to_have_attribute("data-lote", str(edificio_3))
    assert pagina.url == el_tercero
    assert _no_se_recargo(pagina)
    pagina.locator("[data-guardar-insumo]").click()
    expect(pagina.locator("[data-mensajes]")).to_have_text("Cemento gris: 1 cantidad cambiada.")
    en_el_1.refresh_from_db()
    assert en_el_1.cantidad == D("2.8")


# ───── Solo viajan los campos que cambiaron ─────


@pytest.fixture
def con_ocho(g):
    """Un borrador con el cemento en 8 renglones: «Muros» y «Cimentación» de los tres lotes, y
    otro más en «Muros» del Edificio 1 y en «Cimentación» del Edificio 2 (repetidos de antes del
    ADR 0026: agregar ya los sumaría)."""
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    for partida in (
        g.muros(1),
        g.muros(2),
        g.muros(3),
        g.cimentacion(1),
        g.cimentacion(2),
        g.cimentacion(3),
    ):
        requisiciones.agregar(borrador, [partida], cemento, D("1"))
    for partida in (g.muros(1), g.cimentacion(2)):
        renglon_repetido(borrador, partida, cemento, D("1"))
    assert borrador.renglones.filter(insumo=cemento).count() == 8
    return borrador


def test_con_el_tope_bajo_cambiar_uno_de_ocho_se_guarda(navegador, g, con_ocho, settings):
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = 6
    uno = con_ocho.renglones.get(insumo=g.insumo("MAT-CEM"), partida=g.muros(3))
    pagina = abrir(navegador, g.residente, _ruta(con_ocho, insumo=g.insumo("MAT-CEM").pk), LAPTOP)
    _editar(pagina)
    expect(pagina.locator("[data-edicion] input[data-original]")).to_have_count(8)

    _campo(pagina, uno).fill("2.5")
    pagina.locator("[data-guardar-insumo]").click()

    expect(pagina.locator("[data-mensajes]")).to_have_text("Cemento gris: 1 cantidad cambiada.")
    uno.refresh_from_db()
    assert uno.cantidad == D("2.5")


def test_de_vuelta_con_atras_los_campos_que_el_envio_apago_se_encienden(navegador, g, borrador):
    """Al enviar, los campos sin cambio se apagan para no viajar. Si el navegador vuelve a la
    página desde su caché con «Atrás» (`pageshow` con `persisted`), regresan encendidos para
    seguir editando. El envío se detiene antes de salir, en `window`, después de que
    editar-cantidades.js lo vio sin detener (un envío ya detenido no apaga nada): la página queda
    como la guarda la caché."""
    muros_1 = _renglon(g, borrador, g.muros(1))
    muros_2 = _renglon(g, borrador, g.muros(2))
    pagina = _abrir_el_cemento(navegador, g, borrador)
    _editar(pagina)
    _campo(pagina, muros_1).fill("1.5")
    pagina.evaluate("window.addEventListener('submit', (envio) => envio.preventDefault())")
    pagina.locator("[data-guardar-insumo]").click()
    # Control: el envío apagó el que no cambió y dejó encendido el que sí.
    expect(_campo(pagina, muros_2)).to_be_disabled()
    expect(_campo(pagina, muros_1)).to_be_enabled()

    pagina.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))")

    expect(_campo(pagina, muros_2)).to_be_enabled()
    expect(pagina.locator("[data-edicion] [data-resumen]")).to_have_text("1 cantidad cambiada")


def test_con_el_tope_bajo_el_envio_con_los_ocho_campos_se_rechaza(client, g, con_ocho, settings):
    """Como lo mandaría el navegador sin JavaScript: los 8 campos y el motivo."""
    de_la_app = settings.DATA_UPLOAD_MAX_NUMBER_FIELDS
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = 6
    cemento = g.insumo("MAT-CEM")
    uno = con_ocho.renglones.get(insumo=cemento, partida=g.muros(3))
    campos = {f"cantidad-{r.pk}": "1" for r in con_ocho.renglones.all()} | {"motivo": ""}
    campos[f"cantidad-{uno.pk}"] = "2.5"
    url = _ruta(con_ocho, insumo=cemento.pk, editar=1)
    client.force_login(g.residente)

    respuesta = client.post(url, campos)

    assert respuesta.status_code == 400
    uno.refresh_from_db()
    assert uno.cantidad == D("1")
    # Control: con el tope de la app, el mismo envío se guarda.
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = de_la_app
    assert client.post(url, campos).status_code == 302
    uno.refresh_from_db()
    assert uno.cantidad == D("2.5")


# ───── El resumen lee lo escrito como el servidor (#764, spec #753) ─────
# Con static/js/cantidad-escrita.js: la coma de miles solo en grupos de tres en toda la cifra. Lo
# que no lee (lo que no es cifra y lo negativo) es un cambio, nunca un renglón quitado.


@pytest.fixture
def con_mil(g):
    """Un borrador con 1000 bulto de cemento en Muros del Edificio 1, con el motivo «Toda la
    obra»."""
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(
        borrador, [g.muros(1)], g.insumo("MAT-CEM"), D("1000"), motivo="Toda la obra"
    )
    return borrador


def _editar_los_mil(navegador, g, con_mil):
    (renglon,) = con_mil.renglones.all()
    pagina = _abrir_el_cemento(navegador, g, con_mil)
    _editar(pagina)
    return pagina, _campo(pagina, renglon), pagina.locator("[data-edicion] [data-resumen]")


@pytest.mark.parametrize("escrito", ["1,000", "1,000.0"])
def test_la_coma_de_miles_donde_dice_lo_mismo_no_es_un_cambio(navegador, g, con_mil, escrito):
    _, campo, resumen = _editar_los_mil(navegador, g, con_mil)
    # Control: «1,001» sí lo es.
    campo.fill("1,001")
    expect(resumen).to_have_text("1 cantidad cambiada")

    campo.fill(escrito)

    expect(resumen).to_have_text("Sin cambios")


def test_una_coma_que_no_separa_miles_es_un_cambio_y_el_servidor_dice_por_que(
    navegador, g, con_mil
):
    (renglon,) = con_mil.renglones.all()
    pagina, campo, resumen = _editar_los_mil(navegador, g, con_mil)

    campo.fill("1,5")
    expect(resumen).to_have_text("1 cantidad cambiada")
    pagina.locator("[data-guardar-insumo]").click()

    expect(pagina.locator(f"#renglon-{renglon.pk} [data-error]")).to_have_text(
        "No es una cantidad."
    )
    renglon.refresh_from_db()
    assert renglon.cantidad == D("1000")


def test_0_quita_el_renglon(navegador, g, con_mil):
    _, campo, resumen = _editar_los_mil(navegador, g, con_mil)

    campo.fill("0")

    expect(resumen).to_have_text("1 renglón quitado")


def test_lo_negativo_es_un_cambio_y_no_quita_el_renglon(navegador, g, con_mil):
    (renglon,) = con_mil.renglones.all()
    pagina, campo, resumen = _editar_los_mil(navegador, g, con_mil)

    campo.fill("-1")
    expect(resumen).to_have_text("1 cantidad cambiada")
    pagina.locator("[data-guardar-insumo]").click()

    expect(pagina.locator(f"#renglon-{renglon.pk} [data-error]")).to_have_text(
        "No puede ser negativa."
    )
    renglon.refresh_from_db()
    assert renglon.cantidad == D("1000")

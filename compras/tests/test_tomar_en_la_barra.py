"""«Tomar … como SKU» dentro del par de la barra desplegada de «Pedidos por facturar» (ticket #159,
spec #150), por HTTP: sale en el par de una línea sin SKU que se emparejó por otra regla y en «No
están en el pedido», con la lista de las líneas sin SKU; la confirmación sale dentro del mismo par,
con su aviso, y la barra sigue desplegada; al confirmar, la pestaña vuelve con el pedido, la
selección y la barra desplegada, y el par se repinta con la casilla de SKU en ✓. Siguen como hoy la
acción, el rechazo «esa línea ya tiene SKU» y el aviso de que cambió la pareja de una ligada. Quien
no liga no ve «Tomar».

Los datos son los comunes de la spec (`compras.tests.ligar_en_facturas`), con las líneas 1 a 5 del
PE-412 de Opus (`encinal(de_opus=True)`), para que el SKU del pegamento se recuerde; el aviso de la
pareja de una ligada usa los de la prueba de hoy (`compras.tests.sku_al_ligar`)."""

import re
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse

from compras import pedidos, skus
from compras.insumo_del_pedido import lineas_de_varios
from compras.models import RenglonDePedido
from compras.tests import sku_al_ligar
from compras.tests.ligar_en_facturas import Concepto, Encinal, en_diciembre, encinal
from tests.elementos import (
    elemento,
    elementos,
    etiqueta,
    mensajes_con_su_nivel,
    opciones,
    texto,
)
from tests.envio import a_donde_envia, como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

PESTANA = "pedidos_por_facturar"


@pytest.fixture
def e() -> Encinal:
    return encinal(de_opus=True)


def _pestana(client, quien, e: Encinal, *marcadas: str, folio: str = "PE-412", **mas) -> str:
    """La pestaña de Encinal con el pedido de `folio` elegido, `marcadas` y la barra desplegada."""
    client.force_login(quien)
    respuesta = client.get(
        reverse("compras:facturas"),
        {
            "empresa": e.encinal.pk,
            "pestana": PESTANA,
            "pedido": e[folio].pk,
            "marcada": [e[f].pk for f in marcadas],
            "barra": "desplegada",
            **mas,
        },
    )
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _pares(html: str) -> str:
    return elemento(elemento(html, "[data-barra]"), "[data-pares]")


def _linea(html: str, numero: int) -> str:
    return elemento(
        elemento(_pares(html), "[data-lineas-que-tocan]"), f"[data-linea-de-la-barra={numero}]"
    )


def _par(html: str, numero: int, folio: str) -> str:
    return elemento(_linea(html, numero), f"[data-par={folio}]")


def _tomar(par: str) -> list[str]:
    """Los «Tomar … como SKU» del par, como se leen."""
    return [texto(t) for t in elementos(par, "[data-tomar-sku]")]


def _href(html: str, selector: str) -> str:
    return unescape(re.search(r'href="([^"]*)"', etiqueta(html, selector))[1])


def _pulsar_tomar(client, par: str, numero: str) -> str:
    """Pulsa «Tomar `numero` como SKU» en el par: la pestaña que pide confirmarlo."""
    respuesta = client.get(_href(par, f"[data-tomar-sku={numero}]"))
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _confirmacion(par: str) -> str:
    return elemento(par, "[data-confirmar-sku]")


def _aviso(par: str) -> str:
    return texto(elemento(_confirmacion(par), "[data-aviso-del-sku]"))


def _clave_de_la_linea(e: Encinal, numero: int, folio: str = "PE-412") -> str:
    """La clave de la línea `numero` (desde 1) del pedido, como la lee la pantalla."""
    pedido = e[folio]
    return lineas_de_varios([pedido])[pedido.pk].lineas[numero - 1].clave


CASILLAS = "[data-casillas]"  # el formulario de las casillas: Confirmar es uno de sus botones


def _enviar(client, pagina: str, boton: str):
    """Pulsa `boton` del formulario de las casillas, sin JavaScript, y sigue a donde vuelve."""
    metodo, direccion = a_donde_envia(pagina, CASILLAS, boton)
    assert metodo == "post"
    respuesta = client.post(
        direccion, como_datos(lo_que_manda(pagina, CASILLAS, boton)), follow=True
    )
    assert respuesta.status_code == 200
    return respuesta


def _volvio(respuesta) -> dict[str, list[str]]:
    """La dirección a la que volvió, leída."""
    ruta, _ = respuesta.redirect_chain[-1]
    return parse_qs(urlsplit(ruta).query)


def _sku(e: Encinal, numero: int, folio: str = "PE-412") -> set[str]:
    """El SKU de la línea `numero` del pedido, leído de la base."""
    pedido = e[folio]
    (linea,) = [
        x
        for x in lineas_de_varios([pedido])[pedido.pk].lineas
        if x.clave == _clave_de_la_linea(e, numero, folio)
    ]
    return set(
        RenglonDePedido.objects.filter(pk__in=[r.pk for r in linea.renglones]).values_list(
            "sku", flat=True
        )
    )


def _veredicto(par: str) -> tuple[str, str]:
    color = re.search(r'data-veredicto="([^"]*)"', etiqueta(par, "[data-veredicto]"))[1]
    return color, texto(elemento(par, "[data-veredicto]"))


def _casilla(par: str, dato: str) -> str:
    return texto(elemento(elemento(par, f"[data-casilla-del-par={dato}]"), "[data-dice]"))


def _mensajes_del_lado_derecho(html: str) -> list[tuple[str, str]]:
    return mensajes_con_su_nivel(elemento(html, "[data-pedido-elegido]"))


def _desplegada(html: str) -> bool:
    """Si la barra sale desplegada: su «Ver comparación» abierto."""
    return " open" in etiqueta(elemento(html, "[data-barra]"), "[data-comparacion]")


# ───── «Tomar» sale en el par de una línea sin SKU que se emparejó por otra regla ─────


def test_con_bv2004_el_par_de_la_linea_5_dice_tomar_peg_1l_como_sku(client, e):
    html = _pestana(client, e.tomas, e, "BV-2004")

    par = _par(html, 5, "BV-2004")
    assert "5. Pegamento PVC 1 L" in texto(_linea(html, 5))
    assert _tomar(par) == ["Tomar PEG-1L como SKU"]


def test_el_par_de_la_linea_6_que_ya_tiene_sku_no_lo_dice(client, e):
    html = _pestana(client, e.tomas, e, "BV-2004")

    assert _tomar(_par(html, 6, "BV-2004")) == []
    # Control: el de la 5, de la misma factura, sí.
    assert _tomar(_par(html, 5, "BV-2004")) == ["Tomar PEG-1L como SKU"]


def test_el_par_de_la_linea_4_que_ya_tiene_sku_no_ofrece_tomar_el_numero_que_llego_por_otra_regla(
    client, e
):
    """La línea 4 del PE-412 ya tiene SKU, YEE-4. El «YEE PVC 4» de BV-2001 trae otro número,
    Y-PVC-04, y llega a ella por otra regla que el SKU: en una línea sin SKU se ofrecería tomarlo
    (el PEG-1L de BV-2004 en la 5); en esta, no."""
    html = _pestana(client, e.tomas, e, "BV-2001", "BV-2004")

    par = _par(html, 4, "BV-2001")
    assert 'Yee PVC 4"' in texto(_linea(html, 4))
    assert "Y-PVC-04" in texto(elemento(par, "[data-concepto-del-par]"))
    assert "por SKU" not in texto(elemento(par, "[data-se-emparejo]"))  # llegó por otra regla
    assert _tomar(par) == []
    assert "data-sin-tomar" not in par
    # Control: el de la 5, sin SKU, que también llegó por otra regla, sí.
    assert _tomar(_par(html, 5, "BV-2004")) == ["Tomar PEG-1L como SKU"]


# ───── La confirmación sale dentro del par, con su aviso, y la barra no se cierra ─────


def test_al_pulsar_tomar_peg_1l_la_confirmacion_sale_dentro_del_par_con_su_aviso(client, e):
    html = _pestana(client, e.tomas, e, "BV-2004")

    pagina = _pulsar_tomar(client, _par(html, 5, "BV-2004"), "PEG-1L")

    par = _par(pagina, 5, "BV-2004")
    assert _aviso(par) == (
        "Al confirmar, se guardará PEG-1L para Materiales del Bajío en todas las obras; "
        "el PDF del pedido cambia."
    )
    assert texto(elemento(_confirmacion(par), "[data-confirmar-tomar]")) == "Confirmar"
    # La barra sigue desplegada, con los demás pares.
    assert _desplegada(pagina)
    assert "VAR-38" in texto(_par(pagina, 6, "BV-2004"))
    assert "MALLA-66" in texto(_par(pagina, 7, "BV-2004"))


def test_la_confirmacion_es_una_sola_la_del_par_que_se_pulso(client, e):
    html = _pestana(client, e.tomas, e, "BV-2004", "BV-2006", "BV-2012")
    # Control: los tres ofrecen tomar su número.
    assert _tomar(_par(html, 8, "BV-2006")) == ["Tomar ABR-4 como SKU"]
    assert _tomar(_no_esta(html, "BV-2012")) == ["Tomar TOR-1 como SKU"]

    pagina = _pulsar_tomar(client, _par(html, 5, "BV-2004"), "PEG-1L")

    assert len(elementos(_pares(pagina), "[data-confirmar-sku]")) == 1
    assert "PEG-1L" in texto(_confirmacion(_par(pagina, 5, "BV-2004")))
    assert _tomar(_par(pagina, 8, "BV-2006")) == ["Tomar ABR-4 como SKU"]
    assert _tomar(_no_esta(pagina, "BV-2012")) == ["Tomar TOR-1 como SKU"]


def test_un_numero_de_mas_de_60_caracteres_no_se_ofrece_y_el_par_dice_el_tope(client, e):
    e.factura(
        "BV-2020",
        en_diciembre(14),
        Concepto("PEG" + "1" * 58, "PEGAMENTO PVC", "12", "pza", "210.00"),
    )
    html = _pestana(client, e.tomas, e, "BV-2020")

    par = _par(html, 5, "BV-2020")
    assert _tomar(par) == []
    assert texto(elemento(par, "[data-sin-tomar]")) == (
        "El número de identificación pasa de 60 caracteres, el tope del SKU: no se toma."
    )


def test_la_liga_de_tomar_lleva_la_seleccion_y_la_barra_desplegada(client, e):
    html = _pestana(client, e.tomas, e, "BV-2004", "BV-2001")

    consulta = parse_qs(urlsplit(_href(_par(html, 5, "BV-2004"), "[data-tomar-sku]")).query)

    assert consulta["pedido"] == [str(e["PE-412"].pk)]
    assert sorted(consulta["marcada"]) == sorted([str(e["BV-2001"].pk), str(e["BV-2004"].pk)])
    assert consulta["barra"] == ["desplegada"]
    (concepto,) = e["BV-2004"].conceptos.filter(no_identificacion="PEG-1L")
    assert consulta["tomar"] == [str(concepto.pk)]
    assert consulta["en"] == [_clave_de_la_linea(e, 5)]


def test_sin_pulsar_tomar_no_sale_ninguna_confirmacion(client, e):
    html = _pestana(client, e.tomas, e, "BV-2004")

    assert "data-confirmar-sku" not in html
    # Control: sale el «Tomar».
    assert _tomar(_par(html, 5, "BV-2004")) == ["Tomar PEG-1L como SKU"]


def test_en_el_sellador_de_la_bolsa_el_aviso_dice_que_solo_se_escribe_en_el_pe1003(client, e):
    html = _pestana(client, e.tomas, e, "BV-2014", folio="PE-1003")
    par = _par(html, 1, "BV-2014")
    assert "1. Sellador acrílico" in texto(_linea(html, 1))
    assert _tomar(par) == ["Tomar SEL-19 como SKU"]

    pagina = _pulsar_tomar(client, par, "SEL-19")

    assert _aviso(_par(pagina, 1, "BV-2014")) == (
        "Al confirmar, SEL-19 se escribe como SKU en el pedido PE-1003 y no se recuerda para "
        "Materiales del Bajío: «Sellador acrílico» es un artículo de la bolsa. El PDF del pedido "
        "cambia."
    )
    assert _desplegada(pagina)


# ───── Al confirmar, la pantalla vuelve con la barra desplegada, y el par queda en ✓ ─────


def _confirmar_peg_1l(client, e: Encinal, *marcadas: str):
    html = _pestana(client, e.tomas, e, *marcadas)
    pagina = _pulsar_tomar(client, _par(html, 5, "BV-2004"), "PEG-1L")
    return _enviar(client, pagina, "[data-confirmar-tomar]")


def test_al_confirmar_peg_1l_vuelve_la_pestana_con_el_pe412_bv2004_y_la_barra_desplegada(client, e):
    respuesta = _confirmar_peg_1l(client, e, "BV-2004")

    consulta = _volvio(respuesta)
    assert consulta["pestana"] == [PESTANA]
    assert consulta["pedido"] == [str(e["PE-412"].pk)]
    assert consulta["marcada"] == [str(e["BV-2004"].pk)]
    assert consulta["barra"] == ["desplegada"]
    assert "tomar" not in consulta
    html = respuesta.content.decode()
    assert _desplegada(html)
    assert texto(elemento(elemento(html, "[data-encabezado]"), "[data-dato=folio]")) == "PE-412"
    assert _sku(e, 5) == {"PEG-1L"}


def test_al_confirmar_el_par_de_la_linea_5_queda_verde_con_el_sku_el_mismo(client, e):
    html = _confirmar_peg_1l(client, e, "BV-2004").content.decode()

    par = _par(html, 5, "BV-2004")
    assert _casilla(par, "sku") == "SKU: el mismo (PEG-1L)"
    assert _veredicto(par) == ("verde", "Coinciden SKU, cantidad y precio")
    assert "por SKU" in texto(elemento(par, "[data-se-emparejo]"))
    # Ya no ofrece tomarlo, ni sale la confirmación.
    assert _tomar(par) == []
    assert "data-confirmar-sku" not in html


def test_al_confirmar_el_mensaje_sale_en_el_lado_derecho(client, e):
    html = _confirmar_peg_1l(client, e, "BV-2004").content.decode()

    assert _mensajes_del_lado_derecho(html) == [
        ("SKU de «Pegamento PVC 1 L» corregido: PEG-1L.", "success")
    ]


def test_un_pedido_nuevo_del_pegamento_en_bosque_sur_ya_trae_peg_1l(client, e):
    # Control: antes de confirmar, no hay nada recordado.
    assert skus.recordado(e.bajio, e.insumos["Bosque Sur"], "pza") == ""

    _confirmar_peg_1l(client, e, "BV-2004")

    assert skus.recordado(e.bajio, e.insumos["Bosque Sur"], "pza") == "PEG-1L"


def test_al_confirmar_conserva_las_demas_marcadas_y_el_filtro_por_proveedor(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001", "BV-2004", proveedor=e.bajio.pk)
    pagina = _pulsar_tomar(client, _par(html, 5, "BV-2004"), "PEG-1L")

    consulta = _volvio(_enviar(client, pagina, "[data-confirmar-tomar]"))

    assert sorted(consulta["marcada"]) == sorted([str(e["BV-2001"].pk), str(e["BV-2004"].pk)])
    assert consulta["proveedor"] == [str(e.bajio.pk)]
    assert consulta["barra"] == ["desplegada"]


def test_cancelar_vuelve_con_la_barra_desplegada_sin_tomar_el_sku(client, e):
    html = _pestana(client, e.tomas, e, "BV-2004")
    pagina = _pulsar_tomar(client, _par(html, 5, "BV-2004"), "PEG-1L")

    respuesta = _enviar(client, pagina, "[data-cancelar]")

    assert _sku(e, 5) == {""}
    consulta = _volvio(respuesta)
    assert consulta["barra"] == ["desplegada"]
    assert consulta["marcada"] == [str(e["BV-2004"].pk)]
    al_volver = respuesta.content.decode()
    assert "data-confirmar-sku" not in al_volver
    # Control: el «Tomar» sigue ahí.
    assert _tomar(_par(al_volver, 5, "BV-2004")) == ["Tomar PEG-1L como SKU"]


# ───── En «No están en el pedido», «Tomar» trae la lista de las líneas sin SKU ─────


def _no_esta(html: str, folio: str) -> str:
    """El concepto de `folio` en «No están en el pedido»."""
    (li,) = [
        li
        for li in elementos(elemento(_pares(html), "[data-no-estan]"), "[data-no-esta]")
        if folio in texto(elemento(li, "[data-concepto-del-par]"))
    ]
    return li


def _elegir_y_tomar(client, html: str, folio: str, numero: str, linea: int, e: Encinal) -> str:
    """En el concepto de `folio` que no está en el pedido, elige la línea `linea` y pulsa «Tomar
    `numero` como SKU», sin JavaScript: la pestaña que pide confirmarlo."""
    boton = f"[data-tomar-sku={numero}]"
    metodo, direccion = a_donde_envia(html, CASILLAS, boton)
    assert metodo == "post"
    select = etiqueta(_no_esta(html, folio), "[data-lineas-sin-sku]")
    nombre = re.search(r'name="([^"]*)"', select)[1]
    envio = [
        (n, _clave_de_la_linea(e, linea) if n == nombre else valor)
        for n, valor in lo_que_manda(html, CASILLAS, boton)
    ]
    respuesta = client.post(direccion, como_datos(envio), follow=True)
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def test_con_bv2012_la_tornilleria_dice_tomar_tor_1_con_las_lineas_5_8_9_y_10(client, e):
    html = _pestana(client, e.tomas, e, "BV-2012")

    no_esta = _no_esta(html, "BV-2012")
    assert "TORNILLERÍA" in texto(no_esta)
    assert _tomar(no_esta) == ["Tomar TOR-1 como SKU"]
    lista = elemento(no_esta, "[data-lineas-sin-sku]")
    assert [rotulo for _, rotulo in opciones(lista)] == [
        "5. Pegamento PVC 1 L",
        '8. Abrazadera 4"',
        '9. Abrazadera 2"',
        "10. Coladera de piso",
    ]
    assert [clave for clave, _ in opciones(lista)] == [
        _clave_de_la_linea(e, n) for n in (5, 8, 9, 10)
    ]


def test_un_numero_de_mas_de_60_caracteres_que_no_esta_en_el_pedido_no_se_ofrece_y_dice_el_tope(
    client, e
):
    e.factura(
        "BV-2021",
        en_diciembre(14),
        Concepto("TOR" + "9" * 58, "TAQUETES", "1", "lote", "987.00"),
    )
    html = _pestana(client, e.tomas, e, "BV-2012", "BV-2021")

    no_esta = _no_esta(html, "BV-2021")
    assert "TAQUETES" in texto(no_esta)
    assert _tomar(no_esta) == []
    assert "data-lineas-sin-sku" not in no_esta
    assert texto(elemento(no_esta, "[data-sin-tomar]")) == (
        "El número de identificación pasa de 60 caracteres, el tope del SKU: no se toma."
    )
    # Control: el de BV-2012, con un número que cabe, sí se ofrece, sin motivo.
    assert _tomar(_no_esta(html, "BV-2012")) == ["Tomar TOR-1 como SKU"]
    assert "data-sin-tomar" not in _no_esta(html, "BV-2012")


def test_uno_de_justo_60_caracteres_que_no_esta_en_el_pedido_si_se_ofrece(client, e):
    justo = "TOR" + "9" * 57
    e.factura("BV-2021", en_diciembre(14), Concepto(justo, "TAQUETES", "1", "lote", "987.00"))

    no_esta = _no_esta(_pestana(client, e.tomas, e, "BV-2021"), "BV-2021")

    assert len(justo) == 60
    assert _tomar(no_esta) == [f"Tomar {justo} como SKU"]
    assert "data-sin-tomar" not in no_esta


def test_si_todas_las_lineas_del_pedido_ya_tienen_sku_el_que_no_esta_no_se_toma_y_lo_dice(
    client, e
):
    """PE-1003: el sellador no tiene SKU y el impermeabilizante sí (IMP-19). La tornillería de
    BV-2012 (TOR-1) no está en él: se ofrece tomarla en el sellador; con el sellador ya con SKU,
    no queda línea que la tome."""
    antes = _no_esta(_pestana(client, e.tomas, e, "BV-2012", folio="PE-1003"), "BV-2012")
    pedidos.corregir_sku(e.admin, e["PE-1003"], _clave_de_la_linea(e, 1, "PE-1003"), "SEL-4")

    no_esta = _no_esta(_pestana(client, e.tomas, e, "BV-2012", folio="PE-1003"), "BV-2012")

    assert "TORNILLERÍA" in texto(no_esta)
    assert _tomar(no_esta) == []
    assert "data-lineas-sin-sku" not in no_esta
    assert texto(elemento(no_esta, "[data-sin-tomar]")) == (
        "Todas las líneas del pedido ya tienen SKU: no se toma."
    )
    # Control: antes, con el sellador sin SKU, la misma tornillería sí se ofrecía, sin motivo.
    assert _tomar(antes) == ["Tomar TOR-1 como SKU"]
    assert [rotulo for _, rotulo in opciones(elemento(antes, "[data-lineas-sin-sku]"))] == [
        "1. Sellador acrílico"
    ]
    assert "data-sin-tomar" not in antes


def test_elige_la_10_y_la_confirmacion_sale_en_el_concepto_con_su_aviso(client, e):
    html = _pestana(client, e.tomas, e, "BV-2012")

    pagina = _elegir_y_tomar(client, html, "BV-2012", "TOR-1", 10, e)

    assert _desplegada(pagina)
    no_esta = _no_esta(pagina, "BV-2012")
    confirmacion = _confirmacion(no_esta)
    assert "Tomar TOR-1 como SKU de «Coladera de piso»" in texto(confirmacion)
    # La 10 es un artículo de la bolsa de Torre Arce en estos datos: no se recuerda.
    assert _aviso(no_esta) == (
        "Al confirmar, TOR-1 se escribe como SKU en el pedido PE-412 y no se recuerda para "
        "Materiales del Bajío: «Coladera de piso» es un artículo de la bolsa. El PDF del pedido "
        "cambia."
    )
    # Pedirlo no cambia nada.
    assert _sku(e, 10) == {""}


def test_sin_javascript_desde_la_barra_que_se_pinto_plegada_vuelve_desplegada(client, e):
    """Sin JavaScript, «Ver comparación» abre la barra sin cambiar su campo, que sigue diciendo
    «plegada»: pulsar «Tomar» la trae desplegada, con la confirmación a la vista."""
    html = _pestana(client, e.tomas, e, "BV-2012", barra="plegada")
    assert not _desplegada(html)
    assert ("barra", "plegada") in lo_que_manda(html, CASILLAS)

    pagina = _elegir_y_tomar(client, html, "BV-2012", "TOR-1", 10, e)

    assert _desplegada(pagina)
    assert "TOR-1" in texto(_confirmacion(_no_esta(pagina, "BV-2012")))


def test_el_aviso_del_concepto_que_no_esta_depende_de_la_linea_elegida(client, e):
    html = _pestana(client, e.tomas, e, "BV-2012")

    pagina = _elegir_y_tomar(client, html, "BV-2012", "TOR-1", 5, e)

    no_esta = _no_esta(pagina, "BV-2012")
    assert "Tomar TOR-1 como SKU de «Pegamento PVC 1 L»" in texto(_confirmacion(no_esta))
    assert _aviso(no_esta) == (
        "Al confirmar, se guardará TOR-1 para Materiales del Bajío en todas las obras; "
        "el PDF del pedido cambia."
    )


def test_elige_la_10_y_confirma_la_linea_10_queda_con_tor_1_y_el_concepto_en_su_par(client, e):
    html = _pestana(client, e.tomas, e, "BV-2012")
    pagina = _elegir_y_tomar(client, html, "BV-2012", "TOR-1", 10, e)

    respuesta = _enviar(client, pagina, "[data-confirmar-tomar]")

    assert _sku(e, 10) == {"TOR-1"}
    assert _sku(e, 5) == {""}
    al_volver = respuesta.content.decode()
    assert _desplegada(al_volver)
    par = _par(al_volver, 10, "BV-2012")
    assert "TORNILLERÍA" in texto(par)
    assert _casilla(par, "sku") == "SKU: el mismo (TOR-1)"
    # Ya no está entre los que no están en el pedido.
    assert "data-no-estan" not in _pares(al_volver)


# ───── Siguen como hoy los rechazos y el aviso de la pareja de una ligada ─────


def test_si_otra_persona_le_pone_peg_2_mientras_tomas_confirma_se_rechaza(client, e):
    html = _pestana(client, e.tomas, e, "BV-2004")
    pagina = _pulsar_tomar(client, _par(html, 5, "BV-2004"), "PEG-1L")
    pedidos.corregir_sku(e.admin, e["PE-412"], _clave_de_la_linea(e, 5), "PEG-2")

    respuesta = _enviar(client, pagina, "[data-confirmar-tomar]")

    assert _sku(e, 5) == {"PEG-2"}
    al_volver = respuesta.content.decode()
    assert _mensajes_del_lado_derecho(al_volver) == [
        ("No se tomó PEG-1L como SKU de «Pegamento PVC 1 L»: esa línea ya tiene SKU.", "error")
    ]
    assert _volvio(respuesta)["barra"] == ["desplegada"]
    assert _desplegada(al_volver)
    assert _volvio(respuesta)["marcada"] == [str(e["BV-2004"].pk)]


def test_un_segundo_envio_del_mismo_tomar_se_rechaza_sin_cambiar_nada(client, e):
    html = _pestana(client, e.tomas, e, "BV-2004")
    pagina = _pulsar_tomar(client, _par(html, 5, "BV-2004"), "PEG-1L")
    _enviar(client, pagina, "[data-confirmar-tomar]")

    otra_vez = _enviar(client, pagina, "[data-confirmar-tomar]").content.decode()

    assert _sku(e, 5) == {"PEG-1L"}
    assert [nivel for _, nivel in _mensajes_del_lado_derecho(otra_vez)] == ["error"]
    assert "esa línea ya tiene SKU" in _mensajes_del_lado_derecho(otra_vez)[0][0]


@pytest.fixture
def c():
    return sku_al_ligar.caso()


def _pestana_de_cumbre(client, c, *marcadas: str) -> str:
    """La pestaña de Edificadora Cumbre con su PE-412 elegido, `marcadas` y la barra desplegada,
    a Marta, que liga en Los Olmos."""
    client.force_login(c.marta)
    respuesta = client.get(
        reverse("compras:facturas"),
        {
            "empresa": c.empresa.pk,
            "pestana": PESTANA,
            "pedido": c.pedido.pk,
            "marcada": [c.facturas[f].pk for f in marcadas],
            "barra": "desplegada",
        },
    )
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def test_si_tomar_el_sku_cambia_la_pareja_de_una_ligada_el_aviso_sale_en_el_lado_derecho(client, c):
    c.bv1290()  # ligada, con su TUB-PVC-4 en L2 por precio
    html = _pestana_de_cumbre(client, c, "BV-1321")
    pagina = _pulsar_tomar(client, _pares(html), "TUB-PVC-4")

    respuesta = _enviar(client, pagina, "[data-confirmar-tomar]")

    assert c.sku("L1") == {"TUB-PVC-4"}
    mensajes = _mensajes_del_lado_derecho(respuesta.content.decode())
    assert [nivel for _, nivel in mensajes] == ["success", "warning"]
    (aviso,) = [m for m, nivel in mensajes if nivel == "warning"]
    assert aviso == (
        "Con el SKU nuevo cambió la pareja de un concepto de la ligada BV-1290. "
        "Las cifras cambiaron: se reordenaron las candidatas."
    )
    assert _volvio(respuesta)["barra"] == ["desplegada"]


def test_si_la_ligada_sigue_en_su_linea_no_avisa(client, c):
    c.bv1290()
    html = _pestana_de_cumbre(client, c, "BV-1321")
    pagina = _pulsar_tomar(client, _pares(html), "CDO-90-4")

    respuesta = _enviar(client, pagina, "[data-confirmar-tomar]")

    assert [nivel for _, nivel in _mensajes_del_lado_derecho(respuesta.content.decode())] == [
        "success"
    ]


# ───── Quien no liga no ve «Tomar» ─────


@pytest.mark.parametrize("quien", ["ines", "beto"])
def test_quien_no_liga_no_ve_tomar_en_los_pares(client, e, quien):
    html = _pestana(client, getattr(e, quien), e, "BV-2004", "BV-2012")

    pares = _pares(html)
    assert "data-par" in pares  # la barra desplegada, con sus pares
    assert "PEGAMENTO P/PVC 1LT" in texto(_par(html, 5, "BV-2004"))
    assert "data-tomar-sku" not in pares
    assert "Tomar" not in texto(pares)
    assert "data-lineas-sin-sku" not in pares


def test_control_tomas_si_ve_tomar_en_los_pares_y_en_los_que_no_estan(client, e):
    html = _pestana(client, e.tomas, e, "BV-2004", "BV-2012")

    assert _tomar(_par(html, 5, "BV-2004")) == ["Tomar PEG-1L como SKU"]
    assert _tomar(_no_esta(html, "BV-2012")) == ["Tomar TOR-1 como SKU"]


@pytest.mark.parametrize("quien", ["ines", "beto"])
def test_quien_no_liga_no_recibe_la_confirmacion_aunque_la_pida(client, e, quien):
    concepto = e["BV-2004"].conceptos.get(no_identificacion="PEG-1L")
    html = _pestana(
        client, getattr(e, quien), e, "BV-2004", tomar=concepto.pk, en=_clave_de_la_linea(e, 5)
    )

    assert "data-confirmar-sku" not in html
    assert "data-par" in _pares(html)


def test_beto_que_no_liga_en_torre_arce_recibe_403_al_tomar_y_nada_cambia(client, e):
    client.force_login(e.beto)
    respuesta = client.post(
        reverse("compras:tomar_sku", args=[e["PE-412"].pk]),
        {"insumo": _clave_de_la_linea(e, 5), "sku": "PEG-1L", "volver": "bandeja"},
    )

    assert respuesta.status_code == 403
    assert _sku(e, 5) == {""}


# ───── La respuesta parcial de las casillas trae los «Tomar» con la selección de ahora ─────


def _parcial(client, quien, e: Encinal, *marcadas: str) -> str:
    client.force_login(quien)
    respuesta = client.get(
        reverse("compras:marcadas_al_ligar", args=[e["PE-412"].pk]),
        {"volver": "bandeja", "marcada": [e[f].pk for f in marcadas], "barra": "desplegada"},
        headers={"HX-Request": "true"},
    )
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def test_al_marcar_la_respuesta_parcial_trae_tomar_con_las_marcadas_de_ahora(client, e):
    html = _parcial(client, e.tomas, e, "BV-2004", "BV-2006")

    consulta = parse_qs(urlsplit(_href(_par(html, 5, "BV-2004"), "[data-tomar-sku]")).query)
    assert sorted(consulta["marcada"]) == sorted([str(e["BV-2004"].pk), str(e["BV-2006"].pk)])
    assert consulta["barra"] == ["desplegada"]
    assert "data-confirmar-sku" not in html


def test_la_respuesta_parcial_no_le_trae_tomar_a_ines(client, e):
    html = _parcial(client, e.ines, e, "BV-2004")

    assert "data-tomar-sku" not in html
    # Control: los pares sí.
    assert "PEGAMENTO P/PVC 1LT" in texto(_par(html, 5, "BV-2004"))

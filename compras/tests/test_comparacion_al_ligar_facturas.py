"""La tabla de la comparación por línea en «Ligar facturas al pedido» (ticket #143 de la spec
#129): cada concepto de las marcadas junto a su línea, con por qué se formó la pareja y su marca, y
de cada línea «ya facturado · esta factura · queda»; lo que se ve de la tabla según lo marcado y lo
desplegado, con «Ver las N líneas del pedido»; «no viene en esta factura», «no se sabe cuánto
queda», el aviso único y, al pie, lo que no está en el pedido. La pantalla solo pinta lo que
devuelve `compras.comparacion_por_linea`. La respuesta parcial de las casillas trae la misma tabla.
Los datos son los del ticket (`compras.tests.comparacion_al_ligar`).

Lo que pasa en el navegador está en `test_comparacion_al_ligar_facturas_en_navegador.py`."""

import re
from decimal import Decimal as D
from urllib.parse import parse_qs, urlsplit

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from compras.tests.comparacion_al_ligar import LINEAS, caso
from compras.tests.facturas_con_conceptos import Concepto, Linea, en_la_app
from cuentas.tests.montos import muestra_monto
from tests.elementos import elemento, elementos, etiqueta, texto, texto_corrido
from tests.envio import PROTEGIDO, como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

NO_VIENE = "no viene en esta factura"
NO_SE_SABE = "no se sabe cuánto queda"


@pytest.fixture
def c():
    return caso()


def _seleccion(marcadas=(), desplegadas=(), todas=False) -> dict:
    seleccion = {"marcada": [f.pk for f in marcadas], "desplegada": [f.pk for f in desplegadas]}
    if todas:
        seleccion["lineas"] = "todas"
    return seleccion


def _respuesta(client, quien, pedido, marcadas=(), desplegadas=(), todas=False):
    client.force_login(quien)
    return client.get(
        reverse("compras:ligar_facturas", args=[pedido.pk]),
        _seleccion(marcadas, desplegadas, todas),
    )


def _parcial_de(client, quien, pedido, marcadas=(), desplegadas=(), todas=False):
    """La respuesta parcial de las casillas, como la pide htmx."""
    client.force_login(quien)
    return client.get(
        reverse("compras:marcadas_al_ligar", args=[pedido.pk]),
        _seleccion(marcadas, desplegadas, todas),
        headers={"HX-Request": "true"},
    )


def _html(respuesta) -> str:
    assert respuesta.status_code == 200, respuesta.status_code
    return respuesta.content.decode()


def _abrir(client, c, *, quien=None, marcadas=(), desplegadas=(), todas=False) -> str:
    return _html(_respuesta(client, quien or c.marta, c.pe412, marcadas, desplegadas, todas))


def _parcial(client, c, *, marcadas=(), desplegadas=(), todas=False) -> str:
    return _html(_parcial_de(client, c.marta, c.pe412, marcadas, desplegadas, todas))


def _tabla(html: str) -> str:
    return elemento(html, "[data-lineas]")


def _filas(html: str) -> list[str]:
    return elementos(_tabla(html), "[data-linea]")


def _fila(html: str, n: int) -> str:
    """La fila de la línea `n` (desde 1)."""
    return _filas(html)[n - 1]


def _a_la_vista(html: str) -> list[int]:
    """Los números de las líneas que se ven (las que no van ocultas)."""
    return [
        n
        for n, fila in enumerate(_filas(html), start=1)
        if " hidden" not in etiqueta(fila, "[data-linea]")
    ]


def _cifras(fila: str) -> str:
    """«ya facturado … · esta factura … · queda …»."""
    return texto_corrido(elemento(fila, "[data-cifras]"))


def _pesos(fila: str, cual: str) -> str | None:
    """Los pesos de «ya» (ya facturado), «esta» (esta factura) o «queda», o None si no llegan."""
    hallados = elementos(elemento(fila, f"[data-cifra={cual}]"), "[data-pesos]")
    return texto(hallados[0]) if hallados else None


def _cantidad(fila: str, cual: str) -> str | None:
    hallados = elementos(elemento(fila, f"[data-cifra={cual}]"), "[data-cantidad]")
    return texto(hallados[0]) if hallados else None


def _del_concepto(concepto: str, dato: str) -> str | None:
    hallados = elementos(concepto, f"[data-del-concepto={dato}]")
    return texto(hallados[0]) if hallados else None


def _conceptos(fila: str) -> list[tuple[str | None, ...]]:
    """Los conceptos de la factura junto a la línea: folio, descripción, por qué y marca."""
    return [
        tuple(_del_concepto(k, d) for d in ("folio", "descripcion", "por_que", "marca"))
        for k in elementos(fila, "[data-concepto-de-la-linea]")
    ]


def _dice(fila: str, marca: str) -> str | None:
    hallados = elementos(fila, f"[{marca}]")
    return texto(hallados[0]) if hallados else None


def _no_vienen(html: str) -> list[int]:
    """Las líneas a la vista que dicen «no viene en esta factura»."""
    return [n for n in _a_la_vista(html) if _dice(_fila(html, n), "data-no-viene") == NO_VIENE]


# Cada concepto de las marcadas, junto a su línea; y de cada línea, ya facturado · esta factura ·
# queda.


def test_l1_lleva_el_tubo_de_f2_por_precio_con_falta(client, c):
    html = _abrir(client, c, marcadas=[c.f2, c.f4])

    l1 = _fila(html, 1)
    assert _conceptos(l1) == [("BV-1302", 'Tubo PVC 4"', "por precio", "falta")]
    assert _cifras(l1) == (
        "ya facturado 0 pza, $0.00 · esta factura 10 pza, $3,920.00 · queda 6 pza, $2,352.00"
    )


def test_l2_lleva_los_codos_de_f2_por_importe_con_dos_cantidades(client, c):
    html = _abrir(client, c, marcadas=[c.f2, c.f4])

    l2 = _fila(html, 2)
    assert _conceptos(l2) == [("BV-1302", 'Codos y coples 4"', "por importe", "dos cantidades")]
    assert _cifras(l2) == "ya facturado $0.00 · esta factura $2,000.00 · queda $0.00"
    dos = _dice(l2, "data-dos-cantidades")
    assert "1 lote" in dos and "40 pz" in dos


def test_l3_suma_los_cuatro_conceptos_de_f4(client, c):
    html = _abrir(client, c, marcadas=[c.f2, c.f4])

    l3 = _fila(html, 3)
    assert _conceptos(l3) == [("BV-1304", "Cemento gris 50 kg", "por precio", "igual")] * 4
    assert _dice(l3, "data-en-conceptos") == "188 de 188, en 4 conceptos"
    assert _dice(l3, "data-marca-de-la-linea") == "igual"
    assert (_pesos(l3, "ya"), _pesos(l3, "esta"), _pesos(l3, "queda")) == (
        "$0.00",
        "$43,240.00",
        "$0.00",
    )
    assert (_cantidad(l3, "ya"), _cantidad(l3, "esta"), _cantidad(l3, "queda")) == (
        "0 bulto",
        "188 bulto",
        "0 bulto",
    )


def test_el_de_cuanto_es_lo_que_le_quedaba_tras_las_ligadas(client, c):
    """Con 100 bultos ya facturados por una ligada, los 188 de F4 van contra los 88 que quedaban."""
    cemento = Concepto("Cemento gris 50 kg", "100", "230.00", "bulto")
    c.e.ligar(c.e.factura("BV-1285", cemento, emitida=en_la_app(1)), c.pe412, el=en_la_app(2))

    html = _abrir(client, c, marcadas=[c.f4])

    l3 = _fila(html, 3)
    assert _dice(l3, "data-en-conceptos") == "188 de 88, en 4 conceptos"
    assert (_cantidad(l3, "ya"), _cantidad(l3, "queda")) == ("100 bulto", "-100 bulto")


def test_el_empate_no_cuenta_entre_los_conceptos_que_recibe_la_linea(client, c):
    """L4 recibe el alambre de BV-1305 y, junto, el concepto en empate de BV-1306: recibe uno."""
    html = _abrir(client, c, marcadas=[c.bv1306(), c.bv1305()])

    l4 = _fila(html, 4)
    assert [folio for folio, *_ in _conceptos(l4)] == ["BV-1305", "BV-1306"]
    assert _dice(l4, "data-en-conceptos") is None


def test_una_linea_con_un_solo_concepto_no_dice_en_cuantos(client, c):
    html = _abrir(client, c, marcadas=[c.f2, c.f4])

    assert _dice(_fila(html, 1), "data-en-conceptos") is None
    assert _dice(_fila(html, 3), "data-en-conceptos")  # control


def test_la_ligada_sin_linea_no_aporta_al_ya_facturado(client, c):
    html = _abrir(client, c, marcadas=[c.f2, c.f4])

    assert _pesos(_fila(html, 1), "ya") == "$0.00"  # y no $6,560.00
    assert "$6,560.00" not in _tabla(html)


def test_el_empate_de_una_marcada_dice_sus_lineas_y_no_suma(client, c):
    bv1306 = c.bv1306()

    html = _abrir(client, c, marcadas=[bv1306])

    for n in (4, 5):
        fila = _fila(html, n)
        assert _conceptos(fila) == [
            ("BV-1306", "Material varios", None, "puede ser de la línea 4 o de la 5")
        ]
        assert _pesos(fila, "esta") == "$0.00"


# «Esta factura» suma solo las marcadas; la desplegada sin marcar muestra en su cuerpo su
# comparación sola contra las ligadas.


def _sola(html: str, factura) -> str:
    return elemento(elemento(html, f"[data-candidata={factura.pk}]"), "[data-comparacion-sola]")


def _conceptos_solos(sola: str) -> list[tuple[str | None, ...]]:
    return [
        tuple(_del_concepto(k, d) for d in ("descripcion", "linea", "por_que", "marca"))
        for k in elementos(sola, "[data-concepto-solo]")
    ]


def _no_estan(html: str) -> list[tuple[str | None, ...]]:
    """Los conceptos al pie que no están en el pedido: folio, descripción, importe y marca; vacío
    si no sale el pie."""
    pie = elementos(_tabla(html), "[data-no-estan]")
    if not pie:
        return []
    return [
        tuple(_del_concepto(k, d) for d in ("folio", "descripcion", "importe", "marca"))
        for k in elementos(pie[0], "[data-no-esta]")
    ]


def _suma_de_los_que_no_estan(html: str) -> tuple[str, str]:
    pie = elemento(_tabla(html), "[data-no-estan]")
    return tuple(
        texto(elemento(pie, f"[data-suma-de-los-que-no-estan={d}]")) for d in ("sin_iva", "con_iva")
    )


def test_esta_factura_suma_solo_las_marcadas(client, c):
    html = _abrir(client, c, marcadas=[c.f2], desplegadas=[c.f3])

    l2 = _fila(html, 2)
    assert _pesos(l2, "esta") == "$2,000.00"  # solo de F2, y no $4,000.00
    assert [folio for folio, *_ in _conceptos(l2)] == ["BV-1302"]


def test_la_desplegada_sin_marcar_muestra_su_comparacion_sola(client, c):
    html = _abrir(client, c, marcadas=[c.f2], desplegadas=[c.f3])

    sola = _sola(html, c.f3)
    assert _conceptos_solos(sola) == [
        ('Codos y coples 4"', "con la línea 2", "por importe", "dos cantidades"),
        ("Flete", None, None, "no está en el pedido"),
    ]
    [l2] = elementos(sola, "[data-linea-sola]")
    assert "Codo PVC 90° 4 pulg" in texto(l2)
    assert _cifras(l2) == "ya facturado $0.00 · esta factura $2,000.00 · queda $0.00"


def test_lo_de_la_desplegada_sin_marcar_no_entra_al_pie(client, c):
    html = _abrir(client, c, marcadas=[c.f2], desplegadas=[c.f3])

    assert _no_estan(html) == []
    assert "Flete" not in _tabla(html)
    # Control: con F2 y F3 marcadas, el pie sí lista los conceptos de F3.
    assert _no_estan(_abrir(client, c, marcadas=[c.f2, c.f3]))


def test_la_marcada_desplegada_no_trae_su_comparacion_sola(client, c):
    html = _abrir(client, c, marcadas=[c.f2], desplegadas=[c.f2, c.f3])

    candidata = elemento(html, f"[data-candidata={c.f2.pk}]")
    assert elementos(candidata, "[data-cuerpo]")  # sí va desplegada
    assert not elementos(candidata, "[data-comparacion-sola]")
    assert _sola(html, c.f3)  # control: la desplegada sin marcar sí


# Las marcadas se suman en orden de su fecha de emisión; sus conceptos sin línea salen al pie.


def test_f2_y_f3_marcadas_f3_no_encuentra_linea(client, c):
    html = _abrir(client, c, marcadas=[c.f3, c.f2])

    assert _pesos(_fila(html, 2), "esta") == "$2,000.00"
    assert [folio for folio, *_ in _conceptos(_fila(html, 2))] == ["BV-1302"]
    assert _no_estan(html) == [
        ("BV-1303", 'Codos y coples 4"', "$2,000.00", "no está en el pedido"),
        ("BV-1303", "Flete", "$350.00", "no está en el pedido"),
    ]
    assert _suma_de_los_que_no_estan(html) == ("$2,350.00", "$2,726.00")


def test_solo_f3_marcada_sus_codos_van_con_l2(client, c):
    html = _abrir(client, c, marcadas=[c.f3])

    l2 = _fila(html, 2)
    assert _conceptos(l2) == [("BV-1303", 'Codos y coples 4"', "por importe", "dos cantidades")]
    assert _pesos(l2, "esta") == "$2,000.00"
    assert _no_estan(html) == [("BV-1303", "Flete", "$350.00", "no está en el pedido")]
    assert _suma_de_los_que_no_estan(html) == ("$350.00", "$406.00")


def test_solo_f2_marcada_ningun_concepto_al_pie(client, c):
    assert _no_estan(_abrir(client, c, marcadas=[c.f2])) == []
    assert _no_estan(_abrir(client, c, marcadas=[c.f3]))  # control


def test_una_marcada_en_otra_moneda_no_entra_a_la_tabla(client, c):
    con_la_de_usd = _abrir(client, c, marcadas=[c.f4, c.bv1340])
    sola = _abrir(client, c, marcadas=[c.f4])

    for html in (con_la_de_usd, sola):
        assert _a_la_vista(html) == [3]
        assert texto(elemento(_tabla(html), "[data-ver-todas]")) == "Ver las 12 líneas del pedido"
        assert _conceptos(_fila(html, 2)) == []
        assert _no_estan(html) == []
    assert [_cifras(f) for f in _filas(con_la_de_usd)] == [_cifras(f) for f in _filas(sola)]
    assert "BV-1340" not in _tabla(con_la_de_usd)


def test_la_marcada_que_ya_no_se_liga_no_entra_a_la_tabla(client, c):
    """F2, cancelada en el SAT, se queda marcada con su motivo, pero no suma en la tabla."""
    c.e.cancelar_en_el_sat(c.f2)

    html = _abrir(client, c, marcadas=[c.f2, c.f4])

    assert elementos(elemento(html, f"[data-candidata={c.f2.pk}]"), "[data-ya-no-se-liga]")
    assert _a_la_vista(html) == [3]
    assert _conceptos(_fila(html, 1)) == []
    assert _conceptos(_fila(html, 3))  # control: F4 sí entra
    # La liga a todas las líneas conserva la selección entera.
    ver_todas = etiqueta(_tabla(html), "[data-ver-todas]")
    assert f"marcada={c.f2.pk}" in ver_todas


def _lo_marcado(html: str) -> tuple[str, str]:
    """El renglón de la falta por facturar de la suma de lo marcado y el texto del botón."""
    falta = elemento(elemento(html, "[data-suma]"), "[data-renglon=falta]")
    return texto(falta), texto(elemento(html, "[data-ligar-marcadas]"))


def test_la_marcada_que_ya_no_se_liga_no_entra_a_la_suma_ni_al_boton(client, c):
    """F2 ($6,867.20 con IVA) y F4 ($50,158.40), contra una falta de $67,688.32. Cancelada F2 en
    el SAT, sigue marcada, pero ni la suma ni el botón la cuentan: son los de F4 sola."""
    las_dos = _lo_marcado(_abrir(client, c, marcadas=[c.f2, c.f4]))
    assert las_dos == ("falta por facturar $10,662.72", "Ligar 2 facturas")  # control
    c.e.cancelar_en_el_sat(c.f2)

    html = _abrir(client, c, marcadas=[c.f2, c.f4])

    assert " checked" in etiqueta(elemento(html, f"[data-candidata={c.f2.pk}]"), "[data-casilla]")
    assert _lo_marcado(html) == ("falta por facturar $17,529.92", "Ligar 1 factura")
    assert _lo_marcado(html) == _lo_marcado(_abrir(client, c, marcadas=[c.f4]))


def test_la_marcada_que_ya_no_se_liga_sigue_marcada_al_tocar_otra_casilla(client, c):
    """Con F2 cancelada y marcada, Marta marca F4: la respuesta parcial no suma ni compara a F2,
    como la pantalla, y la dirección que deja la conserva. Al recargar sigue en su lugar, marcada y
    con su motivo."""
    c.e.cancelar_en_el_sat(c.f2)

    respuesta = _parcial_de(client, c.marta, c.pe412, marcadas=[c.f2, c.f4])

    parcial = _html(respuesta)
    assert _lo_marcado(parcial) == ("falta por facturar $17,529.92", "Ligar 1 factura")
    assert _a_la_vista(parcial) == [3]
    assert _conceptos(_fila(parcial, 1)) == []
    assert _conceptos(_fila(parcial, 3))  # control: F4 sí entra
    direccion = respuesta.headers["HX-Replace-Url"]
    assert parse_qs(urlsplit(direccion).query) == {"marcada": [str(c.f2.pk), str(c.f4.pk)]}
    # Las ligas que la respuesta repinta llevan la misma selección.
    assert f"marcada={c.f2.pk}" in _desplegar(parcial, c.f3)
    assert f"marcada={c.f2.pk}" in etiqueta(_tabla(parcial), "[data-ver-todas]")
    recargada = elemento(_html(client.get(direccion)), f"[data-candidata={c.f2.pk}]")
    assert " checked" in etiqueta(recargada, "[data-casilla]")
    assert texto(elemento(recargada, "[data-ya-no-se-liga]")) == (
        "La factura BV-1302 está cancelada en el SAT: ya no se liga."
    )


def test_la_cancelada_que_se_desmarca_sale_de_la_direccion(client, c):
    """Control de la anterior: solo se conserva la que sigue marcada."""
    c.e.cancelar_en_el_sat(c.f2)

    respuesta = _parcial_de(client, c.marta, c.pe412, marcadas=[c.f4], desplegadas=[c.f2])

    assert parse_qs(urlsplit(respuesta.headers["HX-Replace-Url"]).query) == {
        "marcada": [str(c.f4.pk)]
    }


# Qué líneas se ven: las que tocan las marcadas o las desplegadas, o todas.


def test_con_f4_marcada_se_ve_solo_l3(client, c):
    html = _abrir(client, c, marcadas=[c.f4])

    assert _a_la_vista(html) == [3]
    assert texto(elemento(_tabla(html), "[data-ver-todas]")) == "Ver las 12 líneas del pedido"
    assert _no_vienen(html) == []
    assert len(_filas(html)) == 12  # la plantilla pinta todas: el recorte es de visibilidad


def test_ver_las_12_lineas_enseña_todas_y_dice_no_viene(client, c):
    html = _abrir(client, c, marcadas=[c.f4])
    ver_todas = re.search(r'href="([^"]*)"', etiqueta(_tabla(html), "[data-ver-todas]"))[1]

    todas = _html(client.get(ver_todas.replace("&amp;", "&")))

    assert _a_la_vista(todas) == list(range(1, 13))
    assert _no_vienen(todas) == [1, 2, *range(4, 13)]
    l2 = _fila(todas, 2)
    assert (_cantidad(l2, "queda"), _pesos(l2, "queda")) == ("40 pz", "$2,000.00")
    assert not elementos(_tabla(todas), "[data-ver-todas]")
    assert _conceptos(_fila(todas, 3))  # sigue con F4 marcada


def test_la_desplegada_sin_marcar_enseña_sus_lineas(client, c):
    html = _abrir(client, c, marcadas=[c.f4], desplegadas=[c.f2])

    assert _a_la_vista(html) == [1, 2, 3]
    assert elementos(_tabla(html), "[data-ver-todas]")
    assert _no_vienen(html) == []  # no se ven todas
    # Cada fila lleva los pk de las que la tocan.
    assert etiqueta(_fila(html, 1), "[data-linea]").count(f'data-tocan="{c.f2.pk}"') == 1
    assert f'data-tocan="{c.f4.pk}"' in etiqueta(_fila(html, 3), "[data-linea]")


def test_con_f2_marcada_y_todas_a_la_vista_l1_y_l2_no_dicen_no_viene(client, c):
    html = _abrir(client, c, marcadas=[c.f2], todas=True)

    assert 1 not in _no_vienen(html) and 2 not in _no_vienen(html)
    assert (_cantidad(_fila(html, 1), "queda"), _pesos(_fila(html, 1), "queda")) == (
        "6 pza",
        "$2,352.00",
    )
    assert 3 in _no_vienen(html)
    l3 = _fila(html, 3)
    assert (_cantidad(l3, "queda"), _pesos(l3, "queda")) == ("188 bulto", "$43,240.00")


def test_con_el_empate_de_una_marcada_se_ven_sus_dos_lineas(client, c):
    assert _a_la_vista(_abrir(client, c, marcadas=[c.bv1306()])) == [4, 5]


def test_sin_nada_marcado_ni_desplegado_se_ven_todas_y_ninguna_viene(client, c):
    html = _abrir(client, c)

    assert _a_la_vista(html) == list(range(1, 13))
    assert not elementos(_tabla(html), "[data-ver-todas]")
    assert _no_vienen(html) == list(range(1, 13))
    for n, cantidad, pesos in (
        (1, "16 pza", "$6,272.00"),
        (5, "10 pz", "$1,800.00"),
        (6, "10 pz", "$1,100.00"),
    ):
        assert (_cantidad(_fila(html, n), "queda"), _pesos(_fila(html, n), "queda")) == (
            cantidad,
            pesos,
        )


def _ya_y_queda(fila: str) -> tuple[str, str]:
    return (
        texto_corrido(elemento(fila, "[data-cifra=ya]")),
        texto_corrido(elemento(fila, "[data-cifra=queda]")),
    )


def test_el_borde_de_la_tolerancia_de_un_peso(client, c):
    c.bv1286()

    html = _abrir(client, c)

    assert _ya_y_queda(_fila(html, 5)) == ("ya facturado 10 pz, $1,800.00", "queda 0 pz, $0.00")
    assert _ya_y_queda(_fila(html, 2)) == (
        "ya facturado 39.98 pz, $1,999.00",
        "queda 0.02 pz, $1.00",
    )
    assert _ya_y_queda(_fila(html, 6)) == ("ya facturado 9 pz, $990.00", "queda 1 pz, $110.00")
    assert _no_vienen(html) == [1, 3, 4, *range(6, 13)]  # 10: ni L2 ni L5


def test_el_valor_de_al_lado_de_la_tolerancia(client, c):
    c.bv1286(codos="39.9798")

    html = _abrir(client, c)

    assert texto_corrido(elemento(_fila(html, 2), "[data-cifra=queda]")) == "queda 0.0202 pz, $1.01"
    assert _no_vienen(html) == [1, 2, 3, 4, *range(6, 13)]  # 11


def test_la_tolerancia_con_f4_marcada_y_todas_a_la_vista(client, c):
    c.bv1286()

    html = _abrir(client, c, marcadas=[c.f4], todas=True)

    assert _no_vienen(html) == [1, 4, *range(6, 13)]  # ni L3, ni L5, ni L2; L6 sí


# «No se sabe cuánto queda»: las líneas de un empate de una ligada.


def test_las_lineas_del_empate_de_una_ligada_se_ven_siempre(client, c):
    c.bv1287()

    html = _abrir(client, c, marcadas=[c.f4])

    assert _a_la_vista(html) == [3, 4, 5]
    assert elementos(_tabla(html), "[data-ver-todas]")
    assert [_dice(_fila(html, n), "data-no-se-sabe") for n in (4, 5)] == [NO_SE_SABE] * 2


def test_las_lineas_del_empate_de_una_ligada_no_dicen_no_viene(client, c):
    c.bv1287()

    html = _abrir(client, c)

    assert _a_la_vista(html) == list(range(1, 13))
    for n in (4, 5):
        assert _dice(_fila(html, n), "data-no-se-sabe") == NO_SE_SABE
        assert _dice(_fila(html, n), "data-no-viene") is None
    assert _dice(_fila(html, 6), "data-no-viene") == NO_VIENE  # control


def test_un_concepto_que_cae_en_una_linea_del_empate_no_se_puede_comparar(client, c):
    c.bv1287()
    bv1305 = c.bv1305()

    html = _abrir(client, c, marcadas=[bv1305])

    assert _conceptos(_fila(html, 4)) == [
        ("BV-1305", "Alambre recocido", "por precio", "no se puede comparar")
    ]


def test_sin_el_empate_de_una_ligada_ninguna_linea_dice_no_se_sabe(client, c):
    html = _abrir(client, c, marcadas=[c.f4])

    assert _a_la_vista(html) == [3]
    assert not elementos(_tabla(html), "[data-no-se-sabe]")


# El aviso único, sobre la tabla.


def _aviso(html: str) -> str | None:
    avisos = elementos(_tabla(html), "[data-sin-linea-en-las-ligadas]")
    assert len(avisos) <= 1
    return texto(avisos[0]) if avisos else None


UN_CONCEPTO = "1 concepto de las facturas ligadas no encontró línea: lo que queda puede ser menos"
DOS_CONCEPTOS = (
    "2 conceptos de las facturas ligadas no encontraron línea: lo que queda puede ser menos"
)


def test_el_aviso_unico_va_sobre_la_tabla(client, c):
    for html in (_abrir(client, c), _abrir(client, c, marcadas=[c.f4])):
        assert _aviso(html) == UN_CONCEPTO
        tabla = _tabla(html)
        assert tabla.index("data-sin-linea-en-las-ligadas") < tabla.index("<table")


def test_el_aviso_es_uno_solo_para_todas_las_ligadas(client, c):
    c.bv1289()

    assert _aviso(_abrir(client, c)) == DOS_CONCEPTOS


def test_sin_ligadas_sin_linea_no_hay_aviso(client, c):
    assert _aviso(_abrir(client, c)) == UN_CONCEPTO  # control: con BV-1288 ligada
    c.desligar_la_bv1288()

    assert _aviso(_abrir(client, c)) is None


def test_el_concepto_de_una_ligada_en_empate_no_cuenta_en_el_aviso(client, c):
    c.bv1287()

    html = _abrir(client, c)

    assert _aviso(html) == UN_CONCEPTO  # y no «2 conceptos»
    assert [_dice(_fila(html, n), "data-no-se-sabe") for n in (4, 5)] == [NO_SE_SABE] * 2


def test_con_solo_el_empate_de_una_ligada_no_hay_aviso(client, c):
    c.bv1287()
    c.desligar_la_bv1288()

    html = _abrir(client, c)

    assert _aviso(html) is None
    assert [_dice(_fila(html, n), "data-no-se-sabe") for n in (4, 5)] == [NO_SE_SABE] * 2


def test_cuentan_los_dos_sin_linea_y_no_el_del_empate(client, c):
    c.bv1287()
    c.bv1289()

    assert _aviso(_abrir(client, c)) == DOS_CONCEPTOS


# La respuesta parcial de las casillas trae la tabla, con todas las marcadas juntas.


def test_al_marcar_f4_la_respuesta_parcial_trae_la_tabla(client, c):
    parcial = _parcial(client, c, marcadas=[c.f4])

    assert _dice(_fila(parcial, 3), "data-en-conceptos") == "188 de 188, en 4 conceptos"
    assert _a_la_vista(parcial) == [3]
    assert texto(elemento(_tabla(parcial), "[data-ver-todas]")) == "Ver las 12 líneas del pedido"
    # Llega fuera de su lugar: reemplaza la tabla de la pantalla.
    assert 'hx-swap-oob="true"' in etiqueta(parcial, "[data-lineas]")
    assert 'id="lineas-del-pedido"' in etiqueta(parcial, "[data-lineas]")
    assert 'id="lineas-del-pedido"' in etiqueta(_abrir(client, c), "[data-lineas]")


def test_al_marcar_despues_f2_la_respuesta_parcial_trae_l1_l2_y_l3(client, c):
    parcial = _parcial(client, c, marcadas=[c.f4, c.f2])

    assert _a_la_vista(parcial) == [1, 2, 3]
    assert _cifras(_fila(parcial, 1)) == (
        "ya facturado 0 pza, $0.00 · esta factura 10 pza, $3,920.00 · queda 6 pza, $2,352.00"
    )
    assert _conceptos(_fila(parcial, 2)) == [
        ("BV-1302", 'Codos y coples 4"', "por importe", "dos cantidades")
    ]
    assert _cifras(_fila(parcial, 2)) == "ya facturado $0.00 · esta factura $2,000.00 · queda $0.00"
    assert _dice(_fila(parcial, 3), "data-en-conceptos") == "188 de 188, en 4 conceptos"


def test_al_desmarcar_las_dos_la_respuesta_parcial_trae_las_12(client, c):
    parcial = _parcial(client, c)

    assert _a_la_vista(parcial) == list(range(1, 13))
    assert _no_vienen(parcial) == list(range(1, 13))


def test_la_respuesta_parcial_y_comparar_las_marcadas_dicen_lo_mismo(client, c):
    parcial = _parcial(client, c, marcadas=[c.f2, c.f3])
    pagina = _abrir(client, c, marcadas=[c.f2, c.f3])

    for html in (parcial, pagina):
        assert _pesos(_fila(html, 2), "esta") == "$2,000.00"
        assert _suma_de_los_que_no_estan(html) == ("$2,350.00", "$2,726.00")
    assert texto(_tabla(parcial)) == texto(_tabla(pagina))


def test_la_respuesta_parcial_trae_las_ligas_de_desplegar_con_las_marcadas_de_ahora(client, c):
    """La pantalla se abrió sin nada marcado; tras marcar F4, la liga que despliega F2 lleva a F4
    marcada, y no la selección de cuando se abrió."""
    parcial = _parcial(client, c, marcadas=[c.f4])

    href = _desplegar(parcial, c.f2)
    assert f"marcada={c.f4.pk}" in href and f"desplegada={c.f2.pk}" in href
    assert not elementos(parcial, "[data-candidata]")  # control: no trae las filas


def test_cada_liga_de_desplegar_de_la_respuesta_parcial_tiene_donde_caer(client, c):
    """La respuesta parcial manda la liga de cada candidata a su lugar (`#desplegar-<pk>`), del
    que htmx cambia solo lo de dentro. La pantalla pinta ese lugar en todas, también en la que
    llegó marcada, que no se pliega: ahí va vacío y oculto, y oculto se queda. En el navegador:
    `test_comparacion_al_ligar_facturas_en_navegador.py`."""
    pagina = _abrir(client, c, marcadas=[c.f4])
    parcial = _parcial(client, c, marcadas=[c.f4, c.f2])

    mandadas = re.findall(r'<span id="(desplegar-\d+)" hx-swap-oob="innerHTML">', parcial)
    assert f"desplegar-{c.f2.pk}" in mandadas and f"desplegar-{c.f4.pk}" in mandadas
    for lugar in mandadas:
        assert len(elementos(pagina, f"#{lugar}")) == 1, lugar
    # La que llegó marcada: su lugar, oculto y sin liga. Control: el de F2, a la vista y con ella.
    de_f4 = elemento(pagina, f"#desplegar-{c.f4.pk}")
    assert " hidden" in etiqueta(pagina, f"#desplegar-{c.f4.pk}")
    assert not elementos(de_f4, "[data-desplegar]")
    assert " hidden" not in etiqueta(pagina, f"#desplegar-{c.f2.pk}")
    assert elementos(elemento(pagina, f"#desplegar-{c.f2.pk}"), "[data-desplegar]")


# Con todas las líneas a la vista, la selección que viaja lleva `lineas=todas`: marcar una casilla,
# desplegar una candidata o un rechazo de ligar no vuelven a plegar la tabla.


def _piden_las_casillas(html: str) -> dict[str, list[str]]:
    """Lo que el formulario de las casillas manda en su petición parcial: de sus campos, solo los
    que nombra `hx-params`."""
    nombrados = re.search(r'hx-params="([^"]*)"', etiqueta(html, "[data-seleccion]"))[1].split(",")
    manda = como_datos(lo_que_manda(html, "[data-seleccion]"))
    return {nombre: manda[nombre] for nombre in nombrados if nombre in manda}


def test_con_las_12_a_la_vista_marcar_otra_casilla_no_pliega_la_tabla(client, c):
    pagina = _abrir(client, c, marcadas=[c.f4], todas=True)
    assert _a_la_vista(pagina) == list(range(1, 13))  # control
    piden = _piden_las_casillas(pagina)
    # Los tokens y la huella del formulario no viajan en la dirección de la petición parcial.
    assert piden == {"marcada": [str(c.f4.pk)], "lineas": ["todas"]}

    respuesta = client.get(
        reverse("compras:marcadas_al_ligar", args=[c.pe412.pk]),
        piden | {"marcada": [c.f4.pk, c.f2.pk]},  # se marca F2
        headers={"HX-Request": "true"},
    )

    assert _a_la_vista(_html(respuesta)) == list(range(1, 13))
    assert "lineas=todas" in respuesta.headers["HX-Replace-Url"]
    # Control: sin «Ver las 12 líneas del pedido», la misma selección deja solo las que toca.
    plegada = _abrir(client, c, marcadas=[c.f4])
    assert "lineas" not in _piden_las_casillas(plegada)
    assert _a_la_vista(_parcial(client, c, marcadas=[c.f4, c.f2])) == [1, 2, 3]


def _desplegar(html: str, factura) -> str:
    """A dónde lleva la liga que despliega o pliega a `factura`."""
    liga = etiqueta(elemento(html, f"#desplegar-{factura.pk}"), "[data-desplegar]")
    return re.search(r'href="([^"]*)"', liga)[1].replace("&amp;", "&")


def test_con_las_12_a_la_vista_desplegar_una_candidata_no_pliega_la_tabla(client, c):
    pagina = _abrir(client, c, marcadas=[c.f4], todas=True)
    parcial = _parcial(client, c, marcadas=[c.f4], todas=True)

    for html in (pagina, parcial):
        desplegada = _html(client.get(_desplegar(html, c.f2)))
        assert _a_la_vista(desplegada) == list(range(1, 13))
        assert elementos(elemento(desplegada, f"[data-candidata={c.f2.pk}]"), "[data-cuerpo]")
    # Control: sin «todas», desplegar F2 deja las que tocan F4 y F2.
    plegada = _html(client.get(_desplegar(_abrir(client, c, marcadas=[c.f4]), c.f2)))
    assert _a_la_vista(plegada) == [1, 2, 3]


def test_con_las_12_a_la_vista_un_rechazo_de_ligar_no_pliega_la_tabla(client, c):
    """El envío de ligar sale del mismo formulario: lleva `lineas=todas`, y la pantalla que
    vuelve con el rechazo (aquí, sin la huella de las cifras) sigue con todas a la vista."""
    for todas, a_la_vista in ((True, list(range(1, 13))), (False, [3])):
        pantalla = _abrir(client, c, marcadas=[c.f4], todas=todas)
        envio = como_datos(lo_que_manda(pantalla, PROTEGIDO, "[data-ligar-marcadas]"))
        del envio["huella"]

        rechazo = client.post(reverse("compras:ligar_facturas", args=[c.pe412.pk]), envio)

        assert _a_la_vista(_html(rechazo)) == a_la_vista, todas
        assert ("lineas" in _piden_las_casillas(_html(rechazo))) is todas


# Las cifras en pesos de la comparación, solo a quien ve costos en la obra del pedido.


def test_lo_que_queda_de_l1_solo_le_llega_a_quien_ve_costos(client, c):
    de_marta = _respuesta(client, c.marta, c.pe412, [c.f2])
    parcial_de_marta = _parcial_de(client, c.marta, c.pe412, [c.f2])
    de_ines = _respuesta(client, c.ines, c.pe412, [c.f2])
    parcial_de_ines = _parcial_de(client, c.ines, c.pe412, [c.f2])

    monto = D("2352.00")
    assert muestra_monto(de_marta, monto) and muestra_monto(parcial_de_marta, monto)
    assert de_ines.status_code == 200
    assert not muestra_monto(de_ines, monto)
    assert not muestra_monto(parcial_de_ines, monto)


def test_contabilidad_no_recibe_candidatas_y_si_lo_que_queda_contra_las_ligadas(client, c):
    de_ruben = _respuesta(client, c.ruben, c.pe412, [c.f2])

    assert not muestra_monto(de_ruben, D("2352.00"))
    html = _html(de_ruben)
    assert "BV-1302" not in _tabla(html)
    assert _pesos(_fila(html, 1), "queda") == "$6,272.00"  # control: sí ve costos


def test_la_administradora_ve_la_tabla_sin_las_cifras_en_pesos(client, c):
    html = _abrir(client, c, quien=c.ines, marcadas=[c.f2])

    l1 = _fila(html, 1)
    assert texto(elemento(l1, "[data-de-linea=descripcion]")) == "Tubo PVC sanitario 4 pulg"
    assert _cantidad(l1, "esta") == "10 pza"
    assert _pesos(l1, "esta") is None
    assert texto_corrido(elemento(l1, "[data-cifras]")) == (
        "ya facturado 0 pza · esta factura 10 pza · queda 6 pza"
    )
    # Los conceptos de F2, con sus importes, como en la bandeja de facturas.
    assert [_del_concepto(k, "importe") for k in elementos(l1, "[data-concepto-de-la-linea]")] == [
        "$3,920.00"
    ]
    l2 = _fila(html, 2)
    assert [_del_concepto(k, "importe") for k in elementos(l2, "[data-concepto-de-la-linea]")] == [
        "$2,000.00"
    ]
    con_f4 = _abrir(client, c, quien=c.ines, marcadas=[c.f4])
    assert _dice(_fila(con_f4, 3), "data-en-conceptos") == "188 de 188, en 4 conceptos"


def test_a_la_administradora_no_le_llega_la_suma_de_lo_que_no_esta(client, c):
    de_ines = _abrir(client, c, quien=c.ines, marcadas=[c.f3])
    de_marta = _abrir(client, c, marcadas=[c.f3])

    assert _no_estan(de_ines) == _no_estan(de_marta) != []  # el concepto sí, con su importe
    assert not elementos(de_ines, "[data-suma-de-los-que-no-estan]")
    assert _suma_de_los_que_no_estan(de_marta) == ("$350.00", "$406.00")


# Pintar la pantalla con la tabla y pedir la respuesta parcial no hace crecer las consultas.


def _consultas(client, pedido, quien, marcadas, desplegadas, *, parcial: bool) -> int:
    pedir = _parcial_de if parcial else _respuesta
    with CaptureQueriesContext(connection) as consultas:
        assert pedir(client, quien, pedido, marcadas, desplegadas).status_code == 200
    return len(consultas)


def _mas_candidatas(c, desde: int, hasta: int) -> None:
    for n in range(desde, hasta):
        c.e.factura(f"BV-{2000 + n}", Concepto(f"Tubo {n}", "1", f"{100 + n}.00", "pza"))


@pytest.mark.parametrize("parcial", [False, True], ids=["pantalla", "respuesta parcial"])
def test_con_10_y_con_60_candidatas_las_mismas_consultas(client, c, parcial):
    veintisiete = [Concepto(f"Conexión {n}", "1", f"{10 + n}.00", "pz") for n in range(27)]
    c.e.factura("BV-1999", *veintisiete)
    _mas_candidatas(c, 0, 5)  # 10 candidatas: F2, F3, F4, BV-1340, BV-1999 y cinco más
    seleccion = ([c.f2, c.f4], [c.f3])
    _consultas(client, c.pe412, c.marta, *seleccion, parcial=parcial)  # la primera calienta

    con_10 = _consultas(client, c.pe412, c.marta, *seleccion, parcial=parcial)
    _mas_candidatas(c, 5, 55)
    con_60 = _consultas(client, c.pe412, c.marta, *seleccion, parcial=parcial)

    assert con_10 == con_60
    html = _abrir(client, c, marcadas=[c.f2, c.f4], desplegadas=[c.f3])
    assert len(elementos(html, "[data-candidata]")) == 60  # control: sí llegan las 60
    assert _a_la_vista(html) == [1, 2, 3]


@pytest.mark.parametrize("parcial", [False, True], ids=["pantalla", "respuesta parcial"])
def test_con_12_y_con_100_lineas_las_mismas_consultas(client, c, parcial):
    chico = c.e.pedido(*LINEAS)
    grande = c.e.pedido(
        *LINEAS, *(Linea(f"Artículo {n}", "1", "pz", f"{n}.00") for n in range(1, 89))
    )
    seleccion = ([c.f2, c.f4], [c.f3])
    _consultas(client, chico, c.marta, *seleccion, parcial=parcial)  # la primera calienta

    con_12 = _consultas(client, chico, c.marta, *seleccion, parcial=parcial)
    con_100 = _consultas(client, grande, c.marta, *seleccion, parcial=parcial)

    assert con_12 == con_100
    respuesta = _respuesta(client, c.marta, grande, *seleccion)
    assert len(_filas(_html(respuesta))) == 100  # control

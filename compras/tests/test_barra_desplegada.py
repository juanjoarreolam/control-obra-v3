"""La barra desplegada de «Pedidos por facturar» (ticket #157, spec #150): «Ver comparación»
despliega la barra con los pares de las marcadas, uno por cada concepto que se empareja con una
línea del pedido, solo de las líneas que tocan y en el orden de las líneas. Cada par lleva la línea
(su número, su descripción, su SKU, su cantidad y su precio, lo recibido, lo ya facturado con sus
folios y cómo quedaría con estas), cómo se emparejan (el veredicto con su texto, las casillas de
SKU, cantidad y precio, «se emparejó por …» y la nota del IVA) y el concepto de la factura. Después
van «No están en el pedido» con su suma, «Ver las N líneas que no vienen en estas facturas» y el
pie del pedido. La barra vuelve desplegada si así iba (`barra=desplegada`) y, sin JavaScript, se
despliega con un elemento que abre solo. A quien no ve costos no le llegan el precio, la casilla de
precio ni el pie.

Los datos son los comunes de la spec (`compras.tests.ligar_en_facturas`): Constructora Encinal,
su PE-412 de 10 líneas en Torre Arce con BV-1990 y BV-1991 ligadas, sus facturas por ligar de
Materiales del Bajío (BV-2001 a BV-2014) y el PE-98; Tomás, que liga, e Inés, administradora sin
rol en la obra, que no ve costos."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest

from compras.tests.ligar_en_facturas import (
    Concepto,
    Encinal,
    Linea,
    en_diciembre,
    encinal,
    pares_de_la_barra,
)
from compras.tests.ligar_en_facturas import abrir_la_pestana as _pestana
from compras.tests.ligar_en_facturas import casilla_del_par as _casilla
from compras.tests.ligar_en_facturas import consultas_de as _consultas
from compras.tests.ligar_en_facturas import linea_de_la_barra as _linea
from compras.tests.ligar_en_facturas import par_de_la_barra as _par
from compras.tests.ligar_en_facturas import pedir_las_marcadas as _parcial
from compras.tests.ligar_en_facturas import veredicto_del_par as _veredicto
from tests.elementos import elemento, elementos, etiqueta, texto
from tests.envio import a_donde_envia, como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

# Las cinco primeras por ligar del PE-412.
CINCO = ("BV-2001", "BV-2002", "BV-2003", "BV-2004", "BV-2005")


@pytest.fixture
def e() -> Encinal:
    return encinal()


def _pares(client, quien, e: Encinal, *marcadas: str, **mas) -> str:
    """Lo que trae la barra desplegada en la respuesta parcial: los pares y lo de después."""
    return pares_de_la_barra(_parcial(client, quien, e, *marcadas, **mas).content.decode())


def _pares_de_la_pestana(client, quien, e: Encinal, *marcadas: str, **mas) -> str:
    """Lo mismo en la página entera, con la barra desplegada: la pestaña lee la comparación de las
    marcadas por otro camino que la respuesta parcial, junto con la del pedido."""
    html = _pestana(client, quien, e, *marcadas, barra="desplegada", **mas)
    return elemento(elemento(html, "[data-barra]"), "[data-pares]")


def _que_tocan(pares: str) -> str:
    return elemento(pares, "[data-lineas-que-tocan]")


def _numeros(lineas: str) -> list[int]:
    """Los números de las líneas de `lineas`, en su orden."""
    return [int(n) for n in re.findall(r'data-linea-de-la-barra="(\d+)"', lineas)]


def _de_la_linea(linea: str, cual: str) -> str:
    return texto(elemento(linea, f"[data-de-la-linea={cual}]"))


def _icono(par: str, dato: str) -> str:
    return texto(elemento(elemento(par, f"[data-casilla-del-par={dato}]"), "[data-icono]"))


# ───── Solo las líneas que tocan las marcadas, en su orden ─────


def test_con_las_cinco_salen_las_lineas_1_a_7_en_su_orden(client, e):
    pares = _pares(client, e.tomas, e, *CINCO)
    assert _numeros(_que_tocan(pares)) == [1, 2, 3, 4, 5, 6, 7]
    # Las otras tres no salen entre los pares: van, plegadas, entre las que no vienen.
    assert _numeros(elemento(pares, "[data-no-vienen]")) == [8, 9, 10]


def test_con_bv2001_sola_salen_solo_las_lineas_1_y_4(client, e):
    pares = _pares(client, e.tomas, e, "BV-2001")
    assert _numeros(_que_tocan(pares)) == [1, 4]


# ───── La columna de la línea ─────


def test_la_linea_1_dice_sus_datos_y_como_quedaria_con_estas(client, e):
    linea = _linea(_pares(client, e.tomas, e, *CINCO), 1)

    assert _de_la_linea(linea, "descripcion") == '1. Tubo PVC 4" sanitario'
    assert _de_la_linea(linea, "pedido") == "SKU TUB-PVC-4 · 60 tramo × $385.00"
    assert _de_la_linea(linea, "recibido") == "recibido 60 · ya facturado 0"
    assert _de_la_linea(linea, "con-estas") == "con estas 100 · rebasa por 40"


def test_la_linea_2_queda_10_y_la_3_rebasa_por_40(client, e):
    pares = _pares(client, e.tomas, e, *CINCO)

    assert _de_la_linea(_linea(pares, 2), "con-estas") == "con estas 50 · queda 10"
    assert _de_la_linea(_linea(pares, 3), "con-estas") == "con estas 80 · rebasa por 40"


def test_la_linea_5_sin_sku_lo_dice(client, e):
    linea = _linea(_pares(client, e.tomas, e, *CINCO), 5)
    assert _de_la_linea(linea, "pedido") == "sin SKU · 12 pza × $210.00"


def test_la_linea_dice_las_milesimas_de_su_precio_y_sin_ellas_sus_dos_decimales(client, e):
    e.pedido(
        "PE-440",
        e.torre_arce,
        (
            Linea("Taquete ¼ pulg", "40", "pza", "0.1249", sku="TAQ-14"),
            Linea("Niple 2 pulg", "6", "pza", "45.50", sku="NIP-2"),
        ),
    )
    e.factura(
        "BV-2027",
        en_diciembre(14),
        Concepto("TAQ-14", "TAQUETE 1/4", "40", "pza", "0.1249"),
        Concepto("NIP-2", "NIPLE 2", "6", "pza", "45.50"),
    )

    pares = _pares(client, e.tomas, e, "BV-2027", folio="PE-440")

    assert _de_la_linea(_linea(pares, 1), "pedido") == "SKU TAQ-14 · 40 pza × $0.1249"
    assert _de_la_linea(_linea(pares, 2), "pedido") == "SKU NIP-2 · 6 pza × $45.50"


# Cuando no se sabe cuánto queda, «con estas…» lo dice en lugar de una cifra: en la página y en la
# respuesta parcial.
_DONDE = pytest.mark.parametrize(
    "pares_de", [_pares_de_la_pestana, _pares], ids=["pagina", "parcial"]
)


@_DONDE
def test_la_malla_de_bv2004_llega_en_m2_y_la_linea_7_no_sabe_cuanto_queda(client, e, pares_de):
    """La línea 7 va en rollo y BV-2004 trae 100 m2: no se suman, y no se dice «queda 5»."""
    pares = pares_de(client, e.tomas, e, "BV-2004")

    assert _de_la_linea(_linea(pares, 7), "con-estas") == (
        "con estas 0 y 100 m2 · no se sabe cuánto queda: dos cantidades"
    )
    # Control: el pegamento de la misma factura llega en la unidad de su línea, y sí se sabe.
    assert _de_la_linea(_linea(pares, 5), "con-estas") == "con estas 12 · queda 0"


@_DONDE
def test_la_abrazadera_de_bv2006_cae_en_la_linea_8_que_no_sabe_cuanto_queda(client, e, pares_de):
    """La línea 8 es de un empate de la ligada BV-1991: con estas se dice; lo que queda, no."""
    no_se_sabe = "con estas 20 · no se sabe cuánto queda"

    pares = pares_de(client, e.tomas, e, "BV-2006")
    assert _de_la_linea(_linea(pares, 8), "con-estas") == no_se_sabe

    # Control: con BV-2001 también marcada, la línea 1, que no es de un empate, sí dice cuánto
    # queda, y la 8 sigue igual.
    pares = pares_de(client, e.tomas, e, "BV-2006", "BV-2001")
    assert _de_la_linea(_linea(pares, 1), "con-estas") == "con estas 60 · queda 0"
    assert _de_la_linea(_linea(pares, 8), "con-estas") == no_se_sabe


@_DONDE
def test_si_una_ligada_ya_trajo_otra_unidad_la_linea_tampoco_sabe_cuanto_queda(client, e, pares_de):
    """Al PE-412 se le liga la malla en m2 (BV-1995, 40 m2) y BV-2020 trae 2 rollos, la unidad
    de la línea 7: con estas son 2, pero de los 5 rollos no se sabe cuántos cubren los 40 m2."""
    malla = "MALLA ELECTROSOLDADA"
    e.factura(
        "BV-1995",
        en_diciembre(1, 12),
        Concepto("MALLA-66", malla, "40", "m2", "92.50"),
        pedido=e["PE-412"],
    )
    e.factura("BV-2020", en_diciembre(14), Concepto("MALLA-66", malla, "2", "rollo", "1850.00"))

    pares = pares_de(client, e.tomas, e, "BV-2020", "BV-2001")

    linea_7 = _linea(pares, 7)
    assert _de_la_linea(linea_7, "recibido") == "recibido 0 · ya facturado 0 y 40 m2 (BV-1995)"
    assert _de_la_linea(linea_7, "con-estas") == (
        "con estas 2 · no se sabe cuánto queda: dos cantidades"
    )
    # Control: la línea 1 sí dice cuánto queda.
    assert _de_la_linea(_linea(pares, 1), "con-estas") == "con estas 60 · queda 0"


# ───── Las casillas y el veredicto de cada par ─────


def test_el_tubo_de_bv2001_coincide_en_todo(client, e):
    par = _par(_pares(client, e.tomas, e, *CINCO), 1, "BV-2001")

    assert _veredicto(par) == ("verde", "Coinciden SKU, cantidad y precio")
    assert _casilla(par, "sku") == "SKU: el mismo (TUB-PVC-4)"
    assert _casilla(par, "cantidad") == "Cantidad: lo que queda (60 tramo)"
    assert _casilla(par, "precio") == "Precio: el mismo ($385.00)"
    assert [_icono(par, dato) for dato in ("sku", "cantidad", "precio")] == ["✓", "✓", "✓"]


def test_el_tubo_de_bv2003_solo_coincide_el_sku(client, e):
    par = _par(_pares(client, e.tomas, e, *CINCO), 1, "BV-2003")

    assert _veredicto(par) == ("ambar", "Solo coincide el SKU: no asegura que sea la misma")
    assert _casilla(par, "cantidad") == "Cantidad: 40 y ya no queda nada: rebasa por 40"
    assert _casilla(par, "precio") == "Precio: $392.00 contra $385.00"
    assert [_icono(par, dato) for dato in ("sku", "cantidad", "precio")] == ["✓", "✗", "✗"]


def test_y_pvc_04_coinciden_la_cantidad_y_el_precio(client, e):
    par = _par(_pares(client, e.tomas, e, *CINCO), 4, "BV-2001")

    assert _veredicto(par) == (
        "ambar",
        "Coinciden la cantidad y el precio: no asegura que sea la misma",
    )
    assert _casilla(par, "sku") == "SKU: Y-PVC-04 contra YEE-4"


def test_el_codo_de_bv2002_coinciden_el_sku_y_la_cantidad(client, e):
    par = _par(_pares(client, e.tomas, e, *CINCO), 3, "BV-2002")

    assert _veredicto(par) == (
        "ambar",
        "Coinciden el SKU y la cantidad: no asegura que sea la misma",
    )
    assert _casilla(par, "precio") == "Precio: $19.40 contra $18.90"


def test_el_codo_de_bv2005_solo_coincide_el_precio(client, e):
    par = _par(_pares(client, e.tomas, e, *CINCO), 3, "BV-2005")

    assert _veredicto(par) == ("ambar", "Solo coincide el precio: no asegura que sea la misma")
    assert _casilla(par, "sku") == "SKU: la factura no trae número"
    assert _icono(par, "sku") == "—"


def test_el_tubo_de_bv2002_es_parcial(client, e):
    par = _par(_pares(client, e.tomas, e, *CINCO), 2, "BV-2002")

    assert _veredicto(par) == ("azul", "Coinciden el SKU y el precio; la cantidad es parcial")
    assert _casilla(par, "cantidad") == "Cantidad: 50 de 60 tramo que quedan"
    assert _icono(par, "cantidad") == "◐"


def test_peg_1l_el_pedido_no_tiene_sku(client, e):
    par = _par(_pares(client, e.tomas, e, *CINCO), 5, "BV-2004")

    assert _veredicto(par) == ("azul", "Coinciden la cantidad y el precio; el pedido no tiene SKU")


def test_malla_66_va_en_otra_unidad(client, e):
    par = _par(_pares(client, e.tomas, e, *CINCO), 7, "BV-2004")

    assert _veredicto(par) == ("azul", "Coincide el SKU; las cantidades van en otra unidad")
    assert _casilla(par, "cantidad") == "Cantidad: dos cantidades (100 m2 contra 5 rollo)"


def test_a_ines_la_malla_le_dice_la_unidad_y_que_el_precio_no_lo_ve(client, e):
    pares = _pares(client, e.ines, e, "BV-2004")
    assert _veredicto(_par(pares, 7, "BV-2004")) == (
        "azul",
        "Coincide el SKU; las cantidades van en otra unidad; el precio no lo ves",
    )


def test_var_38_coincide_en_todo(client, e):
    par = _par(_pares(client, e.tomas, e, *CINCO), 6, "BV-2004")

    assert _veredicto(par) == ("verde", "Coinciden SKU, cantidad y precio")


# ───── Se emparejó por … y la nota del IVA ─────


def test_debajo_de_las_casillas_dice_por_que_regla_se_emparejo(client, e):
    pares = _pares(client, e.tomas, e, *CINCO)

    assert texto(elemento(_par(pares, 1, "BV-2001"), "[data-se-emparejo]")) == (
        "se emparejó por SKU"
    )
    assert texto(elemento(_par(pares, 4, "BV-2001"), "[data-se-emparejo]")) == (
        "se emparejó por precio"
    )


@_DONDE
def test_a_quien_no_ve_costos_la_regla_solo_se_le_dice_si_fue_el_sku(client, e, pares_de):
    """Las demás reglas, la cantidad también, no se le dicen. BV-2021 cae en la línea 5 por la
    cantidad: 12 pza a otro precio."""
    e.factura("BV-2021", en_diciembre(14), Concepto("", "PEGAMENTO", "12", "pza", "250.00"))
    marcadas = ("BV-2001", "BV-2021")

    de_ines = pares_de(client, e.ines, e, *marcadas)

    for numero, folio in ((4, "BV-2001"), (5, "BV-2021")):
        par = _par(de_ines, numero, folio)
        assert elementos(par, "[data-casilla-del-par=cantidad]")  # el par sí sale
        assert not elementos(par, "[data-casilla-del-par=precio]")
        assert not elementos(par, "[data-se-emparejo]")
    assert texto(elemento(_par(de_ines, 1, "BV-2001"), "[data-se-emparejo]")) == (
        "se emparejó por SKU"
    )
    # Control: Tomás, que ve costos, lee las tres.
    de_tomas = pares_de(client, e.tomas, e, *marcadas)
    assert [
        texto(elemento(_par(de_tomas, numero, folio), "[data-se-emparejo]"))
        for numero, folio in ((1, "BV-2001"), (4, "BV-2001"), (5, "BV-2021"))
    ] == ["se emparejó por SKU", "se emparejó por precio", "se emparejó por cantidad"]


def test_a_quien_no_ve_costos_el_lote_de_pe98_le_queda_sin_pareja(client, e):
    """El concepto sin desglose se reconoce por su importe: a quien no ve costos no se le busca, y
    el lote de BV-2013 se queda sin pareja por SKU ni cantidad (ADR 0034, enmienda del
    2026-12-21)."""
    de_ines = _pares(client, e.ines, e, "BV-2013", folio="PE-98")

    assert _numeros(_que_tocan(de_ines)) == []
    no_estan = elemento(de_ines, "[data-no-estan]")
    assert (
        texto(elemento(no_estan, "[data-titulo-de-los-que-no-estan]"))
        == "Sin pareja por SKU ni cantidad"
    )
    assert [texto(c) for c in elementos(no_estan, "[data-no-esta]")] == [
        "BV-2013 · MATERIAL PE-98 1 lote"
    ]
    no_vienen = elemento(de_ines, "[data-no-vienen]")
    assert texto(elemento(no_vienen, "[data-ver-las-que-no-vienen]")) == (
        "Ver las 2 líneas sin pareja en estas facturas"
    )
    for numero in (1, 2):
        linea = elemento(no_vienen, f"[data-linea-de-la-barra={numero}]")
        assert texto(elemento(linea, "[data-no-viene]")) == "sin pareja en esta factura"
    # Control: a Tomás, que ve costos, el mismo lote cubre las dos líneas sin desglose.
    de_tomas = _pares(client, e.tomas, e, "BV-2013", folio="PE-98")
    for numero in (1, 2):
        assert texto(elemento(_par(de_tomas, numero, "BV-2013"), "[data-sin-casillas]")) == (
            "en el concepto sin desglose"
        )
    assert not elementos(de_tomas, "[data-no-estan]")


def test_a_ines_la_linea_que_no_toca_le_dice_sin_pareja_en_esta_factura(client, e):
    """Con las cinco, la coladera de BV-1990 (2 de 6, por precio a quien ve costos) no tiene
    pareja a Inés: la línea 10 no dice que no viene, sino que no tiene pareja."""
    no_vienen = elemento(_pares(client, e.ines, e, *CINCO), "[data-no-vienen]")

    assert texto(elemento(no_vienen, "[data-ver-las-que-no-vienen]")) == (
        "Ver las 3 líneas sin pareja en estas facturas"
    )
    linea = elemento(no_vienen, "[data-linea-de-la-barra=10]")
    assert texto(elemento(linea, "[data-no-viene]")) == "sin pareja en esta factura"
    assert _de_la_linea(linea, "recibido") == "recibido 6 · ya facturado 0"
    assert "no viene en esta factura" not in no_vienen
    # Control: a Tomás, los textos de siempre.
    de_tomas = elemento(_pares(client, e.tomas, e, *CINCO), "[data-no-vienen]")
    linea = elemento(de_tomas, "[data-linea-de-la-barra=10]")
    assert texto(elemento(linea, "[data-no-viene]")) == "no viene en esta factura"


def test_a_ines_con_una_sola_linea_sin_pareja_se_lo_dice_en_singular(client, e):
    # El PE-1003 tiene dos líneas: el sellador de BV-2014 se empareja por su cantidad (4 cubeta)
    # y queda sin pareja solo el impermeabilizante.
    no_vienen = elemento(_pares(client, e.ines, e, "BV-2014", folio="PE-1003"), "[data-no-vienen]")

    assert texto(elemento(no_vienen, "[data-ver-las-que-no-vienen]")) == (
        "Ver la línea sin pareja en estas facturas"
    )
    assert _numeros(no_vienen) == [2]


def test_el_codo_de_bv2005_dice_iva_a_otra_tasa(client, e):
    pares = _pares(client, e.tomas, e, *CINCO)

    assert texto(elemento(_par(pares, 3, "BV-2005"), "[data-iva-a-otra-tasa]")) == (
        "IVA a otra tasa"
    )
    # Control: el codo de BV-2002, en la misma línea y al 16 %, no la lleva.
    assert not elementos(_par(pares, 3, "BV-2002"), "[data-iva-a-otra-tasa]")


# ───── Los conceptos de una misma línea, uno debajo de otro ─────


def test_en_la_linea_1_va_bv2001_y_debajo_bv2003_misma_linea_otro_concepto(client, e):
    linea = _linea(_pares(client, e.tomas, e, *CINCO), 1)
    primero, segundo = elementos(linea, "[data-par]")

    assert 'data-par="BV-2001"' in etiqueta(primero, "[data-par]")
    assert 'data-par="BV-2003"' in etiqueta(segundo, "[data-par]")
    assert texto(elemento(segundo, "[data-misma-linea]")) == "misma línea, otro concepto"
    # El primero lleva la línea, no la nota.
    assert not elementos(primero, "[data-misma-linea]")
    assert _de_la_linea(primero, "descripcion") == '1. Tubo PVC 4" sanitario'


def test_el_concepto_dice_su_folio_su_numero_su_cantidad_y_su_importe(client, e):
    par = _par(_pares(client, e.tomas, e, *CINCO), 1, "BV-2003")

    assert texto(elemento(par, "[data-concepto-del-par]")) == (
        "BV-2003 · TUBO PVC 4 SANITARIO TUB-PVC-4 · 40 tramo · $15,680.00"
    )


# ───── El anticipo, el concepto sin desglose y el empate: su texto de hoy, sin casillas ─────


def test_el_anticipo_de_bv2007_sale_sin_casillas(client, e):
    pares = _pares(client, e.tomas, e, *CINCO, "BV-2007")
    anticipo = elemento(elemento(pares, "[data-sin-linea]"), "[data-par=BV-2007]")

    assert texto(elemento(anticipo, "[data-sin-casillas]")) == "anticipo: no se compara por línea"
    assert not elementos(anticipo, "[data-casilla-del-par]")
    assert not elementos(anticipo, "[data-veredicto]")
    # Control: los pares de las otras sí llevan sus casillas.
    assert elementos(_par(pares, 1, "BV-2001"), "[data-casilla-del-par]")


def test_el_concepto_sin_desglose_de_bv2013_sale_sin_casillas_en_el_pe98(client, e):
    pares = _pares(client, e.tomas, e, "BV-2013", folio="PE-98")

    assert _numeros(_que_tocan(pares)) == [1, 2]
    for numero in (1, 2):
        par = _par(pares, numero, "BV-2013")
        assert texto(elemento(par, "[data-sin-casillas]")) == "en el concepto sin desglose"
        assert not elementos(par, "[data-casilla-del-par]")
        assert not elementos(par, "[data-veredicto]")


def test_el_empate_sale_en_sus_dos_lineas_sin_casillas(client, e):
    """Unas abrazaderas sin número, 20 pza a $31.00, como las de BV-1991: la cantidad deja las
    líneas 8 y 9, y ni la descripción ni el grupo desempatan."""
    e.factura("BV-2015", en_diciembre(14), Concepto("", "ABRAZADERA", "20", "pza", "31.00"))
    pares = _pares(client, e.tomas, e, "BV-2015")

    assert _numeros(_que_tocan(pares)) == [8, 9]
    for numero in (8, 9):
        par = _par(pares, numero, "BV-2015")
        assert texto(elemento(par, "[data-sin-casillas]")) == "puede ser de la línea 8 o de la 9"
        assert not elementos(par, "[data-casilla-del-par]")


# ───── No están en el pedido, con su suma ─────


def test_el_flete_de_bv2005_no_esta_en_el_pedido_con_su_suma(client, e):
    no_estan = elemento(_pares(client, e.tomas, e, *CINCO), "[data-no-estan]")
    [flete] = elementos(no_estan, "[data-no-esta]")

    assert texto(flete) == "BV-2005 · FLETE 1 servicio · $850.00"
    assert texto(elemento(no_estan, "[data-suma-de-los-que-no-estan=sin_iva]")) == "$850.00"


def test_sin_conceptos_fuera_del_pedido_no_sale_el_bloque(client, e):
    pares = _pares(client, e.tomas, e, "BV-2001")
    assert not elementos(pares, "[data-no-estan]")
    # Control: con BV-2005 sí sale.
    assert elementos(_pares(client, e.tomas, e, "BV-2001", "BV-2005"), "[data-no-estan]")


# ───── Las líneas que no vienen en estas facturas ─────


def test_ver_las_3_lineas_que_no_vienen_en_estas_facturas(client, e):
    no_vienen = elemento(_pares(client, e.tomas, e, *CINCO), "[data-no-vienen]")

    assert texto(elemento(no_vienen, "[data-ver-las-que-no-vienen]")) == (
        "Ver las 3 líneas que no vienen en estas facturas"
    )
    # Se abre a pedido: plegado, sin pedir otra página.
    assert " open" not in etiqueta(no_vienen, "[data-no-vienen]")
    assert _numeros(no_vienen) == [8, 9, 10]


def test_la_10_no_viene_y_ya_tiene_2_de_bv1990(client, e):
    no_vienen = elemento(_pares(client, e.tomas, e, *CINCO), "[data-no-vienen]")
    linea = elemento(no_vienen, "[data-linea-de-la-barra=10]")

    assert texto(elemento(linea, "[data-no-viene]")) == "no viene en esta factura"
    assert _de_la_linea(linea, "recibido") == "recibido 6 · ya facturado 2 (BV-1990)"


def test_la_8_y_la_9_no_saben_cuanto_queda_y_no_dicen_que_no_vienen(client, e):
    no_vienen = elemento(_pares(client, e.tomas, e, *CINCO), "[data-no-vienen]")

    for numero in (8, 9):
        linea = elemento(no_vienen, f"[data-linea-de-la-barra={numero}]")
        assert texto(elemento(linea, "[data-no-se-sabe]")) == "no se sabe cuánto queda"
        assert not elementos(linea, "[data-no-viene]")
        assert "no viene en esta factura" not in texto(linea)


def test_con_solo_la_de_otra_moneda_no_sale_ver_las_lineas_que_no_vienen(client, e):
    """BV-2009, en dólares, no se compara (decisión 6 de #163): las 10 líneas del PE-412 no se
    ofrecen como las que no vienen, ni sale «0 conceptos:»."""
    html = _parcial(client, e.tomas, e, "BV-2009").content.decode()
    pares = pares_de_la_barra(html)

    assert texto(elemento(pares, "[data-titulo]")) == "Comparación por línea"
    assert not elementos(pares, "[data-no-vienen]")
    assert "que no vienen en estas facturas" not in html
    assert "0 conceptos" not in html


def test_con_solo_el_anticipo_no_sale_ver_las_lineas_que_no_vienen(client, e):
    html = _parcial(client, e.tomas, e, "BV-2007").content.decode()
    pares = pares_de_la_barra(html)

    # El anticipo sí sale, sin línea.
    assert elementos(elemento(pares, "[data-sin-linea]"), "[data-par=BV-2007]")
    assert not elementos(pares, "[data-no-vienen]")
    assert "que no vienen en estas facturas" not in html


def test_con_la_de_otra_moneda_y_una_en_pesos_si_sale_ver_las_lineas_que_no_vienen(client, e):
    no_vienen = elemento(_pares(client, e.tomas, e, "BV-2009", "BV-2001"), "[data-no-vienen]")

    # BV-2001 toca la 1 y la 4: no vienen las otras 8.
    assert texto(elemento(no_vienen, "[data-ver-las-que-no-vienen]")) == (
        "Ver las 8 líneas que no vienen en estas facturas"
    )
    assert _numeros(no_vienen) == [2, 3, 5, 6, 7, 8, 9, 10]


# ───── El pie del pedido entero ─────


def test_el_pie_es_el_del_pedido_entero(client, e):
    pares = _pares(client, e.tomas, e, *CINCO)
    assert texto(elemento(pares, "[data-pie-del-pedido]")) == (
        "Subtotal $90,236.00 · IVA $14,437.76 · Total $104,673.76"
    )


# ───── Conserva su estado y se despliega sin JavaScript ─────


def test_desplegada_y_con_bv2006_sigue_desplegada_con_el_par_de_la_linea_8(client, e):
    respuesta = _parcial(client, e.tomas, e, *CINCO, "BV-2006", barra="desplegada")
    html = respuesta.content.decode()

    assert " open" in etiqueta(html, "[data-comparacion]")
    par = _par(elemento(html, "[data-pares]"), 8, "BV-2006")
    assert _veredicto(par) == (
        "azul",
        "Coincide el precio; el pedido no tiene SKU; no se sabe cuánto queda",
    )
    # La dirección lo lleva.
    assert parse_qs(urlsplit(respuesta["HX-Replace-Url"]).query)["barra"] == ["desplegada"]


def test_sin_pedirla_desplegada_la_barra_vuelve_plegada(client, e):
    respuesta = _parcial(client, e.tomas, e, *CINCO, "BV-2006")
    html = respuesta.content.decode()

    assert " open" not in etiqueta(html, "[data-comparacion]")
    assert "barra" not in parse_qs(urlsplit(respuesta["HX-Replace-Url"]).query)
    # Control: plegada, trae los mismos pares.
    assert _numeros(_que_tocan(elemento(html, "[data-pares]"))) == [1, 2, 3, 4, 5, 6, 7, 8]


def test_la_pestana_con_barra_desplegada_la_pinta_desplegada(client, e):
    html = _pestana(client, e.tomas, e, *CINCO, barra="desplegada")
    barra = elemento(html, "[data-barra]")

    assert " open" in etiqueta(barra, "[data-comparacion]")
    # El formulario lleva el estado: la respuesta parcial y los envíos lo conservan.
    datos = como_datos(lo_que_manda(html, "[data-casillas]", "[data-comparar]"))
    assert datos["barra"] == ["desplegada"]
    # Control: sin él, plegada y el campo en «plegada».
    plegada = _pestana(client, e.tomas, e, *CINCO)
    assert " open" not in etiqueta(plegada, "[data-comparacion]")
    assert como_datos(lo_que_manda(plegada, "[data-casillas]", "[data-comparar]"))["barra"] == [
        "plegada"
    ]


def test_las_casillas_piden_la_barra_con_su_estado(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001")
    casillas = etiqueta(html, "[data-casillas]")
    params = re.search(r'hx-params="([^"]*)"', casillas)[1].split(",")
    assert "barra" in params
    assert "hx-on" not in html


def test_sin_javascript_comparar_las_marcadas_trae_los_mismos_pares(client, e):
    html = _pestana(client, e.tomas, e)
    metodo, accion = a_donde_envia(html, "[data-casillas]", "[data-comparar]")
    datos = como_datos(lo_que_manda(html, "[data-casillas]", "[data-comparar]"))
    datos["marcada"] = [str(e[f].pk) for f in CINCO]

    respuesta = client.post(accion, datos, follow=True)

    assert (metodo, respuesta.status_code) == ("post", 200)
    barra = elemento(respuesta.content.decode(), "[data-barra]")
    # Plegada, con un elemento que se abre solo: los pares ya vienen en él.
    assert etiqueta(barra, "[data-comparacion]").startswith("<details")
    assert "<summary" in elemento(barra, "[data-comparacion]")
    pares = elemento(barra, "[data-pares]")
    assert _numeros(_que_tocan(pares)) == [1, 2, 3, 4, 5, 6, 7]
    assert texto(pares) == texto(_pares(client, e.tomas, e, *CINCO))


def test_comparar_con_la_barra_desplegada_vuelve_desplegada(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001", barra="desplegada")
    _, accion = a_donde_envia(html, "[data-casillas]", "[data-comparar]")
    datos = como_datos(lo_que_manda(html, "[data-casillas]", "[data-comparar]"))

    respuesta = client.post(accion, datos)

    assert parse_qs(urlsplit(respuesta["Location"]).query)["barra"] == ["desplegada"]


def _ligas_de_ver_sus_conceptos(html: str) -> list[dict[str, list[str]]]:
    """La consulta de la dirección de cada «Ver sus conceptos» de `html` (la pestaña o la respuesta
    parcial de las casillas), en su orden."""
    return [
        parse_qs(urlsplit(re.search(r'href="([^"]*)"', liga)[1].replace("&amp;", "&")).query)
        for liga in elementos(html, "[data-desplegar]")
    ]


def test_con_la_barra_desplegada_cada_ver_sus_conceptos_la_lleva_desplegada(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001", barra="desplegada")
    ligas = _ligas_de_ver_sus_conceptos(elemento(html, "[data-por-ligar]"))

    assert len(ligas) == 12
    assert [liga.get("barra") for liga in ligas] == [["desplegada"]] * 12
    # Y al seguir la de BV-2004, la barra vuelve desplegada, con BV-2001 marcada.
    bv_2004 = elemento(elemento(html, "[data-por-ligar]"), f"[data-candidata={e['BV-2004'].pk}]")
    href = re.search(r'href="([^"]*)"', etiqueta(bv_2004, "[data-desplegar]"))[1]
    vuelta = client.get(href.replace("&amp;", "&")).content.decode()
    barra = elemento(vuelta, "[data-barra]")
    assert " open" in etiqueta(barra, "[data-comparacion]")
    assert 'value="desplegada"' in etiqueta(barra, "[data-estado-de-la-barra]")
    assert texto(elemento(barra, "[data-cuantas]")).startswith("1 marcada")
    # Control: con la barra plegada, ninguna la lleva.
    plegada = _pestana(client, e.tomas, e, "BV-2001")
    ligas = _ligas_de_ver_sus_conceptos(elemento(plegada, "[data-por-ligar]"))
    assert len(ligas) == 12
    assert not any("barra" in liga for liga in ligas)


def test_la_respuesta_parcial_manda_cada_ver_sus_conceptos_con_la_barra_desplegada(client, e):
    desplegada = _parcial(client, e.tomas, e, "BV-2001", barra="desplegada").content.decode()
    ligas = _ligas_de_ver_sus_conceptos(desplegada)

    assert len(ligas) == 12
    assert [liga.get("barra") for liga in ligas] == [["desplegada"]] * 12
    assert [liga["marcada"] for liga in ligas] == [[str(e["BV-2001"].pk)]] * 12  # control
    # Control: plegada, ninguna de las 12 la lleva.
    plegada = _parcial(client, e.tomas, e, "BV-2001", barra="plegada").content.decode()
    ligas = _ligas_de_ver_sus_conceptos(plegada)
    assert len(ligas) == 12
    assert not any("barra" in liga for liga in ligas)


def test_sin_marcadas_no_hay_barra_que_ver_sus_conceptos_lleve_desplegada(client, e):
    """Sin marcadas que se liguen la barra no sale: las ligas no llevan un estado que nadie ve,
    como la dirección que deja la respuesta parcial (`HX-Replace-Url`)."""
    respuesta = _parcial(client, e.tomas, e, barra="desplegada")
    direccion = parse_qs(urlsplit(respuesta["HX-Replace-Url"]).query)
    assert "barra" not in direccion
    assert direccion["pedido"] == [str(e["PE-412"].pk)]  # control: es la de la pestaña
    ligas = _ligas_de_ver_sus_conceptos(respuesta.content.decode())
    assert len(ligas) == 12  # control: las 12 llegan
    assert not any("barra" in liga for liga in ligas)
    html = _pestana(client, e.tomas, e, barra="desplegada")
    assert not elementos(html, "[data-barra]")
    ligas = _ligas_de_ver_sus_conceptos(elemento(html, "[data-por-ligar]"))
    assert len(ligas) == 12
    assert not any("barra" in liga for liga in ligas)


# ───── Quien no ve costos ─────


def test_ines_ve_el_tubo_de_bv2001_azul_sin_el_precio(client, e):
    html = _parcial(client, e.ines, e, "BV-2001").content.decode()
    pares = elemento(html, "[data-pares]")
    par = _par(pares, 1, "BV-2001")

    assert _veredicto(par) == ("azul", "Coinciden el SKU y la cantidad; el precio no lo ves")
    assert not elementos(par, "[data-casilla-del-par=precio]")
    assert _de_la_linea(_linea(pares, 1), "pedido") == "SKU TUB-PVC-4 · 60 tramo"
    assert "× $385.00" not in html
    assert not elementos(html, "[data-pie-del-pedido]")
    # Ni el importe del concepto, que es una cifra en pesos del par.
    assert texto(elemento(par, "[data-concepto-del-par]")) == (
        "BV-2001 · TUBO PVC 4 SANITARIO TUB-PVC-4 · 60 tramo"
    )
    # Lo demás del par sí le llega.
    assert _casilla(par, "sku") == "SKU: el mismo (TUB-PVC-4)"


def test_a_ines_la_abrazadera_de_bv2006_le_empata_entre_la_8_y_la_9(client, e):
    """Sin SKU en la línea 8 ni en la 9, con 20 pza en las dos, a quien no ve costos solo el
    precio la elegiría: empata, sin casillas, en las dos."""
    pares = _pares(client, e.ines, e, "BV-2006")

    for numero in (8, 9):
        par = _par(pares, numero, "BV-2006")
        assert texto(elemento(par, "[data-sin-casillas]")) == "puede ser de la línea 8 o de la 9"
        assert not elementos(par, "[data-casilla-del-par]")
    # Control: a Tomás, que ve costos, el precio la empareja con la 8 y le dice que coincide.
    de_tomas = _par(_pares(client, e.tomas, e, "BV-2006"), 8, "BV-2006")
    assert _veredicto(de_tomas) == (
        "azul",
        "Coincide el precio; el pedido no tiene SKU; no se sabe cuánto queda",
    )


def test_un_par_ambar_sin_ninguna_que_coincida_dice_no_coincide_nada(client, e):
    """5 coladeras a $116.00 en la línea 10, sin SKU, por su importe: los $580.00 que le dejó la
    ligada BV-1990 (4 pza). Rebasan lo que queda y el precio es otro: es ámbar y ninguna coincide,
    y dice «No coincide nada», no lo que falta (decisión 1 de #163)."""
    e.factura("BV-2020", en_diciembre(14), Concepto("", "COLADERA DE PISO", "5", "pza", "116.00"))

    par = _par(_pares(client, e.tomas, e, "BV-2020"), 10, "BV-2020")

    assert _veredicto(par) == ("ambar", "No coincide nada: no asegura que sea la misma")
    assert [_icono(par, dato) for dato in ("sku", "cantidad", "precio")] == ["—", "✗", "✗"]


def test_control_tomas_ve_el_tubo_de_bv2001_verde_con_el_precio_y_el_pie(client, e):
    html = _parcial(client, e.tomas, e, "BV-2001").content.decode()
    pares = elemento(html, "[data-pares]")
    par = _par(pares, 1, "BV-2001")

    assert _veredicto(par)[0] == "verde"
    assert _casilla(par, "precio") == "Precio: el mismo ($385.00)"
    assert _de_la_linea(_linea(pares, 1), "pedido") == "SKU TUB-PVC-4 · 60 tramo × $385.00"
    assert texto(elemento(par, "[data-concepto-del-par]")) == (
        "BV-2001 · TUBO PVC 4 SANITARIO TUB-PVC-4 · 60 tramo · $23,100.00"
    )
    assert elementos(pares, "[data-pie-del-pedido]")


def test_en_la_pestana_a_ines_tampoco_le_llega_la_casilla_de_precio(client, e):
    """La página lee la comparación de las marcadas por su camino (`_comparaciones`), que no es
    el de la respuesta parcial: a quien no ve costos tampoco ahí se le calcula el precio."""
    pares = _pares_de_la_pestana(client, e.ines, e, "BV-2001")
    par = _par(pares, 1, "BV-2001")

    assert _veredicto(par) == ("azul", "Coinciden el SKU y la cantidad; el precio no lo ves")
    assert not elementos(pares, "[data-casilla-del-par=precio]")
    assert "Precio:" not in texto(pares)
    assert "$" not in texto(pares)
    # Lo demás del par sí le llega.
    assert _casilla(par, "sku") == "SKU: el mismo (TUB-PVC-4)"
    assert _casilla(par, "cantidad") == "Cantidad: lo que queda (60 tramo)"

    # Control: a Tomás, que ve costos, la página le trae la casilla de precio y el verde.
    de_tomas = _par(_pares_de_la_pestana(client, e.tomas, e, "BV-2001"), 1, "BV-2001")
    assert _veredicto(de_tomas) == ("verde", "Coinciden SKU, cantidad y precio")
    assert _casilla(de_tomas, "precio") == "Precio: el mismo ($385.00)"


def test_a_ines_no_le_llega_la_suma_de_los_que_no_tienen_pareja(client, e):
    no_estan = elemento(_pares(client, e.ines, e, *CINCO), "[data-no-estan]")
    assert not elementos(no_estan, "[data-suma-de-los-que-no-estan]")
    # Control: los conceptos sí, sin su importe. El codo de BV-2005 (L3 ya la cubrió el de
    # BV-2002) se empareja por precio solo a quien ve costos.
    assert (
        texto(elemento(no_estan, "[data-titulo-de-los-que-no-estan]"))
        == "Sin pareja por SKU ni cantidad"
    )
    assert [texto(c) for c in elementos(no_estan, "[data-no-esta]")] == [
        "BV-2005 · FLETE 1 servicio",
        'BV-2005 · Codo PVC 2" 90 grados 40 pza',
    ]


# ───── Consultas fijas ─────


@pytest.mark.parametrize("quien", ["tomas", "ines"])
def test_la_respuesta_parcial_con_2_y_con_6_marcadas_en_las_mismas_consultas(client, e, quien):
    usuario = getattr(e, quien)
    _parcial(client, usuario, e, "BV-2001", "BV-2002")  # la sesión ya abierta
    dos = _consultas(lambda: _parcial(client, usuario, e, "BV-2001", "BV-2002"))
    seis = _consultas(lambda: _parcial(client, usuario, e, *CINCO, "BV-2006"))
    assert dos == seis


# Lo que dicen la línea que las ligadas ya facturaron completa y el concepto de un grupo.


def test_la_linea_que_las_ligadas_ya_facturaron_completa_lo_dice(client, e):
    # BV-1995, ligada al PE-412, factura completa la línea 3: los 40 codos a $18.90.
    e.factura(
        "BV-1995",
        en_diciembre(1),
        Concepto("CODO-2-90", "CODO PVC 2 X 90", "40", "pza", "18.90"),
        pedido=e["PE-412"],
    )
    no_vienen = elemento(_pares(client, e.tomas, e, "BV-2001"), "[data-no-vienen]")
    linea_3 = elemento(no_vienen, "[data-linea-de-la-barra=3]")
    assert texto(elemento(linea_3, "[data-facturada-completa]")) == "facturada completa"
    assert elementos(linea_3, "[data-no-viene]") == []
    # Control: la línea 2, a la que aún le queda, no viene en esta factura.
    linea_2 = elemento(no_vienen, "[data-linea-de-la-barra=2]")
    assert texto(elemento(linea_2, "[data-no-viene]")) == "no viene en esta factura"
    assert elementos(linea_2, "[data-facturada-completa]") == []


def test_la_linea_devuelta_entera_a_la_que_nada_se_le_facturo_no_viene_en_esta_factura(client, e):
    """PE-433: «Válvula check 2 pulg», 10 pza recibidas y devueltas las 10, y «Niple 2 pulg», 4
    pza sin recibir. La válvula ya no sigue pedida y nadie se la facturó: no quedó «facturada
    completa»."""
    e.pedido(
        "PE-433",
        e.torre_arce,
        (
            Linea("Válvula check 2 pulg", "10", "pza", "500.00", recibido="10"),
            Linea("Niple 2 pulg", "4", "pza", "45.00"),
        ),
    )
    e.devolver_lo_recibido("PE-433")

    pares = _pares(client, e.tomas, e, "BV-2012", folio="PE-433", barra="desplegada")
    no_vienen = elemento(pares, "[data-no-vienen]")

    devuelta = elemento(no_vienen, "[data-linea-de-la-barra=1]")
    assert _de_la_linea(devuelta, "pedido") == "sin SKU · 0 pza × $500.00"
    assert _de_la_linea(devuelta, "recibido") == "recibido 0 · ya facturado 0"
    assert texto(elemento(devuelta, "[data-no-viene]")) == "no viene en esta factura"
    assert texto(elemento(devuelta, "[data-lo-que-le-queda]")) == "queda 0 pza"
    assert "facturada completa" not in no_vienen
    # Control: la línea 2, que sigue pedida entera, dice lo mismo con lo que le queda.
    niple = elemento(no_vienen, "[data-linea-de-la-barra=2]")
    assert texto(elemento(niple, "[data-no-viene]")) == "no viene en esta factura"
    assert texto(elemento(niple, "[data-lo-que-le-queda]")) == "queda 4 pza"


def test_la_linea_que_las_ligadas_rebasaron_no_viene_y_dice_por_cuanto_rebasa(client, e):
    """Al PE-98 se le liga «Mortero» 12 bulto a $10.00 (por precio con la línea 2), y seguían
    pedidos 10: está facturada de más, no «facturada completa»."""
    e.factura(
        "BV-1960",
        en_diciembre(1),
        Concepto("", "MORTERO", "12", "bulto", "10.00"),
        pedido=e["PE-98"],
    )

    pares = _pares(client, e.tomas, e, "BV-2012", folio="PE-98", barra="desplegada")
    no_vienen = elemento(pares, "[data-no-vienen]")

    rebasada = elemento(no_vienen, "[data-linea-de-la-barra=2]")
    assert _de_la_linea(rebasada, "recibido") == "recibido 0 · ya facturado 12 (BV-1960)"
    assert texto(elemento(rebasada, "[data-no-viene]")) == "no viene en esta factura"
    assert texto(elemento(rebasada, "[data-lo-que-le-queda]")) == "rebasa por 2 bulto"
    assert "facturada completa" not in no_vienen
    # Control: a la línea 1 nada se le ha facturado y le queda todo.
    block = elemento(no_vienen, "[data-linea-de-la-barra=1]")
    assert texto(elemento(block, "[data-lo-que-le-queda]")) == "queda 500 pza"


def test_el_concepto_de_un_grupo_dice_con_que_otra_linea_va(client, e):
    cinta = Linea('Cinta teflón ½"', "10", "pza", "12.00", sku="TEF-12")
    e.pedido("PE-420", e.torre_arce, (cinta, cinta))
    e.factura("BV-2026", en_diciembre(14), Concepto("TEF-12", "CINTA TEFLON", "20", "pza", "12.00"))
    pares = _pares(client, e.tomas, e, "BV-2026", folio="PE-420")
    for numero, otra in ((1, "la línea 2"), (2, "la línea 1")):
        par = elemento(_linea(pares, numero), "[data-par=BV-2026]")
        assert texto(elemento(par, "[data-en-grupo]")) == f"en grupo con {otra}"
    # Control: los pares de BV-2001, cada uno con su línea, no dicen grupo.
    assert "data-en-grupo" not in _pares(client, e.tomas, e, "BV-2001")


# El título de los pares nombra las que se comparan; sin ninguna, va sin folios.


def test_el_titulo_nombra_las_marcadas_que_se_comparan(client, e):
    pares = _pares(client, e.tomas, e, "BV-2001", "BV-2002")
    assert texto(elemento(pares, "[data-titulo]")) == "Comparación por línea · BV-2001, BV-2002"


def test_con_solo_la_de_otra_moneda_el_titulo_va_sin_folios(client, e):
    pares = _pares(client, e.tomas, e, "BV-2009")
    assert texto(elemento(pares, "[data-titulo]")) == "Comparación por línea"
    # Control: con el anticipo, que sí se suma, su folio va en el título; la de otra moneda, no.
    con_el_anticipo = _pares(client, e.tomas, e, "BV-2007", "BV-2009")
    assert texto(elemento(con_el_anticipo, "[data-titulo]")) == "Comparación por línea · BV-2007"

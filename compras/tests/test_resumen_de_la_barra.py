"""El resumen por veredicto de la barra plegada de «Pedidos por facturar» (ticket #158, spec
#150): cuenta los conceptos de las marcadas que se ligan por el veredicto de su comparación,
no las líneas: «N conceptos: N coinciden en todo · N sin asegurar · N con diferencias · N no
están en el pedido». El empate y el concepto sin desglose cuentan como «sin asegurar»; el
anticipo no se cuenta, y las cuentas en cero no salen. A quien no ve costos le cuenta con el
veredicto que él ve, sin la casilla de precio: nunca «coinciden en todo».

Los datos son los comunes de la spec (`compras.tests.ligar_en_facturas`)."""

import pytest
from django.urls import reverse

from compras.tests.ligar_en_facturas import Concepto, Encinal, en_diciembre, encinal
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

PESTANA = "pedidos_por_facturar"

CINCO = ("BV-2001", "BV-2002", "BV-2003", "BV-2004", "BV-2005")


@pytest.fixture
def e() -> Encinal:
    return encinal()


def _pestana(client, quien, e: Encinal, *marcadas: str, folio: str = "PE-412") -> str:
    """La pestaña de Encinal con el pedido de `folio` elegido y `marcadas` en la dirección."""
    client.force_login(quien)
    respuesta = client.get(
        reverse("compras:facturas"),
        {
            "empresa": e.encinal.pk,
            "pestana": PESTANA,
            "pedido": e[folio].pk,
            "marcada": [e[f].pk for f in marcadas],
        },
    )
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _resumen(html: str) -> str:
    """El resumen, dentro de la barra plegada (fuera de los pares desplegados)."""
    barra = elemento(html, "[data-barra]")
    return texto(elemento(barra, "[data-resumen]"))


def test_con_las_cinco_cuenta_diez_conceptos_por_su_veredicto(client, e):
    html = _pestana(client, e.tomas, e, *CINCO)
    assert _resumen(html) == (
        "10 conceptos: 2 coinciden en todo · 3 sin asegurar · 4 con diferencias"
        " · 1 no está en el pedido"
    )


def test_con_bv2006_son_once_y_cuatro_sin_asegurar(client, e):
    html = _pestana(client, e.tomas, e, *CINCO, "BV-2006")
    assert _resumen(html) == (
        "11 conceptos: 2 coinciden en todo · 4 sin asegurar · 4 con diferencias"
        " · 1 no está en el pedido"
    )


def test_el_anticipo_de_bv2007_no_se_cuenta(client, e):
    html = _pestana(client, e.tomas, e, *CINCO, "BV-2007")
    assert _resumen(html) == (
        "10 conceptos: 2 coinciden en todo · 3 sin asegurar · 4 con diferencias"
        " · 1 no está en el pedido"
    )
    # Control: el anticipo sí está entre los pares, sin línea del pedido.
    sin_linea = elemento(elemento(html, "[data-barra]"), "[data-sin-linea]")
    assert elementos(sin_linea, "[data-par=BV-2007]")


def test_bv2001_sola_dos_conceptos_y_sin_las_cuentas_en_cero(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001")
    assert _resumen(html) == "2 conceptos: 1 coincide en todo · 1 con diferencias"


def test_el_concepto_sin_desglose_cuenta_sin_asegurar(client, e):
    html = _pestana(client, e.tomas, e, "BV-2013", folio="PE-98")
    assert _resumen(html) == "1 concepto: 1 sin asegurar"


def test_el_empate_cuenta_una_vez_sin_asegurar(client, e):
    # Una abrazadera a $31.00, como la de BV-1991: empata entre la línea 8 y la 9.
    e.factura("BV-2020", en_diciembre(14), Concepto("", "ABRAZADERA", "20", "pza", "31.00"))
    html = _pestana(client, e.tomas, e, "BV-2001", "BV-2020")
    assert _resumen(html) == (
        "3 conceptos: 1 coincide en todo · 1 sin asegurar · 1 con diferencias"
    )
    # Control: el empate sale en los pares de sus dos líneas.
    barra = elemento(html, "[data-barra]")
    for numero in (8, 9):
        linea = elemento(barra, f"[data-linea-de-la-barra={numero}]")
        assert elementos(linea, "[data-par=BV-2020]")


def test_a_ines_le_cuenta_con_su_veredicto_sin_coinciden_en_todo(client, e):
    html = _pestana(client, e.ines, e, *CINCO)
    resumen = _resumen(html)
    assert resumen == "10 conceptos: 6 sin asegurar · 3 con diferencias · 1 no está en el pedido"
    assert "coinciden en todo" not in resumen
    # Control: a Tomás, con las mismas marcadas, sí le salen las que coinciden en todo.
    assert "2 coinciden en todo" in _resumen(_pestana(client, e.tomas, e, *CINCO))


def test_la_respuesta_parcial_de_las_casillas_trae_el_resumen(client, e):
    client.force_login(e.tomas)
    respuesta = client.get(
        reverse("compras:marcadas_al_ligar", args=[e["PE-412"].pk]),
        {"volver": "bandeja", "marcada": [e["BV-2001"].pk]},
        headers={"HX-Request": "true"},
    )
    assert respuesta.status_code == 200
    assert _resumen(respuesta.content.decode()) == (
        "2 conceptos: 1 coincide en todo · 1 con diferencias"
    )


def test_el_resumen_va_en_la_barra_plegada_fuera_de_los_pares(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001")
    pares = elemento(elemento(html, "[data-barra]"), "[data-pares]")
    assert not elementos(pares, "[data-resumen]")
    # Control: los pares sí están, con el tubo de BV-2001.
    assert elementos(elemento(pares, "[data-linea-de-la-barra=1]"), "[data-par=BV-2001]")


# Sin conceptos que contar (solo la de otra moneda, solo el anticipo o las dos), el resumen no sale.


@pytest.mark.parametrize("marcadas", [("BV-2009",), ("BV-2007",), ("BV-2007", "BV-2009")])
def test_sin_conceptos_que_contar_no_sale_el_resumen(client, e, marcadas):
    html = _pestana(client, e.tomas, e, *marcadas)
    barra = elemento(html, "[data-barra]")
    assert elementos(barra, "[data-resumen]") == []
    assert "0 conceptos" not in html
    # Control: la barra sí sale, con sus marcadas.
    assert texto(elemento(barra, "[data-cuantas]")).startswith(f"{len(marcadas)} marcada")

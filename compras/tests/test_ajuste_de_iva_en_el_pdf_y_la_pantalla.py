"""El ajuste de IVA en el PDF y en las pantallas del pedido (spec #681, ticket #684): el PDF dice
el IVA ya ajustado, sin renglón de ajuste, y conserva lo emitido; la pantalla del pedido dice,
junto al IVA, el ajuste que vale hoy, solo a quien ve costos; la lista de pedidos y el encabezado
dicen el total con el ajuste.

El caso base, el del ticket #682: el pedido a Cemex con cemento (4 bultos en Muros E1 y 6 en Muros
E2, a 195, al 16 %) y arena (0.8 m3 en Muros E1, a 380, al 0 %): subtotal 2,254.00, IVA calculado
312.00. Con ajuste de +12.50: IVA 324.50, total 2,578.50.
"""

import io
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from pypdf import PdfReader

from compras import pedidos, recepciones
from compras.tests import test_ajuste_de_iva as base
from cuentas.tests.montos import muestra_monto
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

g, robledo, cemex, almacenista, foto = base.g, base.robledo, base.cemex, base.almacenista, base.foto


def _pedir(g, cemex, robledo, ajuste=None):
    """El pedido del caso base a Cemex, con el cemento al 16 % y la arena al 0 %."""
    base._caso_base(g, cemex)
    return base._pedir(g, cemex, robledo, ajuste)


def _cerrar_con_faltante_el_cemento_de_e2(g, pedido, almacenista, foto):
    """Llega todo menos el cemento de Muros E2, y compras cierra con faltante."""
    llegan = {
        r: r.cantidad
        for r in pedido.renglones.all()
        if r.renglon_de_requisicion.partida != g.muros(2)
    }
    assert sorted(llegan.values()) == [D("0.8"), D("4")]
    recepciones.recibir(almacenista, pedido, llegan, ficha_de_la_foto=foto(pedido))
    recepciones.cerrar_con_faltante(g.compras, pedido)


def _texto_del_pdf(pedido) -> str:
    lector = PdfReader(io.BytesIO(pedidos.pdf(pedido)))
    return " ".join(" ".join(pagina.extract_text() for pagina in lector.pages).split())


def _pantalla(client, quien, pedido) -> str:
    client.force_login(quien)
    respuesta = client.get(reverse("compras:pedido", args=[pedido.pk]))
    assert respuesta.status_code == 200
    return respuesta.text


# El PDF dice el IVA ya ajustado, sin renglón de ajuste, y conserva lo emitido.


def test_el_pdf_dice_el_iva_ya_ajustado_sin_renglon_de_ajuste_de_iva(g, cemex, robledo):
    pedido = _pedir(g, cemex, robledo, "12.50")

    pdf = _texto_del_pdf(pedido)

    for esperado in ("Subtotal $2,254.00", "IVA $324.50", "Total $2,578.50"):
        assert esperado in pdf, esperado
    # Sin el ajuste: IVA 312.00 y total 2,566.00.
    for ausente in ("312.00", "2,566.00", "12.50"):
        assert ausente not in pdf, ausente
    assert "ajuste" not in pdf.lower()


def test_el_pdf_sin_ajuste_de_iva_dice_el_iva_calculado(g, cemex, robledo):
    pedido = _pedir(g, cemex, robledo)

    pdf = _texto_del_pdf(pedido)

    for esperado in ("Subtotal $2,254.00", "IVA $312.00", "Total $2,566.00"):
        assert esperado in pdf, esperado
    assert "ajuste" not in pdf.lower()


def test_el_pdf_conserva_lo_emitido_tras_cerrar_con_faltante(g, cemex, robledo, almacenista, foto):
    pedido = _pedir(g, cemex, robledo, "12.50")

    _cerrar_con_faltante_el_cemento_de_e2(g, pedido, almacenista, foto)

    pedido.refresh_from_db()
    assert pedido.total == D("1213.80")
    pdf = _texto_del_pdf(pedido)
    for esperado in ("Subtotal $2,254.00", "IVA $324.50", "Total $2,578.50"):
        assert esperado in pdf, esperado
    for ausente in ("129.80", "1,213.80"):
        assert ausente not in pdf, ausente


# La pantalla del pedido dice el IVA con el ajuste que vale hoy.


@pytest.mark.parametrize(
    ("ajuste", "iva", "total"),
    [
        ("12.50", "IVA $324.50, con ajuste de +$12.50", "Total $2,578.50"),
        ("-0.40", "IVA $311.60, con ajuste de \N{MINUS SIGN}$0.40", "Total $2,565.60"),
    ],
)
def test_la_pantalla_dice_el_iva_con_su_ajuste_de_iva(
    client, g, cemex, robledo, ajuste, iva, total
):
    pedido = _pedir(g, cemex, robledo, ajuste)

    importes = texto(elemento(_pantalla(client, g.compras, pedido), "[data-importes]"))

    assert iva in importes
    assert total in importes


def test_la_pantalla_dice_el_ajuste_de_iva_que_vale_hoy_tras_cerrar_con_faltante(
    client, g, cemex, robledo, almacenista, foto
):
    pedido = _pedir(g, cemex, robledo, "12.50")
    _cerrar_con_faltante_el_cemento_de_e2(g, pedido, almacenista, foto)

    importes = texto(elemento(_pantalla(client, g.compras, pedido), "[data-importes]"))

    assert "IVA $129.80, con ajuste de +$5.00" in importes
    assert "Total $1,213.80" in importes
    assert "12.50" not in importes


@pytest.mark.parametrize("ajuste", [None, "12.50"])
def test_la_pantalla_lee_los_renglones_del_pedido_una_vez_con_o_sin_ajuste_de_iva(
    client, g, cemex, robledo, ajuste
):
    pedido = _pedir(g, cemex, robledo, ajuste)
    _pantalla(client, g.compras, pedido)

    with CaptureQueriesContext(connection) as hechas:
        pantalla = _pantalla(client, g.compras, pedido)

    # Control: es la pantalla con sus importes.
    assert "Total $2,5" in texto(elemento(pantalla, "[data-importes]"))
    # Una vez, precargados: sus insumos, sus importes y su cuadre salen de ahí. Sin precargarlos,
    # sus importes los leían cuatro veces más (con el ajuste de IVA, ocho), y el cuadre otra.
    de_renglones = [c for c in hechas if 'FROM "compras_renglondepedido"' in c["sql"]]
    assert len(de_renglones) == 1


def test_un_pedido_sin_ajuste_de_iva_no_dice_nada_del_ajuste_de_iva(client, g, cemex, robledo):
    pedido = _pedir(g, cemex, robledo)

    importes = texto(elemento(_pantalla(client, g.compras, pedido), "[data-importes]"))

    assert "IVA $312.00 " in importes
    assert "ajuste" not in importes


# Quien no ve costos no ve el ajuste.


def test_quien_no_ve_costos_no_ve_el_ajuste_de_iva(client, g, cemex, robledo, almacenista):
    pedido = _pedir(g, cemex, robledo, "12.50")
    # Control: quien ve costos sí lo ve, junto al IVA.
    importes = texto(elemento(_pantalla(client, g.compras, pedido), "[data-importes]"))
    assert "con ajuste de +$12.50" in importes

    pantalla = _pantalla(client, almacenista, pedido)

    # El menú trae «Ajustes y conteos» del almacén: fuera de él, ni una mención del ajuste.
    assert "con ajuste" not in pantalla
    assert "ajuste" not in texto(elemento(pantalla, "#contenido")).lower()
    assert not muestra_monto(pantalla, D("324.50"))
    insumos = texto(elemento(pantalla, "[data-insumos]"))
    for descripcion in (g.insumo("MAT-CEM").descripcion, g.insumo("MAT-ARE").descripcion):
        assert descripcion in insumos, descripcion


# La lista de pedidos y el encabezado dicen el total con el ajuste.


def test_la_lista_y_el_encabezado_dicen_el_total_con_el_ajuste_de_iva(client, g, cemex, robledo):
    pedido = _pedir(g, cemex, robledo, "12.50")
    client.force_login(g.compras)

    lista = client.get(reverse("compras:pedidos", args=[g.obra.pk])).text
    renglon = elemento(lista, f"[data-pedido-en-la-lista={pedido.pk}]")
    encabezado = elemento(_pantalla(client, g.compras, pedido), "[data-total-con-iva]")

    assert texto(elemento(renglon, "[data-total-con-iva]")) == "$2,578.50"
    assert texto(encabezado) == "Total $2,578.50 con IVA"

"""El número de «Pedidos por facturar», abaratado (spec #187, ticket #198): la base descarta los
pedidos ya facturados completos antes de leer sus renglones (`por_pagar.con_falta_por_facturar`),
y quien usa la pantalla ve los mismos pedidos y el mismo número que antes. Todo se prueba en la
pantalla de Facturas.

Los datos comunes son los de `ligar_en_facturas.encinal`, más un proveedor propio, Ferretería del
Valle, con una factura por ligar: cada caso pone sus pedidos con él y abre la pestaña con el filtro
en él, así que la lista y el número son solo los del caso. Salvo que el caso diga otra cosa, cada
pedido es de $5,800.00 con IVA."""

import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from cfdi import estatus
from compras import proveedores
from compras.models import CfdiRelacionado, Comprobante, Pedido, TipoDeComprobante
from compras.tests.ligar_en_facturas import (
    PESTANA,
    Concepto,
    Encinal,
    Linea,
    en_diciembre,
    encinal,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

VALLE = "FVA190505IJ5"
DE_5800 = (Linea("Válvula de compuerta", "1", "pza", "5000.00"),)
EGRESOS_Y_PAGOS = "egresos_y_pagos"


@pytest.fixture
def e() -> Encinal:
    e = encinal()
    e.valle = proveedores.dar_de_alta(e.admin, "Ferretería del Valle", rfc=VALLE)
    proveedores.validar(e.admin, e.valle)
    _factura(e, "FV-1", "116.00")  # la por ligar
    return e


def _pedido(e: Encinal, folio: str, *lineas: Linea, ajuste: str = "0") -> Pedido:
    pedido = e.pedido(folio, e.torre_arce, lineas or DE_5800, proveedor=e.valle)
    Pedido.objects.filter(pk=pedido.pk).update(ajuste_de_iva=D(ajuste))
    return pedido


def _factura(e: Encinal, folio: str, importe: str, pedido=None, **mas) -> Comprobante:
    """Una factura de Ferretería del Valle por `importe` con IVA; con `pedido`, ligada a él."""
    sin_iva = (D(importe) / D("1.16")).quantize(D("0.01"))
    concepto = Concepto("", "MATERIAL DE FERRETERIA", "1", "lote", str(sin_iva))
    factura = e.factura(folio, en_diciembre(3), concepto, emisor=VALLE, pedido=pedido, **mas)
    Comprobante.objects.filter(pk=factura.pk).update(
        trasladados=D(importe) - sin_iva, total=D(importe)
    )
    return factura


def _egreso(e: Encinal, folio: str, importe: str, *acredita: str) -> Comprobante:
    return _factura(e, folio, importe, tipo=TipoDeComprobante.EGRESO, acredita=acredita)


def _sustituye(nuevo: Comprobante, viejo: Comprobante) -> None:
    CfdiRelacionado.objects.create(comprobante=nuevo, tipo_relacion="04", uuid=viejo.uuid)


def _en_el_sat(comprobante: Comprobante, estado: str) -> None:
    Comprobante.objects.filter(pk=comprobante.pk).update(estado=estado)


def _abrir(client, quien, e: Encinal, proveedor=None, pestana: str = PESTANA) -> str:
    client.force_login(quien)
    return _pedir(client, e, proveedor, pestana)


def _pedir(client, e: Encinal, proveedor=None, pestana: str = PESTANA) -> str:
    """La pantalla, como quien ya entró."""
    parametros = {"empresa": e.encinal.pk, "pestana": pestana}
    if proveedor is not None:
        parametros["proveedor"] = proveedor.pk
    respuesta = client.get(reverse("compras:facturas"), parametros)
    assert respuesta.status_code == 200
    return respuesta.text


def _numero(html: str) -> int:
    return int(texto(elemento(html, f"[data-pestana={PESTANA}]")).rsplit(" ", 1)[1])


def _los_que_salen(client, e: Encinal, quien=None, proveedor=None) -> dict[str, str]:
    """{folio: su falta, como se lee} de los renglones de la pestaña (con el filtro en Ferretería
    del Valle, si no se dice otro), y de paso que el número de la pestaña es el de la lista."""
    html = _abrir(client, quien or e.tomas, e, proveedor or e.valle)
    salen = {}
    if elementos(html, "[data-pedidos-por-facturar]"):
        tabla = elemento(html, "[data-pedidos-por-facturar]")
        for folio in re.findall(r'data-pedido-por-facturar="([^"]+)"', tabla):
            renglon = elemento(tabla, f"[data-pedido-por-facturar={folio}]")
            falta = elementos(renglon, "[data-falta]")
            salen[folio] = texto(falta[0]) if falta else ""
    assert _numero(html) == len(salen)
    return salen


# Los bordes del peso.


def test_los_bordes_del_peso(client, e):
    for n, facturado in enumerate(("4798.99", "5798.99", "5799.00", "5800.00", "6960.00")):
        _factura(e, f"FV-{10 + n}", facturado, _pedido(e, f"PE-{701 + n}"))

    assert _los_que_salen(client, e) == {"PE-701": "$1,001.01", "PE-702": "$1.01"}


# El redondeo de la app.


def test_el_iva_va_renglon_por_renglon_al_centavo(client, e):
    tres = [Linea(f"Tornillo {n}", "1", "pza", "10.35") for n in range(3)]  # $36.03
    _factura(e, "FV-10", "35.02", _pedido(e, "PE-701", *tres))
    tres = [Linea(f"Tuerca {n}", "1", "pza", "33.33") for n in range(3)]  # $115.98
    _factura(e, "FV-11", "114.98", _pedido(e, "PE-702", *tres))

    assert _los_que_salen(client, e) == {"PE-701": "$1.01"}


def test_el_ajuste_de_iva_cuenta(client, e):
    mil = Linea("Brida", "1", "pza", "1000.00")
    _factura(e, "FV-10", "1159.01", _pedido(e, "PE-701", mil, ajuste="0.02"))

    assert _los_que_salen(client, e) == {"PE-701": "$1.01"}


def test_del_ajuste_de_iva_cuenta_lo_que_le_toca_a_lo_que_sigue_pedido(client, e):
    seis_de_diez = Linea("Brida", "6", "pza", "1000.00", emitida="10")
    _factura(e, "FV-10", "6958.96", _pedido(e, "PE-701", seis_de_diez, ajuste="-0.05"))

    assert _los_que_salen(client, e) == {"PE-701": "$1.01"}


# Cuenta como facturado lo mismo que el cuadre.


def test_resta_el_egreso_que_solo_acredita_a_sus_ligadas(client, e):
    _factura(e, "FV-10", "5800.00", _pedido(e, "PE-701"))
    _egreso(e, "NV-1", "1160.00", "FV-10")
    _factura(e, "FV-11", "5800.00", _pedido(e, "PE-702"))
    _egreso(e, "NV-2", "1160.00", "FV-11", "FV-1")  # también a la por ligar

    assert _los_que_salen(client, e) == {"PE-701": "$1,160.00"}


def test_resta_el_egreso_que_hereda_lo_que_acreditaba_el_que_sustituye(client, e):
    for pedido, factura, primera in (("PE-701", "FV-10", "NV-1"), ("PE-702", "FV-11", "NV-3")):
        _factura(e, factura, "5800.00", _pedido(e, pedido))
        _en_el_sat(_egreso(e, primera, "1160.00", factura), estatus.CANCELADO)
    _sustituye(_egreso(e, "NV-2", "1160.00"), e["NV-1"])

    # Control: a NV-3, cancelado, no lo sustituye nadie.
    assert _los_que_salen(client, e) == {"PE-701": "$1,160.00"}


def test_resta_el_egreso_en_pesos_que_acredita_una_ligada_en_dolares(client, e):
    """La ligada en dólares no cuenta como facturado, pero el egreso en pesos que la acredita sí
    resta: la base no puede preguntar solo por las que cuentan."""
    for pedido, en_pesos, en_dolares in (
        ("PE-701", "FV-10", "FV-11"),
        ("PE-702", "FV-12", "FV-13"),
    ):
        suyo = _pedido(e, pedido)
        _factura(e, en_pesos, "5800.00", suyo)
        _factura(e, en_dolares, "580.00", suyo, moneda="USD")
    _egreso(e, "NV-1", "1160.00", "FV-11")

    assert _los_que_salen(client, e) == {"PE-701": "$1,160.00"}


def test_no_cuenta_la_que_el_sat_cancelo_o_no_encuentra(client, e):
    for n, estado in enumerate((estatus.CANCELADO, estatus.NO_ENCONTRADO, estatus.VIGENTE)):
        _en_el_sat(_factura(e, f"FV-{10 + n}", "5800.00", _pedido(e, f"PE-{701 + n}")), estado)

    assert _los_que_salen(client, e) == {"PE-701": "$5,800.00", "PE-702": "$5,800.00"}


def test_la_sustituida_no_cuenta(client, e):
    for folio, primera in (("PE-701", 10), ("PE-702", 20)):
        pedido = _pedido(e, folio, Linea("Bomba", "1", "pza", "10000.00"))
        for n in (primera, primera + 1):
            _factura(e, f"FV-{n}", "5800.00", pedido)
    _sustituye(e["FV-11"], e["FV-10"])

    # Control: las dos del PE-702 cuentan.
    assert _los_que_salen(client, e) == {"PE-701": "$5,800.00"}


def test_la_ligada_en_dolares_no_cuenta(client, e):
    _factura(e, "FV-10", "5800.00", _pedido(e, "PE-701"), moneda="USD")
    _factura(e, "FV-11", "5800.00", _pedido(e, "PE-702"))  # control, en pesos

    assert _los_que_salen(client, e) == {"PE-701": "$5,800.00"}


def test_se_mide_contra_lo_que_sigue_pedido(client, e):
    seis_de_diez = Linea("Brida", "6", "pza", "1000.00", emitida="10")
    _factura(e, "FV-10", "6960.00", _pedido(e, "PE-701", seis_de_diez))
    _factura(e, "FV-11", "5800.00", _pedido(e, "PE-702", seis_de_diez))

    assert _los_que_salen(client, e) == {"PE-702": "$1,160.00"}


# Lo que lee.

_DE_RENGLONES = re.compile(r'FROM "compras_renglondepedido".*"pedido_id" IN \(([^)]*)\)')


def _al_abrir(client, e: Encinal, pestana: str) -> tuple[int, list[set[int]], int]:
    """(el número, los pedidos de cada lectura de renglones, cuántas consultas) al abrirla."""
    client.force_login(e.tomas)
    with CaptureQueriesContext(connection) as capturadas:
        html = _pedir(client, e, e.valle, pestana)
    leidos = [
        {int(pk) for pk in pks.split(",")}
        for q in capturadas.captured_queries
        for pks in _DE_RENGLONES.findall(q["sql"])
    ]
    return _numero(html), leidos, len(capturadas)


@pytest.mark.parametrize("pestana", [EGRESOS_Y_PAGOS, PESTANA])
def test_solo_lee_los_renglones_de_los_pedidos_por_facturar(client, e, pestana):
    por_facturar = {_pedido(e, f"PE-{701 + n}").pk for n in range(3)}

    def completos(desde: int, hasta: int):
        """Al centavo o, uno de cada dos, a $1.00: el borde del peso tampoco se lee."""
        for n in range(desde, hasta):
            facturado = "5799.00" if n % 2 else "5800.00"
            _factura(e, f"FV-{1000 + n}", facturado, _pedido(e, f"PE-{2000 + n}"))

    completos(0, 50)
    numero, leidos, con_50 = _al_abrir(client, e, pestana)
    assert numero == 3
    assert leidos.count(por_facturar) == 1  # la lista y el número, en una sola lectura
    assert set().union(*leidos) == por_facturar  # las demás, del pedido elegido, uno de esos

    completos(50, 200)
    numero, leidos, con_200 = _al_abrir(client, e, pestana)
    assert numero == 3
    assert leidos.count(por_facturar) == 1
    assert set().union(*leidos) == por_facturar
    assert con_200 == con_50


# Cada quien, sus pedidos.


def test_tomas_ve_los_de_torre_arce_y_sus_faltas(client, e):
    html = _abrir(client, e.tomas, e)
    tabla = elemento(html, "[data-pedidos-por-facturar]")
    assert re.findall(r'data-pedido-por-facturar="([^"]+)"', tabla) == [
        "PE-98",
        "PE-412",
        "PE-500",
        "PE-1003",
    ]
    assert _numero(html) == 4
    assert len(elementos(tabla, "[data-falta]")) == 4
    assert set(_los_que_salen(client, e, proveedor=e.norte)) == {"PE-500"}


def test_ines_ve_tambien_el_de_bosque_sur_sin_faltas(client, e):
    html = _abrir(client, e.ines, e)
    tabla = elemento(html, "[data-pedidos-por-facturar]")
    assert re.findall(r'data-pedido-por-facturar="([^"]+)"', tabla) == [
        "PE-98",
        "PE-412",
        "PE-500",
        "PE-600",
        "PE-1003",
    ]
    assert _numero(html) == 5
    assert not elementos(html, "[data-falta]")


def test_sin_una_por_ligar_que_siga_contando_no_sale(client, e):
    _pedido(e, "PE-701")
    assert _los_que_salen(client, e) == {"PE-701": "$5,800.00"}  # control: con FV-1 vigente
    _en_el_sat(e["FV-1"], estatus.CANCELADO)
    assert _los_que_salen(client, e) == {}

"""La tabla «Pedidos a {proveedor}» del detalle de una factura en «Por ligar» (ticket #160, spec
#150): sin «Con esta factura» ni su leyenda, por el número del folio y con sus tres cifras (Total,
Ya facturado y Falta por facturar). Cada pedido enlaza a la pestaña «Pedidos por facturar» con él
elegido y la factura marcada, desplegada y resaltada, con su ancla. Salen los mismos pedidos que
antes.

Los datos son los comunes de la spec (`compras.tests.ligar_en_facturas`): Constructora Encinal,
PE-98, PE-412, PE-415 y PE-1003 en Torre Arce, PE-600 en Bosque Sur, y BV-2001 por ligar. PE-415
(falta $0.80) no está por facturar, pero la tabla lo trae hoy, como a todo pedido emitido o cerrado
del proveedor: el ticket pide que salgan los mismos pedidos que hoy, y así sale entre PE-412 y
PE-1003, aunque su caso nombre solo a los otros tres. Con BV-2001
($27,909.60), la cercanía a la falta daría PE-1003, PE-98 y PE-412, y el orden de texto del folio
PE-1003, PE-412 y PE-98: solo el número del folio da PE-98, PE-412 y PE-1003."""

import re
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse

from compras.models import Proveedor
from compras.tests.ligar_en_facturas import Encinal, encinal
from tests.elementos import columnas, elemento, elementos, etiqueta, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def e() -> Encinal:
    return encinal()


def _por_ligar(client, e: Encinal, folio: str = "BV-2001", **mas) -> str:
    """El detalle de `folio` en «Por ligar» de la bandeja de Encinal, como lo ve Tomás."""
    client.force_login(e.tomas)
    respuesta = client.get(
        reverse("compras:facturas"),
        {"empresa": e.encinal.pk, "pestana": "por_ligar", "factura": e[folio].pk, **mas},
    )
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _tabla(html: str) -> str:
    return elemento(elemento(html, "[data-detalle]"), "[data-pedidos-a-proveedor]")


def _filas(html: str) -> list[str]:
    return elementos(_tabla(html), "[data-propuesto]")


def _fila(html: str, folio: str) -> str:
    return next(f for f in _filas(html) if texto(f).split()[0] == folio)


def _enlace(html: str, folio: str) -> str:
    (enlace,) = elementos(_fila(html, folio), "[data-a-ligar]")
    return unescape(re.search(r'href="([^"]*)"', enlace)[1])


# La tabla va por folio, sin «Con esta factura» ni su leyenda, y con sus tres cifras.


def test_va_por_el_numero_del_folio(client, e):
    html = _por_ligar(client, e)

    assert [texto(f).split()[0] for f in _filas(html)] == ["PE-98", "PE-412", "PE-415", "PE-1003"]


def test_el_pe412_trae_su_total_lo_ya_facturado_y_lo_que_falta(client, e):
    fila = _fila(_por_ligar(client, e), "PE-412")

    assert texto(elemento(fila, "[data-total]")) == "$104,673.76"
    assert texto(elemento(fila, "[data-ya-facturado]")) == "$1,403.60"
    assert texto(elemento(fila, "[data-falta-facturar]")) == "$103,270.16"


def test_sin_con_esta_factura_ni_su_leyenda(client, e):
    tabla = _tabla(_por_ligar(client, e))

    assert columnas(tabla) == [
        "Pedido",
        "Obra",
        "Estado",
        "Total",
        "Ya facturado",
        "Falta por facturar",
    ]
    for palabra in ("Con esta factura", "igual", "parcial", "rebasa"):
        assert palabra not in texto(tabla), palabra
    assert "data-con-esta-factura" not in tabla
    assert "Falta por facturar" in texto(tabla)  # control


# Cada pedido enlaza a la pestaña con la factura marcada, desplegada y resaltada.


def test_el_pe412_enlaza_a_la_pestana_con_bv2001_marcada_desplegada_y_resaltada(client, e):
    bv_2001 = e["BV-2001"]
    enlace = _enlace(_por_ligar(client, e), "PE-412")

    direccion = urlsplit(enlace)
    assert direccion.path == reverse("compras:facturas")
    assert direccion.fragment == f"candidata-{bv_2001.pk}"
    assert parse_qs(direccion.query) == {
        "empresa": [str(e.encinal.pk)],
        "pestana": ["pedidos_por_facturar"],
        "pedido": [str(e["PE-412"].pk)],
        "marcada": [str(bv_2001.pk)],
        "desplegada": [str(bv_2001.pk)],
        "resaltada": [str(bv_2001.pk)],
    }

    respuesta = client.get(enlace)
    assert respuesta.status_code == 200
    elegido = elemento(respuesta.content.decode(), "[data-pedido-elegido]")
    assert texto(elemento(elegido, "[data-dato=folio]")).startswith("PE-412")
    por_ligar = elemento(elegido, "[data-facturas-por-ligar]")
    renglon = elemento(por_ligar, f"[data-candidata={bv_2001.pk}]")
    assert f'id="candidata-{bv_2001.pk}"' in etiqueta(renglon, "[data-candidata]")
    assert "checked" in etiqueta(renglon, "[data-casilla]")
    assert elementos(renglon, "[data-cuerpo]")
    assert elementos(por_ligar, "[data-resaltada]") == [renglon]
    # Control: la vecina, sin marcar, sin desplegar y sin resaltar.
    vecina = elemento(por_ligar, f"[data-candidata={e['BV-2002'].pk}]")
    assert "checked" not in etiqueta(vecina, "[data-casilla]")
    assert not elementos(vecina, "[data-cuerpo]")


def test_cada_pedido_enlaza_a_su_pedido_en_la_pestana(client, e):
    html = _por_ligar(client, e)

    for folio in ("PE-98", "PE-412", "PE-415", "PE-1003"):
        consulta = parse_qs(urlsplit(_enlace(html, folio)).query)
        assert consulta["pedido"] == [str(e[folio].pk)], folio


def test_con_el_filtro_del_proveedor_el_enlace_lo_conserva(client, e):
    html = _por_ligar(client, e, proveedor=e.bajio.pk)

    consulta = parse_qs(urlsplit(_enlace(html, "PE-412")).query)
    assert consulta["proveedor"] == [str(e.bajio.pk)]
    # Control: sin el filtro, el enlace no lo lleva.
    sin = parse_qs(urlsplit(_enlace(_por_ligar(client, e), "PE-412")).query)
    assert "proveedor" not in sin


def test_el_filtro_que_llega_a_la_tabla_siempre_es_el_del_pedido(client, e):
    """El enlace conserva el filtro «cuando es el del pedido», y en la tabla siempre lo es: la
    factura del detalle sale de la lista del filtro, la tabla trae los pedidos al RFC de su emisor
    y dos proveedores no comparten RFC."""
    html = _por_ligar(client, e, proveedor=e.bajio.pk)

    folios = [texto(f).split()[0] for f in _filas(html)]
    assert folios == ["PE-98", "PE-412", "PE-415", "PE-1003"]
    for folio in folios:
        assert e[folio].proveedor_id == e.bajio.pk, folio
        consulta = parse_qs(urlsplit(_enlace(html, folio)).query)
        assert consulta["proveedor"] == [str(e.bajio.pk)], folio
    # Con el filtro de Aceros del Norte, BV-2001 no está en la lista: el detalle es el de su
    # AN-55 y la tabla, la de su PE-500, con su filtro.
    html = _por_ligar(client, e, proveedor=e.norte.pk)
    elegida = texto(elemento(elemento(html, "[data-detalle]"), "#factura-elegida"))
    assert elegida.startswith("AN-55 ")
    assert [texto(f).split()[0] for f in _filas(html)] == ["PE-500"]
    assert parse_qs(urlsplit(_enlace(html, "PE-500")).query)["proveedor"] == [str(e.norte.pk)]
    # Y no cabe otro proveedor con el RFC de Materiales del Bajío: lo impide su restricción.
    with pytest.raises(IntegrityError, match="proveedor_unico_por_rfc"), transaction.atomic():
        Proveedor.objects.create(
            nombre="Materiales del Bajío Sucursal", rfc=e.bajio.rfc, dado_de_alta_por=e.admin
        )
    # Control: con otro RFC, sí cabe.
    Proveedor.objects.create(
        nombre="Materiales del Bajío Sucursal", rfc="MBS190505JK5", dado_de_alta_por=e.admin
    )
    assert Proveedor.objects.filter(rfc__in=[e.bajio.rfc, "MBS190505JK5"]).count() == 2


# Salen los mismos pedidos que hoy.


def test_para_tomas_no_sale_el_pe600_de_bosque_sur(client, e):
    html = _por_ligar(client, e)

    folios = [texto(f).split()[0] for f in _filas(html)]
    assert "PE-600" not in folios
    assert {"PE-98", "PE-412", "PE-1003"} <= set(folios)  # control: los tres de Torre Arce
    assert texto(elemento(_tabla(html), "[data-otros-pedidos]")) == (
        "Hay 1 pedido más de este proveedor en obras que no ves."
    )

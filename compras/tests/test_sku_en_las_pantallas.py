"""El SKU del proveedor en las pantallas (spec #86, ticket #87): la del pedido, la de recibir y la
de una recepción lo muestran en la fila del insumo del pedido; la que no lleva no dice ninguno.

Caso base: en Bosques Arboleda, R-1 pide varilla corrugada (ACE-038) 0.8 m3 y cemento gris
(CEM-50) 4 bultos para los muros del Edificio 1; Cemex los cotiza a 380 y 195 y se le piden. La
varilla lleva el SKU «VAR-38», escrito directo en sus renglones; el cemento, ninguno.
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import cotizaciones, empresas, pedidos, proveedores
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido
from compras.tests.utiles import (
    arboleda,
    con_sku,
    recibido_entero,
    requisitar,
    varilla_y_cemento_del_sku,
)
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision 3810"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


def _pedido(g, *, sku_de_la_varilla: str):
    """El pedido del caso base, emitido, con `sku_de_la_varilla` en los renglones de la varilla
    (vacío: sin SKU, como los pedidos de antes de la migración)."""
    varilla, cemento = varilla_y_cemento_del_sku(g)
    requisitar(g, (g.muros(1), "ACE-038", "0.8"), (g.muros(1), "CEM-50", "4"))
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    cotizaciones.capturar(
        g.compras, g.obra, cemex, [Precio(varilla, D("380")), Precio(cemento, D("195"))]
    )
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    assert pedido.estado == EstadoDePedido.EMITIDO
    if sku_de_la_varilla:
        con_sku(pedido, varilla, sku_de_la_varilla)
    return pedido


def _filas(html: str, selector: str, nombre: str = "[data-insumo]") -> dict[str, str]:
    """Las filas `selector` de la pantalla, por la primera palabra de la descripción de su insumo
    (en `nombre`, dentro de la fila)."""
    return {texto(elemento(fila, nombre)).split(" ")[0]: fila for fila in elementos(html, selector)}


def _del_pedido(client, g, pedido) -> dict[str, str]:
    client.force_login(g.compras)
    respuesta = client.get(reverse("compras:pedido", args=[pedido.pk]))
    assert respuesta.status_code == 200
    return _filas(
        respuesta.content.decode(), "[data-detalle-del-insumo]", "[data-encabezado-del-insumo]"
    )


def _de_recibir(client, almacenista, pedido) -> dict[str, str]:
    client.force_login(almacenista)
    respuesta = client.get(reverse("compras:recibir", args=[pedido.pk]))
    assert respuesta.status_code == 200
    return _filas(respuesta.content.decode(), "[data-insumo-del-pedido]")


def _de_la_recepcion(client, almacenista, recepcion) -> dict[str, str]:
    client.force_login(almacenista)
    respuesta = client.get(reverse("compras:recepcion", args=[recepcion.pk]))
    assert respuesta.status_code == 200
    return _filas(respuesta.content.decode(), "[data-insumo-recibido]")


def _sin_sku(fila: str) -> None:
    # Ni el de la varilla, tampoco en el campo para corregirlo (ticket #89), que sale vacío.
    assert "data-sku" not in fila
    assert "VAR-38" not in fila
    # Ese formulario dice «SKU» aunque el insumo no lleve: el texto de la fila se lee sin él.
    if "data-corregir-sku" in fila:
        fila = fila.replace(elemento(fila, "[data-corregir-sku]"), "")
    assert "SKU" not in texto(fila)


def test_la_pantalla_del_pedido_muestra_el_sku_en_la_fila_de_su_insumo(client, g):
    pedido = _pedido(g, sku_de_la_varilla="VAR-38")

    filas = _del_pedido(client, g, pedido)

    assert texto(elemento(filas["Varilla"], "[data-sku]")) == "SKU VAR-38"
    _sin_sku(filas["Cemento"])


def test_recibir_muestra_el_sku_en_la_fila_de_su_insumo(client, g, almacenista):
    pedido = _pedido(g, sku_de_la_varilla="VAR-38")

    filas = _de_recibir(client, almacenista, pedido)

    assert texto(elemento(filas["Varilla"], "[data-sku]")) == "SKU VAR-38"
    _sin_sku(filas["Cemento"])


def test_la_recepcion_muestra_el_sku_en_la_fila_de_su_insumo(
    client, g, almacenista, archivos_en_memoria
):
    pedido = _pedido(g, sku_de_la_varilla="VAR-38")
    recepcion = recibido_entero(almacenista, pedido, archivos_en_memoria, FOTO)

    filas = _de_la_recepcion(client, almacenista, recepcion)

    assert texto(elemento(filas["Varilla"], "[data-sku]")) == "SKU VAR-38"
    _sin_sku(filas["Cemento"])


def test_un_pedido_de_antes_de_la_migracion_sale_sin_sku_y_sin_error(
    client, g, almacenista, archivos_en_memoria
):
    pedido = _pedido(g, sku_de_la_varilla="")
    pantallas = [_del_pedido(client, g, pedido), _de_recibir(client, almacenista, pedido)]
    recepcion = recibido_entero(almacenista, pedido, archivos_en_memoria, FOTO)
    pantallas.append(_de_la_recepcion(client, almacenista, recepcion))

    for filas in pantallas:
        assert set(filas) == {"Varilla", "Cemento"}
        for fila in filas.values():
            _sin_sku(fila)

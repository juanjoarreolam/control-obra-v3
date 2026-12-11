"""Corregir el SKU desde la pantalla del pedido (spec #86, ticket #89): quien edita pedidos en la
obra ve, en el encabezado de cada insumo del pedido, el formulario para corregir su SKU; quien solo
ve pedidos no lo ve, y si manda la corrección de todos modos, se rechaza.

Caso base: en Bosques Arboleda, R-1 pide varilla corrugada (ACE-038) 0.8 m3 y cemento gris
(CEM-50) 4 bultos para los muros del Edificio 1; Cemex los cotiza a 380 y 195 y se le piden. La
varilla lleva el SKU «VAR-38» y el cemento «CEM-50», escritos directo en sus renglones.
"""

import re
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
from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario
from tests.elementos import elemento, elementos, mensajes_con_su_nivel, texto
from tests.envio import lo_que_manda

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def pedido(g):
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
    con_sku(pedido, varilla, "VAR-38")
    con_sku(pedido, cemento, "CEM-50")
    return pedido


@pytest.fixture
def ve_pedidos(g):
    """Un rol a la medida que solo ve los pedidos de la obra."""
    return con_rol(
        crear_administrador("admin-del-rol"),
        crear_usuario("ve-pedidos"),
        g.obra,
        Accion.VER_PEDIDOS,
    )


def _pantalla(client, usuario, pedido) -> str:
    client.force_login(usuario)
    respuesta = client.get(reverse("compras:pedido", args=[pedido.pk]))
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _filas(html: str) -> dict[str, str]:
    """El detalle de cada insumo del pedido, por la primera palabra de su descripción."""
    return {
        texto(elemento(fila, "[data-encabezado-del-insumo]")).split(" ")[0]: fila
        for fila in elementos(html, "[data-detalle-del-insumo]")
    }


def _skus(pedido) -> dict[str, set[str]]:
    return {
        descripcion: set(
            pedido.renglones.filter(descripcion=descripcion).values_list("sku", flat=True)
        )
        for descripcion in ("Varilla corrugada", "Cemento gris")
    }


def test_compras_corrige_el_sku_desde_la_fila_de_su_insumo(client, g, pedido):
    filas = _filas(_pantalla(client, g.compras, pedido))
    envio = dict(lo_que_manda(filas["Varilla"], "[data-corregir-sku]"))
    assert envio["sku"] == "VAR-38"  # precargado con el que tiene

    respuesta = client.post(
        reverse("compras:corregir_sku", args=[pedido.pk]), {**envio, "sku": "VAR-038"}, follow=True
    )

    assert respuesta.redirect_chain[-1][0] == reverse("compras:pedido", args=[pedido.pk])
    pantalla = respuesta.content.decode()
    assert ("SKU de «Varilla corrugada» corregido: VAR-038.", "success") in mensajes_con_su_nivel(
        pantalla
    )
    filas = _filas(pantalla)
    assert texto(elemento(filas["Varilla"], "[data-sku]")) == "SKU VAR-038"
    assert texto(elemento(filas["Cemento"], "[data-sku]")) == "SKU CEM-50"
    assert _skus(pedido) == {"Varilla corrugada": {"VAR-038"}, "Cemento gris": {"CEM-50"}}


def test_el_formulario_de_cada_insumo_trae_su_sku_y_corrige_el_suyo(client, g, pedido):
    filas = _filas(_pantalla(client, g.compras, pedido))
    assert list(filas) == ["Varilla", "Cemento"]  # el cemento no es el primer insumo
    envio = dict(lo_que_manda(filas["Cemento"], "[data-corregir-sku]"))
    assert envio["sku"] == "CEM-50"  # precargado con el suyo, no con el de la varilla

    respuesta = client.post(
        reverse("compras:corregir_sku", args=[pedido.pk]), {**envio, "sku": "CEM-050"}, follow=True
    )

    pantalla = respuesta.content.decode()
    assert ("SKU de «Cemento gris» corregido: CEM-050.", "success") in mensajes_con_su_nivel(
        pantalla
    )
    filas = _filas(pantalla)
    assert texto(elemento(filas["Cemento"], "[data-sku]")) == "SKU CEM-050"
    assert texto(elemento(filas["Varilla"], "[data-sku]")) == "SKU VAR-38"
    assert _skus(pedido) == {"Varilla corrugada": {"VAR-38"}, "Cemento gris": {"CEM-050"}}


def test_corregir_a_vacio_dice_que_quedo_sin_sku(client, g, pedido):
    compras = _filas(_pantalla(client, g.compras, pedido))["Varilla"]
    envio = dict(lo_que_manda(compras, "[data-corregir-sku]"))

    respuesta = client.post(
        reverse("compras:corregir_sku", args=[pedido.pk]), {**envio, "sku": ""}, follow=True
    )

    pantalla = respuesta.content.decode()
    assert (
        "SKU de «Varilla corrugada» corregido: (sin SKU).",
        "success",
    ) in mensajes_con_su_nivel(pantalla)
    filas = _filas(pantalla)
    assert "data-sku" not in filas["Varilla"]
    # Control: el cemento conserva el suyo.
    assert texto(elemento(filas["Cemento"], "[data-sku]")) == "SKU CEM-50"


def test_quien_edita_pedidos_en_otra_obra_no_corrige_el_de_esta(client, g, pedido):
    otra = arboleda(obra="Bosques Encino", sufijo="-encino")
    assert puede(otra.compras, Accion.EDITAR_PEDIDOS, otra.obra)  # edita pedidos, en la suya
    compras = _filas(_pantalla(client, g.compras, pedido))["Varilla"]
    envio = {**dict(lo_que_manda(compras, "[data-corregir-sku]")), "sku": "VAR-038"}
    url = reverse("compras:corregir_sku", args=[pedido.pk])

    client.force_login(otra.compras)
    respuesta = client.post(url, envio)

    assert respuesta.status_code == 403
    assert _skus(pedido)["Varilla corrugada"] == {"VAR-38"}
    # Control: con el mismo rol en esta obra, el mismo envío sí corrige.
    asignar(otra.compras, "compras", g.obra)
    respuesta = client.post(url, envio)
    assert respuesta.status_code == 302
    assert _skus(pedido)["Varilla corrugada"] == {"VAR-038"}


def test_quien_solo_ve_pedidos_no_ve_el_formulario_y_si_lo_manda_se_rechaza(
    client, g, pedido, ve_pedidos
):
    pantalla = _pantalla(client, ve_pedidos, pedido)
    assert "data-corregir-sku" not in pantalla
    # Control: la pantalla sí trae el insumo y su SKU.
    assert texto(elemento(_filas(pantalla)["Varilla"], "[data-sku]")) == "SKU VAR-38"
    # Y compras, con los mismos datos, sí ve el formulario.
    compras = _filas(_pantalla(client, g.compras, pedido))["Varilla"]
    envio = dict(lo_que_manda(compras, "[data-corregir-sku]"))

    client.force_login(ve_pedidos)
    respuesta = client.post(
        reverse("compras:corregir_sku", args=[pedido.pk]), {**envio, "sku": "VAR-038"}
    )

    assert respuesta.status_code == 403
    assert _skus(pedido)["Varilla corrugada"] == {"VAR-38"}


def test_corregir_sku_es_un_boton_secundario_en_cada_insumo(client, g, pedido):
    """DESIGN.md pide un solo botón principal por pantalla: «Corregir SKU», que sale en cada insumo
    del pedido, va como secundario, como las demás acciones que se repiten."""
    filas = _filas(_pantalla(client, g.compras, pedido))
    assert sorted(filas) == ["Cemento", "Varilla"]

    for fila in filas.values():
        boton = re.search(r'<summary\b[^>]*class="([^"]*)"', elemento(fila, "[data-corregir-sku]"))
        assert boton.group(1).split() == ["boton", "boton--secundario"]


def test_el_campo_deja_escribir_justo_lo_que_acepta_el_servidor(client, g, pedido):
    """El tope del campo (`maxlength`) es el del servidor (`TOPE_DEL_SKU`): con él se guarda y con
    uno más se rechaza."""
    fila = _filas(_pantalla(client, g.compras, pedido))["Varilla"]
    campo = re.search(r'<input[^>]*name="sku"[^>]*>', elemento(fila, "[data-corregir-sku]"))
    tope = int(re.search(r'maxlength="(\d+)"', campo.group(0)).group(1))
    envio = dict(lo_que_manda(fila, "[data-corregir-sku]"))
    url = reverse("compras:corregir_sku", args=[pedido.pk])

    client.post(url, {**envio, "sku": "V" * (tope + 1)})
    assert _skus(pedido)["Varilla corrugada"] == {"VAR-38"}

    client.post(url, {**envio, "sku": "V" * tope})
    assert _skus(pedido)["Varilla corrugada"] == {"V" * tope}


def test_el_mismo_sku_dice_que_no_cambio(client, g, pedido):
    compras = _filas(_pantalla(client, g.compras, pedido))["Varilla"]
    envio = dict(lo_que_manda(compras, "[data-corregir-sku]"))

    respuesta = client.post(reverse("compras:corregir_sku", args=[pedido.pk]), envio, follow=True)

    assert ("El SKU de «Varilla corrugada» no cambió.", "info") in mensajes_con_su_nivel(
        respuesta.content.decode()
    )


def test_en_un_pedido_cerrado_compras_lo_corrige_y_quien_solo_ve_pedidos_no(
    client, g, pedido, ve_pedidos, archivos_en_memoria
):
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    recibido_entero(almacenista, pedido, archivos_en_memoria, b"\xff\xd8\xff remision 3811")
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO
    url = reverse("compras:corregir_sku", args=[pedido.pk])

    # Quien solo ve pedidos no ve el formulario, aunque sí el insumo y su SKU.
    pantalla = _pantalla(client, ve_pedidos, pedido)
    assert "data-corregir-sku" not in pantalla
    assert texto(elemento(_filas(pantalla)["Varilla"], "[data-sku]")) == "SKU VAR-38"
    # Control: compras sí lo ve en el pedido cerrado.
    compras = _filas(_pantalla(client, g.compras, pedido))["Varilla"]
    envio = {**dict(lo_que_manda(compras, "[data-corregir-sku]")), "sku": "VAR-038"}

    # Y si lo manda de todos modos, se rechaza.
    client.force_login(ve_pedidos)
    assert client.post(url, envio).status_code == 403
    assert _skus(pedido)["Varilla corrugada"] == {"VAR-38"}

    client.force_login(g.compras)
    respuesta = client.post(url, envio, follow=True)

    pantalla = respuesta.content.decode()
    assert ("SKU de «Varilla corrugada» corregido: VAR-038.", "success") in mensajes_con_su_nivel(
        pantalla
    )
    assert texto(elemento(_filas(pantalla)["Varilla"], "[data-sku]")) == "SKU VAR-038"
    assert _skus(pedido) == {"Varilla corrugada": {"VAR-038"}, "Cemento gris": {"CEM-50"}}
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO


def test_en_un_pedido_cancelado_no_se_ofrece_y_si_se_manda_se_rechaza_con_un_mensaje(
    client, g, pedido
):
    compras = _filas(_pantalla(client, g.compras, pedido))["Varilla"]
    envio = dict(lo_que_manda(compras, "[data-corregir-sku]"))
    pedidos.cancelar(g.compras, pedido, "Otro precio")

    pantalla = _pantalla(client, g.compras, pedido)
    assert "data-corregir-sku" not in pantalla
    respuesta = client.post(
        reverse("compras:corregir_sku", args=[pedido.pk]), {**envio, "sku": "VAR-038"}, follow=True
    )

    assert (
        "El pedido CA-1 ya está cancelado: su SKU no se corrige.",
        "error",
    ) in mensajes_con_su_nivel(respuesta.content.decode())
    assert _skus(pedido)["Varilla corrugada"] == {"VAR-38"}

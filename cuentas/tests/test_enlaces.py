"""A dónde se puede llevar a un usuario con un destino que llega de fuera (`cuentas.enlaces`): solo
a una ruta de la app, que empieza con su diagonal."""

import pytest
from django.test import RequestFactory

from cuentas import enlaces


@pytest.mark.parametrize(
    "destino", ["/", "/compras/proveedores/7/", "/compras/facturas/?pestana=por-validar&p=2"]
)
def test_una_ruta_de_la_app_se_queda_como_llego(destino):
    assert enlaces.interno(destino) == destino


@pytest.mark.parametrize(
    "destino",
    [
        "",
        "https://otro.sitio/",
        "//otro.sitio/",
        "/\\otro.sitio",
        "javascript:alert(1)",
        # Sin la diagonal no es una ruta: `redirect` lo buscaría como el nombre de una vista.
        "x",
        "NaN",
        "-1",
        "9999-12-31",
        "compras:pedidos",
        "proveedores/7/",
        "?pestana=por-validar",
        " /compras/",
    ],
)
def test_lo_demas_no_es_un_destino(destino):
    assert enlaces.interno(destino) == ""


@pytest.mark.parametrize(
    ("destino", "queda"),
    [
        ("/compras/", "/compras/?proveedor=7"),
        ("/compras/?p=2&q=", "/compras/?p=2&q=&proveedor=7"),
        ("/compras/?proveedor=3&p=2#abajo", "/compras/?p=2&proveedor=7#abajo"),
    ],
)
def test_con_un_campo_mas_conserva_lo_que_traia_y_cambia_el_repetido(destino, queda):
    assert enlaces.con(destino, proveedor=7) == queda


def test_el_siguiente_de_la_direccion_llega_ya_validado():
    de_la_direccion = RequestFactory().get

    assert enlaces.siguiente(de_la_direccion("/", {"siguiente": "/obras/"})) == "/obras/"
    assert enlaces.siguiente(de_la_direccion("/", {"siguiente": "x"})) == ""
    assert enlaces.siguiente(de_la_direccion("/")) == ""

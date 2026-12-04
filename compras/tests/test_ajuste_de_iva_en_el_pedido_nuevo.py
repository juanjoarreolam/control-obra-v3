"""La casilla del ajuste de IVA en el pedido nuevo (spec #681, ticket #683): quien ve costos escribe
el ajuste de todo el pedido, el pedido lo guarda y el total de la barra lo suma; quien no ve costos
no tiene la casilla y lo que mande se ignora; un error regresa con lo escrito.

El caso base: R-1 pide cemento gris 4 bultos en Muros E1 y 6 en Muros E2; R-2 pide arena 0.8 m3 en
Muros E1. Cemex cotiza el cemento a $195 el bulto al 16 % y la arena a $380 el m3 al 0 %. Importes
$2,254.00, IVA calculado $312.00: sin ajuste, el total es $2,566.00.
"""

import re
from decimal import Decimal as D
from html.parser import HTMLParser

import pytest

from compras.models import Pedido
from compras.tests import test_ajuste_de_iva as base
from compras.tests import test_pedido_nuevo_por_insumo as por_insumo
from compras.tests.utiles import clave_en_el_pedido_nuevo
from cuentas.acciones import Accion
from cuentas.models import Rol
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

g, robledo, cemex = base.g, base.robledo, base.cemex
_url = por_insumo._url


@pytest.fixture
def caso(g, cemex, robledo):
    base._caso_base(g, cemex)
    return g


@pytest.fixture
def sin_costos(caso):
    """El rol de compras sin el permiso de ver costos."""
    rol = Rol.objects.get(clave="compras")
    rol.permisos = [p for p in rol.permisos if p != Accion.VER_COSTOS]
    rol.save()
    return caso


def _envio(client, caso, url, empresa, *, cemento="16", arena="0", **cambios) -> dict:
    """Lo que manda el navegador con el formulario recién abierto
    (`test_pedido_nuevo_por_insumo._envio`), el cemento y la arena del caso a esas tasas, con
    `cambios` encima."""
    tasas = {
        f"iva-{clave_en_el_pedido_nuevo(caso.insumo(clave))}": tasa
        for clave, tasa in (("MAT-CEM", cemento), ("MAT-ARE", arena))
    }
    return por_insumo._envio(client, url, empresa, **tasas, **cambios)


class _LaCasilla(HTMLParser):
    """Los atributos del `<input name="ajuste_de_iva">`, en el orden que sea."""

    atributos: dict[str, str | None] | None = None

    def handle_starttag(self, etiqueta, atributos):
        if etiqueta == "input" and ("name", "ajuste_de_iva") in atributos:
            self.atributos = dict(atributos)


def _la_casilla(html: str) -> dict[str, str | None]:
    """Los atributos de la casilla del ajuste de IVA, dentro de su bloque de la barra."""
    lector = _LaCasilla()
    lector.feed(elemento(html, "[data-ajuste-de-iva]"))
    assert lector.atributos is not None, "no está la casilla del ajuste de IVA"
    return lector.atributos


def _casilla(html: str) -> str:
    """Lo que dice la casilla del ajuste de IVA."""
    return _la_casilla(html).get("value") or ""


def _total_de_la_barra(html: str) -> str:
    return texto(elemento(elemento(html, "[data-total-del-pedido]"), "[data-total]"))


# Quien ve costos.


@pytest.mark.parametrize(
    ("escrito", "ajuste", "total"),
    [
        ("12.50", D("12.50"), D("2578.50")),
        ("-0.40", D("-0.40"), D("2565.60")),
        ("", D("0.00"), D("2566.00")),
    ],
)
def test_quien_ve_costos_escribe_el_ajuste_de_iva_y_el_pedido_lo_guarda(
    client, caso, cemex, robledo, escrito, ajuste, total
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)

    respuesta = client.post(url, _envio(client, caso, url, robledo, ajuste_de_iva=escrito))

    assert respuesta.status_code == 302
    pedido = Pedido.objects.get()
    assert pedido.ajuste_de_iva == ajuste
    assert pedido.total == total


def test_quien_ve_costos_tiene_la_casilla_junto_al_total(client, caso, cemex):
    client.force_login(caso.compras)

    html = client.get(_url(caso, cemex)).text

    # La casilla y el total con IVA van juntos en la barra de envío.
    barra = elemento(html, "[data-envio]")
    casilla = elemento(barra, "[data-ajuste-de-iva]")
    assert "Ajuste de IVA" in texto(casilla)
    assert _casilla(barra) == ""
    # Al abrir, con todo al 16 %: el total del cemento y la arena sin ajuste.
    assert _total_de_la_barra(barra) == "$2,614.64"


def test_la_casilla_dice_que_el_ajuste_de_iva_lleva_su_signo(client, caso, cemex):
    client.force_login(caso.compras)

    casilla = elemento(client.get(_url(caso, cemex)).text, "[data-ajuste-de-iva]")

    # La ayuda se ve y es la descripción de la casilla.
    ayuda = _la_casilla(casilla)["aria-describedby"]
    assert texto(elemento(casilla, f"#{ayuda}")) == "Con su signo: + suma, \N{MINUS SIGN} resta."


# Quien no ve costos.


def test_quien_no_ve_costos_no_tiene_la_casilla(client, sin_costos, cemex):
    client.force_login(sin_costos.compras)

    html = client.get(_url(sin_costos, cemex)).text

    assert "ajuste_de_iva" not in html
    assert "Ajuste de IVA" not in html
    # Control: el mismo usuario ve el IVA de cada insumo.
    secciones = elementos(html, "[data-de-insumo]")
    assert len(secciones) == 2
    assert all(re.search(r'<select name="iva-', s) for s in secciones)


def test_lo_que_manda_quien_no_ve_costos_en_el_ajuste_de_iva_se_ignora(
    client, sin_costos, cemex, robledo
):
    client.force_login(sin_costos.compras)
    url = _url(sin_costos, cemex)

    respuesta = client.post(url, _envio(client, sin_costos, url, robledo, ajuste_de_iva="12.50"))

    assert respuesta.status_code == 302
    pedido = Pedido.objects.get()
    assert pedido.ajuste_de_iva == D("0.00")
    assert pedido.total == D("2566.00")


# Los errores regresan con el ajuste escrito.


def test_un_error_regresa_con_el_ajuste_de_iva_escrito_y_el_total_que_lo_incluye(
    client, caso, cemex, robledo
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    datos = _envio(client, caso, url, robledo, ajuste_de_iva="12.50")
    datos["empresa"] = ""

    respuesta = client.post(url, datos)

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    assert _casilla(respuesta.text) == "12.50"
    assert _total_de_la_barra(respuesta.text) == "$2,578.50"


def test_un_ajuste_de_iva_que_deja_el_iva_en_negativo_regresa_con_su_mensaje(
    client, caso, cemex, robledo
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)

    respuesta = client.post(url, _envio(client, caso, url, robledo, ajuste_de_iva="-312.01"))

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    assert base.EN_NEGATIVO in texto(elemento(respuesta.text, "[data-errores-del-pedido]"))
    assert _casilla(respuesta.text) == "-312.01"
    assert _total_de_la_barra(respuesta.text) == "$2,253.99"


def test_un_ajuste_de_iva_en_un_pedido_sin_iva_regresa_con_su_mensaje(client, caso, cemex, robledo):
    client.force_login(caso.compras)
    url = _url(caso, cemex)

    respuesta = client.post(
        url, _envio(client, caso, url, robledo, cemento="0", ajuste_de_iva="12.50")
    )

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    assert base.SIN_IVA in texto(elemento(respuesta.text, "[data-errores-del-pedido]"))
    assert _casilla(respuesta.text) == "12.50"


@pytest.mark.parametrize(
    ("escrito", "se_crea"),
    [
        ("12.505", False),
        ("12.50", True),  # el control: con dos decimales sí se crea
    ],
)
def test_el_ajuste_de_iva_lleva_dos_decimales_a_lo_mas(
    client, caso, cemex, robledo, escrito, se_crea
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)

    respuesta = client.post(url, _envio(client, caso, url, robledo, ajuste_de_iva=escrito))

    assert Pedido.objects.exists() == se_crea
    if not se_crea:
        assert respuesta.status_code == 200
        casilla = elemento(respuesta.text, "[data-ajuste-de-iva]")
        error = texto(elemento(casilla, "#id_ajuste_de_iva_error"))
        assert error == "El ajuste de IVA lleva dos decimales a lo más."
        assert _casilla(respuesta.text) == "12.505"


def test_un_ajuste_de_iva_que_no_es_un_numero_es_un_error_de_la_casilla(
    client, caso, cemex, robledo
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)

    respuesta = client.post(url, _envio(client, caso, url, robledo, ajuste_de_iva="doce"))

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    casilla = elemento(respuesta.text, "[data-ajuste-de-iva]")
    error = texto(elemento(casilla, "#id_ajuste_de_iva_error"))
    assert error == "Escribe el ajuste de IVA en pesos, como 12.50 o -0.03."
    # Lo que no vale no suma: la barra dice el total sin ajuste.
    assert _total_de_la_barra(respuesta.text) == "$2,566.00"

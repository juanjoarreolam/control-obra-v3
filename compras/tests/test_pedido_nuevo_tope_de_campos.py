"""El tope de campos por envío en el pedido nuevo (spec #765, ticket #766). La app acepta 10 000
campos por envío, y el pedido abre con todo lo por pedir escrito: con o sin JavaScript viaja casi
todo. La pantalla cuyo envío, tal como abre sin JavaScript, pasa del tope lo avisa arriba del
formulario, a la vista con y sin JavaScript: cuenta el campo del CSRF, el token, la empresa, el uso
del CFDI, las condiciones, el motivo de autorización y, para quien ve costos, el ajuste de IVA; de
cada insumo del pedido, su IVA, su «Total», el motivo de su excedente (spec #78) y su SKU (spec
#86); y cada campo de cantidad. «Quitar del pedido» sin
marcar no viaja.

El caso base es `cemento_en_dos_requisiciones`: el cemento en 4 lugares (Cimentación E1 2, Muros E1
5, Muros E2 8 y Muros E3 3), la arena 0.8 m3 en Muros E1 y los guantes de la bolsa, 2 par; Cemex
cotiza los tres. Los envíos se arman con lo que pinta la pantalla (`tests.envio`), sin escribir
los nombres de sus campos."""

import re
from collections import defaultdict
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model

from compras import proveedores
from compras.models import Pedido
from compras.tests import test_pedido_nuevo_por_insumo as nuevo
from compras.tests.utiles import arboleda, cemento_en_dos_requisiciones
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_usuario
from tests.elementos import elemento, texto
from tests.envio import como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

robledo = nuevo.robledo
_url = nuevo._url

_FORMULARIO = "[data-enviar-una-vez]"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def caso(g, cemex, robledo):
    cemento_en_dos_requisiciones(g, cemex)
    return g


def _aviso(html: str) -> str:
    return texto(elemento(html, "[data-demasiados-campos]"))


def test_la_pantalla_del_caso_base_manda_25_campos(client, caso, cemex):
    """El campo del CSRF, el token, la empresa, el uso del CFDI, las condiciones, el motivo de
    autorización y el ajuste de IVA; el IVA, el «Total», el motivo del excedente y el SKU de sus 3
    insumos; y sus 6 partidas. Con la app, sin aviso."""
    client.force_login(caso.compras)

    html = client.get(_url(caso, cemex)).text

    assert len(lo_que_manda(html, _FORMULARIO)) == 25
    assert "data-demasiados-campos" not in html


def test_el_pedido_del_caso_base_con_relleno_hasta_1_175_campos_se_crea(
    client, caso, cemex, robledo
):
    """Sin JavaScript, como lo pinta la pantalla, con la empresa elegida y campos de relleno, que
    Django cuenta igual: hoy, con el tope de fábrica, sería «Bad Request (400)»."""
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    pares = [
        (nombre, str(robledo.pk) if nombre == "empresa" else valor)
        for nombre, valor in lo_que_manda(client.get(url).text, _FORMULARIO)
    ]
    pares += [(f"relleno-{n}", "") for n in range(1175 - len(pares))]
    assert len(pares) == 1175

    respuesta = client.post(url, como_datos(pares))

    assert respuesta.status_code == 302
    pedido = Pedido.objects.get()
    cantidades = defaultdict(D)
    for renglon in pedido.renglones.all():
        cantidades[renglon.descripcion] += renglon.cantidad
    assert dict(cantidades) == {
        "Cemento gris": D("18"),
        "Arena": D("0.8"),
        "Guantes de carnaza": D("2"),
    }


@pytest.mark.parametrize(("tope", "avisa"), [(24, True), (25, False)])
def test_con_mas_campos_de_los_que_caben_en_un_envio_lo_avisa(
    client, settings, caso, cemex, tope, avisa
):
    client.force_login(caso.compras)
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = tope

    html = client.get(_url(caso, cemex)).text

    if avisa:
        assert _aviso(html) == (
            "Este pedido lleva 25 campos y en un envío caben 24: pon en 0 el «Total» de algún "
            "insumo y pídelo en otro pedido."
        )
    else:
        assert "data-demasiados-campos" not in html
        # Control: la pantalla trae sus 3 insumos.
        assert len(re.findall(r"data-de-insumo=", html)) == 3


def test_el_aviso_se_ve_con_javascript_y_no_habla_de_el(client, settings, caso, cemex):
    client.force_login(caso.compras)
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = 24

    html = client.get(_url(caso, cemex)).text

    assert "JavaScript" not in _aviso(html)
    assert all(
        "data-demasiados-campos" not in noscript
        for noscript in re.findall(r"<noscript.*?</noscript>", html, re.S)
    )
    # Control: el aviso sí sale.
    assert _aviso(html).startswith("Este pedido lleva 25 campos")


def test_quitar_sin_marcar_no_cuenta_y_el_campo_del_csrf_si(client, settings, caso, cemex):
    """El formulario tiene 27 campos: los 25 que viajan menos el del CSRF, más los 3 «Quitar del
    pedido». Con el tope en 26, contándolos, avisaría."""
    client.force_login(caso.compras)
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = 26

    respuesta = client.get(_url(caso, cemex))

    assert len(respuesta.context["form"].fields) == 27
    assert "data-demasiados-campos" not in respuesta.text


@pytest.mark.parametrize(("tope", "avisa"), [(23, True), (24, False)])
def test_quien_no_ve_costos_manda_uno_menos_sin_el_ajuste_de_iva(
    client, settings, caso, cemex, tope, avisa
):
    """Un rol a la medida que edita pedidos y no ve costos: su pantalla no lleva el ajuste de
    IVA y manda 24 campos."""
    admin = get_user_model().objects.filter(es_administrador=True).first()
    edita = con_rol(admin, crear_usuario("edita-pedidos"), caso.obra, Accion.EDITAR_PEDIDOS)
    client.force_login(edita)
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = tope

    html = client.get(_url(caso, cemex)).text

    assert len(lo_que_manda(html, _FORMULARIO)) == 24
    if avisa:
        assert _aviso(html) == (
            "Este pedido lleva 24 campos y en un envío caben 23: pon en 0 el «Total» de algún "
            "insumo y pídelo en otro pedido."
        )
    else:
        assert "data-demasiados-campos" not in html

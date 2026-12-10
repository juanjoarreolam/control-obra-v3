"""La marca de enviar una vez llega por parámetro a las dos pantallas de pagos, y a ninguna otra
(spec #61, ticket #70; ADR 0032). Los pagos de un pedido y los de un contrato pintan su formulario
con la plantilla común de formularios (`_formulario.html`), que usan muchas otras pantallas: la
marca va solo cuando la pide su parámetro (`enviar_una_vez`), y solo esas dos páginas cargan el
script del botón. La guarda (`tests/test_un_solo_registro_del_doble_envio.py`) recoge las dos
pantallas de lo que declaran `compras` y `subcontratos`; aquí, la regla del parámetro.

Los datos son los de `pagos.tests.casos_de_las_fechas`: el pedido CA-1 y el contrato C-1 de
Arboleda, con algo por pagar; el reloj, quieto el 4 nov. Contabilidad registra pagos; «repartido»
solo los ve.
"""

import pytest
from django.urls import reverse

from pagos.tests.casos_de_las_fechas import HOY, Fechas
from tests.a_la_hora import a_las
from tests.elementos import elemento
from tests.enviar_una_vez import declaradas, fuera_de_las_protegidas, plantillas, revisar
from tests.envio import PROTEGIDO

pytestmark = pytest.mark.django_db

MARCA, CAMPO, SCRIPT = "data-enviar-una-vez", "data-token-del-registro", "js/enviar-una-vez"


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    casos = Fechas(archivos_en_memoria)
    a_las(time_machine, HOY)
    return casos


def _pagos(c) -> dict[str, str]:
    """Las dos pantallas de pagos: la del pedido CA-1 y la del contrato C-1."""
    return {
        "del pedido": reverse("compras:pagos_del_pedido", args=[c.ca1.pk]),
        "del contrato": reverse("subcontratos:pagos", args=[c.c1.pk]),
    }


def _pantalla(client, quien, url: str) -> str:
    client.force_login(quien)
    respuesta = client.get(url)
    assert respuesta.status_code == 200, url
    return respuesta.content.decode()


def test_la_guarda_recoge_las_dos_pantallas_de_pagos_con_la_plantilla_comun():
    por_nombre = {pantalla.nombre: pantalla.plantillas for pantalla in declaradas()}

    assert por_nombre["los pagos de un pedido"] == (
        "compras/pagos_del_pedido.html",
        "_formulario.html",
    )
    assert por_nombre["los pagos de un contrato"] == ("subcontratos/pagos.html", "_formulario.html")


@pytest.mark.parametrize("cual", ["del pedido", "del contrato"])
def test_a_quien_registra_pagos_las_dos_pantallas_traen_la_marca_el_campo_y_el_script(
    client, c, cual
):
    html = _pantalla(client, c.contabilidad, _pagos(c)[cual])

    assert revisar(html) == []
    formulario = elemento(elemento(html, "[data-registrar-pago]"), PROTEGIDO)
    assert CAMPO in formulario
    assert SCRIPT in html


@pytest.mark.parametrize("cual", ["del pedido", "del contrato"])
def test_a_quien_solo_ve_los_pagos_no_hay_formulario_ni_marca_ni_campo(client, c, cual):
    html = _pantalla(client, c.repartido, _pagos(c)[cual])

    assert "data-registrar-pago" not in html
    assert MARCA not in html and CAMPO not in html
    # Control: a contabilidad, la misma pantalla sí le trae la marca y el campo.
    de_contabilidad = _pantalla(client, c.contabilidad, _pagos(c)[cual])
    assert MARCA in de_contabilidad and CAMPO in de_contabilidad


def test_mover_la_fecha_de_vencimiento_usa_la_plantilla_comun_sin_marca_campo_ni_script(client, c):
    client.force_login(c.contabilidad)
    respuesta = client.get(reverse("pagos:fechas", args=["factura", c.fa.pk]))

    assert "_formulario.html" in {plantilla.name for plantilla in respuesta.templates}
    html = respuesta.content.decode()
    assert 'name="fecha"' in elemento(html, "[data-mover-vencimiento]")
    assert MARCA not in html and CAMPO not in html and SCRIPT not in html
    # Control: los pagos del pedido de esa factura, al mismo usuario, sí los traen.
    del_pedido = _pantalla(client, c.contabilidad, _pagos(c)["del pedido"])
    assert MARCA in del_pedido and CAMPO in del_pedido and SCRIPT in del_pedido


def test_el_parametro_en_otra_plantilla_pone_roja_la_guarda():
    todas = plantillas()
    protegidas = {plantilla for pantalla in declaradas() for plantilla in pantalla.plantillas}
    fechas = todas["pagos/fechas.html"]
    con_el_parametro = fechas.replace('boton="Mover"', 'boton="Mover" enviar_una_vez=True')
    assert con_el_parametro != fechas

    hallados = fuera_de_las_protegidas(todas | {"pagos/fechas.html": con_el_parametro}, protegidas)

    assert [hallado.split(":")[0] for hallado in hallados] == ["pagos/fechas.html"]
    # Control: como está, la guarda la deja pasar; y en las dos de pagos, también.
    assert fuera_de_las_protegidas(todas, protegidas) == []
    assert {"compras/pagos_del_pedido.html", "subcontratos/pagos.html"} <= protegidas

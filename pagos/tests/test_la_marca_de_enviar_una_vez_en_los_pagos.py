"""La marca de enviar una vez llega por parámetro a la pantalla de pagos de un contrato y a la
captura de un gasto indirecto, y a ninguna otra (spec #61, ticket #70; spec #92, ticket #95; ADR
0032). Las dos pintan su formulario con la plantilla común de formularios (`_formulario.html`),
que usan muchas otras pantallas: la marca va solo cuando la pide su parámetro (`enviar_una_vez`).
La guarda (`tests/test_un_solo_registro_del_doble_envio.py`) recoge las pantallas de lo que
declaran `compras`, `subcontratos` y `pagos`; aquí, la regla del parámetro. Corregir un gasto
indirecto usa la misma plantilla y no se protege: fija un valor.

Los pagos de un pedido ya no se protegen (spec #172, ticket #178): su página quedó de consulta,
sin formulario, y el pago a un proveedor se registra en «Registrar pago», que sí se declara (con
su propio formulario, sin la plantilla común).

Los datos son los de `pagos.tests.casos_de_las_fechas`: el pedido CA-1 y el contrato C-1 de
Arboleda, con algo por pagar; el reloj, quieto el 4 nov. Contabilidad registra pagos; «repartido»
solo los ve. Los de la captura del gasto indirecto, los de
`pagos.tests.casos_de_los_gastos_indirectos`: C1 es contabilidad en Arboleda y en Cumbres.
"""

import re

import pytest
from django.urls import reverse

from pagos.tests.casos_de_las_fechas import HOY, Fechas
from pagos.tests.casos_de_los_gastos_indirectos import Gastos, dia
from tests.a_la_hora import a_las
from tests.elementos import elemento
from tests.enviar_una_vez import (
    CAMPO,
    MARCA,
    MARCA_SIN_CAMPO,
    NINGUNO,
    SCRIPT,
    SIN_SCRIPT,
    declaradas,
    fuera_de_las_protegidas,
    plantillas,
    revisar,
)
from tests.envio import PROTEGIDO

pytestmark = pytest.mark.django_db

PAGOS_DEL_PEDIDO = "compras/pagos_del_pedido.html"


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


def test_la_guarda_recoge_las_dos_pantallas_con_la_plantilla_comun_y_registrar_pago():
    por_nombre = {pantalla.nombre: pantalla.plantillas for pantalla in declaradas()}

    assert por_nombre["los pagos de un contrato"] == ("subcontratos/pagos.html", "_formulario.html")
    assert por_nombre["la captura de un gasto indirecto"] == (
        "pagos/gastos_indirectos.html",
        "_formulario.html",
    )
    assert por_nombre["registrar pago"] == ("pagos/registrar_pago.html",)


def test_los_pagos_de_un_pedido_ya_no_son_una_pantalla_protegida():
    declaradas_hoy = declaradas()
    protegidas = {plantilla for pantalla in declaradas_hoy for plantilla in pantalla.plantillas}

    assert "los pagos de un pedido" not in {pantalla.nombre for pantalla in declaradas_hoy}
    assert PAGOS_DEL_PEDIDO not in protegidas
    # Su plantilla no trae la marca, su parámetro ni el script: la guarda la deja pasar sin
    # declararla.
    sin_declarar = {PAGOS_DEL_PEDIDO: plantillas()[PAGOS_DEL_PEDIDO]}
    assert fuera_de_las_protegidas(sin_declarar, protegidas) == []
    # Control: con la marca, sin declararla, la guarda la pone roja.
    con_la_marca = {PAGOS_DEL_PEDIDO: '<form method="post" data-enviar-una-vez></form>'}
    assert fuera_de_las_protegidas(con_la_marca, protegidas)


def test_a_quien_registra_pagos_la_de_un_pedido_no_trae_la_marca_el_campo_ni_el_script(client, c):
    del_pedido = _pantalla(client, c.contabilidad, _pagos(c)["del pedido"])

    assert MARCA not in del_pedido and CAMPO not in del_pedido and not SCRIPT.search(del_pedido)
    # Control: la de un contrato, al mismo usuario, sí los trae.
    del_contrato = _pantalla(client, c.contabilidad, _pagos(c)["del contrato"])
    assert revisar(del_contrato) == []
    formulario = elemento(elemento(del_contrato, "[data-registrar-pago]"), PROTEGIDO)
    assert CAMPO in formulario
    assert SCRIPT.search(del_contrato)


def test_a_quien_solo_ve_los_pagos_del_contrato_no_hay_formulario_ni_marca_ni_campo(client, c):
    html = _pantalla(client, c.repartido, _pagos(c)["del contrato"])

    assert "data-registrar-pago" not in html
    assert MARCA not in html and CAMPO not in html
    # Control: a contabilidad, la misma pantalla sí le trae la marca y el campo.
    de_contabilidad = _pantalla(client, c.contabilidad, _pagos(c)["del contrato"])
    assert MARCA in de_contabilidad and CAMPO in de_contabilidad


def test_mover_la_fecha_de_vencimiento_usa_la_plantilla_comun_sin_marca_campo_ni_script(client, c):
    client.force_login(c.contabilidad)
    respuesta = client.get(reverse("pagos:fechas", args=["factura", c.fa.pk]))

    assert "_formulario.html" in {plantilla.name for plantilla in respuesta.templates}
    html = respuesta.content.decode()
    assert 'name="fecha"' in elemento(html, "[data-mover-vencimiento]")
    assert MARCA not in html and CAMPO not in html and not SCRIPT.search(html)
    # Control: los pagos del contrato C-1, al mismo usuario, sí los traen.
    del_contrato = _pantalla(client, c.contabilidad, _pagos(c)["del contrato"])
    assert MARCA in del_contrato and CAMPO in del_contrato and SCRIPT.search(del_contrato)


def test_el_parametro_en_otra_plantilla_pone_roja_la_guarda():
    todas = plantillas()
    protegidas = {plantilla for pantalla in declaradas() for plantilla in pantalla.plantillas}
    fechas = todas["pagos/fechas.html"]
    boton = 'boton="Cambiar la programada"'
    con_el_parametro = fechas.replace(boton, f"{boton} enviar_una_vez=True")
    assert con_el_parametro != fechas

    hallados = fuera_de_las_protegidas(todas | {"pagos/fechas.html": con_el_parametro}, protegidas)

    assert [hallado.split(":")[0] for hallado in hallados] == ["pagos/fechas.html"]
    # Control: como está, la guarda la deja pasar; y en las dos que la piden, también.
    assert fuera_de_las_protegidas(todas, protegidas) == []
    assert {"subcontratos/pagos.html", "pagos/gastos_indirectos.html"} <= protegidas


# La captura de un gasto indirecto (spec #92, ticket #95).

# Para quitarlos de la página: la etiqueta entera del script del botón y la del campo del registro.
_SCRIPT_DEL_BOTON = re.compile(SCRIPT.pattern + r"[^>]*>\s*</script>")
_CAMPO_DEL_REGISTRO = re.compile(rf"<input\b[^>]*{re.escape(CAMPO)}[^>]*>")


def _gastos_indirectos(client, time_machine) -> str:
    c = Gastos(time_machine, con_gastos=False)
    return _pantalla(client, c.c1, reverse("pagos:gastos_indirectos"))


def test_la_captura_del_gasto_trae_la_marca_el_campo_y_el_script(client, time_machine):
    html = _gastos_indirectos(client, time_machine)

    assert revisar(html) == []
    formulario = elemento(elemento(html, "[data-capturar-gasto]"), PROTEGIDO)
    assert CAMPO in formulario
    assert SCRIPT.search(html)


def test_la_captura_sin_el_script_o_con_la_marca_sin_el_campo_pone_roja_la_guarda(
    client, time_machine
):
    html = _gastos_indirectos(client, time_machine)
    sin_script = _SCRIPT_DEL_BOTON.sub("", html)
    sin_campo = _CAMPO_DEL_REGISTRO.sub("", html)
    assert sin_script != html and sin_campo != html

    assert revisar(sin_script) == [SIN_SCRIPT]
    (marca_sin_campo, ninguno) = revisar(sin_campo)
    assert marca_sin_campo.startswith(MARCA_SIN_CAMPO)
    assert ninguno == NINGUNO
    assert revisar(html) == []  # control


def test_corregir_un_gasto_usa_la_plantilla_comun_sin_la_marca_y_la_guarda_lo_deja_pasar(
    client, time_machine
):
    c = Gastos(time_machine, con_gastos=False)
    renta = c.capturar(c.c1, c.arboleda, "Renta de la oficina de obra", dia(10, 5), "1200.00")
    client.force_login(c.c1)
    respuesta = client.get(reverse("pagos:gasto_indirecto", args=[renta.pk]))
    todas = plantillas()
    protegidas = {plantilla for pantalla in declaradas() for plantilla in pantalla.plantillas}
    corregir = {"pagos/gasto_indirecto.html": todas["pagos/gasto_indirecto.html"]}

    assert "_formulario.html" in {plantilla.name for plantilla in respuesta.templates}
    assert "pagos/gasto_indirecto.html" not in protegidas
    assert fuera_de_las_protegidas(corregir, protegidas) == []
    # Control: con el parámetro, la guarda sí la marca como fuera de lugar.
    con_el_parametro = {
        nombre: html.replace('boton="Guardar la corrección"', 'boton="x" enviar_una_vez=True')
        for nombre, html in corregir.items()
    }
    assert con_el_parametro != corregir
    hallados = fuera_de_las_protegidas(con_el_parametro, protegidas)
    assert [hallado.split(":")[0] for hallado in hallados] == ["pagos/gasto_indirecto.html"]

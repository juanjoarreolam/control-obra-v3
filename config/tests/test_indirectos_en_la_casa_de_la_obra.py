"""El % de indirectos y el total de su bolsa en la casa de la obra (spec #36, ticket #50).

Lo fija, con un formulario propio en la casa de la obra, quien tiene «Fijar el % de indirectos» en
esa obra (de serie, dirección), aunque no vea costos. El % y el total los ve en los datos de la
obra quien ve costos ahí, como el umbral de autorización. No van en la ficha ni en los parámetros
de control.

Vive en `config/tests` y no en `obras/tests`: publica presupuestos, y el total le llega a
`obras/obra.html` por `config/navegacion.py` (`obras` está debajo de `presupuesto` en las capas).

Arboleda trae el sintético como vivienda: al 6.03 %, su bolsa de indirectos es de $3,215.04.
En Arboleda hay dirección, control de obra, residente y almacenista. Un usuario más tiene dirección
en Arboleda y control de obra en Cumbres, y otro, un rol con solo «Fijar el % de indirectos» en
Arboleda."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from cuentas.acciones import Accion
from obras.models import Obra
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto.tests.utiles import publicar_sintetico
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

DATOS = "[data-datos-de-la-obra]"
FORMULARIO = "[data-fijar-indirectos]"
CAMPO = "porcentaje_de_indirectos"
TOTAL = "$3,215.04"


@pytest.fixture
def arboleda():
    obra = crear_obra("Bosques Arboleda")
    publicar_sintetico(obra, nivel_de_lotificacion=2)
    return obra


@pytest.fixture
def cumbres():
    return crear_obra("Cumbres")


def _de_serie(clave: str, obra: Obra):
    usuario = crear_usuario(clave)
    asignar(usuario, clave, obra)
    return usuario


def _al(obra: Obra, porcentaje: str) -> None:
    Obra.objects.filter(pk=obra.pk).update(porcentaje_de_indirectos=D(porcentaje))


def _porcentaje(obra: Obra) -> D:
    obra.refresh_from_db()
    return obra.porcentaje_de_indirectos


def _casa(client, usuario, obra) -> str:
    client.force_login(usuario)
    respuesta = client.get(reverse("obras:obra", args=[obra.pk]))
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _enviar(client, usuario, obra, porcentaje: str):
    client.force_login(usuario)
    return client.post(reverse("obras:obra", args=[obra.pk]), {CAMPO: porcentaje})


def _valor_del_campo(html: str) -> str:
    """Lo que trae el campo del % en el formulario de la casa."""
    (campo,) = re.findall(rf'<input[^>]*name="{CAMPO}"[^>]*>', elemento(html, FORMULARIO))
    (valor,) = re.findall(r'value="([^"]*)"', campo)
    return valor


# Solo quien tiene «Fijar el % de indirectos» en la obra ve el formulario y guarda el %.


def test_direccion_ve_el_formulario_en_la_casa_y_guarda_6_03(client, arboleda):
    direccion = _de_serie("direccion", arboleda)

    assert _valor_del_campo(_casa(client, direccion, arboleda)) == "0.00"
    respuesta = _enviar(client, direccion, arboleda, "6.03")

    assert respuesta.status_code == 302
    assert respuesta.url == reverse("obras:obra", args=[arboleda.pk])
    assert _porcentaje(arboleda) == D("6.03")


def test_control_de_obra_no_ve_el_formulario_y_su_envio_responde_403(client, arboleda):
    control = _de_serie("control-de-obra", arboleda)
    direccion = _de_serie("direccion", arboleda)

    html = _casa(client, control, arboleda)
    assert elementos(html, FORMULARIO) == []
    assert f'name="{CAMPO}"' not in html
    assert texto(elemento(html, DATOS))  # la casa sí se pintó, con sus datos
    assert _enviar(client, control, arboleda, "6.03").status_code == 403
    assert _porcentaje(arboleda) == D("0.00")

    # Control: dirección sí lo guarda.
    assert _enviar(client, direccion, arboleda, "6.03").status_code == 302
    assert _porcentaje(arboleda) == D("6.03")


def test_direccion_en_arboleda_y_control_de_obra_en_cumbres_lo_guarda_solo_en_arboleda(
    client, arboleda, cumbres
):
    usuario = crear_usuario("de-las-dos")
    asignar(usuario, "direccion", arboleda)
    asignar(usuario, "control-de-obra", cumbres)

    assert _enviar(client, usuario, arboleda, "6.03").status_code == 302
    assert elementos(_casa(client, usuario, cumbres), FORMULARIO) == []
    assert _enviar(client, usuario, cumbres, "6.03").status_code == 403

    assert _porcentaje(arboleda) == D("6.03")
    assert _porcentaje(cumbres) == D("0.00")
    # Control: en Arboleda sí ve el formulario.
    assert elementos(_casa(client, usuario, arboleda), FORMULARIO) != []


def test_el_rol_con_solo_el_permiso_ve_el_formulario_con_6_03_y_lo_guarda_sin_ver_el_total(
    client, arboleda
):
    _al(arboleda, "6.03")
    solo = con_rol(crear_administrador(), crear_usuario("solo"), arboleda, Accion.FIJAR_INDIRECTOS)

    html = _casa(client, solo, arboleda)

    assert _valor_del_campo(html) == "6.03"
    assert TOTAL not in html
    assert "data-bolsa-de-indirectos" not in html
    assert "data-porcentaje-de-indirectos" not in html
    assert _enviar(client, solo, arboleda, "7.50").status_code == 302
    assert _porcentaje(arboleda) == D("7.50")


@pytest.mark.parametrize("porcentaje", ["100.01", "-0.01", "6.035", ""])
def test_un_porcentaje_que_no_va_se_rechaza_en_la_pantalla_y_sigue_el_que_tenia(
    client, arboleda, porcentaje
):
    _al(arboleda, "6.03")
    direccion = _de_serie("direccion", arboleda)

    respuesta = _enviar(client, direccion, arboleda, porcentaje)

    assert respuesta.status_code == 200
    assert 'class="errorlist' in elemento(respuesta.content.decode(), FORMULARIO)
    assert _porcentaje(arboleda) == D("6.03")
    # Los datos de la obra dicen el que tiene, no el que se rechazó.
    porcentaje_mostrado = elemento(respuesta.content.decode(), "[data-porcentaje-de-indirectos]")
    assert texto(porcentaje_mostrado) == "6.03 %"


# El % y el total salen en la casa de la obra a quien ve costos en ella.


@pytest.mark.parametrize("clave", ["control-de-obra", "residente"])
def test_quien_ve_costos_ve_el_porcentaje_y_el_total_en_los_datos_de_la_obra(
    client, arboleda, clave
):
    _al(arboleda, "6.03")

    datos = elemento(_casa(client, _de_serie(clave, arboleda), arboleda), DATOS)

    assert texto(elemento(datos, "[data-porcentaje-de-indirectos]")) == "6.03 %"
    assert texto(elemento(datos, "[data-bolsa-de-indirectos]")) == TOTAL


def test_el_almacenista_no_ve_el_porcentaje_ni_el_total(client, arboleda):
    _al(arboleda, "6.03")

    html = _casa(client, _de_serie("almacenista", arboleda), arboleda)

    assert "6.03" not in html
    assert TOTAL not in html
    assert "indirectos" not in elemento(html, DATOS)
    # Control: en los mismos datos ve la fecha de corte.
    assert "1 Oct 2026" in texto(elemento(html, DATOS))


def test_la_ficha_y_los_parametros_de_control_no_traen_el_porcentaje(client, arboleda):
    _al(arboleda, "6.03")
    direccion = _de_serie("direccion", arboleda)
    con_rol(crear_administrador(), direccion, arboleda, Accion.EDITAR_FICHA)

    client.force_login(direccion)
    ficha = client.get(reverse("obras:ficha", args=[arboleda.pk])).content.decode()
    client.force_login(crear_administrador("otro-admin"))
    parametros = client.get(reverse("obras:editar", args=[arboleda.pk])).content.decode()

    for html in (ficha, parametros):
        assert CAMPO not in html
        assert "indirectos" not in elemento(html, "#contenido")
    assert 'name="domicilio"' in ficha  # la ficha sí trae su formulario
    assert 'name="umbral_de_autorizacion"' in parametros
    # Control: la casa de la obra sí, a dirección.
    casa = _casa(client, direccion, arboleda)
    assert _valor_del_campo(casa) == "6.03"
    assert texto(elemento(casa, "[data-porcentaje-de-indirectos]")) == "6.03 %"

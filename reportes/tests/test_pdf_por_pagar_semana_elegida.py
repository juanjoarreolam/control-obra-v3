"""Elegir la semana de «Por pagar a contratistas» (spec #909, #911), con el cliente de Django: la
pantalla con el selector de semana, que abre en la semana en curso y no ofrece semanas futuras, y el
PDF de la semana que lleva `?semana=`, con su lunes en el nombre del archivo. Hoy es el jueves 3
de diciembre de 2026 a las 10:15."""

import datetime
import re

import pytest
from django.urls import reverse

from reportes.tests.utiles_por_pagar import autorizada, contrato, lineas_del_pdf, momento
from tests.elementos import elemento, etiqueta

pytestmark = pytest.mark.django_db

PANTALLA = reverse("reportes:por_pagar")
PDF = reverse("reportes:por_pagar_pdf")


@pytest.fixture(autouse=True)
def _entra_el_director(client, director, bosques):
    """Todas entran como el director, que abre el reporte en las dos obras."""
    client.force_login(director)


def _archivo(client, **consulta) -> str:
    respuesta = client.get(PDF, consulta)
    assert respuesta.status_code == 200
    return respuesta["Content-Disposition"]


def test_el_nombre_del_archivo_lleva_el_lunes_de_la_semana_elegida(client):
    assert _archivo(client, semana="2026-11-25") == (
        'attachment; filename="por-pagar-a-contratistas-2026-11-23.pdf"'
    )
    # El control: sin elegir, la semana en curso.
    assert _archivo(client) == 'attachment; filename="por-pagar-a-contratistas-2026-11-30.pdf"'


# El domingo 6 es el control: el último día de la semana en curso se queda en ella.
@pytest.mark.parametrize("dia", ["2026-12-07", "2026-12-06"])
def test_una_semana_futura_no_se_acepta_y_regresa_a_la_en_curso(client, dia):
    respuesta = client.get(PDF, {"semana": dia})

    assert respuesta["Content-Disposition"] == (
        'attachment; filename="por-pagar-a-contratistas-2026-11-30.pdf"'
    )
    assert lineas_del_pdf(respuesta.content)[1] == "Semana del 30/11/2026 al 06/12/2026"


def test_una_semana_vacia_es_la_en_curso(client):
    respuesta = client.get(PDF, {"semana": ""})

    assert respuesta["Content-Disposition"] == (
        'attachment; filename="por-pagar-a-contratistas-2026-11-30.pdf"'
    )
    # El control: una semana elegida sí cambia el archivo.
    assert _archivo(client, semana="2026-11-25") == (
        'attachment; filename="por-pagar-a-contratistas-2026-11-23.pdf"'
    )


def test_el_pdf_de_una_semana_pasada_trae_lo_autorizado_en_ella(client, bosques, cerro, admin):
    autorizada(
        contrato(bosques, "Ramírez", admin),
        admin,
        1,
        liquido="9280",
        autorizada_en=momento(29, 11, 23, 59),
    )
    autorizada(
        contrato(cerro, "Zúñiga", admin), admin, 1, liquido="2320", autorizada_en=momento(30, 11)
    )

    lineas = lineas_del_pdf(client.get(PDF, {"semana": "2026-11-23"}).content)
    en_curso = lineas_del_pdf(client.get(PDF).content)

    assert lineas[1] == "Semana del 23/11/2026 al 29/11/2026"
    assert "Bosques" in lineas
    assert "Total general $9,280.00" in lineas
    assert not [linea for linea in lineas if "Cerro" in linea or "Zúñiga" in linea]
    # El control: la del lunes 30 sí sale en la semana en curso.
    assert "Subtotal de Cerro $2,320.00" in en_curso


def test_una_semana_que_no_es_fecha_da_404(client):
    assert client.get(PDF, {"semana": "2026-11-25"}).status_code == 200  # el control
    assert client.get(PDF, {"semana": "la-pasada"}).status_code == 404


def test_la_pantalla_abre_en_la_semana_en_curso_y_llega_a_su_domingo(client):
    """El jueves 3 se puede elegir hasta el domingo 6, que lleva a la semana en curso; el lunes 7
    ya sería una semana futura."""
    respuesta = client.get(PANTALLA)

    assert respuesta.status_code == 200
    formulario = elemento(respuesta.text, "[data-elegir-la-semana]")
    assert f'action="{PDF}"' in formulario
    assert 'method="get"' in formulario
    campo = elemento(formulario, "#semana")
    assert 'value="2026-11-30"' in campo
    assert 'max="2026-12-06"' in campo
    assert "Descargar PDF" in formulario


def test_la_pantalla_dice_que_el_pdf_lleva_tambien_lo_pendiente_de_semanas_anteriores(client):
    que_lleva = elemento(client.get(PANTALLA).text, "[data-que-lleva]")

    assert "autorizadas en la semana, de lunes a domingo" in que_lleva  # el control
    assert "«Pendiente de semanas anteriores»" in que_lleva


def _campo(client) -> str:
    """La etiqueta del campo de la semana, en el formulario de la pantalla."""
    respuesta = client.get(PANTALLA)
    assert respuesta.status_code == 200
    return etiqueta(elemento(respuesta.text, "[data-elegir-la-semana]"), "#semana")


def test_el_dia_que_envia_la_pantalla_es_el_que_lee_el_pdf(client):
    [nombre] = re.findall(r'name="([^"]*)"', _campo(client))

    assert _archivo(client, **{nombre: "2026-11-25"}) == (
        'attachment; filename="por-pagar-a-contratistas-2026-11-23.pdf"'
    )


def test_el_domingo_en_la_noche_la_pantalla_y_el_pdf_siguen_en_su_semana(client, time_machine):
    # El domingo 6 de diciembre a las 23:30 en Ciudad de México: en UTC ya es el lunes 7.
    time_machine.move_to(datetime.datetime(2026, 12, 7, 5, 30, tzinfo=datetime.UTC), tick=False)

    campo = _campo(client)
    respuesta = client.get(PDF)

    assert 'value="2026-11-30"' in campo
    assert 'max="2026-12-06"' in campo
    assert respuesta["Content-Disposition"] == (
        'attachment; filename="por-pagar-a-contratistas-2026-11-30.pdf"'
    )
    assert lineas_del_pdf(respuesta.content)[1:3] == [
        "Semana del 30/11/2026 al 06/12/2026",
        "Generado el 06/12/2026 23:30",
    ]

    # El control: media hora después, el lunes a las 0:00, ya es la semana siguiente.
    time_machine.move_to(datetime.datetime(2026, 12, 7, 6, 0, tzinfo=datetime.UTC), tick=False)
    campo = _campo(client)
    assert 'value="2026-12-07"' in campo
    assert 'max="2026-12-13"' in campo
    assert _archivo(client) == 'attachment; filename="por-pagar-a-contratistas-2026-12-07.pdf"'


def test_la_pantalla_no_recibe_envios(client):
    assert client.get(PANTALLA).status_code == 200  # el control
    assert client.post(PANTALLA).status_code == 403

"""Las fechas y el motivo que el navegador manda en el programa (`cuentas.enviados`): una fecha va
de 2000 a 2100 y, fuera de ahí, cada pantalla contesta lo mismo que con una que no es fecha; el
texto se lee sin el carácter nulo. Hoy es el martes 20/10/2026 (`conftest`)."""

import datetime

import pytest
from django.urls import reverse

from cobro import contratos
from cobro.tests.utiles import contrato
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import con_edificios, publicar_sintetico
from programa import entregas
from programa.models import Entrega, FechaComprometida
from programa.tests.utiles import programar, semana
from tests.elementos import elemento, etiqueta
from tests.enviados import FECHAS_FUERA

pytestmark = pytest.mark.django_db

DICIEMBRE = datetime.date(2026, 12, 15)


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def lotes(obra):
    presupuesto = publicar_sintetico(obra, con_edificios(2), nivel_de_lotificacion=2).presupuesto
    return vigente.lotes(presupuesto)


@pytest.fixture
def del_valle(obra, control, lotes):
    elegido = contrato(obra, quien=control)
    contratos.agregar_lotes(elegido, lotes)
    return elegido


def _fechas(lotes) -> list[datetime.date | None]:
    por_lote = dict(FechaComprometida.objects.values_list("lote", "fecha"))
    return [por_lote.get(lote.pk) for lote in lotes]


@pytest.mark.parametrize("fuera", FECHAS_FUERA)
def test_una_fecha_comprometida_fuera_de_2000_a_2100_se_pide_de_nuevo(
    client, control, lotes, del_valle, fuera
):
    client.force_login(control)
    en_masa = reverse("programa:entregas", args=[del_valle.pk])
    de_uno = reverse("programa:entrega_del_lote", args=[del_valle.pk, lotes[0].pk])

    for url, datos in ((en_masa, {"lote": [lotes[0].pk]}), (de_uno, {})):
        respuesta = client.post(url, {**datos, "fecha": fuera, "motivo": ""})

        assert respuesta.status_code == 200, url
        assert "Escribe la fecha comprometida." in elemento(respuesta.text, "#contenido"), url
    assert _fechas(lotes) == [None, None]
    # Control: el último día que cabe se guarda.
    client.post(en_masa, {"lote": [lotes[0].pk], "fecha": "2100-12-31", "motivo": ""})
    assert _fechas(lotes) == [datetime.date(2100, 12, 31), None]


def test_la_fecha_del_acta_fuera_de_2000_a_2100_se_pide_de_nuevo(client, control, lotes, del_valle):
    client.force_login(control)
    url = reverse("programa:entrega_del_lote", args=[del_valle.pk, lotes[0].pk])

    respuesta = client.post(url, {"fecha_del_acta": "1999-12-31"})

    assert "Escribe la fecha del acta de entrega." in elemento(respuesta.text, "#contenido")
    assert not Entrega.objects.exists()
    # Control: una de este siglo se registra.
    assert client.post(url, {"fecha_del_acta": "2026-10-19"}).status_code == 302
    assert Entrega.objects.get().fecha_del_acta == datetime.date(2026, 10, 19)


def test_el_calendario_de_cada_fecha_va_de_2000_a_2100(client, control, lotes, del_valle):
    client.force_login(control)
    en_masa = client.get(reverse("programa:entregas", args=[del_valle.pk])).text
    de_uno = client.get(reverse("programa:entrega_del_lote", args=[del_valle.pk, lotes[0].pk])).text

    for html, campo in ((en_masa, "#fecha"), (de_uno, "#fecha"), (de_uno, "#fecha_del_acta")):
        assert 'min="2000-01-01" max="2100-12-31"' in etiqueta(html, campo), campo


def test_el_motivo_de_la_fecha_se_guarda_sin_el_caracter_nulo(client, control, lotes, del_valle):
    entregas.comprometer(control, del_valle, lotes, DICIEMBRE)
    client.force_login(control)

    client.post(
        reverse("programa:entregas", args=[del_valle.pk]),
        {"lote": [lotes[0].pk], "fecha": "2027-01-29", "motivo": "Llo\0vió"},
    )
    client.post(
        reverse("programa:entrega_del_lote", args=[del_valle.pk, lotes[1].pk]),
        {"fecha": "2027-01-30", "motivo": "Hel\0ó"},
    )

    assert _fechas(lotes) == [datetime.date(2027, 1, 29), datetime.date(2027, 1, 30)]
    assert [entregas.historial(lote)[-1].motivo for lote in lotes] == ["Llovió", "Heló"]


@pytest.mark.parametrize("fuera", FECHAS_FUERA)
def test_cada_pantalla_por_semana_contesta_como_con_lo_que_no_es_fecha(client, fuera):
    g = arboleda()
    programar(g.residente, g.obra, g.muros(1), 1, 50)
    client.force_login(g.residente)
    cumplimiento = reverse("programa:cumplimiento", args=[g.obra.pk])
    suministros = reverse("programa:suministros", args=[g.obra.pk])
    generar = reverse("programa:generar_propuesta", args=[g.obra.pk])
    hoja = reverse("programa:lote", args=[g.presupuesto.pk, g.muros(1).lote_id])

    assert client.get(cumplimiento, {"semana": fuera}).status_code == 404
    assert client.post(generar, {"semana": fuera}).status_code == 404
    # Los suministros caen en la semana siguiente, y la hoja pide el paso de una semana.
    elegida = client.get(suministros, {"semana": fuera}).context["semana"]
    assert elegida.inicio == semana(1)
    rechazo = client.post(hoja, {f"paso-{g.muros(1).pk}-{fuera}": "50"})
    assert "Elige el paso de cada semana: 25, 50, 75 o 100 %." in elemento(
        rechazo.text, "#contenido"
    )
    # Control: la semana siguiente se genera.
    assert client.post(generar, {"semana": semana(1).isoformat()}).status_code == 302

"""El pk que manda el navegador en las pantallas del cobro (tarjeta 10 de la revisión de
arquitectura del 9 dic 2026): «²», «abc» o un número de 4,301 cifras contestan lo mismo que hoy
contesta cada pantalla con lo que no es un pk (404, o se ignora), nunca un error 500. Con el
interruptor del cobro encendido, como todas las pruebas de cobro."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from cobro import borradores, caratula, catalogo, contratos
from cobro.models import PlanoDeConjunto
from cobro.tests.utiles import capturar, contrato, ligado
from tests.elementos import elemento, elementos, mensajes, texto
from tests.enviados import IDS, IDS_CON_NO_EXISTE, NO_EXISTE, NO_SE_LEEN, NO_SON_PK

pytestmark = pytest.mark.django_db


def _ligadas(concepto) -> list[str]:
    return [p.nombre for p in catalogo.ligadas(concepto)]


@pytest.mark.parametrize("malo", NO_SE_LEEN, ids=IDS)
def test_agregar_lotes_ignora_el_que_no_es_un_pk(client, obra, control, lotes, malo):
    elegido = contrato(obra, "INF-0002", quien=control)
    client.force_login(control)
    url = reverse("cobro:lotes", args=[elegido.pk])

    solo = client.post(url, {"lote": [malo]})
    con_uno = client.post(url, {"lote": [malo, lotes[0].pk]})

    assert solo.status_code == 200
    assert texto(elemento(solo.text, "[data-error]")) == "Marca los lotes que cubre el contrato."
    # Control: el lote que sí es un pk se agrega.
    assert con_uno.status_code == 302
    assert [f.lote for f in contratos.lotes(elegido)] == [lotes[0]]


@pytest.mark.parametrize("malo", NO_SON_PK, ids=IDS_CON_NO_EXISTE)
def test_quitar_un_lote_que_no_es_un_pk_da_404(client, control, lotes, del_valle, malo):
    client.force_login(control)
    url = reverse("cobro:quitar_lote", args=[del_valle.pk])

    assert client.post(url, {"lote": malo}).status_code == 404
    assert lotes[0] in [f.lote for f in contratos.lotes(del_valle)]
    # Control: el lote del contrato se quita.
    assert client.post(url, {"lote": lotes[0].pk}).status_code == 302
    assert lotes[0] not in [f.lote for f in contratos.lotes(del_valle)]


@pytest.mark.parametrize("malo", NO_SE_LEEN, ids=IDS)
def test_guardar_posiciones_ignora_la_que_no_es_un_pk(client, control, del_valle, muros, malo):
    concepto = ligado(del_valle, control, "nivel", [muros["Muro PB"]])
    client.force_login(control)

    respuesta = client.post(
        reverse("cobro:posiciones", args=[concepto.pk]),
        {"posicion": [malo, muros["Muro N1"].clave]},
        follow=True,
    )

    assert mensajes(respuesta.text) == [f"Posiciones de {concepto.clave} guardadas."]
    assert _ligadas(concepto) == ["Muro N1"]


@pytest.mark.parametrize("malo", NO_SE_LEEN, ids=IDS)
def test_desligar_una_posicion_que_no_es_un_pk_no_desliga_nada(
    client, control, del_valle, muros, malo
):
    concepto = ligado(del_valle, control, "nivel", [muros["Muro PB"], muros["Muro N1"]])
    client.force_login(control)
    url = reverse("cobro:desligar", args=[concepto.pk])

    respuesta = client.post(url, {"posicion": malo}, follow=True)

    assert respuesta.redirect_chain[-1][0] == reverse("cobro:concepto", args=[concepto.pk])
    # Se ignora: la pantalla no dice «Posición desligada.» ni un rechazo, y no desliga nada.
    assert elementos(respuesta.text, "[data-mensaje]") == []
    assert _ligadas(concepto) == ["Muro PB", "Muro N1"]
    # Control: la posición que sí es un pk se desliga, y la pantalla lo dice.
    aceptado = client.post(url, {"posicion": muros["Muro PB"].clave}, follow=True)
    assert mensajes(aceptado.text) == ["Posición desligada."]
    assert _ligadas(concepto) == ["Muro N1"]


@pytest.mark.parametrize("malo", NO_SE_LEEN, ids=IDS)
def test_los_planos_del_concepto_ignoran_el_que_no_es_un_pk(
    client, control, del_valle, muros, malo
):
    concepto = ligado(del_valle, control, "nivel", [muros["Muro PB"]])
    plano = PlanoDeConjunto.objects.create(
        contrato=del_valle,
        nombre="Conjunto norte",
        archivo="planos/conjunto-norte.pdf",
        subido_por=control,
        subido_en="2026-10-19T12:00Z",
    )
    client.force_login(control)

    respuesta = client.post(
        reverse("cobro:planos_del_concepto", args=[concepto.pk]),
        {"plano": [malo, plano.pk]},
        follow=True,
    )

    assert mensajes(respuesta.text) == [f"Planos de {concepto.clave} guardados."]
    assert list(concepto.planos.all()) == [plano]


@pytest.mark.parametrize("malo", NO_SE_LEEN, ids=IDS)
def test_las_fotos_del_concepto_ignoran_la_que_no_es_un_pk(client, control, del_valle, muros, malo):
    concepto = ligado(del_valle, control, "nivel", [muros["Muro PB"]])
    elegido = borradores.crear(control, del_valle)
    client.force_login(control)

    respuesta = client.post(
        reverse("cobro:fotos", args=[elegido.pk, concepto.pk]), {"foto": [malo]}, follow=True
    )

    assert mensajes(respuesta.text) == [f"Fotos de {concepto.clave} guardadas."]
    # Control: un pk que no es de una foto propuesta sí se pregunta, y se rechaza.
    otra = client.post(
        reverse("cobro:fotos", args=[elegido.pk, concepto.pk]), {"foto": [NO_EXISTE]}, follow=True
    )
    assert mensajes(otra.text) == [
        "Esa foto no es del avance de las unidades del concepto en esta estimación."
    ]


@pytest.mark.parametrize("malo", NO_SON_PK, ids=IDS_CON_NO_EXISTE)
def test_la_amortizacion_de_un_anticipo_que_no_es_un_pk_da_404(
    client, control, del_valle, muros, malo
):
    ligado(del_valle, control, "nivel", [muros["Muro PB"]])
    anticipo = contratos.agregar_anticipo(
        del_valle, numero="A-1", fecha=datetime.date(2026, 10, 1), monto=D("1000000")
    )
    elegido = borradores.crear(control, del_valle)
    client.force_login(control)
    url = reverse("cobro:amortizacion", args=[elegido.pk])

    respuesta = client.post(url, {"adelanto": malo, "monto": "1234.56", "motivo": "Acuerdo"})

    assert respuesta.status_code == 404
    assert caratula.de(elegido).actual.amortizaciones[0].sobrescrita is None
    # Control: con el anticipo del contrato, se sobrescribe.
    client.post(url, {"adelanto": anticipo.pk, "monto": "1234.56", "motivo": "Acuerdo"})
    assert caratula.de(elegido).actual.amortizaciones[0].sobrescrita == D("1234.56")


@pytest.mark.parametrize("malo", NO_SE_LEEN, ids=IDS)
def test_una_unidad_de_un_lote_que_no_es_un_pk_da_404(
    client, obra, control, del_valle, lotes, muros, archivos_en_memoria, malo
):
    concepto = ligado(del_valle, control, "nivel", [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    elegido = borradores.crear(control, del_valle)
    client.force_login(control)
    url = reverse("cobro:unidades_del_borrador", args=[elegido.pk, concepto.pk])
    buena = f"{lotes[0].pk}|PB|"

    assert client.post(url, {"mostrada": [f"{malo}|PB|", buena]}).status_code == 404
    # Control: con el lote del contrato, se guarda.
    respuesta = client.post(url, {"mostrada": [buena], "unidad": [buena]}, follow=True)
    assert mensajes(respuesta.text) == [f"Unidades de {concepto.clave} guardadas."]

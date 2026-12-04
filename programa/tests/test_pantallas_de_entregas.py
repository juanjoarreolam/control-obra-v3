"""Pantallas del programa de entregas (#218): la lista de contratos, el contrato con sus lotes y
la fecha en masa, el lote con su historial y su entrega, y la leyenda. Las ve quien ve el
programa o los contratos con el cliente (y quien edita entregas); edita solo control de obra.
Ninguna muestra importes (ADR 0004)."""

import datetime

import pytest
from django.urls import reverse

from cobro import contratos
from cobro.tests.utiles import contrato
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, vigente
from presupuesto.tests.utiles import con_edificios, publicar_sintetico
from programa import entregas
from programa.models import Entrega, FechaComprometida
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

DICIEMBRE = datetime.date(2026, 12, 15)
ENERO = datetime.date(2027, 1, 29)
AYER = datetime.date(2026, 10, 19)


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
    presupuesto = publicar_sintetico(obra, con_edificios(10), nivel_de_lotificacion=2).presupuesto
    return vigente.lotes(presupuesto)


@pytest.fixture
def del_valle(obra, control, lotes):
    elegido = contrato(obra, quien=control)
    contratos.agregar_lotes(elegido, lotes)
    return elegido


def _con(clave, obra):
    usuario = crear_usuario(f"con-{clave}")
    asignar(usuario, clave, obra)
    return usuario


def _pantallas(contrato, lote):
    return [
        reverse("programa:entregas_de_la_obra", args=[contrato.obra_id]),
        reverse("programa:entregas", args=[contrato.pk]),
        reverse("programa:entrega_del_lote", args=[contrato.pk, lote.pk]),
        reverse("programa:leyenda", args=[contrato.pk]),
    ]


def _fechas(lotes):
    por_lote = dict(FechaComprometida.objects.values_list("lote", "fecha"))
    return [por_lote.get(lote.pk) for lote in lotes]


def test_control_de_obra_pone_la_fecha_por_primera_vez_a_los_lotes_de_una_etapa_sin_motivo(
    client, obra, control, lotes, del_valle
):
    primera = ficha_del_lote.nueva_etapa(obra, "Primera etapa")
    for lote in lotes[:5]:
        ficha_del_lote.cambiar(lote, manzana=None, etapa=primera)
    client.force_login(control)
    url = reverse("programa:entregas", args=[del_valle.pk])

    marcadas = client.get(url, {"etapa": primera.pk, "todos": "1"}).content.decode()
    assert marcadas.count('name="lote"') == 5 and marcadas.count("checked") == 5
    respuesta = client.post(
        f"{url}?etapa={primera.pk}",
        {"lote": [lote.pk for lote in lotes[:5]], "fecha": "2026-12-15", "motivo": ""},
        follow=True,
    )

    assert respuesta.redirect_chain[-1][0] == f"{url}?etapa={primera.pk}"
    assert "Fecha comprometida del 15/12/2026 en 5 lotes." in respuesta.content.decode()
    assert _fechas(lotes) == [DICIEMBRE] * 5 + [None] * 5


def test_cambiar_la_fecha_de_tres_que_ya_tenian_pide_un_motivo(client, control, lotes, del_valle):
    entregas.comprometer(control, del_valle, lotes[:3], DICIEMBRE)
    client.force_login(control)
    url = reverse("programa:entregas", args=[del_valle.pk])
    datos = {"lote": [lote.pk for lote in lotes[:3]], "fecha": "2027-01-29"}

    sin_motivo = client.post(url, {**datos, "motivo": ""})
    html = sin_motivo.content.decode()
    assert "Escribe el motivo del cambio: 3 lotes ya tenían fecha comprometida." in html
    assert html.count("checked") == 3 and 'value="2027-01-29"' in html
    assert _fechas(lotes[:3]) == [DICIEMBRE] * 3

    client.post(url, {**datos, "motivo": "El cliente pidió moverla."})

    assert _fechas(lotes[:3]) == [ENERO] * 3
    for lote in lotes[:3]:
        assert [(r.anterior, r.motivo) for r in entregas.historial(lote)][-1] == (
            DICIEMBRE,
            "El cliente pidió moverla.",
        )


def test_el_lote_registra_su_entrega_y_ya_no_admite_otra_ni_cambio_de_fecha(
    client, control, lotes, del_valle
):
    septimo = lotes[6]
    entregas.comprometer(control, del_valle, [septimo], DICIEMBRE)
    client.force_login(control)
    url = reverse("programa:entrega_del_lote", args=[del_valle.pk, septimo.pk])

    assert 'name="fecha_del_acta"' in client.get(url).content.decode()
    respuesta = client.post(url, {"fecha_del_acta": "2026-10-19"}, follow=True)
    html = respuesta.content.decode()
    assert "Entrega de «Entrega de Edificio 7» registrada." in html
    assert "Acta del 19/10/2026" in html and 'name="fecha_del_acta"' not in html

    otra = client.post(url, {"fecha_del_acta": "2026-10-20"}).content.decode()
    cambio = client.post(url, {"fecha": "2027-01-29", "motivo": "Se movió."}).content.decode()
    assert "ya tiene su entrega" in otra
    assert "ya se entregó" in cambio
    assert Entrega.objects.get().fecha_del_acta == AYER
    assert _fechas([septimo]) == [DICIEMBRE]


def test_el_lote_muestra_su_fecha_original_y_su_historial(client, control, lotes, del_valle):
    entregas.comprometer(control, del_valle, [lotes[0]], DICIEMBRE)
    client.force_login(control)
    url = reverse("programa:entrega_del_lote", args=[del_valle.pk, lotes[0].pk])

    client.post(url, {"fecha": "2027-01-29", "motivo": "Lluvias de diciembre."})
    html = client.get(url).content.decode()

    historial = elemento(html, "[data-historial]")
    assert "Lluvias de diciembre." in historial and "La original" in historial
    assert "15/12/2026" in historial and "29/01/2027" in historial
    # El historial también trae el 15/12/2026: la original se busca en su campo.
    original = elemento(html, "[data-fecha-original]")
    assert "15/12/2026" in original and "cambió 1 vez" in original


def test_la_lista_muestra_el_semaforo_y_la_original_de_los_cambiados(
    client, control, lotes, del_valle
):
    entregas.comprometer(control, del_valle, [lotes[0]], AYER)
    entregas.comprometer(control, del_valle, [lotes[1]], DICIEMBRE)
    entregas.comprometer(control, del_valle, [lotes[1]], ENERO, "Cambio.")
    entregas.entregar(control, del_valle, lotes[2], AYER)
    client.force_login(control)

    html = client.get(reverse("programa:entregas", args=[del_valle.pk])).content.decode()

    assert "etiqueta--vencido" in html and "etiqueta--en_fecha" in html
    assert "etiqueta--entregado" in html and "etiqueta--sin_fecha" in html
    assert "original 15/12/2026" in html
    assert "1 entregado · 1 en fecha · 1 vencido · 7 sin fecha" in html


def test_la_leyenda_agrupa_por_fecha_con_sus_conteos(client, control, lotes, del_valle):
    entregas.comprometer(control, del_valle, lotes[:4], ENERO)
    entregas.comprometer(control, del_valle, lotes[4:7], DICIEMBRE)
    client.force_login(control)

    html = client.get(reverse("programa:leyenda", args=[del_valle.pk])).content.decode()

    assert "10 lotes en 3 grupos" in html
    assert html.index("15/12/2026") < html.index("29/01/2027") < html.index("Sin fecha")
    assert "· 3 lotes" in html and "· 4 lotes" in html
    assert "<form" not in html.split("<main")[1].split("</main>")[0]


def test_la_lista_de_contratos_del_programa_no_pasa_por_el_cobro(
    client, obra, control, lotes, del_valle
):
    entregas.comprometer(control, del_valle, [lotes[0]], AYER)
    residente = _con("residente", obra)
    client.force_login(residente)

    html = client.get(reverse("programa:entregas_de_la_obra", args=[obra.pk])).content.decode()

    assert reverse("programa:entregas", args=[del_valle.pk]) in html
    assert "10 lotes · 0 entregados · 1 vencido · 9 sin fecha" in html
    assert reverse("cobro:contrato", args=[del_valle.pk]) not in html


@pytest.mark.parametrize("clave", ["compras", "residente", "direccion", "contabilidad"])
def test_quien_ve_sin_editar_ve_las_pantallas_sin_controles(client, obra, lotes, del_valle, clave):
    client.force_login(_con(clave, obra))

    for url in _pantallas(del_valle, lotes[0]):
        respuesta = client.get(url)
        assert respuesta.status_code == 200, url
        html = respuesta.content.decode()
        assert 'name="lote"' not in html and 'name="fecha' not in html, url
    lista = reverse("programa:entregas", args=[del_valle.pk])
    lote = reverse("programa:entrega_del_lote", args=[del_valle.pk, lotes[0].pk])
    assert client.post(lista, {"lote": [lotes[0].pk], "fecha": "2026-12-15"}).status_code == 403
    assert client.post(lote, {"fecha_del_acta": "2026-10-19"}).status_code == 403
    assert not FechaComprometida.objects.exists() and not Entrega.objects.exists()


@pytest.mark.parametrize("clave", ["almacenista", None])
def test_quien_no_ve_el_programa_ni_los_contratos_no_entra(client, obra, lotes, del_valle, clave):
    usuario = _con(clave, obra) if clave else crear_usuario("sin-rol")
    client.force_login(usuario)

    for url in _pantallas(del_valle, lotes[0]):
        assert client.get(url).status_code == 403, url


def test_quien_solo_edita_entregas_entra_y_edita(client, obra, lotes, del_valle):
    Rol.objects.create(clave="solo-entregas", nombre="Solo entregas", permisos=["entregas.editar"])
    client.force_login(_con("solo-entregas", obra))
    url = reverse("programa:entregas", args=[del_valle.pk])

    assert 'name="lote"' in client.get(url).content.decode()
    client.post(url, {"lote": [lotes[0].pk], "fecha": "2026-12-15"})

    assert _fechas([lotes[0]]) == [DICIEMBRE]


def test_ver_el_contrato_solo_para_quien_ve_los_contratos_con_el_cliente(client, obra, del_valle):
    url = reverse("programa:entregas", args=[del_valle.pk])
    contrato_url = reverse("cobro:contrato", args=[del_valle.pk])

    client.force_login(_con("direccion", obra))
    assert contrato_url in client.get(url).content.decode()
    client.force_login(_con("compras", obra))
    assert contrato_url not in client.get(url).content.decode()


def test_ninguna_pantalla_muestra_importes_ni_a_quien_ve_los_del_contrato(
    client, obra, control, lotes, del_valle
):
    entregas.comprometer(control, del_valle, lotes[:3], DICIEMBRE)
    entregas.entregar(control, del_valle, lotes[0], AYER)
    client.force_login(_con("direccion", obra))
    assert muestra_monto(client.get(reverse("cobro:contrato", args=[del_valle.pk])), 10000000)

    for url in _pantallas(del_valle, lotes[0]):
        respuesta = client.get(url)
        assert not muestra_monto(respuesta, del_valle.monto_original), url
        assert "$" not in respuesta.content.decode(), url


def test_un_lote_de_otro_contrato_da_404(client, obra, control, lotes):
    primero = contrato(obra, "INF-0001", quien=control)
    segundo = contrato(obra, "INF-0002", quien=control)
    contratos.agregar_lotes(primero, lotes[:5])
    contratos.agregar_lotes(segundo, lotes[5:])
    client.force_login(control)

    def pantalla(elegido, lote):
        return client.get(reverse("programa:entrega_del_lote", args=[elegido.pk, lote.pk]))

    assert pantalla(segundo, lotes[5]).status_code == 200
    assert pantalla(primero, lotes[5]).status_code == 404  # de la misma obra, en el segundo


def test_quitar_del_contrato_un_lote_con_fecha_comprometida_se_rechaza_en_pantalla(
    client, control, lotes, del_valle
):
    entregas.comprometer(control, del_valle, [lotes[0]], DICIEMBRE)
    client.force_login(control)

    respuesta = client.post(
        reverse("cobro:quitar_lote", args=[del_valle.pk]), {"lote": lotes[0].pk}, follow=True
    )

    assert "ya tiene programa de entregas: no se quita del contrato" in respuesta.content.decode()
    assert lotes[0] in [f.lote for f in contratos.lotes(del_valle)]


def test_las_pantallas_del_contrato_saben_su_obra_aunque_la_ultima_fuera_otra(
    client, obra, control, lotes, del_valle
):
    # Con dos obras y la otra en la sesión, la obra sale de la ruta y no por descarte.
    otra = crear_obra("Otra obra")
    asignar(control, "control-de-obra", otra)
    client.force_login(control)

    for url in _pantallas(del_valle, lotes[0]):
        client.get(reverse("obras:obra", args=[otra.pk]))
        assert client.get(url).context["nav_obra"] == obra, url

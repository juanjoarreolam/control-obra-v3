"""La captura de un gasto indirecto se registra una sola vez (spec #92, ticket #95; ADR 0032), por
la pantalla de Pagos › Gastos indirectos: el formulario es la captura en la obra enviada y lleva el
token del registro común; el segundo envío del mismo formulario lleva a la lista de esa obra con
un mensaje informativo, sin capturar otro gasto ni avisar otro rebase. Corregir un gasto no lo
lleva: fija un valor.

Los datos están en `pagos.tests.casos_de_los_gastos_indirectos`, sin sus gastos: el reloj, en el
miércoles 21 oct 2026 a las 10:00; Arboleda al 6.03 % (bolsa de indirectos de $3,215.04) con
«Vigilancia nocturna» del 14 oct por $850.50 ya capturada por C1; Cumbres al 0 % y sin gastos.
Disponible de Arboleda: $2,364.54. Los dos envíos a la vez, en
`test_el_gasto_indirecto_una_vez_concurrente.py`.
"""

from decimal import Decimal as D

import pytest
from django.forms import ModelChoiceField
from django.urls import reverse

from cuentas import doble_envio
from cuentas.models import FormularioEnviado
from obras.models import AvisoRecibido
from pagos import bolsa_de_indirectos, gastos_indirectos, registrar_pago
from pagos.models import GastoIndirecto
from pagos.tests.casos_de_los_gastos_indirectos import (
    RENTA,
    VIGILANCIA,
    Gastos,
    con_la_vigilancia,
    dia,
)
from pagos.tests.test_aviso_de_rebase_de_indirectos import _avisos_tras
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.enviar_una_vez import CAMPO, MARCA, SCRIPT
from tests.envio import PROTEGIDO, como_datos, envio_al_abrir, lo_que_manda

pytestmark = pytest.mark.django_db

URL = reverse("pagos:gastos_indirectos")

CAPTURADA = (f"Gasto indirecto «{RENTA}» capturado en Arboleda.", "success")
# «Ese formulario ya se había enviado: no se capturó otro gasto indirecto. Para capturar otro, abre
# el formulario de nuevo.»
YA_SE_HABIA_ENVIADO = (doble_envio.YA_SE_HABIA_ENVIADO + gastos_indirectos.OTRO_GASTO, "info")
CADUCO = doble_envio.CADUCO
REBASADA = f"La bolsa de indirectos quedó rebasada con el gasto indirecto «{RENTA}»."
OBLIGATORIO = "Este campo es obligatorio."
AUN_NO_LLEGA = "El 22/10/2026 aún no llega: el gasto indirecto se captura ya pagado."
EN_CERO = "El monto del gasto indirecto debe ser mayor que cero."
MEDIO_CENTAVO = "El monto del gasto indirecto va a centavos: con dos decimales a lo más."
OPCION_NO_VALIDA = str(ModelChoiceField.default_error_messages["invalid_choice"])


@pytest.fixture
def c(time_machine):
    return con_la_vigilancia(time_machine)


def _lista(obra) -> str:
    return f"{URL}?obra={obra.pk}"


def _abierta(client, quien, obra, **cambios) -> dict:
    """Lo que manda la captura abierta por `quien` (su token, el de esa apertura), con la renta
    del 5 oct en `obra` y `cambios` escritos encima."""
    client.force_login(quien)
    envio = envio_al_abrir(client, URL)
    renta = {"obra": str(obra.pk), "concepto": RENTA, "fecha": "2026-10-05", "monto": "1200.00"}
    return {**envio, **{campo: [valor] for campo, valor in {**renta, **cambios}.items()}}


def _enviada(client, envio):
    return client.post(URL, envio, follow=True)


def _en_la_lista(respuesta, obra) -> list[tuple[str, str]]:
    """Los mensajes de la lista de gastos de `obra`, a la que llevó `respuesta`."""
    assert respuesta.redirect_chain[-1][0] == _lista(obra)
    return mensajes_con_su_nivel(respuesta.content.decode())


def _en_la_captura(respuesta) -> str:
    """La captura, pintada otra vez con su rechazo."""
    assert respuesta.status_code == 200
    assert not respuesta.redirect_chain
    return texto(elemento(respuesta.content.decode(), "[data-capturar-gasto]"))


def _bajo_la_obra(respuesta) -> str:
    """Lo que la captura, pintada otra vez con su rechazo, dice bajo la obra."""
    _en_la_captura(respuesta)
    captura = elemento(respuesta.content.decode(), "[data-capturar-gasto]")
    return texto(elemento(captura, "#id_obra_error"))


def _gastos(obra) -> list[tuple[str, D]]:
    return list(
        GastoIndirecto.objects.filter(obra=obra).order_by("pk").values_list("concepto", "monto")
    )


def _disponible(obra) -> D:
    return bolsa_de_indirectos.de(obra).disponible


def _capturada(client, c) -> dict:
    """C1 captura la renta en Arboleda; da lo que mandó, para mandarlo otra vez."""
    envio = _abierta(client, c.c1, c.arboleda)
    assert _en_la_lista(_enviada(client, envio), c.arboleda) == [CAPTURADA]
    return envio


# El segundo envío del mismo formulario no captura otro gasto ni avisa otro rebase.


def test_la_renta_se_captura_y_deja_1164_54_disponibles_sin_aviso(client, c):
    envio = _abierta(client, c.c1, c.arboleda)

    respuesta = []
    avisos = _avisos_tras(lambda: respuesta.append(_enviada(client, envio)))

    assert _en_la_lista(respuesta[0], c.arboleda) == [CAPTURADA]
    assert _gastos(c.arboleda) == [(VIGILANCIA, D("850.50")), (RENTA, D("1200.00"))]
    assert _disponible(c.arboleda) == D("1164.54")
    assert avisos == []


def test_el_mismo_formulario_otra_vez_no_captura_otra_renta_ni_avisa(client, c):
    envio = _capturada(client, c)

    segunda = []
    avisos = _avisos_tras(lambda: segunda.append(_enviada(client, envio)))

    assert _en_la_lista(segunda[0], c.arboleda) == [YA_SE_HABIA_ENVIADO]
    assert len(_gastos(c.arboleda)) == 2
    assert _disponible(c.arboleda) == D("1164.54")  # y no -$35.46
    assert avisos == []


def test_tras_el_segundo_envio_la_bolsa_y_el_reporte_de_costo_cargan_una_renta(client, c):
    envio = _capturada(client, c)
    _enviada(client, envio)

    client.force_login(c.direccion)
    bolsa = client.get(reverse("reportes:indirectos", args=[c.arboleda.pk])).content.decode()
    costo = client.get(reverse("reportes:obra", args=[c.arboleda.pk])).content.decode()

    cifras = elemento(bolsa, "[data-cifras-de-la-bolsa-de-indirectos]")
    assert texto(elemento(cifras, "[data-cifra=disponible]")) == "$1,164.54"
    assert "data-rebasada" not in bolsa
    renglon = elemento(costo, "[data-renglon-de-indirectos]")
    assert texto(elemento(renglon, "[data-etiqueta=Real]")) == "$2,050.50"  # no $3,250.50


def test_abierto_de_nuevo_con_la_misma_renta_si_se_captura_y_avisa_una_vez(client, c):
    _capturada(client, c)
    otra = _abierta(client, c.c1, c.arboleda)

    respuesta = []
    avisos = _avisos_tras(lambda: respuesta.append(_enviada(client, otra)))

    assert _en_la_lista(respuesta[0], c.arboleda) == [CAPTURADA]
    assert len(_gastos(c.arboleda)) == 3
    assert _disponible(c.arboleda) == D("-35.46")
    assert {aviso.texto for aviso in avisos} == {REBASADA}
    # Una sola vez: cada quien lo recibe una vez, no una por cada renta.
    recibido_por = list(
        AvisoRecibido.objects.filter(aviso__in=avisos).values_list("usuario__username", flat=True)
    )
    assert recibido_por and len(recibido_por) == len(set(recibido_por))


def test_atras_con_otros_datos_no_captura_la_papeleria(client, c):
    envio = _capturada(client, c)

    papeleria = {"concepto": ["Papelería"], "fecha": ["2026-10-20"], "monto": ["100.00"]}
    segunda = _enviada(client, {**envio, **papeleria})

    assert _en_la_lista(segunda, c.arboleda) == [YA_SE_HABIA_ENVIADO]
    assert not GastoIndirecto.objects.filter(concepto="Papelería").exists()
    assert len(_gastos(c.arboleda)) == 2


# El mensaje le gana a cualquier rechazo de los demás campos; la obra es la excepción.

RECHAZOS = [
    ({"concepto": [""]}, OBLIGATORIO),
    ({"fecha": ["2026-10-22"]}, AUN_NO_LLEGA),
    ({"monto": ["0.00"]}, EN_CERO),
]
IDS = ["sin-concepto", "fecha-futura", "monto-en-cero"]


@pytest.mark.parametrize(("cambio", "rechazo"), RECHAZOS, ids=IDS)
def test_un_rechazo_no_le_gana_al_mensaje(client, c, cambio, rechazo):
    envio = _capturada(client, c)

    segunda = _enviada(client, {**envio, **cambio})

    assert _en_la_lista(segunda, c.arboleda) == [YA_SE_HABIA_ENVIADO]
    assert rechazo not in segunda.content.decode()
    assert len(_gastos(c.arboleda)) == 2


@pytest.mark.parametrize(("cambio", "rechazo"), RECHAZOS, ids=IDS)
def test_con_un_formulario_recien_abierto_el_rechazo_si_sale(client, c, cambio, rechazo):
    respuesta = _enviada(client, {**_abierta(client, c.c1, c.arboleda), **cambio})

    assert rechazo in _en_la_captura(respuesta)
    assert _gastos(c.arboleda) == [(VIGILANCIA, D("850.50"))]


def test_el_mismo_formulario_sin_obra_lo_rechaza_el_formulario(client, c):
    envio = _capturada(client, c)

    respuesta = _enviada(client, {**envio, "obra": [""]})

    assert _bajo_la_obra(respuesta) == OBLIGATORIO
    assert "Ese formulario ya se había enviado" not in respuesta.content.decode()
    assert len(_gastos(c.arboleda)) == 2


# Un gasto rechazado por el dominio se corrige y se envía con el mismo formulario.


def test_el_medio_centavo_se_corrige_y_se_manda_con_el_mismo_formulario(client, c):
    papeleria = {"concepto": "Papelería", "fecha": "2026-10-20", "monto": "10.005"}
    envio = _abierta(client, c.c1, c.arboleda, **papeleria)

    rechazada = _enviada(client, envio)

    assert MEDIO_CENTAVO in _en_la_captura(rechazada)
    assert not GastoIndirecto.objects.filter(concepto="Papelería").exists()
    otra_vez = como_datos(lo_que_manda(rechazada.content.decode(), PROTEGIDO))
    assert otra_vez["token"] == envio["token"]

    corregida = _enviada(client, {**otra_vez, "monto": ["10.00"]})

    assert _en_la_lista(corregida, c.arboleda) == [
        ("Gasto indirecto «Papelería» capturado en Arboleda.", "success")
    ]
    una_vez_mas = _enviada(client, {**otra_vez, "monto": ["10.00"]})
    assert _en_la_lista(una_vez_mas, c.arboleda) == [YA_SE_HABIA_ENVIADO]
    assert list(
        GastoIndirecto.objects.filter(concepto="Papelería").values_list("monto", flat=True)
    ) == [D("10.00")]


# Abrir el formulario de nuevo captura otro gasto; dos formularios abiertos aparte, los dos.


def test_dos_formularios_abiertos_aparte_con_la_misma_renta_capturan_las_dos(client, c):
    uno, otro = _abierta(client, c.c1, c.arboleda), _abierta(client, c.c1, c.arboleda)

    _enviada(client, uno)
    _enviada(client, otro)

    assert [g for g in _gastos(c.arboleda) if g[0] == RENTA] == [(RENTA, D("1200.00"))] * 2
    assert len(_gastos(c.arboleda)) == 3
    assert _disponible(c.arboleda) == D("-35.46")
    # Control: el primero, mandado otra vez, ya se había enviado.
    assert _en_la_lista(_enviada(client, uno), c.arboleda) == [YA_SE_HABIA_ENVIADO]
    assert len(_gastos(c.arboleda)) == 3


# Sin token, con uno ilegible, con el de otro formulario o con el de otra obra: «caducó».


@pytest.mark.parametrize("token", [None, "no-es-un-token"], ids=["sin-token", "ilegible"])
def test_sin_token_o_con_uno_ilegible_caduco_y_no_se_captura(client, c, token):
    envio = _abierta(client, c.c1, c.arboleda)
    if token is None:
        del envio["token"]
    else:
        envio["token"] = [token]

    respuesta = _enviada(client, envio)

    assert CADUCO in _en_la_captura(respuesta)
    assert _gastos(c.arboleda) == [(VIGILANCIA, D("850.50"))]


def test_el_token_de_registrar_pago_caduco(client, time_machine):
    """El de «Registrar pago» con lo por facturar de CA-1 marcado, ya enviado (el pago de un
    pedido se registra ahí desde la spec #172)."""
    c = Gastos(time_machine, con_gastos=False, con_el_pedido=True)
    ca1 = c.ca1
    client.force_login(c.c1)
    pago = {
        **envio_al_abrir(client, registrar_pago.direccion(ca1.empresa, ca1.proveedor, ca1)),
        "monto": ["100.00"],
        f"monto-{registrar_pago.clave(ca1)}": ["100.00"],
        "referencia": ["SPEI 2"],
    }
    enviado = client.post(
        reverse("pagos:registrar_pago", args=[ca1.empresa.pk, ca1.proveedor.pk]), pago
    )
    assert enviado.status_code == 302

    respuesta = _enviada(client, {**_abierta(client, c.c1, c.arboleda), "token": pago["token"]})

    assert CADUCO in _en_la_captura(respuesta)
    assert _gastos(c.arboleda) == []
    assert sorted(c.ca1.pagos_sin_factura.values_list("monto", flat=True)) == [
        D("100.00"),
        D("1000.00"),
    ]
    # Control: con su propio token, la captura sí entra.
    assert _en_la_lista(_enviada(client, _abierta(client, c.c1, c.arboleda)), c.arboleda) == [
        CAPTURADA
    ]


def test_el_formulario_de_arboleda_a_cumbres_caduco(client, c):
    envio = _capturada(client, c)
    topografia = {"concepto": ["Topografía"], "fecha": ["2026-10-08"], "monto": ["500.00"]}

    respuesta = _enviada(client, {**envio, **topografia, "obra": [str(c.cumbres.pk)]})

    assert CADUCO in _en_la_captura(respuesta)
    assert _gastos(c.cumbres) == []
    # Control: ese mismo formulario, a Arboleda, ya se había enviado.
    assert _en_la_lista(_enviada(client, envio), c.arboleda) == [YA_SE_HABIA_ENVIADO]


def test_el_formulario_de_arboleda_a_cumbres_sin_concepto_tambien_dice_que_caduco(client, c):
    """Que el formulario caducó lo dice la vista con lo que contestó el registro, sin esperar a
    que el formulario pase: si no, la captura solo pintaría «Este campo es obligatorio.»."""
    envio = _capturada(client, c)

    respuesta = _enviada(client, {**envio, "obra": [str(c.cumbres.pk)], "concepto": [""]})

    assert CADUCO in _en_la_captura(respuesta)
    assert _gastos(c.cumbres) == []


@pytest.mark.parametrize("obra", ["abc", "999999"], ids=["ilegible", "no-existe"])
def test_una_obra_ilegible_o_que_no_existe_la_rechaza_el_formulario(client, c, obra):
    envio = _capturada(client, c)

    respuesta = _enviada(client, {**envio, "obra": [obra]})

    assert _bajo_la_obra(respuesta) == OPCION_NO_VALIDA
    assert "Ese formulario ya se había enviado" not in respuesta.content.decode()
    assert len(_gastos(c.arboleda)) == 2


# El permiso va antes que el formulario, y quien solo ve Pagos no ve la captura.


def test_c2_manda_a_cumbres_el_formulario_de_c1_y_responde_403_sin_el_mensaje(client, c):
    envio = _capturada(client, c)

    client.force_login(c.c2)
    respuesta = client.post(URL, {**envio, "obra": [str(c.cumbres.pk)]})

    assert respuesta.status_code == 403
    lista = client.get(_lista(c.arboleda)).content.decode()
    assert "Ese formulario ya se había enviado" not in lista
    assert _gastos(c.cumbres) == []
    # Control: C1, con ese formulario a Arboleda, ve el mensaje.
    client.force_login(c.c1)
    assert _en_la_lista(_enviada(client, envio), c.arboleda) == [YA_SE_HABIA_ENVIADO]


def test_c2_manda_a_cumbres_el_formulario_que_c1_ya_envio_a_cumbres_y_responde_403(client, c):
    """El registro sí conoce ese formulario en Cumbres: si la vista le preguntara antes de exigir
    el permiso, C2, que no registra pagos ahí, llegaría a la lista de Cumbres con el mensaje."""
    topografia = {"concepto": "Topografía", "fecha": "2026-10-08", "monto": "500.00"}
    envio = _abierta(client, c.c1, c.cumbres, **topografia)
    assert _enviada(client, envio).redirect_chain[-1][0] == _lista(c.cumbres)
    assert _gastos(c.cumbres) == [("Topografía", D("500.00"))]

    client.force_login(c.c2)
    respuesta = client.post(URL, envio)

    assert respuesta.status_code == 403
    assert _gastos(c.cumbres) == [("Topografía", D("500.00"))]
    # Control: C1, con ese formulario a Cumbres, ve el mensaje.
    client.force_login(c.c1)
    assert _en_la_lista(_enviada(client, envio), c.cumbres) == [YA_SE_HABIA_ENVIADO]


def test_v_que_solo_ve_pagos_no_tiene_la_captura_ni_su_marca_ni_el_script(client, c):
    client.force_login(c.v)
    de_v = client.get(URL).content.decode()

    assert "data-capturar-gasto" not in de_v
    assert MARCA not in de_v and CAMPO not in de_v and not SCRIPT.search(de_v)
    assert VIGILANCIA in texto(elemento(de_v, "[data-gastos]"))  # control: ve la lista
    # Control: C1, en la misma pantalla, sí tiene los tres.
    client.force_login(c.c1)
    de_c1 = client.get(URL).content.decode()
    assert CAMPO in elemento(elemento(de_c1, "[data-capturar-gasto]"), PROTEGIDO)
    assert SCRIPT.search(de_c1)


# Corregir un gasto sigue como hoy: sin token y fija un valor.


def _corregir(gasto) -> str:
    return reverse("pagos:gasto_indirecto", args=[gasto.pk])


def test_c2_corrige_la_renta_a_1300_sin_token_y_ningun_formulario_queda_apartado(client, c):
    renta = c.capturar(c.c1, c.arboleda, RENTA, dia(10, 5), "1200.00")
    client.force_login(c.c2)
    envio = como_datos(
        lo_que_manda(client.get(_corregir(renta)).content.decode(), "[data-corregir-gasto]")
    )

    assert "token" not in envio
    respuesta = client.post(_corregir(renta), {**envio, "monto": ["1300.00"]})

    assert respuesta.status_code == 302
    assert GastoIndirecto.objects.get(pk=renta.pk).monto == D("1300.00")
    assert not FormularioEnviado.objects.exists()


def test_la_correccion_no_trae_la_marca_ni_el_campo_ni_el_script(client, c):
    renta = c.capturar(c.c1, c.arboleda, RENTA, dia(10, 5), "1200.00")
    client.force_login(c.c1)

    corregir = client.get(_corregir(renta)).content.decode()

    assert 'name="monto"' in elemento(corregir, "[data-corregir-gasto]")  # control: el formulario
    assert MARCA not in corregir and CAMPO not in corregir and not SCRIPT.search(corregir)
    # Control: la captura sí los trae.
    captura = client.get(URL).content.decode()
    assert CAMPO in elemento(elemento(captura, "[data-capturar-gasto]"), PROTEGIDO)
    assert SCRIPT.search(captura)

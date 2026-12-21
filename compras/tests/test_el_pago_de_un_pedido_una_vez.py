"""Un pago de un pedido se registra una sola vez (spec #61, ticket #70): el formulario de los
pagos del pedido lleva el token del registro común de formularios ya enviados
(`cuentas.doble_envio`). Su segundo envío no registra otro pago ni se ve como error: lleva a los
pagos del pedido con un mensaje informativo, aunque el pedido ya no se pueda pagar o lo enviado ya
no cupiera en su saldo por pagar. Lo de dos envíos a la vez está en
`test_el_pago_de_un_pedido_una_vez_a_la_vez.py`.

CA-1, de Arboleda: 3 bultos de cemento a $195.00 más IVA del 16 %, $678.60. CA-2, otro pedido de
Arboleda: 2 bultos, $452.40. Los pagos llevan fecha del 15 de octubre de 2026, el día en que se
queda el reloj, y referencia «SPEI 123». Contabilidad ve costos; la caja registra pagos sin
verlos; auditoría solo ve los pagos.
"""

import datetime
import re
import uuid
from decimal import Decimal as D

import pytest
from django.db import transaction
from django.urls import reverse

from almacen import salidas
from compras import pagos, pedidos
from compras.models import Pedido
from compras.tests.utiles import arboleda, constructora_robledo, pedido_de_cemento
from cuentas import doble_envio
from cuentas.acciones import Accion
from cuentas.models import FormularioEnviado
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario
from tests.consultas import alrededor_del_candado, altas_de, anotar_consultas
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.envio import PROTEGIDO, como_datos, envio_al_abrir, lo_que_manda

pytestmark = pytest.mark.django_db

YA_SE_HABIA_ENVIADO = (
    "Ese formulario ya se había enviado: no se registró otro pago. Para registrar otro, abre el "
    "formulario de nuevo."
)
CADUCO = "El formulario caducó: vuelve a abrirlo."
PAGO = {"fecha": "2026-10-15", "monto": "300.00", "referencia": "SPEI 123"}
HOY = datetime.date(2026, 10, 15)


@pytest.fixture(autouse=True)
def _el_15_de_octubre(time_machine):
    time_machine.move_to(datetime.datetime(2026, 10, 15, 18, tzinfo=datetime.UTC), tick=False)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def robledo():
    return constructora_robledo()


@pytest.fixture
def ca1(g, robledo):
    pedido = pedido_de_cemento(g, robledo, "3")
    assert (pedido.folio, pagos.saldo_por_pagar(pedido)) == ("CA-1", D("678.60"))
    return pedido


@pytest.fixture
def ca2(g, robledo, ca1):
    pedido = pedido_de_cemento(g, robledo, "2")
    assert (pedido.folio, pagos.saldo_por_pagar(pedido)) == ("CA-2", D("452.40"))
    return pedido


@pytest.fixture
def contabilidad(g):
    usuario = crear_usuario("contabilidad")
    asignar(usuario, "contabilidad", g.obra)
    return usuario


@pytest.fixture
def admin():
    return crear_administrador("admin-de-los-roles")


@pytest.fixture
def caja(g, admin):
    """Registra pagos sin ver costos (ningún rol de serie es así)."""
    return con_rol(admin, crear_usuario("caja"), g.obra, Accion.REGISTRAR_PAGOS)


@pytest.fixture
def auditoria(g, admin):
    """Solo ve los pagos."""
    return con_rol(admin, crear_usuario("auditoria"), g.obra, Accion.VER_PAGOS)


def _url(pedido) -> str:
    return reverse("compras:pagos_del_pedido", args=[pedido.pk])


def _abierto(client, pedido, **datos) -> dict[str, list[str]]:
    """Los pagos de `pedido` recién abiertos y lo que manda su formulario, con su token, lleno
    con el pago de los casos y lo que cambien `datos`."""
    envio = envio_al_abrir(client, _url(pedido))
    return envio | {campo: [valor] for campo, valor in (PAGO | datos).items()}


def _enviado(client, pedido, envio):
    """Manda `envio` a los pagos de `pedido` y sigue a donde lleve."""
    return client.post(_url(pedido), envio, follow=True)


def _lo_que_manda(respuesta) -> dict[str, list[str]]:
    """Lo que manda el formulario que pintó `respuesta`, como lo dejó la pantalla."""
    return como_datos(lo_que_manda(respuesta.content.decode(), PROTEGIDO))


def _mensajes(respuesta) -> list[tuple[str, str]]:
    return mensajes_con_su_nivel(respuesta.content.decode())


def _errores_generales(respuesta) -> list[str]:
    """Los errores generales del formulario de los pagos, como se leen: los que Django pinta
    antes de sus campos (`errorlist nonfield`), dentro del registro del pago."""
    registrar = elemento(respuesta.content.decode(), "[data-registrar-pago]")
    listas = re.findall(r'<ul class="errorlist nonfield">(.*?)</ul>', registrar, re.S)
    return [texto(error) for lista in listas for error in re.findall(r"<li>(.*?)</li>", lista)]


def _montos(pedido) -> list[D]:
    return [p.monto for p in pagos.de(pedido)]


def _el_primero_termina_tras_la_pregunta(monkeypatch) -> None:
    """La ventana de dos envíos a la vez del mismo formulario: el primero termina justo después
    de que la pantalla, con el segundo, preguntó por su token. Su primera pregunta contesta como si
    el primero no hubiera terminado (nada); las que siguen, lo que hay."""
    original, preguntas = doble_envio.preguntar, []

    def preguntar(token, *formularios):
        preguntas.append(token)
        return None if len(preguntas) == 1 else original(token, *formularios)

    monkeypatch.setattr(doble_envio, "preguntar", preguntar)


# El mismo formulario, enviado dos veces, registra un solo pago.


def test_el_mismo_formulario_enviado_dos_veces_registra_un_solo_pago(client, contabilidad, ca1):
    client.force_login(contabilidad)
    envio = _abierto(client, ca1)

    primero = _enviado(client, ca1, envio)
    segundo = _enviado(client, ca1, envio)

    assert [p.monto for p in pagos.de(ca1)] == [D("300.00")]
    assert pagos.saldo_por_pagar(ca1) == D("378.60")  # no 78.60
    assert mensajes_con_su_nivel(primero.content.decode()) == [("Pago registrado.", "success")]
    assert segundo.redirect_chain == [(_url(ca1), 302)]
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_SE_HABIA_ENVIADO, "info")]


def test_el_pago_que_liquida_repetido_ve_el_mensaje_y_no_el_rechazo_del_tope(
    client, contabilidad, ca1
):
    client.force_login(contabilidad)
    envio = _abierto(client, ca1, monto="678.60")
    _enviado(client, ca1, envio)

    segundo = _enviado(client, ca1, envio)

    assert _montos(ca1) == [D("678.60")]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "El pago rebasa el saldo por pagar del pedido CA-1: $0.00." not in segundo.text


def test_quien_registra_sin_ver_costos_tambien_ve_el_mensaje_y_no_el_rechazo(client, caja, ca1):
    client.force_login(caja)
    envio = _abierto(client, ca1, monto="678.60")
    _enviado(client, ca1, envio)

    segundo = _enviado(client, ca1, envio)

    assert _montos(ca1) == [D("678.60")]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "El pago rebasa el saldo por pagar del pedido CA-1." not in segundo.text
    # Control: con un formulario abierto de nuevo, $0.01 sí recibe ese rechazo, sin el monto.
    otro = _enviado(client, ca1, _abierto(client, ca1, monto="0.01"))
    assert _errores_generales(otro) == ["El pago rebasa el saldo por pagar del pedido CA-1."]
    assert _montos(ca1) == [D("678.60")]


def test_atras_con_otro_monto_no_cambia_nada(client, contabilidad, ca1):
    client.force_login(contabilidad)
    envio = _abierto(client, ca1)
    _enviado(client, ca1, envio)

    segundo = _enviado(client, ca1, envio | {"monto": ["100.00"]})

    assert _montos(ca1) == [D("300.00")]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]


def test_el_segundo_envio_sin_referencia_ve_el_mensaje_y_no_el_campo_obligatorio(
    client, contabilidad, ca1
):
    client.force_login(contabilidad)
    envio = _abierto(client, ca1)
    _enviado(client, ca1, envio)

    segundo = _enviado(client, ca1, envio | {"referencia": [""]})

    assert _montos(ca1) == [D("300.00")]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "Este campo es obligatorio." not in segundo.text


def test_el_segundo_envio_con_el_token_entre_espacios_ve_el_mensaje(client, contabilidad, ca1):
    client.force_login(contabilidad)
    envio = _abierto(client, ca1)
    _enviado(client, ca1, envio)
    (token,) = envio["token"]

    segundo = _enviado(client, ca1, envio | {"token": [f"  {token} "], "referencia": [""]})

    assert segundo.redirect_chain == [(_url(ca1), 302)]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "Este campo es obligatorio." not in segundo.text
    assert _montos(ca1) == [D("300.00")]
    assert pagos.saldo_por_pagar(ca1) == D("378.60")


def test_un_token_libre_entre_espacios_sin_referencia_pide_la_referencia(client, contabilidad, ca1):
    client.force_login(contabilidad)
    libre = uuid.UUID("a1c4e7f0-2b3d-4e5f-8a9b-0c1d2e3f4a5b")
    envio = _abierto(client, ca1) | {"token": [f"  {libre} "], "referencia": [""]}

    respuesta = _enviado(client, ca1, envio)

    assert texto(elemento(respuesta.content.decode(), "#id_referencia_error")) == (
        "Este campo es obligatorio."
    )
    assert YA_SE_HABIA_ENVIADO not in respuesta.text
    assert _montos(ca1) == []


def test_el_pedido_que_ya_no_se_puede_pagar_lleva_el_segundo_envio_al_mensaje(
    client, g, contabilidad, ca1
):
    client.force_login(contabilidad)
    envio = _abierto(client, ca1)
    _enviado(client, ca1, envio)
    pedidos.cancelar(g.compras, ca1, "Ya no se necesita")

    segundo = _enviado(client, ca1, envio)

    assert segundo.redirect_chain == [(_url(ca1), 302)]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "El pedido CA-1 no se puede pagar." not in segundo.text
    # Control: un envío sin token a ese CA-1 cancelado recibe el rechazo de hoy.
    sin_token = {campo: valores for campo, valores in envio.items() if campo != "token"}
    assert _mensajes(_enviado(client, ca1, sin_token)) == [
        ("El pedido CA-1 no se puede pagar.", "error")
    ]
    assert _montos(ca1) == [D("300.00")]


def test_abierto_de_nuevo_con_los_mismos_datos_registra_otro_pago(client, contabilidad, ca1):
    client.force_login(contabilidad)
    _enviado(client, ca1, _abierto(client, ca1))

    otro = _enviado(client, ca1, _abierto(client, ca1))

    assert _mensajes(otro) == [("Pago registrado.", "success")]
    assert _montos(ca1) == [D("300.00"), D("300.00")]
    assert pagos.saldo_por_pagar(ca1) == D("78.60")


# Un rechazo nunca le gana al mensaje: antes de mostrarlo, o de salir sin registrar, la pantalla
# vuelve a preguntar.


def test_el_rechazo_del_formulario_no_le_gana_al_mensaje(monkeypatch, client, contabilidad, ca1):
    client.force_login(contabilidad)
    envio = _abierto(client, ca1)
    _enviado(client, ca1, envio)
    _el_primero_termina_tras_la_pregunta(monkeypatch)

    segundo = _enviado(client, ca1, envio | {"referencia": [""]})

    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "Este campo es obligatorio." not in segundo.text
    assert _montos(ca1) == [D("300.00")]


def test_el_pedido_que_ya_no_se_puede_pagar_no_le_gana_al_mensaje(
    monkeypatch, client, g, contabilidad, ca1
):
    client.force_login(contabilidad)
    envio = _abierto(client, ca1)
    _enviado(client, ca1, envio)
    pedidos.cancelar(g.compras, ca1, "Ya no se necesita")
    _el_primero_termina_tras_la_pregunta(monkeypatch)

    segundo = _enviado(client, ca1, envio)

    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "El pedido CA-1 no se puede pagar." not in segundo.text


# Después de un pago bueno, el formulario de la misma pantalla queda listo para otro.


def test_tras_un_pago_el_formulario_de_la_pantalla_registra_otro(client, contabilidad, ca1):
    client.force_login(contabilidad)
    envio = _abierto(client, ca1)
    primero = _enviado(client, ca1, envio)
    siguiente = _lo_que_manda(primero)
    assert siguiente["token"] != envio["token"]

    otro = _enviado(client, ca1, siguiente | {"monto": ["78.60"], "referencia": ["SPEI 124"]})

    assert _mensajes(otro) == [("Pago registrado.", "success")]
    assert _montos(ca1) == [D("300.00"), D("78.60")]
    assert pagos.saldo_por_pagar(ca1) == D("300.00")


# El permiso va antes que la pregunta por el token.


def test_quien_solo_ve_los_pagos_no_llega_al_mensaje(client, contabilidad, auditoria, ca1):
    client.force_login(contabilidad)
    envio = _abierto(client, ca1)
    _enviado(client, ca1, envio)
    client.force_login(auditoria)

    respuesta = client.post(_url(ca1), envio)

    assert respuesta.status_code == 403
    assert YA_SE_HABIA_ENVIADO not in client.get(_url(ca1)).text
    # Control: contabilidad, con ese token, sí llega a los pagos de CA-1 con el mensaje.
    client.force_login(contabilidad)
    assert _mensajes(_enviado(client, ca1, envio)) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert _montos(ca1) == [D("300.00")]


# Un pago rechazado se corrige y se manda otra vez desde la misma pantalla.


def test_el_pago_que_rebasa_se_corrige_y_se_registra_con_el_mismo_formulario(
    client, contabilidad, ca1
):
    client.force_login(contabilidad)
    envio = _abierto(client, ca1, monto="678.61")

    rechazo = _enviado(client, ca1, envio)

    assert _errores_generales(rechazo) == [
        "El pago rebasa el saldo por pagar del pedido CA-1: $678.60."
    ]
    corregido = _lo_que_manda(rechazo)
    assert corregido["token"] == envio["token"]
    registrado = _enviado(client, ca1, corregido | {"monto": ["678.60"]})
    assert _mensajes(registrado) == [("Pago registrado.", "success")]
    assert _montos(ca1) == [D("678.60")]


def test_la_fecha_futura_y_la_referencia_vacia_se_corrigen_con_el_mismo_formulario(
    client, contabilidad, ca1
):
    client.force_login(contabilidad)
    envio = _abierto(client, ca1, fecha="2026-10-16")

    manana = _enviado(client, ca1, envio)
    assert _errores_generales(manana) == ["La fecha del pago no puede ser futura."]
    sin_referencia = _enviado(
        client, ca1, _lo_que_manda(manana) | {"fecha": ["2026-10-15"], "referencia": [""]}
    )
    assert texto(elemento(sin_referencia.content.decode(), "#id_referencia_error")) == (
        "Este campo es obligatorio."
    )
    assert _montos(ca1) == []

    corregido = _lo_que_manda(sin_referencia) | {"referencia": ["SPEI 123"]}
    assert corregido["token"] == envio["token"]
    registrado = _enviado(client, ca1, corregido)
    assert _mensajes(registrado) == [("Pago registrado.", "success")]
    assert [
        (p.transferencia.fecha, p.monto, p.transferencia.referencia) for p in pagos.de(ca1)
    ] == [(HOY, D("300.00"), "SPEI 123")]


# Sin token, con uno ilegible o con el de otro formulario, «caducó» y no se registra nada.


@pytest.mark.parametrize("token", [None, "no-es-un-token"], ids=["sin-token", "ilegible"])
def test_sin_token_o_con_uno_ilegible_caduca_sin_registrar_nada(client, contabilidad, ca1, token):
    client.force_login(contabilidad)
    envio = {c: v for c, v in _abierto(client, ca1).items() if c != "token"}
    if token is not None:
        envio["token"] = [token]

    respuesta = _enviado(client, ca1, envio)

    assert respuesta.status_code == 200
    assert _errores_generales(respuesta) == [CADUCO]
    assert "(Campo oculto token)" not in respuesta.text
    assert pagos.saldo_por_pagar(ca1) == D("678.60")
    # Control: abierto de nuevo, se registra.
    _enviado(client, ca1, _abierto(client, ca1))
    assert _montos(ca1) == [D("300.00")]


def test_el_token_que_ya_pago_otro_pedido_caduca(client, contabilidad, ca1, ca2):
    client.force_login(contabilidad)
    de_ca2 = _abierto(client, ca2)
    _enviado(client, ca2, de_ca2)

    respuesta = _enviado(client, ca1, _abierto(client, ca1) | {"token": de_ca2["token"]})

    assert respuesta.status_code == 200
    assert _errores_generales(respuesta) == [CADUCO]
    assert _montos(ca1) == []
    assert _montos(ca2) == [D("300.00")]


def test_el_token_de_otro_formulario_caduca_antes_que_cualquier_otro_rechazo(
    client, contabilidad, ca1, ca2
):
    client.force_login(contabilidad)
    de_ca2 = _abierto(client, ca2)
    _enviado(client, ca2, de_ca2)

    respuesta = _enviado(
        client, ca1, _abierto(client, ca1, fecha="2026-10-16") | {"token": de_ca2["token"]}
    )

    assert _errores_generales(respuesta) == [CADUCO]
    assert _montos(ca1) == []


def test_el_token_que_aparto_recibir_del_mismo_pedido_caduca(client, g, contabilidad, ca1):
    token = uuid.uuid4()
    with transaction.atomic():
        doble_envio.apartar(token, doble_envio.Formulario("recibir", ca1.pk), g.compras)
    client.force_login(contabilidad)

    respuesta = _enviado(client, ca1, _abierto(client, ca1) | {"token": [str(token)]})

    assert _errores_generales(respuesta) == [CADUCO]
    assert pagos.saldo_por_pagar(ca1) == D("678.60")


def test_el_token_de_una_salida_de_la_obra_mandado_en_el_pago_caduca(client, g, contabilidad, ca1):
    token = uuid.uuid4()
    with transaction.atomic():
        doble_envio.apartar(
            token, salidas.formulario_de_la_salida_a_una_partida(ca1.obra_id), g.compras
        )
    client.force_login(contabilidad)

    respuesta = _enviado(client, ca1, _abierto(client, ca1) | {"token": [str(token)]})

    assert _errores_generales(respuesta) == [CADUCO]
    assert pagos.saldo_por_pagar(ca1) == D("678.60")
    # Control: con el token de su formulario, se registra.
    _enviado(client, ca1, _abierto(client, ca1))
    assert _montos(ca1) == [D("300.00")]


# La operación se sigue llamando sin token.


def test_registrar_sin_token_registra_cada_vez_y_no_anota_nada(contabilidad, ca1):
    for _ in range(2):
        pagos.registrar(contabilidad, ca1, fecha=HOY, monto=D("300.00"), referencia="SPEI 123")

    assert _montos(ca1) == [D("300.00"), D("300.00")]
    assert not FormularioEnviado.objects.exists()


def test_registrar_aparta_el_token_despues_del_candado_del_pedido(contabilidad, ca1):
    """Quien aparta el token ya tiene tomado su documento (ADR 0010): al revés, los pagos y
    Recibir del mismo pedido, con el mismo token mandado a mano, podrían esperarse uno al otro."""
    with anotar_consultas() as consultas:
        pagos.registrar(
            contabilidad,
            ca1,
            fecha=HOY,
            monto=D("300.00"),
            referencia="SPEI 123",
            token=uuid.uuid4(),
        )

    antes, despues = alrededor_del_candado(consultas, de=Pedido)
    assert altas_de(antes, FormularioEnviado) == 0
    assert altas_de(despues, FormularioEnviado) == 1

"""Un pago a un contratista se registra una sola vez (spec #61, ticket #70): el formulario de los
pagos de un contrato, con la estimación de subcontrato o el anticipo al contratista que se paga
como un dato más, lleva el token del registro común de formularios ya enviados
(`cuentas.doble_envio`). Su segundo envío no registra otro pago ni se ve como error: lleva a los
pagos del contrato, sin documento elegido, con un mensaje informativo. Lo de dos envíos a la vez
está en `test_el_pago_a_un_contratista_una_vez_a_la_vez.py`.

El C-1 es de 100 000 con anticipo de 30 000 (34 800 con IVA del 16 %) y retención de 5 %; su
Estimación 1 tiene $7,620.00 de líquido. El C-2, otro contrato, tiene un anticipo de 10 000
($11,600.00 con IVA). El C-3 está autorizado sin anticipo ni estimaciones autorizadas. Los pagos
llevan fecha del 15 de octubre de 2026, el día en que se queda el reloj, y referencia «SPEI 123».
"""

import datetime
import re
import uuid
from decimal import Decimal as D

import pytest
from django.db import transaction
from django.urls import reverse

from cuentas import doble_envio
from cuentas.models import FormularioEnviado
from obras.tests.utiles import asignar, crear_usuario
from subcontratos import contratos, pagos
from subcontratos.models import ContratoConContratista
from subcontratos.tests.utiles import (
    HERRERIA,
    autorizado,
    con_alcance,
    con_rol,
    contrato,
    en_lotes,
    estimacion_autorizada,
)
from tests.consultas import alrededor_del_candado, altas_de, anotar_consultas
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.envio import PROTEGIDO, como_datos, envio_al_abrir, lo_que_manda
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

YA_SE_HABIA_ENVIADO = (
    "Ese formulario ya se había enviado: no se registró otro pago. Para registrar otro, abre el "
    "formulario de nuevo."
)
CADUCO = "El formulario caducó: vuelve a abrirlo."
PAGO = {"fecha": "2026-10-15", "monto": "3000.00", "referencia": "SPEI 123"}
HOY = datetime.date(2026, 10, 15)


def _hoy(time_machine, dia: int):
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


@pytest.fixture
def c1(obra, control, direccion, muros, time_machine):
    _hoy(time_machine, 6)
    elegido = contrato(obra, control)
    con_alcance(elegido, muros["Muro PB"], D("40000"), 1)
    con_alcance(elegido, muros["Muro N1"], D("60000"), 1)
    contratos.editar(
        elegido.creado_por, elegido, contratos.Anticipo(D("30000"), datetime.date(2026, 10, 5))
    )
    autorizado(elegido, control, direccion)
    _hoy(time_machine, 15)
    assert (elegido.folio, pagos.saldo_por_pagar(elegido)) == ("C-1", D("34800.00"))
    return elegido


@pytest.fixture
def estimacion_1(obra, control, residente, direccion, muros, c1, time_machine, archivos_en_memoria):
    _hoy(time_machine, 8)
    capturar_con_foto(archivos_en_memoria, residente, obra, en_lotes(muros["Muro PB"], 1), 25)
    _hoy(time_machine, 9)
    estimacion = estimacion_autorizada(c1, control, direccion)
    _hoy(time_machine, 15)
    assert pagos.saldo_por_pagar(c1, estimacion) == D("7620.00")
    return estimacion


@pytest.fixture
def c2(obra, control, direccion, muros, c1, time_machine):
    _hoy(time_machine, 6)
    elegido = contrato(obra, control, HERRERIA)
    con_alcance(elegido, muros["Muro N2"], D("50000"), 2)
    contratos.editar(
        elegido.creado_por, elegido, contratos.Anticipo(D("10000"), datetime.date(2026, 10, 5))
    )
    autorizado(elegido, control, direccion)
    _hoy(time_machine, 15)
    assert (elegido.folio, pagos.saldo_por_pagar(elegido)) == ("C-2", D("11600.00"))
    return elegido


@pytest.fixture
def c3(obra, control, direccion, muros, c2, time_machine):
    _hoy(time_machine, 6)
    elegido = con_alcance(contrato(obra, control), muros["Muro N3"], D("1000"), 3)
    autorizado(elegido, control, direccion)
    _hoy(time_machine, 15)
    assert elegido.folio == "C-3"
    return elegido


@pytest.fixture
def contabilidad(obra):
    usuario = crear_usuario("contabilidad")
    asignar(usuario, "contabilidad", obra)
    return usuario


@pytest.fixture
def auditoria(obra, direccion):
    """Solo ve los pagos."""
    return con_rol(obra, direccion, "Auditora", "pagos.ver")


def _url(elegido, documento=None) -> str:
    url = reverse("subcontratos:pagos", args=[elegido.pk])
    return url if documento is None else f"{url}?documento={documento}"


def _abierto(client, elegido, documento=None, **datos) -> dict[str, list[str]]:
    """Los pagos de `elegido` recién abiertos desde «Pagar» de `documento` (sin él, sin documento
    elegido) y lo que manda su formulario, con su token, lleno con el pago de los casos y lo que
    cambien `datos`."""
    envio = envio_al_abrir(client, _url(elegido, documento))
    return envio | {campo: [valor] for campo, valor in (PAGO | datos).items()}


def _enviado(client, elegido, envio, documento=None):
    """Manda `envio` a los pagos de `elegido` abiertos desde «Pagar» de `documento` y sigue a
    donde lleve."""
    return client.post(_url(elegido, documento), envio, follow=True)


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


def _pagados(elegido) -> list[tuple[str, D]]:
    return [(p.concepto, p.monto) for p in pagos.de(elegido)]


def _el_primero_termina_tras_la_pregunta(monkeypatch) -> None:
    """La ventana de dos envíos a la vez del mismo formulario: el primero termina justo después
    de que la pantalla, con el segundo, preguntó por su token. Su primera pregunta contesta como si
    el primero no hubiera terminado (nada); las que siguen, lo que hay."""
    original, preguntas = doble_envio.preguntar, []

    def preguntar(token, *formularios):
        preguntas.append(token)
        return None if len(preguntas) == 1 else original(token, *formularios)

    monkeypatch.setattr(doble_envio, "preguntar", preguntar)


# El pago a un contratista enviado dos veces registra uno solo.


def test_el_pago_de_la_estimacion_enviado_dos_veces_registra_uno_solo(
    client, contabilidad, c1, estimacion_1
):
    client.force_login(contabilidad)
    envio = _abierto(client, c1, estimacion_1.pk)
    assert envio["documento"] == [str(estimacion_1.pk)]

    primero = _enviado(client, c1, envio, estimacion_1.pk)
    segundo = _enviado(client, c1, envio, estimacion_1.pk)

    assert [p.monto for p in pagos.de(c1)] == [D("3000.00")]
    assert pagos.saldo_por_pagar(c1, estimacion_1) == D("4620.00")  # no 1,620.00
    assert _mensajes(primero) == [("Pago registrado.", "success")]
    assert segundo.redirect_chain == [(_url(c1), 302)]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]


def test_el_pago_del_anticipo_enviado_dos_veces_registra_uno_solo(client, contabilidad, c1):
    client.force_login(contabilidad)
    envio = _abierto(client, c1, "anticipo", monto="10000.00")

    _enviado(client, c1, envio, "anticipo")
    segundo = _enviado(client, c1, envio, "anticipo")

    assert _pagados(c1) == [("Anticipo", D("10000.00"))]
    assert pagos.saldo_por_pagar(c1) == D("24800.00")  # no 14,800.00
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]


def test_el_pago_que_liquida_la_estimacion_repetido_ve_el_mensaje_y_no_el_rechazo(
    client, contabilidad, c1, estimacion_1
):
    client.force_login(contabilidad)
    envio = _abierto(client, c1, estimacion_1.pk, monto="7620.00")
    _enviado(client, c1, envio, estimacion_1.pk)

    segundo = _enviado(client, c1, envio, estimacion_1.pk)

    assert _pagados(c1) == [("Estimación 1", D("7620.00"))]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert (
        "El pago rebasa el saldo por pagar de la Estimación 1 del C-1: $0.00." not in segundo.text
    )


def test_el_mismo_envio_con_el_documento_cambiado_a_mano_no_paga_el_otro(
    client, contabilidad, c1, estimacion_1
):
    client.force_login(contabilidad)
    envio = _abierto(client, c1, estimacion_1.pk)
    _enviado(client, c1, envio, estimacion_1.pk)

    segundo = _enviado(client, c1, envio | {"documento": ["anticipo"]}, estimacion_1.pk)

    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert pagos.saldo_por_pagar(c1) == D("34800.00")
    assert _pagados(c1) == [("Estimación 1", D("3000.00"))]
    # Control: «Pagar» del anticipo abre un formulario nuevo, y $10,000.00 se registra.
    del_anticipo = _abierto(client, c1, "anticipo", monto="10000.00")
    assert _mensajes(_enviado(client, c1, del_anticipo, "anticipo")) == [
        ("Pago registrado.", "success")
    ]
    assert pagos.saldo_por_pagar(c1) == D("24800.00")


def test_dos_formularios_pagan_la_estimacion_y_el_anticipo(client, contabilidad, c1, estimacion_1):
    client.force_login(contabilidad)
    a_la_estimacion = _abierto(client, c1, estimacion_1.pk)
    al_anticipo = _abierto(client, c1, "anticipo", monto="10000.00")

    _enviado(client, c1, a_la_estimacion, estimacion_1.pk)
    _enviado(client, c1, al_anticipo, "anticipo")

    assert _pagados(c1) == [("Estimación 1", D("3000.00")), ("Anticipo", D("10000.00"))]
    assert pagos.saldo_por_pagar(c1, estimacion_1) == D("4620.00")
    assert pagos.saldo_por_pagar(c1) == D("24800.00")


def test_el_rechazo_del_formulario_no_le_gana_al_mensaje(monkeypatch, client, contabilidad, c1):
    client.force_login(contabilidad)
    envio = _abierto(client, c1, "anticipo")
    _enviado(client, c1, envio, "anticipo")
    _el_primero_termina_tras_la_pregunta(monkeypatch)

    segundo = _enviado(client, c1, envio | {"referencia": [""]}, "anticipo")

    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "Este campo es obligatorio." not in segundo.text
    assert _pagados(c1) == [("Anticipo", D("3000.00"))]


# Después de un pago bueno, el formulario de la misma pantalla queda listo para otro.


def test_tras_pagar_la_estimacion_el_formulario_de_la_pantalla_paga_el_anticipo(
    client, contabilidad, c1, estimacion_1
):
    client.force_login(contabilidad)
    envio = _abierto(client, c1, estimacion_1.pk)
    primero = _enviado(client, c1, envio, estimacion_1.pk)
    assert primero.redirect_chain == [(_url(c1), 302)]
    siguiente = _lo_que_manda(primero)
    assert siguiente["documento"] == ["anticipo"]
    assert siguiente["token"] != envio["token"]

    otro = _enviado(client, c1, siguiente | {"monto": ["1000.00"], "referencia": ["SPEI 124"]})

    assert _mensajes(otro) == [("Pago registrado.", "success")]
    assert _pagados(c1) == [("Estimación 1", D("3000.00")), ("Anticipo", D("1000.00"))]
    assert pagos.saldo_por_pagar(c1) == D("33800.00")
    assert pagos.saldo_por_pagar(c1, estimacion_1) == D("4620.00")


# El permiso va antes que la pregunta por el token.


def test_quien_solo_ve_los_pagos_del_contrato_no_llega_al_mensaje(
    client, contabilidad, auditoria, c1
):
    client.force_login(contabilidad)
    envio = _abierto(client, c1, "anticipo")
    _enviado(client, c1, envio, "anticipo")
    client.force_login(auditoria)

    respuesta = client.post(_url(c1, "anticipo"), envio)

    assert respuesta.status_code == 403
    assert YA_SE_HABIA_ENVIADO not in client.get(_url(c1)).text
    # Control: contabilidad, con ese token, sí llega a los pagos del C-1 con el mensaje.
    client.force_login(contabilidad)
    assert _mensajes(_enviado(client, c1, envio, "anticipo")) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert _pagados(c1) == [("Anticipo", D("3000.00"))]


# Un pago rechazado se corrige y se manda otra vez desde la misma pantalla.


def test_el_pago_que_rebasa_la_estimacion_se_corrige_con_el_mismo_formulario(
    client, contabilidad, c1, estimacion_1
):
    client.force_login(contabilidad)
    envio = _abierto(client, c1, estimacion_1.pk, monto="7620.01")

    rechazo = _enviado(client, c1, envio, estimacion_1.pk)

    assert _errores_generales(rechazo) == [
        "El pago rebasa el saldo por pagar de la Estimación 1 del C-1: $7,620.00."
    ]
    corregido = _lo_que_manda(rechazo)
    assert corregido["token"] == envio["token"]
    registrado = _enviado(client, c1, corregido | {"monto": ["7620.00"]}, estimacion_1.pk)
    assert _mensajes(registrado) == [("Pago registrado.", "success")]
    assert _pagados(c1) == [("Estimación 1", D("7620.00"))]


def test_la_fecha_futura_y_la_referencia_vacia_se_corrigen_con_el_mismo_formulario(
    client, contabilidad, c1
):
    client.force_login(contabilidad)
    envio = _abierto(client, c1, "anticipo", fecha="2026-10-16")

    manana = _enviado(client, c1, envio, "anticipo")
    assert _errores_generales(manana) == ["La fecha del pago no puede ser futura."]
    sin_referencia = _enviado(
        client,
        c1,
        _lo_que_manda(manana) | {"fecha": ["2026-10-15"], "referencia": [""]},
        "anticipo",
    )
    assert texto(elemento(sin_referencia.content.decode(), "#id_referencia_error")) == (
        "Este campo es obligatorio."
    )
    assert _pagados(c1) == []

    corregido = _lo_que_manda(sin_referencia) | {"referencia": ["SPEI 123"]}
    assert corregido["token"] == envio["token"]
    registrado = _enviado(client, c1, corregido, "anticipo")
    assert _mensajes(registrado) == [("Pago registrado.", "success")]
    assert [(p.fecha, p.monto, p.referencia) for p in pagos.de(c1)] == [
        (HOY, D("3000.00"), "SPEI 123")
    ]


# Sin token, con uno ilegible o con el de otro formulario, «caducó» y no se registra nada.


@pytest.mark.parametrize("token", [None, "no-es-un-token"], ids=["sin-token", "ilegible"])
def test_sin_token_o_con_uno_ilegible_caduca_sin_registrar_nada(
    client, contabilidad, c1, estimacion_1, token
):
    client.force_login(contabilidad)
    abierto = _abierto(client, c1, estimacion_1.pk)
    envio = {campo: valores for campo, valores in abierto.items() if campo != "token"}
    if token is not None:
        envio["token"] = [token]

    respuesta = _enviado(client, c1, envio, estimacion_1.pk)

    assert respuesta.status_code == 200
    assert _errores_generales(respuesta) == [CADUCO]
    assert "(Campo oculto token)" not in respuesta.text
    assert pagos.saldo_por_pagar(c1, estimacion_1) == D("7620.00")
    # Control: abierto de nuevo, se registra.
    _enviado(client, c1, _abierto(client, c1, estimacion_1.pk), estimacion_1.pk)
    assert pagos.saldo_por_pagar(c1, estimacion_1) == D("4620.00")


def test_el_token_que_ya_pago_otro_contrato_caduca_y_no_lleva_a_el(client, contabilidad, c1, c2):
    client.force_login(contabilidad)
    del_c2 = _abierto(client, c2, "anticipo")
    _enviado(client, c2, del_c2, "anticipo")

    respuesta = _enviado(client, c1, _abierto(client, c1) | {"token": del_c2["token"]})

    assert respuesta.redirect_chain == []
    assert _errores_generales(respuesta) == [CADUCO]
    assert _pagados(c1) == []
    # Control: ese token, en el C-2, lleva a sus pagos con el mensaje.
    en_el_c2 = _enviado(client, c2, del_c2, "anticipo")
    assert en_el_c2.redirect_chain == [(_url(c2), 302)]
    assert _mensajes(en_el_c2) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert _pagados(c2) == [("Anticipo", D("3000.00"))]


def test_el_token_de_otro_contrato_caduca_antes_que_cualquier_otro_rechazo(
    client, contabilidad, c1, c2
):
    client.force_login(contabilidad)
    del_c2 = _abierto(client, c2, "anticipo")
    _enviado(client, c2, del_c2, "anticipo")

    respuesta = _enviado(
        client, c1, _abierto(client, c1, fecha="2026-10-16") | {"token": del_c2["token"]}
    )

    assert _errores_generales(respuesta) == [CADUCO]
    assert _pagados(c1) == []


def test_sin_token_el_contrato_que_no_tiene_que_pagar_dice_lo_de_hoy(client, contabilidad, c3):
    client.force_login(contabilidad)

    respuesta = _enviado(client, c3, {"documento": "anticipo", **PAGO})

    assert _mensajes(respuesta) == [("El C-3 no tiene qué pagar.", "error")]
    assert pagos.de(c3) == []


def _ya_enviado_a_los_pagos_de(elegido, quien) -> dict:
    """Un envío a los pagos de `elegido` cuyo token el registro ya tiene apartado para ese
    formulario, como lo deja el primer envío."""
    envio = {"documento": "anticipo", **PAGO, "token": str(uuid.uuid4())}
    with transaction.atomic():
        doble_envio.apartar(envio["token"], pagos.formulario(elegido), quien)
    return envio


def test_el_contrato_que_no_tiene_que_pagar_lleva_el_segundo_envio_al_aviso(
    client, contabilidad, c3
):
    """Vale también cuando la pantalla ya no ofrece formulario: el segundo envío ve el aviso, no
    que el contrato no tiene qué pagar."""
    client.force_login(contabilidad)
    envio = _ya_enviado_a_los_pagos_de(c3, contabilidad)

    segundo = _enviado(client, c3, envio)

    assert segundo.redirect_chain == [(_url(c3), 302)]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "El C-3 no tiene qué pagar." not in segundo.text
    # Control: un envío sin token a ese C-3 recibe el rechazo de hoy.
    sin_token = {campo: valor for campo, valor in envio.items() if campo != "token"}
    assert _mensajes(_enviado(client, c3, sin_token)) == [("El C-3 no tiene qué pagar.", "error")]
    assert pagos.de(c3) == []


def test_el_contrato_que_no_tiene_que_pagar_no_le_gana_al_aviso(
    monkeypatch, client, contabilidad, c3
):
    client.force_login(contabilidad)
    envio = _ya_enviado_a_los_pagos_de(c3, contabilidad)
    _el_primero_termina_tras_la_pregunta(monkeypatch)

    segundo = _enviado(client, c3, envio)

    assert segundo.redirect_chain == [(_url(c3), 302)]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "El C-3 no tiene qué pagar." not in segundo.text
    assert pagos.de(c3) == []


# La operación se sigue llamando sin token.


def test_registrar_sin_token_registra_cada_vez_y_no_anota_nada(contabilidad, c1, estimacion_1):
    for _ in range(2):
        pagos.registrar(
            contabilidad,
            c1,
            estimacion=estimacion_1,
            fecha=HOY,
            monto=D("3000.00"),
            referencia="SPEI 123",
        )

    assert _pagados(c1) == [("Estimación 1", D("3000.00")), ("Estimación 1", D("3000.00"))]
    assert not FormularioEnviado.objects.exists()


def test_registrar_aparta_el_token_despues_del_candado_del_contrato(contabilidad, c1, estimacion_1):
    """Quien aparta el token ya tiene tomado su documento (ADR 0010): al revés, dos formularios
    con el mismo token mandado a mano podrían esperarse uno al otro."""
    with anotar_consultas() as consultas:
        pagos.registrar(
            contabilidad,
            c1,
            estimacion=estimacion_1,
            fecha=HOY,
            monto=D("3000.00"),
            referencia="SPEI 123",
            token=uuid.uuid4(),
        )

    antes, despues = alrededor_del_candado(consultas, de=ContratoConContratista)
    assert altas_de(antes, FormularioEnviado) == 0
    assert altas_de(despues, FormularioEnviado) == 1

"""«Registrar pago» envía (spec #172, ticket #177): registra la transferencia con los documentos
marcados (`compras.pagos.registrar_transferencia`) y regresa a lo por pagar con un mensaje que dice
la referencia, el monto y cuántos renglones aplicó. Un rechazo se pinta junto al renglón de su
documento, o entre los errores generales si el documento ya no está en la lista, sin el saldo a
quien no ve costos. El formulario lleva el token del registro común (ADR 0032): su segundo envío
no registra otro pago y lleva a donde llevó el primero, con un mensaje informativo; sin token, o
con el de otro formulario, «caducó». Lo de dos envíos a la vez está en
`test_registrar_pago_una_vez_a_la_vez.py`.

Los datos comunes y lo que dan están en `tests.pagos_por_factura`. El reloj se queda el 12 Dic
2026 a mediodía.
"""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import facturas, pagos, proveedores
from compras.models import RenglonDeTransferencia, Transferencia
from cuentas import doble_envio
from pagos import registrar_pago
from tests.elementos import elemento, elementos, mensajes_con_su_nivel, texto
from tests.enviados import FECHAS_FUERA, MUY_LARGO, NO_SON_CIFRAS
from tests.envio import PROTEGIDO, como_datos, envio_al_abrir, lo_que_manda
from tests.pagos_por_factura import DatosComunes

pytestmark = pytest.mark.django_db

YA_SE_HABIA_ENVIADO = (
    "Ese formulario ya se había enviado: no se registró otro pago. Para registrar otro, abre el "
    "formulario de nuevo."
)
CADUCO = "El formulario caducó: vuelve a abrirlo."
YA_NO_ESTA = "Un documento que marcaste ya no está en la app: vuelve a abrirla."


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    time_machine.move_to(datetime.datetime(2026, 12, 12, 18, tzinfo=datetime.UTC), tick=False)
    return DatosComunes(archivos_en_memoria)


def _url(c, empresa=None, proveedor=None) -> str:
    return reverse(
        "pagos:registrar_pago", args=[(empresa or c.encinal).pk, (proveedor or c.bajio).pk]
    )


def _abierto(client, quien, c, *folios, empresa=None, proveedor=None, **datos):
    """Lo que manda el formulario de «Registrar pago» (de Encinal a Materiales del Bajío, si no
    se dice otra cosa) abierto por `quien` con los documentos de `folios` marcados en la
    dirección, token incluido, con la referencia «SPEI-881» y lo que cambien `datos` (`monto`, o
    `monto-<folio>` para el de un documento)."""
    client.force_login(quien)
    url = registrar_pago.direccion(
        empresa or c.encinal, proveedor or c.bajio, *(c[folio] for folio in folios)
    )
    envio = envio_al_abrir(client, url)
    for campo, valor in ({"referencia": "SPEI-881"} | datos).items():
        if campo.startswith("monto-"):
            campo = f"monto-{registrar_pago.clave(c[campo.removeprefix('monto-')])}"
        envio[campo] = [valor]
    return envio


def _enviado(client, c, envio, **destino):
    """Manda `envio` a «Registrar pago» y sigue a donde lleve."""
    return client.post(_url(c, **destino), envio, follow=True)


def _mensajes(respuesta) -> list[tuple[str, str]]:
    return mensajes_con_su_nivel(respuesta.content.decode())


def _errores_generales(respuesta) -> list[str]:
    """Los errores generales del formulario de «Registrar pago», como se leen."""
    hallados = elementos(respuesta.content.decode(), "[data-rechazo-del-pago]")
    return _de_la_lista(hallados[0]) if hallados else []


def _error_del_renglon(respuesta, documento) -> str:
    """Lo que dice el renglón de `documento` en su lista de errores; vacío si no dice nada."""
    renglon = elemento(
        respuesta.content.decode(), f"[data-documento={registrar_pago.clave(documento)}]"
    )
    return " ".join(_de_la_lista(renglon))


def _de_la_lista(html: str) -> list[str]:
    """Cada error de las listas de errores (`errorlist`) de `html`, como se lee."""
    listas = re.findall(r'<ul class="errorlist[^"]*"[^>]*>(.*?)</ul>', html, re.S)
    return [texto(error) for lista in listas for error in re.findall(r"<li>(.*?)</li>", lista)]


def _transferencias() -> list[tuple[str, D, list[D]]]:
    """Cada transferencia registrada: su referencia, su monto y los montos de sus renglones."""
    return [
        (t.referencia, t.monto, [r.monto for r in t.renglones.order_by("pk")])
        for t in Transferencia.objects.order_by("pk")
    ]


# Al registrar, regresa a lo por pagar con su mensaje.


def test_la_de_13000_regresa_a_lo_por_pagar_con_spei_881_13000_y_3_renglones(client, c):
    envio = _abierto(client, c.rosa, c, "F-101", "F-102", "F-201", monto="13000.00")

    respuesta = _enviado(client, c, envio)

    assert respuesta.redirect_chain == [(reverse("pagos:lo_por_pagar"), 302)]
    assert _mensajes(respuesta) == [
        ("Pago «SPEI-881» de $13,000.00 registrado, con 3 renglones.", "success")
    ]
    assert _transferencias() == [
        ("SPEI-881", D("13000.00"), [D("6000.00"), D("4000.00"), D("3000.00")])
    ]
    assert pagos.pagado(c["PE-10"]) == D("10000.00")
    assert pagos.pagado(c["PE-11"]) == D("3000.00")


def test_la_de_un_renglon_lo_dice_en_singular(client, c):
    envio = _abierto(client, c.rosa, c, "PE-12", monto="2500.00", referencia="TR-7")

    respuesta = _enviado(client, c, envio)

    assert _mensajes(respuesta) == [
        ("Pago «TR-7» de $2,500.00 registrado, con 1 renglón.", "success")
    ]


def test_a_beto_que_no_abre_lo_por_pagar_lo_regresa_a_registrar_pago(client, c):
    envio = _abierto(client, c.beto, c, "F-101", monto="6000.00", **{"monto-F-101": "6000.00"})

    respuesta = _enviado(client, c, envio)

    assert respuesta.redirect_chain == [(_url(c), 302)]
    assert _mensajes(respuesta) == [
        ("Pago «SPEI-881» de $6,000.00 registrado, con 1 renglón.", "success")
    ]
    assert _transferencias() == [("SPEI-881", D("6000.00"), [D("6000.00")])]


def test_un_documento_sin_marcar_no_se_paga_aunque_traiga_monto(client, c):
    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00", **{"monto-F-101": "6000.00"})

    respuesta = _enviado(client, c, envio)

    assert _mensajes(respuesta)[0][1] == "success"
    assert [r.factura.folio_mostrado for r in RenglonDeTransferencia.objects.all()] == ["F-102"]


def test_la_transferencia_guarda_la_fecha_capturada_y_no_la_de_hoy(client, c):
    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00", fecha="2026-12-10")

    _enviado(client, c, envio)

    (hecha,) = Transferencia.objects.all()
    assert hecha.fecha == datetime.date(2026, 12, 10)  # hoy es 12


# El rechazo se pinta junto al renglón de su documento y se corrige con el mismo formulario.


def test_el_rechazo_de_un_renglon_va_junto_a_el_y_se_corrige_con_el_mismo_token(client, c):
    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.01", **{"monto-F-102": "4000.01"})

    rechazo = _enviado(client, c, envio)

    assert rechazo.status_code == 200
    assert _error_del_renglon(rechazo, c["F-102"]) == (
        "El pago rebasa el saldo por pagar de la factura F-102: $4,000.00."
    )
    assert _error_del_renglon(rechazo, c["F-101"]) == ""  # control: el de al lado no dice nada
    assert not Transferencia.objects.exists()
    corregido = como_datos(lo_que_manda(rechazo.content.decode(), PROTEGIDO))
    assert corregido["token"] == envio["token"]
    registrado = _enviado(
        client, c, corregido | {"monto": ["4000.00"], f"monto-factura-{c['F-102'].pk}": ["4000.00"]}
    )
    assert _mensajes(registrado)[0][1] == "success"
    assert _transferencias() == [("SPEI-881", D("4000.00"), [D("4000.00")])]


def test_el_rechazo_de_lo_por_facturar_de_pe12_va_junto_a_el(client, c):
    envio = _abierto(client, c.rosa, c, "PE-12", monto="2500.01", **{"monto-PE-12": "2500.01"})

    rechazo = _enviado(client, c, envio)

    assert _error_del_renglon(rechazo, c["PE-12"]) == (
        "El pago rebasa lo que le queda por facturar al pedido PE-12: $2,500.00."
    )
    assert _error_del_renglon(rechazo, c["PE-11"]) == ""  # control: el de al lado no dice nada
    assert _errores_generales(rechazo) == []
    assert not Transferencia.objects.exists()


def test_lo_que_falta_por_aplicar_va_entre_los_errores_generales(client, c):
    """La suma que vuelve pintada es la de lo marcado: F-102, con monto y sin marcar, no cuenta."""
    envio = _abierto(
        client, c.rosa, c, "F-101", "F-201", monto="10000.00", **{"monto-F-102": "4000.00"}
    )

    respuesta = _enviado(client, c, envio)

    assert _errores_generales(respuesta) == [
        "Faltan $1,000.00 por aplicar: los renglones deben sumar el monto de la transferencia."
    ]
    assert texto(elemento(respuesta.content.decode(), "[data-suma]")) == "$9,000.00"
    assert not Transferencia.objects.exists()


def test_f102_que_tomas_desligo_entre_abrir_y_enviar_se_rechaza_diciendolo(client, c):
    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00")
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])

    respuesta = _enviado(client, c, envio)

    assert _errores_generales(respuesta) == [
        "La factura F-102 no está ligada a un pedido: solo se pagan las ligadas."
    ]
    assert not Transferencia.objects.exists()


@pytest.mark.parametrize("clave", ["factura-999999", "por-facturar-999999"])
def test_un_documento_que_no_existe_se_rechaza_sin_error_500(client, c, clave):
    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00")
    envio["documento"] = [*envio["documento"], clave]

    respuesta = _enviado(client, c, envio)

    assert respuesta.status_code == 200
    assert _errores_generales(respuesta) == [YA_NO_ESTA]
    assert not Transferencia.objects.exists()


def test_f401_que_salio_de_la_app_entre_abrir_y_enviar_se_rechaza_diciendolo(client, c):
    """Tomás la desliga y al proveedor se le quita la validación: su factura sale de la app."""
    envio = _abierto(client, c.rosa, c, "F-401", proveedor=c.aceros, monto="700.00")
    facturas.desligar(c.tomas, c["F-401"], c["PE-13"])
    assert proveedores.quitar_la_validacion(c.admin, c.aceros) == 1

    respuesta = _enviado(client, c, envio, proveedor=c.aceros)

    assert respuesta.status_code == 200
    assert _errores_generales(respuesta) == [YA_NO_ESTA]
    assert not Transferencia.objects.exists()


# Un monto que no se lee, o que no cabe, no se registra ni da error 500: lo rechaza el campo de su
# renglón o, si el documento ya no está en la lista, el registro.

RAROS = [*NO_SON_CIFRAS, "1e30", "1e999999", "1e-30", MUY_LARGO]
SUS_NOMBRES = [*NO_SON_CIFRAS, "1e30", "1e999999", "1e-30", "4301-cifras"]


@pytest.mark.parametrize("monto", RAROS, ids=SUS_NOMBRES)
def test_un_monto_que_no_cabe_se_rechaza_junto_a_su_documento(client, c, monto):
    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00", **{"monto-F-102": monto})

    respuesta = _enviado(client, c, envio)

    assert respuesta.status_code == 200
    assert _error_del_renglon(respuesta, c["F-102"])
    assert _error_del_renglon(respuesta, c["F-101"]) == ""  # control: el de al lado no dice nada
    assert not Transferencia.objects.exists()


@pytest.mark.parametrize("monto", RAROS, ids=SUS_NOMBRES)
def test_un_monto_que_no_cabe_de_un_documento_que_salio_de_la_lista_se_rechaza(client, c, monto):
    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00", **{"monto-F-102": monto})
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])

    respuesta = _enviado(client, c, envio)

    assert respuesta.status_code == 200
    assert _errores_generales(respuesta) == ["Escribe el monto de la factura F-102."]
    assert not Transferencia.objects.exists()


def test_un_monto_con_medio_centavo_de_uno_que_salio_de_la_lista_no_se_redondea(client, c):
    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00", **{"monto-F-102": "3999.995"})
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])

    respuesta = _enviado(client, c, envio)

    assert _errores_generales(respuesta) == ["El monto de la factura F-102 va en pesos y centavos."]


# El rechazo no le dice saldos a quien no ve costos.


def test_a_beto_el_rechazo_de_6000_01_a_f101_la_nombra_junto_a_ella_sin_su_saldo(client, c):
    envio = _abierto(client, c.beto, c, "F-101", monto="6000.01", **{"monto-F-101": "6000.01"})

    respuesta = _enviado(client, c, envio)

    assert _error_del_renglon(respuesta, c["F-101"]) == (
        "El pago rebasa el saldo por pagar de la factura F-101."
    )
    assert "$6,000.00" not in respuesta.content.decode()
    # Control: a Lupe, que ve costos en Torre Arce, el mismo rechazo sí le dice el saldo.
    de_lupe = _enviado(
        client,
        c,
        _abierto(client, c.lupe, c, "F-101", monto="6000.01", **{"monto-F-101": "6000.01"}),
    )
    assert _error_del_renglon(de_lupe, c["F-101"]) == (
        "El pago rebasa el saldo por pagar de la factura F-101: $6,000.00."
    )
    assert not Transferencia.objects.exists()


# Ni la obra de un documento a quien no la ve.


def test_a_lupe_el_rechazo_de_f201_no_le_nombra_su_obra_que_no_ve(client, c):
    """F-201 es de Bosque Sur, donde Lupe no tiene rol: su lista no la trae, y el formulario la
    manda con otra dirección o a mano."""
    envio = _abierto(client, c.lupe, c, "F-101", monto="9000.00", **{"monto-F-101": "6000.00"})
    clave = registrar_pago.clave(c["F-201"])
    de_las_dos = envio | {
        "documento": [*envio["documento"], clave],
        f"monto-{clave}": ["3000.00"],
    }

    respuesta = _enviado(client, c, de_las_dos)

    assert _errores_generales(respuesta) == [
        "No puedes registrar pagos en la obra de la factura F-201."
    ]
    assert "Bosque Sur" not in respuesta.content.decode()
    # Control: el rechazo de lo que sí ve, de Torre Arce, le llega con su razón junto a F-101.
    de_mas = envio | {f"monto-{registrar_pago.clave(c['F-101'])}": ["6000.01"]}
    pagina = _enviado(client, c, de_mas | {"monto": ["6000.01"]})
    assert _error_del_renglon(pagina, c["F-101"]) == (
        "El pago rebasa el saldo por pagar de la factura F-101: $6,000.00."
    )
    f101 = f"[data-documento={registrar_pago.clave(c['F-101'])}]"
    renglon = elemento(pagina.content.decode(), f101)
    assert texto(elemento(renglon, "[data-obra]")) == "Torre Arce"
    assert not Transferencia.objects.exists()


def test_a_lupe_el_rechazo_de_una_por_ligar_de_otros_no_le_dice_nada_de_ella(client, c):
    """F-401 (de Aceros del Norte) y F-301 (a Inmobiliaria Roble) por ligar: ninguna es de Encinal a
    Materiales del Bajío, y a Lupe, que no liga facturas, no le toca verlas."""
    facturas.desligar(c.tomas, c["F-401"], c["PE-13"])
    facturas.desligar(c.tomas, c["F-301"], c["IR-5"])
    envio = _abierto(client, c.lupe, c, "F-101", monto="6000.00")

    for folio, monto in (("F-401", "700.00"), ("F-401", ""), ("F-301", "1000.00"), ("F-301", "")):
        clave = registrar_pago.clave(c[folio])
        pagina = _enviado(client, c, envio | {"documento": [clave], f"monto-{clave}": [monto]})

        assert _errores_generales(pagina) == [
            "Un documento que marcaste no se paga aquí: vuelve a abrir la pantalla."
        ]
        html = pagina.content.decode()
        for suyo in (folio, c.aceros.rfc, "Aceros del Norte", "Inmobiliaria Roble"):
            assert suyo not in html
    # Control: la suya que Tomás desligó mientras tanto sí se la nombra.
    facturas.desligar(c.tomas, c["F-101"], c["PE-10"])
    assert _errores_generales(_enviado(client, c, envio)) == [
        "La factura F-101 no está ligada a un pedido: solo se pagan las ligadas."
    ]
    assert not Transferencia.objects.exists()


# La fecha va de 2000 a 2100, como la de todo formulario (`cuentas.campos.CampoDeFecha`).


@pytest.mark.parametrize("fecha", FECHAS_FUERA)
def test_una_fecha_fuera_de_2000_a_2100_se_rechaza_junto_a_la_fecha_y_no_queda_nada(
    client, c, fecha
):
    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00", fecha=fecha)

    respuesta = _enviado(client, c, envio)

    assert respuesta.status_code == 200
    transferencia = elemento(respuesta.content.decode(), "[data-transferencia]")
    assert _de_la_lista(transferencia) == ["La fecha va de 2000 a 2100: revisa el año."]
    assert not Transferencia.objects.exists()
    # Control: el mismo envío, con la fecha de hoy, se registra.
    registrado = _enviado(client, c, envio | {"fecha": ["2026-12-12"]})
    assert _mensajes(registrado)[0][1] == "success"
    assert _transferencias() == [("SPEI-881", D("4000.00"), [D("4000.00")])]


# El segundo envío del mismo formulario no registra otra vez.


def test_el_mismo_envio_dos_veces_deja_una_transferencia_y_el_mensaje(client, c):
    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00")
    _enviado(client, c, envio)

    segundo = _enviado(client, c, envio)

    assert _transferencias() == [("SPEI-881", D("4000.00"), [D("4000.00")])]
    assert segundo.redirect_chain == [(reverse("pagos:lo_por_pagar"), 302)]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "rebasa el saldo por pagar" not in segundo.content.decode()


def test_atras_con_otro_monto_tampoco_registra(client, c):
    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00")
    _enviado(client, c, envio)

    segundo = _enviado(client, c, envio | {"monto": ["1.00"], "referencia": [""]})

    assert _transferencias() == [("SPEI-881", D("4000.00"), [D("4000.00")])]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]


def _el_primero_termina_tras_la_pregunta(monkeypatch) -> None:
    """La ventana de dos envíos a la vez del mismo formulario: el primero termina justo después
    de que la pantalla, con el segundo, preguntó por su token. Su primera pregunta contesta como
    si el primero no hubiera terminado (nada); las que siguen, lo que hay."""
    original, preguntas = doble_envio.preguntar, []

    def preguntar(token, *formularios):
        preguntas.append(token)
        return None if len(preguntas) == 1 else original(token, *formularios)

    monkeypatch.setattr(doble_envio, "preguntar", preguntar)


def test_el_rechazo_del_formulario_no_le_gana_al_mensaje(monkeypatch, client, c):
    """Antes de pintar un rechazo, la pantalla vuelve a preguntar por el token."""
    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00")
    _enviado(client, c, envio)
    _el_primero_termina_tras_la_pregunta(monkeypatch)

    segundo = _enviado(client, c, envio | {"referencia": [""]})

    assert segundo.redirect_chain == [(reverse("pagos:lo_por_pagar"), 302)]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "Este campo es obligatorio." not in segundo.text
    assert _transferencias() == [("SPEI-881", D("4000.00"), [D("4000.00")])]
    # Control: sin un primer envío, ese rechazo sí se pinta.
    otro = _abierto(client, c.rosa, c, "F-101", monto="6000.00", referencia="")
    assert "Este campo es obligatorio." in _de_la_lista(
        elemento(_enviado(client, c, otro).text, "[data-transferencia]")
    )


def test_abierto_de_nuevo_registra_otro(client, c):
    _enviado(
        client,
        c,
        _abierto(client, c.rosa, c, "F-102", monto="1000.00", **{"monto-F-102": "1000.00"}),
    )

    otro = _enviado(
        client,
        c,
        _abierto(client, c.rosa, c, "F-102", monto="1000.00", **{"monto-F-102": "1000.00"}),
    )

    assert _mensajes(otro)[0][1] == "success"
    assert Transferencia.objects.count() == 2


@pytest.mark.parametrize("token", [None, "no-es-un-token"], ids=["sin-token", "ilegible"])
def test_sin_token_caduca_y_no_queda_nada(client, c, token):
    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00")
    del envio["token"]
    if token is not None:
        envio["token"] = [token]

    respuesta = _enviado(client, c, envio)

    assert respuesta.status_code == 200
    assert _errores_generales(respuesta) == [CADUCO]
    assert not Transferencia.objects.exists()


def test_el_token_de_la_de_otro_proveedor_caduca_y_no_queda_nada(client, c):
    de_aceros = _abierto(client, c.rosa, c, "F-401", proveedor=c.aceros, monto="700.00")
    _enviado(client, c, de_aceros, proveedor=c.aceros)
    assert _transferencias() == [("SPEI-881", D("700.00"), [D("700.00")])]  # control: entró

    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00") | {"token": de_aceros["token"]}
    respuesta = _enviado(client, c, envio)

    assert _errores_generales(respuesta) == [CADUCO]
    assert _transferencias() == [("SPEI-881", D("700.00"), [D("700.00")])]


def test_el_token_de_otro_formulario_caduca_antes_que_cualquier_otro_rechazo(client, c):
    de_aceros = _abierto(client, c.rosa, c, "F-401", proveedor=c.aceros, monto="700.00")
    _enviado(client, c, de_aceros, proveedor=c.aceros)

    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00", referencia="")
    respuesta = _enviado(client, c, envio | {"token": de_aceros["token"]})

    assert _errores_generales(respuesta) == [CADUCO]
    assert _transferencias() == [("SPEI-881", D("700.00"), [D("700.00")])]


# El permiso va antes que la pregunta por el token.


def test_tomas_que_no_registra_pagos_recibe_403(client, c):
    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00")
    client.force_login(c.tomas)

    assert client.post(_url(c), envio).status_code == 403
    assert not Transferencia.objects.exists()


def test_tomas_con_un_formulario_ya_enviado_recibe_403_y_no_el_mensaje(client, c):
    envio = _abierto(client, c.rosa, c, "F-102", monto="4000.00")
    _enviado(client, c, envio)
    client.force_login(c.tomas)

    assert client.post(_url(c), envio).status_code == 403
    # Control: Rosa, con ese mismo envío, sí llega al mensaje.
    client.force_login(c.rosa)
    assert _mensajes(_enviado(client, c, envio)) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert _transferencias() == [("SPEI-881", D("4000.00"), [D("4000.00")])]

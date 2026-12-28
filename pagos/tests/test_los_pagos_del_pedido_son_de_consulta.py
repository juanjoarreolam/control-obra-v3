"""La página de pagos de un pedido queda de consulta (spec #172, ticket #178): lista lo pagado del
pedido, sus pagos sin factura y los renglones que nombran a sus facturas, cada uno con su factura,
su fecha, su referencia y su monto; de una transferencia de varios pedidos, solo lo suyo. Los
pagos de antes dicen el folio que se les escribió, sin ligar. Ya no registra: en lugar de su
formulario, a quien registra pagos en su obra le da el enlace a «Registrar pago» de su empresa y
su proveedor con los documentos del pedido que se pueden pagar ya marcados.

Vive en las pruebas de `pagos` porque sigue el enlace hasta «Registrar pago» (`pagos`), que
`compras` no conoce. Los datos son los comunes de la spec (`tests.pagos_por_factura`).
"""

import datetime
import re
from html import unescape

import pytest
from django.urls import reverse

from compras import facturas, pagos
from compras.models import RenglonDeTransferencia, Transferencia
from cuentas.tests.montos import muestra_monto
from pagos import registrar_pago
from tests.elementos import elemento, elementos, texto
from tests.pagos_por_factura import DatosComunes, marcados_en_registrar_pago, transferencia

pytestmark = pytest.mark.django_db

DIC_6, DIC_8, DIC_10 = (datetime.date(2026, 12, dia) for dia in (6, 8, 10))


@pytest.fixture
def c(archivos_en_memoria):
    return DatosComunes(archivos_en_memoria)


@pytest.fixture
def con_spei_881(c):
    """La transferencia «SPEI-881» de $13,000.00: F-101 $6,000.00 y F-102 $4,000.00, de PE-10, y
    F-201 $3,000.00, de PE-11."""
    transferencia(
        c.rosa,
        (c["F-101"], "6000.00"),
        (c["F-102"], "4000.00"),
        (c["F-201"], "3000.00"),
        fecha=DIC_10,
        referencia="SPEI-881",
    )
    return c


def _url(pedido) -> str:
    return reverse("compras:pagos_del_pedido", args=[pedido.pk])


def _abrir(client, quien, pedido) -> str:
    client.force_login(quien)
    respuesta = client.get(_url(pedido))
    assert respuesta.status_code == 200
    return respuesta.text


def _pagos(html: str) -> list[tuple[str, str, str, str]]:
    """Cada pago de la lista: su fecha, su referencia, su factura y su monto."""
    return [
        (
            texto(elemento(fila, "[data-fecha]")),
            texto(elemento(fila, "[data-etiqueta=Referencia]")),
            texto(elemento(fila, "[data-etiqueta=Factura]")),
            texto(elemento(fila, "[data-etiqueta=Monto]")),
        )
        for fila in elementos(html, "[data-pago]")
    ]


def _enlace(html: str) -> str | None:
    """A dónde lleva el enlace a «Registrar pago»; None si no lo hay."""
    hallados = elementos(html, "[data-registrar-pago]")
    if not hallados:
        return None
    return unescape(re.search(r'href="([^"]*)"', hallados[0])[1])


def _avisados(html: str) -> list[str]:
    """Los pagos del aviso de los que nombran una factura que se le desligó, como se leen."""
    return [texto(li) for li in elementos(html, "[data-pago-sin-pedido]")]


# ───── Avisa de lo pagado de una factura que se le desligó ─────


def test_el_pago_de_la_factura_que_se_le_desligo_se_avisa_hasta_que_se_liga(client, con_spei_881):
    c = con_spei_881
    f101, pe10, pe11 = c["F-101"], c["PE-10"], c["PE-11"]
    assert _avisados(_abrir(client, c.rosa, pe10)) == []

    facturas.desligar(c.tomas, f101, pe10)

    html = _abrir(client, c.rosa, pe10)
    assert [p[2] for p in _pagos(html)] == ["F-102"]
    assert "No cuentan en ninguna obra mientras su factura no esté ligada a un pedido" in texto(
        elemento(html, "[data-pagos-sin-pedido]")
    )
    # De SPEI-881, solo lo de F-101; y la de otro pedido no lo dice.
    assert _avisados(html) == ["SPEI-881 por $6,000.00 paga F-101, que está por ligar."]
    assert _avisados(_abrir(client, c.rosa, pe11)) == []
    # Ligada a otro pedido, cuenta ahí y ya no hay qué avisar.
    f101.refresh_from_db()
    facturas.ligar(c.tomas, f101, pe11)
    assert _avisados(_abrir(client, c.rosa, pe10)) == []
    assert "F-101" in [p[2] for p in _pagos(_abrir(client, c.rosa, pe11))]


def test_a_beto_que_no_ve_costos_se_le_avisa_sin_el_monto(client, con_spei_881):
    c = con_spei_881
    facturas.desligar(c.tomas, c["F-101"], c["PE-10"])

    de_beto = _abrir(client, c.beto, c["PE-10"])

    assert _avisados(de_beto) == ["SPEI-881 paga F-101, que está por ligar."]
    assert not muestra_monto(de_beto, "6000.00")
    de_rosa = elemento(_abrir(client, c.rosa, c["PE-10"]), "[data-pagos-sin-pedido]")
    assert muestra_monto(de_rosa, "6000.00")  # control


# ───── Lista lo pagado del pedido, con la factura de cada pago ─────


def test_la_de_pe10_muestra_los_dos_renglones_de_spei_881_y_no_el_de_f201(client, con_spei_881):
    c = con_spei_881

    html = _abrir(client, c.rosa, c["PE-10"])

    assert _pagos(html) == [
        ("10 Dic 2026", "SPEI-881", "F-101", "$6,000.00"),
        ("10 Dic 2026", "SPEI-881", "F-102", "$4,000.00"),
    ]
    assert "F-201" not in html


def test_la_de_pe11_muestra_solo_f201_con_sus_3000(client, con_spei_881):
    c = con_spei_881

    html = _abrir(client, c.rosa, c["PE-11"])

    assert _pagos(html) == [("10 Dic 2026", "SPEI-881", "F-201", "$3,000.00")]
    assert not muestra_monto(elemento(html, "[data-pagos-registrados]"), "13000.00")


def test_un_pago_de_antes_dice_el_folio_que_se_le_escribio_y_que_no_esta_ligado(client, c):
    transferencia(
        c.rosa, (c["PE-10"], "5000.00"), fecha=DIC_6, referencia="TR-1", folio_de_factura="F-101"
    )
    transferencia(c.rosa, (c["PE-10"], "700.00"), fecha=DIC_8, referencia="TR-2")
    transferencia(c.rosa, (c["F-102"], "1000.00"), fecha=DIC_10, referencia="SPEI-900")

    html = _abrir(client, c.rosa, c["PE-10"])

    pagos = {
        texto(elemento(p, "[data-etiqueta=Referencia]")): elemento(p, "[data-etiqueta=Factura]")
        for p in elementos(html, "[data-pago]")
    }
    con_folio, sin_nada, de_f102 = pagos["TR-1"], pagos["TR-2"], pagos["SPEI-900"]
    assert texto(elemento(con_folio, "[data-folio-capturado]")) == "F-101"
    assert texto(con_folio) == "F-101 folio escrito a mano, sin ligar"
    assert "data-factura" not in con_folio
    # Control: el que no tiene ni factura ni folio es el único que dice «Sin factura», y el que
    # nombra a F-102 sale con su factura.
    assert texto(elemento(sin_nada, "[data-sin-factura]")) == "Sin factura"
    assert "data-folio-capturado" not in sin_nada
    assert texto(elemento(de_f102, "[data-factura]")) == "F-102"
    assert "data-sin-factura" not in de_f102


# ───── Ya no registra ─────


def test_no_tiene_formulario_y_enviarle_un_pago_no_registra_nada(client, c):
    pe10 = c["PE-10"]
    html = _abrir(client, c.rosa, pe10)

    assert 'name="monto"' not in html and 'name="referencia"' not in html
    assert 'name="token"' not in html
    respuesta = client.post(
        _url(pe10), {"fecha": "2026-12-10", "monto": "4000.00", "referencia": "SPEI-881"}
    )

    assert respuesta.status_code == 405
    assert not Transferencia.objects.exists()
    assert not RenglonDeTransferencia.objects.exists()
    assert pagos.pagado(pe10) == 0
    # Control: la misma página sí le da a Rosa el enlace para registrar.
    assert _enlace(html) is not None


def test_rosa_llega_desde_pe10_a_registrar_pago_con_f101_f102_y_su_por_facturar_marcados(client, c):
    pe10 = c["PE-10"]

    enlace = _enlace(_abrir(client, c.rosa, pe10))

    assert enlace.startswith(reverse("pagos:registrar_pago", args=[c.encinal.pk, c.bajio.pk]))
    llegada = client.get(enlace)
    assert llegada.status_code == 200
    assert marcados_en_registrar_pago(llegada.text) == {
        registrar_pago.clave(c["F-101"]): "6000.00",
        registrar_pago.clave(c["F-102"]): "4000.00",
        registrar_pago.clave(pe10): "9940.00",
    }


def test_lo_que_ya_se_pago_no_llega_marcado(client, c):
    """Con F-101 pagada completa, el enlace marca solo F-102 y lo por facturar de PE-10."""
    pe10 = c["PE-10"]
    transferencia(c.rosa, (c["F-101"], "6000.00"), fecha=DIC_10, referencia="SPEI-881")

    llegada = client.get(_enlace(_abrir(client, c.rosa, pe10)))

    assert marcados_en_registrar_pago(llegada.text) == {
        registrar_pago.clave(c["F-102"]): "4000.00",
        registrar_pago.clave(pe10): "9940.00",
    }


def test_beto_que_registra_sin_ver_costos_llega_con_los_mismos_marcados_y_sin_montos(client, c):
    pe10 = c["PE-10"]
    html = _abrir(client, c.beto, pe10)

    llegada = client.get(_enlace(html))

    assert marcados_en_registrar_pago(llegada.text) == {
        registrar_pago.clave(c["F-101"]): "",
        registrar_pago.clave(c["F-102"]): "",
        registrar_pago.clave(pe10): "",
    }
    # Ni en la página de PE-10 (su total y lo que se le debe) ni a donde llega (los saldos).
    en_la_de_pe10, en_registrar_pago = ("20000.00", "19940.00"), ("6000.00", "4000.00", "9940.00")
    assert not any(muestra_monto(html, monto) for monto in en_la_de_pe10)
    assert not any(muestra_monto(llegada, monto) for monto in en_registrar_pago)
    # Control: a Rosa, las dos sí se los dicen.
    de_rosa = _abrir(client, c.rosa, pe10)
    assert all(muestra_monto(de_rosa, monto) for monto in en_la_de_pe10)
    assert all(muestra_monto(client.get(_enlace(html)), monto) for monto in en_registrar_pago)


def test_direccion_que_ve_los_pagos_de_pe10_sin_registrarlos_no_ve_el_enlace(client, c):
    pe10 = c["PE-10"]

    html = _abrir(client, c.g_torre.direccion, pe10)

    assert "data-registrar-pago" not in html
    assert reverse("pagos:registrar_pago", args=[c.encinal.pk, c.bajio.pk]) not in html
    # Control: Rosa sí lo ve en la misma página.
    assert _enlace(_abrir(client, c.rosa, pe10)) is not None

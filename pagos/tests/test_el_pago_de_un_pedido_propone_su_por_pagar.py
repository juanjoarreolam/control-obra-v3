"""La página de pagos de un pedido propone su por pagar (#45): el monto con que se abre el
formulario de registro, que contabilidad confirma o baja; vacío con saldo cero o a favor, y a quien
no ve costos. Registrar se sigue rechazando en una obra donde el usuario no tiene «Registrar
pagos», aunque lo tenga en otra.

Los datos están en `pagos.tests.casos`: CA-1 debe $5,512.50 (F2 en $2,032.50 y $3,480.00 por
facturar), aunque su importe con IVA menos lo pagado dé $5,600.00; CA-5 tiene $1,160.00 a favor, y
CI-1, en Cumbres, $2,320.00 por facturar.
"""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import pagos
from compras.models import RenglonDeTransferencia
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_usuario
from pagos.tests.casos import DIA_DE_PAGO, Casos
from tests.elementos import elemento, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

DIA = "2026-11-04"


@pytest.fixture
def c(archivos_en_memoria):
    return Casos(archivos_en_memoria)


def _url(pedido) -> str:
    return reverse("compras:pagos_del_pedido", args=[pedido.pk])


def _abrir(client, usuario, pedido) -> str:
    client.force_login(usuario)
    respuesta = client.get(_url(pedido))
    assert respuesta.status_code == 200
    return respuesta.text


def _monto(html: str) -> str:
    """El valor con que llega el campo del monto del formulario de registro; vacío si no trae."""
    campo = elemento(elemento(html, "[data-registrar-pago]"), "#id_monto")
    hallado = re.search(r'value="([^"]*)"', campo)
    return hallado[1] if hallado else ""


def _registrar(client, usuario, pedido, monto: str):
    """`usuario` abre los pagos de `pedido` y manda su formulario, con su token, con `monto`."""
    client.force_login(usuario)
    pago = {"fecha": [DIA], "monto": [monto], "referencia": ["SPEI 2"]}
    return client.post(_url(pedido), envio_al_abrir(client, _url(pedido)) | pago)


def _mandar_sin_abrir(client, usuario, pedido, monto: str):
    """`usuario` manda un pago a los pagos de `pedido` sin abrirlos, sin token: lo que alcanza
    quien no tiene el formulario."""
    client.force_login(usuario)
    return client.post(_url(pedido), {"fecha": DIA, "monto": monto, "referencia": "SPEI 2"})


def test_ca1_propone_su_por_pagar_y_no_su_importe_menos_lo_pagado(client, c):
    html = _abrir(client, c.contabilidad, c.ca1)

    assert _monto(html) == "5512.50"


def test_la_pagina_dice_que_el_pago_se_aplica_de_la_factura_mas_antigua_a_la_mas_nueva(client, c):
    html = _abrir(client, c.contabilidad, c.ca1)

    assert "El pago se aplica a las facturas del pedido de la más antigua a la más nueva" in (
        texto(elemento(elemento(html, "[data-registrar-pago]"), "[data-como-se-aplica]"))
    )


def test_registrar_lo_propuesto_tal_cual_deja_a_ca1_sin_nada_por_pagar(client, c):
    propuesto = _monto(_abrir(client, c.contabilidad, c.ca1))

    respuesta = _registrar(client, c.contabilidad, c.ca1, propuesto)

    assert respuesta.status_code == 302
    assert RenglonDeTransferencia.objects.filter(pedido=c.ca1).latest("pk").monto == D("5512.50")
    assert "Saldo por pagar $0.00" in texto(
        elemento(_abrir(client, c.contabilidad, c.ca1), "[data-cuenta-del-pedido]")
    )


def test_bajar_lo_propuesto_a_2000_registra_una_parcialidad_de_2000(client, c):
    respuesta = _registrar(client, c.contabilidad, c.ca1, "2000.00")

    assert respuesta.status_code == 302
    assert RenglonDeTransferencia.objects.filter(pedido=c.ca1).latest("pk").monto == D("2000.00")
    assert pagos.saldo_por_pagar(c.ca1) == D("3512.50")


def test_ca5_con_saldo_a_favor_no_propone_monto(client, c):
    html = _abrir(client, c.contabilidad, c.ca5)

    assert _monto(html) == ""
    assert "Saldo a favor $1,160.00" in texto(elemento(html, "[data-cuenta-del-pedido]"))


def test_ca1_ya_pagado_completo_no_propone_monto(client, c):
    pagos.registrar(
        c.contabilidad, c.ca1, fecha=DIA_DE_PAGO, monto=D("5512.50"), referencia="SPEI 2"
    )

    html = _abrir(client, c.contabilidad, c.ca1)

    assert _monto(html) == ""
    assert "Saldo por pagar $0.00" in texto(elemento(html, "[data-cuenta-del-pedido]"))


def test_a_quien_registra_sin_ver_costos_no_se_le_propone_monto(client, c):
    sin_costos = con_rol(
        c.admin, crear_usuario("registra-sin-costos"), c.arboleda, Accion.REGISTRAR_PAGOS
    )

    assert _monto(_abrir(client, sin_costos, c.ca1)) == ""
    # Control: a contabilidad sí.
    assert _monto(_abrir(client, c.contabilidad, c.ca1)) == "5512.50"


# Registrar en una obra donde no se tiene «Registrar pagos», aunque se tenga en otra.


@pytest.fixture
def de_arboleda(c):
    """Otro usuario de contabilidad: registra pagos en Arboleda y solo ve pagos en Cumbres, con
    costos en las dos."""
    usuario = con_rol(
        c.admin,
        crear_usuario("contabilidad-de-arboleda"),
        c.arboleda,
        Accion.REGISTRAR_PAGOS,
        Accion.VER_COSTOS,
    )
    return con_rol(c.admin, usuario, c.cumbres, Accion.VER_PAGOS, Accion.VER_COSTOS)


def test_un_pago_a_ci1_en_cumbres_se_rechaza_desde_la_pagina(client, c, de_arboleda):
    respuesta = _mandar_sin_abrir(client, de_arboleda, c.ci1, "100.00")

    assert respuesta.status_code == 403
    assert not RenglonDeTransferencia.objects.filter(pedido=c.ci1).exists()
    # Ve la página, sin el formulario de registro.
    html = _abrir(client, de_arboleda, c.ci1)
    assert "data-registrar-pago" not in html
    # Control: la misma página sí le muestra la cuenta de CI-1.
    assert "Saldo por pagar $2,320.00" in texto(elemento(html, "[data-cuenta-del-pedido]"))


def test_un_pago_a_ci1_en_cumbres_se_rechaza_tambien_llamando_a_la_funcion(c, de_arboleda):
    with pytest.raises(pagos.PagoRechazado) as rechazo:
        pagos.registrar(
            de_arboleda, c.ci1, fecha=DIA_DE_PAGO, monto=D("100.00"), referencia="SPEI 2"
        )

    assert str(rechazo.value) == "No puedes registrar pagos en esta obra."
    assert not RenglonDeTransferencia.objects.filter(pedido=c.ci1).exists()


def test_un_pago_a_ca1_en_arboleda_si_se_registra(client, c, de_arboleda):
    respuesta = _registrar(client, de_arboleda, c.ca1, "100.00")

    assert respuesta.status_code == 302
    assert RenglonDeTransferencia.objects.filter(
        pedido=c.ca1, transferencia__registrado_por=de_arboleda
    ).get().monto == D("100.00")

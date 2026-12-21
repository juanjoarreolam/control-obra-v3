"""Pantallas de pagos de compras: el cuadre de los pedidos de la obra (era la cuenta de la obra
hasta que Pagos salió de Compras, spec #35) y los pagos de cada pedido.

El pedido de las pruebas: 3 bultos de cemento a 195 sin IVA = 678.60 con IVA.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import (
    comprometido,
    cotizaciones,
    empresas,
    pagos,
    pedidos,
    proveedores,
    requisiciones,
)
from compras.cotizaciones import Precio
from compras.tests.utiles import arboleda
from cuentas.acciones import Accion
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.asignaciones import asignar_rol
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.elementos import elemento, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

HOY = datetime.date(2026, 10, 15)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def contabilidad(g):
    usuario = crear_usuario("contabilidad")
    asignar(usuario, "contabilidad", g.obra)
    return usuario


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


def _pedido(g, precio="195"):
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("3"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D(precio))])
    return pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))


@pytest.fixture
def pedido(g):
    return _pedido(g)


def _pagar(client, pedido, **datos):
    """Abre los pagos de `pedido` y manda su formulario, con su token (`cuentas.doble_envio`),
    lleno con el pago de las pruebas y lo que cambien `datos`."""
    url = reverse("compras:pagos_del_pedido", args=[pedido.pk])
    datos = {"fecha": "2026-10-15", "monto": "300", "referencia": "SPEI 123"} | datos
    return client.post(url, envio_al_abrir(client, url) | {c: [v] for c, v in datos.items()})


def _mandar_sin_abrir(client, pedido, **datos):
    """Manda un pago a los pagos de `pedido` sin abrirlos, sin token: lo que alcanza quien no
    tiene el formulario."""
    datos = {"fecha": "2026-10-15", "monto": "300", "referencia": "SPEI 123"} | datos
    return client.post(reverse("compras:pagos_del_pedido", args=[pedido.pk]), datos)


def test_contabilidad_registra_un_pago_desde_el_pedido_y_ve_el_saldo(client, contabilidad, pedido):
    client.force_login(contabilidad)
    assert reverse("compras:pagos_del_pedido", args=[pedido.pk]) in (
        client.get(reverse("compras:pedido", args=[pedido.pk])).text
    )

    respuesta = _pagar(client, pedido, folio_de_factura="A-998")

    assert respuesta.status_code == 302
    assert pagos.saldo_por_pagar(pedido) == D("378.60")
    pantalla = client.get(respuesta.url).text
    assert "SPEI 123" in pantalla
    assert "A-998" in pantalla
    assert "378.60" in pantalla


def test_direccion_ve_los_pagos_pero_no_los_registra(client, g, contabilidad, pedido):
    """Con «Ver pagos» y sin «Registrar pagos»: dirección, de serie. Compras ya no los ve (spec
    #35)."""
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("300"), referencia="SPEI 123")
    client.force_login(g.direccion)
    url = reverse("compras:pagos_del_pedido", args=[pedido.pk])

    pantalla = client.get(url).text

    assert "SPEI 123" in pantalla
    assert "Registrar pago" not in pantalla
    assert _mandar_sin_abrir(client, pedido, referencia="SPEI 124").status_code == 403
    assert pagos.saldo_por_pagar(pedido) == D("378.60")


def test_el_almacenista_no_ve_los_pagos(client, almacenista, pedido):
    client.force_login(almacenista)

    assert reverse("compras:pagos_del_pedido", args=[pedido.pk]) not in (
        client.get(reverse("compras:pedido", args=[pedido.pk])).text
    )
    assert client.get(reverse("compras:pagos_del_pedido", args=[pedido.pk])).status_code == 403
    assert _mandar_sin_abrir(client, pedido).status_code == 403


def test_un_pago_que_rebasa_el_saldo_se_rechaza_en_la_pantalla(client, contabilidad, pedido):
    client.force_login(contabilidad)

    respuesta = _pagar(client, pedido, monto="700")

    assert respuesta.status_code == 200
    assert "rebasa el saldo por pagar" in respuesta.text
    assert pagos.de(pedido) == []


def test_el_rechazo_con_saldo_a_favor_lo_dice_con_palabras_como_la_cuenta(
    client, g, contabilidad, pedido
):
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("678.60"), referencia="SPEI 1")
    comprometido.regresar([(pedido.renglones.get(), D("1"))])  # queda en 452.40
    client.force_login(contabilidad)

    respuesta = _pagar(client, pedido, monto="1", referencia="SPEI 2")

    assert respuesta.status_code == 200
    rechazo = texto(elemento(respuesta.text, "[data-registrar-pago]"))
    assert "El pedido CA-1 ya no tiene saldo por pagar: tiene $226.20 a favor." in rechazo
    assert "\N{MINUS SIGN}" not in rechazo and "$-" not in rechazo
    assert texto(elemento(respuesta.text, "[data-cuenta-del-pedido]")).endswith(
        "Saldo a favor $226.20"
    )
    assert [p.transferencia.referencia for p in pagos.de(pedido)] == ["SPEI 1"]


def test_un_pedido_cancelado_ya_no_admite_pagos_en_la_pantalla(client, g, contabilidad, pedido):
    pedidos.cancelar(g.compras, pedido, "Ya no se necesita")
    client.force_login(contabilidad)

    assert (
        "Registrar pago"
        not in client.get(reverse("compras:pagos_del_pedido", args=[pedido.pk])).text
    )
    respuesta = _mandar_sin_abrir(client, pedido)

    assert respuesta.status_code == 302
    assert pagos.de(pedido) == []


def test_un_pedido_cancelado_con_anticipo_muestra_total_cero_y_el_anticipo_a_favor(
    client, g, contabilidad, pedido
):
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("200"), referencia="Anticipo")
    pedidos.cancelar(g.compras, pedido, "El proveedor no surte")
    client.force_login(contabilidad)

    del_pedido = client.get(reverse("compras:pedido", args=[pedido.pk])).text
    assert "<dt>Total</dt><dd><strong>$0.00</strong></dd>" in del_pedido
    assert "a favor $200.00" in del_pedido
    sus_pagos = client.get(reverse("compras:pagos_del_pedido", args=[pedido.pk])).text
    assert "<dt>Importe con IVA</dt><dd>$0.00</dd>" in sus_pagos
    assert "<dt>Saldo a favor</dt><dd><strong>$200.00</strong></dd>" in sus_pagos
    de_la_obra = client.get(reverse("compras:cuadre", args=[g.obra.pk])).text
    assert "a favor $200.00" in de_la_obra
    assert "importe $0.00" in de_la_obra


def test_el_cuadre_deja_lo_pagado_del_cancelado_a_favor_y_no_en_el_otro(
    client, g, contabilidad, pedido
):
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("200"), referencia="Anticipo")
    pedidos.cancelar(g.compras, pedido, "Se consiguió más barato")
    # Lo cancelado volvió a quedar por pedir: se pide de nuevo (678.60, sin pagos).
    otro = pedidos.crear(
        g.compras,
        g.obra,
        pedido.proveedor,
        pedido.empresa,
        pedidos.propuesta(g.obra, pedido.proveedor),
    )
    client.force_login(contabilidad)

    pantalla = client.get(reverse("compras:cuadre", args=[g.obra.pk])).text

    del_otro = elemento(elemento(pantalla, f"[data-pedido={otro.folio}]"), "[data-saldo]")
    del_cancelado = elemento(elemento(pantalla, f"[data-pedido={pedido.folio}]"), "[data-saldo]")
    assert texto(del_otro) == "$678.60"
    assert texto(del_cancelado) == "a favor $200.00"


def test_contabilidad_llega_desde_inicio_al_cuadre_de_los_pedidos(client, g, contabilidad, pedido):
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("300"), referencia="SPEI 123")
    client.force_login(contabilidad)
    url = reverse("compras:cuadre", args=[g.obra.pk])
    assert url in client.get(reverse("inicio")).text

    pantalla = client.get(url).text

    assert pedido.folio in pantalla
    assert reverse("compras:pagos_del_pedido", args=[pedido.pk]) in pantalla
    # El saldo del pedido, en su renglón.
    assert "$378.60" in elemento(pantalla, "[data-saldo]")


def test_el_almacenista_no_llega_al_cuadre_de_los_pedidos(client, g, almacenista):
    client.force_login(almacenista)

    assert reverse("compras:cuadre", args=[g.obra.pk]) not in client.get(reverse("inicio")).text
    assert client.get(reverse("compras:cuadre", args=[g.obra.pk])).status_code == 403


PAGO = D("123456.78")
SALDO = D("1268543.22")  # 3 bultos a 400,000 + IVA = 1,392,000.00, menos el pago


def test_quien_no_debe_ver_montos_no_los_ve_en_los_pagos(client, g, contabilidad):
    g.obra.umbral_de_autorizacion = D("2000000")
    g.obra.save()
    pedido = _pedido(g, precio="400000")
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=PAGO, referencia="SPEI 123")
    # Ve pedidos y pagos, pero no costos (ningún rol de serie es así).
    auditoria = Rol.objects.create(
        nombre="Auditoría", permisos=[Accion.VER_PEDIDOS, Accion.VER_PAGOS]
    )
    auditor = crear_usuario("auditor")
    asignar_rol(crear_administrador("admin2"), auditor, auditoria, g.obra)
    # El cuadre de los pedidos no lo abre (todo en él son montos): lo vigila
    # `test_cuadre_en_la_lista_de_pagos.py`.
    pantallas = [
        reverse("compras:pagos_del_pedido", args=[pedido.pk]),
        reverse("compras:pedido", args=[pedido.pk]),
    ]

    for url in pantallas:
        client.force_login(contabilidad)
        respuesta = client.get(url)
        assert muestra_monto(respuesta, SALDO), url
        client.force_login(auditor)
        respuesta = client.get(url)
        assert respuesta.status_code == 200, url
        assert not muestra_monto(respuesta, SALDO), url
        assert not muestra_monto(respuesta, PAGO), url

    client.force_login(contabilidad)
    assert muestra_monto(client.get(pantallas[0]), PAGO)
    client.force_login(auditor)
    assert "SPEI 123" in client.get(pantallas[0]).text


def test_quien_registra_pagos_sin_ver_costos_no_ve_el_saldo_al_rebasarlo(client, g, contabilidad):
    g.obra.umbral_de_autorizacion = D("2000000")
    g.obra.save()
    pedido = _pedido(g, precio="400000")
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=PAGO, referencia="SPEI 123")
    # Registra pagos sin ver costos (ningún rol de serie es así).
    cajero = crear_usuario("cajero")
    asignar_rol(
        crear_administrador("admin2"),
        cajero,
        Rol.objects.create(nombre="Caja", permisos=[Accion.REGISTRAR_PAGOS]),
        g.obra,
    )

    client.force_login(contabilidad)
    assert muestra_monto(_pagar(client, pedido, monto="9999999"), SALDO)
    client.force_login(cajero)
    respuesta = _pagar(client, pedido, monto="9999999")

    assert "rebasa el saldo por pagar" in respuesta.text
    assert not muestra_monto(respuesta, SALDO)

"""El pedido, su página de pagos y la cuenta de la obra dicen el mismo por pagar (#40): el de
`compras.por_pagar`, no lo pedido con IVA menos lo pagado; y lo pagado de más, a favor, aparte.

Los datos comunes y lo que dan están en `compras.tests.lo_por_pagar`.
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras.tests.lo_por_pagar import DE_F1, DE_F2, Arboleda
from cuentas.acciones import Accion
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.asignaciones import asignar_rol
from obras.tests.utiles import crear_administrador, crear_usuario
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def a(archivos_en_memoria):
    return Arboleda(archivos_en_memoria)


@pytest.fixture
def auditor(a):
    """Ve pedidos y pagos, pero no costos (ningún rol de serie es así)."""
    auditoria = Rol.objects.create(
        nombre="Auditoría", permisos=[Accion.VER_PEDIDOS, Accion.VER_PAGOS]
    )
    usuario = crear_usuario("auditor")
    asignar_rol(crear_administrador("admin2"), usuario, auditoria, a.obra)
    return usuario


def _ca1(a):
    """CA-1 con los datos comunes: por pagar $5,512.50."""
    ca1 = a.pedido(1, "11600.00")
    a.factura(ca1, 1, "4640.00", retenido="50.00", fecha=DE_F1)
    a.factura(ca1, 2, "3480.00", retenido="37.50", fecha=DE_F2)
    a.pagar(ca1, "6000.00")
    return ca1


def _ca3(a):
    """CA-3, sin facturas, con un pago de $1,000.00: por pagar $1,320.00."""
    ca3 = a.pedido(3, "2320.00")
    a.pagar(ca3, "1000.00")
    return ca3


def _ca5(a):
    """CA-5, pagado completo sin factura y cerrado con faltante: $1,160.00 a favor."""
    ca5 = a.pedido(5, "2320.00")
    a.pagar(ca5, "2320.00")
    a.cerrar_con_faltante(ca5, "1160.00")
    return ca5


def _lo_que_dicen(client, pedido) -> tuple[str, str, str]:
    """Lo que dicen de `pedido` su pantalla (en «Pagos»), sus pagos (al pie de su cuenta) y la
    cuenta de la obra (su saldo)."""
    del_pedido = client.get(reverse("compras:pedido", args=[pedido.pk])).text
    sus_pagos = client.get(reverse("compras:pagos_del_pedido", args=[pedido.pk])).text
    de_la_obra = client.get(reverse("compras:pagos", args=[pedido.obra_id])).text
    renglon = elemento(de_la_obra, f'[data-pedido="{pedido.folio}"]')
    return (
        texto(elemento(del_pedido, "[data-pagos-del-pedido]")),
        texto(elemento(sus_pagos, "[data-cuenta-del-pedido]")),
        texto(elemento(renglon, "[data-saldo]")),
    )


def test_el_pedido_sus_pagos_y_la_cuenta_de_la_obra_dicen_el_mismo_por_pagar(client, a):
    ca1 = _ca1(a)
    client.force_login(a.contabilidad)

    del_pedido, sus_pagos, en_la_obra = _lo_que_dicen(client, ca1)

    assert del_pedido == "por pagar $5,512.50"
    assert sus_pagos.endswith("Saldo por pagar $5,512.50")
    assert en_la_obra == "$5,512.50"


def test_lo_pagado_de_mas_lo_dicen_a_favor(client, a):
    ca5 = _ca5(a)
    client.force_login(a.contabilidad)

    del_pedido, sus_pagos, en_la_obra = _lo_que_dicen(client, ca5)

    assert del_pedido == "a favor $1,160.00"
    assert sus_pagos.endswith("Saldo a favor $1,160.00")
    assert en_la_obra == "a favor $1,160.00"


def test_el_por_pagar_de_la_obra_suma_lo_por_pagar_sin_restar_lo_a_favor(client, a):
    _ca1(a)
    _ca3(a)
    _ca5(a)
    client.force_login(a.contabilidad)

    de_la_obra = client.get(reverse("compras:pagos", args=[a.obra.pk])).text

    # $5,512.50 más $1,320.00: lo a favor de CA-5 no lo baja.
    assert texto(elemento(de_la_obra, "[data-por-pagar-en-la-obra]")) == (
        "Por pagar en la obra $6,832.50"
    )


def test_quien_no_ve_costos_no_ve_ninguna_de_esas_cifras(client, a, auditor):
    ca1, ca5 = _ca1(a), _ca5(a)
    pantallas = [
        reverse(nombre, args=[pedido.pk])
        for nombre in ("compras:pedido", "compras:pagos_del_pedido")
        for pedido in (ca1, ca5)
    ] + [reverse("compras:pagos", args=[a.obra.pk])]

    for url in pantallas:
        client.force_login(a.contabilidad)  # control: quien ve costos sí las ve
        respuesta = client.get(url)
        assert muestra_monto(respuesta, D("5512.50")) or muestra_monto(respuesta, D("1160.00"))
        client.force_login(auditor)
        respuesta = client.get(url)
        assert respuesta.status_code == 200, url
        assert not muestra_monto(respuesta, D("5512.50")), url
        assert not muestra_monto(respuesta, D("1160.00")), url

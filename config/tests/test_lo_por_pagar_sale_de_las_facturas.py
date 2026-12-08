"""El pendiente «Lo por pagar» suma lo por pagar de cada pedido (#40): lo que cobran sus facturas
más lo por facturar, menos lo pagado (`compras.por_pagar`), sin restar lo que otro tiene a favor.

Los datos comunes y lo que dan están en `compras.tests.lo_por_pagar`.
"""

import pytest

from compras.tests.lo_por_pagar import DE_F1, DE_F2, Arboleda
from config import pendientes

pytestmark = pytest.mark.django_db


@pytest.fixture
def a(archivos_en_memoria):
    return Arboleda(archivos_en_memoria)


def _lo_por_pagar(usuario) -> dict:
    """La obra de cada pendiente «Lo por pagar» de `usuario`, con su cifra."""
    return {p.obra: p.cifra for p in pendientes.de(usuario) if p.que == "Lo por pagar"}


def _ca1(a):
    """CA-1 con los datos comunes: por pagar $5,512.50."""
    ca1 = a.pedido(1, "11600.00")
    a.factura(ca1, 1, "4640.00", retenido="50.00", fecha=DE_F1)
    a.factura(ca1, 2, "3480.00", retenido="37.50", fecha=DE_F2)
    a.pagar(ca1, "6000.00")
    return ca1


def test_la_cifra_suma_lo_por_pagar_de_cada_pedido_sin_restar_lo_a_favor(a):
    _ca1(a)
    ca3 = a.pedido(3, "2320.00")  # sin facturas
    a.pagar(ca3, "1000.00")
    ca5 = a.pedido(5, "2320.00")  # pagado completo sin factura y cerrado con faltante
    a.pagar(ca5, "2320.00")
    a.cerrar_con_faltante(ca5, "1160.00")

    # $5,512.50 más $1,320.00: los $1,160.00 a favor de CA-5 no la bajan.
    assert _lo_por_pagar(a.contabilidad) == {a.obra: "$6,832.50"}
    assert pendientes.contar(a.contabilidad) == len(pendientes.de(a.contabilidad))


def test_el_pedido_cuya_factura_esta_pagada_no_deja_nada_por_pagar(a):
    _ca1(a)
    cumbres = a.otra("Cumbres", "-cumbres")
    ca6 = cumbres.pedido(6, "1160.00")
    cumbres.factura(ca6, 6, "1160.00", retenido="12.50", fecha=DE_F2)  # su total, $1,147.50
    cumbres.pagar(ca6, "1147.50")

    # Con la fórmula de antes, Cumbres saldría con $12.50; control: Arboleda sí lo tiene.
    assert _lo_por_pagar(a.contabilidad) == {a.obra: "$5,512.50"}
    assert pendientes.contar(a.contabilidad) == len(pendientes.de(a.contabilidad))

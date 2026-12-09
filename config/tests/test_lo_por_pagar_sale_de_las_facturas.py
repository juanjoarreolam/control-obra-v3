"""El pendiente «Lo por pagar» suma lo por pagar de cada pedido (#40): lo que cobran sus facturas
más lo por facturar, menos lo pagado (`compras.por_pagar`), sin restar lo que otro tiene a favor.

Los datos comunes y lo que dan están en `compras.tests.lo_por_pagar`.
"""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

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


def _consultas(funcion, usuario) -> int:
    with CaptureQueriesContext(connection) as hechas:
        funcion(usuario)
    return len(hechas)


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


# Contar los pendientes es una consulta, también con egresos: al pedido que debe más de lo que
# cobran sus facturas acreditadas lo decide la base.


def test_contar_hace_las_mismas_consultas_con_egresos_que_acreditan_facturas_que_sin_ellos(a):
    ca1 = _ca1(a)
    sin_egresos = _consultas(pendientes.contar, a.contabilidad)

    a.egreso(88, "1160.00", ca1.facturas.earliest("fecha_emision"))  # acredita F1
    cumbres = a.otra("Cumbres", "-cumbres")
    ca2 = cumbres.pedido(2, "4640.00")  # $2,320.00 facturados y acreditados a medias
    cumbres.egreso(89, "580.00", cumbres.factura(ca2, 3, "2320.00", fecha=DE_F2))

    # Decisión del dueño (P1, ADR 0029): este pedido lo decide la base, sin consultas de más.
    assert _consultas(pendientes.contar, a.contabilidad) == sin_egresos
    # Control: los egresos sí restan, y las dos obras tienen su pendiente.
    assert _lo_por_pagar(a.contabilidad) == {a.obra: "$4,352.50", cumbres.obra: "$4,060.00"}
    assert pendientes.contar(a.contabilidad) == 2


def test_la_obra_cuyo_unico_pedido_quedo_saldado_con_un_egreso_no_tiene_el_pendiente(a):
    _ca1(a)
    cumbres = a.otra("Cumbres", "-cumbres")
    ca2 = cumbres.pedido(2, "2320.00")
    cumbres.egreso(89, "1160.00", cumbres.factura(ca2, 3, "2320.00", fecha=DE_F2))
    cumbres.pagar(ca2, "1160.00")
    con_uno = _consultas(pendientes.contar, a.contabilidad)

    # Con la cuenta sin egresos, Cumbres saldría con $1,160.00; control: Arboleda sí lo tiene.
    assert _lo_por_pagar(a.contabilidad) == {a.obra: "$5,512.50"}
    assert pendientes.contar(a.contabilidad) == len(pendientes.de(a.contabilidad)) == 1

    # A los pedidos cuyo saldo depende de sus egresos los lee juntos: otro más no suma consultas.
    ca3 = cumbres.pedido(3, "2320.00")
    cumbres.egreso(90, "1160.00", cumbres.factura(ca3, 4, "2320.00", fecha=DE_F2))
    cumbres.pagar(ca3, "1000.00")  # a este le faltan $160.00

    # Decisión del dueño (P1, ADR 0029): leerlos cuesta consultas fijas (de 15 a 22), no por
    # pedido; copiar el cuadre en SQL o guardar el por pagar irían contra el ADR.
    assert _consultas(pendientes.contar, a.contabilidad) == con_uno
    assert _lo_por_pagar(a.contabilidad) == {a.obra: "$5,512.50", cumbres.obra: "$160.00"}
    # El saldado no se cuenta entre los que deben.
    (de_cumbres,) = [p for p in pendientes.de(a.contabilidad) if p.obra == cumbres.obra]
    assert de_cumbres.detalle == "1 pedido con saldo por pagar"

"""El administrador cambia el RFC de un proveedor validado justo cuando otra ventana liga una de
sus facturas (#482): cambiar toma el candado de sus facturas antes de contar las ligadas, así que
espera a que la liga termine, ya la cuenta ligada y se rechaza.

Ligar se detiene ya ligada la factura, con sus candados tomados y antes de su renglón del
historial de cambios (`historial.registrar`). Cambiar el RFC, mientras tanto, espera el candado de
la factura; al soltar ligar, liga y termina, y cambiar se rechaza sin tocar el RFC.
"""

import pytest

from compras import facturas, proveedores
from compras.models import SituacionDeLaFactura
from compras.tests import test_cuadre as base
from compras.tests.cfdis import EMISOR, factura_por
from cuentas import historial
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

g, admin, demo, rosales = base.g, base.admin, base.demo, base.rosales


def test_cambiar_el_rfc_mientras_se_liga_una_de_sus_facturas_se_rechaza_y_el_rfc_se_queda(
    monkeypatch, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    (factura,) = base._subir(admin, factura_por(1, "1500.00", "240.00"))

    ya_ligada = hilos.detener(monkeypatch, historial, "registrar")
    liga = hilos.en_otro_hilo(lambda: facturas.ligar(g.compras, factura, pedido))
    ya_ligada.esperar()  # ligada, sin confirmar, con el candado de la factura

    cambia = hilos.en_otro_hilo(
        lambda: proveedores.cambiar(
            admin, rosales, rosales.nombre, rfc="AAA010101AAA", puede_cambiar_el_rfc=True
        )
    )
    hilos.esperan_un_candado(1)  # cambiar espera el candado de la factura
    ya_ligada.soltar()
    liga.resultado()

    with pytest.raises(proveedores.ProveedorRechazado) as error:
        cambia.resultado()
    assert "1 factura ligada" in str(error.value)
    rosales.refresh_from_db()
    assert rosales.rfc == EMISOR
    factura.refresh_from_db()
    assert (factura.situacion, factura.pedido) == (SituacionDeLaFactura.LIGADA, pedido)

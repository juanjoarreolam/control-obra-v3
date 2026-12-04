"""Un doble clic manda el mismo formulario dos veces casi a la vez: el segundo envío espera al
primero y termina en el mismo pedido, sin emitir otro.

La primera solicitud se detiene dentro de su transacción (después de crear el pedido, en cuanto
aparta lo pedido de la requisición, `comprometido.apartar`) mientras la segunda corre en otro hilo
con su propia conexión; la segunda espera en el INSERT del pedido (el token es único).
"""

import uuid
from decimal import Decimal as D

import pytest

from compras import comprometido, cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import Pedido
from compras.tests.utiles import arboleda
from obras.tests.utiles import crear_administrador
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_dos_envios_a_la_vez_del_mismo_formulario_emiten_un_solo_pedido(monkeypatch):
    g = arboleda()
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("10"), motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    token = uuid.uuid4()

    def emitir():
        a_pedir = [pedidos.Renglon(renglon, D("4"), D("195"))]
        return pedidos.crear(g.compras, g.obra, cemex, robledo, a_pedir, token=token)

    primera_detenida = hilos.detener(monkeypatch, comprometido, "apartar")
    primera, segunda = hilos.la_segunda_espera(primera_detenida, emitir, emitir)

    resultados = [primera.resultado(), segunda.resultado()]

    pedido = Pedido.objects.get()
    assert resultados == [pedido, pedido]
    renglon.refresh_from_db()
    assert renglon.por_pedir == D("6")

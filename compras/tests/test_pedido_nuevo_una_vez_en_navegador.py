"""Con JavaScript, el botón de Crear pedido se deshabilita cuando el envío sale (spec #61, ticket
#65), en Chromium (fixture `navegador`): mientras no llega la respuesta, un segundo toque no manda
otro envío. Es solo una ayuda: la garantía es el registro común del doble envío (ADR 0032).

El caso base de la spec #667 (`cemento_en_tres_lotes`): arena 0.8 m3 (R-2, Muros E1) y cemento
gris 4, 6 y 5 bultos (R-1 E1, R-1 E2, R-2 E3), a $380 y $195 con Cemex; el pedido nuevo abre con
todo lo propuesto."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import empresas, proveedores
from compras.models import Pedido
from compras.tests.utiles import arboleda, cemento_en_tres_lotes
from obras.tests.utiles import crear_administrador
from tests.envio_retenido import deshabilitado, esperar, retener, vigilar
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_con_la_respuesta_retenida_el_boton_esta_deshabilitado(navegador):
    g = arboleda()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )
    cemento_en_tres_lotes(g, cemex)
    ruta = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    boton = pagina.get_by_role("button", name="Crear pedido")
    retenidos = retener(pagina)
    avisos = vigilar(pagina, "[data-enviar-una-vez] button[type=submit]")
    assert deshabilitado(pagina, avisos, False)  # control: antes de enviar, sí se toca
    caja = boton.bounding_box()

    boton.click(no_wait_after=True)
    esperar(pagina, retenidos)

    assert deshabilitado(pagina, avisos)
    # Un segundo toque, mientras no llega la respuesta, no manda otro envío.
    pagina.mouse.click(caja["x"] + caja["width"] / 2, caja["y"] + caja["height"] / 2)
    pagina.wait_for_timeout(300)
    assert len(retenidos) == 1
    assert not Pedido.objects.exists()  # el envío aún no llega al servidor
    retenidos[0].continue_()
    pagina.wait_for_url(re.compile(r"/compras/pedidos/\d+/$"))
    (pedido,) = Pedido.objects.all()
    assert sum(r.cantidad for r in pedido.renglones.all()) == D("15.8")

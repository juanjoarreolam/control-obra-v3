"""Las pantallas de compras protegidas contra el doble envío (`cuentas.doble_envio`, ADR 0032):
la guarda `tests/test_un_solo_registro_del_doble_envio.py` las pinta y comprueba que traen la
marca de enviar una vez, el campo del registro y el script del botón (`tests.enviar_una_vez`)."""

from decimal import Decimal as D

from django.urls import reverse

from compras import cotizaciones, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.tests.utiles import arboleda, pedido_a_cemex, recibir_el_caso_base
from obras.tests.utiles import asignar, crear_usuario
from tests.enviar_una_vez import Pantalla

FOTO = b"\xff\xd8\xff remision de la guarda"


def _pedido_nuevo(request):
    """El pedido nuevo de Arboleda a Cemex, con 10 bultos de cemento por pedir, abierto por
    compras."""
    client = request.getfixturevalue("client")
    g = arboleda()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("10"), motivo="Guarda")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    client.force_login(g.compras)
    return client.get(reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}")


def _devolver(request):
    """Devolver al proveedor de la recepción del caso base, toda al almacén, abierto por el
    almacenista."""
    client = request.getfixturevalue("client")
    archivos_en_memoria = request.getfixturevalue("archivos_en_memoria")
    g = arboleda()
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    recepcion = recibir_el_caso_base(g, almacenista, archivos_en_memoria, FOTO)
    client.force_login(almacenista)
    return client.get(reverse("compras:devolver", args=[recepcion.pk]))


def _recibir(request):
    """Recibir del pedido a Cemex del caso base, emitido, abierto por el almacenista."""
    client = request.getfixturevalue("client")
    g = arboleda()
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    pedido = pedido_a_cemex(g)
    client.force_login(almacenista)
    return client.get(reverse("compras:recibir", args=[pedido.pk]))


PANTALLAS = [
    Pantalla("el pedido nuevo", ("compras/nuevo_pedido.html",), _pedido_nuevo),
    Pantalla("Devolver al proveedor", ("compras/devolver.html",), _devolver),
    Pantalla("Recibir", ("compras/recibir.html",), _recibir),
]

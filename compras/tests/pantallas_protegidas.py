"""Las pantallas de compras protegidas contra el doble envío (`cuentas.doble_envio`, ADR 0032):
la guarda `tests/test_un_solo_registro_del_doble_envio.py` las pinta y comprueba que traen la
marca de enviar una vez, el campo del registro y el script del botón (`tests.enviar_una_vez`).

Los pagos de un pedido pintan su formulario con la plantilla común de formularios
(`_formulario.html`), que lleva la marca solo cuando se la pide su parámetro (`enviar_una_vez`):
por eso la declaran también.

«Ligar facturas al pedido» lleva el formulario de ligar solo a quien liga y con candidatas: se
declara abierta y pintada otra vez tras un rechazo, con el mismo token. La bandeja de facturas
(«Pedidos por facturar» con un pedido elegido, ticket #156 de la spec #150) lleva el mismo
formulario en sus casillas, también solo a quien liga: se declara igual. «Ligar facturas al pedido»
sigue declarada mientras siga en pie (#161 la quita)."""

from decimal import Decimal as D
from urllib.parse import urlencode

from django.urls import reverse

from compras import cotizaciones, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.tests.ligar_en_facturas import encinal
from compras.tests.ligar_varias import escenario
from compras.tests.utiles import (
    arboleda,
    constructora_robledo,
    pedido_a_cemex,
    pedido_de_cemento,
    recibir_el_caso_base,
)
from obras.tests.utiles import asignar, crear_usuario
from tests.enviar_una_vez import Pantalla
from tests.envio import envio_al_abrir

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


def _pagos_del_pedido(request):
    """Los pagos del pedido CA-1 de Arboleda (3 bultos de cemento, $678.60), abiertos por
    contabilidad."""
    client = request.getfixturevalue("client")
    g = arboleda()
    pedido = pedido_de_cemento(g, constructora_robledo(), "3")
    contabilidad = crear_usuario("contabilidad")
    asignar(contabilidad, "contabilidad", g.obra)
    client.force_login(contabilidad)
    return client.get(reverse("compras:pagos_del_pedido", args=[pedido.pk]))


def _compra_previa_nueva(request):
    """La captura nueva de una compra previa de cemento en Arboleda, abierta por compras. La marca
    es condicional (corregir no la lleva), así que se declaran sus dos variantes: abierta y
    pintada otra vez tras un rechazo, con el mismo token."""
    client = request.getfixturevalue("client")
    g = arboleda()
    client.force_login(g.compras)
    return client.get(_nueva_compra_previa(g))


def _compra_previa_rechazada(request):
    """La misma captura, mandada con una fecha posterior al corte: se pinta otra vez."""
    client = request.getfixturevalue("client")
    g = arboleda()
    client.force_login(g.compras)
    url = _nueva_compra_previa(g)
    envio = envio_al_abrir(client, url)
    fuera_del_corte = {"cantidad": "3", "precio": "215", "fecha": "2026-10-05"}
    return client.post(url, {**envio, **fuera_del_corte})


def _nueva_compra_previa(g) -> str:
    return f"{reverse('compras:nueva_compra_previa', args=[g.obra.pk])}?clave=MAT-CEM"


def _recibir(request):
    """Recibir del pedido a Cemex del caso base, emitido, abierto por el almacenista."""
    client = request.getfixturevalue("client")
    g = arboleda()
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    pedido = pedido_a_cemex(g)
    client.force_login(almacenista)
    return client.get(reverse("compras:recibir", args=[pedido.pk]))


def _ligar_facturas(request):
    """«Ligar facturas al pedido» de PE-412 con BV-1311 marcada, abierta por Tomás, que liga en su
    obra."""
    client = request.getfixturevalue("client")
    e = escenario()
    client.force_login(e.tomas)
    return client.get(_ligar_con_bv_1311(e))


def _ligar_facturas_rechazada(request):
    """La misma, mandada sin la huella de las cifras: se pinta otra vez."""
    client = request.getfixturevalue("client")
    e = escenario()
    client.force_login(e.tomas)
    envio = envio_al_abrir(client, _ligar_con_bv_1311(e), boton="[data-ligar-marcadas]")
    del envio["huella"]
    return client.post(reverse("compras:ligar_facturas", args=[e.pe412.pk]), envio)


def _ligar_con_bv_1311(e) -> str:
    url = reverse("compras:ligar_facturas", args=[e.pe412.pk])
    return f"{url}?marcada={e.facturas['BV-1311'].pk}"


def _bandeja_de_facturas(request):
    """«Pedidos por facturar» de Encinal con PE-412 elegido y BV-2001 marcada, abierta por Tomás,
    que liga en su obra (`compras.tests.ligar_en_facturas`)."""
    client = request.getfixturevalue("client")
    e = encinal()
    client.force_login(e.tomas)
    return client.get(_la_pestana_con_bv_2001(e))


def _bandeja_de_facturas_rechazada(request):
    """La misma, con Ligar mandado sin la huella de las cifras: la pestaña se pinta otra vez."""
    client = request.getfixturevalue("client")
    e = encinal()
    client.force_login(e.tomas)
    envio = envio_al_abrir(client, _la_pestana_con_bv_2001(e), boton="[data-ligar-marcadas]")
    del envio["huella"]
    return client.post(reverse("compras:ligar_facturas", args=[e["PE-412"].pk]), envio)


def _la_pestana_con_bv_2001(e) -> str:
    seleccion = urlencode(
        [
            ("empresa", e.encinal.pk),
            ("pestana", "pedidos_por_facturar"),
            ("pedido", e["PE-412"].pk),
            ("marcada", e["BV-2001"].pk),
        ]
    )
    return f"{reverse('compras:facturas')}?{seleccion}"


PANTALLAS = [
    Pantalla("el pedido nuevo", ("compras/nuevo_pedido.html",), _pedido_nuevo),
    Pantalla("Devolver al proveedor", ("compras/devolver.html",), _devolver),
    Pantalla(
        "los pagos de un pedido",
        ("compras/pagos_del_pedido.html", "_formulario.html"),
        _pagos_del_pedido,
    ),
    Pantalla("la compra previa nueva", ("compras/compra_previa.html",), _compra_previa_nueva),
    Pantalla(
        "la compra previa nueva rechazada",
        ("compras/compra_previa.html",),
        _compra_previa_rechazada,
    ),
    Pantalla("Recibir", ("compras/recibir.html",), _recibir),
    Pantalla("Ligar facturas al pedido", ("compras/ligar_facturas.html",), _ligar_facturas),
    Pantalla(
        "Ligar facturas al pedido rechazada",
        ("compras/ligar_facturas.html",),
        _ligar_facturas_rechazada,
    ),
    Pantalla("la bandeja de facturas", ("compras/_pedido_elegido.html",), _bandeja_de_facturas),
    Pantalla(
        "la bandeja de facturas rechazada",
        ("compras/_pedido_elegido.html",),
        _bandeja_de_facturas_rechazada,
    ),
]

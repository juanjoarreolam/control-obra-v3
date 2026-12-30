"""Las pantallas de almacén protegidas contra el doble envío (`cuentas.doble_envio`, ADR 0032):
la guarda `tests/test_un_solo_registro_del_doble_envio.py` las pinta y comprueba que traen la
marca de enviar una vez, el campo del registro y el script del botón (`tests.enviar_una_vez`)."""

from decimal import Decimal as D

from django.urls import reverse

from almacen import salidas
from almacen.tests.test_salidas import obra_con_almacen
from tests.enviar_una_vez import Pantalla


def _salida_con_devolucion(request):
    """La salida de 3 bultos de cemento de Arboleda, con los 3 por devolver, abierta por el
    almacenista: pinta el formulario de la devolución al almacén."""
    client = request.getfixturevalue("client")
    g = obra_con_almacen()
    cemento = g.entra("MAT-CEM", "10")
    salida = salidas.registrar(g.almacenista, cemento, g.muros(1), D("3"), recibe="Don Chuy")
    client.force_login(g.almacenista)
    return client.get(reverse("almacen:salida", args=[salida.pk]))


def _salida_a_una_partida(request):
    """La salida del cemento de Arboleda a Muros de la Entrega de Edificio 1, abierta por el
    almacenista."""
    client = request.getfixturevalue("client")
    g = obra_con_almacen()
    cemento = g.entra("MAT-CEM", "10")
    client.force_login(g.almacenista)
    url = reverse("almacen:nueva_salida", args=[g.obra.pk])
    return client.get(f"{url}?insumo={cemento.pk}&p={g.muros(1).pk}")


def _salida_a_varios_conceptos(request):
    """La salida del cemento de Arboleda, que llegó con requisiciones a Muros de las tres
    entregas: la pantalla pinta la salida a varios conceptos."""
    client = request.getfixturevalue("client")
    g = obra_con_almacen()
    cemento = g.entra("MAT-CEM", "12")
    salidas.registrar_propuestas(
        "pantallas-protegidas", lambda insumo: [g.muros(1), g.muros(2), g.muros(3)]
    )
    request.addfinalizer(lambda: salidas.registrar_propuestas("pantallas-protegidas", None))
    client.force_login(g.almacenista)
    url = reverse("almacen:nueva_salida", args=[g.obra.pk])
    return client.get(f"{url}?insumo={cemento.pk}")


def _envio_de_traspaso(request):
    """«Enviar a otro almacén» de Arboleda, con 3 bultos de cemento, abierta por el almacenista."""
    client = request.getfixturevalue("client")
    g = obra_con_almacen()
    g.entra("MAT-CEM", "3")
    client.force_login(g.almacenista)
    return client.get(reverse("almacen:enviar_traspaso", args=[g.obra.pk]))


PANTALLAS = [
    Pantalla("la devolución al almacén", ("almacen/salida.html",), _salida_con_devolucion),
    Pantalla("la salida a una partida", ("almacen/salida_captura.html",), _salida_a_una_partida),
    Pantalla(
        "la salida a varios conceptos",
        ("almacen/salida_por_concepto.html",),
        _salida_a_varios_conceptos,
    ),
    Pantalla("enviar un traspaso", ("almacen/enviar_traspaso.html",), _envio_de_traspaso),
]

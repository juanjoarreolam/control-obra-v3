"""Lo común de las pruebas de la salida del almacén enviada una sola vez (spec #61, ticket #67;
ADR 0032). La salida a una partida y la salida a varios conceptos comparten pantalla y, en ella,
cuentan como el mismo formulario. Cada envío se arma con lo que la pantalla pinta
(`tests.envio.envio_al_abrir`), como el navegador sin JavaScript.

Datos: en Bosques Arboleda (`obra_con_almacen`) el cemento («Cemento gris», en bultos) tiene tres
partidas de Muros: Entrega de Edificio 1, 2 y 3, y Muros de cada entrega explota 4 bultos. Un kilo
es 0.02 bulto. Con `con_requisiciones`, el cemento llegó con requisiciones a las tres partidas:
por eso la pantalla pinta la salida a varios conceptos."""

import re
from contextlib import contextmanager

from django.urls import reverse

from almacen import salidas
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.envio import envio_al_abrir

REGISTRADA = ("Salida registrada a «Muros · Entrega de Edificio 1».", "success")
YA_ENVIADA = (
    "Ese formulario ya se había enviado: no se registró otra salida. Para registrar otra, abre el "
    "formulario de nuevo.",
    "info",
)
TRES_REGISTRADAS = (
    "3 salidas registradas: a «Muros · Entrega de Edificio 1», «Muros · Entrega de Edificio 2», "
    "«Muros · Entrega de Edificio 3».",
    "success",
)
YA_ENVIADAS = (
    "Ese formulario ya se había enviado: no se registraron otras salidas. Para registrar otras, "
    "abre el formulario de nuevo.",
    "info",
)


def fuera_de_explosion(cargado: str) -> tuple[str, str]:
    """El aviso de la salida con que Muros del Edificio 1 queda con `cargado` bultos de cemento,
    que rebasan los 4 de su explosión."""
    return (
        f"Quedó fuera de explosión: «Muros · Entrega de Edificio 1» lleva {cargado} bulto de "
        "Cemento gris y su explosión es de 4. Si no era esa partida, devuélvela al almacén desde "
        "la salida.",
        "warning",
    )


@contextmanager
def con_requisiciones(g):
    """Cada insumo de la obra llegó con requisiciones a Muros de las tres entregas: su salida nueva
    es la salida a varios conceptos (las que aún admiten cargos)."""
    nombre = "salida-una-vez"
    muros = [g.muros(1), g.muros(2), g.muros(3)]
    salidas.registrar_propuestas(nombre, lambda insumo: muros)
    try:
        yield
    finally:
        salidas.registrar_propuestas(nombre, None)


def a_la_partida(g, insumo, partida) -> str:
    """La captura de la salida de `insumo` a `partida`: la salida a una partida."""
    return reverse("almacen:nueva_salida", args=[g.obra.pk]) + f"?insumo={insumo.pk}&p={partida.pk}"


def a_varios_conceptos(g, insumo) -> str:
    """La salida nueva de `insumo`, que llegó con requisiciones: la salida a varios conceptos."""
    return reverse("almacen:nueva_salida", args=[g.obra.pk]) + f"?insumo={insumo.pk}"


def cantidades(g, por_edificio: dict[int, str]) -> dict[str, str]:
    """Los campos de la salida a varios conceptos: {edificio: lo que sale a sus Muros}."""
    return {f"cantidad-{g.muros(edificio).pk}": c for edificio, c in por_edificio.items()}


def abierta(client, url: str, datos: dict) -> dict:
    """Lo que manda el formulario de una apertura de la pantalla de `url`, con su token, Don Chuy
    como quien recibe y `datos`."""
    return {**envio_al_abrir(client, url), "otro": "Don Chuy", **datos}


def manda(client, url: str, envio: dict, cambios: dict | None = None):
    """Manda `envio`, con `cambios`, a `url` y sigue la redirección."""
    return client.post(url, {**envio, **(cambios or {})}, follow=True)


def mensajes(respuesta) -> list[tuple[str, str]]:
    """Los mensajes de la página a la que llegó `respuesta`, con su nivel."""
    return mensajes_con_su_nivel(respuesta.content.decode())


def errores(respuesta) -> list[str]:
    """Los errores del formulario de la salida que se volvió a pintar: los generales y los de cada
    campo, en su orden."""
    formulario = elemento(respuesta.content.decode(), "[data-subida]")
    listas = re.findall(r'<ul class="errorlist.*?</ul>', formulario, re.S)
    return [texto(error) for lista in listas for error in re.findall(r"<li>.*?</li>", lista, re.S)]


def en_la_salida(respuesta, salida) -> bool:
    """¿Llevó, con una sola redirección, a la salida?"""
    return respuesta.redirect_chain == [(reverse("almacen:salida", args=[salida.pk]), 302)]


def en_la_lista(respuesta, obra) -> bool:
    """¿Llevó, con una sola redirección, a la lista de salidas de la obra?"""
    return respuesta.redirect_chain == [(reverse("almacen:salidas", args=[obra.pk]), 302)]


def registradas(g) -> list[tuple]:
    """(partida, cantidad) de cada salida de la obra, en el orden en que se registraron."""
    return [(s.partida, s.cantidad) for s in salidas.de_la_obra(g.obra).order_by("pk")]

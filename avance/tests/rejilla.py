"""La hoja de avance como la ve y la manda el navegador, para las pruebas de la rejilla (#24, spec
#20): leer un renglón (su medida, lo que llevaba, su «Hoy») y mandar la hoja con lo escrito en
«Hoy», con el % que tenía cada renglón al abrirla.

    url(datos)                              -> la de la hoja del lote (o del presupuesto sin lotes)
    abrir(client, quien, datos) -> html     -> la hoja como la abre `quien`
    enviar(client, datos, hoy, abierta=, fotos=, follow=, **campos) -> respuesta
                                            -> manda la hoja `abierta` con lo escrito en «Hoy»
    registrar(client, quien, datos, hoy, **opciones) -> respuesta
                                            -> abre y manda
    en_porcentaje(partidas, paso, **campos) -> dict
                                            -> un envío armado: esas partidas al mismo %
    se_captura(renglon) -> bool              -> si el renglón trae su campo «Hoy»
"""

import re
from html import unescape

from django.urls import reverse

from tests.elementos import elemento, texto


def url(datos) -> str:
    if datos.lote is None:
        return reverse("avance:presupuesto", args=[datos.presupuesto.pk])
    return reverse("avance:lote", args=[datos.presupuesto.pk, datos.lote.pk])


def abrir(client, quien, datos) -> str:
    client.force_login(quien)
    respuesta = client.get(url(datos))
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def formulario(html: str) -> dict:
    """Lo que manda el navegador sin tocar nada: cada campo de la hoja con su valor (los «Hoy»,
    vacíos al abrir; el % que tenía cada renglón) y el maistro que el selector trae elegido."""
    hoja = elemento(html, "[data-rejilla-de-avance]")
    datos = {}
    for campo in re.findall(r"<input[^>]*>", hoja):
        nombre = re.search(r'name="([^"]*)"', campo)
        if nombre and 'type="file"' not in campo and nombre[1] != "foto":
            valor = re.search(r'value="([^"]*)"', campo)
            datos[nombre[1]] = unescape(valor[1]) if valor else ""
    if 'name="maistro"' in hoja:
        elegido = re.search(r'<option value="(\d+)" selected', hoja)
        datos["maistro"] = elegido[1] if elegido else ""
    return datos


def enviar(client, datos, hoy: dict, *, abierta: str, fotos=(), follow=False, **campos):
    """Manda la hoja `abierta` con lo escrito en «Hoy» de cada partida (`{partida: texto}`, en
    el campo que trae: en cantidad si tiene medida, en % si no; `{partida: ("porcentaje",
    texto)}`, en %, como el interruptor de #26), las `fotos` (fichas ya subidas) y los demás
    `campos` (`motivo`, `comentario`, `maistro` o cualquier otro, armado a mano)."""
    post = formulario(abierta)
    for partida, valor in hoy.items():
        en, escrito = valor if isinstance(valor, tuple) else (None, valor)
        campo = next(n for n in post if re.fullmatch(rf"(cantidad|porcentaje)-{partida.pk}", n))
        if en is not None:
            del post[campo]
            campo = f"{en}-{partida.pk}"
        post[campo] = escrito
    post["foto"] = list(fotos)
    post.update(campos)
    return client.post(url(datos), post, follow=follow)


def registrar(client, quien, datos, hoy: dict, **opciones):
    """Abre la hoja como `quien` y la manda (`enviar`)."""
    return enviar(client, datos, hoy, abierta=abrir(client, quien, datos), **opciones)


def en_porcentaje(partidas, paso, **campos) -> dict:
    """Un envío de la hoja armado sin abrirla: el «Hoy» de cada partida en %, todas al mismo
    `paso`, sin el % que tenían al abrir (no se revisa si cambiaron), y los demás `campos`
    (`foto`, `maistro`, `motivo`…)."""
    return {f"porcentaje-{partida.pk}": str(paso) for partida in partidas} | campos


def se_captura(renglon: str) -> bool:
    """Si el renglón de la hoja trae su campo «Hoy», en cantidad o en %."""
    return re.search(r'name="(cantidad|porcentaje)-\d+"', renglon) is not None


def renglon(html: str, partida) -> str:
    return elemento(html, f"#partida-{partida.pk}")


def llevaba(html: str, partida) -> tuple[str | None, str, bool]:
    """Lo que llevaba la partida, como se lee: (cantidad o None sin ella, su %, si la cantidad es
    derivada)."""
    celda = elemento(renglon(html, partida), "[data-llevaba]")
    cantidad = texto(elemento(celda, "[data-cantidad]")) if "data-cantidad" in celda else None
    return cantidad, texto(elemento(celda, "[data-paso]")), "data-derivada" in celda


def hoy(html: str, partida) -> str:
    """El campo «Hoy» del renglón: la etiqueta con su nombre y su valor."""
    celda = elemento(renglon(html, partida), "[data-hoy]")
    return re.search(r'<input type="text"[^>]*>', celda)[0]


def rechazo(html: str) -> str:
    return texto(elemento(html, "[data-rechazo]"))

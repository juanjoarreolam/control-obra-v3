"""La pantalla de un traspaso dice en el menú y en la barra la obra de la lista de donde se viene
(spec #819, H2): para quien ve sus dos obras, la de «Traspasos» desde la que lo abrió, el origen
tras «Enviar a otro almacén» y el destino tras «Recibir». Sin la obra en la liga, o con una que no
es del traspaso, el destino, como hoy. Quien ve una sola de las dos ve la suya.

Caso base: Bosques Arboleda, con 3 m3 de arena en su almacén, y Real de Minas. «almacen-dos»,
almacenista en las dos y en Alameda, una tercera obra; «almacen-bg», solo en Bosques Arboleda;
«almacen-rm», solo en Real de Minas. El traspaso: 0.5 m3 de arena de Bosques Arboleda a Real de
Minas, enviado por almacen-dos y en tránsito. «La sesión en X» es haber abierto antes la casa
de X, como en otra pestaña.
"""

import re
from dataclasses import dataclass
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse

from almacen import almacenes, libro, traspasos
from almacen.unidades import Cantidad
from compras.tests.utiles import arboleda
from config.tests.menu import abierto, destinos_marcados, obra_de_la_barra, obra_del_menu
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.elementos import elemento, mensajes, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

BG = "Bosques Arboleda"
RM = "Real de Minas"


@dataclass
class Caso:
    g: object
    real_de_minas: object
    alameda: object
    dos: object  # almacenista en las tres obras
    bg: object  # solo en Bosques Arboleda
    rm: object  # solo en Real de Minas

    @property
    def arboleda(self):
        return self.g.obra

    def enviar(self):
        return traspasos.enviar(
            self.dos,
            self.arboleda,
            self.real_de_minas,
            [traspasos.PorEnviar(self.g.insumo("MAT-ARE"), D("0.5"))],
        )


@pytest.fixture
def caso():
    g = arboleda()
    real_de_minas = crear_obra(RM)
    alameda = crear_obra("Alameda")
    dos = crear_usuario("almacen-dos")
    for obra in (g.obra, real_de_minas, alameda):
        asignar(dos, "almacenista", obra)
    bg = crear_usuario("almacen-bg")
    asignar(bg, "almacenista", g.obra)
    rm = crear_usuario("almacen-rm")
    asignar(rm, "almacenista", real_de_minas)
    libro.registrar_entrada(
        g.insumo("MAT-ARE"), Cantidad(D("3")), costo_unitario=D("300"), origen=g.obra, quien=dos
    )
    return Caso(g, real_de_minas, alameda, dos, bg, rm)


def _menu(html: str) -> str:
    return elemento(html, "#menu")


def _el_menu_y_la_barra_dicen(html: str, obra: str, otra: str) -> None:
    """El menú y la barra dicen `obra` y no `otra`."""
    for dicha in (obra_del_menu(html), obra_de_la_barra(html)):
        assert obra in dicha
        assert otra not in dicha


def _sesion_en(client, obra) -> None:
    assert client.get(reverse("obras:obra", args=[obra.pk])).status_code == 200


def _get(client, url: str) -> str:
    respuesta = client.get(url)
    assert respuesta.status_code == 200, url
    return respuesta.text


def _liga_desde_la_lista(client, obra, traspaso) -> str:
    """La liga del traspaso en «Traspasos» de `obra`."""
    lista = _get(client, reverse("almacen:traspasos", args=[obra.pk]))
    renglon = elemento(lista, f"[data-traspaso={traspaso.pk}]")
    (href,) = re.findall(r'<a\b[^>]*\bhref="([^"]*)"', renglon)  # la única liga del renglón
    return unescape(href)


def _liga_desde(traspaso, obra) -> str:
    """La liga al traspaso desde la lista de `obra`."""
    return reverse("almacen:traspaso", args=[traspaso.pk]) + f"?obra={obra.pk}"


def _migas(html: str) -> list[str]:
    return [texto(li) for li in re.findall(r"<li>.*?</li>", elemento(html, "[data-migas]"), re.S)]


# Quien ve las dos obras ve la de la lista desde la que abrió el traspaso.


def test_desde_traspasos_de_arboleda_el_menu_dice_arboleda_y_salidas_lleva_a_las_suyas(
    client, caso
):
    traspaso = caso.enviar()
    client.force_login(caso.dos)

    html = _get(client, _liga_desde_la_lista(client, caso.arboleda, traspaso))

    _el_menu_y_la_barra_dicen(html, BG, RM)
    menu = _menu(html)
    assert f'href="{reverse("almacen:salidas", args=[caso.arboleda.pk])}"' in menu
    assert f'href="{reverse("almacen:salidas", args=[caso.real_de_minas.pk])}"' not in menu


def test_desde_traspasos_de_real_de_minas_el_menu_dice_real_de_minas(client, caso):
    traspaso = caso.enviar()
    client.force_login(caso.dos)
    _sesion_en(client, caso.arboleda)

    html = _get(client, _liga_desde_la_lista(client, caso.real_de_minas, traspaso))

    _el_menu_y_la_barra_dicen(html, RM, BG)


@pytest.mark.parametrize("sesion, lista", [(RM, BG), (BG, RM)])
def test_la_sesion_en_la_otra_obra_no_cambia_la_de_la_lista(client, caso, sesion, lista):
    traspaso = caso.enviar()
    obras = {BG: caso.arboleda, RM: caso.real_de_minas}
    client.force_login(caso.dos)
    liga = _liga_desde_la_lista(client, obras[lista], traspaso)
    _sesion_en(client, obras[sesion])

    html = _get(client, liga)

    _el_menu_y_la_barra_dicen(html, lista, sesion)
    # Cruce con H1: «Traspasos» de la obra que se muestra sale marcada y Almacén abierto.
    assert destinos_marcados(_menu(html)) == [reverse("almacen:traspasos", args=[obras[lista].pk])]
    assert abierto(elemento(_menu(html), '[data-modulo="Almacén"]'))


def test_despues_de_abrirlo_desde_arboleda_pendientes_dice_arboleda(client, caso):
    traspaso = caso.enviar()
    client.force_login(caso.dos)
    liga = _liga_desde_la_lista(client, caso.arboleda, traspaso)
    _sesion_en(client, caso.real_de_minas)
    _get(client, liga)

    pendientes = _get(client, reverse("inicio"))

    _el_menu_y_la_barra_dicen(pendientes, BG, RM)


# Tras «Enviar a otro almacén», el menú dice el origen; tras «Recibir», el destino.


def test_tras_enviar_el_menu_sigue_en_el_origen(client, caso):
    arena = caso.g.insumo("MAT-ARE")
    client.force_login(caso.dos)
    url = reverse("almacen:enviar_traspaso", args=[caso.arboleda.pk])
    envio = envio_al_abrir(client, url)
    _sesion_en(client, caso.real_de_minas)

    respuesta = client.post(
        url,
        {
            **envio,
            "almacen": almacenes.de(caso.real_de_minas).pk,
            f"cantidad-{arena.pk}": "0.5",
            f"unidad-{arena.pk}": "",
        },
        follow=True,
    )

    assert respuesta.status_code == 200
    (traspaso,) = traspasos.en_transito(caso.arboleda)
    assert respuesta.redirect_chain == [(_liga_desde(traspaso, caso.arboleda), 302)]
    html = respuesta.text
    assert mensajes(html) == [f"{traspaso} enviado a {RM}."]
    assert _migas(html)[:2] == ["Almacén", f"Traspasos de {BG}"]
    _el_menu_y_la_barra_dicen(html, BG, RM)


def test_recibir_y_lo_que_sigue_dicen_el_destino(client, caso):
    traspaso = caso.enviar()
    (renglon,) = traspaso.renglones.all()
    client.force_login(caso.dos)
    desde_arboleda = _get(client, _liga_desde_la_lista(client, caso.arboleda, traspaso))
    recibir = reverse("almacen:recibir_traspaso", args=[traspaso.pk])
    assert f'href="{recibir}"' in elemento(desde_arboleda, "#contenido")

    formulario = _get(client, recibir)
    _el_menu_y_la_barra_dicen(formulario, RM, BG)

    respuesta = client.post(recibir, {f"recibida-{renglon.pk}": "0.5"}, follow=True)

    assert respuesta.status_code == 200
    # La vuelta lleva el destino: el respaldo también lo da, pero la liga ya no depende de él.
    assert respuesta.redirect_chain == [(_liga_desde(traspaso, caso.real_de_minas), 302)]
    assert mensajes(respuesta.text) == [f"{traspaso} recibido en {RM}."]
    _el_menu_y_la_barra_dicen(respuesta.text, RM, BG)


def test_la_miga_de_recibir_al_traspaso_dice_el_destino(client, caso):
    traspaso = caso.enviar()
    client.force_login(caso.dos)
    formulario = _get(client, reverse("almacen:recibir_traspaso", args=[traspaso.pk]))
    (miga,) = re.findall(r'<a href="([^"]*)"', elemento(formulario, "[data-migas]"))
    assert unescape(miga) == _liga_desde(traspaso, caso.real_de_minas)
    _sesion_en(client, caso.arboleda)

    html = _get(client, unescape(miga))

    assert texto(elemento(html, "#contenido")).count(f"De {BG} a {RM}") == 1
    _el_menu_y_la_barra_dicen(html, RM, BG)


def test_recibir_un_traspaso_ya_recibido_vuelve_al_traspaso_en_el_destino(client, caso):
    traspaso = caso.enviar()
    (renglon,) = traspaso.renglones.all()
    traspasos.recibir(caso.dos, traspaso, {renglon: D("0.5")}, nota="Llegó la mitad")
    client.force_login(caso.dos)
    _sesion_en(client, caso.arboleda)

    respuesta = client.get(reverse("almacen:recibir_traspaso", args=[traspaso.pk]), follow=True)

    assert respuesta.status_code == 200
    assert respuesta.redirect_chain == [(_liga_desde(traspaso, caso.real_de_minas), 302)]
    assert mensajes(respuesta.text) == [f"El {traspaso} ya se recibió."]
    _el_menu_y_la_barra_dicen(respuesta.text, RM, BG)


# Sin la obra en la liga, o con una que no es del traspaso, el menú dice el destino, como hoy.


def test_sin_la_obra_en_la_liga_el_menu_dice_el_destino(client, caso):
    traspaso = caso.enviar()
    client.force_login(caso.dos)
    _sesion_en(client, caso.arboleda)

    html = _get(client, reverse("almacen:traspaso", args=[traspaso.pk]))

    _el_menu_y_la_barra_dicen(html, RM, BG)


def test_con_la_sesion_en_alameda_dice_el_destino_y_pendientes_tambien(client, caso):
    traspaso = caso.enviar()
    client.force_login(caso.dos)
    _sesion_en(client, caso.alameda)

    html = _get(client, reverse("almacen:traspaso", args=[traspaso.pk]))
    pendientes = _get(client, reverse("inicio"))

    _el_menu_y_la_barra_dicen(html, RM, "Alameda")
    _el_menu_y_la_barra_dicen(pendientes, RM, "Alameda")


def test_la_liga_con_una_obra_que_no_es_del_traspaso_dice_el_destino(client, caso):
    traspaso = caso.enviar()
    client.force_login(caso.dos)
    _sesion_en(client, caso.arboleda)

    html = _get(client, _liga_desde(traspaso, caso.alameda))

    _el_menu_y_la_barra_dicen(html, RM, BG)
    _el_menu_y_la_barra_dicen(html, RM, "Alameda")


def test_desde_pendientes_recibir_dice_el_destino(client, caso):
    traspaso = caso.enviar()
    client.force_login(caso.dos)
    _sesion_en(client, caso.arboleda)
    pendientes = _get(client, reverse("inicio"))
    recibir = reverse("almacen:recibir_traspaso", args=[traspaso.pk])
    assert "Traspaso por recibir" in texto(elemento(pendientes, "#contenido"))
    assert f'href="{recibir}"' in elemento(pendientes, "#contenido")

    html = _get(client, recibir)

    _el_menu_y_la_barra_dicen(html, RM, BG)


# Quien ve una sola de las dos obras ve la suya, diga lo que diga la liga.


@pytest.mark.parametrize("quien, suya, otra", [("bg", BG, RM), ("rm", RM, BG)])
def test_quien_ve_una_sola_obra_ve_la_suya(client, caso, quien, suya, otra):
    traspaso = caso.enviar()
    obras = {BG: caso.arboleda, RM: caso.real_de_minas}
    client.force_login(getattr(caso, quien))

    for liga in (
        _liga_desde_la_lista(client, obras[suya], traspaso),
        _liga_desde(traspaso, obras[otra]),
    ):
        respuesta = client.get(liga)

        assert respuesta.status_code == 200, liga
        # Control: ven el mismo traspaso.
        assert f"De {BG} a {RM}" in texto(elemento(respuesta.text, "#contenido"))
        _el_menu_y_la_barra_dicen(respuesta.text, suya, otra)

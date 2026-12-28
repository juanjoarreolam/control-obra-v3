"""«Agregar por partida», paso 4: si una de las partidas elegidas dejó de ir en su posición entre
abrir el paso y agregar, no se agrega nada: su parte se repartiría entre las demás. La pantalla lo
dice, nombra la que salió y conserva lo escrito; enviada de nuevo, se agrega a las que quedan. Si
no queda ninguna, se vuelve al paso 1, que dice cuáles salieron.

En la obra sintética (`arboleda()`), los «Muros» de cada edificio piden 4 bulto de cemento gris
(MAT-CEM): 6 bulto en tres lotes son 2 en cada uno, y en dos, 3, que también caben sin motivo."""

import re
from decimal import Decimal as D
from html import unescape
from urllib.parse import urlencode

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from almacen.forms import LA_LISTA_CAMBIO
from compras import requisiciones
from compras.models import RenglonDeRequisicion
from compras.tests.utiles import arboleda
from presupuesto import partidas
from presupuesto.tests.utiles import edificio_4_en_lugar_del_3, publicar_sintetico
from tests.elementos import elemento, etiqueta, mensajes, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _paso_con(client, g, *elegidas) -> str:
    """La dirección del paso 4 con esas partidas, en ese orden, y el cemento, ya como el
    residente."""
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    direccion = urlencode([*(("p", p.pk) for p in elegidas), ("insumo", g.insumo("MAT-CEM").pk)])
    return f"{reverse('compras:agregar', args=[borrador.pk])}?{direccion}"


@pytest.fixture
def paso(client, g):
    """El paso 4 con los Muros de los tres edificios y el cemento, abierto por el residente: su
    dirección."""
    url = _paso_con(client, g, *(g.muros(edificio) for edificio in (1, 2, 3)))
    assert "todos los lotes (3)" in client.get(url).text
    return url


def _enviar(client, g, url: str, cantidad: str = "6"):
    cemento = g.insumo("MAT-CEM")
    return client.post(url, {f"cantidad-{cemento.pk}": cantidad, f"unidad-{cemento.pk}": ""})


def _agregado() -> dict:
    return dict(RenglonDeRequisicion.objects.values_list("partida", "cantidad"))


def _de_nuevo(client, g, url: str, html: str):
    """Envía otra vez la pantalla `html`, con lo que trae escrito, a donde va su formulario."""
    cemento = g.insumo("MAT-CEM")
    escrito = re.search(
        rf'<input[^>]*name="cantidad-{cemento.pk}"[^>]*value="([^"]*)"', html
    ) or re.search(rf'<input[^>]*value="([^"]*)"[^>]*name="cantidad-{cemento.pk}"', html)
    accion = re.search(r'action="([^"]*)"', etiqueta(html, "[data-pasador]")).group(1)
    ruta = url.split("?")[0]
    return _enviar(client, g, ruta + unescape(accion), escrito.group(1))


def test_si_una_version_nueva_retira_un_lote_no_se_agrega_y_lo_nombra(client, g, paso):
    publicar_sintetico(g.obra, edificio_4_en_lugar_del_3())

    respuesta = _enviar(client, g, paso)

    assert respuesta.status_code == 200
    assert _agregado() == {}
    assert texto(elemento(respuesta.text, "[data-errores-de-la-captura]")) == (
        f"{LA_LISTA_CAMBIO} Ya no está en la lista: Muros · Entrega de Edificio 3."
    )
    lotes = texto(elemento(respuesta.text, "[data-partida-y-lotes]"))
    assert "Entrega de Edificio 1, Entrega de Edificio 2" in lotes and "Edificio 3" not in lotes

    # Control: enviada otra vez, con lo escrito, se agrega a los dos que quedan.
    de_nuevo = _de_nuevo(client, g, paso, respuesta.text)

    assert de_nuevo.status_code == 302
    assert _agregado() == {g.muros(1).pk: D("3"), g.muros(2).pk: D("3")}


def test_si_retira_la_primera_de_las_elegidas_tampoco_se_pierde_lo_escrito(client, g):
    paso = _paso_con(client, g, g.muros(3), g.muros(1), g.muros(2))
    assert "todos los lotes (3)" in client.get(paso).text
    publicar_sintetico(g.obra, edificio_4_en_lugar_del_3())

    respuesta = _enviar(client, g, paso)

    assert respuesta.status_code == 200
    assert _agregado() == {}
    assert texto(elemento(respuesta.text, "[data-errores-de-la-captura]")) == (
        f"{LA_LISTA_CAMBIO} Ya no está en la lista: Muros · Entrega de Edificio 3."
    )
    lotes = texto(elemento(respuesta.text, "[data-partida-y-lotes]"))
    assert "Entrega de Edificio 1, Entrega de Edificio 2" in lotes and "Edificio 3" not in lotes
    # Control: con lo escrito, se agrega a los dos que quedan.
    assert _de_nuevo(client, g, paso, respuesta.text).status_code == 302
    assert _agregado() == {g.muros(1).pk: D("3"), g.muros(2).pk: D("3")}


def test_si_no_queda_ninguna_se_vuelve_al_paso_1_que_dice_cuales_salieron(client, g):
    muros, cimentacion = g.muros(3), g.cimentacion(3)
    solo_una = _paso_con(client, g, muros)
    las_dos = f"{solo_una}&p={cimentacion.pk}"
    publicar_sintetico(g.obra, edificio_4_en_lugar_del_3())

    for url, salieron in (
        (solo_una, "«Muros · Entrega de Edificio 3» ya no está"),
        (
            las_dos,
            "«Muros · Entrega de Edificio 3» y «Cimentación · Entrega de Edificio 3» ya no están",
        ),
    ):
        respuesta = _enviar(client, g, url)

        assert respuesta.status_code == 302
        assert respuesta.url == url.split("?")[0]
        assert mensajes(client.get(respuesta.url).text) == [
            f"{salieron} en el presupuesto vigente."
        ]
    assert _agregado() == {}


def test_si_control_de_obra_quita_una_de_las_elegidas_no_se_agrega(client, g, paso):
    control = get_user_model().objects.get(username="control")  # el de `arboleda`
    partidas.quitar(control, g.muros(2))  # una réplica: se va sola

    respuesta = _enviar(client, g, paso)

    assert _agregado() == {}
    assert texto(elemento(respuesta.text, "[data-errores-de-la-captura]")) == LA_LISTA_CAMBIO
    assert _de_nuevo(client, g, paso, respuesta.text).status_code == 302
    assert _agregado() == {g.muros(1).pk: D("3"), g.muros(3).pk: D("3")}


def test_si_la_lista_no_cambio_se_reparte_entre_las_tres(client, g, paso):
    assert _enviar(client, g, paso).status_code == 302

    assert _agregado() == {g.muros(edificio).pk: D("2") for edificio in (1, 2, 3)}


def test_lo_que_salio_antes_de_abrir_el_paso_no_detiene_el_envio(client, g, paso):
    """Abierto ya sin el Edificio 3, el paso no lo muestra y su formulario no lo lleva."""
    publicar_sintetico(g.obra, edificio_4_en_lugar_del_3())
    html = client.get(paso).text
    accion = re.search(r'action="([^"]*)"', etiqueta(html, "[data-pasador]")).group(1)

    assert _enviar(client, g, paso.split("?")[0] + unescape(accion)).status_code == 302

    assert _agregado() == {g.muros(1).pk: D("3"), g.muros(2).pk: D("3")}

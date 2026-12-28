"""«Agregar por partida», paso 2: con «Siguiente» sin marcar un lote, la pantalla se queda en los
lotes de esa partida y dice qué falta, con el texto de «Agregar por insumo»; no regresa al
paso 1."""

import re

import pytest
from django.urls import reverse

from compras import requisiciones
from compras.tests.utiles import arboleda
from tests.elementos import elemento, elementos, texto
from tests.envio import lo_que_manda

pytestmark = pytest.mark.django_db

FALTA = "Marca al menos un lote."


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def url(client, g):
    """El paso 1 de un borrador del residente, ya con su sesión."""
    client.force_login(g.residente)
    return reverse("compras:agregar", args=[requisiciones.crear(g.residente, g.obra).pk])


def _paso(html: str) -> str:
    return re.search(r'aria-label="Agregar por partida: paso ([^"]+)"', html).group(1)


def _dice(html: str) -> list[str]:
    return [texto(mensaje) for mensaje in elementos(html, "[data-mensaje]")]


def test_siguiente_sin_marcar_un_lote_se_queda_en_los_lotes_y_dice_que_falta(client, g, url):
    lotes = client.get(url, {"p": g.muros(1).pk, "lotes": "1"}).text
    assert _paso(lotes) == "2 de 4" and _dice(lotes) == []

    sin_marcar = client.get(url, lo_que_manda(lotes, "[data-lotes]")).text

    assert (_paso(sin_marcar), _dice(sin_marcar)) == ("2 de 4", [FALTA])
    formulario = elemento(sin_marcar, "[data-lotes]")
    assert re.findall(r'name="p" value="(\d+)"', formulario) == [
        str(g.muros(edificio).pk) for edificio in (1, 2, 3)
    ]
    # Desde ahí, con un lote marcado pasa al 3.
    marcado = [*lo_que_manda(sin_marcar, "[data-lotes]"), ("p", g.muros(2).pk)]
    insumos = client.get(url, marcado).text
    assert (_paso(insumos), _dice(insumos)) == ("3 de 4", [])
    assert "Entrega de Edificio 2" in texto(elemento(insumos, "[data-partida-y-lotes]"))


def test_sin_partida_sigue_en_el_primer_paso(client, g, url):
    """Control: la dirección sin nada, o con una partida que no es de la obra, abre el paso 1."""
    ajena = arboleda(obra="Real de Minas", sufijo="-rm")

    for consulta in ({}, {"de": ajena.muros(1).pk}, {"de": "abc"}):
        html = client.get(url, consulta).text
        assert (_paso(html), _dice(html)) == ("1 de 4", [])

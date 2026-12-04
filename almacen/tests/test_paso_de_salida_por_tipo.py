"""El paso de elegir partida de una salida del almacén agrupa primero por tipo de presupuesto y
después por presupuesto cuando la obra trae de los dos tipos; con uno solo, se ve como antes (spec
#525, punto 3)."""

import re

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from almacen.tests.test_salidas import obra_con_almacen
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico, renglon_de_opus
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return obra_con_almacen()


def _con_urbanizacion(g):
    """Un presupuesto de urbanización cuyo nombre va antes que «Arboleda sintético» en el
    alfabeto: el orden por nombre lo pondría primero."""
    urbanizacion = publicar_sintetico(
        g.obra, de_otro_archivo("Accesos y vialidades"), nivel_de_lotificacion=None
    ).presupuesto
    control = get_user_model().objects.get(username=f"control-{g.obra.pk}")
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, i) for i in (10, 20)])
    return urbanizacion


def _paso(client, g, insumo) -> str:
    client.force_login(g.almacenista)
    url = reverse("almacen:nueva_salida", args=[g.obra.pk]) + f"?insumo={insumo.pk}"
    return client.get(url).text


def _nombres(html) -> list[str]:
    return [texto(nombre) for nombre in elementos(html, "[data-nombre-del-presupuesto]")]


def _elegidas(html, insumo) -> list[str]:
    return re.findall(rf'href="\?insumo={insumo.pk}&amp;p=(\d+)"', html)


def test_con_los_dos_tipos_la_vivienda_va_bajo_vivienda_y_antes_que_la_urbanizacion(client, g):
    urbanizacion = _con_urbanizacion(g)
    de_urbanizacion = [str(p.partidas[0].pk) for p in vigente.posiciones(urbanizacion)]
    cemento = g.entra("MAT-CEM", "10")

    html = _paso(client, g, cemento)

    encabezados = elementos(html, "[data-encabezado-de-tipo]")
    assert [texto(e) for e in encabezados] == ["Vivienda", "Urbanización"]
    vivienda = elemento(html, "[data-tipo-de-presupuesto=vivienda]")
    assert _nombres(vivienda) == ["Arboleda sintético · Vivienda"]
    # Cada liga lleva a donde llevaba: la de vivienda, a elegir el lote de la posición.
    assert f'href="?insumo={cemento.pk}&amp;posicion={g.muros(1).pk}">Muros<' in vivienda
    assert "3 lotes" in vivienda
    assert _elegidas(vivienda, cemento) == []
    de_la_urbanizacion = elemento(html, "[data-tipo-de-presupuesto=urbanizacion]")
    assert _nombres(de_la_urbanizacion) == ["Accesos y vialidades · Urbanización"]
    assert _elegidas(de_la_urbanizacion, cemento) == de_urbanizacion
    assert "&amp;posicion=" not in de_la_urbanizacion
    # En la página, la vivienda antes, aunque por nombre la urbanización iría primero.
    assert _nombres(html) == [
        "Arboleda sintético · Vivienda",
        "Accesos y vialidades · Urbanización",
    ]


def test_con_un_solo_tipo_no_hay_encabezados_de_tipo_y_el_presupuesto_sale(client, g):
    cemento = g.entra("MAT-CEM", "10")

    html = _paso(client, g, cemento)

    assert "data-encabezado-de-tipo" not in html
    assert _nombres(html) == ["Arboleda sintético · Vivienda"]
    contenido = elemento(html, "#contenido")
    for partida in (g.muros(1), g.cimentacion(1)):
        assert f"&amp;posicion={partida.pk}" in contenido

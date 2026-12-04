"""El paso «¿Para qué partida?» de la requisición agrupa primero por tipo de presupuesto y después
por presupuesto cuando la obra trae de los dos tipos; con uno solo, se ve como antes (spec #525,
punto 3)."""

import re

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from compras import requisiciones
from compras.tests.utiles import arboleda
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico, renglon_de_opus
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


def _con_urbanizacion(g):
    """Un presupuesto de urbanización cuyo nombre va antes que «Arboleda sintético» en el
    alfabeto: el orden por nombre lo pondría primero."""
    urbanizacion = publicar_sintetico(
        g.obra, de_otro_archivo("Accesos y vialidades"), nivel_de_lotificacion=None
    ).presupuesto
    control = get_user_model().objects.get(username="control")
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, i) for i in (10, 20)])
    return urbanizacion


def _paso(client, g) -> str:
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    return client.get(reverse("compras:agregar", args=[requisicion.pk])).text


def _nombres(html) -> list[str]:
    return [texto(nombre) for nombre in elementos(html, "[data-nombre-del-presupuesto]")]


def _ligas(html) -> list[str]:
    return re.findall(r'href="\?p=(\d+)(?:&amp;lotes=1)?"', html)


def test_con_los_dos_tipos_la_vivienda_va_bajo_vivienda_y_antes_que_la_urbanizacion(client):
    g = arboleda()
    urbanizacion = _con_urbanizacion(g)
    de_urbanizacion = [str(p.partidas[0].pk) for p in vigente.posiciones(urbanizacion)]

    html = _paso(client, g)

    encabezados = elementos(html, "[data-encabezado-de-tipo]")
    assert [texto(e) for e in encabezados] == ["Vivienda", "Urbanización"]
    vivienda = elemento(html, "[data-tipo-de-presupuesto=vivienda]")
    assert _nombres(vivienda) == ["Arboleda sintético · Vivienda"]
    # Cada liga lleva a donde llevaba: la de vivienda, a sus lotes.
    assert f'href="?p={g.muros(1).pk}&amp;lotes=1">Muros<' in vivienda
    assert not set(de_urbanizacion) & set(_ligas(vivienda))
    de_la_urbanizacion = elemento(html, "[data-tipo-de-presupuesto=urbanizacion]")
    assert _nombres(de_la_urbanizacion) == ["Accesos y vialidades · Urbanización"]
    assert _ligas(de_la_urbanizacion) == de_urbanizacion
    assert "lotes=1" not in de_la_urbanizacion
    # En la página, la vivienda antes, aunque por nombre la urbanización iría primero.
    assert _nombres(html) == [
        "Arboleda sintético · Vivienda",
        "Accesos y vialidades · Urbanización",
    ]


def test_con_un_solo_tipo_no_hay_encabezados_de_tipo_y_el_presupuesto_sale(client):
    g = arboleda(nivel_de_lotificacion=None)
    suyas = [str(p.partidas[0].pk) for p in vigente.posiciones(g.presupuesto)]

    html = _paso(client, g)

    assert "data-encabezado-de-tipo" not in html
    assert _nombres(html) == ["Arboleda sintético · Urbanización"]
    assert _ligas(elemento(html, "#contenido")) == suyas and len(suyas) == 3

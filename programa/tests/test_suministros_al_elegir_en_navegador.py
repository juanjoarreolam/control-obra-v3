"""El Programa de suministros en Chromium (fixture `navegador`, spec #654, ticket #660): elegir la
semana recarga sola y lleva lo escrito en la búsqueda, aunque no se haya aplicado; escribir no
recarga y «Ver» sigue a la vista.

Los datos: Muros del Edificio 1 al 50 % en la semana del 19/10/2026 (la en curso, programada
cuando aún era editable) y Muros del Edificio 2 al 100 % en la del 26/10/2026. Las dos piden
cemento gris (2 y 4 bultos), arena y lo demás del muro. Hoy es el martes 20/10/2026 (`conftest`)."""

from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse

from compras.tests.utiles import arboleda
from programa.tests.en_el_tiempo import DEL_19, programada_antes
from programa.tests.utiles import programar
from tests.navegador import ESCRITORIO, abrir
from tests.recargar_al_elegir import elegir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

SEMANA = "#semana"
BUSCA = 'input[name="q"]'


@pytest.fixture
def dos_semanas(time_machine):
    g = arboleda()
    programada_antes(time_machine, g.residente, g.obra, g.muros(1), DEL_19, 50)
    programar(g.residente, g.obra, g.muros(2), 1, 100)
    g.cemento, g.arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    return g


def _insumos(pagina) -> list[int]:
    """Los insumos de la lista, por su pk, en orden."""
    return [
        int(pk)
        for pk in pagina.locator("[data-insumo]").evaluate_all(
            "filas => filas.map(f => f.dataset.insumo)"
        )
    ]


def _necesidad(pagina, insumo) -> str:
    texto = pagina.locator(f"[data-insumo='{insumo.pk}'] [data-necesidad]").inner_text()
    return " ".join(texto.split())


def _ver(pagina):
    return pagina.locator(f"form:has({SEMANA}) button", has_text="Ver")


def test_elegir_la_semana_lleva_lo_escrito_en_la_busqueda_y_ver_se_ve(navegador, dos_semanas):
    g = dos_semanas
    ruta = reverse("programa:suministros", args=[g.obra.pk]) + "?semana=2026-10-19"
    pagina = abrir(navegador, g.residente, ruta, ESCRITORIO)
    de_la_semana = _insumos(pagina)
    assert {g.cemento.pk, g.arena.pk} <= set(de_la_semana)
    assert _necesidad(pagina, g.cemento) == "2 bulto"

    pagina.locator(BUSCA).fill("cem")
    pagina.wait_for_timeout(500)
    # Escribir no recarga: la lista sigue igual, con el cemento y la arena.
    assert _insumos(pagina) == de_la_semana
    assert "q=" not in pagina.url

    elegir(pagina, SEMANA, valor="2026-10-26")

    assert _insumos(pagina) == [g.cemento.pk]
    assert _necesidad(pagina, g.cemento) == "4 bulto"
    assert pagina.locator(BUSCA).input_value() == "cem"
    assert _ver(pagina).is_visible()
    consulta = parse_qs(urlsplit(pagina.url).query)
    assert consulta["semana"] == ["2026-10-26"]
    assert consulta["q"] == ["cem"]
    semana = pagina.locator("[data-semana-del-programa]").inner_text()
    assert semana.startswith("semana del 26/10/2026 al ")

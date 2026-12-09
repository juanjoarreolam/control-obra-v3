"""Los colores de la proximidad en la pantalla de Pagos, en Chromium (fixture `navegador`, #44):
el punto de vencido, esta semana y la próxima mide 3:1 o más contra lo que tiene detrás, en claro
y en oscuro (`DESIGN.md`, «La regla del punto que se ve al sol»), y el renglón vencido se tiñe con
el velo ámbar de lo que espera (`DESIGN.md`, «Tabla densa»): en cada celda en el escritorio y en el
renglón en el celular, donde la lista es una rejilla con separación entre celdas.

Los datos están en `pagos.tests.casos_de_las_fechas`: el miércoles 4 nov, Fa está vencida, Gb es
de esta semana y Fc, de la próxima.
"""

import re

import pytest
from django.urls import reverse

from pagos.tests.casos_de_las_fechas import HOY, Fechas
from tests.a_la_hora import a_las
from tests.navegador import CELULAR, ESCRITORIO, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

URL = reverse("pagos:lo_por_pagar")
TRANSPARENTE = "rgba(0, 0, 0, 0)"

# El fondo que se ve detrás de un elemento: el suyo o el del primero de sus ancestros que lo tiene.
_DETRAS = """e => {
  for (let x = e; x; x = x.parentElement) {
    const fondo = getComputedStyle(x).backgroundColor;
    if (fondo !== "rgba(0, 0, 0, 0)") return fondo;
  }
  return "rgb(255, 255, 255)";
}"""

# El velo ámbar de lo que espera, como lo calcula el navegador con los tokens de la página.
_VELO_AMBAR = """() => {
  const muestra = document.createElement("div");
  muestra.style.background = "color-mix(in srgb, var(--warning-bg) 70%, var(--surface))";
  document.body.append(muestra);
  const velo = getComputedStyle(muestra).backgroundColor;
  muestra.remove();
  return velo;
}"""


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    casos = Fechas(archivos_en_memoria)
    a_las(time_machine, HOY)
    return casos


def _renglon(pagina, color: str):
    return pagina.locator(f'[data-renglon][data-color="{color}"]').first


def _rgb(color: str) -> tuple[float, float, float]:
    """Un color de `getComputedStyle` («rgb(…)» o «color(srgb …)», el de un `color-mix`), de 0 a
    1."""
    if color.startswith("color(srgb"):
        return tuple(float(x) for x in color[len("color(srgb") : -1].split()[:3])
    return tuple(int(x) / 255 for x in re.findall(r"[\d.]+", color)[:3])


def _luminancia(color: str) -> float:
    lineal = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in _rgb(color)]
    return 0.2126 * lineal[0] + 0.7152 * lineal[1] + 0.0722 * lineal[2]


def _contraste(uno: str, otro: str) -> float:
    claro, oscuro = sorted((_luminancia(uno), _luminancia(otro)), reverse=True)
    return (claro + 0.05) / (oscuro + 0.05)


@pytest.mark.parametrize("esquema", ["light", "dark"])
def test_el_punto_de_vencido_esta_semana_y_la_proxima_mide_3_a_1_contra_su_fondo(
    navegador, c, esquema
):
    pagina = abrir(navegador, c.contabilidad, URL, ESCRITORIO)
    pagina.emulate_media(color_scheme=esquema)

    for color in ("vencido", "esta-semana", "la-proxima"):
        etiqueta = _renglon(pagina, color).locator("[data-proximidad] .etiqueta")
        punto = etiqueta.evaluate('e => getComputedStyle(e, "::before").backgroundColor')
        assert _contraste(punto, etiqueta.evaluate(_DETRAS)) >= 3, (color, punto)
    # Control: lo de después no lleva punto.
    despues = _renglon(pagina, "despues").locator("[data-proximidad] .etiqueta")
    assert despues.evaluate('e => getComputedStyle(e, "::before").display') == "none"


def test_en_el_escritorio_cada_celda_del_renglon_vencido_lleva_el_velo_ambar(navegador, c):
    pagina = abrir(navegador, c.contabilidad, URL, ESCRITORIO)
    velo = pagina.evaluate(_VELO_AMBAR)

    celdas = _renglon(pagina, "vencido").locator("td")
    assert celdas.count() > 1
    for celda in celdas.all():
        assert celda.evaluate("e => getComputedStyle(e).backgroundColor") == velo
    # Control: el de la próxima no se tiñe.
    proxima = _renglon(pagina, "la-proxima").locator("td").first
    assert proxima.evaluate(_DETRAS) != velo


def test_en_el_celular_el_velo_ambar_va_en_el_renglon_vencido_y_no_en_cada_celda(navegador, c):
    pagina = abrir(navegador, c.contabilidad, URL, CELULAR)
    velo = pagina.evaluate(_VELO_AMBAR)

    vencido = _renglon(pagina, "vencido")
    assert vencido.evaluate("e => getComputedStyle(e).backgroundColor") == velo
    for celda in vencido.locator("td").all():
        assert celda.evaluate("e => getComputedStyle(e).backgroundColor") == TRANSPARENTE
    # Control: el de la próxima no se tiñe.
    proxima = _renglon(pagina, "la-proxima")
    assert proxima.evaluate("e => getComputedStyle(e).backgroundColor") != velo

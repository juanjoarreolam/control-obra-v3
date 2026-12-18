"""La hoja de estilos de la pestaña «Pedidos por facturar» (spec #150): lo que tiene el pedido
(`.bandeja__lo-que-tiene`, `.bandeja__lineas`), la barra de comparación (`.barra-comparar…`) y
sus pares (`.par…`). Sus pesos siguen «La regla del peso» de DESIGN.md (etiqueta 500, dato 550,
folio y encabezado 600, título 650) y ninguna de sus reglas se declara dos veces en el mismo lugar
de la hoja."""

import re
from pathlib import Path

from django.conf import settings

_HOJA = Path(settings.BASE_DIR) / "static" / "css" / "app.css"
_DE_LA_PESTANA = re.compile(
    r"\.(bandeja__lo-que-tiene|bandeja__lineas|barra-comparar|par(es)?(\b|__))"
)
_REGLA = re.compile(r"\s*([^{}]+?)\s*\{(.*)\}\s*$")
_PESOS = {"500", "550", "600", "650"}


def _reglas() -> list[tuple[str, str, str]]:
    """(dónde, selector, declaraciones) de cada regla de la pestaña, una por renglón como las
    escribe la hoja; dónde es la @media que la envuelve, o "" fuera de una."""
    reglas, donde = [], ""
    for renglon in _HOJA.read_text(encoding="utf-8").splitlines():
        if renglon.startswith("@media"):
            donde = renglon
        elif renglon.startswith("}"):
            donde = ""
        elif (regla := _REGLA.match(renglon)) and _DE_LA_PESTANA.search(regla[1]):
            reglas.append((donde, regla[1], regla[2]))
    return reglas


def test_sus_pesos_siguen_la_regla_del_peso():
    pesos = [
        (selector, peso)
        for _, selector, declaraciones in _reglas()
        for peso in re.findall(r"font-weight:\s*([^;]+?)\s*(?:;|$)", declaraciones)
    ]
    assert [(selector, peso) for selector, peso in pesos if peso not in _PESOS] == []
    # Control: sí leyó los pesos de la pestaña, entre ellos el de los íconos de las casillas.
    assert len(pesos) >= 5
    assert (".par__icono", "600") in pesos


def test_ninguna_de_sus_reglas_se_declara_dos_veces():
    reglas = [(donde, selector) for donde, selector, _ in _reglas()]
    assert sorted({r for r in reglas if reglas.count(r) > 1}) == []
    # Control: sí leyó las de lo que tiene el pedido, también dentro de una @media.
    assert ("", ".bandeja__lo-que-tiene > summary") in reglas
    assert any(donde and selector == ".bandeja__lo-que-tiene" for donde, selector in reglas)

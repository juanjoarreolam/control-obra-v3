"""La hoja de estilos de la pestaña «Pedidos por facturar» (spec #150): lo que tiene el pedido
(`.bandeja__lo-que-tiene`, `.bandeja__lineas`), la barra de comparación (`.barra-comparar…`) y
sus pares (`.par…`). Sus pesos siguen «La regla del peso» de DESIGN.md (etiqueta 500, dato 550,
folio y encabezado 600, título 650) y ninguna de sus reglas se declara dos veces en el mismo lugar
de la hoja: fuera de toda @, o en un mismo bloque @media, @supports o @container."""

import re
from pathlib import Path
from typing import NamedTuple

from django.conf import settings

_HOJA = Path(settings.BASE_DIR) / "static" / "css" / "app.css"
_DE_LA_PESTANA = re.compile(
    r"\.(bandeja__lo-que-tiene|bandeja__lineas|barra-comparar|par(es)?(\b|__))"
)
_COMENTARIO = re.compile(r"/\*.*?\*/", re.DOTALL)
_PESOS = {"500", "550", "600", "650"}


class _Regla(NamedTuple):
    """Una regla de la hoja: el bloque que la envuelve (`bloque`, por su orden en la hoja; 0 fuera
    de uno), sus @ de afuera hacia adentro (`donde`; "" fuera de una), su selector y sus
    declaraciones, cada uno con sus espacios y renglones juntados en un espacio."""

    bloque: int
    donde: str
    selector: str
    declaraciones: str


def _reglas(hoja: str) -> list[_Regla]:
    """Las reglas de la pestaña en `hoja`, como vengan partidas en renglones."""
    reglas, abiertos, bloques, selector, desde = [], [(0, "")], 0, None, 0
    hoja = _COMENTARIO.sub("", hoja)
    for llave in re.finditer(r"[{}]", hoja):
        antes = " ".join(hoja[desde : llave.start()].split())
        desde = llave.end()
        if llave[0] == "{":
            antes = antes.rsplit(";", 1)[-1].strip()  # sin un @import o un @layer de antes
            if antes.startswith("@"):
                bloques += 1
                abiertos.append((bloques, f"{abiertos[-1][1]} {antes}".strip()))
            else:
                selector = antes
        elif selector is not None:  # cierra una regla: lo de antes son sus declaraciones
            if _DE_LA_PESTANA.search(selector):
                reglas.append(_Regla(*abiertos[-1], selector, antes))
            selector = None
        else:  # cierra un bloque @
            abiertos.pop()
    return reglas


def _de_la_hoja() -> list[_Regla]:
    return _reglas(_HOJA.read_text(encoding="utf-8"))


def _repetidas(reglas: list[_Regla]) -> list[tuple[str, str]]:
    """Los selectores declarados más de una vez en un mismo bloque, con dónde."""
    vistas = [(r.bloque, r.donde, r.selector) for r in reglas]
    return sorted(
        {
            (donde, selector)
            for b, donde, selector in vistas
            if vistas.count((b, donde, selector)) > 1
        }
    )


def test_sus_pesos_siguen_la_regla_del_peso():
    pesos = [
        (regla.selector, peso)
        for regla in _de_la_hoja()
        for peso in re.findall(r"font-weight:\s*([^;]+?)\s*(?:;|$)", regla.declaraciones)
    ]
    assert [(selector, peso) for selector, peso in pesos if peso not in _PESOS] == []
    # Control: sí leyó los pesos de la pestaña, entre ellos el de los íconos de las casillas.
    assert len(pesos) >= 5
    assert (".par__icono", "600") in pesos


def test_ninguna_de_sus_reglas_se_declara_dos_veces():
    reglas = _de_la_hoja()
    assert _repetidas(reglas) == []
    # Control: sí leyó las de lo que tiene el pedido, fuera de toda @, en una @media y en el
    # @supports de esa @media.
    donde = {(r.donde, r.selector) for r in reglas}
    assert ("", ".bandeja__lo-que-tiene > summary") in donde
    assert ("@media (min-width: 64rem)", ".bandeja__lo-que-tiene") in donde
    assert (
        "@media (min-width: 64rem) @supports selector(::details-content)",
        ".bandeja__lo-que-tiene > summary",
    ) in donde


def test_lee_cada_regla_como_venga_partida_y_cada_bloque_aparte():
    hoja = """
    /* .par__nota { font-weight: 700; } va en un comentario */
    .par__icono {
      font-weight: 700;
    }
    .par__icono { color: red; }
    @media (min-width: 64rem) { .par__nota { color: red; } }
    @media (min-width: 64rem) {
      .par__nota { color: blue; }
      @supports selector(::details-content) { .par__nota { color: green; } }
    }
    .renglon { color: red; }
    """
    reglas = _reglas(hoja)

    assert [(r.bloque, r.donde, r.selector, r.declaraciones) for r in reglas] == [
        (0, "", ".par__icono", "font-weight: 700;"),
        (0, "", ".par__icono", "color: red;"),
        (1, "@media (min-width: 64rem)", ".par__nota", "color: red;"),
        (2, "@media (min-width: 64rem)", ".par__nota", "color: blue;"),
        (
            3,
            "@media (min-width: 64rem) @supports selector(::details-content)",
            ".par__nota",
            "color: green;",
        ),
    ]
    # La partida en renglones, repetida en su bloque; la de cada @media, una vez en cada uno.
    assert _repetidas(reglas) == [("", ".par__icono")]

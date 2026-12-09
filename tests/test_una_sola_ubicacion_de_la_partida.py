"""Dónde está la partida de control lo dice una sola plantilla (spec #808, ticket #817):
`presupuesto/_ubicacion_de_la_partida.html`. Ninguna otra compone a mano «Fuera de los lotes» con
« · » y la etiqueta de la partida: las listas de fuera de los lotes de «Por revisar», la salida del
almacén y «Agregar partida» de la requisición la piden con un include.

La guarda busca, fuera de los comentarios, el rótulo «Fuera de los lotes» seguido de la etiqueta de
una partida en su misma línea o en las tres siguientes: la copia a mano también puede venir partida
en varias líneas."""

import re

import pytest

from tests.test_un_solo_rotulo import _COMENTARIOS, RAIZ, _archivos

DUENA = "presupuesto/templates/presupuesto/_ubicacion_de_la_partida.html"

# El rótulo pedido con {% rotulo %} y, detrás, la etiqueta de una partida (`x.etiqueta`, no
# `etiqueta_o_rotulo`): la ubicación compuesta a mano. Entre los dos, lo que quede de la línea del
# rótulo y hasta tres líneas más.
A_MANO = re.compile(
    r'\{%\s*rotulo\s+"fuera_de_los_lotes"\s*%\}(?:[^\n]*\n){0,3}?[^\n]*?\.etiqueta\b(?!_)'
)


def _sin_comentarios(ruta) -> str:
    return _COMENTARIOS.sub("", ruta.read_text(encoding="utf-8"))


def compuestas_a_mano() -> list[str]:
    return [
        ruta.relative_to(RAIZ).as_posix()
        for ruta in _archivos("*.html")
        if ruta.relative_to(RAIZ).as_posix() != DUENA and A_MANO.search(_sin_comentarios(ruta))
    ]


def test_ninguna_plantilla_compone_a_mano_la_ubicacion_fuera_de_los_lotes():
    hallados = compuestas_a_mano()
    assert not hallados, "Pide la ubicación a _ubicacion_de_la_partida.html:\n" + "\n".join(
        hallados
    )


def test_la_guarda_ve_la_ubicacion_en_su_plantilla():
    """El control positivo: la plantilla dueña sí la compone, así que la guarda la reconocería
    escrita en otra. Y el recorrido sí la da, con las que la piden con un include: si no diera
    ninguna plantilla, la guarda pasaría sin haber leído nada."""
    assert A_MANO.search(_sin_comentarios(RAIZ / DUENA))
    la_piden = {
        "almacen/templates/almacen/salida_partida.html",
        "compras/templates/compras/agregar_partida.html",
    }
    for relativo in la_piden:
        assert "_ubicacion_de_la_partida.html" in (RAIZ / relativo).read_text(encoding="utf-8")
    assert {DUENA} | la_piden <= {r.relative_to(RAIZ).as_posix() for r in _archivos("*.html")}


_ROTULO = '{% rotulo "fuera_de_los_lotes" %}'
_ETIQUETA = "{% if partida.etiqueta %} · {{ partida.etiqueta }}{% endif %}"


@pytest.mark.parametrize(
    "copia",
    [
        f"<td>{_ROTULO}{_ETIQUETA}</td>",
        f"<td>{_ROTULO}\n    {_ETIQUETA}</td>",
        f'<td>\n  <span class="tenue">\n    {_ROTULO}\n  </span>\n  {_ETIQUETA}\n</td>',
    ],
    ids=["en una línea", "en dos líneas", "con el rótulo en su propio elemento"],
)
def test_la_guarda_ve_la_copia_a_mano_aunque_venga_partida_en_lineas(copia):
    assert A_MANO.search(copia)


def test_la_guarda_no_toma_por_copia_a_quien_pide_la_etiqueta_o_el_rotulo_unico():
    """El control de la anterior: junto al rótulo, `etiqueta_o_rotulo` no es la etiqueta a mano."""
    assert not A_MANO.search(f"<td>{_ROTULO}\n    {{{{ partida.etiqueta_o_rotulo }}}}</td>")

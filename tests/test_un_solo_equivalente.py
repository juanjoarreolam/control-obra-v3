"""Una plantilla decide si dice el equivalente en la unidad de Opus («5 saco = 5 bulto») por si el
documento tiene unidad de compra (`unidad_de_compra_id`), no por su factor (spec #781): con una
unidad de factor 1 («1 saco = 1 bulto»), preguntar si el factor es distinto de 1 calla el nombre
de la unidad de Opus. Tampoco por `su_unidad.es_de_opus`: el renglón del conteo guarda el nombre
de Opus cuando se cuenta en ella.

La guarda busca, fuera de los comentarios, una condición de plantilla que compare un factor
con 1."""

import re
from pathlib import Path

from tests.recorrido import archivos

RAIZ = Path(__file__).resolve().parent.parent

# `.claude` guarda los worktrees de los agentes (copias del repo en otras ramas) y `docs`, la
# guía visual.
_FUERA = {
    ".venv",
    "node_modules",
    "migrations",
    "tests",
    "scripts",
    ".git",
    ".claude",
    "docs",
    "staticfiles",
}
_COMENTARIOS = re.compile(r"\{%\s*comment\s*%\}.*?\{%\s*endcomment\s*%\}|\{#.*?#\}", re.S)
_UNO = r"1(?:\.0*)?(?![\d.])"
_FACTOR = r"[\w.]*factor\b"
_CONTRA_1 = re.compile(
    rf"\{{%\s*(?:el)?if\b[^%]*?(?:{_FACTOR}\s*(?:!=|==)\s*{_UNO}|\b{_UNO}\s*(?:!=|==)\s*{_FACTOR})"
)


def _archivos(patron: str) -> list[Path]:
    return archivos(patron, _FUERA)


def por_el_factor(nombre: str, texto: str) -> list[str]:
    """Las condiciones de la plantilla `nombre` que comparan un factor con 1."""
    return [
        f"{nombre}: {hallada.group(0)}"
        for hallada in _CONTRA_1.finditer(_COMENTARIOS.sub("", texto))
    ]


def test_ninguna_plantilla_decide_el_equivalente_por_el_factor():
    hallados = []
    for ruta in _archivos("*.html"):
        nombre = ruta.relative_to(RAIZ).as_posix()
        hallados += por_el_factor(nombre, ruta.read_text(encoding="utf-8"))
    assert not hallados, "Pregunta por unidad_de_compra_id:\n" + "\n".join(hallados)


def test_la_guarda_lee_las_plantillas_que_dicen_el_equivalente():
    """El control positivo: el recorrido sí da las plantillas que deciden el equivalente por la
    unidad de compra; si no diera ninguna, la guarda pasaría sin haber leído nada."""
    leidas = {ruta.relative_to(RAIZ).as_posix() for ruta in _archivos("*.html")}
    del_equivalente = {
        "almacen/templates/almacen/salida.html",
        "compras/templates/compras/recepcion.html",
        "compras/templates/compras/requisicion.html",
    }

    assert del_equivalente <= leidas
    for relativo in del_equivalente:
        assert "unidad_de_compra_id" in (RAIZ / relativo).read_text(encoding="utf-8"), relativo


def test_la_guarda_falla_con_la_comparacion_y_pasa_sin_ella():
    por_factor = (
        '{{ a.cantidad|cifra }} {{ a.unidad }}{% if a.factor != 1 %}<span class="tenue">'
        "{{ a.cantidad_en_opus|cifra }} {{ a.insumo.unidad }}</span>{% endif %}"
    )
    por_unidad = por_factor.replace("a.factor != 1", "a.unidad_de_compra_id")
    comentada = "{% comment %}Antes: {% if a.factor != 1 %}{% endcomment %}" + por_unidad

    assert por_el_factor("muestra.html", por_factor) == ["muestra.html: {% if a.factor != 1"]
    assert por_el_factor("muestra.html", por_unidad) == []
    assert por_el_factor("muestra.html", comentada) == []


def test_la_guarda_ve_la_comparacion_en_otro_orden_y_en_un_elif():
    assert por_el_factor("muestra.html", "{% elif 1 == r.factor %}") == [
        "muestra.html: {% elif 1 == r.factor"
    ]
    assert por_el_factor("muestra.html", "{% if insumo.renglon.factor != 1.0 %}") != []
    # Otro número no es el factor 1: «{% if r.factor != 10 %}» no la decide así.
    assert por_el_factor("muestra.html", "{% if r.factor != 10 %}") == []

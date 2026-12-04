"""Qué insumo se compra, y por eso se almacena, lo responde `presupuesto` (`se_compra` y
`que_se_compran`, spec #558): `compras` y el almacén le preguntan. `unidad__contains` es la forma
en consulta de «va en porcentaje» (`Insumo.es_porcentaje`); un filtro así fuera de `presupuesto`
es una copia de la regla que puede separarse de ella, como la tuvieron `compras/models.py` y
`almacen/views_ajustes.py`. También lo es la otra mitad: una lista de tipos escrita con números
(`tipo__in=(1, 3, 4, 5, 10)`), como la que tuvo el almacén.

La guarda recorre el código de producción: salta las pruebas, las migraciones y las carpetas
ocultas (`.claude` guarda los worktrees de los agentes, copias del repo en otras ramas; `.venv`),
sin entrar a ellas."""

import ast
import functools
import os
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DONDE_VIVE = "presupuesto"
_FUERA = {"tests", "migrations", "node_modules", "staticfiles"}


# «Va en porcentaje» escrito en consulta: `unidad__contains` y sus parientes.
_EL_FILTRO = re.compile(r"unidad__i?(contains|startswith|endswith|regex)$")
VA_EN_PORCENTAJE = "filtra «va en porcentaje» (usa presupuesto.models.que_se_compran)"
ENUMERA_TIPOS = "enumera tipos de recurso (usa presupuesto.models.se_compra)"


@functools.cache
def _archivos() -> tuple[Path, ...]:
    """El Python de producción fuera de `presupuesto`. Las carpetas que no se revisan se podan
    al bajar: `.venv` y los worktrees de `.claude` tienen miles de archivos."""
    rutas = []
    for carpeta, subcarpetas, archivos in os.walk(RAIZ):
        subcarpetas[:] = sorted(c for c in subcarpetas if not c.startswith(".") and c not in _FUERA)
        if Path(carpeta) == RAIZ:
            subcarpetas.remove(DONDE_VIVE)
        rutas += [Path(carpeta) / nombre for nombre in sorted(archivos) if nombre.endswith(".py")]
    return tuple(rutas)


def _nombra_el_filtro(nombre) -> bool:
    return isinstance(nombre, str) and _EL_FILTRO.search(nombre) is not None


def _son_numeros(nodo) -> bool:
    """Una tupla, lista o conjunto literal de enteros: `(1, 3, 4, 5, 10)`."""
    return (
        isinstance(nodo, ast.Tuple | ast.List | ast.Set)
        and bool(nodo.elts)
        and all(isinstance(e, ast.Constant) and type(e.value) is int for e in nodo.elts)
    )


def _enumera_tipos(nodo) -> bool:
    """`tipo__in=(1, 3)` en una consulta o `insumo.tipo in (1, 3)` en una pregunta."""
    if isinstance(nodo, ast.keyword):
        return (nodo.arg or "").endswith("tipo__in") and _son_numeros(nodo.value)
    return (
        isinstance(nodo, ast.Compare)
        and isinstance(nodo.left, ast.Attribute)
        and nodo.left.attr == "tipo"
        and any(isinstance(op, ast.In | ast.NotIn) for op in nodo.ops)
        and any(_son_numeros(c) for c in nodo.comparators)
    )


def copias(relativo: str, codigo: str) -> list[str]:
    """Las líneas de `relativo` que copian la regla: las que filtran insumos por
    `unidad__contains` (como argumento con nombre, `filter(unidad__contains=…)`, o como texto,
    `Q(**{"unidad__contains": …})`) y las que enumeran tipos de recurso con números."""
    encontradas = set()
    for nodo in ast.walk(ast.parse(codigo)):
        es_argumento = isinstance(nodo, ast.keyword)
        nombre = nodo.arg if es_argumento else getattr(nodo, "value", None)
        if (es_argumento or isinstance(nodo, ast.Constant)) and _nombra_el_filtro(nombre):
            encontradas.add((nodo.lineno, VA_EN_PORCENTAJE))
        if _enumera_tipos(nodo):
            encontradas.add((nodo.value.lineno if es_argumento else nodo.lineno, ENUMERA_TIPOS))
    return [f"{relativo}:{linea}: {que}" for linea, que in sorted(encontradas)]


def test_ningun_archivo_fuera_de_presupuesto_copia_la_regla_de_lo_que_se_compra():
    encontradas = []
    for archivo in _archivos():
        relativo = archivo.relative_to(RAIZ).as_posix()
        encontradas += copias(relativo, archivo.read_text(encoding="utf-8"))

    assert encontradas == []


def test_la_guarda_revisa_el_almacen_y_compras():
    revisados = {archivo.relative_to(RAIZ).as_posix() for archivo in _archivos()}

    assert {"almacen/views_ajustes.py", "compras/models.py"} <= revisados
    assert "presupuesto/models.py" not in revisados
    assert not any("/tests/" in r or "/migrations/" in r for r in revisados)


def test_la_guarda_no_entra_a_las_carpetas_que_no_revisa(monkeypatch):
    """`.venv` y los worktrees de `.claude` traen miles de archivos: se podan al bajar, no se
    enumeran para descartarlos después."""
    visitadas = []
    caminar = os.walk

    def espia(raiz):
        for carpeta, subcarpetas, archivos in caminar(raiz):
            visitadas.append(Path(carpeta).relative_to(RAIZ).as_posix())
            yield carpeta, subcarpetas, archivos

    monkeypatch.setattr(os, "walk", espia)
    _archivos.cache_clear()
    try:
        revisados = _archivos()
    finally:
        _archivos.cache_clear()

    partes = {parte for carpeta in visitadas for parte in carpeta.split("/")} - {"."}
    assert not {parte for parte in partes if parte.startswith(".")}
    assert not partes & _FUERA
    # Solo la app se salta: una carpeta que se llama igual en otro lado (las capturas de la guía,
    # `docs/guia/capturas/presupuesto`, que git no sigue) sí se recorre.
    assert not [c for c in visitadas if c.split("/")[0] == DONDE_VIVE]
    # Control: sí bajó a las apps y encontró su código.
    assert {"almacen", "compras", "almacen/templatetags"} <= set(visitadas)
    assert RAIZ / "almacen" / "views_ajustes.py" in revisados


def test_la_guarda_ve_la_copia_y_deja_pasar_la_pregunta():
    copia = """
insumos = Insumo.objects.filter(obra=obra, tipo__in=(1, 3)).exclude(
    unidad__contains="%"
)
otros = Insumo.objects.exclude(Q(**{"insumo__unidad__contains": "%"}))
sin_mayusculas = Insumo.objects.exclude(unidad__icontains="%")
def es_de_almacen(insumo):
    return insumo.tipo in (1, 3, 4, 5, 10) and "%" not in insumo.unidad
"""
    pregunta = """
insumos = que_se_compran(Insumo.objects.filter(obra=obra))
de_estos_tipos = UnidadPorOmision.objects.filter(tipo__in=tipos, unidad__in=unidades)
con_nombre = Q(tipo__in=[TipoDeComprobante.EGRESO, TipoDeComprobante.COMPLEMENTO_DE_PAGO])
"""
    assert copias("almacen/ejemplo.py", copia) == [
        "almacen/ejemplo.py:2: enumera tipos de recurso (usa presupuesto.models.se_compra)",
        "almacen/ejemplo.py:3: filtra «va en porcentaje» (usa presupuesto.models.que_se_compran)",
        "almacen/ejemplo.py:5: filtra «va en porcentaje» (usa presupuesto.models.que_se_compran)",
        "almacen/ejemplo.py:6: filtra «va en porcentaje» (usa presupuesto.models.que_se_compran)",
        "almacen/ejemplo.py:8: enumera tipos de recurso (usa presupuesto.models.se_compra)",
    ]
    assert copias("almacen/ejemplo.py", pregunta) == []

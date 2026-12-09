"""El recorrido común de las guardas (`tests/recorrido.py`): no baja a las carpetas ocultas, a
`.venv` ni a `node_modules`, y ninguna guarda vuelve a bajar por todo el repo por su cuenta, con
`RAIZ.rglob`, `RAIZ.walk()` ni con su propio `os.walk(RAIZ)`."""

import ast
import os
import re
from pathlib import Path

from tests.recorrido import RAIZ, archivos


def _arbol(raiz: Path) -> None:
    for relativo in (
        "compras/views.py",
        "compras/templates/compras/pedido.html",
        ".claude/worktrees/x/compras/views.py",
        ".venv/lib/y.py",
        ".git/z.py",
        "node_modules/w.py",
    ):
        ruta = raiz / relativo
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text("", encoding="utf-8")


def _relativos(rutas: list[Path], raiz: Path) -> list[str]:
    return [ruta.relative_to(raiz).as_posix() for ruta in rutas]


def _espia_de_scandir(monkeypatch, raiz: Path) -> list[str]:
    """Las carpetas que el recorrido lista, relativas a `raiz`, conforme las lista."""
    listadas = []
    listar = os.scandir

    def espia(carpeta="."):
        listadas.append(Path(carpeta).relative_to(raiz).as_posix())
        return listar(carpeta)

    monkeypatch.setattr(os, "scandir", espia)
    return listadas


def test_el_recorrido_no_da_lo_oculto_ni_venv_ni_node_modules(tmp_path):
    _arbol(tmp_path)

    assert _relativos(archivos("*.py", raiz=tmp_path), tmp_path) == ["compras/views.py"]
    # Control: lo que está varios niveles abajo en una carpeta no oculta sí sale.
    assert _relativos(archivos("*.html", raiz=tmp_path), tmp_path) == [
        "compras/templates/compras/pedido.html"
    ]


def test_el_recorrido_no_lista_lo_que_tienen_las_carpetas_que_poda(tmp_path, monkeypatch):
    """No basta con descartar al final: `.claude` y `.venv` traen cientos de miles de archivos en
    la copia principal. Un `rglob` que filtra después no pasa por `os.scandir` y deja vacío el
    control; un `os.walk` que filtra después lista `.claude`."""
    _arbol(tmp_path)
    listadas = _espia_de_scandir(monkeypatch, tmp_path)
    archivos("*.py", raiz=tmp_path)

    partes = {parte for carpeta in listadas for parte in carpeta.split("/")}
    assert not partes & {".claude", ".venv", ".git", "node_modules", "worktrees", "lib"}
    # Control: sí listó las carpetas del código, hasta el fondo.
    assert {".", "compras", "compras/templates/compras"} <= set(listadas)


def test_lo_que_cada_guarda_no_cuenta_se_poda_por_nombre_o_desde_la_raiz(tmp_path, monkeypatch):
    for relativo in (
        "compras/views.py",
        "compras/migrations/0001.py",
        "presupuesto/models.py",
        "presupuesto/views/lista.py",
        "docs/presupuesto/guia.py",
    ):
        ruta = tmp_path / relativo
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text("", encoding="utf-8")
    listadas = _espia_de_scandir(monkeypatch, tmp_path)

    fuera = {"migrations", "/presupuesto"}
    assert _relativos(archivos("*.py", fuera, raiz=tmp_path), tmp_path) == [
        "compras/views.py",
        "docs/presupuesto/guia.py",
    ]
    # Se podan al bajar, sin listarlas; la que se llama igual en otro lado sí se lista.
    assert not {"compras/migrations", "presupuesto", "presupuesto/views"} & set(listadas)
    assert {"compras", "docs/presupuesto"} <= set(listadas)


def test_el_recorrido_del_repo_da_el_codigo_de_las_apps():
    revisados = _relativos(archivos("*.py"), RAIZ)

    assert {"compras/views.py", "presupuesto/models.py", "manage.py"} <= set(revisados)
    assert not [r for r in revisados if r.startswith((".claude/", ".venv/", ".git/"))]


# La raíz del repo como la calcula una guarda en `tests/`.
_LA_RAIZ_A_MANO = re.compile(r"Path\(__file__\)(\.resolve\(\))?\.(parent\.parent|parents\[1\])")


def _alias_de_la_raiz(arbol) -> set[str]:
    """`RAIZ` y los nombres del archivo que la guardan: `raiz = RAIZ`, `raiz = Path(RAIZ)` o un
    parámetro con `RAIZ` por omisión (`def escritos(raiz=RAIZ)`)."""
    alias = {"RAIZ"}
    while True:
        nuevos = set()
        for n in ast.walk(arbol):
            if isinstance(n, ast.Assign) and _es_la_raiz(n.value, alias):
                nuevos |= {t.id for t in n.targets if isinstance(t, ast.Name)}
            if isinstance(n, ast.arguments):
                posicionales = n.posonlyargs + n.args
                con_omision = posicionales[len(posicionales) - len(n.defaults) :]
                pares = [*zip(con_omision, n.defaults, strict=True)]
                pares += zip(n.kwonlyargs, n.kw_defaults, strict=True)
                nuevos |= {a.arg for a, omision in pares if _es_la_raiz(omision, alias)}
        if nuevos <= alias:
            return alias
        alias |= nuevos


def _es_la_raiz(nodo, alias: set[str]) -> bool:
    """`RAIZ` o un alias suyo, también dentro de `Path(…)` o `str(…)`, o la raíz calculada de
    nuevo con `Path(__file__)`."""
    if isinstance(nodo, ast.Name):
        return nodo.id in alias
    if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Name) and len(nodo.args) == 1:
        return nodo.func.id in {"Path", "str"} and _es_la_raiz(nodo.args[0], alias)
    return nodo is not None and _LA_RAIZ_A_MANO.fullmatch(ast.unparse(nodo)) is not None


def bajan_por_todo_el_repo(relativo: str, codigo: str) -> list[str]:
    """Las líneas de `relativo` que bajan por todo el repo por su cuenta: con `RAIZ.rglob(…)`,
    `RAIZ.glob("…**…")` o `RAIZ.walk()`, que enumeran lo oculto y `.venv` para descartarlo
    después, o con su propio `os.walk(RAIZ)` (también `os.walk(top=RAIZ)`), que repite la poda
    del recorrido común. La raíz es `RAIZ`, un alias suyo en el mismo archivo (asignado o como
    parámetro por omisión), cualquiera de ellos dentro de `Path(…)` o `str(…)`, o la raíz
    calculada de nuevo (`Path(__file__).resolve().parent.parent`).

    Es una red sobre la forma del código. No ve la raíz que llega de otro archivo
    (`recorrido.RAIZ`, una función que la devuelve), ni la que pasa por una cuenta
    (`RAIZ / "."`) o por un texto (`glob.glob(f"{RAIZ}/**", recursive=True)`), ni un `walk`
    importado sin `os.` (`from os import walk`)."""
    arbol = ast.parse(codigo)
    alias = _alias_de_la_raiz(arbol)
    hallados = []
    for nodo in ast.walk(arbol):
        if not (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute)):
            continue
        receptor, metodo = nodo.func.value, nodo.func.attr
        if metodo == "walk" and isinstance(receptor, ast.Name) and receptor.id == "os":
            top = nodo.args[:1] + [k.value for k in nodo.keywords if k.arg == "top"]
            if any(_es_la_raiz(t, alias) for t in top):
                hallados.append((nodo.lineno, "os.walk(RAIZ)"))
            continue
        patron = nodo.args[0] if nodo.args else None
        recursivo = metodo in {"rglob", "walk"} or (
            metodo == "glob" and isinstance(patron, ast.Constant) and "**" in str(patron.value)
        )
        if recursivo and _es_la_raiz(receptor, alias):
            hallados.append((nodo.lineno, f"RAIZ.{metodo}"))
    return [f"{relativo}:{linea}: {que}" for linea, que in sorted(hallados)]


def test_ninguna_guarda_baja_por_todo_el_repo():
    hallados = []
    for ruta in sorted((RAIZ / "tests").glob("*.py")):
        relativo = ruta.relative_to(RAIZ).as_posix()
        # El recorrido común es el único que baja (su `raiz` tiene `RAIZ` por omisión).
        if relativo != "tests/recorrido.py":
            hallados += bajan_por_todo_el_repo(relativo, ruta.read_text(encoding="utf-8"))

    assert hallados == [], "Recorre con tests.recorrido.archivos:\n" + "\n".join(hallados)


def test_la_guarda_ve_el_rglob_sobre_la_raiz_y_deja_pasar_el_de_una_app():
    codigo = """
for ruta in RAIZ.rglob("*.py"):
    pass
plantillas = sorted(RAIZ.glob("**/*.html"))
for archivo in sorted((RAIZ / app).rglob("*.py")):
    pass
for archivo in carpeta.rglob("templates/**/*.html"):
    pass
de_la_raiz = RAIZ.glob("*.py")
revisados = archivos("*.py", _FUERA)
for carpeta, subcarpetas, nombres in os.walk(RAIZ):
    pass
for carpeta, subcarpetas, nombres in os.walk(RAIZ / app):
    pass
"""
    assert bajan_por_todo_el_repo("tests/test_nueva.py", codigo) == [
        "tests/test_nueva.py:2: RAIZ.rglob",
        "tests/test_nueva.py:4: RAIZ.glob",
        "tests/test_nueva.py:11: os.walk(RAIZ)",
    ]


def test_la_guarda_ve_la_raiz_por_otro_camino():
    codigo = """
for carpeta, subcarpetas, nombres in RAIZ.walk():
    pass
for ruta in Path(RAIZ).rglob("*.py"):
    pass
for carpeta, subcarpetas, nombres in os.walk(str(RAIZ)):
    pass
for carpeta, subcarpetas, nombres in os.walk(top=RAIZ):
    pass
plantillas = RAIZ.glob("*/**/*.html")
BASE = Path(__file__).resolve().parent.parent
def escritos(raiz=RAIZ):
    return sorted(raiz.rglob("*.py")) + sorted(BASE.rglob("*.html"))
copia = raiz_del_repo = Path(RAIZ)
def plantillas(*, desde=copia):
    return os.walk(desde)
"""
    assert bajan_por_todo_el_repo("tests/test_nueva.py", codigo) == [
        "tests/test_nueva.py:2: RAIZ.walk",
        "tests/test_nueva.py:4: RAIZ.rglob",
        "tests/test_nueva.py:6: os.walk(RAIZ)",
        "tests/test_nueva.py:8: os.walk(RAIZ)",
        "tests/test_nueva.py:10: RAIZ.glob",
        "tests/test_nueva.py:13: RAIZ.rglob",
        "tests/test_nueva.py:13: RAIZ.rglob",
        "tests/test_nueva.py:16: os.walk(RAIZ)",
    ]

    # Control: lo que no es la raíz, aunque se le parezca, pasa.
    pasa = """
for carpeta, subcarpetas, nombres in (RAIZ / "compras").walk():
    pass
for carpeta, subcarpetas, nombres in os.walk(Path(__file__).parent):
    pass
AQUI = Path(__file__).resolve().parent
def escritos(raiz=AQUI, otra=None):
    return sorted(raiz.rglob("*.py")) + sorted(otra.rglob("*.py"))
de_la_raiz = Path(RAIZ).glob("*.py")
"""
    assert bajan_por_todo_el_repo("tests/test_nueva.py", pasa) == []

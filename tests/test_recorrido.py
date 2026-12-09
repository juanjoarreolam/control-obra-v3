"""El recorrido común de las guardas (`tests/recorrido.py`): no baja a las carpetas ocultas, a
`.venv` ni a `node_modules`, y ninguna guarda vuelve a bajar por todo el repo por su cuenta, con
`RAIZ.rglob` ni con su propio `os.walk(RAIZ)`."""

import ast
import os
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
    listadas = []
    listar = os.scandir

    def espia(carpeta="."):
        listadas.append(Path(carpeta).relative_to(tmp_path).as_posix())
        return listar(carpeta)

    monkeypatch.setattr(os, "scandir", espia)
    archivos("*.py", raiz=tmp_path)

    partes = {parte for carpeta in listadas for parte in carpeta.split("/")}
    assert not partes & {".claude", ".venv", ".git", "node_modules", "worktrees", "lib"}
    # Control: sí listó las carpetas del código, hasta el fondo.
    assert {".", "compras", "compras/templates/compras"} <= set(listadas)


def test_lo_que_cada_guarda_no_cuenta_se_poda_por_nombre_o_desde_la_raiz(tmp_path):
    for relativo in (
        "compras/views.py",
        "compras/migrations/0001.py",
        "presupuesto/models.py",
        "docs/presupuesto/guia.py",
    ):
        ruta = tmp_path / relativo
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text("", encoding="utf-8")

    fuera = {"migrations", "/presupuesto"}
    assert _relativos(archivos("*.py", fuera, raiz=tmp_path), tmp_path) == [
        "compras/views.py",
        "docs/presupuesto/guia.py",
    ]


def test_el_recorrido_del_repo_da_el_codigo_de_las_apps():
    revisados = _relativos(archivos("*.py"), RAIZ)

    assert {"compras/views.py", "presupuesto/models.py", "manage.py"} <= set(revisados)
    assert not [r for r in revisados if r.startswith((".claude/", ".venv/", ".git/"))]


def bajan_por_todo_el_repo(relativo: str, codigo: str) -> list[str]:
    """Las líneas de `relativo` que bajan por todo el repo por su cuenta: con `RAIZ.rglob(…)` o
    `RAIZ.glob("**…")`, que enumeran lo oculto y `.venv` para descartarlo después, o con su propio
    `os.walk(RAIZ)`, que repite la poda del recorrido común."""
    hallados = []
    for nodo in ast.walk(ast.parse(codigo)):
        if not (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute)):
            continue
        receptor, metodo = nodo.func.value, nodo.func.attr
        de_la_raiz = (
            bool(nodo.args) and isinstance(nodo.args[0], ast.Name) and nodo.args[0].id == "RAIZ"
        )
        if (
            metodo == "walk"
            and isinstance(receptor, ast.Name)
            and receptor.id == "os"
            and de_la_raiz
        ):
            hallados.append((nodo.lineno, "os.walk(RAIZ)"))
            continue
        recursivo = metodo == "rglob" or (
            metodo == "glob"
            and nodo.args
            and isinstance(nodo.args[0], ast.Constant)
            and str(nodo.args[0].value).startswith("**")
        )
        if recursivo and isinstance(receptor, ast.Name) and receptor.id == "RAIZ":
            hallados.append((nodo.lineno, f"RAIZ.{metodo}"))
    return [f"{relativo}:{linea}: {que}" for linea, que in sorted(hallados)]


def test_ninguna_guarda_baja_por_todo_el_repo():
    hallados = []
    for ruta in sorted((RAIZ / "tests").glob("*.py")):
        relativo = ruta.relative_to(RAIZ).as_posix()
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

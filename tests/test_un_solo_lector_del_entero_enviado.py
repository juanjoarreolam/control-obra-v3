"""El entero que manda el navegador (un pk en la dirección, en un campo o en el nombre de un campo)
lo lee `cuentas.enviados`: dígitos ASCII que quepan en un pk, o «no es». Cada vista conserva su
final con lo que no es (404, ignorarlo o rechazar con su mensaje). Las recetas sueltas daban error
500 (tarjeta 10 de la revisión de arquitectura del 9 dic 2026):

- `x.isdigit()` (o `isdecimal()`, `isnumeric()`) y luego `int(x)`: «²» es un dígito para
  `isdigit`, pero `int` no lo lee; e `int` no lee un número de más de 4,300 cifras.
- Un valor de `request.GET` o `request.POST` pasado crudo a `pk=`, a `pk__in=` (o a otro
  filtro por pk o por id) o a `get_object_or_404`: con «abc» el ORM lanza ValueError.

La guarda recorre el código de producción y poda al bajar: no entra a las carpetas ocultas
(`.claude` guarda los worktrees de los agentes; `.venv`, `.git`), a las pruebas ni a las
migraciones. Salta los paquetes sin Django (`cfdi`, `sat`, `SIN_DJANGO` de
`tests/arquitectura.py`): no pueden importar `cuentas` y no leen lo que manda el navegador."""

import ast
import functools
import os
import re
from pathlib import Path

from tests.arquitectura import SIN_DJANGO

RAIZ = Path(__file__).resolve().parent.parent
_FUERA = {"tests", "migrations", "node_modules", "staticfiles", *SIN_DJANGO}

PREGUNTA_SI_ES_DIGITO = "pregunta si son dígitos y luego int (usa cuentas.enviados.entero)"
PK_CRUDO = "filtra por pk con lo que mandó el navegador sin leerlo (usa cuentas.enviados.entero)"

_PREGUNTAS = {"isdigit", "isdecimal", "isnumeric"}
# Lo que deja el texto como lo mandó el navegador: leerlo del QueryDict o quitarle espacios.
_SIGUE_CRUDO = {"get", "getlist", "strip", "lstrip", "rstrip", "removeprefix", "removesuffix"}
_POR_PK = re.compile(r"(^|__|_)(pk|id)(__in)?$")
_BUSCAR_O_404 = {"get_object_or_404", "get_list_or_404"}


@functools.cache
def _archivos() -> tuple[Path, ...]:
    """El Python de producción. Las carpetas que no se revisan se podan al bajar: `.venv` y
    los worktrees de `.claude` tienen miles de archivos."""
    rutas = []
    for carpeta, subcarpetas, archivos in os.walk(RAIZ):
        subcarpetas[:] = sorted(c for c in subcarpetas if not c.startswith(".") and c not in _FUERA)
        rutas += [Path(carpeta) / nombre for nombre in sorted(archivos) if nombre.endswith(".py")]
    return tuple(rutas)


def _raiz(nodo) -> str | None:
    """El nombre del que sale una expresión: `texto` de `texto.strip()` o de `m[1]`."""
    while True:
        if isinstance(nodo, ast.Name):
            return nodo.id
        if isinstance(nodo, ast.Attribute | ast.Subscript):
            nodo = nodo.value
        elif isinstance(nodo, ast.Call):
            nodo = nodo.func
        else:
            return None


def _alcances(arbol) -> list:
    """El módulo y cada función: lo que guarda un nombre en una no vale en otra."""
    return [arbol] + [
        n for n in ast.walk(arbol) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
    ]


def _de_su_alcance(alcance):
    """Los nodos del alcance sin bajar a las funciones que define."""
    pendientes = list(ast.iter_child_nodes(alcance))
    while pendientes:
        nodo = pendientes.pop()
        yield nodo
        if not isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            pendientes += ast.iter_child_nodes(nodo)


def _llamada(nodo, nombre: str) -> bool:
    funcion = getattr(nodo, "func", None)
    return isinstance(nodo, ast.Call) and (
        (isinstance(funcion, ast.Name) and funcion.id == nombre)
        or (isinstance(funcion, ast.Attribute) and funcion.attr == nombre)
    )


def _preguntas_y_luego_int(arbol) -> set[int]:
    """Las preguntas de dígitos sobre un nombre que el archivo lee con `int`."""
    leidos = {_raiz(n.args[0]) for n in ast.walk(arbol) if _llamada(n, "int") and len(n.args) == 1}
    return {
        n.lineno
        for n in ast.walk(arbol)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr in _PREGUNTAS
        and _raiz(n.func.value) in leidos - {None}
    }


class _Crudos:
    """Las expresiones de una función que traen el texto del navegador tal cual lo mandó: un
    valor de `request.GET` o `request.POST` (con o sin espacios), o un nombre que lo guarda.
    Leído por otra llamada (`enviados.entero`, `int`, un formulario) ya no es crudo."""

    def __init__(self, alcance):
        self.nombres: set[str] = set()
        while True:
            antes = len(self.nombres)
            for nodo in _de_su_alcance(alcance):
                for destino, valor in _asignaciones(nodo):
                    if isinstance(destino, ast.Name) and self.es(valor):
                        self.nombres.add(destino.id)
            if len(self.nombres) == antes:
                return

    def es(self, nodo, propios=frozenset()) -> bool:
        if isinstance(nodo, ast.Attribute) and nodo.attr in ("GET", "POST"):
            return True
        if isinstance(nodo, ast.Name):
            return nodo.id in self.nombres or nodo.id in propios
        if isinstance(nodo, ast.Subscript):
            return self.es(nodo.value, propios)
        if isinstance(nodo, ast.Call):
            funcion = nodo.func
            return (
                isinstance(funcion, ast.Attribute)
                and funcion.attr in _SIGUE_CRUDO
                and self.es(funcion.value, propios)
            )
        if isinstance(nodo, ast.BoolOp):
            return any(self.es(v, propios) for v in nodo.values)
        if isinstance(nodo, ast.IfExp):
            return self.es(nodo.body, propios) or self.es(nodo.orelse, propios)
        if isinstance(nodo, ast.List | ast.Tuple | ast.Set):
            return any(self.es(e, propios) for e in nodo.elts)
        if isinstance(nodo, ast.ListComp | ast.SetComp | ast.GeneratorExp):
            de_lo_crudo = {
                n.id
                for g in nodo.generators
                if self.es(g.iter, propios)
                for n in ast.walk(g.target)
                if isinstance(n, ast.Name)
            }
            return bool(de_lo_crudo) and self.es(nodo.elt, propios | de_lo_crudo)
        return False


def _asignaciones(nodo):
    """(destino, valor) de una asignación, un `for` o un `:=`; las tuplas, par por par."""
    if isinstance(nodo, ast.Assign):
        pares = [(d, nodo.value) for d in nodo.targets]
    elif isinstance(nodo, ast.AnnAssign | ast.NamedExpr) and nodo.value is not None:
        pares = [(nodo.target, nodo.value)]
    elif isinstance(nodo, ast.For):
        pares = [(nodo.target, ast.List(elts=[nodo.iter]))]
    else:
        return []
    sueltos = []
    for destino, valor in pares:
        if isinstance(destino, ast.Tuple) and isinstance(valor, ast.Tuple):
            sueltos += zip(destino.elts, valor.elts, strict=False)
        else:
            sueltos.append((destino, valor))
    return sueltos


def _pk_crudo(alcance) -> set[int]:
    crudos = _Crudos(alcance)
    return {
        palabra.value.lineno
        for n in _de_su_alcance(alcance)
        if isinstance(n, ast.Call)
        for palabra in n.keywords
        if (
            any(_llamada(n, nombre) for nombre in _BUSCAR_O_404)
            or _POR_PK.search(palabra.arg or "")
        )
        and crudos.es(palabra.value)
    }


def recetas(relativo: str, codigo: str) -> list[str]:
    """Las líneas de `relativo` que leen a mano el entero que mandó el navegador."""
    arbol = ast.parse(codigo)
    encontradas = {(linea, PREGUNTA_SI_ES_DIGITO) for linea in _preguntas_y_luego_int(arbol)}
    for alcance in _alcances(arbol):
        encontradas |= {(linea, PK_CRUDO) for linea in _pk_crudo(alcance)}
    return [f"{relativo}:{linea}: {que}" for linea, que in sorted(encontradas)]


def test_ningun_archivo_lee_a_mano_el_entero_que_manda_el_navegador():
    encontradas = []
    for archivo in _archivos():
        relativo = archivo.relative_to(RAIZ).as_posix()
        encontradas += recetas(relativo, archivo.read_text(encoding="utf-8"))

    assert encontradas == [], "\n".join(encontradas)


def test_la_guarda_ve_isdigit_e_isdecimal_seguidos_de_int():
    codigo = """
def _lote(request, partida):
    pedido = request.GET.get("lote", "")
    if not pedido.isdigit():
        raise Http404
    return _lote_del_presupuesto(partida.presupuesto, int(pedido))

tipos = frozenset(int(t) for t in consulta.getlist("tipos") if t.isdecimal())

def leer(post):
    for nombre, texto in post.items():
        if texto.strip().isdecimal():
            tenia[nombre] = int(texto)

def _mostrados(datos):
    return {
        int(nombre.removeprefix("cantidad-"))
        for nombre in datos
        if nombre.removeprefix("cantidad-").isnumeric()
    }
"""
    assert recetas("avance/ejemplo.py", codigo) == [
        f"avance/ejemplo.py:4: {PREGUNTA_SI_ES_DIGITO}",
        f"avance/ejemplo.py:8: {PREGUNTA_SI_ES_DIGITO}",
        f"avance/ejemplo.py:12: {PREGUNTA_SI_ES_DIGITO}",
        f"avance/ejemplo.py:19: {PREGUNTA_SI_ES_DIGITO}",
    ]


def test_la_guarda_ve_lo_del_navegador_crudo_en_un_filtro_por_pk():
    codigo = """
def nuevo_pedido(request, obra_pk):
    proveedor = get_object_or_404(Proveedor, pk=request.GET.get("proveedor") or 0)
    elegido = Proveedor.objects.filter(pk=request.POST.get("proveedor") or 0).first()
    quitar = request.POST.get("quitar")
    por_quitar = get_object_or_404(RenglonDeConteo, pk=quitar, conteo=conteo) if quitar else None
    pks = [p for p in request.POST.getlist("lote") if p]
    elegidos = list(Lote.objects.filter(pk__in=pks))
    otro = get_object_or_404(Anticipo, contrato=request.POST["contrato"])
    datos = request.GET
    lote = Lote.objects.filter(obra__pk=datos.get("lote").strip()).first()
"""
    assert recetas("compras/ejemplo.py", codigo) == [
        f"compras/ejemplo.py:3: {PK_CRUDO}",
        f"compras/ejemplo.py:4: {PK_CRUDO}",
        f"compras/ejemplo.py:6: {PK_CRUDO}",
        f"compras/ejemplo.py:8: {PK_CRUDO}",
        f"compras/ejemplo.py:9: {PK_CRUDO}",
        f"compras/ejemplo.py:11: {PK_CRUDO}",
    ]


def test_el_uso_del_lector_no_pone_roja_la_guarda():
    codigo = """
from cuentas import enviados

def nuevo_pedido(request, obra_pk):
    proveedor = get_object_or_404(Proveedor, pk=enviados.entero(request.GET.get("proveedor")))
    pks = enviados.enteros(request.POST.getlist("lote"))
    elegidos = list(Lote.objects.filter(pk__in=pks))
    quitar = enviados.entero(request.POST.get("quitar"))
    por_quitar = get_object_or_404(RenglonDeConteo, pk=quitar) if quitar is not None else None
    form = Formulario(request.POST)
    if form.is_valid():
        obra = get_object_or_404(Obra, pk=form.cleaned_data["obra"])
    # Una pregunta de dígitos sin `int` no es la receta: no lee un pk.
    if codigo_postal.isdigit():
        return codigo_postal
    nombre = request.GET.get("nombre", "")
    return Proveedor.objects.filter(nombre=nombre, pk=obra_pk)

def _elegido(request, nombre, consulta):
    pk = enviados.entero(request.GET.get(nombre))
    return consulta.filter(pk=pk).first()

def salida(request, pk):
    # El `pk` de la ruta no es el que otra función leyó del navegador.
    return get_object_or_404(Salida, pk=pk)
"""
    assert recetas("compras/ejemplo.py", codigo) == []


def test_el_lector_de_cuentas_y_el_arbol_no_la_ponen_roja():
    revisados = {archivo.relative_to(RAIZ).as_posix() for archivo in _archivos()}
    lector = RAIZ / "cuentas" / "enviados.py"

    assert "cuentas/enviados.py" in revisados
    assert recetas("cuentas/enviados.py", lector.read_text(encoding="utf-8")) == []
    # Control: la guarda sí revisa las vistas que tuvieron la receta.
    assert {"avance/views.py", "compras/views_pedidos.py", "almacen/views_ajustes.py"} <= revisados
    assert not any("/tests/" in r or "/migrations/" in r for r in revisados)
    assert not any(r.split("/")[0] in SIN_DJANGO for r in revisados)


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
    # Control: sí bajó a las apps y encontró su código.
    assert {"avance", "compras", "cuentas"} <= set(visitadas)
    assert RAIZ / "avance" / "views.py" in revisados

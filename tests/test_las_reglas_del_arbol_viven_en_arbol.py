"""Las reglas del árbol del presupuesto viven una sola vez, sobre el árbol en memoria
(`presupuesto.versiones.Arbol`, spec #79, fase 5): qué partida contiene a otra, el lote de un
renglón (el agrupador del nivel de lotificación en su camino), la partida de la rama modelo que
cambia de lote y los niveles. Quien las necesita arma el `Arbol` (de una versión o del archivo
en revisión) y le pregunta; una copia que sube por los padres, que busca agrupadores de un nivel
o que contiene por rangos del preorden en SQL tarde o temprano responde otra cosa.

Lo que esta guarda busca fuera de `versiones.py` (y del formato del archivo de Opus, `opus/`,
que solo lo lee y valida):

- subir por los padres: leer `padre_id` o llamar a `.padre(...)`;
- los agrupadores de un nivel en SQL: un lookup sobre `nivel` (`filas__nivel=…`);
- contener por rangos del preorden en SQL: un lookup con rango sobre `orden` o `fin`;
- el lote de un renglón por su nivel: comparar el `.nivel` de un renglón con un nivel.

Lo permitido, con su porqué, está en `PERMITIDAS`. Mostrar el nivel (sangría, `nodo.nivel >=
1`) no es una regla. En el código; no en las pruebas ni en las migraciones."""

import ast
import itertools
import re
from pathlib import Path

from tests.arquitectura import CAPAS

RAIZ = Path(__file__).resolve().parent.parent
APPS = CAPAS
DONDE_VIVEN = {"presupuesto/versiones.py"}
DEL_FORMATO = "presupuesto/opus/"
PERMITIDAS = {
    # Escriben en la base el árbol del archivo que se publica (padre, orden, fin): no aplican
    # ninguna regla.
    ("presupuesto/publicacion.py", "_escribir_renglones"),
    ("presupuesto/publicacion.py", "_fines"),
    # La única copia en SQL de `Arbol.lotes`: `admite_cargos` responde para partidas de varios
    # presupuestos en una consulta (`Exists`), sin armar sus árboles.
    ("presupuesto/vigente.py", "_filas_de_lote"),
    # Las partidas de un tramo del preorden (y las que ocupan unos ancestros), para dárselas al
    # árbol, que es quien aplica la regla: a `Arbol.anidadas` sobre ese tramo
    # (`explosion_por_partida`) y a `Arbol.contenedora` y `Arbol.contenidas` sobre el renglón que
    # se abre (`partidas_alrededor`: las marcas del visor y la explosión de un renglón).
    ("presupuesto/vigente.py", "_partidas_entre"),
    # Nombra un concepto que es partida con el agrupador que guarda su renglón (`Renglon.padre`,
    # ADR 0018): lee un nombre, no sube por el árbol de una versión ni aplica ninguna regla. Lo
    # lee en sus dos partes (agrupador, lo propio), que `nombre` junta.
    ("presupuesto/models.py", "PartidaDeControl.partes_del_nombre"),
}
CON_RANGO = {"gt", "gte", "lt", "lte", "range"}
LOOKUP = re.compile(r"^[a-z_]+$")


def _por_un_lookup(lookup: str) -> str | None:
    if not LOOKUP.match(lookup):
        return None
    partes = lookup.split("__")
    if partes[-1] == "nivel" or "nivel" in partes[:-1]:
        return "agrupadores de un nivel en SQL"
    if any(a in ("orden", "fin") and b in CON_RANGO for a, b in itertools.pairwise(partes)):
        return "contención por rangos del preorden en SQL"
    return None


def _es_un_nivel(nodo: ast.AST) -> bool:
    """`nivel`, `self.nivel`, `presupuesto.nivel_de_lotificacion`…"""
    nombre = nodo.id if isinstance(nodo, ast.Name) else getattr(nodo, "attr", None)
    return nombre is not None and "nivel" in nombre


class _Buscador(ast.NodeVisitor):
    def __init__(self):
        self.funciones: list[str] = []
        self.clases: list[str | None] = []  # None: dentro de una función, no de la clase.
        self.encontradas: list[tuple[int, str, str]] = []  # (línea, función, qué)

    def _anotar(self, nodo: ast.AST, que: str):
        funcion = self.funciones[-1] if self.funciones else ""
        self.encontradas.append((nodo.lineno, funcion, que))

    def visit_ClassDef(self, nodo):
        self.clases.append(nodo.name)
        self.generic_visit(nodo)
        self.clases.pop()

    def visit_FunctionDef(self, nodo):
        # Un método se nombra con su clase («PartidaDeControl.partes_del_nombre»): no exime a
        # otro igual.
        clase = self.clases[-1] if self.clases else None
        self.funciones.append(nodo.name if clase is None else f"{clase}.{nodo.name}")
        self.clases.append(None)
        self.generic_visit(nodo)
        self.clases.pop()
        self.funciones.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Attribute(self, nodo):
        if nodo.attr == "padre_id" and isinstance(nodo.ctx, ast.Load):
            self._anotar(nodo, "sube por los padres")
        self.generic_visit(nodo)

    def visit_Call(self, nodo):
        if isinstance(nodo.func, ast.Attribute) and nodo.func.attr == "padre":
            self._anotar(nodo, "sube por los padres")
        for argumento in nodo.keywords:
            if argumento.arg and (que := _por_un_lookup(argumento.arg)):
                self._anotar(argumento.value, que)
        self.generic_visit(nodo)

    def visit_Constant(self, nodo):
        if (
            isinstance(nodo.value, str)
            and "__" in nodo.value
            and (que := _por_un_lookup(nodo.value))
        ):
            self._anotar(nodo, que)

    def visit_Compare(self, nodo):
        lados = [nodo.left, *nodo.comparators]
        de_un_renglon = [lado for lado in lados if getattr(lado, "attr", None) == "nivel"]
        if de_un_renglon and any(_es_un_nivel(lado) for lado in lados if lado not in de_un_renglon):
            self._anotar(nodo, "el lote de un renglón por su nivel")
        self.generic_visit(nodo)


def _encontradas(relativo: str, codigo: str) -> list[tuple[int, str, str]]:
    buscador = _Buscador()
    buscador.visit(ast.parse(codigo))
    return sorted(buscador.encontradas)


def reglas_fuera_de_arbol(relativo: str, codigo: str) -> list[str]:
    """Lo que el módulo `relativo` calcula del árbol por su cuenta, «archivo:línea: qué»."""
    return [
        f"{relativo}:{linea}: {que}"
        for linea, funcion, que in _encontradas(relativo, codigo)
        if (relativo, funcion) not in PERMITIDAS
    ]


def _modulos():
    for app in APPS:
        for archivo in sorted((RAIZ / app).rglob("*.py")):
            relativo = archivo.relative_to(RAIZ).as_posix()
            if "/tests/" in relativo or "/migrations/" in relativo:
                continue
            if relativo in DONDE_VIVEN or relativo.startswith(DEL_FORMATO):
                continue
            yield relativo, archivo.read_text(encoding="utf-8")


def test_las_reglas_del_arbol_solo_viven_en_arbol():
    encontradas = [
        e for relativo, codigo in _modulos() for e in reglas_fuera_de_arbol(relativo, codigo)
    ]

    assert encontradas == []


def test_lo_permitido_sigue_haciendo_falta():
    usadas = {
        (relativo, funcion)
        for relativo, codigo in _modulos()
        for _, funcion, _ in _encontradas(relativo, codigo)
    }

    assert PERMITIDAS - usadas == set()


def test_la_guarda_ve_las_copias_de_las_reglas_del_arbol():
    codigo = """
def lote_de(nodo, nivel):
    while nodo.padre_id is not None and nodo.nivel > nivel:
        nodo = arbol.padre(nodo)
    return nodo if nodo.nivel == nivel else None

def lotes(version, presupuesto):
    return Renglon.objects.filter(filas__version=version, filas__nivel=presupuesto.nivel)

def dentro(fila):
    return RenglonDeVersion.objects.filter(orden__gt=fila.orden, orden__lte=fila.fin)

def contenidas(fila):
    return PartidaDeControl.objects.filter(renglon__filas__fin__lte=fila.fin)
"""
    assert [e.split(": ", 1)[1] for e in reglas_fuera_de_arbol("compras/x.py", codigo)] == [
        "el lote de un renglón por su nivel",
        "sube por los padres",
        "sube por los padres",
        "el lote de un renglón por su nivel",
        "agrupadores de un nivel en SQL",
        "contención por rangos del preorden en SQL",
        "contención por rangos del preorden en SQL",
        "contención por rangos del preorden en SQL",
    ]


def test_la_guarda_deja_preguntar_al_arbol_y_mostrar_el_nivel():
    codigo = """
lote = arbol.lote_de(nodo, presupuesto.nivel_de_lotificacion)
anidadas = arbol.anidadas(partidas)
niveles = versiones.arbol_de(presupuesto.vigente).niveles()
opciones.append(Opcion(nodo, nodo.nivel - base, partida, motivo))
ancestros = [n for n in arbol.ancestros(partida.renglon_id) if n.nivel >= 1]
if nivel.nivel == propuesto:
    partes.append("propuesto")
filas = RenglonDeVersion.objects.filter(version=version).order_by("orden")
"""
    assert reglas_fuera_de_arbol("presupuesto/x.py", codigo) == []


def test_lo_permitido_a_un_metodo_no_exime_a_otro_del_mismo_nombre():
    codigo = """
class PartidaDeControl:
    @property
    def partes_del_nombre(self):
        return self.renglon.padre_id

class Lote:
    @property
    def partes_del_nombre(self):
        return self.renglon.padre_id
"""
    # Control: el de `PartidaDeControl` sí está permitido; el de `Lote`, con el mismo nombre, no.
    assert reglas_fuera_de_arbol("presupuesto/models.py", codigo) == [
        "presupuesto/models.py:10: sube por los padres"
    ]

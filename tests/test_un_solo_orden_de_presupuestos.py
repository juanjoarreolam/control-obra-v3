"""Los presupuestos de una obra se listan en un solo orden (spec #572): la vivienda antes que la
urbanización y, dentro de cada tipo, por nombre en orden natural. Quien los pinta, o recorre algo
presupuesto por presupuesto para pintarlo, los pide a `vigente.lista_de_presupuestos(obra)`, que
ya los trae en ese orden, agrupados y con si la obra trae los dos tipos; no ordena nada.
`vigente.presupuestos(obra)` sigue siendo la consulta, para quien cuenta, suma o filtra en la base
encadenándole algo que la resuelve ahí (`.count()`, `.values("vigente")` como subconsulta,
`.traen_los_dos_tipos()`).

La guarda lee el código de las apps y de `config` (no las pruebas, las migraciones ni los scripts)
y marca tres formas de listarlos por otro camino:

- usar `vigente.presupuestos(...)` sin resolverla en la base: recorrerla, guardarla en una
  variable, meterla en `list(...)` o pasarla como argumento (a `en_orden`, a `agrupados`), a secas
  o tras un método que la deja siendo una consulta de presupuestos (`.all()`, `.filter(...)`,
  `.exclude(...)`, `.select_related(...)`, `.iterator()`); y recorrer sus `.values(...)`. Cuenta
  con cualquier nombre: `from presupuesto import vigente as v`, `presupuesto.vigente.presupuestos`
  o `from presupuesto.vigente import presupuestos`. Dentro de `presupuesto/vigente.py` la llamada
  va sin prefijo, `presupuestos(obra)`; solo la lectura la usa a secas;
- encadenarle `.order_by(...)`, pegado o más adelante en la cadena: el orden natural no se le
  puede pedir a la base. Tampoco en la lectura ni en lo que solo suma;
- recorrer el modelo: `Presupuesto.objects.filter(obra=…)` (o `obra_id=`, `obra__pk=`,
  `Q(obra=…)`) o la relación inversa, `obra.presupuestos.filter(…)`, en un `for`, una
  comprensión, `list(...)`, `sorted(...)`, `en_orden(...)` o `agrupados(...)`, directo o guardado
  antes en una variable de la misma función. En una plantilla, `obra.presupuestos.all`.

Los recorridos de «solo suman» quedan fuera de la primera forma, uno por función anotada.

No ve un `sorted` a mano sobre una lista ya leída: eso lo vigila la prueba de orden de cada
pantalla. Tampoco sigue una consulta que sale de la función (devuelta, o pasada a otra)."""

import ast
import re
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

LA_LECTURA = ("presupuesto/vigente.py", "lista_de_presupuestos")

# Permanente. Las funciones (archivo, función) que recorren la consulta solo para sumar, cada una
# con qué suma: su orden no se ve. Cada una, un solo recorrido de la consulta a secas.
SOLO_SUMAN = {
    ("compras/saldo.py", "de_la_obra"): "suma la explosión de cada presupuesto por insumo",
    ("reportes/costo.py", "por_semana"): "junta los importes del % físico de toda la obra",
    ("reportes/costo.py", "_explosion"): "suma el importe explotado de toda la obra",
    ("reportes/costo.py", "_importe_de_opus"): "suma el importe de Opus de toda la obra",
}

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

SIN_ENCADENAR = (
    "recorre, guarda o pasa vigente.presupuestos sin resolverla en la base "
    "(pide vigente.lista_de_presupuestos)"
)
CON_ORDER_BY = "le encadena .order_by (el orden lo da vigente.lista_de_presupuestos)"
RECORRE_EL_MODELO = (
    "recorre Presupuesto.objects.filter(obra=…) o obra.presupuestos "
    "(pide vigente.lista_de_presupuestos)"
)

# Tras estos métodos la consulta sigue siendo una consulta de presupuestos: recorrerla, guardarla
# o pasarla después es listarla igual.
_SIGUE_SIENDO_LA_CONSULTA = {
    "alias",
    "all",
    "annotate",
    "defer",
    "distinct",
    "exclude",
    "filter",
    "iterator",
    "only",
    "order_by",
    "prefetch_related",
    "reverse",
    "select_for_update",
    "select_related",
    "using",
}
# Como subconsulta resuelven en la base; recorridos, listan.
_SOLO_VALORES = {"values", "values_list"}
# Recorren lo que reciben, o lo ordenan para listarlo.
_RECORREN = {"list", "tuple", "sorted", "set", "frozenset", "enumerate", "reversed", "iter"}
_ORDENAN = {"en_orden", "agrupados"}

_EN_PLANTILLA = re.compile(r"\.presupuestos\.all\b|\.presupuesto_set\b")


@dataclass(frozen=True)
class Uso:
    archivo: str
    funcion: str  # la función que lo contiene, la más interna; "" en el módulo
    linea: int
    forma: str

    def __str__(self) -> str:
        return f"{self.archivo}:{self.linea}: {self.forma}"


def _padres(arbol: ast.AST) -> dict[ast.AST, ast.AST]:
    return {hijo: nodo for nodo in ast.walk(arbol) for hijo in ast.iter_child_nodes(nodo)}


def _funcion(nodo: ast.AST, padres: dict[ast.AST, ast.AST]) -> str:
    while (nodo := padres.get(nodo)) is not None:
        if isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef):
            return nodo.name
    return ""


def _nombres_de_la_consulta(arbol: ast.AST, archivo: str) -> tuple[set[str], set[str]]:
    """Con qué nombres conoce el archivo a `presupuesto.vigente` (el módulo) y a su función
    `presupuestos`, según sus imports. «vigente» cuenta siempre."""
    modulos, funciones = {"vigente"}, set()
    if archivo == LA_LECTURA[0]:
        funciones.add("presupuestos")
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.ImportFrom) and nodo.module == "presupuesto":
            modulos |= {a.asname or a.name for a in nodo.names if a.name == "vigente"}
        elif isinstance(nodo, ast.ImportFrom) and nodo.module == "presupuesto.vigente":
            funciones |= {a.asname or a.name for a in nodo.names if a.name == "presupuestos"}
        elif isinstance(nodo, ast.Import):
            modulos |= {
                a.asname for a in nodo.names if a.name == "presupuesto.vigente" and a.asname
            }
    return modulos, funciones


def _es_la_consulta(llamada: ast.Call, modulos: set[str], funciones: set[str]) -> bool:
    """`vigente.presupuestos(...)`, con el nombre que el archivo le dé al módulo o a la función."""
    funcion = llamada.func
    if isinstance(funcion, ast.Name):
        return funcion.id in funciones
    if not (isinstance(funcion, ast.Attribute) and funcion.attr == "presupuestos"):
        return False
    modulo = funcion.value
    if isinstance(modulo, ast.Name):
        return modulo.id in modulos
    return (  # `presupuesto.vigente.presupuestos(...)`
        isinstance(modulo, ast.Attribute)
        and modulo.attr == "vigente"
        and isinstance(modulo.value, ast.Name)
        and modulo.value.id == "presupuesto"
    )


def _cadena(nodo: ast.AST, padres: dict[ast.AST, ast.AST]) -> tuple[ast.AST, list[str]]:
    """Lo que se le encadena a `nodo`: la expresión entera, hasta el último método o atributo, y
    sus nombres en orden (`x.filter(…).count()` -> `["filter", "count"]`)."""
    nombres = []
    while isinstance(atributo := padres.get(nodo), ast.Attribute) and atributo.value is nodo:
        nombres.append(atributo.attr)
        llamada = padres.get(atributo)
        if not (isinstance(llamada, ast.Call) and llamada.func is atributo):
            return atributo, nombres
        nodo = llamada
    return nodo, nombres


def _se_recorre(expresion: ast.AST, padres: dict[ast.AST, ast.AST]) -> bool:
    """Si la expresión se recorre para listarla: es lo que recorre un `for` o una comprensión,
    va con `*`, o es argumento de `list`, `sorted`… o de `en_orden` o `agrupados`."""
    padre = padres.get(expresion)
    if isinstance(padre, ast.For | ast.AsyncFor | ast.comprehension):
        return padre.iter is expresion
    if isinstance(padre, ast.Starred | ast.YieldFrom):
        return True
    if isinstance(padre, ast.Call) and expresion in padre.args:
        funcion = padre.func
        nombre = funcion.attr if isinstance(funcion, ast.Attribute) else getattr(funcion, "id", "")
        return nombre in _RECORREN | _ORDENAN
    return False


def _sigue_siendo_consulta(nombres: list[str]) -> bool:
    return all(nombre in _SIGUE_SIENDO_LA_CONSULTA | _SOLO_VALORES for nombre in nombres)


def _filtra_por_obra(llamada: ast.Call) -> bool:
    """Si el `.filter(...)` pide la obra: `obra=`, `obra_id=`, `obra__pk=` o un `Q` con eso."""
    claves = list(llamada.keywords)
    for argumento in llamada.args:
        if isinstance(argumento, ast.Call):
            claves += argumento.keywords
    return any(
        clave.arg and (clave.arg == "obra" or clave.arg.startswith("obra_")) for clave in claves
    )


def _lista_el_modelo(expresion: ast.AST) -> bool:
    """Si la expresión es una consulta de los presupuestos de una obra por el modelo:
    `Presupuesto.objects.filter(obra=…)` (también `models.Presupuesto`, y con más métodos antes o
    después) o la relación inversa de la obra, `obra.presupuestos.filter(…)`."""
    por_obra, nombres = False, []
    while isinstance(expresion, ast.Call) and isinstance(expresion.func, ast.Attribute):
        metodo = expresion.func
        nombres.append(metodo.attr)
        por_obra = por_obra or (metodo.attr == "filter" and _filtra_por_obra(expresion))
        expresion = metodo.value
    if not (nombres and isinstance(expresion, ast.Attribute) and _sigue_siendo_consulta(nombres)):
        return False
    if expresion.attr == "presupuestos":  # la relación inversa: `nombres[-1]` es su primer método
        return nombres[-1] in _SIGUE_SIENDO_LA_CONSULTA
    modelo = expresion.value
    return (
        por_obra
        and expresion.attr == "objects"
        and getattr(modelo, "id", getattr(modelo, "attr", "")) == "Presupuesto"
    )


def _variable(expresion: ast.AST, padres: dict[ast.AST, ast.AST]) -> str | None:
    """El nombre de la variable en la que se guarda la expresión, si se guarda en una."""
    padre = padres.get(expresion)
    if isinstance(padre, ast.Assign) and len(padre.targets) == 1:
        destino = padre.targets[0]
    elif isinstance(padre, ast.AnnAssign | ast.NamedExpr) and padre.value is expresion:
        destino = padre.target
    else:
        return None
    return destino.id if isinstance(destino, ast.Name) else None


def _se_recorre_despues(
    variable: str, guardada: ast.AST, arbol: ast.AST, padres: dict[ast.AST, ast.AST]
) -> bool:
    """Si la variable se recorre en la misma función en la que se guardó, a secas o tras métodos
    que la dejan siendo una consulta."""
    funcion = _funcion(guardada, padres)
    for nodo in ast.walk(arbol):
        suya = isinstance(nodo, ast.Name) and nodo.id == variable
        if suya and isinstance(nodo.ctx, ast.Load) and _funcion(nodo, padres) == funcion:
            extremo, nombres = _cadena(nodo, padres)
            if _sigue_siendo_consulta(nombres) and _se_recorre(extremo, padres):
                return True
    return False


def _forma_de_usar_la_consulta(
    llamada: ast.Call, archivo: str, padres: dict[ast.AST, ast.AST]
) -> str | None:
    extremo, nombres = _cadena(llamada, padres)
    if "order_by" in nombres:
        return CON_ORDER_BY
    resuelven = [nombre for nombre in nombres if nombre not in _SIGUE_SIENDO_LA_CONSULTA]
    if not resuelven:  # sigue siendo la consulta de presupuestos: se recorre, se guarda o se pasa
        en_la_lectura = (archivo, _funcion(llamada, padres)) == LA_LECTURA
        return None if en_la_lectura and not nombres else SIN_ENCADENAR
    if _sigue_siendo_consulta(nombres) and _se_recorre(extremo, padres):
        return SIN_ENCADENAR  # recorre sus `.values(...)`
    return None


def usos(archivo: str, codigo: str) -> list[Uso]:
    """Los usos de `codigo` (de `archivo`, relativo a la raíz) que listan presupuestos de una obra
    por otro camino que la lectura, sin descontar los de «solo suman»."""
    arbol = ast.parse(codigo)
    padres = _padres(arbol)
    modulos, funciones = _nombres_de_la_consulta(arbol, archivo)
    hallados = []
    for nodo in ast.walk(arbol):
        if not isinstance(nodo, ast.Call):
            continue
        funcion = _funcion(nodo, padres)
        if _es_la_consulta(nodo, modulos, funciones):
            if forma := _forma_de_usar_la_consulta(nodo, archivo, padres):
                hallados.append(Uso(archivo, funcion, nodo.lineno, forma))
        elif _cadena(nodo, padres)[0] is nodo and _lista_el_modelo(nodo):
            # La cadena entera (nadie le encadena más): recorrida aquí o, guardada, después.
            variable = _variable(nodo, padres)
            if _se_recorre(nodo, padres) or (
                variable and _se_recorre_despues(variable, nodo, arbol, padres)
            ):
                hallados.append(Uso(archivo, funcion, nodo.lineno, RECORRE_EL_MODELO))
    return sorted(hallados, key=lambda uso: uso.linea)


def en_plantilla(html: str) -> list[int]:
    """Los renglones de una plantilla que recorren los presupuestos de la obra por la relación
    inversa (`obra.presupuestos.all`), sin pasar por la lectura."""
    return [
        numero
        for numero, renglon in enumerate(html.splitlines(), start=1)
        if _EN_PLANTILLA.search(renglon)
    ]


def _archivos(patron: str):
    for ruta in sorted(RAIZ.rglob(patron)):
        relativo = ruta.relative_to(RAIZ)
        if not _FUERA.intersection(relativo.parts):
            yield relativo.as_posix(), ruta.read_text(encoding="utf-8")


def _del_repo() -> list[Uso]:
    hallados = []
    for archivo, codigo in _archivos("*.py"):
        hallados += usos(archivo, codigo)
    return hallados


def reclamados(hallados: list[Uso]) -> list[str]:
    """Lo que la guarda reclama de esos usos: todos menos, en cada función de «solo suman», su
    único recorrido de la consulta. Un segundo recorrido en la misma función, o un `.order_by`,
    se reclaman, con lo que la función tiene anotado."""
    ya_exenta, dichos = set(), []
    for uso in hallados:
        anotada = (uso.archivo, uso.funcion)
        if anotada not in SOLO_SUMAN:
            dichos.append(str(uso))
        elif uso.forma == SIN_ENCADENAR and anotada not in ya_exenta:
            ya_exenta.add(anotada)
        else:
            dichos.append(f"{uso} [«solo suman» le anota un recorrido: {SOLO_SUMAN[anotada]}]")
    return dichos


def test_ningun_presupuesto_se_lista_por_otro_camino_que_la_lectura():
    hallados = reclamados(_del_repo())
    assert not hallados, "Lista los presupuestos con vigente.lista_de_presupuestos:\n" + (
        "\n".join(hallados)
    )


def test_ninguna_plantilla_recorre_los_presupuestos_de_la_obra_por_su_relacion():
    hallados = [
        f"{archivo}:{renglon}"
        for archivo, html in _archivos("*.html")
        for renglon in en_plantilla(html)
    ]
    assert not hallados, "Pasa a la plantilla vigente.lista_de_presupuestos:\n" + "\n".join(
        hallados
    )


def test_cada_entrada_de_solo_suman_corresponde_a_un_uso_que_la_guarda_marcaria():
    """Una entrada que ya no hace falta pone roja la guarda: la lista no se queda con nombres
    viejos."""
    marcados = {(uso.archivo, uso.funcion) for uso in _del_repo() if uso.forma == SIN_ENCADENAR}

    sobran = {anotada: porque for anotada, porque in SOLO_SUMAN.items() if anotada not in marcados}
    assert sobran == {}, "Ya no recorren la consulta: quítalas de SOLO_SUMAN"


def test_la_lectura_vive_donde_la_guarda_la_busca():
    archivo, funcion = LA_LECTURA
    assert f"def {funcion}(" in (RAIZ / archivo).read_text(encoding="utf-8")


def test_la_guarda_marca_cada_forma_de_listar_por_otro_camino():
    codigo = """
def pantalla(obra):
    for p in vigente.presupuestos(obra):
        pass
    todos = list(vigente.presupuestos(obra))
    en_orden = tipo_de_presupuesto.en_orden(vigente.presupuestos(obra))
    por_nombre = vigente.presupuestos(obra).order_by("nombre", "pk")
    for p in Presupuesto.objects.filter(obra=obra, vigente__isnull=False):
        pass
"""
    assert [str(uso) for uso in usos("compras/ejemplo.py", codigo)] == [
        f"compras/ejemplo.py:3: {SIN_ENCADENAR}",
        f"compras/ejemplo.py:5: {SIN_ENCADENAR}",
        f"compras/ejemplo.py:6: {SIN_ENCADENAR}",
        f"compras/ejemplo.py:7: {CON_ORDER_BY}",
        f"compras/ejemplo.py:8: {RECORRE_EL_MODELO}",
    ]


def test_la_guarda_ve_la_consulta_guardada_y_pasada_y_el_modelo_en_una_comprension():
    codigo = """
def pantalla(obra):
    consulta = vigente.presupuestos(obra)
    filas = _secciones(vigente.presupuestos(obra), con_importe=True)
    nombres = [p.nombre for p in Presupuesto.objects.filter(obra=obra).exclude(pk=1)]
"""
    assert [(uso.linea, uso.funcion, uso.forma) for uso in usos("compras/ejemplo.py", codigo)] == [
        (3, "pantalla", SIN_ENCADENAR),
        (4, "pantalla", SIN_ENCADENAR),
        (5, "pantalla", RECORRE_EL_MODELO),
    ]


def _formas(codigo: str, archivo: str = "compras/ejemplo.py") -> list[tuple[int, str]]:
    return [(uso.linea, uso.forma) for uso in usos(archivo, codigo)]


def test_la_guarda_sigue_la_cadena_tras_un_metodo_que_la_deja_siendo_consulta():
    codigo = """
def pantalla(obra):
    for p in vigente.presupuestos(obra).all():
        pass
    for p in vigente.presupuestos(obra).filter(nivel_de_lotificacion=2):
        pass
    sin_uno = sorted(vigente.presupuestos(obra).exclude(pk=1), key=lambda p: p.nombre)
    con_obra = list(vigente.presupuestos(obra).select_related("obra"))
    uno_por_uno = vigente.presupuestos(obra).iterator()
    nombres = [n for n in vigente.presupuestos(obra).values_list("nombre", flat=True)]
    filtrada = vigente.presupuestos(obra).filter(pk=1).order_by("nombre")
    por_valor = vigente.presupuestos(obra).values("nombre").order_by("nombre")
"""
    assert _formas(codigo) == [
        (3, SIN_ENCADENAR),
        (5, SIN_ENCADENAR),
        (7, SIN_ENCADENAR),
        (8, SIN_ENCADENAR),
        (9, SIN_ENCADENAR),
        (10, SIN_ENCADENAR),
        (11, CON_ORDER_BY),
        (12, CON_ORDER_BY),
    ]


def test_la_guarda_conoce_la_consulta_con_el_nombre_que_le_de_el_archivo():
    con_alias = """
from presupuesto import vigente as v

def pantalla(obra):
    for p in v.presupuestos(obra):
        pass
"""
    la_funcion = """
from presupuesto.vigente import presupuestos as los_vigentes

def pantalla(obra):
    for p in los_vigentes(obra):
        pass
"""
    el_modulo = """
import presupuesto.vigente
import presupuesto.vigente as pv

def pantalla(obra):
    for p in presupuesto.vigente.presupuestos(obra):
        pass
    todos = list(pv.presupuestos(obra))
"""
    assert _formas(con_alias) == [(5, SIN_ENCADENAR)]
    assert _formas(la_funcion) == [(5, SIN_ENCADENAR)]
    assert _formas(el_modulo) == [(6, SIN_ENCADENAR), (8, SIN_ENCADENAR)]


def test_la_guarda_ve_el_modelo_recorrido_sin_for_guardado_o_por_la_relacion_inversa():
    codigo = """
def pantalla(obra):
    todos = list(Presupuesto.objects.filter(obra=obra, vigente__isnull=False))
    suyos = Presupuesto.objects.filter(obra=obra)
    for p in suyos:
        pass
    otros = models.Presupuesto.objects.filter(obra_id=obra.pk)
    nombres = [p.nombre for p in otros.exclude(pk=1)]
    for p in Presupuesto.objects.filter(obra__pk=obra.pk):
        pass
    for p in Presupuesto.objects.filter(Q(obra=obra)):
        pass
    for p in Presupuesto.objects.exclude(pk=1).filter(obra=obra):
        pass
    for p in obra.presupuestos.filter(vigente__isnull=False):
        pass
    en_grupos = tipo_de_presupuesto.agrupados(obra.presupuestos.all())
"""
    assert _formas(codigo) == [
        (3, RECORRE_EL_MODELO),
        (4, RECORRE_EL_MODELO),
        (7, RECORRE_EL_MODELO),
        (9, RECORRE_EL_MODELO),
        (11, RECORRE_EL_MODELO),
        (13, RECORRE_EL_MODELO),
        (15, RECORRE_EL_MODELO),
        (17, RECORRE_EL_MODELO),
    ]


def test_la_guarda_deja_pasar_lo_que_cuenta_suma_o_filtra_en_la_base_y_la_lectura():
    codigo = """
def pantalla(obra, alcance, publicados):
    versiones = vigente.presupuestos(obra).values("vigente")
    insumos = Insumo.objects.filter(version__in=vigente.presupuestos(obra).values("vigente"))
    cuantos = vigente.presupuestos(obra).count()
    de_vivienda = vigente.presupuestos(obra).filter(nivel_de_lotificacion=2).exists()
    los_dos = vigente.presupuestos(obra).traen_los_dos_tipos()
    for p in vigente.lista_de_presupuestos(obra).en_orden:
        pass
    otros = Presupuesto.objects.filter(obra=obra, vigente__isnull=False)
    otros = otros.exclude(pk=1)
    usados = Insumo.objects.filter(version__in=otros.values("vigente"))
    repetido = Presupuesto.objects.filter(obra=obra, nombre="x").exists()
    elegido = Presupuesto.objects.filter(obra=obra, pk=1).first()
    for p in Presupuesto.objects.filter(pk__in=[1, 2]):
        pass
    for pk in alcance.presupuestos:
        pass
    for p in publicados.presupuestos.values():
        pass


def presupuestos(obra):
    return Presupuesto.objects.filter(obra=obra, vigente__isnull=False).select_related("vigente")
"""
    assert usos("compras/ejemplo.py", codigo) == []


def test_en_vigente_la_llamada_sin_prefijo_cuenta_fuera_de_la_lectura():
    codigo = """
def lista_de_presupuestos(obra):
    return ListaDePresupuestos(en_orden(presupuestos(obra)))


def sin_salario_base(obra):
    vigentes = list(presupuestos(obra))
    if presupuestos(obra).traen_los_dos_tipos():
        pass
"""
    assert [str(uso) for uso in usos("presupuesto/vigente.py", codigo)] == [
        f"presupuesto/vigente.py:7: {SIN_ENCADENAR}"
    ]
    # Fuera de `vigente.py`, `presupuestos(...)` a secas es otra función: no cuenta.
    assert usos("compras/ejemplo.py", codigo) == []


def test_la_lectura_solo_usa_la_consulta_a_secas():
    codigo = """
def lista_de_presupuestos(obra):
    por_nombre = list(presupuestos(obra).order_by("nombre"))
    filtrados = list(presupuestos(obra).filter(pk=1))
    return ListaDePresupuestos(en_orden(presupuestos(obra)))
"""
    assert _formas(codigo, "presupuesto/vigente.py") == [(3, CON_ORDER_BY), (4, SIN_ENCADENAR)]


def test_solo_suman_exenta_un_recorrido_de_la_consulta_por_funcion_y_nada_mas():
    (anotada, porque), *_ = SOLO_SUMAN.items()
    archivo, funcion = anotada
    codigo = f"""
def {funcion}(obra):
    for p in vigente.presupuestos(obra):
        total += p.importe
    listados = list(vigente.presupuestos(obra))
    for p in vigente.presupuestos(obra).order_by("nombre"):
        pass
    for p in Presupuesto.objects.filter(obra=obra):
        pass


def otra(obra):
    for p in vigente.presupuestos(obra):
        pass
"""
    de_mas = f" [«solo suman» le anota un recorrido: {porque}]"
    assert reclamados(usos(archivo, codigo)) == [
        f"{archivo}:5: {SIN_ENCADENAR}{de_mas}",
        f"{archivo}:6: {CON_ORDER_BY}{de_mas}",
        f"{archivo}:8: {RECORRE_EL_MODELO}{de_mas}",
        f"{archivo}:13: {SIN_ENCADENAR}",
    ]
    # El control: con su único recorrido, la función anotada no se reclama.
    solo_suma = f"""
def {funcion}(obra):
    for p in vigente.presupuestos(obra):
        total += p.importe
"""
    assert [uso.forma for uso in usos(archivo, solo_suma)] == [SIN_ENCADENAR]
    assert reclamados(usos(archivo, solo_suma)) == []


def test_la_guarda_ve_la_relacion_inversa_en_una_plantilla():
    plantilla = """<ul>
  {% for presupuesto in obra.presupuestos.all %}<li>{{ presupuesto.nombre }}</li>{% endfor %}
  {% for presupuesto in presupuestos %}<li>{{ presupuesto.nombre }}</li>{% endfor %}
  {% for grupo in lista.agrupados %}{{ grupo.etiqueta }}{% endfor %}
  {{ obra.presupuesto_set.count }}
</ul>"""
    assert en_plantilla(plantilla) == [2, 5]

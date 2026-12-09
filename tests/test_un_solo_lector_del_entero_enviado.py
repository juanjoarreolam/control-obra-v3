"""El entero que manda el navegador (un pk en la dirección, en un campo o en el nombre de un campo)
lo lee `cuentas.enviados`: dígitos ASCII que quepan en un pk, o «no es». Cada vista conserva su
final con lo que no es (404, ignorarlo o rechazar con su mensaje). Las recetas sueltas daban error
500 (tarjeta 10 de la revisión de arquitectura del 9 dic 2026):

- `x.isdigit()` (o `isdecimal()`, `isnumeric()`) y luego `int(x)`: «²» es un dígito para
  `isdigit`, pero `int` no lo lee; e `int` no lee un número de más de 4,300 cifras.
- `int(…)` sobre un valor de `request.GET` o `request.POST`: con «abc» lanza ValueError.
- El grupo de dígitos de una expresión regular leído con `int` (`int(m[1])`): con más de 4,300
  cifras lanza ValueError.
- Un valor de `request.GET` o `request.POST` pasado crudo a `pk=`, a `pk__in=` (o a otro
  filtro por pk o por id), a `get_object_or_404` o a `in_bulk`: con «abc» el ORM lanza ValueError.

Es una red sobre la forma del código, no un analizador de flujo. Sigue lo crudo por los nombres de
cada función (también tras `strip`, `partition`, `items()` o `str(…)`) y un paso más: hasta el
parámetro de la función del mismo archivo que lo recibe. No ve:

- lo crudo que llega de otro archivo (el `data` de un formulario, el `post` que una vista le pasa
  a otro module) o por un método (`self._leer(crudo)`): ahí solo ve la pregunta de dígitos y el
  grupo de la expresión regular;
- el filtro por una llave foránea sin `_id` (`filter(obra=crudo)`): por su nombre no se distingue
  del de un campo de texto (`nombre=crudo`);
- `int` sobre lo crudo dentro de un `try` que atrapa ValueError, en la vista misma: no da error
  500, y así se lee lo que no es un pk (el tamaño de un archivo). Al lector privado, la función
  que recibe lo crudo y lo lee con `int`, sí lo ve, con `try` o sin él;
- lo que pasa por un atributo, por un diccionario o por una llamada que no es de las de
  `_SIGUE_CRUDO` (`enumerate`, `zip`, `sorted`), ni lo crudo que usa una función definida dentro
  de la que lo leyó;
- el grupo de la expresión regular pasado a `pk=` o a otra función: solo `int` sobre él, en su
  función.

La guarda recorre el código de producción con el recorrido común de las guardas
(`tests/recorrido.py`), que poda al bajar: no entra a las carpetas ocultas (`.claude` guarda los
worktrees de los agentes; `.venv`, `.git`), a las pruebas ni a las migraciones. En los paquetes sin
Django (`cfdi`, `sat`, `SIN_DJANGO` de `tests/arquitectura.py`), que no leen lo que manda el
navegador ni pueden importar `cuentas`, solo busca la pregunta de dígitos seguida de `int` (el
`NumParcialidad` de un XML tiraba la subida de facturas con 4,301 cifras), y su mensaje no manda
al lector."""

import ast
import functools
import os
import re
from pathlib import Path

from tests.arquitectura import SIN_DJANGO
from tests.recorrido import archivos

RAIZ = Path(__file__).resolve().parent.parent
_FUERA = {"tests", "migrations", "node_modules", "staticfiles"}

PREGUNTA_SI_ES_DIGITO = "pregunta si son dígitos y luego int (usa cuentas.enviados.entero)"
PREGUNTA_SIN_CUENTAS = (
    "pregunta si son dígitos y luego int: «²» pasa la pregunta e int no lee más de 4,300 cifras "
    "(pide dígitos ASCII con un tope de largo, como cfdi/lector.py)"
)
INT_DE_LO_CRUDO = "lee con int lo que mandó el navegador (usa cuentas.enviados.entero)"
INT_DEL_GRUPO = "lee con int el grupo de una expresión regular (usa cuentas.enviados.entero)"
PK_CRUDO = "filtra por pk con lo que mandó el navegador sin leerlo (usa cuentas.enviados.entero)"

_PREGUNTAS = {"isdigit", "isdecimal", "isnumeric"}
# Lo que deja el texto como lo mandó el navegador: leerlo del QueryDict, quitarle espacios o
# partirlo.
_SIGUE_CRUDO = {
    *("get", "getlist", "items", "keys", "values", "lists", "dict", "copy"),
    *("strip", "lstrip", "rstrip", "removeprefix", "removesuffix"),
    *("partition", "rpartition", "split", "rsplit"),
}
_BUSCAN = {"fullmatch", "match", "search", "finditer"}  # los de una expresión regular
_POR_PK = re.compile(r"(^|__|_)(pk|id)(__in)?$")
_BUSCAR_O_404 = {"get_object_or_404", "get_list_or_404"}
_FUNCION = ast.FunctionDef | ast.AsyncFunctionDef


@functools.cache
def _archivos() -> tuple[Path, ...]:
    """El Python de producción: lo oculto lo poda el recorrido común; `_FUERA`, lo que esta
    guarda no revisa."""
    return tuple(archivos("*.py", _FUERA))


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
    return [arbol] + [n for n in ast.walk(arbol) if isinstance(n, _FUNCION)]


@functools.cache
def _de_su_alcance(alcance) -> tuple:
    """Los nodos del alcance sin bajar a las funciones que define (a una lambda sí). Cada regla
    los vuelve a pedir: se guardan mientras se revisa el archivo y `recetas` los suelta."""
    suyos, pendientes = [], list(ast.iter_child_nodes(alcance))
    while pendientes:
        nodo = pendientes.pop()
        suyos.append(nodo)
        if not isinstance(nodo, _FUNCION):
            pendientes += ast.iter_child_nodes(nodo)
    return tuple(suyos)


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


class _SinLeer:
    """Las expresiones de una función que traen un texto tal cual salió de su origen (lo que
    `es_origen` reconoce: un valor de `request.GET` o `request.POST`, o el grupo de una
    expresión regular), con o sin espacios, entero o en partes, y los nombres que lo guardan.
    Leído por otra llamada (`enviados.entero`, `int`, un formulario) ya no lo es."""

    def __init__(self, alcance, es_origen, recibidos=()):
        self.es_origen = es_origen
        self.recibidos = frozenset(recibidos)  # los parámetros que lo reciben de quien llama
        self.nombres: set[str] = set(recibidos)
        while True:
            antes = len(self.nombres)
            for nodo in _de_su_alcance(alcance):
                for destino, valor in _asignaciones(nodo):
                    if self.es(valor):
                        self.nombres |= _nombres(destino)
            if len(self.nombres) == antes:
                return

    def es(self, nodo, propios=frozenset()) -> bool:
        if self.es_origen(nodo):
            return True
        if isinstance(nodo, ast.Name):
            return nodo.id in self.nombres or nodo.id in propios
        if isinstance(nodo, ast.Subscript):
            return self.es(nodo.value, propios)
        if isinstance(nodo, ast.Call):
            funcion = nodo.func
            if isinstance(funcion, ast.Name):
                return funcion.id == "str" and any(self.es(a, propios) for a in nodo.args)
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
    """(destino, valor) de una asignación, un `for` (también el de una lista por comprensión) o
    un `:=`; las tuplas, par por par."""
    if isinstance(nodo, ast.Assign):
        pares = [(d, nodo.value) for d in nodo.targets]
    elif isinstance(nodo, ast.AnnAssign | ast.NamedExpr) and nodo.value is not None:
        pares = [(nodo.target, nodo.value)]
    elif isinstance(nodo, ast.For | ast.comprehension):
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


def _nombres(destino) -> set[str]:
    """Los nombres que guarda un destino: `lote` y `resto` de `lote, _, resto = …`."""
    return {
        n.id for n in ast.walk(destino) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
    }


def _del_navegador(nodo) -> bool:
    return isinstance(nodo, ast.Attribute) and nodo.attr in ("GET", "POST")


def _busca(nodo) -> bool:
    """¿La expresión busca con una expresión regular? `_OTRA.fullmatch(valor)`, o
    `map(_CAMPO.fullmatch, datos)`."""
    return any(isinstance(n, ast.Attribute) and n.attr in _BUSCAN for n in ast.walk(nodo))


def _es_grupo_de(alcance):
    """La pregunta «¿es el grupo de lo que halló una expresión regular?» (`m[1]`,
    `m["pk"]`, `m.group(1)`) para las expresiones de `alcance`."""
    hallados = {
        nombre
        for nodo in _de_su_alcance(alcance)
        for destino, valor in _asignaciones(nodo)
        if _busca(valor)
        for nombre in _nombres(destino)
    }

    def es_grupo(nodo) -> bool:
        if isinstance(nodo, ast.Subscript):
            de = nodo.value
        elif _llamada(nodo, "group") and isinstance(nodo.func, ast.Attribute):
            de = nodo.func.value
        else:
            return False
        if isinstance(de, ast.Name):
            return de.id in hallados
        return isinstance(de, ast.Call) and _busca(de.func)

    return es_grupo


def _crudos(arbol) -> dict:
    """Lo crudo de cada alcance del archivo. Cuenta también el parámetro de una función que lo
    recibe de otra del mismo archivo que la llama por su nombre (`_de(request.GET.get("lote"))` o
    `_leer(request.POST)`): un paso por llamada, hasta que no aparece ninguno más."""
    alcances = _alcances(arbol)
    funciones = {funcion.name: funcion for funcion in alcances[1:]}
    reciben: dict = {alcance: set() for alcance in alcances}
    while True:
        crudos = {a: _SinLeer(a, _del_navegador, reciben[a]) for a in alcances}
        antes = sum(map(len, reciben.values()))
        for alcance in alcances:
            for n in _de_su_alcance(alcance):
                funcion = isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id
                if funcion not in funciones:
                    continue
                firma = funciones[funcion].args
                en_orden = [p.arg for p in firma.posonlyargs + firma.args]
                con_nombre = {*en_orden, *(p.arg for p in firma.kwonlyargs)}
                reciben[funciones[funcion]] |= {
                    parametro
                    for parametro, valor in [
                        *zip(en_orden, n.args, strict=False),
                        *((k.arg, k.value) for k in n.keywords if k.arg in con_nombre),
                    ]
                    if crudos[alcance].es(valor)
                }
        if sum(map(len, reciben.values())) == antes:
            return crudos


def _con_red(alcance) -> set[int]:
    """Los nodos dentro de un `try` que atrapa ValueError: ahí `int` no da error 500."""
    atrapados = {"ValueError", "Exception", None}
    return {
        id(n)
        for intento in _de_su_alcance(alcance)
        if isinstance(intento, ast.Try)
        and any(
            getattr(tipo, "id", None) in atrapados
            for red in intento.handlers
            for tipo in (red.type.elts if isinstance(red.type, ast.Tuple) else [red.type])
        )
        for parte in intento.body
        for n in ast.walk(parte)
    }


def _a_int(alcance, sin_leer: _SinLeer) -> set[int]:
    """Las líneas que leen con `int` un texto sin leer. Dentro de un `try` que atrapa ValueError
    no da error 500 y se deja (el tamaño de un archivo no es un pk), salvo en la función que
    recibe el texto como parámetro: esa es otro lector del entero, y el lector es uno solo."""
    con_red = _con_red(alcance)
    return {
        n.lineno
        for n in _de_su_alcance(alcance)
        if _llamada(n, "int")
        and n.args
        and sin_leer.es(n.args[0])
        and (id(n) not in con_red or _raiz(n.args[0]) in sin_leer.recibidos)
    }


def _a_un_pk(alcance, crudos: _SinLeer) -> set[int]:
    """Las líneas que pasan lo crudo a un filtro por pk o por id, a `get_object_or_404` o a
    `in_bulk`."""
    lineas = set()
    for n in _de_su_alcance(alcance):
        if not isinstance(n, ast.Call):
            continue
        busca = any(_llamada(n, nombre) for nombre in _BUSCAR_O_404)
        con_nombre = []
        for palabra in n.keywords:
            if palabra.arg is None and isinstance(palabra.value, ast.Dict):  # **{"pk": crudo}
                con_nombre += [
                    (llave.value, valor)
                    for llave, valor in zip(palabra.value.keys, palabra.value.values, strict=True)
                    if isinstance(llave, ast.Constant)
                ]
            else:
                con_nombre.append((palabra.arg, palabra.value))
        candidatos = [v for nombre, v in con_nombre if busca or _POR_PK.search(str(nombre or ""))]
        if busca:
            candidatos += n.args[1:]
        if _llamada(n, "in_bulk"):
            candidatos += n.args[:1] + [v for nombre, v in con_nombre if nombre == "id_list"]
        lineas |= {c.lineno for c in candidatos if crudos.es(c)}
    return lineas


def recetas(relativo: str, codigo: str) -> list[str]:
    """Las líneas de `relativo` que leen a mano el entero que mandó el navegador."""
    arbol = ast.parse(codigo)
    if relativo.split("/")[0] in SIN_DJANGO:
        # No leen lo que manda el navegador ni pueden importar `cuentas`: de las recetas, solo
        # la pregunta de dígitos (un dato de un XML), con un mensaje que no manda al lector.
        preguntas = sorted(_preguntas_y_luego_int(arbol))
        return [f"{relativo}:{linea}: {PREGUNTA_SIN_CUENTAS}" for linea in preguntas]
    encontradas = {(linea, PREGUNTA_SI_ES_DIGITO) for linea in _preguntas_y_luego_int(arbol)}
    try:
        for alcance, crudos in _crudos(arbol).items():
            grupos = _SinLeer(alcance, _es_grupo_de(alcance))
            encontradas |= {(linea, PK_CRUDO) for linea in _a_un_pk(alcance, crudos)}
            encontradas |= {(linea, INT_DE_LO_CRUDO) for linea in _a_int(alcance, crudos)}
            encontradas |= {(linea, INT_DEL_GRUPO) for linea in _a_int(alcance, grupos)}
    finally:
        _de_su_alcance.cache_clear()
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
        # La misma receta se ve dos veces cuando el texto sale de `request`: la pregunta y el int.
        f"avance/ejemplo.py:6: {INT_DE_LO_CRUDO}",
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


def test_la_guarda_ve_int_sobre_lo_crudo_del_navegador():
    codigo = """
def ligar(request, pk):
    pedido = Pedido.objects.filter(pk=int(request.POST.get("pedido"))).first()
    crudo = request.GET.get("lote", "")
    limpio = crudo.strip()
    if limpio.isdigit():
        return int(crudo)
    return [int(p) for p in request.POST.getlist("lote")]

def _version(request):
    return _entero(request.GET.get("version"), 1)

def _entero(valor, si_no):
    # Un lector privado: con su try no da error 500, pero el lector es uno solo.
    try:
        return int(valor)
    except (TypeError, ValueError):
        return si_no
"""
    assert recetas("compras/ejemplo.py", codigo) == [
        f"compras/ejemplo.py:3: {INT_DE_LO_CRUDO}",
        f"compras/ejemplo.py:7: {INT_DE_LO_CRUDO}",
        f"compras/ejemplo.py:8: {INT_DE_LO_CRUDO}",
        f"compras/ejemplo.py:16: {INT_DE_LO_CRUDO}",
    ]

    legitimo = """
def ligar(request, pk):
    pedido = Pedido.objects.filter(pk=enviados.entero(request.POST.get("pedido"))).first()
    paginas = int(total / 20)
    return int(form.cleaned_data["cantidad"]) + _entero(pedido.folio, 1) + int(pk)

def _entero(valor, si_no):
    # No recibe lo crudo del navegador: no es un lector de lo que mandó.
    try:
        return int(valor)
    except (TypeError, ValueError):
        return si_no

def subida(request):
    # En la vista, dentro de un try que atrapa ValueError, no da error 500: el tamaño de un
    # archivo no es un pk y se lee ahí mismo.
    try:
        tamano = int(request.POST.get("tamano", ""))
    except ValueError:
        tamano = 0
"""
    assert recetas("compras/ejemplo.py", legitimo) == []


def test_la_guarda_ve_el_grupo_de_una_expresion_regular_leido_con_int():
    codigo = """
_OTRA = re.compile(r"(\\d+)-(\\d+)")

def _otras(request):
    pares = []
    for valor in request.POST.getlist("otra"):
        if m := _OTRA.fullmatch(valor):
            pares.append((int(m[1]), int(m[2])))
    return pares

def insumo_del_campo(nombre):
    m = _CAMPO_DE_CELDA.fullmatch(nombre)
    return int(m[1]) if m else None

def _enviados(data):
    return [int(m[1]) for m in map(_CAMPO_DE_CANTIDAD.fullmatch, data) if m]

def del_campo(cls, nombre):
    hallado = _LUGAR.fullmatch(nombre)
    de_lote = hallado["de_lote"]
    return cls(articulo=int(hallado["articulo"]), lote=int(de_lote))

def tenia(post):
    return {int(m.group("pk")): v for n, v in post.items() if (m := _TENIA.fullmatch(n))}

def directo(nombre):
    return int(re.match(r"tenia-([0-9]+)", nombre)[1])
"""
    assert recetas("compras/ejemplo.py", codigo) == [
        f"compras/ejemplo.py:8: {INT_DEL_GRUPO}",
        f"compras/ejemplo.py:13: {INT_DEL_GRUPO}",
        f"compras/ejemplo.py:16: {INT_DEL_GRUPO}",
        f"compras/ejemplo.py:21: {INT_DEL_GRUPO}",
        f"compras/ejemplo.py:24: {INT_DEL_GRUPO}",
        f"compras/ejemplo.py:27: {INT_DEL_GRUPO}",
    ]

    legitimo = """
def insumo_del_campo(nombre):
    m = _CAMPO_DE_CELDA.fullmatch(nombre)
    return enviados.entero(m[1]) if m else None

def _enviados(data):
    return enviados.enteros(m[1] for m in map(_CAMPO_DE_CANTIDAD.fullmatch, data) if m)

def nivel(nombre):
    # El grupo sin int no lee un entero, e int de otra cosa no lee un grupo.
    m = _NIVEL.search(nombre)
    return (f"N{m.group(1)}", int(m.start() / 2), int(nombre[0]))
"""
    assert recetas("compras/ejemplo.py", legitimo) == []


def test_la_guarda_ve_lo_crudo_posicional_en_in_bulk_y_en_get_object_or_404():
    codigo = """
def _insumos_elegidos(request):
    return Insumo.objects.in_bulk(request.GET.getlist("insumo"))

def planos(request, obra):
    pks = [p for p in request.POST.getlist("plano") if p]
    por_pk = Plano.objects.filter(obra=obra).in_bulk(id_list=pks)
    return get_object_or_404(Lote, request.GET["lote"])
"""
    assert recetas("compras/ejemplo.py", codigo) == [
        f"compras/ejemplo.py:3: {PK_CRUDO}",
        f"compras/ejemplo.py:7: {PK_CRUDO}",
        f"compras/ejemplo.py:8: {PK_CRUDO}",
    ]

    legitimo = """
def _insumos_elegidos(request, obra):
    por_pk = Insumo.objects.in_bulk(enviados.enteros(request.GET.getlist("insumo")))
    pks = enviados.enteros(request.POST.getlist("plano"))
    planos = Plano.objects.filter(obra=obra).in_bulk(pks, field_name="pk")
    return get_object_or_404(Lote, Q(obra=obra), pk=pks[0])
"""
    assert recetas("compras/ejemplo.py", legitimo) == []


def test_la_guarda_sigue_lo_crudo_por_los_nombres_y_hasta_las_funciones_del_archivo():
    codigo = """
def leer(request):
    for nombre, valor in request.POST.items():
        Lote.objects.filter(pk=valor)
        Partida.objects.filter(pk=nombre.removeprefix("tenia-"))
    lote, _, resto = request.POST.get("clave", "").partition("|")
    Lote.objects.get(pk=lote)
    Lote.objects.filter(pk=str(request.GET.get("lote")))
    Lote.objects.filter(**{"pk": request.GET.get("lote")})
    enviado = request.GET.dict()
    Lote.objects.exclude(obra_id=enviado["obra"])
    return _de(Lote, request.GET.get("lote")), _del_envio(datos=request.POST)

elegir = lambda request: Lote.objects.get(pk=request.GET["lote"])

def _de(modelo, pk):
    return modelo.objects.filter(pk=pk).first()

def _del_envio(*, datos):
    return Lote.objects.filter(pk__in=datos.getlist("lote"))
"""
    assert recetas("compras/ejemplo.py", codigo) == [
        f"compras/ejemplo.py:{linea}: {PK_CRUDO}" for linea in (4, 5, 7, 8, 9, 11, 14, 17, 20)
    ]

    legitimo = """
def leer(request, pk):
    for nombre, valor in request.POST.items():
        Lote.objects.filter(pk=enviados.entero(valor), nombre=nombre)
    return _de(Lote, pk), _de(Lote, enviados.entero(request.GET.get("lote")))

def _de(modelo, pk):
    return modelo.objects.filter(pk=pk).first()
"""
    assert recetas("compras/ejemplo.py", legitimo) == []


def test_lo_que_la_guarda_deja_pasar_a_sabiendas():
    """Lo que el docstring dice que no ve. Si un día lo ve, esta prueba avisa para corregirlo."""
    codigo = """
def vista(request):
    try:
        lote = Lote.objects.filter(pk=int(request.GET.get("lote"))).first()
    except ValueError:
        lote = None
    return Lote.objects.filter(obra=request.GET.get("obra"))

class Formulario:
    def __init__(self, data):
        self.lote = Lote.objects.filter(pk=data.get("lote")).first()
"""
    assert recetas("compras/ejemplo.py", codigo) == []


def test_en_los_paquetes_sin_django_solo_busca_la_pregunta_de_digitos_y_no_manda_a_cuentas():
    codigo = """
def _documento_pagado(nodo):
    parcialidad = _texto(nodo, "NumParcialidad")
    if not parcialidad.isdecimal():
        raise CfdiRechazado("no es un número")
    return int(parcialidad)
"""
    assert recetas("cfdi/ejemplo.py", codigo) == [f"cfdi/ejemplo.py:4: {PREGUNTA_SIN_CUENTAS}"]
    assert recetas("sat/ejemplo.py", codigo) == [f"sat/ejemplo.py:4: {PREGUNTA_SIN_CUENTAS}"]
    assert "cuentas" not in PREGUNTA_SIN_CUENTAS
    # En una app, la misma receta manda al lector de `cuentas`.
    assert recetas("compras/ejemplo.py", codigo) == [
        f"compras/ejemplo.py:4: {PREGUNTA_SI_ES_DIGITO}"
    ]

    legitimo = """
_ENTERO = re.compile(r"[0-9]{1,18}")
_ESPERA = re.compile(r"en (\\d+) minutos")

def _documento_pagado(nodo):
    parcialidad = _texto(nodo, "NumParcialidad")
    if not _ENTERO.fullmatch(parcialidad):
        raise CfdiRechazado("no es un número")
    return int(parcialidad)

def _espera(respuesta_del_sat):
    # No es lo que mandó el navegador: aquí el grupo de una expresión regular no se marca.
    m = _ESPERA.search(respuesta_del_sat)
    return int(m[1]) if m else 0
"""
    assert recetas("cfdi/ejemplo.py", legitimo) == []
    # Control: en una app, ese grupo leído con int sí se marca.
    assert recetas("compras/ejemplo.py", legitimo) == [f"compras/ejemplo.py:14: {INT_DEL_GRUPO}"]


def test_el_lector_de_cuentas_y_el_arbol_no_la_ponen_roja():
    revisados = {archivo.relative_to(RAIZ).as_posix() for archivo in _archivos()}
    lector = RAIZ / "cuentas" / "enviados.py"

    assert "cuentas/enviados.py" in revisados
    assert recetas("cuentas/enviados.py", lector.read_text(encoding="utf-8")) == []
    # Control: la guarda sí revisa las vistas que tuvieron la receta.
    assert {"avance/views.py", "compras/views_pedidos.py", "almacen/views_ajustes.py"} <= revisados
    assert not any("/tests/" in r or "/migrations/" in r for r in revisados)
    # También los paquetes sin Django, por la pregunta de dígitos.
    assert {"cfdi/lector.py", "sat/descarga.py"} <= revisados


def test_la_guarda_no_entra_a_las_carpetas_que_no_revisa(monkeypatch):
    """`.venv` y los worktrees de `.claude` traen miles de archivos: se podan al bajar, no se
    enumeran para descartarlos después."""
    visitadas = []
    caminar = os.walk

    def espia(raiz):
        for carpeta, subcarpetas, nombres in caminar(raiz):
            visitadas.append(Path(carpeta).relative_to(RAIZ).as_posix())
            yield carpeta, subcarpetas, nombres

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

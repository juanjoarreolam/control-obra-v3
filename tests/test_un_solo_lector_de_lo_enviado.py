"""El entero que manda el navegador (un pk en la dirección, en un campo o en el nombre de un campo)
lo lee `cuentas.enviados`: dígitos ASCII que quepan en un pk, o «no es». El texto, la fecha y el
decimal se leen ahí mismo. Cada vista conserva su final con lo que no es (404, ignorarlo o rechazar
con su mensaje). Lo que la guarda no deja escribir suelto, y por qué:

- `x.isdigit()` (o `isdecimal()`, `isnumeric()`) y luego `int(x)`: «²» es un dígito para
  `isdigit`, pero `int` no lo lee; e `int` no lee un número de más de 4,300 cifras.
- `int(…)` sobre un valor de `request.GET` o `request.POST`: con «abc» lanza ValueError.
- El grupo de dígitos de una expresión regular leído con `int` (`int(m[1])`): con más de 4,300
  cifras lanza ValueError.
- Un valor de `request.GET` o `request.POST` pasado crudo a `pk=`, a `pk__in=` (o a otro
  filtro por pk o por id), a `get_object_or_404` o a `in_bulk`: con «abc» el ORM lanza ValueError.
- Una fecha leída con `fromisoformat` o `strptime`, también dentro de un `try`: acepta años en que
  no se puede calcular la semana anterior ni el mes siguiente.
- `Decimal(…)`, también dentro de un `try`: acepta NaN, Infinity y lo que no cabe en la columna.
- Un texto crudo en un filtro de texto (`…__icontains=`, `…__iexact=`), o un campo de texto libre
  (`_DE_TEXTO`: la búsqueda, el motivo, el nombre…) leído sin `enviados.texto`: la base no busca ni
  guarda el carácter nulo.

Es una red sobre la forma del código, no un analizador de flujo. Sigue lo crudo por los nombres de
cada función (también tras `strip`, `partition`, `replace`, `items()` o `str(…)`) y un paso más:
hasta el parámetro de la función del mismo archivo que lo recibe, también por `map`. No ve:

- lo crudo que llega de otro archivo (el `data` de un formulario, el `post` que una vista le pasa
  a otro module) o por un método (`self._leer(crudo)`): ahí solo ve la pregunta de dígitos y el
  grupo de la expresión regular;
- el filtro por una llave foránea sin `_id` (`filter(obra=crudo)`, también en `get_object_or_404`):
  por su nombre no se distingue del de un campo de texto (`clave=crudo`);
- un texto libre que viene en un campo con otro nombre (`donde`, la `etiqueta` de una partida) o
  con uno que en otra pantalla es un pk (`insumo`, la clave de una línea del pedido), y no llega
  crudo a un filtro de texto: no se distingue de una opción que la vista compara con las suyas. Lo
  vigila la prueba de su pantalla, `<app>/tests/test_lo_que_manda_el_navegador.py`;
- `int` sobre lo crudo dentro de un `try` que atrapa ValueError, en la vista misma: no da error
  500, y así se lee lo que no es un pk (el tamaño de un archivo). Al lector privado, la función
  que recibe lo crudo y lo lee con `int`, sí lo ve, con `try` o sin él;
- lo que pasa por un atributo, por un diccionario o por una llamada que no es de las de
  `_SIGUE_CRUDO` (`enumerate`, `zip`, `sorted`), ni lo crudo que usa una función definida dentro
  de la que lo leyó;
- el grupo de la expresión regular pasado a `pk=` o a otra función: solo `int` sobre él, en su
  función.

Lo que marca y no da error 500, y la salida en cada caso:

- un campo de texto que termina en `_id` (`folio_fiscal_id=crudo`): por su nombre es un filtro por
  id; el mensaje dice qué argumento vio;
- `int` sobre el grupo de una expresión regular que no busca en lo que mandó el navegador (en las
  apps; en `cfdi` y `sat` no se busca): `cuentas.enviados.entero` lee también un entero que no es
  un pk.

La pregunta de dígitos se casa con `int` dentro de la misma función, como lo demás: una función
que pregunta `isdigit` y otra que lee con `int` un parámetro del mismo nombre no son la receta.

La guarda recorre el código de producción con el recorrido común de las guardas
(`tests/recorrido.py`), que poda al bajar: no entra a las carpetas ocultas (`.claude` guarda los
worktrees de los agentes; `.venv`, `.git`), a las pruebas ni a las migraciones. En los paquetes sin
Django (`cfdi`, `sat`, `SIN_DJANGO` de `tests/arquitectura.py`), que no leen lo que manda el
navegador ni pueden importar `cuentas`, solo busca la pregunta de dígitos seguida de `int` (el
`NumParcialidad` de un XML tiraba la subida de facturas con 4,301 cifras), y su mensaje no manda
al lector."""

import ast
import functools
import re
from pathlib import Path

from tests.arquitectura import SIN_DJANGO
from tests.recorrido import archivos

RAIZ = Path(__file__).resolve().parent.parent
_FUERA = {"tests", "migrations", "staticfiles"}

USA_EL_LECTOR = "usa cuentas.enviados.entero"
SIN_CUENTAS = "pide dígitos ASCII con un tope de largo, como cfdi/lector.py"
INT_DE_LO_CRUDO = (
    f"lee con int lo que mandó el navegador: con «abc» lanza ValueError ({USA_EL_LECTOR})"
)
INT_DEL_GRUPO = (
    "lee con int el grupo de una expresión regular: con más de 4,300 cifras lanza ValueError "
    f"({USA_EL_LECTOR})"
)


FECHA_DE_LO_CRUDO = (
    "lee por su cuenta una fecha que mandó el navegador: los años 1 y 9999 pasan y no tienen "
    "semana anterior ni mes siguiente (usa cuentas.enviados.fecha)"
)
DECIMAL_DE_LO_CRUDO = (
    "lee con Decimal lo que mandó el navegador: NaN, Infinity y lo que no cabe en la columna pasan "
    "(usa cuentas.enviados.decimal)"
)


def texto_crudo(donde: str) -> str:
    return (
        f"toma de {donde} el texto que mandó el navegador sin leerlo: la base no acepta el "
        "carácter nulo (usa cuentas.enviados.texto)"
    )


def pregunta_y_luego_int(metodo: str, nombre: str, salida: str = USA_EL_LECTOR) -> str:
    return (
        f"pregunta {nombre}.{metodo}() y luego lee {nombre} con int: «²» pasa la pregunta e int no "
        f"lo lee, ni más de 4,300 cifras ({salida})"
    )


def pk_crudo(donde: str) -> str:
    return (
        f"pasa a {donde} lo que mandó el navegador sin leerlo: con «abc» el ORM lanza ValueError "
        f"({USA_EL_LECTOR})"
    )


_PREGUNTAS = {"isdigit", "isdecimal", "isnumeric"}
# Lo que deja el texto como lo mandó el navegador: leerlo del QueryDict, quitarle espacios o
# partirlo.
_SIGUE_CRUDO = {
    *("get", "getlist", "items", "keys", "values", "lists", "dict", "copy"),
    *("strip", "lstrip", "rstrip", "removeprefix", "removesuffix", "replace"),
    *("partition", "rpartition", "split", "rsplit"),
}
_COMO_LLEGO = {"str", "sin_coma_de_miles"}  # las funciones que tampoco lo leen
_LEEN_FECHAS = ("fromisoformat", "strptime")
_DE_UN_CAMPO = ("get", "getlist")
# Los campos de texto libre: la búsqueda, los motivos, los nombres y lo que se escribe de un lote.
_DE_TEXTO = {
    *("q", "motivo", "comentario", "descripcion", "nombre", "sku"),
    *("orientacion", "orientacion_del_lote", "agregar_vivienda", "nueva_manzana", "nueva_etapa"),
}
_POR_TEXTO = re.compile(r"__i?(contains|startswith|endswith|exact|regex)$")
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


def _preguntas_y_luego_int(alcance) -> set[tuple[int, str, str]]:
    """Las preguntas de dígitos (línea, método y nombre) sobre un nombre que la misma función lee
    con `int`."""
    nodos = _de_su_alcance(alcance)
    leidos = {_raiz(n.args[0]) for n in nodos if _llamada(n, "int") and len(n.args) == 1} - {None}
    return {
        (n.lineno, n.func.attr, nombre)
        for n in nodos
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr in _PREGUNTAS
        and (nombre := _raiz(n.func.value)) in leidos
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
                return funcion.id in _COMO_LLEGO and any(self.es(a, propios) for a in nodo.args)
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
    recibe de otra del mismo archivo que la llama por su nombre (`_de(request.GET.get("lote"))`,
    `_leer(request.POST)` o `map(_de, request.GET.getlist("lote"))`): un paso por llamada, hasta
    que no aparece ninguno más."""
    alcances = _alcances(arbol)
    funciones = {funcion.name: funcion for funcion in alcances[1:]}
    reciben: dict = {alcance: set() for alcance in alcances}
    while True:
        crudos = {a: _SinLeer(a, _del_navegador, reciben[a]) for a in alcances}
        antes = sum(map(len, reciben.values()))
        for alcance in alcances:
            for n in _de_su_alcance(alcance):
                funcion = isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id
                mandados = n.args if funcion else []
                if funcion == "map" and mandados and isinstance(mandados[0], ast.Name):
                    funcion, mandados = mandados[0].id, mandados[1:]
                if funcion not in funciones:
                    continue
                firma = funciones[funcion].args
                en_orden = [p.arg for p in firma.posonlyargs + firma.args]
                con_nombre = {*en_orden, *(p.arg for p in firma.kwonlyargs)}
                reciben[funciones[funcion]] |= {
                    parametro
                    for parametro, valor in [
                        *zip(en_orden, mandados, strict=False),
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


def _a_un_pk(alcance, crudos: _SinLeer) -> set[tuple[int, str]]:
    """Las líneas que pasan lo crudo a un filtro por pk o por id (`pk=`, `obra_id=`,
    `pk__in=`), en lugar de uno a `get_object_or_404` o a `in_bulk`, con dónde lo pasan."""
    hallados = set()
    for n in _de_su_alcance(alcance):
        if not isinstance(n, ast.Call):
            continue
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
        candidatos = [(f"{k}=", v) for k, v in con_nombre if _POR_PK.search(str(k or ""))]
        candidatos += [(k, v) for k in _BUSCAR_O_404 if _llamada(n, k) for v in n.args[1:]]
        if _llamada(n, "in_bulk"):
            lista = n.args[:1] + [v for k, v in con_nombre if k == "id_list"]
            candidatos += [("in_bulk", v) for v in lista]
        hallados |= {(c.lineno, donde) for donde, c in candidatos if crudos.es(c)}
    return hallados


def _leido_con(alcance, crudos: _SinLeer, *lectores: str) -> set[int]:
    """Las líneas que pasan lo crudo a uno de esos lectores, solo o dentro de una `f""`
    (`f"{mes}-01"`), con `try` o sin él: lo que aceptan de más no lanza nada ahí."""
    return {
        n.lineno
        for n in _de_su_alcance(alcance)
        if any(_llamada(n, lector) for lector in lectores)
        for argumento in n.args
        for parte in (argumento.values if isinstance(argumento, ast.JoinedStr) else [argumento])
        if crudos.es(parte.value if isinstance(parte, ast.FormattedValue) else parte)
    }


def _texto_sin_leer(alcance, crudos: _SinLeer) -> set[tuple[int, str]]:
    """Las líneas que pasan lo crudo a un filtro de texto (`nombre__icontains=`) o que leen un
    campo de texto libre (`_DE_TEXTO`, también `motivo-<pk>`) fuera de `enviados.texto`, con de
    dónde lo toman."""
    nodos = _de_su_alcance(alcance)
    leidos = {
        id(dentro)
        for n in nodos
        if _llamada(n, "texto") or (_llamada(n, "map") and _raiz(n.args[0]) == "enviados")
        for argumento in n.args
        for dentro in ast.walk(argumento)
    }
    hallados = set()
    for n in nodos:
        if isinstance(n, ast.Call):
            hallados |= {
                (k.value.lineno, f"{k.arg}=")
                for k in n.keywords
                if _POR_TEXTO.search(k.arg or "") and crudos.es(k.value)
            }
        if id(n) in leidos:
            continue
        if isinstance(n, ast.Subscript):
            de, llave = n.value, n.slice
        elif isinstance(n, ast.Call) and n.args and getattr(n.func, "attr", "") in _DE_UN_CAMPO:
            de, llave = n.func.value, n.args[0]
        else:
            continue
        if isinstance(llave, ast.JoinedStr):
            llave = llave.values[0]
        campo = llave.value if isinstance(llave, ast.Constant) else None
        if isinstance(campo, str) and campo.split("-")[0] in _DE_TEXTO and crudos.es(de):
            hallados.add((n.lineno, f"«{campo}»"))
    return hallados


def recetas(relativo: str, codigo: str) -> list[str]:
    """Las líneas de `relativo` que leen a mano lo que mandó el navegador."""
    arbol = ast.parse(codigo)
    # Los paquetes sin Django no leen lo que manda el navegador ni pueden importar `cuentas`: de
    # las recetas, solo la pregunta de dígitos (un dato de un XML), con una salida sin el lector.
    sin_django = relativo.split("/")[0] in SIN_DJANGO
    salida = SIN_CUENTAS if sin_django else USA_EL_LECTOR
    encontradas = set()
    try:
        for alcance in _alcances(arbol):
            preguntas = _preguntas_y_luego_int(alcance)
            encontradas |= {(ln, pregunta_y_luego_int(m, n, salida)) for ln, m, n in preguntas}
        for alcance, crudos in () if sin_django else _crudos(arbol).items():
            grupos = _SinLeer(alcance, _es_grupo_de(alcance))
            encontradas |= {(linea, pk_crudo(donde)) for linea, donde in _a_un_pk(alcance, crudos)}
            encontradas |= {(linea, INT_DE_LO_CRUDO) for linea in _a_int(alcance, crudos)}
            encontradas |= {(linea, INT_DEL_GRUPO) for linea in _a_int(alcance, grupos)}
            fechas = _leido_con(alcance, crudos, *_LEEN_FECHAS)
            encontradas |= {(linea, FECHA_DE_LO_CRUDO) for linea in fechas}
            decimales = _leido_con(alcance, crudos, "Decimal")
            encontradas |= {(linea, DECIMAL_DE_LO_CRUDO) for linea in decimales}
            textos = _texto_sin_leer(alcance, crudos)
            encontradas |= {(linea, texto_crudo(donde)) for linea, donde in textos}
    finally:
        _de_su_alcance.cache_clear()
    return [f"{relativo}:{linea}: {que}" for linea, que in sorted(encontradas)]


def test_ningun_archivo_lee_a_mano_lo_que_manda_el_navegador():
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
        f"avance/ejemplo.py:4: {pregunta_y_luego_int('isdigit', 'pedido')}",
        # La misma receta se ve dos veces cuando el texto sale de `request`: la pregunta y el int.
        f"avance/ejemplo.py:6: {INT_DE_LO_CRUDO}",
        f"avance/ejemplo.py:8: {pregunta_y_luego_int('isdecimal', 't')}",
        f"avance/ejemplo.py:12: {pregunta_y_luego_int('isdecimal', 'texto')}",
        f"avance/ejemplo.py:19: {pregunta_y_luego_int('isnumeric', 'nombre')}",
    ]
    # El mensaje dice qué pregunta vio y sobre qué nombre.
    assert recetas("avance/ejemplo.py", codigo)[2] == (
        "avance/ejemplo.py:8: pregunta t.isdecimal() y luego lee t con int: «²» pasa la "
        "pregunta e int no lo lee, ni más de 4,300 cifras (usa cuentas.enviados.entero)"
    )

    legitimo = """
def es_codigo_postal(valor):
    return valor.isdigit() and len(valor) == 5

def folio(valor):
    # Otra función: el mismo nombre no es el mismo texto.
    return int(valor)
"""
    assert recetas("avance/ejemplo.py", legitimo) == []


def test_la_guarda_ve_lo_del_navegador_crudo_en_un_filtro_por_pk():
    codigo = """
def nuevo_pedido(request, obra_pk):
    proveedor = get_object_or_404(Proveedor, pk=request.GET.get("proveedor") or 0)
    elegido = Proveedor.objects.filter(pk=request.POST.get("proveedor") or 0).first()
    quitar = request.POST.get("quitar")
    por_quitar = get_object_or_404(RenglonDeConteo, pk=quitar, conteo=conteo) if quitar else None
    pks = [p for p in request.POST.getlist("lote") if p]
    elegidos = list(Lote.objects.filter(pk__in=pks))
    otro = get_object_or_404(Anticipo, contrato_id=request.POST["contrato"])
    datos = request.GET
    lote = Lote.objects.filter(obra__pk=datos.get("lote").strip()).first()
"""
    assert recetas("compras/ejemplo.py", codigo) == [
        f"compras/ejemplo.py:3: {pk_crudo('pk=')}",
        f"compras/ejemplo.py:4: {pk_crudo('pk=')}",
        f"compras/ejemplo.py:6: {pk_crudo('pk=')}",
        f"compras/ejemplo.py:8: {pk_crudo('pk__in=')}",
        f"compras/ejemplo.py:9: {pk_crudo('contrato_id=')}",
        f"compras/ejemplo.py:11: {pk_crudo('obra__pk=')}",
    ]

    legitimo = """
def proveedor(request):
    # No es un filtro por pk: por su nombre, un campo de texto no se marca.
    return get_object_or_404(Proveedor, clave=request.GET.get("clave"), activo=True)
"""
    assert recetas("compras/ejemplo.py", legitimo) == []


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
    nombre = enviados.texto(request.GET.get("nombre"))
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
        f"compras/ejemplo.py:3: {pk_crudo('in_bulk')}",
        f"compras/ejemplo.py:7: {pk_crudo('in_bulk')}",
        f"compras/ejemplo.py:8: {pk_crudo('get_object_or_404')}",
    ]
    # El mensaje dice a qué le pasa lo crudo.
    assert recetas("compras/ejemplo.py", codigo)[0] == (
        "compras/ejemplo.py:3: pasa a in_bulk lo que mandó el navegador sin leerlo: con «abc» el "
        "ORM lanza ValueError (usa cuentas.enviados.entero)"
    )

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
    donde = {4: "pk=", 5: "pk=", 7: "pk=", 8: "pk=", 9: "pk=", 11: "obra_id=", 14: "pk="}
    donde |= {17: "pk=", 20: "pk__in="}
    assert recetas("compras/ejemplo.py", codigo) == [
        f"compras/ejemplo.py:{linea}: {pk_crudo(arg)}" for linea, arg in donde.items()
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


def test_la_guarda_ve_la_fecha_del_navegador_leida_por_su_cuenta():
    codigo = """
def reporte(request):
    try:
        dia = datetime.date.fromisoformat(request.GET.get("dia", ""))
    except ValueError:
        raise Http404 from None
    mes = request.GET.get("mes")
    return dia, date.fromisoformat(f"{mes}-01"), _fecha(request.POST["fecha"])

def _fecha(valor):
    return datetime.datetime.strptime(valor.strip(), "%Y-%m-%d").date()
"""
    assert recetas("pagos/ejemplo.py", codigo) == [
        f"pagos/ejemplo.py:{linea}: {FECHA_DE_LO_CRUDO}" for linea in (4, 8, 11)
    ]

    legitimo = """
def reporte(request, archivo):
    dia = enviados.fecha(request.GET.get("dia"))
    mes = request.GET.get("mes")
    # La de un archivo no la mandó el navegador.
    return dia, enviados.fecha(f"{mes}-01"), _respaldo(archivo.fecha_respaldo)

def _respaldo(valor):
    return datetime.datetime.fromisoformat(valor)
"""
    assert recetas("pagos/ejemplo.py", legitimo) == []


def test_la_guarda_ve_el_decimal_del_navegador_leido_por_su_cuenta():
    codigo = """
def a_mano(request):
    volumen = Decimal(request.POST.get("volumen") or 0)
    cantidades = list(map(_decimal, request.POST.getlist("cantidad")))
    return volumen, cantidades, _cifra(request.GET["precio"])

def _decimal(texto):
    texto = (texto or "").strip().replace(",", "")
    try:
        return Decimal(texto)
    except InvalidOperation:
        return None

def _cifra(texto):
    return decimal.Decimal(sin_coma_de_miles(texto))
"""
    assert recetas("cobro/ejemplo.py", codigo) == [
        f"cobro/ejemplo.py:{linea}: {DECIMAL_DE_LO_CRUDO}" for linea in (3, 10, 15)
    ]

    legitimo = """
def a_mano(request, renglon):
    cantidades = list(map(_decimal, request.POST.getlist("cantidad")))
    return cantidades, Decimal("0.5"), Decimal(renglon.cantidad), _cifra(renglon.precio)

def _decimal(texto):
    return enviados.decimal(sin_coma_de_miles(texto), _COLUMNA)

def _cifra(texto):
    return Decimal(texto)
"""
    assert recetas("cobro/ejemplo.py", legitimo) == []


def test_la_guarda_ve_el_texto_del_navegador_sin_leer():
    codigo = """
def salida(request, renglon):
    buscado = request.GET.get("q", "").strip()
    datos = request.POST
    motivos = {p: datos.get(f"motivo-{p}", "") for p in pks}
    ajustes.rechazar(request.user, datos["motivo"])
    tecleado = request.GET.get("clave")
    viviendas.agregar(lote, datos["agregar_vivienda"], datos.get("orientacion"))
    return Insumo.objects.filter(Q(clave__icontains=tecleado) | Q(descripcion__iexact=tecleado))
"""
    assert recetas("almacen/ejemplo.py", codigo) == [
        f"almacen/ejemplo.py:3: {texto_crudo('«q»')}",
        f"almacen/ejemplo.py:5: {texto_crudo('«motivo-»')}",
        f"almacen/ejemplo.py:6: {texto_crudo('«motivo»')}",
        f"almacen/ejemplo.py:8: {texto_crudo('«agregar_vivienda»')}",
        f"almacen/ejemplo.py:8: {texto_crudo('«orientacion»')}",
        f"almacen/ejemplo.py:9: {texto_crudo('clave__icontains=')}",
        f"almacen/ejemplo.py:9: {texto_crudo('descripcion__iexact=')}",
    ]

    legitimo = """
def salida(request, renglon, form):
    buscado = enviados.texto(request.GET.get("q")).strip()
    motivos = {p: enviados.texto(request.POST.get(f"motivo-{p}")) for p in pks}
    nombres = list(map(enviados.texto, request.POST.getlist("nombre")))
    viviendas.agregar(lote, enviados.texto(request.POST["agregar_vivienda"]), "")
    # Preguntar si vino no lo lee, un formulario ya lo leyó y una opción se compara con las suyas.
    if "motivo" in request.POST and request.GET.get("vista") == "agrupador":
        return form.cleaned_data["motivo"], opciones["nombre"]
    return Insumo.objects.filter(descripcion__icontains=buscado, clave__iexact=renglon.clave)
"""
    assert recetas("almacen/ejemplo.py", legitimo) == []


def test_lo_que_la_guarda_deja_pasar_a_sabiendas():
    """Lo que el docstring dice que no ve. Si un día lo ve, esta prueba avisa para corregirlo."""
    codigo = """
def vista(request):
    try:
        lote = Lote.objects.filter(pk=int(request.GET.get("lote"))).first()
    except ValueError:
        lote = None
    anticipo = get_object_or_404(Anticipo, contrato=request.POST["contrato"])
    pedidos.corregir_sku(request.user, pedido, request.POST.get("insumo"), "")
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
    sin_cuentas = pregunta_y_luego_int("isdecimal", "parcialidad", SIN_CUENTAS)
    assert recetas("cfdi/ejemplo.py", codigo) == [f"cfdi/ejemplo.py:4: {sin_cuentas}"]
    assert recetas("sat/ejemplo.py", codigo) == [f"sat/ejemplo.py:4: {sin_cuentas}"]
    assert "cuentas" not in sin_cuentas
    # En una app, la misma receta manda al lector de `cuentas`; también en una carpeta de la app
    # que se llama como el paquete: el paquete es el del primer nivel.
    con_cuentas = pregunta_y_luego_int("isdecimal", "parcialidad")
    assert recetas("compras/ejemplo.py", codigo) == [f"compras/ejemplo.py:4: {con_cuentas}"]
    assert recetas("compras/cfdi/ejemplo.py", codigo) == [
        f"compras/cfdi/ejemplo.py:4: {con_cuentas}"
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
    assert {"cobro/views_estimaciones.py", "pagos/views.py", "nomina/views.py"} <= revisados
    assert not any("/tests/" in r or "/migrations/" in r for r in revisados)
    # También los paquetes sin Django, por la pregunta de dígitos.
    assert {"cfdi/lector.py", "sat/descarga.py"} <= revisados

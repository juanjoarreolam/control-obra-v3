"""Las unidades se convierten y redondean en un solo lugar: el valor «cantidad en una unidad de
compra» (`almacen.unidades`). Lo que compras y el almacén pasan de una unidad a otra (a la de
Opus, de regreso o entre dos unidades de compra, cantidades o precios) lo convierte él, HALF_UP
a diez decimales, y lo que queda se juzga con su único umbral (`es_residuo`): un solo umbral,
relativo a la magnitud de la que es resto. Lo que una salida en otra unidad se lleva de la
existencia también lo decide él, con su tope del resto de convertir (`lo_que_sale`). El tope de
una captura (el máx) lo pasa a otra unidad él mismo, hacia abajo, con su único redondeo hacia
abajo (`unidades.hacia_abajo`, que usan `Unidad.tope_desde_opus` y la cifra del aviso): nadie
más redondea hacia abajo. Una copia que multiplica o divide por un factor, que cuantiza por su
cuenta o con el redondeo por omisión (half-even), o que trae su propia tolerancia (un umbral o el
tope del resto), deja diferencias contra el libro: ajustes de inventario fantasma, renglones que
no quedan pedidos. El libro cuantiza además, en privado, su costo y su promedio."""

import ast
from decimal import Decimal, InvalidOperation
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
# Compras y el almacén: los que convierten entre unidades.
REVISADOS = [*sorted((RAIZ / "almacen").rglob("*.py")), *sorted((RAIZ / "compras").rglob("*.py"))]
# Los que mueven el almacén, donde además no se cuantiza con el redondeo por omisión.
DEL_ALMACEN = ("almacen/", "compras/recepciones.py", "compras/devoluciones.py")
# El valor convierte cantidades; el libro cuantiza su costo y su promedio.
EL_VALOR = "almacen/unidades.py"
DONDE_VIVE = {EL_VALOR, "almacen/libro.py"}
# Formatea para mostrar (`cifra(valor, decimales=4)`): no convierte ni registra cantidades.
SOLO_PARA_MOSTRAR = "almacen/cifras.py"
PRECISION_DEL_LIBRO = Decimal("1E-10")
# El umbral del valor (una milmillonésima por unidad de la magnitud), la tolerancia que tuvo
# compras (una millonésima) y el tope del resto de convertir de una salida (`TOPE_DEL_RESTO`).
UMBRALES = {Decimal("1E-9"), Decimal("1E-6"), Decimal("0.00005")}
_USA_EL_VALOR = "usa unidades.es_residuo o unidades.lo_que_sale"


def _decimal(nodo: ast.AST) -> Decimal | None:
    """El valor de `Decimal("…")` (o como se escriba); None si no es eso."""
    if not (isinstance(nodo, ast.Call) and len(nodo.args) == 1):
        return None
    (valor,) = nodo.args
    if not (isinstance(valor, ast.Constant) and isinstance(valor.value, str)):
        return None
    try:
        return Decimal(valor.value)
    except InvalidOperation:
        return None


def _cuantizaciones(arbol: ast.AST) -> list[ast.Call]:
    return [
        nodo
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Call)
        and isinstance(nodo.func, ast.Attribute)
        and nodo.func.attr == "quantize"
    ]


def _nombres_de_la_precision(arbol: ast.AST) -> set[str]:
    """Las constantes del módulo que valen la precisión del libro (`_DIEZ_DECIMALES = ...`)."""
    return {
        objetivo.id
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Assign) and _decimal(nodo.value) == PRECISION_DEL_LIBRO
        for objetivo in nodo.targets
        if isinstance(objetivo, ast.Name)
    }


def _a_la_precision_del_libro(llamada: ast.Call, nombres: set[str]) -> bool:
    if not llamada.args:
        return False
    destino = llamada.args[0]
    return _decimal(destino) == PRECISION_DEL_LIBRO or (
        isinstance(destino, ast.Name) and destino.id in nombres
    )


def _con_el_redondeo_por_omision(llamada: ast.Call) -> bool:
    return len(llamada.args) < 2 and not any(k.arg == "rounding" for k in llamada.keywords)


def _hacia_abajo(llamada: ast.Call) -> bool:
    """`quantize(..., ROUND_FLOOR)` o `rounding=ROUND_DOWN`: el redondeo de un tope."""
    redondeos = [*llamada.args[1:], *(k.value for k in llamada.keywords if k.arg == "rounding")]
    return any(
        getattr(r, "id", getattr(r, "attr", None)) in ("ROUND_FLOOR", "ROUND_DOWN")
        for r in redondeos
    )


def _es_un_factor(nodo: ast.AST) -> bool:
    """`factor`, `unidad.factor`, `F("factor")`… (cualquier nombre con «factor»)."""
    if isinstance(nodo, ast.Name):
        return "factor" in nodo.id
    if isinstance(nodo, ast.Attribute):
        return "factor" in nodo.attr
    if isinstance(nodo, ast.Call) and getattr(nodo.func, "id", None) == "F" and nodo.args:
        (campo, *_) = nodo.args
        return isinstance(campo, ast.Constant) and "factor" in str(campo.value)
    return False


def _conversiones(arbol: ast.AST) -> list[int]:
    """Las líneas que multiplican o dividen por un factor de unidad."""
    return sorted(
        {
            nodo.lineno
            for nodo in ast.walk(arbol)
            if isinstance(nodo, ast.BinOp | ast.AugAssign)
            and isinstance(nodo.op, ast.Mult | ast.Div)
            and any(
                _es_un_factor(lado)
                for lado in (
                    (nodo.left, nodo.right)
                    if isinstance(nodo, ast.BinOp)
                    else (nodo.target, nodo.value)
                )
            )
        }
    )


def _tolerancias(arbol: ast.AST) -> list[int]:
    """Las líneas con un umbral propio: `Decimal` de una milmillonésima, de una millonésima o
    del tope del resto de convertir, o el nombre de la tolerancia que tuvo compras."""
    return sorted(
        {nodo.lineno for nodo in ast.walk(arbol) if _decimal(nodo) in UMBRALES}
        | {
            nodo.lineno
            for nodo in ast.walk(arbol)
            if isinstance(nodo, ast.Name) and nodo.id == "RESTO_INSIGNIFICANTE"
        }
    )


def copias(relativo: str, codigo: str) -> list[str]:
    """Lo que el módulo `relativo` convierte o redondea por su cuenta."""
    arbol = ast.parse(codigo)
    encontradas = []
    if relativo not in DONDE_VIVE:
        nombres = _nombres_de_la_precision(arbol)
        for llamada in _cuantizaciones(arbol):
            if _hacia_abajo(llamada):
                encontradas.append(
                    f"{relativo}:{llamada.lineno}: hacia abajo (usa unidades.hacia_abajo)"
                )
            elif _a_la_precision_del_libro(llamada, nombres):
                encontradas.append(
                    f"{relativo}:{llamada.lineno}: a diez decimales (usa unidades.Cantidad)"
                )
            elif (
                _con_el_redondeo_por_omision(llamada)
                and relativo.startswith(DEL_ALMACEN)
                and relativo != SOLO_PARA_MOSTRAR
            ):
                encontradas.append(f"{relativo}:{llamada.lineno}: con el redondeo por omisión")
    if relativo != EL_VALOR:
        encontradas += [
            f"{relativo}:{linea}: convierte con el factor (usa unidades.Cantidad o Unidad)"
            for linea in _conversiones(arbol)
        ]
        encontradas += [
            f"{relativo}:{linea}: tolerancia propia ({_USA_EL_VALOR})"
            for linea in _tolerancias(arbol)
        ]
    return encontradas


def test_compras_y_el_almacen_solo_convierten_y_redondean_unidades_con_el_valor():
    encontradas = []
    for archivo in REVISADOS:
        relativo = archivo.relative_to(RAIZ).as_posix()
        if "/tests/" in relativo or "/migrations/" in relativo:
            continue
        encontradas += copias(relativo, archivo.read_text(encoding="utf-8"))

    assert encontradas == []


def test_la_guarda_falla_con_una_conversion_a_mano_y_pasa_sin_ella():
    a_mano = """
def en_opus(renglon, cantidad, unidad):
    return cantidad * unidad.factor
"""
    con_el_valor = """
def en_opus(renglon, cantidad, unidad):
    return unidades.Cantidad.en(cantidad, unidad).en_opus
"""
    assert copias("compras/ejemplo.py", a_mano) == [
        "compras/ejemplo.py:3: convierte con el factor (usa unidades.Cantidad o Unidad)"
    ]
    assert copias("compras/ejemplo.py", con_el_valor) == []


def test_la_guarda_ve_precios_entre_unidades_tolerancias_y_redondeos_propios():
    codigo = """
RESTO = Decimal("0.000001")
DIEZ = Decimal("1E-10")
comparable = precio * factor / renglon.factor
en_opus = Sum(F("cantidad") * F("factor"))
propuesta = (por_pedir / f).quantize(DIEZ)
quedo = pedida > RESTO_INSIGNIFICANTE
"""
    assert [c.split(": ", 1)[0] for c in copias("compras/ejemplo.py", codigo)] == [
        "compras/ejemplo.py:6",
        "compras/ejemplo.py:4",
        "compras/ejemplo.py:5",
        "compras/ejemplo.py:2",
        "compras/ejemplo.py:7",
    ]


def test_la_guarda_ve_una_copia_del_tope_del_resto_de_convertir():
    """Lo que una salida en otra unidad se lleva de la existencia lo decide el valor, con su tope
    del resto de convertir (`unidades.TOPE_DEL_RESTO`): una copia en otro módulo se apartaría del
    libro. Control: en el valor, el mismo código no es copia."""
    copia = 'TOPE = Decimal("0.00005")\n'

    assert copias("almacen/ejemplo.py", copia) == [
        "almacen/ejemplo.py:1: tolerancia propia (usa unidades.es_residuo o unidades.lo_que_sale)"
    ]
    assert copias("almacen/unidades.py", copia) == []


def test_la_guarda_ve_un_tope_redondeado_hacia_abajo_por_su_cuenta():
    codigo = """
maximo = (existencia / unidad).quantize(Decimal("0.0001"), ROUND_FLOOR)
otro = cantidad.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
"""
    assert copias("compras/ejemplo.py", codigo) == [
        "compras/ejemplo.py:2: hacia abajo (usa unidades.hacia_abajo)",
        "compras/ejemplo.py:3: hacia abajo (usa unidades.hacia_abajo)",
    ]

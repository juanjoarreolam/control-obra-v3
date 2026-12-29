"""Las existencias del almacén y sus insumos los bloquea solo la unidad de trabajo del almacén
(`almacen.libro.unidad_de_trabajo`, ADR 0010): de entrada, todas y por pk. Un `select_for_update`
de existencias o de insumos en otro lado, o un movimiento con el atajo de un insumo (que abre su
propia unidad si no hay una), vuelve a bloquear uno por uno, en el orden en que le toca a quien
llama. Al almacén y a la liga de cada obra con el suyo los bloquea solo `almacen.almacenes`
(enmiendas del 2026-12-28 al ADR 0010); la unidad de trabajo los comparte dentro de su consulta.

Los insumos, las ligas y los almacenes que se comparten van `FOR SHARE`, que Django no trae: en SQL
directo, que las guardas de `select_for_update` no ven. Por eso solo el libro y `almacen.almacenes`
escriben un candado en SQL (`EN_SQL`).

Todo candado de la app bloquea solo las filas de su modelo (`of=("self",)`, ADR 0010 §1): sin
`of`, el `ordering` del modelo o un `select_related` arrastran al candado las filas de sus FK (la
obra, el almacén). La obra no tiene un module dueño de su candado: la bloquean solo las diez
operaciones de `LA_OBRA` (enmiendas al ADR 0010; la décima, crear un pedido, que la toma al final
para medirlo contra el umbral), y una undécima pone roja su guarda. La guarda ve
cada consulta que bloquea la obra, por la función que la tiene: una operación nueva que la bloquee
llamando a una de esas funciones (los `_bloquear` de `avance.capturas` y `avance.saldo_inicial`)
no la pone roja, y quien la agregue la suma al ADR. Estas dos
guardas recorren todo el Python del repo (`_todo_el_codigo`), no solo las apps de `CAPAS`: un
candado también se puede escribir en `config`, `archivos`, `respaldos` o `scripts`.

Ligar varias facturas al pedido las toma todas en una sola consulta, por pk y solo sus filas
(enmienda del 2026-12-17 al ADR 0010): la guarda de solo su fila ve esa consulta.

Al proveedor lo bloquea solo `compras.proveedores` (enmienda del 2026-12-15 al ADR 0010): un
`select_for_update` de `Proveedor` en otro lado (también con otro nombre: `import Proveedor as …`)
pone roja su guarda, en todo el código del repo.

A la compra previa la bloquea solo `compras.previas` y a la cotización solo `compras.cotizaciones`
(enmienda del 2026-12-18 al ADR 0010), para corregirlas y quitarlas con lo que de verdad decían; al
maistro, solo `obras.maistros` (enmienda del 2026-12-21), para comparar sus datos y sus obras ya
tomados. Su guarda es la misma (`SU_MODULE`), en todo el código del repo, que la de la existencia
y la del almacén.

El rechazo del almacén (`libro.MovimientoRechazado`) es uno solo y nadie lo traduce: lo atrapan
las vistas. Y las pruebas concurrentes del almacén y de compras usan el arnés de hilos
(`tests.hilos`), no hilos propios."""

import ast
import re
from pathlib import Path
from typing import NamedTuple

from tests.arquitectura import CAPAS

RAIZ = Path(__file__).resolve().parent.parent
APPS = CAPAS
EL_LIBRO = "almacen/libro.py"
LOS_ALMACENES = "almacen/almacenes.py"
EL_CONTRATO = "cobro/contratos.py"
EL_PROVEEDOR = "compras/proveedores.py"


class SuModule(NamedTuple):
    archivo: str
    cual: str  # cómo lo nombra el hallazgo
    candados: int = 1  # cuántos `select_for_update` tiene ahí


# Lo que bloquea solo su module. La compra previa, la cotización y el maistro, para que el historial
# diga lo que de verdad había.
SU_MODULE = {
    # En SQL directo (`EN_SQL`), que se vigila aparte.
    "Existencia": SuModule(EL_LIBRO, "la existencia", candados=0),
    # Uno para cambiarlo y otro para publicar en una de sus obras.
    "Almacen": SuModule(LOS_ALMACENES, "el almacén", candados=2),
    "ObraDelAlmacen": SuModule(LOS_ALMACENES, "la liga de la obra con su almacén"),
    "CompraPrevia": SuModule("compras/previas.py", "la compra previa"),
    "Cotizacion": SuModule("compras/cotizaciones.py", "la cotización"),
    "Maistro": SuModule("obras/maistros.py", "el maistro"),
}
# Los únicos que escriben un candado en SQL directo.
EN_SQL = {EL_LIBRO, LOS_ALMACENES}
_CANDADO_EN_SQL = re.compile(r"\bFOR\s+(NO\s+KEY\s+|KEY\s+)?(UPDATE|SHARE)\b", re.IGNORECASE)
ATAJOS = {"registrar_entrada", "registrar_salida", "registrar_entrega_directa", "bloquear"}
DE_LAS_PRUEBAS = ("almacen/tests/", "compras/tests/")
LA_OBRA = [
    "obras/parametros.py:cambiar",
    "compras/requisiciones.py:enviar",
    "compras/bolsa.py:pedir",
    "compras/previas.py:cargar",
    "compras/previas.py:guardar",
    "subcontratos/contratos.py:dar_de_alta",
    "avance/capturas.py:_bloquear",
    "avance/saldo_inicial.py:_bloquear",
    "programa/actividades.py:guardar",
    "compras/pedidos.py:_medir_contra_el_umbral",
]


def _modulos(*carpetas: str):
    for carpeta in carpetas:
        for archivo in sorted((RAIZ / carpeta).rglob("*.py")):
            relativo = archivo.relative_to(RAIZ).as_posix()
            if "/migrations/" not in relativo:
                yield relativo, archivo.read_text(encoding="utf-8")


def _carpetas_con_codigo() -> list[str]:
    """Las carpetas del primer nivel del repo con Python propio: las apps y también `config`,
    `archivos`, `respaldos`, `scripts`… Las ocultas (`.venv`, `.git`, `.claude`), no."""
    return sorted(
        carpeta.name
        for carpeta in RAIZ.iterdir()
        if carpeta.is_dir() and not carpeta.name.startswith(".") and any(carpeta.glob("*.py"))
    )


def _todo_el_codigo():
    """Todo el Python del repo: el de cada carpeta con código y los archivos sueltos de la raíz."""
    for archivo in sorted(RAIZ.glob("*.py")):
        yield archivo.name, archivo.read_text(encoding="utf-8")
    yield from _modulos(*_carpetas_con_codigo())


def _de_pruebas(relativo: str) -> bool:
    """¿Es código de pruebas? El de `tests/` de cada app, el de `tests/` de la raíz y los
    `conftest.py`."""
    return "/tests/" in f"/{relativo}" or Path(relativo).name == "conftest.py"


def _cadena(nodo: ast.AST) -> list[str]:
    """Los nombres de `Insumo.objects.select_for_update(...).filter` (de afuera hacia adentro)."""
    nombres = []
    while True:
        if isinstance(nodo, ast.Call):
            nodo = nodo.func
        elif isinstance(nodo, ast.Attribute):
            nombres.append(nodo.attr)
            nodo = nodo.value
        elif isinstance(nodo, ast.Name):
            nombres.append(nodo.id)
            return nombres
        else:
            return nombres


def candados_de_insumos(relativo: str, codigo: str) -> list[str]:
    """Lo que bloquea insumos fuera de la unidad de trabajo: un `select_for_update` sobre
    `Insumo` o un atajo de un insumo del libro (en código que no es de pruebas)."""
    if relativo == EL_LIBRO:
        return []
    encontrados = []
    for nodo in ast.walk(ast.parse(codigo)):
        if not isinstance(nodo, ast.Call):
            continue
        cadena = _cadena(nodo)
        if cadena and cadena[0] == "select_for_update" and "Insumo" in cadena:
            encontrados.append(f"{relativo}:{nodo.lineno}: bloquea insumos (usa la unidad)")
        es_atajo = len(cadena) == 2 and cadena[1] == "libro" and cadena[0] in ATAJOS
        if es_atajo and "/tests/" not in relativo:
            encontrados.append(
                f"{relativo}:{nodo.lineno}: libro.{cadena[0]} fuera de la unidad de trabajo"
            )
    return sorted(encontrados, key=lambda encontrado: int(encontrado.split(":")[1]))


def _nombres_de(modelo: str, arbol: ast.AST) -> set[str]:
    """`modelo` y los nombres con que el module lo importa (`import Proveedor as …`)."""
    return {modelo} | {
        alias.asname
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.ImportFrom)
        for alias in nodo.names
        if alias.name == modelo and alias.asname
    }


def _candados_de(modelo: str, codigo: str) -> list[ast.Call]:
    """Cada `select_for_update` sobre `modelo` (o sobre el nombre con que se importa). No ve el
    de una consulta guardada antes en una variable ni el de la que devuelve una función (p. ej.
    `proveedores.todos()`): esos los ve la revisión."""
    arbol = ast.parse(codigo)
    nombres = _nombres_de(modelo, arbol)
    return [
        nodo
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Call)
        and _cadena(nodo)[:1] == ["select_for_update"]
        and nombres & set(_cadena(nodo))
    ]


def candados_del_contrato(relativo: str, codigo: str) -> list[str]:
    """Los `select_for_update` de `Contrato` (`_candados_de`) fuera de
    `cobro.contratos.bloquear` (ADR 0010: cada tipo de fila lo bloquea solo su module dueño)."""
    if relativo == EL_CONTRATO or "/tests/" in relativo:
        return []
    return [
        f"{relativo}:{nodo.lineno}: bloquea el contrato (usa contratos.bloquear)"
        for nodo in _candados_de("Contrato", codigo)
    ]


def candados_del_proveedor(relativo: str, codigo: str) -> list[str]:
    """Los `select_for_update` de `Proveedor` (`_candados_de`) fuera de `compras.proveedores`
    (enmienda del 2026-12-15 al ADR 0010: lo bloquea solo su module dueño), en código que no es
    de pruebas."""
    if relativo == EL_PROVEEDOR or _de_pruebas(relativo):
        return []
    return [
        f"{relativo}:{nodo.lineno}: bloquea al proveedor (usa compras.proveedores)"
        for nodo in _candados_de("Proveedor", codigo)
    ]


def candados_en_sql(relativo: str, codigo: str) -> list[str]:
    """El SQL directo que bloquea filas (`FOR UPDATE`, `FOR SHARE`…) fuera de `EN_SQL`, en código
    que no es de pruebas: toda cadena que lo diga, también la que se guarda en una constante y se
    ejecuta después, salvo los docstrings (las cadenas sueltas)."""
    if relativo in EN_SQL or _de_pruebas(relativo):
        return []
    arbol = ast.parse(codigo)
    sueltas = {id(nodo.value) for nodo in ast.walk(arbol) if isinstance(nodo, ast.Expr)}
    return [
        f"{relativo}:{nodo.lineno}: candado en SQL directo"
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Constant)
        and isinstance(nodo.value, str)
        and id(nodo) not in sueltas
        and _CANDADO_EN_SQL.search(nodo.value)
    ]


def candados_fuera_de_su_module(relativo: str, codigo: str) -> list[str]:
    """Los `select_for_update` de los modelos de `SU_MODULE` (`_candados_de`) fuera de su module
    (enmiendas del 2026-12-18, del 2026-12-21 y del 2026-12-28 al ADR 0010), en código que no es de
    pruebas."""
    if _de_pruebas(relativo):
        return []
    encontrados = []
    for modelo, suyo in SU_MODULE.items():
        if relativo == suyo.archivo:
            continue
        module = suyo.archivo.removesuffix(".py").replace("/", ".")
        encontrados += [
            f"{relativo}:{nodo.lineno}: bloquea {suyo.cual} (usa {module})"
            for nodo in _candados_de(modelo, codigo)
        ]
    return encontrados


def candados_de_la_obra(relativo: str, codigo: str) -> list[str]:
    """Quién bloquea la obra: cada `select_for_update` sobre `Obra` (o sobre el nombre con que
    el module la importa: `import Obra as …`), como «archivo:función» (la función que lo
    encierra), en código que no es de pruebas. La enmienda al ADR 0010 dice cuáles son
    (`LA_OBRA`)."""
    if _de_pruebas(relativo):
        return []
    arbol = ast.parse(codigo)
    la_obra = _nombres_de("Obra", arbol)
    encontrados = []

    def recorrer(nodo: ast.AST, funcion: str) -> None:
        if isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef):
            funcion = nodo.name
        if isinstance(nodo, ast.Call):
            cadena = _cadena(nodo)
            if cadena[:1] == ["select_for_update"] and la_obra & set(cadena):
                encontrados.append(f"{relativo}:{funcion}")
        for hijo in ast.iter_child_nodes(nodo):
            recorrer(hijo, funcion)

    recorrer(arbol, "")
    return encontrados


def _solo_su_fila(nodo: ast.Call) -> bool:
    """¿El candado lleva `of=("self",)`, literal?"""
    for argumento in nodo.keywords:
        if argumento.arg == "of":
            try:
                return ast.literal_eval(argumento.value) == ("self",)
            except ValueError:
                return False
    return False


def candados_sin_of(relativo: str, codigo: str) -> list[str]:
    """Los `select_for_update` sin `of=("self",)` (en código que no es de pruebas)."""
    if _de_pruebas(relativo):
        return []
    return [
        f'{relativo}:{nodo.lineno}: select_for_update sin of=("self",) (bloquea solo su fila)'
        for nodo in ast.walk(ast.parse(codigo))
        if isinstance(nodo, ast.Call)
        and _cadena(nodo)[:1] == ["select_for_update"]
        and not _solo_su_fila(nodo)
    ]


def traducciones(relativo: str, codigo: str) -> list[str]:
    """Los `except` de `MovimientoRechazado` fuera de las vistas."""
    if Path(relativo).name.startswith("views") or "/tests/" in relativo:
        return []
    return [
        f"{relativo}:{nodo.lineno}: traduce el rechazo del almacén (que lo atrape la vista)"
        for nodo in ast.walk(ast.parse(codigo))
        if isinstance(nodo, ast.ExceptHandler)
        and nodo.type is not None
        and "MovimientoRechazado" in ast.unparse(nodo.type)
    ]


def textos_propios(relativo: str, codigo: str) -> list[str]:
    """Las vistas que arman su propio texto del rechazo del almacén (leen `.causa` o `.insumo`)
    en vez de mostrar `str(error)`, que es el mismo en todas las pantallas (historia 21)."""
    encontrados = []
    for nodo in ast.walk(ast.parse(codigo)):
        if not (
            isinstance(nodo, ast.ExceptHandler)
            and nodo.type is not None
            and "MovimientoRechazado" in ast.unparse(nodo.type)
            and nodo.name
        ):
            continue
        encontrados += [
            f"{relativo}:{dentro.lineno}: arma su texto del rechazo (muestra str({nodo.name}))"
            for linea in nodo.body
            for dentro in ast.walk(linea)
            if isinstance(dentro, ast.Attribute)
            and isinstance(dentro.value, ast.Name)
            and dentro.value.id == nodo.name
        ]
    return encontrados


def hilos_propios(relativo: str, codigo: str) -> list[str]:
    """Las pruebas que usan `threading` en vez del arnés."""
    return [
        f"{relativo}:{nodo.lineno}: hilo propio (usa tests.hilos)"
        for nodo in ast.walk(ast.parse(codigo))
        if (isinstance(nodo, ast.Import) and any(a.name == "threading" for a in nodo.names))
        or (isinstance(nodo, ast.ImportFrom) and nodo.module == "threading")
    ]


def test_solo_la_unidad_de_trabajo_bloquea_insumos():
    from almacen import libro

    encontrados = [e for r, c in _modulos(*APPS) for e in candados_de_insumos(r, c)]

    assert encontrados == []
    assert not hasattr(libro, "bloquear")


def test_solo_cobro_contratos_bloquea_el_contrato():
    encontrados = [e for r, c in _modulos(*APPS) for e in candados_del_contrato(r, c)]

    assert encontrados == []


def test_solo_compras_proveedores_bloquea_al_proveedor():
    encontrados = [e for r, c in _todo_el_codigo() for e in candados_del_proveedor(r, c)]

    assert encontrados == []


def test_solo_su_module_bloquea_la_existencia_el_almacen_y_lo_que_se_corrige():
    encontrados = [e for r, c in _todo_el_codigo() for e in candados_fuera_de_su_module(r, c)]

    assert encontrados == []
    # Control: su module sí las bloquea, para leer ya tomado lo que se corrige.
    for modelo, suyo in SU_MODULE.items():
        candados = _candados_de(modelo, (RAIZ / suyo.archivo).read_text(encoding="utf-8"))
        assert len(candados) == suyo.candados, modelo


def test_solo_el_libro_y_los_almacenes_escriben_un_candado_en_sql():
    encontrados = [e for r, c in _todo_el_codigo() for e in candados_en_sql(r, c)]

    assert encontrados == []
    # Control: los suyos (en constantes) se verían en otro module.
    for suyo in EN_SQL:
        assert candados_en_sql("almacen/otro.py", (RAIZ / suyo).read_text(encoding="utf-8")), suyo


def test_las_guardas_del_contrato_y_del_proveedor_ven_el_nombre_con_que_se_importa():
    # Como la de la obra: importarlo con otro nombre (`import Proveedor as …`) no esconde su
    # candado.
    con_otro_nombre = """
from cobro.models import Contrato as C
from compras.models import Proveedor as P

def subir(rfcs):
    P.objects.select_for_update(no_key=True, of=("self",)).filter(rfc__in=rfcs)
    C.objects.select_for_update(of=("self",)).get(pk=1)
"""
    assert candados_del_proveedor("compras/facturas.py", con_otro_nombre) == [
        "compras/facturas.py:6: bloquea al proveedor (usa compras.proveedores)"
    ]
    assert candados_del_contrato("cobro/borradores.py", con_otro_nombre) == [
        "cobro/borradores.py:7: bloquea el contrato (usa contratos.bloquear)"
    ]
    # Sin el alias, `P` y `C` son otra cosa (control).
    sin_alias = con_otro_nombre.replace(" as P", "").replace(" as C", "")
    assert candados_del_proveedor("compras/facturas.py", sin_alias) == []
    assert candados_del_contrato("cobro/borradores.py", sin_alias) == []


def test_solo_las_diez_operaciones_de_las_enmiendas_bloquean_la_obra():
    encontrados = [e for r, c in _todo_el_codigo() for e in candados_de_la_obra(r, c)]

    assert sorted(encontrados) == sorted(LA_OBRA)


def test_todos_los_candados_bloquean_solo_su_fila():
    encontrados = [e for r, c in _todo_el_codigo() for e in candados_sin_of(r, c)]

    assert encontrados == []


def test_ningun_module_de_almacen_ni_de_compras_traduce_el_rechazo_del_almacen():
    assert [e for r, c in _modulos("almacen", "compras") for e in traducciones(r, c)] == []


def test_todas_las_pantallas_dicen_el_rechazo_del_almacen_con_el_mismo_texto():
    vistas = [(r, c) for r, c in _modulos("almacen", "compras") if Path(r).name.startswith("views")]

    assert [e for r, c in vistas for e in textos_propios(r, c)] == []


def test_ninguna_prueba_del_almacen_ni_de_compras_define_su_propio_hilo():
    assert [e for r, c in _modulos(*DE_LAS_PRUEBAS) for e in hilos_propios(r, c)] == []


def test_las_guardas_ven_candados_atajos_traducciones_e_hilos():
    codigo = """
import threading
from almacen import libro

def salir(insumo):
    Insumo.objects.select_for_update(no_key=True).filter(pk=insumo.pk).first()
    try:
        libro.registrar_salida(insumo, cantidad, origen=insumo, quien=None)
    except (Rechazada, libro.MovimientoRechazado) as error:
        raise Rechazada(error.causa)
    with libro.unidad_de_trabajo([insumo]) as trabajo:
        trabajo.salida(insumo, cantidad, origen=insumo, quien=None)
"""
    assert candados_de_insumos("compras/ejemplo.py", codigo) == [
        "compras/ejemplo.py:6: bloquea insumos (usa la unidad)",
        "compras/ejemplo.py:8: libro.registrar_salida fuera de la unidad de trabajo",
    ]
    assert candados_de_insumos("almacen/tests/test_ejemplo.py", codigo) == [
        "almacen/tests/test_ejemplo.py:6: bloquea insumos (usa la unidad)"
    ]
    assert candados_sin_of("compras/ejemplo.py", codigo) == [
        'compras/ejemplo.py:6: select_for_update sin of=("self",) (bloquea solo su fila)'
    ]
    assert candados_sin_of("compras/tests/test_ejemplo.py", codigo) == []
    arrastra = 'Pedido.objects.select_for_update(of=("self", "obra")).get(pk=1)\n'
    assert candados_sin_of("compras/pedidos.py", arrastra) == [
        'compras/pedidos.py:1: select_for_update sin of=("self",) (bloquea solo su fila)'
    ]
    assert candados_sin_of("compras/pedidos.py", arrastra.replace(', "obra"', ",")) == []
    assert traducciones("compras/ejemplo.py", codigo) == [
        "compras/ejemplo.py:9: traduce el rechazo del almacén (que lo atrape la vista)"
    ]
    assert traducciones("compras/views_ejemplo.py", codigo) == []
    assert textos_propios("compras/views_ejemplo.py", codigo) == [
        "compras/views_ejemplo.py:10: arma su texto del rechazo (muestra str(error))"
    ]
    assert hilos_propios("almacen/tests/test_ejemplo.py", codigo) == [
        "almacen/tests/test_ejemplo.py:2: hilo propio (usa tests.hilos)"
    ]
    del_contrato = "contrato = Contrato.objects.select_for_update(of=('self',)).get(pk=1)\n"
    assert candados_del_contrato("cobro/borradores.py", del_contrato) == [
        "cobro/borradores.py:1: bloquea el contrato (usa contratos.bloquear)"
    ]
    assert candados_del_contrato(EL_CONTRATO, del_contrato) == []
    del_proveedor = """
def subir(rfcs):
    Proveedor.objects.select_for_update(no_key=True, of=("self",)).filter(rfc__in=rfcs)
    Comprobante.objects.select_for_update(of=("self",)).filter(proveedor__rfc__in=rfcs)
"""
    assert candados_del_proveedor("compras/facturas.py", del_proveedor) == [
        "compras/facturas.py:3: bloquea al proveedor (usa compras.proveedores)"
    ]
    assert candados_del_proveedor("scripts/ejemplo.py", del_proveedor) == [
        "scripts/ejemplo.py:3: bloquea al proveedor (usa compras.proveedores)"
    ]
    assert candados_del_proveedor(EL_PROVEEDOR, del_proveedor) == []
    assert candados_del_proveedor("compras/tests/test_ejemplo.py", del_proveedor) == []
    de_lo_que_se_corrige = """
from compras.models import Cotizacion as C

def corregir(compra, cotizacion):
    CompraPrevia.objects.select_for_update(no_key=True, of=("self",)).get(pk=compra.pk)
    C.objects.select_for_update(no_key=True, of=("self",)).get(pk=cotizacion.pk)
    RenglonDeCotizacion.objects.select_for_update(of=("self",)).get(pk=1)
"""
    la_previa = "bloquea la compra previa (usa compras.previas)"
    la_cotizacion = "bloquea la cotización (usa compras.cotizaciones)"
    assert candados_fuera_de_su_module("compras/saldo.py", de_lo_que_se_corrige) == [
        f"compras/saldo.py:5: {la_previa}",
        f"compras/saldo.py:6: {la_cotizacion}",
    ]
    # Cada una, solo en el suyo.
    assert candados_fuera_de_su_module("compras/previas.py", de_lo_que_se_corrige) == [
        f"compras/previas.py:6: {la_cotizacion}"
    ]
    assert candados_fuera_de_su_module("compras/cotizaciones.py", de_lo_que_se_corrige) == [
        f"compras/cotizaciones.py:5: {la_previa}"
    ]
    assert candados_fuera_de_su_module("compras/tests/test_x.py", de_lo_que_se_corrige) == []
    del_almacen = """
def mover(pks):
    Existencia.objects.select_for_update(no_key=True, of=("self",)).filter(pk__in=pks)
    Almacen.objects.select_for_update(of=("self",)).get(pk=1)
"""
    la_existencia = "bloquea la existencia (usa almacen.libro)"
    el_almacen = "bloquea el almacén (usa almacen.almacenes)"
    assert candados_fuera_de_su_module("almacen/conteos.py", del_almacen) == [
        f"almacen/conteos.py:3: {la_existencia}",
        f"almacen/conteos.py:4: {el_almacen}",
    ]
    assert candados_fuera_de_su_module(EL_LIBRO, del_almacen) == [f"{EL_LIBRO}:4: {el_almacen}"]
    en_sql = 'cursor.execute("SELECT 1 FROM t FOR SHARE")\nT.objects.raw("SELECT 1 for update")\n'
    assert candados_en_sql("almacen/conteos.py", en_sql) == [
        "almacen/conteos.py:1: candado en SQL directo",
        "almacen/conteos.py:2: candado en SQL directo",
    ]
    assert candados_en_sql("almacen/tests/test_x.py", en_sql) == []
    en_constante = '"""Toma FOR SHARE."""\nSQL = "SELECT 1 FROM t FOR SHARE"\ncursor.execute(SQL)\n'
    assert candados_en_sql("almacen/conteos.py", en_constante) == [
        "almacen/conteos.py:2: candado en SQL directo"
    ]
    assert candados_en_sql("almacen/conteos.py", 'cursor.execute("SELECT 1")\n') == []
    del_subcontrato = "ContratoConContratista.objects.select_for_update().get(pk=1)\n"
    assert candados_sin_of("subcontratos/ejemplo.py", del_subcontrato) == [
        'subcontratos/ejemplo.py:1: select_for_update sin of=("self",) (bloquea solo su fila)'
    ]
    assert candados_sin_of("subcontratos/tests/test_ejemplo.py", del_subcontrato) == []
    de_la_obra = """
def cerrar(obra):
    Obra.objects.select_for_update(of=("self",)).get(pk=1)

def enviar(requisicion):
    Obra.objects.select_for_update(of=("self",)).filter(pk=1).first()
    Pedido.objects.select_for_update(of=("self",)).get(pk=1)
"""
    assert candados_de_la_obra("compras/ejemplo.py", de_la_obra) == [
        "compras/ejemplo.py:cerrar",
        "compras/ejemplo.py:enviar",
    ]
    assert candados_de_la_obra("compras/tests/test_ejemplo.py", de_la_obra) == []
    en_bloquear = (
        'def _bloquear(obra):\n    Obra.objects.select_for_update(of=("self",)).get(pk=1)\n'
    )
    assert candados_de_la_obra("avance/capturas.py", en_bloquear) == [
        "avance/capturas.py:_bloquear"
    ]
    assert "avance/capturas.py:_bloquear" in LA_OBRA
    en_capturar = en_bloquear.replace("_bloquear", "capturar")
    assert candados_de_la_obra("avance/capturas.py", en_capturar) == ["avance/capturas.py:capturar"]
    assert "avance/capturas.py:capturar" not in LA_OBRA
    con_otro_nombre = "from obras.models import Obra as LaObra\n" + de_la_obra.replace(
        "Obra.objects", "LaObra.objects"
    )
    assert candados_de_la_obra("compras/ejemplo.py", con_otro_nombre) == [
        "compras/ejemplo.py:cerrar",
        "compras/ejemplo.py:enviar",
    ]
    # Fuera de las apps también se ven; en las pruebas de la raíz, no.
    assert candados_de_la_obra("config/pendientes.py", de_la_obra) == [
        "config/pendientes.py:cerrar",
        "config/pendientes.py:enviar",
    ]
    assert candados_de_la_obra("tests/ejemplo.py", de_la_obra) == []
    assert candados_de_la_obra("conftest.py", de_la_obra) == []
    assert candados_sin_of("scripts/ejemplo.py", del_subcontrato) == [
        'scripts/ejemplo.py:1: select_for_update sin of=("self",) (bloquea solo su fila)'
    ]
    assert candados_sin_of("tests/ejemplo.py", del_subcontrato) == []


def test_la_guarda_de_solo_su_fila_ve_el_candado_de_ligar_varias():
    """Ligar varias toma todas las facturas en una sola consulta, por pk (enmienda del 2026-12-17
    al ADR 0010): esa consulta lleva `of=("self",)`, y sin él la guarda la ve."""
    relativo = "compras/facturas.py"
    codigo = (RAIZ / relativo).read_text(encoding="utf-8")
    consulta = (
        'Comprobante.objects.select_for_update(of=("self",)).filter(pk__in=pks).order_by("pk")'
    )

    assert codigo.count(consulta) == 1
    assert candados_sin_of(relativo, codigo) == []
    sin_of = codigo.replace(consulta, consulta.replace('of=("self",)', ""))
    (encontrado,) = candados_sin_of(relativo, sin_of)
    assert encontrado.endswith(': select_for_update sin of=("self",) (bloquea solo su fila)')


def test_las_guardas_de_la_obra_y_de_solo_su_fila_recorren_todo_el_codigo_del_repo():
    recorridos = {relativo for relativo, _ in _todo_el_codigo()}
    carpetas = {relativo.split("/")[0] for relativo in recorridos if "/" in relativo}

    assert carpetas >= {*CAPAS, "config", "archivos", "respaldos", "scripts"}
    assert {"manage.py", "config/pendientes.py", "archivos/s3.py"} <= recorridos
    assert not any("/migrations/" in relativo for relativo in recorridos)
    assert not any(carpeta.startswith(".") for carpeta in carpetas)  # ni `.venv` ni `.claude`

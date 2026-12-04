"""Las cantidades se formatean en un solo lugar (`almacen.cifras`, debajo de `compras`), las
fechas también (`cuentas.fechas`, en la hora de la obra), los pesos también (`cuentas.pesos`, con
el signo menos antes del peso; en las plantillas, el filtro `pesos`, sin cargar dos que escriban
distinto) y cada permiso de ver se pregunta solo en el module de acceso dueño de su familia (spec
#270): copias sueltas acaban diciendo cosas distintas."""

import ast
import re
from collections.abc import Callable
from pathlib import Path

import pytest
from django.template import Engine

from tests.arquitectura import CAPAS

RAIZ = Path(__file__).resolve().parent.parent
APPS = ["config", *CAPAS]

COPIAS = re.compile(r"^\s*def (_?cifra|_ve_almacen|_ve_recepciones)\(", re.MULTILINE)
DONDE_VIVEN = {"almacen/cifras.py", "almacen/acceso.py"}

# Cada permiso de ver y el module de acceso dueño de su familia: solo ahí se nombra. Las demás
# pantallas, el menú y Pendientes le preguntan a ese module (`abre`, `edita`, `exigir`,
# `obras_donde_abre`). Quedan fuera los transversales («ver costos», «ver precio de venta», «ver
# la bolsa»), «ver la obra» (implícito) y los de editar, autorizar y capturar, que el dominio y
# los avisos usan con razón.
DUENOS = {
    "VER_REQUISICIONES": "compras/acceso.py",
    "VER_PEDIDOS": "compras/acceso.py",
    "VER_PAGOS": "compras/acceso.py",
    "VER_ALMACEN": "almacen/acceso.py",
    "VER_AJUSTES": "almacen/acceso.py",
    "VER_PRESUPUESTOS": "presupuesto/acceso.py",
    "VER_ESTIMACIONES_AL_CLIENTE": "cobro/pantallas.py",
    "VER_PROGRAMA": "programa/pantallas.py",
    "VER_SUBCONTRATOS": "subcontratos/pantallas.py",
    "VER_NOMINA": "nomina/acceso.py",
    "VER_REPORTES": "reportes/acceso.py",
}

# Una fecha escrita a mano (`f"{momento:%d/%m/%Y}"`, `.strftime("%H:%M")`) sale en UTC si nadie
# la pasó antes a la hora de la obra.
FECHAS_A_MANO = re.compile(r"""(?:\{[^{}\n]*:|strftime\(\s*["'])[^{}"'\n]*(?:%d/%m/%Y|%H:%M)""")
DONDE_VIVEN_LAS_FECHAS = "cuentas/fechas.py"

# Un formateador de pesos copiado (`def pesos(`, `def _pesos(`) o un peso con dos decimales escrito
# a mano: en una cadena con formato (`f"${saldo:,.2f}"`, también sin la coma de miles, o
# `f"${floatformat(saldo, '2g')}"`), con el formato de `%` (`"$%.2f" % saldo`) o pegándole el «$» a
# la cifra (`"$" + …`): cada copia escribe a su manera el negativo («$-250.00») y el medio centavo
# (spec #774).
PESOS_COPIADOS = re.compile(r"^\s*def (_?pesos)\(", re.MULTILINE)
PESOS_A_MANO = re.compile(
    r"\$\{(?:[^{}\n]*:[^{}\n]*\.2f\}|floatformat\()"  # en una cadena con formato
    r"|\$%[-+ #0-9]*\.2f"  # con el formato de `%`
    r"""|["']\$["']\s*\+"""  # el «$» pegado a la cifra
)
DONDE_VIVEN_LOS_PESOS = "cuentas/pesos.py"
# Las dos excepciones con nombre, que sí definen su `pesos`: presupuesto escribe los decimales de
# Opus (hasta seis) y reportes, la raya sin monto (el ganado de la bolsa), delegando en el común.
PESOS_APARTE = {"presupuesto/notas.py", "reportes/notas.py"}

# Las plantillas que escriben el peso a mano (`${{ x|floatformat:"2g" }}`, también con un espacio
# tras el «$» o sin `floatformat`) en lugar de `{{ x|pesos }}`: las de hoy (spec #774), que pasan al
# filtro cuando alguien las toque. La lista solo se achica: una plantilla nueva usa el filtro y la
# que deja de escribirlos sale de aquí.
PESOS_A_MANO_EN_PLANTILLA = re.compile(r"\$\s*\{\{")
CON_PESOS_A_MANO = frozenset(
    {
        "almacen/templates/almacen/_ajuste.html",
        "almacen/templates/almacen/_renglon_de_traspaso.html",
        "almacen/templates/almacen/conteo.html",
        "almacen/templates/almacen/existencias.html",
        "avance/templates/avance/_avance_del_grupo.html",
        "avance/templates/avance/_lote_con_avance.html",
        "avance/templates/avance/_resumen.html",
        "avance/templates/avance/obra.html",
        "cobro/templates/cobro/_caratula.html",
        "cobro/templates/cobro/a_mano.html",
        "cobro/templates/cobro/borrador.html",
        "cobro/templates/cobro/caratula_del_borrador.html",
        "cobro/templates/cobro/catalogo.html",
        "cobro/templates/cobro/concepto.html",
        "cobro/templates/cobro/contrato.html",
        "cobro/templates/cobro/contratos.html",
        "cobro/templates/cobro/estimacion.html",
        "cobro/templates/cobro/estimaciones.html",
        "compras/templates/compras/_compra_previa.html",
        "compras/templates/compras/_cuadre_del_pedido.html",
        "compras/templates/compras/_monto_del_cfdi.html",
        "compras/templates/compras/_precios.html",
        "compras/templates/compras/bolsa.html",
        "compras/templates/compras/comparativo.html",
        "compras/templates/compras/cotizacion.html",
        "compras/templates/compras/cotizaciones.html",
        "compras/templates/compras/facturas.html",
        "compras/templates/compras/nuevo_pedido.html",
        "compras/templates/compras/pagos.html",
        "compras/templates/compras/pagos_del_pedido.html",
        "compras/templates/compras/pedido.html",
        "compras/templates/compras/pedidos.html",
        "compras/templates/compras/previas.html",
        "nomina/templates/nomina/_renglon_de_la_comparacion.html",
        "nomina/templates/nomina/_renglon_de_la_semana.html",
        "nomina/templates/nomina/previa.html",
        "nomina/templates/nomina/semanal.html",
        "obras/templates/obras/obra.html",
        "presupuesto/templates/presupuesto/_importes_de_la_explosion.html",
        "presupuesto/templates/presupuesto/_presupuesto_de_la_explosion.html",
        "presupuesto/templates/presupuesto/_seccion_de_la_explosion.html",
        "presupuesto/templates/presupuesto/renglon.html",
        "presupuesto/templates/presupuesto/revisar.html",
        "subcontratos/templates/subcontratos/_caratula.html",
        "subcontratos/templates/subcontratos/_renglones.html",
        "subcontratos/templates/subcontratos/borrador.html",
        "subcontratos/templates/subcontratos/contrato.html",
        "subcontratos/templates/subcontratos/estimacion.html",
        "subcontratos/templates/subcontratos/estimaciones.html",
        "subcontratos/templates/subcontratos/pagos.html",
        "templates/_banda_de_grupo.html",
    }
)


def _codigo():
    for app in APPS:
        for archivo in sorted((RAIZ / app).rglob("*.py")):
            relativo = archivo.relative_to(RAIZ).as_posix()
            if "/tests/" not in relativo:
                yield relativo, archivo.read_text(encoding="utf-8")


def _plantillas():
    for carpeta in [*APPS, "templates"]:
        for archivo in sorted((RAIZ / carpeta).rglob("*.html")):
            relativo = archivo.relative_to(RAIZ).as_posix()
            if "/tests/" not in relativo:
                yield relativo, archivo.read_text(encoding="utf-8")


def pesos_fuera_de_su_module(relativo: str, codigo: str) -> list[str]:
    """Los formateadores de pesos copiados y los pesos escritos a mano de un archivo de código,
    fuera de `cuentas.pesos`. Las excepciones con nombre (`PESOS_APARTE`) pueden definir su
    `pesos`, pero tampoco escriben un peso a mano."""
    if relativo == DONDE_VIVEN_LOS_PESOS:
        return []
    copias = [] if relativo in PESOS_APARTE else PESOS_COPIADOS.findall(codigo)
    a_mano = [hallado.group(0) for hallado in PESOS_A_MANO.finditer(codigo)]
    return [f"{relativo}: def {copia}" for copia in copias] + [
        f"{relativo}: {hallado}" for hallado in a_mano
    ]


def plantillas_contra_la_lista(plantillas, lista: frozenset[str]) -> list[str]:
    """Las plantillas que escriben pesos a mano fuera de la lista y las de la lista que ya no los
    escriben (o ya no existen), que se quitan de ella."""
    con_pesos_a_mano = {
        relativo for relativo, html in plantillas if PESOS_A_MANO_EN_PLANTILLA.search(html)
    }
    return [
        f"{relativo}: escribe pesos a mano (usa el filtro pesos)"
        for relativo in sorted(con_pesos_a_mano - lista)
    ] + [
        f"{relativo}: ya no escribe pesos a mano (quítala de la lista)"
        for relativo in sorted(lista - con_pesos_a_mano)
    ]


# `{% load cantidades reporte %}` o `{% load pesos from reporte %}`.
CARGA = re.compile(r"\{%\s*load\s+([^%]*?)\s*%\}")


def bibliotecas_con_pesos() -> dict[str, Callable]:
    """Cada biblioteca de plantillas que registra un filtro `pesos`, con ese filtro: la común y la
    de subcontratos, el de `cuentas.pesos`; la de reportes, su delegado con la raya."""
    return {
        nombre: biblioteca.filters["pesos"]
        for nombre, biblioteca in Engine.get_default().template_libraries.items()
        if "pesos" in biblioteca.filters
    }


def pesos_que_carga(html: str, con_pesos: dict[str, Callable]) -> set[Callable]:
    """Los filtros `pesos` que traen los `{% load %}` de una plantilla."""
    filtros = set()
    for carga in CARGA.findall(html):
        nombres = carga.split()
        if nombres[-2:-1] == ["from"]:  # solo los filtros que nombra
            bibliotecas = nombres[-1:] if "pesos" in nombres[:-2] else []
        else:
            bibliotecas = nombres
        filtros |= {con_pesos[b] for b in bibliotecas if b in con_pesos}
    return filtros


def plantillas_con_dos_pesos(plantillas, con_pesos: dict[str, Callable]) -> list[str]:
    """Las que cargan dos filtros `pesos` distintos (la de reportes con la común, por ejemplo): se
    queda el de la última que cargan y, con él, su manera de escribir lo que no tiene monto."""
    return [
        f"{relativo}: carga dos filtros pesos distintos"
        for relativo, html in plantillas
        if len(pesos_que_carga(html, con_pesos)) > 1
    ]


def preguntas_fuera_de_su_module(relativo: str, codigo: str) -> list[str]:
    """Lo que nombra un permiso de ver (`Accion.VER_ALMACEN`) fuera de su module dueño: una copia
    en línea de la pregunta (`con(Accion.VER_ALMACEN, ...)`) no se llama `_ve_almacen`. Si hace
    falta otra forma de la pregunta (para una consulta, por ejemplo), va en el module dueño."""
    return [
        f"{relativo}:{nodo.lineno}: pregunta por {nodo.attr} (pregúntale a {DUENOS[nodo.attr]})"
        for nodo in ast.walk(ast.parse(codigo))
        if isinstance(nodo, ast.Attribute) and nodo.attr in DUENOS and relativo != DUENOS[nodo.attr]
    ]


def nombra(codigo: str, permiso: str) -> bool:
    """Si el código nombra `Accion.<permiso>` (en el árbol, no en un comentario ni un docstring)."""
    return any(
        isinstance(nodo, ast.Attribute)
        and nodo.attr == permiso
        and isinstance(nodo.value, ast.Name)
        and nodo.value.id == "Accion"
        for nodo in ast.walk(ast.parse(codigo))
    )


def test_no_hay_copias_del_formateador_de_cantidades_ni_de_ver_el_almacen():
    copias = []
    for relativo, codigo in _codigo():
        if relativo in DONDE_VIVEN:
            continue
        for hallada in COPIAS.finditer(codigo):
            copias.append(f"{relativo}: {hallada.group(1)}")

    assert copias == []


def test_cada_permiso_de_ver_se_nombra_solo_en_su_module_dueno():
    fuera = [
        p for relativo, codigo in _codigo() for p in preguntas_fuera_de_su_module(relativo, codigo)
    ]
    dueños = {relativo: codigo for relativo, codigo in _codigo() if relativo in DUENOS.values()}

    assert fuera == []
    # Control: cada module dueño existe y sí nombra su permiso (en el código, no en su docstring).
    for permiso, dueno in DUENOS.items():
        assert nombra(dueños[dueno], permiso), dueno


def test_el_control_no_se_conforma_con_una_mencion_en_un_docstring():
    solo_lo_menciona = '"""Pregúntale a Accion.VER_ALMACEN."""\n# Accion.VER_ALMACEN\n'
    assert not nombra(solo_lo_menciona, "VER_ALMACEN")
    assert nombra("ALMACEN = Con(Accion.VER_ALMACEN)\n", "VER_ALMACEN")


@pytest.mark.parametrize(("permiso", "dueno"), DUENOS.items(), ids=list(DUENOS))
def test_la_guarda_ve_la_pregunta_copiada_en_linea(permiso, dueno):
    codigo = f"""
if con(Accion.{permiso}, Accion.EDITAR_ALMACEN):
    pass
ve = puede(usuario, Accion.EDITAR_ALMACEN, obra) or puede(usuario, Accion.{permiso}, obra)
exigir(usuario, Accion.EDITAR_ALMACEN, obra)
"""
    fuera = "config/otra_pantalla.py"
    assert preguntas_fuera_de_su_module(fuera, codigo) == [
        f"{fuera}:2: pregunta por {permiso} (pregúntale a {dueno})",
        f"{fuera}:4: pregunta por {permiso} (pregúntale a {dueno})",
    ]
    # En su module dueño sí se nombra.
    assert preguntas_fuera_de_su_module(dueno, codigo) == []


def test_las_fechas_se_escriben_solo_con_el_formateador_de_fechas():
    a_mano = [
        f"{relativo}: {hallada.group(0)}"
        for relativo, codigo in _codigo()
        if relativo != DONDE_VIVEN_LAS_FECHAS
        for hallada in FECHAS_A_MANO.finditer(codigo)
    ]

    assert a_mano == []


def test_los_pesos_se_escriben_solo_con_el_formateador_de_pesos():
    fuera = [
        p for relativo, codigo in _codigo() for p in pesos_fuera_de_su_module(relativo, codigo)
    ]

    assert fuera == []


@pytest.mark.parametrize(
    ("relativo", "codigo", "marcados"),
    [
        (
            "config/otra.py",
            "def _pesos(valor):\n    return valor\n",
            ["config/otra.py: def _pesos"],
        ),
        ("config/otra.py", "def pesos(valor):\n    return valor\n", ["config/otra.py: def pesos"]),
        (
            "compras/otra.py",
            'cuanto = f"El saldo: ${saldo:,.2f}"\n',
            ["compras/otra.py: ${saldo:,.2f}"],
        ),
        # Sin la coma de miles, con el formato de `%` o pegando el «$» a la cifra: también a mano.
        ("compras/otra.py", 'cuanto = f"${saldo:.2f}"\n', ["compras/otra.py: ${saldo:.2f}"]),
        ("compras/otra.py", 'cuanto = "$%.2f" % saldo\n', ["compras/otra.py: $%.2f"]),
        (
            "compras/otra.py",
            'cuanto = "$" + f"{saldo:,.2f}"\n',
            ['compras/otra.py: "$" +'],
        ),
        (
            "compras/otra.py",
            "texto = f\"${floatformat(saldo, '2g')}\"\n",
            ["compras/otra.py: ${floatformat("],
        ),
        # El delegado de reportes define su `pesos`, pero no escribe el peso a mano.
        (
            "reportes/notas.py",
            "def pesos(monto):\n    return comun(monto, _RAYA)\n"
            "texto = f\"${floatformat(saldo, '2g')}\"\n",
            ["reportes/notas.py: ${floatformat("],
        ),
    ],
)
def test_la_guarda_ve_un_formateador_de_pesos_copiado_o_un_peso_escrito_a_mano(
    relativo, codigo, marcados
):
    assert pesos_fuera_de_su_module(relativo, codigo) == marcados


def test_no_marca_el_formateador_de_pesos_ni_las_excepciones_con_nombre():
    formateador = (
        "def pesos(monto, sin_monto=''):\n    return f\"{signo}${abs(redondeado):,.2f}\"\n"
    )
    assert pesos_fuera_de_su_module("cuentas/pesos.py", formateador) == []
    # Control: el mismo código en otro archivo sí se marca.
    assert pesos_fuera_de_su_module("cobro/caratula.py", formateador) == [
        "cobro/caratula.py: def pesos",
        "cobro/caratula.py: ${abs(redondeado):,.2f}",
    ]
    con_decimales_de_opus = 'def pesos(cifra):\n    return f"${a_seis:,.{decimales}f}"\n'
    assert pesos_fuera_de_su_module("presupuesto/notas.py", con_decimales_de_opus) == []
    delegado = "def pesos(monto):\n    return comun(monto, _RAYA)\n"
    assert pesos_fuera_de_su_module("reportes/notas.py", delegado) == []
    # Un precio con hasta 4 decimales no es un peso a dos.
    precio = 'def _precio(valor):\n    return f"${valor.normalize():,f}"\n'
    assert pesos_fuera_de_su_module("compras/pdf.py", precio) == []


def test_solo_las_plantillas_de_la_lista_escriben_pesos_a_mano():
    assert plantillas_contra_la_lista(_plantillas(), CON_PESOS_A_MANO) == []


def test_la_guarda_ve_una_plantilla_nueva_con_pesos_a_mano_y_una_de_la_lista_que_ya_no_escribe():
    lista = frozenset(
        {"compras/templates/compras/pedido.html", "cobro/templates/cobro/borrador.html"}
    )
    plantillas = [
        ("compras/templates/compras/pedido.html", '<td>${{ pedido.total|floatformat:"2g" }}</td>'),
        ("cobro/templates/cobro/borrador.html", "<td>{{ borrador.importe|pesos }}</td>"),
        ("compras/templates/compras/nueva.html", '<td>${{ x|floatformat:"2g" }}</td>'),
        ("compras/templates/compras/con_el_filtro.html", "<td>{{ x|pesos }}</td>"),
    ]

    assert plantillas_contra_la_lista(plantillas, lista) == [
        "compras/templates/compras/nueva.html: escribe pesos a mano (usa el filtro pesos)",
        "cobro/templates/cobro/borrador.html: ya no escribe pesos a mano (quítala de la lista)",
    ]


@pytest.mark.parametrize(
    "html",
    [
        '<td>$ {{ x|floatformat:"2g" }}</td>',
        "<td>${{ x|intcomma }}</td>",
        "<td>${{ x }}</td>",
    ],
    ids=["con_espacio", "con_intcomma", "sin_filtro"],
)
def test_la_guarda_ve_el_peso_a_mano_con_un_espacio_o_sin_floatformat(html):
    nueva = "compras/templates/compras/nueva.html"

    assert plantillas_contra_la_lista([(nueva, html)], frozenset()) == [
        f"{nueva}: escribe pesos a mano (usa el filtro pesos)"
    ]


def test_ninguna_plantilla_carga_dos_filtros_pesos_distintos():
    con_pesos = bibliotecas_con_pesos()

    assert plantillas_con_dos_pesos(_plantillas(), con_pesos) == []
    # Control: las tres bibliotecas registran su `pesos`; la común y la de subcontratos, el mismo.
    assert {"de_la_pantalla", "del_subcontrato", "reporte"} <= set(con_pesos)
    assert con_pesos["de_la_pantalla"] is con_pesos["del_subcontrato"]
    assert con_pesos["reporte"] is not con_pesos["de_la_pantalla"]


def test_la_guarda_ve_una_plantilla_que_carga_la_de_reportes_con_la_comun():
    con_pesos = bibliotecas_con_pesos()
    plantillas = [
        ("reportes/templates/reportes/nueva.html", "{% load reporte de_la_pantalla %}"),
        (
            "reportes/templates/reportes/otra.html",
            "{% load reporte %}{% load pesos from del_subcontrato %}",
        ),
        # La común y la de subcontratos registran la misma función.
        (
            "subcontratos/templates/subcontratos/contrato.html",
            "{% load de_la_pantalla del_subcontrato %}",
        ),
        ("reportes/templates/reportes/obra.html", "{% load cantidades reporte %}"),
        # Otro filtro de la común, sin su `pesos`.
        (
            "reportes/templates/reportes/con_pasos.html",
            "{% load reporte %}{% load de_pasos from de_la_pantalla %}",
        ),
    ]

    assert plantillas_con_dos_pesos(plantillas, con_pesos) == [
        "reportes/templates/reportes/nueva.html: carga dos filtros pesos distintos",
        "reportes/templates/reportes/otra.html: carga dos filtros pesos distintos",
    ]

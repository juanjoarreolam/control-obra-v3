"""Una requisición está «sin enviar» mientras es borrador o requisición propuesta (ADR 0013): no
descuenta del saldo por requisitar, compras no la ve y todavía se edita. Ese par lo enumera un
solo lugar, el modelo de compras: `SIN_ENVIAR` en las consultas y `sin_enviar` en la requisición
(y en las plantillas). «Enviada» es «no está sin enviar»; escrita como «no es borrador», cuenta
la requisición propuesta como enviada: descuenta del saldo lo que el residente aún no revisa y
compras la ve en lo por pedir. Con `SIN_ENVIAR`, un tercer estado sin enviar se agrega en un solo
lugar.

Lo que esta guarda busca fuera de `compras/models.py`, en el código y en las plantillas (no en las
pruebas ni en las migraciones):

- una tupla, lista o conjunto escritos a mano con el borrador y la propuesta de
  `EstadoDeRequisicion` juntos, afirmados o negados: enumeran a mano el par que es `SIN_ENVIAR`;
- comparar con `!=` contra `EstadoDeRequisicion.BORRADOR`, o con `not in` una tupla escrita a
  mano que lo lleva sin la propuesta;
- `exclude(...)` con un lookup contra `EstadoDeRequisicion.BORRADOR`, también dentro de una `Q`;
- `~Q(...)` con un lookup contra `EstadoDeRequisicion.BORRADOR`;
- `not ….es_borrador`;
- en el `{% if %}` o el `{% elif %}` de una plantilla, `not ….es_borrador` y el estado comparado
  con "borrador".

Lo permitido, con su porqué:

- Lo que trata del borrador mismo, por igualdad: crearlo (`estado=EstadoDeRequisicion.BORRADOR`),
  buscar «mi borrador» en los pendientes y `es_borrador` sin negar (titular la pantalla, ver de
  quién es).
- Los borradores que no son de una requisición. El de la requisición se distingue por el nombre
  de su enum, así que `EstadoDeEstimacion.BORRADOR` (de `cobro` y de `subcontratos`) no cuenta.
  `not ….es_borrador` y el estado de una plantilla no dicen de qué son; lo dice, a lo más, su
  receptor (`estimacion` en `not estimacion.es_borrador`). En `cobro` (la estimación al cliente) y
  en `subcontratos` (el subcontrato y la estimación de subcontrato) «no es borrador» quiere decir
  «emitida» o «ya no se edita», y ahí pasan solo los receptores con que su código lleva hoy su
  propio borrador (`OTROS_BORRADORES`, por app), y solo mientras el archivo no nombre una
  requisición ni a compras en su código (un import de `compras` cuenta): con una requisición a la
  mano, `una` o `elegida` ya pueden ser ella.

  Su límite: la guarda supone de qué es un receptor por su nombre. Un borrador de `cobro` o de
  `subcontratos` con otro nombre se marca, igual que uno de hoy en un archivo que nombra una
  requisición. Ahí compáralo con su enum en el Python (`estimacion.estado !=
  EstadoDeEstimacion.BORRADOR`), que dice de qué es, y a la plantilla pásalo ya decidido; o, si es
  un nombre nuevo para el mismo borrador y el archivo no trata de requisiciones, agrégalo a
  `OTROS_BORRADORES`."""

import ast
import itertools
import os
import re
from collections.abc import Iterable
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
# Lo que no se revisa: las pruebas, las migraciones, lo que se genera y las carpetas ocultas
# (`.venv`, `.claude` con los worktrees de los agentes, `.git`).
FUERA = {"tests", "migrations", "__pycache__", "node_modules", "staticfiles", "media"}
# Define `SIN_ENVIAR`, `es_borrador` y `sin_enviar`.
EL_MODELO = "compras/models.py"
EL_ENUM = "EstadoDeRequisicion"
# Las condiciones de una plantilla: `{% if … %}` y `{% elif … %}` (una etiqueta no cruza líneas).
CONDICION = re.compile(r"{%\s*(?:el)?if\b(.*?)%}")
# `not renglon.requisicion.es_borrador`, con su receptor (`requisicion`), si lo tiene.
NO_ES_BORRADOR = re.compile(r"\bnot\s+(?:(?:\w+\.)*(?P<receptor>\w+)\.)?es_borrador\b")
AVISO_NO_ES_BORRADOR = "not ….es_borrador (usa not ….sin_enviar)"
# El estado comparado con "borrador", de un lado o del otro (`contrato.estado == "borrador"`,
# `"borrador" != r.estado`), con su operador y su receptor, si lo tiene.
ESTADO_Y_BORRADOR = (
    re.compile(r"""\b(?:(?P<receptor>\w+)\.)?estado\s*(?P<operador>==|!=)\s*(["'])borrador\3"""),
    re.compile(
        r"""(["'])borrador\1\s*(?P<operador>==|!=)\s*(?:\w+\.)*?(?:(?P<receptor>\w+)\.)?estado\b"""
    ),
)
# Por app, los receptores con que su código lleva hoy su propio borrador, que no es el de la
# requisición (ver el docstring).
OTROS_BORRADORES = {
    "cobro": {"estimacion", "una", "elegida"},
    "subcontratos": {"estimacion", "abierta", "contrato"},
}
# Un archivo trata de requisiciones si su código nombra una o a compras.
DE_REQUISICIONES = ("requisicion", "compras")
# Lo que en una plantilla es código y no texto: `{{ … }}` y `{% … %}`.
CODIGO_DE_PLANTILLA = re.compile(r"{[{%](.*?)[}%]}")
LOOKUP = re.compile(r"^[a-z_]+$")


def _nombre(nodo: ast.AST) -> str | None:
    """`EstadoDeRequisicion` de `EstadoDeRequisicion` o de `models.EstadoDeRequisicion`."""
    if isinstance(nodo, ast.Name):
        return nodo.id
    if isinstance(nodo, ast.Attribute):
        return nodo.attr
    return None


def _es_de_la_requisicion(nodo: ast.AST, estado: str) -> bool:
    """`EstadoDeRequisicion.<estado>` (no el borrador de la estimación ni el del contrato)."""
    return (
        isinstance(nodo, ast.Attribute) and nodo.attr == estado and _nombre(nodo.value) == EL_ENUM
    )


def _es_el_borrador(nodo: ast.AST) -> bool:
    """`EstadoDeRequisicion.BORRADOR`."""
    return _es_de_la_requisicion(nodo, "BORRADOR")


def _enumera_el_par(nodo: ast.AST) -> bool:
    """Una tupla, lista o conjunto escritos a mano con el borrador y la propuesta juntos."""
    return isinstance(nodo, ast.Tuple | ast.List | ast.Set) and all(
        any(_es_de_la_requisicion(elemento, estado) for elemento in nodo.elts)
        for estado in ("BORRADOR", "PROPUESTA")
    )


def _con_el_borrador(nodo: ast.AST) -> bool:
    """El borrador, o una tupla, lista o conjunto escritos a mano que lo llevan sin la propuesta
    (con ella enumeran el par, y eso se marca aparte, una vez)."""
    if isinstance(nodo, ast.Tuple | ast.List | ast.Set):
        return not _enumera_el_par(nodo) and any(
            _es_el_borrador(elemento) for elemento in nodo.elts
        )
    return _es_el_borrador(nodo)


def _distinto_del_borrador(nodo: ast.Compare) -> bool:
    """`… != EstadoDeRequisicion.BORRADOR` (de cualquier lado) o `… not in (…BORRADOR…)` sin la
    propuesta."""
    lados = [nodo.left, *nodo.comparators]
    return any(
        (isinstance(operador, ast.NotEq) and (_es_el_borrador(antes) or _es_el_borrador(despues)))
        or (isinstance(operador, ast.NotIn) and _con_el_borrador(despues))
        for operador, (antes, despues) in zip(nodo.ops, itertools.pairwise(lados), strict=True)
    )


def _es_llamada_a(nodo: ast.AST, nombre: str) -> bool:
    """`Q(...)`, `models.Q(...)`, `obra.requisiciones.exclude(...)`…"""
    return isinstance(nodo, ast.Call) and _nombre(nodo.func) == nombre


def _filtra_el_borrador(llamada: ast.Call) -> bool:
    """Un lookup contra el borrador: `estado=…BORRADOR`, `requisicion__estado__in=[…BORRADOR…]`."""
    return any(_con_el_borrador(argumento.value) for argumento in llamada.keywords)


def _excluye_el_borrador(llamada: ast.Call) -> bool:
    """`exclude(estado=…BORRADOR)`, también con el lookup dentro de una `Q`."""
    return _filtra_el_borrador(llamada) or any(
        _es_llamada_a(dentro, "Q") and _filtra_el_borrador(dentro)
        for argumento in llamada.args
        for dentro in ast.walk(argumento)
    )


def _por_el_enum(arbol: ast.AST) -> list[tuple[int, str]]:
    """Lo que compara con `EstadoDeRequisicion.BORRADOR` o enumera el par: es de una requisición
    por el nombre de su enum."""
    encontradas = []
    for nodo in ast.walk(arbol):
        if _enumera_el_par(nodo):
            encontradas.append((nodo.lineno, "enumera a mano el par sin enviar (usa SIN_ENVIAR)"))
        if isinstance(nodo, ast.Compare) and _distinto_del_borrador(nodo):
            encontradas.append((nodo.lineno, "distinto del borrador (usa not in SIN_ENVIAR)"))
        if _es_llamada_a(nodo, "exclude") and _excluye_el_borrador(nodo):
            # La línea del `.exclude`, aunque la cadena de la consulta empiece antes.
            encontradas.append(
                (nodo.func.end_lineno, "excluye el borrador (usa exclude(…__in=SIN_ENVIAR))")
            )
        if (
            isinstance(nodo, ast.UnaryOp)
            and isinstance(nodo.op, ast.Invert)
            and _es_llamada_a(nodo.operand, "Q")
            and _filtra_el_borrador(nodo.operand)
        ):
            encontradas.append((nodo.lineno, "~Q del borrador (usa ~Q(…__in=SIN_ENVIAR))"))
    return encontradas


def _no_es_borrador(arbol: ast.AST) -> list[tuple[int, str, str | None]]:
    """`not ….es_borrador`, con su receptor: el AST no sabe de qué es el `es_borrador` que se
    niega."""
    return [
        (nodo.lineno, AVISO_NO_ES_BORRADOR, _nombre(nodo.operand.value))
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.UnaryOp)
        and isinstance(nodo.op, ast.Not)
        and isinstance(nodo.operand, ast.Attribute)
        and nodo.operand.attr == "es_borrador"
    ]


def _en_la_plantilla(texto: str) -> list[tuple[int, str, str | None]]:
    """`not ….es_borrador` y el estado comparado con "borrador" en un `{% if %}` o `{% elif %}`,
    con su receptor; en una plantilla tampoco se sabe de qué son."""
    encontradas = []
    for condicion in CONDICION.finditer(texto):
        linea = texto.count("\n", 0, condicion.start()) + 1
        dentro = condicion.group(1)
        encontradas += [
            (linea, AVISO_NO_ES_BORRADOR, negacion["receptor"])
            for negacion in NO_ES_BORRADOR.finditer(dentro)
        ]
        for patron in ESTADO_Y_BORRADOR:
            for comparacion in patron.finditer(dentro):
                if comparacion["operador"] == "!=":
                    que = 'estado != "borrador" (usa not ….sin_enviar)'
                else:
                    que = 'estado == "borrador" (usa ….sin_enviar o ….es_borrador)'
                encontradas.append((linea, que, comparacion["receptor"]))
    return encontradas


def _nombres(arbol: ast.AST):
    """Los nombres del código (no su prosa): variables, atributos, imports (también el módulo de
    un `from … import`), argumentos y lookups (`"requisicion__estado"`)."""
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Name):
            yield nodo.id
        elif isinstance(nodo, ast.Attribute):
            yield nodo.attr
        elif isinstance(nodo, ast.alias):
            yield nodo.name
        elif isinstance(nodo, ast.ImportFrom) and nodo.module:
            yield nodo.module
        elif isinstance(nodo, ast.keyword | ast.arg) and nodo.arg:
            yield nodo.arg
        elif isinstance(nodo, ast.Constant) and LOOKUP.match(str(nodo.value)):
            yield nodo.value


def _otros_borradores(relativo: str, nombres: Iterable[str]) -> set[str]:
    """Los receptores cuyo borrador no es el de una requisición en el archivo `relativo`: los de
    su app en `OTROS_BORRADORES`, salvo que su código (`nombres`) trate de requisiciones."""
    receptores = OTROS_BORRADORES.get(relativo.split("/")[0], set())
    if receptores and any(
        palabra in nombre.lower() for nombre in nombres for palabra in DE_REQUISICIONES
    ):
        return set()
    return receptores


def como_no_borrador(relativo: str, texto: str) -> list[str]:
    """Lo que el archivo `relativo` (Python o plantilla) dice «enviada» como «no es borrador»,
    «archivo:línea: qué (usa …)»."""
    if relativo.endswith(".html"):
        por_el_enum, por_el_receptor = [], _en_la_plantilla(texto)
        nombres = CODIGO_DE_PLANTILLA.findall(texto)
    else:
        arbol = ast.parse(texto)
        por_el_enum, por_el_receptor = _por_el_enum(arbol), _no_es_borrador(arbol)
        nombres = _nombres(arbol)
    otros = _otros_borradores(relativo, nombres)
    encontradas = por_el_enum + [
        (linea, que) for linea, que, receptor in por_el_receptor if receptor not in otros
    ]
    return [f"{relativo}:{linea}: {que}" for linea, que in sorted(encontradas)]


def _revisados():
    """El Python y las plantillas del repo, salvo migraciones, pruebas y el modelo de compras."""
    for carpeta, subcarpetas, archivos in os.walk(RAIZ):
        subcarpetas[:] = sorted(c for c in subcarpetas if not c.startswith(".") and c not in FUERA)
        for nombre in sorted(archivos):
            ruta = Path(carpeta) / nombre
            relativo = ruta.relative_to(RAIZ).as_posix()
            es_python = nombre.endswith(".py") and nombre != "conftest.py" and relativo != EL_MODELO
            es_plantilla = nombre.endswith(".html") and "templates" in relativo.split("/")
            if es_python or es_plantilla:
                yield relativo, ruta.read_text(encoding="utf-8")


def test_fuera_del_modelo_de_compras_nadie_dice_enviada_como_no_es_borrador():
    encontradas = [e for relativo, texto in _revisados() for e in como_no_borrador(relativo, texto)]

    assert encontradas == []


def test_la_guarda_revisa_el_python_y_las_plantillas_del_repo():
    revisados = {relativo for relativo, _ in _revisados()}

    assert {
        "compras/saldo.py",
        "config/pendientes.py",
        "programa/propuestas.py",
        "scripts/exportar_diagramas.py",
        "compras/templates/compras/requisicion.html",
        "templates/base.html",
    } <= revisados
    assert revisados.isdisjoint(
        {
            "compras/models.py",
            "compras/migrations/0001_requisiciones.py",
            "compras/tests/test_requisiciones.py",
            "tests/test_un_solo_sin_enviar.py",
            "conftest.py",
        }
    )


def test_la_guarda_ve_distinto_del_borrador():
    codigo = """
if requisicion.estado != EstadoDeRequisicion.BORRADOR:
    avisar(requisicion)
enviadas = [r for r in todas if models.EstadoDeRequisicion.BORRADOR != r.estado]
if r.estado not in (EstadoDeRequisicion.BORRADOR,):
    contar(r)
"""
    assert como_no_borrador("compras/ejemplo.py", codigo) == [
        "compras/ejemplo.py:2: distinto del borrador (usa not in SIN_ENVIAR)",
        "compras/ejemplo.py:4: distinto del borrador (usa not in SIN_ENVIAR)",
        "compras/ejemplo.py:5: distinto del borrador (usa not in SIN_ENVIAR)",
    ]


def test_la_guarda_ve_excluir_el_borrador():
    codigo = """
enviadas = obra.requisiciones.exclude(estado=EstadoDeRequisicion.BORRADOR)
renglones = RenglonDeRequisicion.objects.exclude(
    requisicion__estado__in=[EstadoDeRequisicion.BORRADOR]
)
otras = Requisicion.objects.filter(obra=obra).exclude(Q(estado=EstadoDeRequisicion.BORRADOR))
pedidas = (
    Requisicion.objects.filter(obra=obra)
    .exclude(estado=EstadoDeRequisicion.BORRADOR)
)
"""
    assert como_no_borrador("config/ejemplo.py", codigo) == [
        "config/ejemplo.py:2: excluye el borrador (usa exclude(…__in=SIN_ENVIAR))",
        "config/ejemplo.py:3: excluye el borrador (usa exclude(…__in=SIN_ENVIAR))",
        "config/ejemplo.py:6: excluye el borrador (usa exclude(…__in=SIN_ENVIAR))",
        "config/ejemplo.py:9: excluye el borrador (usa exclude(…__in=SIN_ENVIAR))",
    ]


def test_la_guarda_ve_negar_una_q_del_borrador():
    codigo = """
enviadas = ~Q(requisicion__estado=EstadoDeRequisicion.BORRADOR)
renglones = RenglonDeRequisicion.objects.filter(
    ~models.Q(requisicion__estado__in=(EstadoDeRequisicion.BORRADOR,)), partida=partida
)
"""
    assert como_no_borrador("compras/ejemplo.py", codigo) == [
        "compras/ejemplo.py:2: ~Q del borrador (usa ~Q(…__in=SIN_ENVIAR))",
        "compras/ejemplo.py:4: ~Q del borrador (usa ~Q(…__in=SIN_ENVIAR))",
    ]


def test_la_guarda_ve_el_par_sin_enviar_escrito_a_mano():
    # Afirmado o negado, en una consulta o en una comparación, en cualquier orden: una vez cada uno.
    codigo = """
sin_enviar = obra.requisiciones.filter(
    estado__in=[EstadoDeRequisicion.BORRADOR, EstadoDeRequisicion.PROPUESTA]
)
if r.estado in (models.EstadoDeRequisicion.PROPUESTA, EstadoDeRequisicion.BORRADOR):
    editar(r)
TODOS = {
    EstadoDeRequisicion.ENVIADA, EstadoDeRequisicion.PROPUESTA, EstadoDeRequisicion.BORRADOR
}
if r.estado not in (EstadoDeRequisicion.BORRADOR, EstadoDeRequisicion.PROPUESTA):
    contar(r)
enviadas = RenglonDeRequisicion.objects.exclude(
    requisicion__estado__in=[EstadoDeRequisicion.BORRADOR, EstadoDeRequisicion.PROPUESTA]
)
"""
    assert como_no_borrador("config/ejemplo.py", codigo) == [
        "config/ejemplo.py:3: enumera a mano el par sin enviar (usa SIN_ENVIAR)",
        "config/ejemplo.py:5: enumera a mano el par sin enviar (usa SIN_ENVIAR)",
        "config/ejemplo.py:7: enumera a mano el par sin enviar (usa SIN_ENVIAR)",
        "config/ejemplo.py:10: enumera a mano el par sin enviar (usa SIN_ENVIAR)",
        "config/ejemplo.py:13: enumera a mano el par sin enviar (usa SIN_ENVIAR)",
    ]


def test_una_coleccion_con_solo_uno_de_los_dos_no_enumera_el_par():
    codigo = """
borradores = obra.requisiciones.filter(estado__in=[EstadoDeRequisicion.BORRADOR])
if r.estado in (EstadoDeRequisicion.PROPUESTA, EstadoDeRequisicion.ENVIADA):
    revisar(r)
mezcla = (EstadoDeContrato.BORRADOR, EstadoDeRequisicion.PROPUESTA)
if r.estado not in (EstadoDeRequisicion.BORRADOR,):
    contar(r)
enviadas = obra.requisiciones.exclude(estado__in=[EstadoDeRequisicion.BORRADOR])
"""
    # Negadas, siguen marcándose como lo que son.
    assert como_no_borrador("config/ejemplo.py", codigo) == [
        "config/ejemplo.py:6: distinto del borrador (usa not in SIN_ENVIAR)",
        "config/ejemplo.py:8: excluye el borrador (usa exclude(…__in=SIN_ENVIAR))",
    ]


def test_la_guarda_ve_no_es_borrador_en_python():
    codigo = """
if not requisicion.es_borrador:
    raise Rechazada("Ya se envió.")
cancela = es_quien_pidio and not renglon.requisicion.es_borrador
"""
    assert como_no_borrador("programa/ejemplo.py", codigo) == [
        "programa/ejemplo.py:2: not ….es_borrador (usa not ….sin_enviar)",
        "programa/ejemplo.py:4: not ….es_borrador (usa not ….sin_enviar)",
    ]


def test_la_guarda_ve_las_copias_en_las_plantillas():
    plantilla = """<h1>{% if not requisicion.es_borrador %}{{ requisicion.folio }}{% endif %}</h1>
{% if requisicion.estado != "borrador" %}<span>{{ requisicion.folio }}</span>
{% elif not renglon.requisicion.es_borrador and renglon.motivo %}{{ renglon.motivo }}
{% endif %}
<p>{% if hay and 'borrador' == r.estado %}Sin enviar{% endif %}</p>
"""
    assert como_no_borrador("programa/templates/programa/ejemplo.html", plantilla) == [
        "programa/templates/programa/ejemplo.html:1: not ….es_borrador (usa not ….sin_enviar)",
        'programa/templates/programa/ejemplo.html:2: estado != "borrador" (usa not ….sin_enviar)',
        "programa/templates/programa/ejemplo.html:3: not ….es_borrador (usa not ….sin_enviar)",
        'programa/templates/programa/ejemplo.html:5: estado == "borrador" '
        "(usa ….sin_enviar o ….es_borrador)",
    ]


def test_en_cobro_y_en_subcontratos_el_borrador_es_otro():
    codigo = """
if not estimacion.es_borrador:
    raise Rechazada("Ya se emitió.")
"""
    plantilla = '{% if contrato.estado == "borrador" and contrato.motivo_del_rechazo %}·{% endif %}'
    assert como_no_borrador("cobro/emision.py", codigo) == []
    assert como_no_borrador("subcontratos/estimaciones.py", codigo) == []
    assert como_no_borrador("subcontratos/templates/subcontratos/contratos.html", plantilla) == []
    # Lo mismo se marca en una app con requisiciones, o donde el archivo nombra una.
    assert como_no_borrador("programa/ejemplo.py", codigo) == [
        "programa/ejemplo.py:2: not ….es_borrador (usa not ….sin_enviar)"
    ]
    con_requisiciones = codigo + "pedidas = obra.requisiciones.filter(semana=semana)\n"
    assert como_no_borrador("cobro/ejemplo.py", con_requisiciones) == [
        "cobro/ejemplo.py:2: not ….es_borrador (usa not ….sin_enviar)"
    ]
    con_una_requisicion = plantilla + "\n<p>{{ renglon.requisicion.folio }}</p>\n"
    assert como_no_borrador("subcontratos/templates/subcontratos/x.html", con_una_requisicion) == [
        'subcontratos/templates/subcontratos/x.html:1: estado == "borrador" '
        "(usa ….sin_enviar o ….es_borrador)"
    ]


def test_en_cobro_y_en_subcontratos_solo_pasan_los_borradores_de_hoy():
    # Otro receptor no es la estimación ni el contrato: puede ser una requisición.
    otro_receptor = """
def f(pedida):
    if not pedida.es_borrador:
        avisar(pedida)
"""
    assert como_no_borrador("cobro/x.py", otro_receptor) == [
        "cobro/x.py:3: not ….es_borrador (usa not ….sin_enviar)"
    ]
    # Importar de compras cuenta como nombrar una requisición, aunque el receptor sea de hoy.
    importa_de_compras = """
from compras.models import SIN_ENVIAR

if not estimacion.es_borrador and not p.es_borrador:
    contar(p, SIN_ENVIAR)
"""
    assert como_no_borrador("cobro/x.py", importa_de_compras) == [
        "cobro/x.py:4: not ….es_borrador (usa not ….sin_enviar)",
        "cobro/x.py:4: not ….es_borrador (usa not ….sin_enviar)",
    ]
    otra_plantilla = (
        '{% if not pedida.es_borrador or pedida.estado == "borrador" %}·{% endif %}\n'
        '{% if "borrador" != p.estado %}·{% endif %}\n'
    )
    assert como_no_borrador("subcontratos/templates/subcontratos/x.html", otra_plantilla) == [
        'subcontratos/templates/subcontratos/x.html:1: estado == "borrador" '
        "(usa ….sin_enviar o ….es_borrador)",
        "subcontratos/templates/subcontratos/x.html:1: not ….es_borrador (usa not ….sin_enviar)",
        'subcontratos/templates/subcontratos/x.html:2: estado != "borrador" (usa not ….sin_enviar)',
    ]
    # Cada app con los suyos: `contrato` es de subcontratos, no de cobro.
    contrato = "if not contrato.es_borrador:\n    raise Rechazada('Ya se firmó.')\n"
    assert como_no_borrador("subcontratos/contratos.py", contrato) == []
    assert como_no_borrador("cobro/contratos.py", contrato) == [
        "cobro/contratos.py:1: not ….es_borrador (usa not ….sin_enviar)"
    ]


def test_la_guarda_deja_pasar_lo_permitido():
    codigo = """
borrador, _ = Requisicion.objects.get_or_create(
    obra=obra, pedida_por=quien, estado=EstadoDeRequisicion.BORRADOR
)
mio = Requisicion.objects.filter(estado=EstadoDeRequisicion.BORRADOR, pedida_por=quien.pk)
nueva.estado = EstadoDeRequisicion.BORRADOR
es_mio = requisicion.estado == EstadoDeRequisicion.BORRADOR and mio
cual = "El borrador" if requisicion.es_borrador else "La propuesta"
if requisicion.es_borrador and quien != requisicion.pedida_por:
    raise Rechazada("El borrador es de otro.")
enviadas = obra.requisiciones.exclude(estado__in=SIN_ENVIAR)
if not requisicion.sin_enviar or requisicion.estado != EstadoDeRequisicion.ENVIADA:
    raise Rechazada("Ya se pidió.")
emitidas = Estimacion.objects.exclude(estado=EstadoDeEstimacion.BORRADOR)
if estimacion.estado != EstadoDeEstimacion.BORRADOR:
    raise Rechazada("Ya se emitió.")
if requisicion.estado != EstadoDeRequisicion.BORRADOR:
    raise Rechazada("Esta sí se marca.")
"""
    plantilla = """<h1>{% if r.es_borrador %}Borrador{% elif r.es_propuesta %}Propuesta{% endif %}
</h1>
{% if not requisicion.sin_enviar %}<span class="folio">{{ requisicion.folio }}</span>{% endif %}
<span class="etiqueta etiqueta--{{ requisicion.estado }}">{{ requisicion.get_estado_display }}
</span>
{% if renglon.estado == "rechazado" %}Rechazó{% endif %}
{% if borrador %}<a href="{% url 'compras:requisicion' borrador.pk %}">Seguir con mi borrador
</a>{% endif %}
{% if requisicion.estado != "borrador" %}Esta sí se marca.{% endif %}
"""
    assert como_no_borrador("compras/ejemplo.py", codigo) == [
        "compras/ejemplo.py:17: distinto del borrador (usa not in SIN_ENVIAR)"
    ]
    assert como_no_borrador("compras/templates/compras/ejemplo.html", plantilla) == [
        'compras/templates/compras/ejemplo.html:9: estado != "borrador" (usa not ….sin_enviar)'
    ]

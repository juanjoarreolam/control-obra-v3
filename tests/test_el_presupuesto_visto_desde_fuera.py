"""Compras y el almacén ven la partida de control desde fuera: lo que necesitan del presupuesto
se lo preguntan a `presupuesto.vigente` (posiciones, si admite cargos, su explosión sin
anidadas, su ruta en el lote, lo que hay que traer para nombrarla) y no leen cómo está hecho
por dentro (spec #79, fase 4):

- la rama modelo (`modelo`, `replicas`, `rama_modelo`): las posiciones son de `vigente`;
- el presupuesto del renglón (`renglon.presupuesto`, `renglon__presupuesto`): el de una partida
  es `partida.presupuesto`, y `vigente` agrupa por presupuesto por dentro;
- el renglón del lote (`lote.renglon`, `lote__renglon`): el nombre es `lote.nombre` y lo que
  hay que traer para él, `vigente.para_nombrar`;
- el agrupador y los conceptos de una partida (`partida.agrupador`, `partida.conceptos`,
  `renglon.en_la_partida`, `renglon.partidas_de_varios_conceptos`; spec #375): si es de varios
  conceptos lo dice `partida.es_de_varios_conceptos`, su nombre `partida.nombre` (con
  `vigente.para_nombrar`) y lo que ocupa en el árbol, `vigente`;
- `vigente` por renglones sueltos (`renglon`, `raiz`, `explosion`, `retirado`, `arbol`…): sus
  pruebas eligen partidas por ID de Opus con `presupuesto.tests.utiles.renglon_de_opus`.

En el código y en las plantillas; no en las pruebas ni en las migraciones. Y `vigente` no tiene
funciones sin usos fuera de las pruebas (criterio de #171): un pass-through que solo usan las
pruebas se quita y sus pruebas van a la interface real."""

import ast
import inspect
import itertools
import re
from pathlib import Path

from tests.arquitectura import CAPAS

RAIZ = Path(__file__).resolve().parent.parent
APPS = CAPAS[CAPAS.index("presupuesto") + 1 :]  # las que ven el presupuesto desde fuera
RAMA_MODELO = {"modelo", "modelo_id", "replicas", "rama_modelo", "rama_modelo_id"}
DEL_RENGLON = {"presupuesto", "presupuesto_id"}
DEL_LOTE = {"renglon", "renglon_id"}
# Los de la partida se buscan después de `partida`: un contrato o una estimación tienen los suyos.
DE_LA_PARTIDA = {"agrupador", "agrupador_id", "conceptos"}
DE_LOS_CONCEPTOS = {"en_la_partida", "partidas_de_varios_conceptos"}
RENGLONES_SUELTOS = {"renglon", "raiz", "explosion", "retirado", "retirados", "arbol", "Arbol"}
LOOKUP = re.compile(r"^[a-z_]+$")
EN_PLANTILLAS = re.compile(
    r"\.renglon\.presupuesto|\.lote\.renglon|\.(modelo|modelo_id|replicas|rama_modelo)\b"
    r"|\bpartida\.(agrupador|agrupador_id|conceptos)\b"
    r"|\.(en_la_partida|partidas_de_varios_conceptos)\b"
)
DE_VARIOS_CONCEPTOS = "el agrupador o los conceptos de una partida"


def _nombre(nodo: ast.AST) -> str | None:
    """`lote` en `lote.renglon` y en `salida.lote.renglon`."""
    if isinstance(nodo, ast.Name):
        return nodo.id
    if isinstance(nodo, ast.Attribute):
        return nodo.attr
    return None


def _por_dentro_en_un_lookup(lookup: str) -> str | None:
    if not LOOKUP.match(lookup) or "__" not in lookup:
        return None
    partes = lookup.split("__")
    pares = set(itertools.pairwise(partes))
    if RAMA_MODELO & set(partes):
        return "la rama modelo"
    if ("renglon", "presupuesto") in pares:
        return "el presupuesto del renglón"
    if ("lote", "renglon") in pares:
        return "el renglón del lote"
    if DE_LOS_CONCEPTOS & set(partes) or any(("partida", a) in pares for a in DE_LA_PARTIDA):
        return DE_VARIOS_CONCEPTOS
    return None


def lecturas_por_dentro(relativo: str, codigo: str) -> list[str]:
    """Lo que el módulo `relativo` lee del presupuesto por dentro, «archivo:línea: qué»."""
    encontradas = []
    for nodo in ast.walk(ast.parse(codigo)):
        que = None
        if isinstance(nodo, ast.Attribute):
            de = _nombre(nodo.value)
            if nodo.attr in RAMA_MODELO:
                que = "la rama modelo"
            elif nodo.attr in DEL_RENGLON and de == "renglon":
                que = "el presupuesto del renglón"
            elif nodo.attr in DEL_LOTE and de == "lote":
                que = "el renglón del lote"
            elif nodo.attr in DE_LOS_CONCEPTOS or (nodo.attr in DE_LA_PARTIDA and de == "partida"):
                que = DE_VARIOS_CONCEPTOS
            elif nodo.attr in RENGLONES_SUELTOS and de == "vigente":
                que = f"vigente.{nodo.attr} (un renglón suelto)"
        elif isinstance(nodo, ast.ImportFrom) and nodo.module == "presupuesto.vigente":
            sueltos = sorted(RENGLONES_SUELTOS & {a.name for a in nodo.names})
            que = f"vigente.{', '.join(sueltos)} (un renglón suelto)" if sueltos else None
        elif isinstance(nodo, ast.ImportFrom) and nodo.module == "presupuesto":
            que = "presupuesto.versiones" if "versiones" in {a.name for a in nodo.names} else None
        elif isinstance(nodo, ast.Constant) and isinstance(nodo.value, str):
            que = _por_dentro_en_un_lookup(nodo.value)
        elif isinstance(nodo, ast.keyword) and nodo.arg:
            que = _por_dentro_en_un_lookup(nodo.arg)
        if que:
            encontradas.append((nodo.lineno, f"{relativo}:{nodo.lineno}: {que}"))
    return [encontrada for _, encontrada in sorted(encontradas)]


def lecturas_en_la_plantilla(relativo: str, texto: str) -> list[str]:
    return [
        f"{relativo}:{numero}: {encontrada.group(0)}"
        for numero, linea in enumerate(texto.splitlines(), start=1)
        for encontrada in EN_PLANTILLAS.finditer(linea)
    ]


def _archivos(patron: str):
    for app in APPS:
        for archivo in sorted((RAIZ / app).rglob(patron)):
            relativo = archivo.relative_to(RAIZ).as_posix()
            if "/tests/" not in relativo and "/migrations/" not in relativo:
                yield relativo, archivo.read_text(encoding="utf-8")


def test_compras_y_el_almacen_no_leen_el_presupuesto_por_dentro():
    encontradas = [
        e for relativo, codigo in _archivos("*.py") for e in lecturas_por_dentro(relativo, codigo)
    ]
    encontradas += [
        e
        for relativo, texto in _archivos("*.html")
        for e in lecturas_en_la_plantilla(relativo, texto)
    ]

    assert encontradas == []


def _usos_de_produccion() -> set[str]:
    """Los nombres de `vigente` que usa el código (no las pruebas) de todas las apps."""
    usados = set()
    for app in (*CAPAS, "config"):
        for archivo in sorted((RAIZ / app).rglob("*.py")):
            relativo = archivo.relative_to(RAIZ).as_posix()
            if "/tests/" in relativo or "/migrations/" in relativo:
                continue
            for nodo in ast.walk(ast.parse(archivo.read_text(encoding="utf-8"))):
                if isinstance(nodo, ast.Attribute) and _nombre(nodo.value) == "vigente":
                    usados.add(nodo.attr)
                elif isinstance(nodo, ast.ImportFrom) and nodo.module == "presupuesto.vigente":
                    usados |= {a.name for a in nodo.names}
    return usados


def test_vigente_no_tiene_funciones_que_solo_usen_las_pruebas():
    from presupuesto import vigente

    funciones = {n for n in vigente.__all__ if inspect.isfunction(getattr(vigente, n))}

    assert sorted(funciones - _usos_de_produccion()) == []


def test_la_guarda_ve_la_rama_modelo_el_presupuesto_del_renglon_y_el_renglon_del_lote():
    codigo = """
clave = partida.modelo_id or partida.pk
presupuesto = partida.renglon.presupuesto
inicio = partida.lote.renglon_id
consulta.select_related("renglon__presupuesto", "partida__lote__renglon")
PartidaDeControl.objects.filter(renglon__presupuesto__obra=obra)
explosion = vigente.explosion(vigente.raiz(presupuesto))
from presupuesto.vigente import retirado
"""
    assert [e.split(": ", 1)[0] for e in lecturas_por_dentro("compras/ejemplo.py", codigo)] == [
        "compras/ejemplo.py:2",
        "compras/ejemplo.py:3",
        "compras/ejemplo.py:4",
        "compras/ejemplo.py:5",
        "compras/ejemplo.py:5",
        "compras/ejemplo.py:6",
        "compras/ejemplo.py:7",
        "compras/ejemplo.py:7",
        "compras/ejemplo.py:8",
    ]
    assert lecturas_en_la_plantilla("compras/x.html", "{{ c.partida.renglon.presupuesto }}")


def test_la_guarda_ve_el_agrupador_y_los_conceptos_de_una_partida():
    codigo = """
agrupador = partida.agrupador_id or salida.partida.agrupador
cuantos = partida.conceptos.count()
juntada = renglon.en_la_partida.partida
juntadas = renglon.partidas_de_varios_conceptos.all()
consulta.select_related("partida__agrupador")
RenglonDeRequisicion.objects.filter(partida__conceptos__renglon__in=renglones)
Renglon.objects.filter(en_la_partida__isnull=True)
"""
    assert [e.split(": ", 1)[0] for e in lecturas_por_dentro("compras/ejemplo.py", codigo)] == [
        "compras/ejemplo.py:2",
        "compras/ejemplo.py:2",
        "compras/ejemplo.py:3",
        "compras/ejemplo.py:4",
        "compras/ejemplo.py:5",
        "compras/ejemplo.py:6",
        "compras/ejemplo.py:7",
        "compras/ejemplo.py:8",
    ]
    for plantilla in (
        "{{ c.partida.agrupador }}",
        "{% for concepto in partida.conceptos.all %}",
        "{{ renglon.en_la_partida.partida }}",
        "{{ r.partidas_de_varios_conceptos.count }}",
    ):
        assert lecturas_en_la_plantilla("compras/x.html", plantilla), plantilla


def test_la_guarda_deja_nombrar_y_preguntar_a_vigente():
    codigo = """
consulta.select_related("insumo", *vigente.para_nombrar(partida="partida", lote="lote"))
nombre = f"{partida.presupuesto.nombre} · {salida.cargado_a} · {lote.nombre}"
cargos = vigente.admite_cargos(obra, partidas)
explosiones = vigente.explosion_por_partida([partida])
de_pedido = renglones[recibido.renglon_id]
de_varios = partida.es_de_varios_conceptos
cuantos = contrato.conceptos.count()
Contrato.objects.filter(conceptos__clave="C-1")
"""
    assert lecturas_por_dentro("compras/ejemplo.py", codigo) == []
    # Los conceptos de un contrato o de un agrupador de los reportes no son los de una partida.
    plantilla = "{{ agrupador.agrupador.renglon_id }}{% for c in agrupador.conceptos %}"
    assert lecturas_en_la_plantilla("reportes/x.html", plantilla) == []

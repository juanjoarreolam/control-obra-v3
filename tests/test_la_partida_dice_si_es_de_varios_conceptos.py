"""Una partida de control dice ella misma si es de varios conceptos y de qué renglón toma su
lugar en el árbol (ADR 0020): `PartidaDeControl.es_de_varios_conceptos` (no tiene renglón
propio) y `PartidaDeControl.renglon_o_agrupador_id` (el suyo o, en una de varios conceptos, su
agrupador). Son una sola copia de cada regla, en `presupuesto/models.py`.

Lo que esta guarda busca en el código de `presupuesto` fuera de `models.py` (no en las pruebas
ni en las migraciones):

- preguntar si `renglon_id` es o no es None;
- un lookup `renglon__isnull`;
- `renglon_id or agrupador_id`."""

import ast
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DONDE_VIVE = "presupuesto/models.py"


def _attr(nodo: ast.AST) -> str | None:
    return nodo.attr if isinstance(nodo, ast.Attribute) else None


def copias_de_la_regla(relativo: str, codigo: str) -> list[str]:
    """Dónde el módulo `relativo` reescribe una de las dos reglas, «archivo:línea: qué»."""
    encontradas = []
    for nodo in ast.walk(ast.parse(codigo)):
        que = None
        if isinstance(nodo, ast.Compare):
            lados = [nodo.left, *nodo.comparators]
            if (
                any(_attr(lado) == "renglon_id" for lado in lados)
                and any(isinstance(op, ast.Is | ast.IsNot) for op in nodo.ops)
                and any(isinstance(lado, ast.Constant) and lado.value is None for lado in lados)
            ):
                que = "si es de varios conceptos"
        elif isinstance(nodo, ast.BoolOp) and isinstance(nodo.op, ast.Or):
            if {"renglon_id", "agrupador_id"} <= {_attr(valor) for valor in nodo.values}:
                que = "su renglón o su agrupador"
        elif isinstance(nodo, ast.keyword) and nodo.arg and nodo.arg.endswith("renglon__isnull"):
            que = "si es de varios conceptos"
        elif isinstance(nodo, ast.Constant) and isinstance(nodo.value, str):
            if nodo.value.endswith("renglon__isnull"):
                que = "si es de varios conceptos"
        if que:
            encontradas.append((nodo.lineno, f"{relativo}:{nodo.lineno}: {que}"))
    return [encontrada for _, encontrada in sorted(encontradas)]


def _modulos():
    for archivo in sorted((RAIZ / "presupuesto").rglob("*.py")):
        relativo = archivo.relative_to(RAIZ).as_posix()
        if "/tests/" in relativo or "/migrations/" in relativo or relativo == DONDE_VIVE:
            continue
        yield relativo, archivo.read_text(encoding="utf-8")


def test_presupuesto_le_pregunta_a_la_partida_si_es_de_varios_conceptos():
    copias = [e for relativo, codigo in _modulos() for e in copias_de_la_regla(relativo, codigo)]

    assert copias == []


def test_la_guarda_ve_las_copias_de_las_dos_reglas():
    codigo = """
de_varios = partida.renglon_id is None
propias = [p for p in partidas if p.renglon_id is not None]
PartidaDeControl.objects.filter(presupuesto=presupuesto, renglon__isnull=True)
consulta.filter(Q(("partida__renglon__isnull", True)))
lote = arbol.lote_de(partida.renglon_id or partida.agrupador_id)
"""
    assert [e.split(": ", 1)[0] for e in copias_de_la_regla("presupuesto/x.py", codigo)] == [
        "presupuesto/x.py:2",
        "presupuesto/x.py:3",
        "presupuesto/x.py:4",
        "presupuesto/x.py:5",
        "presupuesto/x.py:6",
    ]


def test_la_guarda_deja_preguntarle_a_la_partida_y_a_otros_renglones():
    codigo = """
de_varios = partida.es_de_varios_conceptos
lote = arbol.lote_de(partida.renglon_o_agrupador_id)
sin_padre = nodo.padre is None
otro = lote.renglon_id == nodo.renglon_id
"""
    assert copias_de_la_regla("presupuesto/x.py", codigo) == []

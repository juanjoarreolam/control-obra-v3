"""En qué no dicen lo mismo dos obras de una misma clave: su unidad de Opus o su descripción. Los
insumos son por obra y clave, y en un almacén que surte a varias la misma clave es una sola
existencia (ADR 0038): la unidad tiene que ser la misma en todas; otra descripción se enseña.

    unidades_distintas(por_mover, almacen) -> [Diferencia]  # lo que impide conectar esas obras
    descripciones_distintas(obra, almacen) -> [Diferencia]  # lo que se confirma al conectar
    huella(diferencias) -> str                              # las que se vieron al confirmar
    choques(obra, almacen, insumos) -> [ChoqueEntreObras]   # lo de un archivo, antes de publicarlo
    Diferencia(.clave, .alla, .aqui)

Las llama `almacen.almacenes`, al conectar una obra y al publicar en una que comparte almacén, con
la misma regla (`_distintas`) y solo de lo que se almacena: una clave que se compra en alguna de las
dos partes o que ya se movió. Aquí no se bloquea nada ni se decide qué obras surte cada almacén."""

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from django.db.models import Exists, OuterRef, Q, QuerySet, Subquery

from almacen.models import Almacen, Existencia, Movimiento
from obras.models import Obra
from presupuesto import unidad_de_opus
from presupuesto.models import Insumo, que_se_compran, se_compra
from presupuesto.publicacion import ChoqueEntreObras


@dataclass(frozen=True)
class Diferencia:
    """Una clave que se almacena y no dice lo mismo en la obra que se mueve o que publica (`aqui`)
    que en una de las del almacén (`alla`): los dos insumos."""

    clave: str
    alla: Insumo
    aqui: Insumo


def unidades_distintas(por_mover: list[Obra], almacen: Almacen) -> list[Diferencia]:
    """Las claves que se almacenan y en alguna de `por_mover` están en otra unidad de Opus que en
    las obras de `almacen`, por clave."""
    return _diferencias(por_mover, almacen, "unidad", unidad_de_opus.normalizada)


def descripciones_distintas(obra: Obra, almacen: Almacen) -> list[Diferencia]:
    """Las claves que se almacenan y en `obra` traen otra descripción que en las obras de `almacen`,
    por clave: una por cada descripción distinta. Mayúsculas y espacios de más no la hacen otra."""
    return _diferencias([obra], almacen, "descripcion", _descripcion)


def huella(diferencias: list[Diferencia]) -> str:
    """Lo que se confirma: qué claves y con qué descripciones. Cambia si cambia cualquiera."""
    vistas = [
        [d.clave, d.alla.obra_id, d.alla.descripcion, d.aqui.obra_id, d.aqui.descripcion]
        for d in diferencias
    ]
    return hashlib.sha256(json.dumps(vistas).encode()).hexdigest()


def choques(obra: Obra, almacen: Almacen, insumos: list[Insumo]) -> list[ChoqueEntreObras]:
    """Las claves de `insumos` (sin guardar, como quedarían en la obra al publicar) que se almacenan
    y no dicen lo que en `almacen`, el que comparte, con la regla de conectar; cada una con todas
    las demás obras donde es distinta, por nombre.

    Una clave se almacena si se compra en esta obra o en alguna de las demás, o si ya se movió: con
    que una la reciba, nadie la podría sacar si otra la tiene en otra unidad (`claves`), aunque ahí
    vaya en porcentaje o sea mano de obra.

    La unidad del almacén es la de lo que ya se movió (la del insumo del último movimiento, aunque
    sea de esta obra y ninguna otra tenga la clave: cambiarla cambiaría cómo se lee la existencia
    común) o, si la clave no se ha movido, la de las demás obras: primero, las que la compran."""
    claves = {insumo.clave for insumo in insumos}
    unidades_movidas = _unidades_del_ultimo_movimiento(almacen, claves)
    de_otras_obras = list(
        Insumo.objects.filter(
            obra__in=almacen.ligas.exclude(obra=obra).values("obra"), clave__in=claves
        )
        .select_related("obra")
        .order_by("obra__nombre")
    )
    se_almacenan = unidades_movidas.keys() | {
        i.clave for i in (*insumos, *de_otras_obras) if se_compra(i)
    }
    de_aqui = [i for i in insumos if i.clave in se_almacenan]
    de_alla = [i for i in de_otras_obras if i.clave in se_almacenan]
    # Al revés: la primera que se escribe aquí es la última que cuenta.
    primero_las_que_la_compran = sorted(de_alla, key=lambda i: not se_compra(i))
    unidades = {i.clave: i.unidad for i in reversed(primero_las_que_la_compran)}
    unidades |= unidades_movidas
    chocan = {
        i.clave
        for i in de_aqui
        if i.clave in unidades and not unidad_de_opus.misma(i.unidad, unidades[i.clave])
    }
    otra_unidad = _por_clave(_distintas(de_aqui, de_alla, "unidad", unidad_de_opus.normalizada))
    otra_descripcion = _por_clave(_distintas(de_aqui, de_alla, "descripcion", _descripcion))
    return [
        ChoqueEntreObras(
            clave,
            unidad=unidades[clave] if clave in chocan else None,
            en_otra_unidad=otra_unidad.get(clave, []) if clave in chocan else [],
            con_otra_descripcion=otra_descripcion.get(clave, []),
        )
        for clave in sorted(chocan | otra_descripcion.keys())
    ]


def _por_clave(diferencias: list[Diferencia]) -> dict[str, list[Insumo]]:
    """Los insumos de las otras obras de `diferencias`, por clave y sin repetir."""
    por_clave: dict[str, dict[int, Insumo]] = {}
    for d in diferencias:
        por_clave.setdefault(d.clave, {})[d.alla.pk] = d.alla
    return {clave: list(insumos.values()) for clave, insumos in por_clave.items()}


def _unidades_del_ultimo_movimiento(almacen: Almacen, claves: Iterable[str]) -> dict[str, str]:
    """{clave: unidad de Opus del insumo de su último movimiento en el almacén}, de las `claves` que
    ya se movieron."""
    ultimo = Movimiento.objects.filter(existencia=OuterRef("pk")).order_by("-pk")
    return dict(
        Existencia.objects.filter(almacen=almacen, clave__in=claves)
        .annotate(unidad=Subquery(ultimo.values("insumo__unidad")[:1]))
        .exclude(unidad=None)
        .values_list("clave", "unidad")
    )


def _diferencias(
    por_mover: list[Obra], almacen: Almacen, campo: str, como_se_compara: Callable[[str], str]
) -> list[Diferencia]:
    """Las claves que se almacenan y cuyo `campo`, visto con `como_se_compara`, no es el mismo en
    `por_mover` que en las obras de `almacen`, por clave y sin repetir lo que ya se dijo. Dos
    consultas: la primera deja solo las escritas distinto, que son pocas."""
    de_alla = Insumo.objects.filter(obra__in=almacen.ligas.values("obra"))
    la_misma_clave = de_alla.filter(clave=OuterRef("clave"))
    escritas_distinto = Insumo.objects.filter(
        Exists(la_misma_clave.filter(~Q(**{campo: OuterRef(campo)}))), obra__in=por_mover
    )
    de_aqui = list(
        _que_se_almacenan(escritas_distinto, la_misma_clave, _movidas(almacen))
        .select_related("obra")
        .order_by("clave", "obra__nombre")
    )
    las_mismas_claves = (
        de_alla.filter(clave__in={i.clave for i in de_aqui})
        .select_related("obra")
        .order_by("obra__nombre")
    )
    halladas = {}
    for d in _distintas(de_aqui, las_mismas_claves, campo, como_se_compara):
        halladas.setdefault((d.aqui.pk, como_se_compara(getattr(d.alla, campo))), d)
    return list(halladas.values())


def _distintas(
    de_aqui: Iterable[Insumo],
    de_alla: Iterable[Insumo],
    campo: str,
    como_se_compara: Callable[[str], str],
) -> list[Diferencia]:
    """Cada pareja de la misma clave cuyo `campo`, visto con `como_se_compara`, no es el mismo, en
    el orden de `de_aqui` y luego de `de_alla`: la comparación de conectar y de publicar."""
    por_clave: dict[str, list[Insumo]] = {}
    for insumo in de_alla:
        por_clave.setdefault(insumo.clave, []).append(insumo)
    return [
        Diferencia(aqui.clave, alla, aqui)
        for aqui in de_aqui
        for alla in por_clave.get(aqui.clave, [])
        if como_se_compara(getattr(aqui, campo)) != como_se_compara(getattr(alla, campo))
    ]


def _movidas(almacen: Almacen) -> QuerySet:
    """Las claves que ya se movieron en el almacén."""
    con_movimientos = Exists(Movimiento.objects.filter(existencia=OuterRef("pk")))
    return Existencia.objects.filter(con_movimientos, almacen=almacen).values_list(
        "clave", flat=True
    )


def _que_se_almacenan(
    insumos: QuerySet[Insumo], la_misma_clave: QuerySet[Insumo], movidas: QuerySet
) -> QuerySet[Insumo]:
    """De `insumos`, los de una clave que se almacena: se compra (`presupuesto.models.se_compra`; un
    oficial en JOR y en HR no cuenta) en su obra o en una del almacén (`la_misma_clave`, la
    subconsulta de esa clave en ellas), o ya se movió en él (`movidas`), aunque una versión nueva le
    haya cambiado el tipo."""
    return (
        que_se_compran(insumos)
        | insumos.filter(Exists(que_se_compran(la_misma_clave)))
        | insumos.filter(clave__in=movidas)
    )


def _descripcion(texto: str) -> str:
    return " ".join(texto.split()).casefold()

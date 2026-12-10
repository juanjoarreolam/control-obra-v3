"""Las dos consultas caras del presupuesto, contadas por lo que cada una trae y no por la forma de
su SQL, para que una prueba cuente cuántas veces una pantalla las hace (spec #581; #601, #599):

    with anotar_consultas() as consultas: -> cada consulta de la conexión, en orden:
                                       `Consulta(sql, filas, trajo)`, su SQL con sus valores, las
                                       filas que contó el cursor y, al salir del `with`, lo que
                                       trajo (`Trajo`)
    contar(consultas)               -> Conteo(arboles, lecturas), de lo anotado o de cualquier
                                       parte de ello (`consultas[i:j]`, una comprensión)
    partidas_leidas(consultas, de=None) -> cuántas partidas trajeron, todas o unas cuantas; con
                                       `de` (un presupuesto o su pk), las de él
    renglones_leidos(consultas)     -> cuántos renglones de versión trajeron, todos o un tramo
    alrededor_del_candado(consultas, de=None) -> (lo de antes, lo de después) del candado de la
                                       obra o, con `de` (un modelo), del primero de su tabla
    roles_leidos(consultas, de=None) -> cuántas consultas leen roles asignados, de quien sea o,
                                       con `de` (un usuario o su pk), los de él (spec #702)
    lecturas_de(consultas, modelo)  -> cuántas consultas leen de la tabla del modelo (el saldo
                                       inicial de avance, una vez por pantalla: spec #792)
    altas_de(consultas, modelo)     -> cuántas consultas dan de alta filas en la tabla del modelo
                                       (el token del doble envío, que se aparta después del
                                       candado del documento: ADR 0010)

«Anotar» y no «capturar»: capturar es lo que se hace con el avance.

- Un **árbol** es una consulta que trae todos los renglones de una versión (los de
  `presupuesto_renglondeversion` de esa versión), por el camino que sea: `versiones.arbol_de` sin
  `tramos` o con uno desde la raíz.
- Una **lectura de todas las partidas** es una consulta que trae todas las partidas vigentes de
  un presupuesto, o más, por el camino que sea: `vigente.partidas` sin `solo`, el tramo desde la
  raíz, la lista de pk con todas, la lectura ligera con las retiradas, las de la obra, las de sus
  lotes, sin su pk, de a poco (`iterator`) o en dos mitades (`union`).

Lo que trajo cada consulta se averigua al salir del `with`, fuera de lo anotado: la que trae
filas de esa tabla (la lee en su superficie, el SQL sin sus subconsultas, y selecciona alguna de
sus columnas) se vuelve a correr pidiéndole además, de cada fila, su pk y su presupuesto o su
versión. Las filas son de su tabla: un conteo, un `exists` o una suma no traen partidas ni
renglones (Postgres no les da el pk de cada fila), ni una lista `distinct` de otra columna. Trae
todas las de un presupuesto si trae todas sus vigentes de antes o todas las de después de lo
anotado: una petición que elige o quita partidas sigue viendo la lectura de todas, antes o
después del cambio. Una consulta de partidas que después, dentro del mismo `with`, se borran,
se vuelve a correr sin ellas.

Una **lectura de roles asignados** es una consulta que trae filas de la tabla de asignaciones
(`obras.models.Asignacion`: la lee en su superficie y selecciona alguna de sus columnas), como la
fuente de `cuentas.permisos`. Lee los de un usuario si se acota a él (`usuario_id = n` o
`IN (…)`, aunque no tenga ninguno) o si trajo alguna fila suya; la de una obra o la de todos lee
los de cada usuario que trajo. Un conteo, un `exists` o la subconsulta de otra (los usuarios con
rol en la obra) no leen roles.

Lo usa también `scripts/medir_pantallas.py`."""

import re
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import NamedTuple

_PARTIDAS = ("presupuesto_partidadecontrol", "presupuesto_id")  # la tabla y de quién es cada fila
_RENGLONES = ("presupuesto_renglondeversion", "version_id")
_ASIGNACIONES = ("obras_asignacion", "usuario_id")  # los roles asignados, y de quién es cada uno
_ACOTADA_A = re.compile(r'"obras_asignacion"\."usuario_id" (?:= (\d+)\b|IN \(([\d, ]+)\))')
_COMPUESTA = re.compile(r"\b(?:UNION|INTERSECT|EXCEPT)(?: ALL)?\b")
_DESDE = re.compile(r" FROM ")
_CURSOR = re.compile(r'^DECLARE "[^"]*" [A-Z ]*?CURSOR(?: WITH(?:OUT)? HOLD)? FOR ')


@dataclass(frozen=True)
class Trajo:
    """Lo que trajo una consulta, sabido al salir de `anotar_consultas`."""

    partidas: Mapping[int, int] = field(default_factory=dict)  # por presupuesto, cuántas
    todas_de: frozenset[int] = frozenset()  # los presupuestos de los que trajo todas las vigentes
    renglones: int = 0  # cuántos renglones de versión
    arbol: bool = False  # si trajo todos los de alguna versión
    roles: frozenset[int] | None = None  # si lee roles asignados, de qué usuarios


class Consulta(NamedTuple):
    sql: str  # con sus valores, como lo anota Django
    filas: int  # las que contó el cursor (0 si no trae filas o no lo sabe, como en un `iterator`)
    trajo: Trajo | None = None  # None dentro del `with`


class Conteo(NamedTuple):
    arboles: int
    lecturas: int


@contextmanager
def anotar_consultas() -> Iterator[list[Consulta]]:
    """Cada consulta de la conexión dentro del `with`, con su SQL y las filas que contó el cursor
    (`connection.execute_wrapper`). Al salir averigua lo que trajo cada una, fuera de lo
    anotado."""
    from django.db import connection

    antes = _vigentes()
    consultas: list[Consulta] = []

    def grabar(execute, sql, params, many, context):
        cursor = context["cursor"].cursor
        try:
            return execute(sql, params, many, context)
        finally:
            texto = sql if many else connection.ops.last_executed_query(cursor, sql, params)
            consultas.append(Consulta(texto or sql, max(cursor.rowcount or 0, 0)))

    with connection.execute_wrapper(grabar):
        yield consultas
    consultas[:] = _con_lo_que_trajeron(consultas, antes)


def contar(consultas: Iterable[Consulta]) -> Conteo:
    trajeron = [_lo_que_trajo(c) for c in consultas]
    return Conteo(sum(t.arbol for t in trajeron), sum(bool(t.todas_de) for t in trajeron))


def partidas_leidas(consultas: Iterable[Consulta], de=None) -> int:
    """Cuántas partidas trajeron, entre todas, las consultas que las traen, sean todas o unas
    cuantas: lo que `contar` no ve, una lectura acotada. Con `de` (un presupuesto o su pk), solo
    las de él. Un conteo, un `exists` o la lista ligera de las claves con réplicas no traen
    partidas."""
    trajeron = [_lo_que_trajo(c) for c in consultas]
    if de is None:
        return sum(sum(t.partidas.values()) for t in trajeron)
    presupuesto = getattr(de, "pk", de)
    return sum(t.partidas.get(presupuesto, 0) for t in trajeron)


def renglones_leidos(consultas: Iterable[Consulta]) -> int:
    """Cuántos renglones de versión trajeron, entre todas, las consultas que los traen: el árbol
    entero o unos tramos de él."""
    return sum(_lo_que_trajo(c).renglones for c in consultas)


def alrededor_del_candado(
    consultas: list[Consulta], de=None
) -> tuple[list[Consulta], list[Consulta]]:
    """Lo anotado antes y después del `FOR UPDATE`, que es uno y el de la obra (ADR 0010). Con
    `de` (un modelo, como `Presupuesto`), del primero, que es el de su tabla: quien guarda puede
    volver a pedirlo."""
    from obras.models import Obra

    candados = [i for i, c in enumerate(consultas) if "FOR UPDATE" in c.sql]
    if de is None:
        (candado,) = candados
    else:
        candado = candados[0]
    tabla = (de or Obra)._meta.db_table
    assert f'"{tabla}"' in consultas[candado].sql  # es el de esa tabla
    return consultas[:candado], consultas[candado + 1 :]


def roles_leidos(consultas: Iterable[Consulta], de=None) -> int:
    """Cuántas de las consultas leen roles asignados: todas las que traen filas de la tabla de
    asignaciones o, con `de` (un usuario o su pk), las que leen los de él."""
    leen = [t.roles for t in map(_lo_que_trajo, consultas) if t.roles is not None]
    if de is None:
        return len(leen)
    usuario = getattr(de, "pk", de)
    return sum(usuario in roles for roles in leen)


def lecturas_de(consultas: Iterable[Consulta], modelo) -> int:
    """Cuántas consultas leen de la tabla de `modelo`: las que la nombran tras un `FROM`, también
    en una subconsulta."""
    tabla = modelo._meta.db_table
    return sum(f'FROM "{tabla}"' in c.sql for c in consultas)


def altas_de(consultas: Iterable[Consulta], modelo) -> int:
    """Cuántas consultas dan de alta filas en la tabla de `modelo` (`INSERT INTO`)."""
    tabla = modelo._meta.db_table
    return sum(c.sql.startswith(f'INSERT INTO "{tabla}"') for c in consultas)


def _lo_que_trajo(consulta: Consulta) -> Trajo:
    if consulta.trajo is None:
        raise ValueError("Lo anotado se cuenta fuera del `with`: al salir se sabe lo que trajo.")
    return consulta.trajo


def _con_lo_que_trajeron(consultas: list[Consulta], antes) -> list[Consulta]:
    from django.db.models import Count

    from presupuesto.models import RenglonDeVersion

    despues = _vigentes()
    partidas = [_traidas(c.sql, *_PARTIDAS) for c in consultas]
    renglones = [_traidas(c.sql, *_RENGLONES) for c in consultas]
    de_las_versiones = {version for traidas in renglones for _, version in traidas}
    hay = dict(
        RenglonDeVersion.objects.filter(version__in=de_las_versiones)
        .values("version")
        .annotate(n=Count("pk"))
        .values_list("version", "n")
    )
    resultado = []
    for consulta, de_partidas, de_renglones in zip(consultas, partidas, renglones, strict=True):
        por_presupuesto: dict[int, set[int]] = {}
        for pk, presupuesto in de_partidas:
            por_presupuesto.setdefault(presupuesto, set()).add(pk)
        por_version = Counter(version for _, version in de_renglones)
        trajo = Trajo(
            {p: len(pks) for p, pks in por_presupuesto.items()},
            frozenset(
                p
                for p, pks in por_presupuesto.items()
                if any(vigentes and vigentes <= pks for vigentes in (antes.get(p), despues.get(p)))
            ),
            len(de_renglones),
            any(n >= hay.get(version, 0) > 0 for version, n in por_version.items()),
            _roles_que_lee(consulta.sql),
        )
        resultado.append(consulta._replace(trajo=trajo))
    return resultado


def _vigentes() -> dict[int, frozenset[int]]:
    """Los pk de las partidas vigentes de cada presupuesto con versión vigente: las suyas que no
    son partidas retiradas (`vigente.partidas_retiradas`)."""
    from presupuesto import vigente
    from presupuesto.models import PartidaDeControl, Presupuesto

    return {
        p.pk: frozenset(
            PartidaDeControl.objects.filter(presupuesto=p)
            .exclude(pk__in=vigente.partidas_retiradas(p).order_by().values("pk"))
            .values_list("pk", flat=True)
        )
        for p in Presupuesto.objects.exclude(vigente=None)
    }


def _roles_que_lee(sql: str) -> frozenset[int] | None:
    """De qué usuarios lee roles la consulta: a los que se acota y los de las filas de la tabla
    de asignaciones que trajo. None si no trae filas de esa tabla."""
    sql = _CURSOR.sub("", sql, count=1)
    tabla, de_quien = _ASIGNACIONES
    if not any(_seleccion(parte, tabla) for parte in _partes(sql)):
        return None
    acotada = {
        int(pk)
        for m in _ACOTADA_A.finditer(superficie(sql))
        for pk in (m[1] or m[2]).split(",")
        if pk.strip()
    }
    return frozenset(acotada | {usuario for _, usuario in _traidas(sql, tabla, de_quien)})


def _seleccion(sql: str, tabla: str) -> tuple[str, re.Match] | None:
    """Lo que selecciona la consulta en su superficie y dónde empieza su `FROM`, si trae
    columnas de `tabla`; None si no (un conteo, un `exists`, otra tabla)."""
    vista = _a_la_vista(sql)
    desde = _DESDE.search(vista)
    if not vista.startswith("SELECT ") or desde is None:
        return None
    seleccion = vista[len("SELECT ") : desde.start()]
    if f'"{tabla}".' not in seleccion:
        return None
    return seleccion, desde


def _traidas(sql: str, tabla: str, de_quien: str) -> set[tuple[int, int]]:
    """(pk, `de_quien`) de cada fila de `tabla` que trae la consulta: la vuelve a correr con esas
    dos columnas al final de lo que selecciona. Vacío si sus filas no son de esa tabla."""
    from django.db import DatabaseError, connection, transaction

    sql = _CURSOR.sub("", sql, count=1)  # la de un `iterator`, por su cursor del servidor
    partes = _partes(sql)
    if len(partes) > 1:
        return set().union(*(_traidas(parte, tabla, de_quien) for parte in partes))
    if (encontrada := _seleccion(sql, tabla)) is None:
        return set()  # no trae sus columnas: un conteo, un `exists`, otra tabla
    seleccion, desde = encontrada
    if seleccion.startswith("DISTINCT ON") or (
        seleccion.startswith("DISTINCT") and f'"{tabla}"."id"' not in seleccion
    ):
        return set()  # cada fila junta varias de la tabla
    con_su_pk = (
        f'{sql[: desde.start()]}, "{tabla}"."id", "{tabla}"."{de_quien}"{sql[desde.start() :]}'
    )
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(con_su_pk)
            filas = cursor.fetchall()
    except DatabaseError:
        return set()  # Postgres no da el pk de cada fila: una suma, un `GROUP BY` de otra columna
    return {(fila[-2], fila[-1]) for fila in filas if fila[-2] is not None}


def _partes(sql: str) -> list[str]:
    """Las consultas de una compuesta (`UNION`, `INTERSECT`, `EXCEPT`), cada una sin los
    paréntesis que la envuelven; o ella sola."""
    vista = _a_la_vista(sql)
    cortes = [(m.start(), m.end()) for m in _COMPUESTA.finditer(vista)]
    if not cortes:
        return [sql]
    inicios = [0, *(fin for _, fin in cortes)]
    finales = [*(inicio for inicio, _ in cortes), len(sql)]
    return [_sin_parentesis(sql[i:f].strip()) for i, f in zip(inicios, finales, strict=True)]


def _sin_parentesis(parte: str) -> str:
    """Lo de adentro del paréntesis con que empieza la parte, si empieza con uno (lo que le siga,
    como el `ORDER BY` de la compuesta, se queda fuera)."""
    if not parte.startswith("("):
        return parte
    vista = _a_la_vista(parte)
    cierra = next((i for i, letra in enumerate(vista) if letra == ")"), len(parte))
    return parte[1:cierra]


def _a_la_vista(sql: str) -> str:
    """El SQL del mismo largo con lo que va entre paréntesis y entre comillas simples tapado
    (`·`): lo que queda es su superficie, en su lugar. Los paréntesis de afuera se quedan."""
    vista = []
    hondo, en_texto = 0, False
    for letra in sql:
        if en_texto:
            vista.append("·")
            en_texto = letra != "'"
        elif letra == "'":
            vista.append("·")
            en_texto = True
        elif letra == "(":
            vista.append("(" if hondo == 0 else "·")
            hondo += 1
        elif letra == ")":
            hondo -= 1
            vista.append(")" if hondo == 0 else "·")
        else:
            vista.append(letra if hondo == 0 else "·")
    return "".join(vista)


def superficie(sql: str) -> str:
    """El SQL con cada subconsulta (un paréntesis que empieza con SELECT) vuelta `(…)`; los
    paréntesis de las condiciones se quedan. Lo que va entre comillas simples no cuenta."""
    fuera: list[str] = []
    abiertos: list[bool] = []  # por cada paréntesis abierto, si abre una subconsulta
    en_texto = False
    i = 0
    while i < len(sql):
        letra = sql[i]
        dentro = any(abiertos)
        if letra == "'":
            en_texto = not en_texto
        elif not en_texto and letra == "(":
            subconsulta = sql[i + 1 : i + 8].upper() == "SELECT "
            if subconsulta and not dentro:
                fuera.append("(…)")
            abiertos.append(subconsulta)
            if dentro or subconsulta:
                i += 1
                continue
        elif not en_texto and letra == ")" and abiertos:
            abiertos.pop()
            if dentro:
                i += 1
                continue
        if not dentro:
            fuera.append(letra)
        i += 1
    return "".join(fuera)

"""Lectura de una versión concreta: solo para `presupuesto` (visor, publicación y `vigente`).

Las demás apps no leen versiones: preguntan a `presupuesto.vigente`.

Las reglas del árbol (contención de partidas, lote de un renglón, partida de la rama modelo que
cambia de lote, concepto que sale del agrupador de su partida y niveles) viven una sola vez en
`Arbol`, que se arma de una versión (`arbol_de`) o del archivo en revisión
(`arbol_del_archivo`); fuera de aquí solo se le pregunta (lo vigila
`tests/test_las_reglas_del_arbol_viven_en_arbol.py`). La versión vigente es el FK del
presupuesto (`vigente_de`).
"""

import hashlib
from collections import Counter
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from decimal import ROUND_HALF_UP, Decimal, localcontext
from itertools import count

from django.db import connection
from django.db.models import Count, F, Q, Subquery, Sum

from presupuesto.models import (
    Insumo,
    InsumoPorUnidad,
    Presupuesto,
    Renglon,
    RenglonDeVersion,
    SalarioDeVersion,
    TipoDeRenglon,
    Version,
    con_su_clave,
)
from presupuesto.opus import archivo
from presupuesto.opus.archivo import PresupuestoOpus


@dataclass(frozen=True)
class Nodo:
    """Un renglón en el árbol de una versión. `renglon_id` es su identidad estable (`Renglon`)."""

    renglon_id: int
    opus_id: int
    padre_id: int | None
    tipo: str
    nivel: int
    indice: int
    clave: str
    descripcion: str
    unidad: str
    cantidad: Decimal
    precio_unitario: Decimal
    total: Decimal
    nuevo: bool  # No venía en la versión anterior.
    recurso_id: int | None = None  # El `RecursoId` de Opus de un concepto (su explosión).

    @property
    def es_concepto(self) -> bool:
        return self.tipo == TipoDeRenglon.CONCEPTO

    @property
    def es_agrupador(self) -> bool:
        return self.tipo == TipoDeRenglon.AGRUPADOR


# Cuántos nombres de agrupador se muestran como ejemplo de un nivel.
EJEMPLOS = 3


@dataclass(frozen=True)
class NivelDelArbol:
    """Un `Nivel` de Opus (raíz -1, catálogo 0) visto como posible nivel de lotificación."""

    nivel: int
    agrupadores: int
    ejemplos: list[str]  # Los nombres de los primeros agrupadores, en orden.
    identicos: int  # El mayor grupo de hermanos con el mismo subárbol (1 si no hay gemelos).
    # Los agrupadores fuera de ese grupo, si hay gemelos: en un prototipo, los lotes que difieren.
    distintos: list[str] = field(default_factory=list)


# La posición de un renglón dentro de un lote (`Arbol.posicion_en_el_lote`): un paso por renglón
# de su ruta debajo del lote, cada uno (tipo, nombre, cuántos hermanos anteriores tienen ese mismo
# tipo y nombre).
Ruta = tuple[tuple[str, str, int], ...]


def _id(renglon) -> int:
    """Acepta un `Renglon`, un `Nodo` o el id del `Renglon`."""
    if isinstance(renglon, Nodo):
        return renglon.renglon_id
    return getattr(renglon, "pk", renglon)


def _ids(renglones) -> set[int]:
    return {_id(r) for r in renglones}


class Arbol:
    """El árbol de una versión (o del archivo en revisión), en el orden de Opus (padre antes que
    hijos, hermanos por Indice). No necesita base de datos: se arma con sus nodos en preorden, y
    el `nivel` de cada uno es el de su padre + 1 (raíz -1, catálogo 0), como en Opus.

    También puede ser un tramo del preorden (lo que cuelga de unos renglones, sin sus
    ancestros): ahí las reglas solo miran lo que trae.

    Los métodos reciben un renglón como `Renglon`, `Nodo` o id del `Renglon`, y las partidas o
    los lotes como colecciones de lo mismo.
    """

    def __init__(self, nodos: list[Nodo]):
        self._nodos = nodos
        self._por_id = {n.renglon_id: n for n in nodos}
        self._posicion = {n.renglon_id: i for i, n in enumerate(nodos)}
        self._hijos: dict[int, list[Nodo]] = {}
        for nodo in nodos:
            if nodo.padre_id is not None:
                self._hijos.setdefault(nodo.padre_id, []).append(nodo)
        self._pasos: dict[int, tuple[str, str, int]] | None = None

    def __len__(self) -> int:
        return len(self._nodos)

    def __iter__(self) -> Iterator[Nodo]:
        return iter(self._nodos)

    def __contains__(self, renglon) -> bool:
        return _id(renglon) in self._por_id

    @property
    def raiz(self) -> Nodo:
        return self._nodos[0]

    def nodo(self, renglon) -> Nodo:
        """`KeyError` si el renglón no está en esta versión (p. ej., está retirado)."""
        return self._por_id[_id(renglon)]

    def hijos(self, renglon) -> list[Nodo]:
        return list(self._hijos.get(_id(renglon), []))

    def padre(self, renglon) -> Nodo | None:
        """None en la raíz y, en un tramo del árbol, en lo que no trae a su padre."""
        return self._por_id.get(self.nodo(renglon).padre_id)

    def agrupador_de(self, renglon) -> Nodo | None:
        """El agrupador de un concepto, el renglón del que cuelga: lo nombra y le da su
        etiqueta propuesta (ADR 0018). None en un agrupador."""
        nodo = self.nodo(renglon)
        return self.padre(nodo) if nodo.es_concepto else None

    def ancestros(self, renglon) -> list[Nodo]:
        """De la raíz al padre."""
        cadena = []
        actual = self.padre(renglon)
        while actual is not None:
            cadena.append(actual)
            actual = self.padre(actual)
        return cadena[::-1]

    def descendientes(self, renglon) -> list[Nodo]:
        """Todo lo que cuelga del renglón, en orden. Recorre solo eso (sin copiar el resto del
        árbol): `partidas.rama` lo pregunta por cada renglón."""
        inicio = self._posicion[_id(renglon)]
        nivel = self._nodos[inicio].nivel
        resultado = []
        for posicion in range(inicio + 1, len(self._nodos)):
            nodo = self._nodos[posicion]
            if nodo.nivel <= nivel:
                break
            resultado.append(nodo)
        return resultado

    def lugar(self, renglon) -> tuple[int, int]:
        """Su lugar en el preorden, como lo guarda la versión al publicarse (`orden` y `fin` de
        `RenglonDeVersion`): el suyo y el del último renglón que cuelga de él (el suyo, si no
        cuelga ninguno). En un tramo del árbol, el del tramo."""
        inicio = self._posicion[_id(renglon)]
        return inicio, inicio + len(self.descendientes(renglon))

    def contenedora(self, renglon, partidas) -> Nodo | None:
        """De `partidas` (renglones), la más cercana que contiene al renglón (sin contarlo a él),
        o None si ninguna lo contiene.

        La regla de contención de las partidas de control: elegir una dentro o encima de otra
        choca con ella, un concepto sin contenedora no tiene partida, y una partida con
        contenedora es una anidada (`anidadas`)."""
        return self._contenedora(renglon, _ids(partidas))

    def _contenedora(self, renglon, ids: set[int]) -> Nodo | None:
        actual = self.padre(renglon)
        while actual is not None and actual.renglon_id not in ids:
            actual = self.padre(actual)
        return actual

    def contenidas(self, renglon, partidas) -> list[Nodo]:
        """De `partidas`, las que cuelgan del renglón, en orden."""
        ids = _ids(partidas)
        return [n for n in self.descendientes(renglon) if n.renglon_id in ids]

    def sueltos(self, partidas) -> list[Nodo]:
        """Los renglones que no son de `partidas` ni cuelgan de una, en orden: un concepto
        suelto no tiene partida de control."""
        ids = _ids(partidas)
        return [n for n in self._nodos if n.renglon_id not in ids and not self._contenedora(n, ids)]

    def anidadas(self, partidas) -> dict[int, int]:
        """Las de `partidas` que están dentro de otra, con la más cercana que las contiene (por
        id del `Renglon`), en orden. Las que no están en el árbol no cuentan."""
        ids = _ids(partidas)
        resultado = {}
        for nodo in self._nodos:
            if nodo.renglon_id in ids and (contenedora := self._contenedora(nodo, ids)):
                resultado[nodo.renglon_id] = contenedora.renglon_id
        return resultado

    @staticmethod
    def anidadas_por_su_lugar(lugares: Mapping, de_varios_conceptos: Collection = ()) -> dict:
        """`anidadas` sin armar el árbol: de unas partidas con su lugar en el preorden de la
        versión ({partida: (orden, fin)}, el de su primer renglón y el del último que cuelga de
        ellas, como los guarda la versión: `vigente.partidas`), las que están dentro de otra, con
        la más cercana que las contiene, en orden. Responde lo mismo que `anidadas` sobre el árbol
        completo: la contenedora puede ser cualquiera de `lugares`.

        Una contiene a las que empiezan en su tramo (después de su `orden`, hasta su `fin`), salvo
        una de varios conceptos (`de_varios_conceptos`): no contiene a nadie aunque sus conceptos
        abracen otros renglones en el preorden, porque ocupa conceptos, de los que no cuelga nada.
        Sus conceptos cuelgan del mismo agrupador (ADR 0020), así que quien contiene a uno
        contiene a todos: basta su `orden`."""
        abiertas: list[tuple[int, object]] = []  # (fin, partida): las que contienen al actual
        resultado = {}
        for partida, (orden, fin) in sorted(lugares.items(), key=lambda par: par[1][0]):
            while abiertas and abiertas[-1][0] < orden:
                abiertas.pop()
            if abiertas:
                resultado[partida] = abiertas[-1][1]
            if partida not in de_varios_conceptos:
                abiertas.append((fin, partida))
        return resultado

    def conceptos_por_partida(self, partidas) -> dict[int | None, list[Nodo]]:
        """Los conceptos del árbol, en orden, por la partida de `partidas` más cercana que los
        contiene (id del `Renglon`; None: sin partida de control). Cada concepto cuenta en una
        sola partida: lo que cuelga de una anidada es de ella, no de la que la contiene."""
        ids = _ids(partidas)
        resultado: dict[int | None, list[Nodo]] = {}
        for nodo in self._nodos:
            if nodo.es_concepto:
                duena = nodo if nodo.renglon_id in ids else self._contenedora(nodo, ids)
                resultado.setdefault(duena and duena.renglon_id, []).append(nodo)
        return resultado

    def lotes(self, nivel: int | None) -> list[Nodo]:
        """Los lotes del árbol: sus agrupadores en el nivel de lotificación `nivel` (`Nivel` de
        Opus; None: sin lotes), en orden. Como cada camino pasa una sola vez por un nivel, un
        lote nunca está dentro de otro: un agrupador que sale de su nivel deja de ser lote."""
        if nivel is None:
            return []
        return [n for n in self._nodos if n.nivel == nivel and n.es_agrupador]

    def lote_de(self, renglon, nivel: int | None) -> Nodo | None:
        """El lote del renglón: el agrupador del nivel de lotificación en su camino (él mismo,
        si lo es). None sin nivel de lotificación o arriba del nivel."""
        if nivel is None:
            return None
        nodo = self.nodo(renglon)
        while nodo is not None and nodo.nivel > nivel:
            nodo = self.padre(nodo)
        if nodo is None or nodo.nivel != nivel or not nodo.es_agrupador:
            return None
        return nodo

    def ruta_en_el_lote(self, renglon, lote) -> list[Nodo] | None:
        """La ruta del renglón dentro de `lote` (renglón del agrupador del lote): de debajo del
        lote hasta el renglón, incluido. El renglón que es el propio lote es toda su ruta (solo
        él). Sin lote (None), desde debajo del catálogo (nivel 1). None si no cuelga de `lote`.

        Es la regla con que las compras previas nombran una partida (`vigente.rutas_en_el_lote`)
        y con que se replica una partida de la rama modelo en los demás lotes (`partidas`)."""
        cadena = [*self.ancestros(renglon), self.nodo(renglon)]
        if lote is None:
            return [n for n in cadena if n.nivel >= 1]
        lote_id = _id(lote)
        inicio = next((i for i, n in enumerate(cadena) if n.renglon_id == lote_id), None)
        if inicio is None:
            return None
        return cadena[inicio + 1 :] or cadena[inicio:]

    def posicion_en_el_lote(self, renglon, lote) -> Ruta | None:
        """La posición del renglón dentro de `lote` (renglón del agrupador del lote; None: sin
        lote, desde debajo del catálogo): un paso por cada renglón de su ruta en el lote
        (`ruta_en_el_lote`) debajo del lote; el propio lote es la posición vacía. None si no
        cuelga de `lote`.

        Es la llave que casa un renglón entre lotes: con ella se replica una partida de la rama
        modelo en los demás lotes (`partidas`) y se junta lo de todos los lotes al dividir la
        explosión (`explosion`)."""
        ruta = self.ruta_en_el_lote(renglon, lote)
        if ruta is None:
            return None
        lote_id = None if lote is None else _id(lote)
        return tuple(self._paso(n) for n in ruta if n.renglon_id != lote_id)

    def posiciones_en_el_lote(self, lote) -> dict[Ruta, Nodo]:
        """Cada renglón de un lote (él incluido, en la posición vacía) por su posición dentro del
        lote (`posicion_en_el_lote`), en una pasada."""
        raiz = self.nodo(lote)
        posiciones: dict[int, Ruta] = {raiz.renglon_id: ()}
        resultado: dict[Ruta, Nodo] = {(): raiz}
        for nodo in self.descendientes(raiz):
            posicion = (*posiciones[nodo.padre_id], self._paso(nodo))
            posiciones[nodo.renglon_id] = posicion
            resultado[posicion] = nodo
        return resultado

    def _paso(self, nodo: Nodo) -> tuple[str, str, int]:
        """El paso de un renglón en una posición: su tipo, su nombre y cuántos de sus hermanos
        anteriores tienen ese mismo tipo y nombre."""
        if self._pasos is None:
            self._pasos = {}
            vistos: dict[tuple[int | None, str, str], int] = {}
            for hijo in self._nodos:
                llave = (hijo.padre_id, hijo.tipo, hijo.descripcion)
                antes = vistos.get(llave, 0)
                self._pasos[hijo.renglon_id] = (hijo.tipo, hijo.descripcion, antes)
                vistos[llave] = antes + 1
        return self._pasos[nodo.renglon_id]

    def fuera_del_lote(self, partidas, lote, nivel: int | None) -> list[Nodo]:
        """De `partidas`, las que en este árbol no cuelgan de `lote` (renglón del agrupador): su
        lote (`lote_de`) es otro o ninguno. Las que el árbol no trae no cuentan (quedan
        retiradas). En orden.

        La regla de la partida de la rama modelo que cambia de lote: la revisión antes de
        publicar avisa las de la rama modelo que el archivo saca de ella; quedan pendientes las
        que además tienen réplicas."""
        ids = _ids(partidas)
        lote_id = None if lote is None else _id(lote)
        return [
            n
            for n in self._nodos
            if n.renglon_id in ids
            and getattr(self.lote_de(n, nivel), "renglon_id", None) != lote_id
        ]

    def fuera_de_su_agrupador(self, conceptos: Mapping) -> list[Nodo]:
        """De `conceptos` ({concepto: su agrupador}), los que en este árbol ya no son conceptos
        de su agrupador: cuelgan de otro o dejaron de ser conceptos. Los que el árbol no trae no
        cuentan (están retirados). En orden.

        La regla de la partida de varios conceptos que una versión cambia (ADR 0020): al
        publicar, los que salen de su agrupador se desligan de ella y quedan donde caigan; uno
        retirado sigue ligado y vuelve a contar si regresa debajo de su agrupador."""
        agrupadores = {_id(concepto): _id(agrupador) for concepto, agrupador in conceptos.items()}
        return [
            n
            for n in self._nodos
            if n.renglon_id in agrupadores
            and not (n.es_concepto and n.padre_id == agrupadores[n.renglon_id])
        ]

    def nuevos(self) -> list[Nodo]:
        """Lo que no venía en la versión anterior (en la versión base, nada)."""
        return [n for n in self._nodos if n.nuevo]

    def niveles(self) -> list[NivelDelArbol]:
        """Los niveles que tienen agrupadores, del más alto al más profundo, con sus hermanos
        idénticos: de donde se propone el nivel de lotificación (`lotificacion.propuesta`).

        Dos hermanos son idénticos si su subárbol firma igual (`_firmas`)."""
        firmas = self._firmas()
        por_nivel: dict[int, list[Nodo]] = {}
        for nodo in self._nodos:
            if nodo.es_agrupador:
                por_nivel.setdefault(nodo.nivel, []).append(nodo)
        resultado = []
        for nivel, agrupadores in sorted(por_nivel.items()):
            grupos = Counter((n.padre_id, firmas[n.renglon_id]) for n in agrupadores)
            mayor, identicos = grupos.most_common(1)[0]
            distintos = []
            if identicos > 1:
                distintos = [
                    n.descripcion
                    for n in agrupadores
                    if (n.padre_id, firmas[n.renglon_id]) != mayor
                ]
            resultado.append(
                NivelDelArbol(
                    nivel=nivel,
                    agrupadores=len(agrupadores),
                    ejemplos=[n.descripcion for n in agrupadores[:EJEMPLOS]],
                    identicos=identicos,
                    distintos=distintos,
                )
            )
        return resultado

    def _firmas(self) -> dict[int, bytes]:
        """Firma del subárbol de cada agrupador: por cada hijo, en orden, su tipo, recurso,
        cantidad, importe y, si es agrupador, su nombre y su propia firma. No incluye el nombre
        del agrupador ni ningún ID de renglón, así que dos edificios iguales con distinto nombre
        firman igual. Los números van como los guarda la base (6 decimales, `_como_en_la_base`):
        el archivo y la base firman igual aunque el archivo traiga más decimales."""
        firmas: dict[int, bytes] = {}
        for nodo in reversed(self._nodos):  # preorden al revés: los hijos antes que el padre
            if nodo.es_concepto:
                continue
            suma = hashlib.sha256()
            for hijo in self.hijos(nodo):
                dato = (
                    str(hijo.tipo),
                    hijo.recurso_id,
                    str(_como_en_la_base(hijo.cantidad)),
                    str(_como_en_la_base(hijo.total)),
                    "" if hijo.es_concepto else hijo.descripcion,
                    firmas.get(hijo.renglon_id, b"").hex(),
                )
                suma.update(repr(dato).encode())
            firmas[nodo.renglon_id] = suma.digest()
        return firmas


# Un tramo del preorden, (orden, fin): un renglón y lo que cuelga de él, como lo trae una partida
# de `vigente.partidas` en su `orden` y su `fin`.
Tramo = tuple[int, int]


def arbol_de(version: Version, *, tramos: Iterable[Tramo] | None = None) -> Arbol:
    """El árbol de la versión; con `tramos`, solo esos, en una consulta: lo que cuelga de unos
    renglones lejanos entre sí, sin lo que hay en medio."""
    filas = RenglonDeVersion.objects.filter(version=version)
    if tramos is not None:
        filas = filas.filter(_en_alguno(tramos))
    filas = filas.order_by("orden").values_list(
        "renglon_id",
        "renglon__opus_id",
        "padre_id",
        "tipo",
        "nivel",
        "indice",
        "clave",
        "descripcion",
        "unidad",
        "cantidad",
        "precio_unitario",
        "total",
        "nuevo",
        "explosion__recurso_id",
    )
    return Arbol([Nodo(*fila) for fila in filas])


def renglones_en(version: Version, tramos: Iterable[Tramo]):
    """Los renglones de la versión (la subconsulta de sus id) que caen en alguno de esos tramos:
    los del árbol de `arbol_de(version, tramos=tramos)`, sin leerlos."""
    return RenglonDeVersion.objects.filter(_en_alguno(tramos), version=version).values("renglon")


def _en_alguno(tramos: Iterable[Tramo]) -> Q:
    """Las filas que caen en alguno de los tramos."""
    return _en_alguno_por(tramos, lambda orden, fin: Q(orden__range=(orden, fin)))


def _en_alguno_por(tramos: Iterable[Tramo], condicion) -> Q:
    """Las filas que cumplen la `condicion(orden, fin)` de alguno de los tramos (`_juntos`); con
    ninguno, ninguna."""
    alguno = Q(pk__in=[])
    for orden, fin in _juntos(tramos):
        alguno |= condicion(orden, fin)
    return alguno


def _juntos(tramos: Iterable[Tramo]) -> list[Tramo]:
    """Los tramos del preorden, en orden, con los que se enciman o se tocan hechos uno."""
    juntos: list[Tramo] = []
    for inicio, fin in sorted(tramos):
        if juntos and inicio <= juntos[-1][1] + 1:
            juntos[-1] = (juntos[-1][0], max(juntos[-1][1], fin))
        else:
            juntos.append((inicio, fin))
    return juntos


def arbol_del_archivo(opus: PresupuestoOpus, renglones: Mapping[int, int] | None = None) -> Arbol:
    """El archivo de Opus como el árbol de una versión, para aplicarle las reglas del árbol en
    la revisión antes de publicar.

    `renglones`: el id del `Renglon` de cada ID de Opus que el presupuesto ya publicó; lo que el
    archivo trae nuevo lleva una llave negativa, que no casa con ninguna partida ni lote. Sin
    `renglones` (sin base de datos), la llave es el propio ID de Opus. `nuevo` va en False: el
    archivo no sabe qué traía la versión anterior.
    """
    nuevas = count(-1, -1)
    llaves = {
        r.id: r.id if renglones is None else renglones[r.id] if r.id in renglones else next(nuevas)
        for r in opus.renglones
    }
    return Arbol(
        [
            Nodo(
                renglon_id=llaves[r.id],
                opus_id=r.id,
                padre_id=None if r.padre_id is None else llaves[r.padre_id],
                tipo=r.tipo,
                nivel=r.nivel,
                indice=r.indice,
                clave=r.clave or "",
                descripcion=r.descripcion,
                unidad=r.unidad or "",
                cantidad=r.cantidad,
                precio_unitario=r.precio_unitario,
                total=r.total,
                nuevo=False,
                recurso_id=r.recurso_id if r.tipo == TipoDeRenglon.CONCEPTO else None,
            )
            for r in opus.renglones
        ]
    )


@dataclass(frozen=True)
class RenglonQueCambia:
    """Un renglón que una versión trae de nuevo o retira, y el agrupador que es su lote (None:
    fuera de los lotes, o en un presupuesto sin ellos)."""

    renglon: Nodo
    lote: Nodo | None

    def __str__(self) -> str:
        return con_su_clave(self.renglon)


@dataclass(frozen=True)
class Cambios:
    """Lo que cambia de una versión a la que le sigue (`cambios_entre`), sin montos."""

    nuevos: list[RenglonQueCambia]
    retirados: list[RenglonQueCambia]  # Con su nombre y su lote en la anterior.
    conceptos: int  # Los que siguen con otra cantidad u otro precio unitario.


def cambios_entre(anterior: Arbol, nueva: Arbol, nivel: int | None) -> Cambios:
    """Los renglones que `nueva` (el árbol del archivo en revisión) trae y `anterior` no, los que
    ya no trae, cada uno con su lote en el nivel de lotificación `nivel`, y cuántos conceptos de
    las dos cambian de cantidad o de precio unitario, comparados como los guarda la base."""

    def de(arbol: Arbol, otro: Arbol) -> list[RenglonQueCambia]:
        return [RenglonQueCambia(n, arbol.lote_de(n, nivel)) for n in arbol if n not in otro]

    def cifras(nodo: Nodo) -> tuple:
        return _como_en_la_base(nodo.cantidad), _como_en_la_base(nodo.precio_unitario)

    siguen = [n for n in nueva if n.es_concepto and n in anterior]
    cambian = [n for n in siguen if cifras(n) != cifras(anterior.nodo(n))]
    return Cambios(de(nueva, anterior), de(anterior, nueva), len(cambian))


def raices(de: Iterable[Version]) -> dict[int, int]:
    """El id del `Renglon` raíz (el de orden 0) de cada versión, por pk de la versión, en una sola
    consulta."""
    return dict(
        RenglonDeVersion.objects.filter(version__in=list(de), orden=0).values_list(
            "version_id", "renglon_id"
        )
    )


def salarios_en(version: Version) -> dict[int, SalarioDeVersion]:
    """El salario base y el FSR de cada categoría de mano de obra de la versión, por pk del
    insumo. Vacío si la versión no los trae (se publicó antes de que el importador los leyera)."""
    return {
        s.insumo_id: s
        for s in SalarioDeVersion.objects.filter(version=version).select_related("insumo")
    }


@dataclass(frozen=True)
class InsumoExplotado:
    """Un insumo de la explosión, en la unidad de Opus. Sin cantidad si va en porcentaje.

    `importe` es el de Opus: la mano de obra, a salario real. `importe_a_salario_base`, el de la
    mano de obra a salario base: sus jornales por el salario base de su categoría en la versión
    (`salarios_en`), que es la cuenta exacta (el importe entre el FSR no lo es: Opus redondea el
    costo). Vacío, no cero, en lo que no es mano de obra, en la mano de obra en porcentaje y en la
    de una versión que no trae su salario."""

    insumo: Insumo
    cantidad: Decimal | None
    importe: Decimal
    importe_a_salario_base: Decimal | None

    @property
    def es_mano_de_obra(self) -> bool:
        """Mano de obra de Opus (tipo 2) con jornales: la que se lee a salario base. Lo que va en
        porcentaje (`(%)mo`) no lo es aunque Opus lo traiga de tipo 2: no tiene jornales ni
        salario, y entra con su importe a los dos totales. La regla está escrita una vez, en
        `presupuesto.opus.archivo.es_mano_de_obra` (la que también lee el archivo): la
        explosión y `vigente.mano_de_obra` (el valor ganado de mano de obra y el importe de Opus
        del alcance de un destajo) la leen de aquí."""
        return archivo.es_mano_de_obra(self.insumo.tipo, self.insumo.unidad)


@dataclass(frozen=True)
class SinSalarioBase:
    """Lo que le falta a una versión para leer su mano de obra a salario base: las `categorias`
    (mano de obra con jornales, `archivo.es_mano_de_obra`) que usa su explosión y de las que no
    guardó salario, por clave (vacía si no le falta ninguna), y si no guardó ninguno."""

    categorias: list[Insumo]
    ningun_salario: bool

    @property
    def anterior_al_importador(self) -> bool:
        """La regla de las dos causas, escrita una vez: con mano de obra y ningún salario
        guardado, la versión se publicó antes de que el importador leyera salarios (se arregla
        publicando otra); con alguno guardado, a sus `categorias` les falta el salario en Opus.
        Un respaldo de hoy sin ninguna fila de salario se lee, ya publicado, como el primer caso
        (límite aceptado en la spec #566)."""
        return bool(self.categorias) and self.ningun_salario


def sin_salario_base(versiones: Iterable[int]) -> dict[int, SinSalarioBase]:
    """`SinSalarioBase` de cada versión, por su pk: qué insumos usa en su explosión por unidad
    y cuáles tienen salario guardado (`SalarioDeVersion`), sin sumar la explosión ni recorrer
    renglones. Tres consultas, las mismas con una versión que con varias. Las cuadrillas no
    llegan a la explosión y lo que va en porcentaje no es una categoría: no se nombran."""
    pks = list(dict.fromkeys(versiones))
    # El tipo solo acota lo que se lee de la base; qué es una categoría lo decide, abajo, la
    # regla (`archivo.es_mano_de_obra`), que además deja fuera lo que va en porcentaje.
    lineas = InsumoPorUnidad.objects.filter(
        explosion__version__in=pks, insumo__tipo=archivo.TIPO_MANO_DE_OBRA
    )
    usados = set(lineas.values_list("explosion__version", "insumo").order_by().distinct())
    insumos = {
        i.pk: i
        for i in Insumo.objects.filter(pk__in=Subquery(lineas.values("insumo").order_by()))
        if archivo.es_mano_de_obra(i.tipo, i.unidad)
    }
    con_salario = set(
        SalarioDeVersion.objects.filter(version__in=pks).values_list("version", "insumo")
    )
    con_alguno = {version for version, _ in con_salario}
    faltan: dict[int, list[Insumo]] = {pk: [] for pk in pks}
    for version, insumo in usados - con_salario:
        if insumo in insumos:
            faltan[version].append(insumos[insumo])
    return {
        pk: SinSalarioBase(sorted(categorias, key=lambda i: i.clave), pk not in con_alguno)
        for pk, categorias in faltan.items()
    }


def _a_salario_base(cantidad: Decimal | None, salario: SalarioDeVersion | None) -> Decimal | None:
    """Los jornales por el salario base; vacío sin jornales (en porcentaje) o sin salario."""
    if cantidad is None or salario is None:
        return None
    return _normal(cantidad * salario.salario_base)


def esta_en(version: Version, renglon) -> bool:
    """Si el renglón está en la versión (con o sin insumos)."""
    return RenglonDeVersion.objects.filter(version=version, renglon=_id(renglon)).exists()


def explosion_en(version: Version, renglon) -> list[InsumoExplotado]:
    """Insumos hoja de un concepto o de todo lo que cuelga de un agrupador, por clave.

    Vacía si el renglón no está en la versión (`esta_en`) o si no trae insumos. Las cantidades y los
    importes son los de la versión; el insumo, con su unidad, su descripción y su tipo, el de hoy
    (lo dice `notas.insumos_de_hoy` en una que no es la vigente).
    """
    fila = RenglonDeVersion.objects.filter(version=version, renglon=_id(renglon)).first()
    if fila is None:
        return []
    salarios = salarios_en(version)
    sumas = (
        RenglonDeVersion.objects.filter(
            version=version,
            tipo=TipoDeRenglon.CONCEPTO,
            orden__gte=fila.orden,
            orden__lte=fila.fin,
        )
        .values("explosion__insumos__insumo")
        .annotate(
            cantidad_explotada=Sum(F("cantidad") * F("explosion__insumos__cantidad")),
            importe_explotado=Sum(F("cantidad") * F("explosion__insumos__importe")),
        )
    )
    por_insumo = {s["explosion__insumos__insumo"]: s for s in sumas}
    insumos = Insumo.objects.filter(pk__in=por_insumo).order_by("clave")
    return [
        _explotado(
            insumo,
            por_insumo[insumo.pk]["cantidad_explotada"],
            por_insumo[insumo.pk]["importe_explotado"],
            salarios,
        )
        for insumo in insumos
    ]


def _explotado(insumo: Insumo, cantidad, importe, salarios) -> InsumoExplotado:
    """El insumo explotado con las sumas de la base (`cantidad`, `importe`) y su importe a
    salario base con los `salarios` de la versión (`salarios_en`)."""
    cantidad = _normal(cantidad)
    return InsumoExplotado(
        insumo, cantidad, _normal(importe), _a_salario_base(cantidad, salarios.get(insumo.pk))
    )


def explosiones_en(version: Version, renglones, sin=()) -> dict[int, list[InsumoExplotado]]:
    """`explosion_en` de varios renglones en una sola consulta, por id de `Renglon`.

    Los que no están en la versión no salen en el resultado. Lo que cuelga de un renglón de `sin`
    no cuenta en la explosión de los que lo contienen (sí en la suya).

    El `LATERAL` (con `OFFSET 0`, para que Postgres no lo deshaga en un join) recorre cada
    renglón pedido y busca sus conceptos por el índice (versión, orden). Sin él, con estadísticas
    viejas tras publicar, Postgres recorre los conceptos y busca su agrupador por rango: 5-7 s en
    vez de medio segundo con Arboleda.
    """
    ids = [_id(r) for r in renglones]
    if not ids:
        return {}
    filas = RenglonDeVersion._meta.db_table
    insumos = InsumoPorUnidad._meta.db_table
    sin = [_id(r) for r in sin]
    # Casi nunca hay `sin` (partidas anidadas): sin él, la consulta no lleva el NOT EXISTS.
    fuera = (
        f"""
                  AND NOT EXISTS (
                      SELECT 1 FROM {filas} adentro
                      WHERE adentro.version_id = agrupador.version_id
                        AND adentro.renglon_id = ANY(%s)
                        AND adentro.orden > agrupador.orden AND adentro.orden <= agrupador.fin
                        AND c.orden BETWEEN adentro.orden AND adentro.fin
                  )"""
        if sin
        else ""
    )
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT agrupador.renglon_id, i.insumo_id,
                   SUM(concepto.cantidad * i.cantidad), SUM(concepto.cantidad * i.importe)
            FROM {filas} agrupador
            CROSS JOIN LATERAL (
                SELECT c.cantidad, c.explosion_id FROM {filas} c
                WHERE c.version_id = agrupador.version_id
                  AND c.orden BETWEEN agrupador.orden AND agrupador.fin
                  AND c.tipo = %s{fuera}
                OFFSET 0
            ) concepto
            JOIN {insumos} i ON i.explosion_id = concepto.explosion_id
            WHERE agrupador.version_id = %s AND agrupador.renglon_id = ANY(%s)
            GROUP BY agrupador.renglon_id, i.insumo_id
            """,
            [TipoDeRenglon.CONCEPTO, *([sin] if sin else []), version.pk, ids],
        )
        sumas = cursor.fetchall()
    por_pk = Insumo.objects.in_bulk({insumo for _, insumo, _, _ in sumas})
    salarios = salarios_en(version)
    resultado: dict[int, list[InsumoExplotado]] = {}
    for renglon_id, insumo, cantidad, importe in sumas:
        resultado.setdefault(renglon_id, []).append(
            _explotado(por_pk[insumo], cantidad, importe, salarios)
        )
    for lista in resultado.values():
        lista.sort(key=lambda i: i.insumo.clave)
    return resultado


def explosiones_de_conceptos(
    version: Version, conceptos: list[Nodo]
) -> dict[int, list[InsumoExplotado]]:
    """La explosión de cada concepto (`Nodo` del árbol de la versión), por id de `Renglon`: su
    cantidad por su explosión por unidad, la de su recurso de Opus en la versión. Como
    `sin_porcentaje`, sin recorrer cada concepto en la base: lee la explosión por unidad de los
    recursos una sola vez, así que las consultas no crecen con los conceptos ni con los lotes (el
    mismo concepto en 16 lotes la comparte). Cada concepto da lo mismo que `explosion_en`: el
    producto se calcula exacto, como en la base, y se normaliza al final."""
    recursos = {n.recurso_id for n in conceptos if n.recurso_id is not None}
    por_recurso: dict[int, list[InsumoPorUnidad]] = {}
    filas = (
        InsumoPorUnidad.objects.filter(
            explosion__version=version, explosion__recurso_id__in=recursos
        )
        .select_related("insumo")
        .annotate(recurso_de_opus=F("explosion__recurso_id"))
    )
    for fila in filas:
        por_recurso.setdefault(fila.recurso_de_opus, []).append(fila)
    salarios = salarios_en(version)
    resultado = {}
    for nodo in conceptos:
        with localcontext(prec=_PRECISION_EXACTA):
            sumas = [
                (
                    fila.insumo,
                    None if fila.cantidad is None else nodo.cantidad * fila.cantidad,
                    nodo.cantidad * fila.importe,
                )
                for fila in por_recurso.get(nodo.recurso_id, [])
            ]
        resultado[nodo.renglon_id] = sorted(
            (
                _explotado(insumo, cantidad, importe, salarios)
                for insumo, cantidad, importe in sumas
            ),
            key=lambda i: i.insumo.clave,
        )
    return resultado


# Dígitos con que un producto de la base (cantidad a 6 decimales por una explosión por unidad a
# 30) sale exacto en Python, como en Postgres.
_PRECISION_EXACTA = 100


def sumar_explosiones(explosiones) -> list[InsumoExplotado]:
    """La suma de varias explosiones (listas de `InsumoExplotado`, como las de `explosiones_en`),
    por insumo y por clave: la de una partida que ocupa varios renglones. Una sola sale igual."""
    por_insumo: dict[int, InsumoExplotado] = {}
    for explosion in explosiones:
        for explotado in explosion:
            pk = explotado.insumo.pk
            anterior = por_insumo.get(pk)
            por_insumo[pk] = explotado if anterior is None else _insumo_sumado(anterior, explotado)
    return sorted(por_insumo.values(), key=lambda i: i.insumo.clave)


def _insumo_sumado(uno: InsumoExplotado, otro: InsumoExplotado) -> InsumoExplotado:
    """El mismo insumo explotado dos veces, en uno: suma su cantidad, su importe y su importe a
    salario base. Sin cantidad si va en porcentaje; sin importe a salario base si a alguna de las
    dos le falta (una versión sin salarios): no es un parcial."""
    return InsumoExplotado(
        uno.insumo,
        _suma_o_vacia(uno.cantidad, otro.cantidad),
        _normal(uno.importe + otro.importe),
        _suma_o_vacia(uno.importe_a_salario_base, otro.importe_a_salario_base),
    )


def _suma_o_vacia(una: Decimal | None, otra: Decimal | None) -> Decimal | None:
    return None if una is None or otra is None else _normal(una + otra)


def sin_porcentaje(version: Version, nodos: list[Nodo]) -> list[Nodo]:
    """Los nodos con sus montos sin lo que va en porcentaje (`(%)mo`, la bolsa de la obra).

    Salen de la explosión, como su total en la pantalla de explosión: el importe es la suma de
    los insumos que no van en porcentaje y el precio unitario de un concepto, la de su explosión
    por unidad. Así, restando, no se deduce la bolsa. El de un concepto es su cantidad por su
    explosión por unidad (lo mismo que su explosión, sin recorrerla: con todos los conceptos de
    un presupuesto, la diferencia es de segundos).
    """
    agrupadores = [n for n in nodos if not n.es_concepto]
    importes = {
        renglon_id: sum((i.importe for i in insumos if not i.insumo.es_porcentaje), Decimal(0))
        for renglon_id, insumos in explosiones_en(version, agrupadores).items()
    }
    conceptos = RenglonDeVersion.objects.filter(
        version=version, renglon__in=[n.renglon_id for n in nodos if n.es_concepto]
    )
    explosion_de = dict(conceptos.values_list("renglon_id", "explosion_id"))
    por_unidad: dict[int, Decimal] = {}
    for insumo in InsumoPorUnidad.objects.filter(
        explosion__in=[e for e in explosion_de.values() if e is not None]
    ).select_related("insumo"):
        if not insumo.insumo.es_porcentaje:
            por_unidad[insumo.explosion_id] = (
                por_unidad.get(insumo.explosion_id, Decimal(0)) + insumo.importe
            )
    for nodo in nodos:
        if nodo.es_concepto:
            unitario = por_unidad.get(explosion_de.get(nodo.renglon_id), Decimal(0))
            importes[nodo.renglon_id] = nodo.cantidad * unitario
    return [
        replace(
            nodo,
            total=_normal(importes.get(nodo.renglon_id, Decimal(0))),
            precio_unitario=_normal(por_unidad.get(explosion_de.get(nodo.renglon_id), Decimal(0))),
        )
        for nodo in nodos
    ]


def _normal(valor: Decimal | None) -> Decimal | None:
    """Sin los ceros de relleno de la escala de Postgres (`65.202040…0` → `65.20204`)."""
    if valor is None:
        return None
    normal = valor.normalize()
    return normal.quantize(Decimal(1)) if normal == normal.to_integral() else normal


# Los decimales con que la base guarda cantidades e importes de Opus (`models._cantidad`).
_COMO_EN_LA_BASE = Decimal("1E-6")


def _como_en_la_base(valor: Decimal | None) -> Decimal | None:
    """Como lo guarda la base: a 6 decimales, redondeado como Postgres (la mitad, lejos del
    cero), y sin ceros de relleno."""
    if valor is None:
        return None
    return _normal(valor.quantize(_COMO_EN_LA_BASE, ROUND_HALF_UP))


def vigente_de(presupuesto) -> Version | None:
    """La versión vigente del presupuesto (o su pk): su FK `vigente`, leído de la base y no de
    una instancia que pudo quedar vieja. Es la única verdad de la vigente: la publicación lo
    cambia al final, así que mientras escribe la versión nueva se sigue viendo la anterior."""
    return Version.objects.filter(
        pk=Subquery(Presupuesto.objects.filter(pk=_id(presupuesto)).values("vigente")[:1])
    ).first()


def anterior_a(version: Version) -> Version | None:
    return Version.objects.filter(
        presupuesto=version.presupuesto_id, numero=version.numero - 1
    ).first()


def renglones_alrededor(version: Version, tramos: Iterable[Tramo]):
    """Los renglones de la versión (la subconsulta de sus id) que caen en alguno de esos tramos
    del preorden (`Tramo`) o los contienen: lo que cuelga de ellos y sus ancestros, sin armar el
    árbol. Es lo que `Arbol.anidadas_por_su_lugar` necesita para responder de las partidas de esos
    tramos lo mismo que con todas: la que contiene a una ocupa un ancestro de su renglón, y una
    solo contiene a las de su tramo.

    Un renglón cae en un tramo o lo contiene si sus tramos se enciman: en el preorden, dos tramos
    se enciman solo si uno cuelga del otro. Los que se enciman o se tocan van en uno
    (`_juntos`)."""
    se_enciman = _en_alguno_por(tramos, lambda orden, fin: Q(orden__lte=fin, fin__gte=orden))
    return RenglonDeVersion.objects.filter(se_enciman, version=version).values("renglon")


def nuevos_en(version: Version):
    """Los renglones que no venían en la versión anterior, en orden."""
    return RenglonDeVersion.objects.filter(version=version, nuevo=True).order_by("orden")


def retirados_en(version: Version):
    """Los renglones de la versión anterior que esta ya no trae. Para todas las versiones de un
    presupuesto, `cambios_por_version`."""
    anterior = anterior_a(version)
    if anterior is None:
        return Renglon.objects.none()
    return Renglon.objects.filter(filas__version=anterior).exclude(filas__version=version)


@dataclass(frozen=True)
class CambiosDeVersion:
    """Lo que una versión cambió respecto de la anterior, en número de renglones."""

    version: Version  # Con quien la publicó.
    nuevos: int  # Los que no venían en la anterior (`nuevos_en`).
    retirados: int  # Los de la anterior que ella ya no trae (`retirados_en`); 0 en la base.


def cambios_por_version(presupuesto) -> list[CambiosDeVersion]:
    """Las cuentas de `nuevos_en` y `retirados_en` de cada versión del presupuesto (o su pk),
    de la más reciente a la base, en una consulta: no crecen con las versiones.

    Los retirados salen de cuántos renglones trae cada una: los de la anterior menos los que
    siguen en ella, que son los suyos sin los nuevos. Vale porque «nuevo» es «no venía en la
    anterior» y cada renglón está una sola vez en una versión. La base no tiene anterior: 0."""
    filas = list(
        Version.objects.filter(presupuesto=_id(presupuesto))
        .select_related("publicada_por")
        .annotate(
            cuantos_renglones=Count("renglones"),
            cuantos_nuevos=Count("renglones", filter=Q(renglones__nuevo=True)),
        )
        .order_by("-numero")
    )
    renglones = {v.numero: v.cuantos_renglones for v in filas}
    return [
        CambiosDeVersion(
            version=v,
            nuevos=v.cuantos_nuevos,
            retirados=(
                renglones[v.numero - 1] - (v.cuantos_renglones - v.cuantos_nuevos)
                if v.numero - 1 in renglones
                else 0
            ),
        )
        for v in filas
    ]

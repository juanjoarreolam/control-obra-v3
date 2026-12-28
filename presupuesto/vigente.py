"""El presupuesto vigente de una obra: la interfaz de `presupuesto` para las demás apps.

Todo se pregunta sobre la **versión vigente**; nadie fuera de `presupuesto` lee renglones de una
versión concreta. Lo que cuelga del presupuesto (lotes, partidas de control, requisiciones)
apunta a `Renglon`, la identidad estable de un renglón entre versiones (ADR 0005).

**Interface para las demás apps** (la fija la fase 4 de la spec #79; compras y almacén solo
usan esto y no leen la rama modelo, el presupuesto del renglón ni el renglón del lote: lo
vigila `tests/test_el_presupuesto_visto_desde_fuera.py`):

    presupuestos(obra)              -> los presupuestos de la obra con versión vigente;
                                       `.traen_los_dos_tipos()`, si hay de vivienda y de
                                       urbanización (`presupuesto.tipo_de_presupuesto`). Para
                                       contar, sumar o filtrar en la base; para listarlos, la
                                       lectura que sigue
    lista_de_presupuestos(obra)     -> ListaDePresupuestos: los mismos como se muestran, en una
                                       consulta: `.en_orden`, `.agrupados` (por tipo),
                                       `.agrupando(lo_suyo)` (lo de cada uno, por tipo) y
                                       `.con_los_dos_tipos`. Toda lista de presupuestos de
                                       una obra sale de aquí; lo vigila
                                       `tests/test_un_solo_orden_de_presupuestos.py`
    de_toda_la_obra(obra)           -> el rótulo «De toda la obra: vivienda y urbanización» si la
                                       obra trae los dos tipos; None con uno. La única copia de
                                       «si trae los dos, el rótulo»: la pantalla y el Excel
    insumos(obra)                  -> los Insumo de la obra en algún presupuesto vigente
    partidas(presupuesto, solo=None) -> [PartidaDeControl] en la vigente, en el orden del árbol
    partidas_de_la_obra(obra)       -> QuerySet de todas sus partidas, retiradas incluidas
    hay_partidas(obra)              -> bool: si tiene alguna en la vigente de algún presupuesto
    lotes(presupuesto, solo=None)   -> [Lote] en la vigente, en el orden del árbol
    lugares_de_los_lotes(lotes)     -> {pk del lote: (lugar del presupuesto, lugar)}: de lotes de
                                       varios presupuestos en una consulta, para ponerlos en el
                                       orden común de los presupuestos y, en cada uno, en el
                                       del árbol; los retirados no salen
    importes(presupuesto, sin_porcentaje=False, vigentes=None, solo=None) -> Importes: el de Opus
                                       de cada partida y el de lo que no tiene partida (no
                                       cubierto); `vigentes`, todas las de `partidas`, si ya
                                       se leyeron; con `solo`, de esas partidas, leyendo lo que
                                       cuelga de ellas (sin lo no cubierto)
    importe_de_opus(obra, con_bolsa) -> Decimal: el de toda la obra, la suma del de cada concepto
                                       de sus presupuestos vigentes, vivienda y urbanización
                                       juntos (no la explosión), con la bolsa de la obra o sin
                                       ella. Lo leen el reporte de costo y la bolsa de indirectos
    importes_del_fisico(presupuesto, solo=None, vigentes=None) -> ImportesDelFisico: con qué se
                                       mide el % físico, sin la bolsa de la obra, y lo que no entra
                                       en él; con `solo`, de esas partidas, leyendo lo que cuelga
                                       de ellas; sin él, `vigentes` como en `importes`
    etiquetas(presupuesto, la_rama=None) -> [str]: los niveles del prototipo (o, sin lotes,
                                       las áreas de urbanización), en el orden del árbol; cada
                                       partida trae la suya en `partida.etiqueta`
    posiciones(presupuesto, vigentes=None) -> [Posicion]: la partida de la rama modelo con sus
                                       réplicas (`vigentes`, como en `importes`);
                                       `posicion.clave`, el pk de la partida que la identifica;
                                       `posicion.manda`, la que se edita y la nombra;
                                       `posicion.en_sus_lotes` y `.fuera_de_los_lotes`,
                                       las que están en un lote y las que una versión
                                       dejó sin él; `.se_ofrecen_sin_lote` y
                                       `.no_se_ofrecen`, cómo la ofrece un selector de partida
    posicion(partida)               -> Posicion | None (None si la partida se retiró)
    con_posiciones_fuera_de_los_lotes(obra) -> {pk del presupuesto}: los de la obra con alguna
                                       posición con todas sus partidas fuera de los lotes
                                       (`Posicion.solo_fuera_de_los_lotes`), sin leer todas sus
                                       partidas: solo las vigentes sin lote y las de sus posiciones
    admite_cargos(obra, cargos)     -> {cargo: Cargo}: si admite y, si no, por qué; el cargo es
                                       una partida (a su lote de hoy) o (partida, lote guardado)
    pendientes(cuales)              -> {pk}: de esas partidas, las que una versión dejó
                                       pendientes para control de obra (su avance no se captura),
                                       leyendo solo lo que ellas necesitan; se pregunta directo
    estado_de_las_partidas(presupuesto, la_rama=None) -> EstadoDeLasPartidas: lo mismo, de
                                       todas las del presupuesto, en el orden del árbol, con por
                                       qué quedó pendiente cada una (`Causa`) y las de una dentro
                                       de otra: para quien pregunta por todas («Por revisar»)
    sin_partida(presupuesto, con_importe=False) -> [LoteSinPartida]: los conceptos de la
                                       vigente que no cuelgan de ninguna partida (pendientes de
                                       asignar), por lote y agrupador; con su importe sin
                                       `(%)mo` con `con_importe`
    rutas_en_el_lote(presupuesto)   -> {PartidaDeControl: [Nodo]}: su ruta dentro de su lote
    explosion_por_partida(partidas) -> {PartidaDeControl: [InsumoExplotado]}, sin lo de las
                                       partidas anidadas (saldo por requisitar, salidas)
    explosion_del_presupuesto(presupuesto) -> [InsumoExplotado] de todo el presupuesto
    mano_de_obra(partidas)          -> {pk de la partida: ManoDeObra}: la de Opus de cada una
                                       en su lote, a salario base (None si a alguna de sus
                                       categorías le falta) y a salario real; las que no están en
                                       su versión vigente no salen. La leen el valor ganado de
                                       mano de obra y el importe de Opus de un destajo
    medidas(pares)                  -> {(pk de la partida, pk del lote): Medida | None}: la
                                       medida del avance de cada par (total y unidad), en dos
                                       consultas sin importar cuántos; None si no tiene. La lee
                                       la captura de avance (ADR 0031)
    sin_salario_base(obra)          -> {Presupuesto: SinSalarioBase}: de cada presupuesto vigente,
                                       las categorías de mano de obra sin salario base
                                       (`.categorias`), si no guardó ninguno (`.ningun_salario`)
                                       y la causa (`.anterior_al_importador`); sin explotar, en
                                       las mismas consultas con uno que con varios
    les_falta_el_salario_base(faltan) -> {Presupuesto: SinSalarioBase}: de esos, los que no
                                       traen el salario base de alguna categoría; con uno, la
                                       mano de obra de la obra va a salario real (la nómina y el
                                       importe de Opus de un destajo)
    viviendas(lotes)                -> {pk del lote: [Vivienda]}: las de cada lote vigente
                                       (lote + nivel + orientación); un retirado no tiene
    cuantas_viviendas(lotes)        -> int: cuántas tienen esos lotes (las de un contrato)
    para_nombrar(partida=, lote=)   -> los `select_related` para nombrar partida y lote
    pk_de(fila_o_pk)                -> el pk de una fila (obra, lote, partida…) o el pk mismo
    par_de_pk(cargo)                -> (pk de la partida, pk del lote): de un par (filas o pk) o
                                       de una partida, con su lote de hoy (None sin lotes)

**De paso** (para las pantallas de `presupuesto`; compras y almacén no las usan):

    lotes_retirados(presupuesto)    -> los Lote cuyo agrupador ya no está en la vigente o en su
                                       nivel de lotificación
    cuantas_partidas(presupuesto)   -> int: len(partidas(presupuesto)), contado en la base
    cuantos_conceptos_sin_partida(presupuesto) -> int: los de `partidas.conceptos_sin_partida`,
                                       contados sin armar el árbol ni las partidas
    partidas_retiradas(presupuesto) -> las PartidaDeControl cuyo renglón ya no está en la vigente
                                       (una de varios conceptos, ninguno de sus conceptos)
    partidas_y_retiradas(presupuesto) -> ([vigentes], [retiradas]): todas, en una consulta y sin
                                       el árbol; las vigentes como las da `partidas`
    anidadas(presupuesto)           -> [(PartidaDeControl, PartidaDeControl)]: las vigentes que
                                       una versión dejó dentro de otra, con la que la contiene,
                                       sin la rama modelo
    renglones_ocupados(partidas)    -> {id del Renglon: PartidaDeControl}: los renglones que
                                       ocupan, lo que se le pregunta al árbol (`versiones.Arbol`)
    partidas_alrededor(presupuesto, renglon, ancestros) -> lo mismo, solo de las vigentes que
                                       ocupan el renglón, lo que cuelga de él o sus ancestros:
                                       de qué partida es un renglón sin leerlas todas
    explosion_de_las_leidas(version, arbol, ocupados) -> lo de `explosion_por_partida`, de
                                       unas partidas ya leídas con el árbol de la vigente (sus
                                       renglones ocupados), sin releerlas: la explosión dividida
                                       por partida de control
    rama_modelo(presupuesto, vigentes=None) -> RamaModelo: qué lote es hoy la rama modelo
                                       (`.lote`) y qué partida manda en cada posición (`.mandan`,
                                       `.manda(partida)`, `.es_replica(partida)`,
                                       `.de_mas(partida)`, `.comparte_lote(partida)`,
                                       `.clave_como_replica(partida)`,
                                       `.se_edita_en_otro_lote(partida)`, `.de_la_rama`,
                                       `.en_otro_lote`, `.con_lotes_retirados`); la de la
                                       revisión antes de publicar, sobre el árbol del archivo:
                                       `RamaModelo.en_el_archivo(presupuesto, lote, partidas=,
                                       arbol=, retirados=)`

Toda función de aquí tiene usos fuera de las pruebas (lo vigila
`tests/test_el_presupuesto_visto_desde_fuera.py`): un renglón suelto (por ID de Opus, su
explosión, si se retiró) se pregunta a `versiones`, y las pruebas de cualquier app eligen
partidas por ID de Opus con `presupuesto.tests.utiles.renglon_de_opus`.

Las explosiones van en unidad de Opus y por clave del insumo; los insumos en porcentaje
(`(%)mo`) traen `cantidad=None` y solo importe. El importe de la mano de obra es a salario
real; `importe_a_salario_base` es el suyo a salario base (vacío en lo demás y en una versión
sin salarios, `versiones.InsumoExplotado`).

La versión vigente es el FK `Presupuesto.vigente`, leído de la base una vez en cada pregunta:
una instancia de `Presupuesto` guardada desde antes de publicar no hace que se responda sobre
una versión vieja, y mientras una publicación escribe la versión nueva (antes de cambiar el FK)
todo responde sobre la anterior.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal
from enum import Enum
from functools import cached_property
from typing import TYPE_CHECKING, Any, NamedTuple

from django.db.models import Count, Exists, F, OuterRef, Q, QuerySet, Subquery
from django.db.models.functions import Coalesce

from presupuesto import tipo_de_presupuesto, unidad_de_opus, versiones
from presupuesto.agrupar import Grupo, por_etiqueta
from presupuesto.models import (
    ConceptoDeLaPartida,
    Insumo,
    InsumoPorUnidad,
    Lote,
    PartidaDeControl,
    Presupuesto,
    Renglon,
    RenglonDeVersion,
    TipoDeRenglon,
    Version,
    ViviendaDelLote,
)
from presupuesto.opus import archivo as formato_opus
from presupuesto.versiones import InsumoExplotado, Nodo, SinSalarioBase

if TYPE_CHECKING:
    from presupuesto.partidas import LoteSinPartida

__all__ = [
    "Cargo",
    "Causa",
    "EstadoDeLasPartidas",
    "Importes",
    "ImportesDelFisico",
    "InsumoExplotado",
    "ListaDePresupuestos",
    "ManoDeObra",
    "Medida",
    "Nodo",
    "Posicion",
    "RamaModelo",
    "SinSalarioBase",
    "Vivienda",
    "admite_cargos",
    "clave_de_posicion",
    "con_posiciones_fuera_de_los_lotes",
    "cuantas_partidas",
    "cuantas_viviendas",
    "cuantos_conceptos_sin_partida",
    "de_toda_la_obra",
    "estado_de_las_partidas",
    "etiquetas",
    "explosion_de_las_leidas",
    "explosion_del_presupuesto",
    "explosion_por_partida",
    "hay_partidas",
    "importes",
    "importes_del_fisico",
    "insumos",
    "les_falta_el_salario_base",
    "lista_de_presupuestos",
    "lotes",
    "lotes_retirados",
    "lugares_de_los_lotes",
    "mano_de_obra",
    "medidas",
    "para_nombrar",
    "partidas",
    "partidas_de_la_obra",
    "partidas_retiradas",
    "partidas_y_retiradas",
    "pendientes",
    "pk_de",
    "posicion",
    "posiciones",
    "presupuestos",
    "rama_modelo",
    "rutas_en_el_lote",
    "sin_partida",
    "sin_salario_base",
    "viviendas",
]


def presupuestos(obra) -> QuerySet[Presupuesto]:
    return Presupuesto.objects.filter(obra=obra, vigente__isnull=False).select_related("vigente")


@dataclass(frozen=True)
class ListaDePresupuestos:
    """Los presupuestos vigentes de una obra como se muestran (`lista_de_presupuestos`)."""

    # En el orden de la app (`tipo_de_presupuesto.en_orden`): la vivienda antes que la
    # urbanización y, dentro de cada tipo, por nombre en orden natural.
    en_orden: list[Presupuesto]

    @cached_property
    def agrupados(self) -> list[Grupo]:
        """Los mismos por tipo (`tipo_de_presupuesto.agrupados`): solo los tipos que haya, cada
        grupo con su etiqueta («Vivienda», «Urbanización»). Se arman al pedirlos, una vez."""
        return tipo_de_presupuesto.agrupados(self.en_orden, ya_en_orden=True)

    @property
    def con_los_dos_tipos(self) -> bool:
        """Si la obra trae vivienda y urbanización: los rótulos y agrupaciones por tipo solo
        salen con los dos. Ya leído, sin consulta; en la consulta, que pregunta a la base, es
        otro nombre y un método: `presupuestos(obra).traen_los_dos_tipos()`."""
        return len(self.agrupados) == len(tipo_de_presupuesto.TIPOS)

    def agrupando(self, lo_suyo: Callable[[Presupuesto], Any]) -> list[Grupo]:
        """Los grupos por tipo con lo de cada presupuesto en sus `filas`, en el mismo orden:
        `lo_suyo(presupuesto)` lo da (su fila, sus secciones, él con su cuenta). El presupuesto
        para el que da None no sale, ni el tipo que se queda sin ninguno: hay más de un grupo
        solo si lo que sale es de los dos tipos."""
        grupos = []
        for grupo in self.agrupados:
            filas = [suyo for p in grupo.filas if (suyo := lo_suyo(p)) is not None]
            if filas:
                grupos.append(replace(grupo, filas=filas))
        return grupos


def lista_de_presupuestos(obra) -> ListaDePresupuestos:
    """Los presupuestos vigentes de la obra como se muestran, de una consulta: quien pinta
    presupuestos, o recorre algo presupuesto por presupuesto para pintarlo, los pide aquí y no
    ordena nada. `presupuestos(obra)` sigue siendo la consulta, para quien cuenta, suma o filtra
    en la base: el orden natural no se le puede pedir a ella."""
    return ListaDePresupuestos(tipo_de_presupuesto.en_orden(presupuestos(obra)))


def de_toda_la_obra(obra) -> str | None:
    """El rótulo de las pantallas y los Excel de toda la obra (compras, almacén, nómina, reporte
    de costo), `tipo_de_presupuesto.DE_TODA_LA_OBRA`, si la obra trae vivienda y urbanización
    entre sus presupuestos vigentes; con un solo tipo, None: se ve como antes. Hace una consulta.
    En una plantilla, `{% de_toda_la_obra obra %}` (`rotulos`)."""
    if presupuestos(obra).traen_los_dos_tipos():
        return tipo_de_presupuesto.DE_TODA_LA_OBRA
    return None


def partidas_de_la_obra(obra) -> QuerySet[PartidaDeControl]:
    """Todas las partidas de control de la obra, retiradas incluidas, con lo que hace falta
    para nombrarlas (`str(partida)`, `partida.presupuesto`). Para buscar la que llega en una
    URL; si admite cargos lo dice `admite_cargos`."""
    return PartidaDeControl.objects.filter(presupuesto__obra=obra).select_related(
        *para_nombrar(partida="")
    )


def hay_partidas(obra) -> bool:
    """¿Tiene la obra alguna partida de control en la versión vigente de alguno de sus
    presupuestos? Una consulta, sin armar la lista de `partidas`."""
    return PartidaDeControl.objects.filter(
        _en_la_version(OuterRef("presupuesto__vigente")),
        presupuesto__obra=obra,
    ).exists()


def para_nombrar(partida: str | None = None, lote: str | None = None) -> list[str]:
    """Lo que una consulta de otra app trae con `select_related` para nombrar sin más consultas
    la partida de control (`str(partida)`, `partida.nombre`, `partida.presupuesto`) y el lote
    (`lote.nombre`, `partida.en(lote)`) a los que llega por esos caminos. `partida=""`: la
    consulta es de partidas de control.

        renglones.select_related("insumo", *vigente.para_nombrar(partida="partida", lote="lote"))
    """

    def camino(desde: str, *resto: str) -> str:
        return "__".join(p for p in (desde, *resto) if p)

    caminos = []
    if partida is not None:
        caminos += [
            camino(partida, "presupuesto"),
            camino(partida, "renglon", "padre"),  # el agrupador de un concepto
            camino(partida, "agrupador"),  # el de una partida de varios conceptos
            camino(partida, "lote", "renglon"),
        ]
    if lote is not None:
        caminos.append(camino(lote, "renglon"))
    return caminos


def insumos(obra) -> QuerySet[Insumo]:
    """Los insumos de la obra que vienen en la explosión de alguno de sus presupuestos vigentes.
    Los demás insumos de la obra (p. ej. uno que llegó por un traspaso) no están en ellos."""
    return Insumo.objects.filter(
        obra=obra,
        pk__in=InsumoPorUnidad.objects.filter(
            explosion__version__in=presupuestos(obra).values("vigente")
        ).values("insumo"),
    )


def _filas_de_lote() -> QuerySet[RenglonDeVersion]:
    """Las filas en las que un renglón es lote: agrupador en el nivel de lotificación de su
    presupuesto (`Arbol.lotes`). Un lote cuya fila en la versión vigente no es así (el agrupador
    se retiró o salió de su nivel) es un lote retirado: los lotes vigentes nunca se anidan."""
    return RenglonDeVersion.objects.filter(
        tipo=TipoDeRenglon.AGRUPADOR, nivel=F("version__presupuesto__nivel_de_lotificacion")
    )


def lotes(presupuesto: Presupuesto, solo=None) -> list[Lote]:
    """Los lotes vigentes del presupuesto (su agrupador está en la versión vigente, en el nivel
    de lotificación), en el orden del árbol, cada uno con su ficha (manzana y etapa).

    Un presupuesto sin nivel de lotificación no tiene lotes (lista vacía). `solo` (lotes o sus
    pk) la limita a esos, en la consulta: los que no estén vigentes no salen.
    """
    consulta = Lote.objects.filter(
        renglon__filas__in=_filas_de_lote().filter(version=versiones.vigente_de(presupuesto))
    )
    if solo is not None:
        consulta = consulta.filter(pk__in={pk_de(lote) for lote in solo})
    return list(
        consulta.annotate(orden=F("renglon__filas__orden"))
        .select_related("renglon", "manzana", "etapa")
        .order_by("orden")
    )


def lugares_de_los_lotes(lotes) -> dict[int, tuple[int, int]]:
    """{pk del lote: (lugar de su presupuesto, su lugar en el árbol de la versión vigente)} de
    esos lotes (o sus pk), de cualquier presupuesto, en una sola consulta: ordenar por ese lugar
    los pone presupuesto por presupuesto en el orden común (`tipo_de_presupuesto.lugares`: la
    vivienda antes que la urbanización y por nombre en orden natural) y, en cada uno, en el
    orden del árbol (`lotes`). El lugar del presupuesto es su índice en ese orden entre los
    presupuestos de esos lotes. Los lotes que ya no están en la vigente (retirados) no salen.
    De cada fila trae solo su lugar y, de su presupuesto, el nombre y el nivel (su tipo)."""
    pks = {pk_de(lote) for lote in lotes}
    if not pks:
        return {}
    filas = list(
        _filas_de_lote()
        .filter(version=F("version__presupuesto__vigente"), renglon__lote__in=pks)
        .annotate(el_lote=F("renglon__lote"))
        .select_related("version__presupuesto")
        .only(
            "orden",
            "version__presupuesto__nombre",
            "version__presupuesto__nivel_de_lotificacion",
        )
    )
    lugar = tipo_de_presupuesto.lugares(fila.version.presupuesto for fila in filas)
    return {fila.el_lote: (lugar[fila.version.presupuesto.pk], fila.orden) for fila in filas}


def lotes_retirados(presupuesto: Presupuesto) -> QuerySet[Lote]:
    """Los lotes cuyo agrupador ya no está en la versión vigente o ya no está en el nivel de
    lotificación. Conservan lo que se les cargó (requisiciones) y su ficha, y no admiten cargos
    nuevos.

    La vigente va como subconsulta (el FK leído de la base, como `versiones.vigente_de`): así es
    una sola consulta, y `RamaModelo._llegaron_con_su_lote` sin retirados no lee nada más."""
    la_vigente = Presupuesto.objects.filter(pk=pk_de(presupuesto)).values("vigente")[:1]
    en_la_vigente = _filas_de_lote().filter(version=Subquery(la_vigente))
    return (
        Lote.objects.filter(renglon__presupuesto=presupuesto)
        .exclude(Exists(en_la_vigente.filter(renglon=OuterRef("renglon"))))
        .select_related("renglon", "manzana", "etapa")
        .order_by("renglon__opus_id")
    )


def partidas(presupuesto: Presupuesto, solo=None) -> list[PartidaDeControl]:
    """Las partidas de control que están en la versión vigente, en el orden del árbol: una de
    varios conceptos, si alguno de sus conceptos lo está, en el lugar del primero.

    Cada una trae su `renglon` (con su `padre`, que nombra a un concepto) o, si es de varios
    conceptos, su `agrupador`, y su `lote` (None en un presupuesto sin lotes).
    `solo` (partidas o sus pk) la limita a esas, en la consulta: las que no estén vigentes no
    salen. Con unas cuantas es mucho más rápida que la de todas. Si es una consulta (un QuerySet
    de partidas o de sus pk), va como subconsulta y no se lee aparte.
    """
    return _partidas_en(versiones.vigente_de(presupuesto), presupuesto, solo)


def _partidas_en(version, presupuesto: Presupuesto, solo=None) -> list[PartidaDeControl]:
    """`partidas` en `version` (la vigente), para quien ya la preguntó (`_estado_de`)."""
    consulta = _con_su_lugar(_las_suyas_en(version, presupuesto), version)
    if isinstance(solo, QuerySet):
        consulta = consulta.filter(pk__in=solo)
    elif solo is not None:
        consulta = consulta.filter(pk__in={pk_de(p) for p in solo})
    return list(consulta.select_related(*para_nombrar(partida="")).order_by("orden"))


def cuantas_partidas(presupuesto: Presupuesto) -> int:
    """Cuántas partidas de control están en la versión vigente: `len(partidas(presupuesto))`
    contado en la base, sin armar su lugar en el árbol ni sus relaciones. 0 sin vigente."""
    version = versiones.vigente_de(presupuesto)
    if version is None:
        return 0
    return _las_suyas_en(version, presupuesto).count()


def cuantos_conceptos_sin_partida(presupuesto: Presupuesto) -> int:
    """Cuántos conceptos de la versión vigente no son de una partida ni cuelgan de una:
    `len(partidas.conceptos_sin_partida(presupuesto))` por su lugar en el preorden, sin armar el
    árbol ni traer las partidas. 0 sin vigente."""
    version = versiones.vigente_de(presupuesto)
    if version is None:
        return 0
    filas = RenglonDeVersion.objects.filter(version=version)
    suyas = PartidaDeControl.objects.filter(presupuesto=presupuesto)
    ocupados = filas.filter(
        Q(renglon__in=suyas.values("renglon"))
        | Q(renglon__in=ConceptoDeLaPartida.objects.filter(partida__in=suyas).values("renglon"))
    )
    # El `fin` de cada renglón que ocupa una partida, por su `orden`: cubre de uno al otro.
    fines = dict(ocupados.values_list("orden", "fin"))
    conceptos = set(filas.filter(tipo=TipoDeRenglon.CONCEPTO).values_list("orden", flat=True))
    cuantos, cubierto_hasta = 0, -1
    for orden in sorted(conceptos | fines.keys()):
        cubierto_hasta = max(cubierto_hasta, fines.get(orden, -1))
        if orden in conceptos and orden > cubierto_hasta:
            cuantos += 1
    return cuantos


def _las_suyas_en(version, presupuesto, **filtro) -> QuerySet[PartidaDeControl]:
    """Las partidas de control del presupuesto (él o su pk) que están en su `version`
    (`_en_la_version`, con su `filtro`): las de `partidas`, las que cuenta `cuantas_partidas` y
    las de `_partidas_entre`."""
    # Por su presupuesto, para no preguntarle a la versión por las partidas de otros.
    return PartidaDeControl.objects.filter(
        _en_la_version(version, **filtro), presupuesto=pk_de(presupuesto)
    )


def _sus_filas(version, **filtro) -> tuple[QuerySet[RenglonDeVersion], QuerySet[RenglonDeVersion]]:
    """Las filas de `version` (con `filtro`) que ocupa la partida de la consulta de afuera
    (`OuterRef`): las de los renglones que dice `renglones_ocupados`. En dos consultas, una por
    cada forma de guardarse, para que cada una vaya por su índice: la fila de su agrupador o su
    concepto, y las de sus conceptos si es de varios conceptos; una de las dos sale vacía.
    `version` es una `Version`, su pk o una expresión de la consulta de afuera
    (`OuterRef("vigente")`)."""
    filas = RenglonDeVersion.objects.filter(version=version, **filtro)
    return (
        filas.filter(renglon=OuterRef("renglon")),
        filas.filter(renglon__en_la_partida__partida=OuterRef("pk")),
    )


def _en_la_version(version, **filtro) -> Q:
    """Si la partida de la consulta está en la versión: si tiene alguna fila en ella (una de
    varios conceptos, si alguno de sus conceptos está). El único lugar que dice si una partida
    está en la vigente o es una partida retirada; lo preguntan `partidas` (y con ella `posicion`
    y `pendientes`), `cuantas_partidas`, `partidas_retiradas`, `hay_partidas`, `admite_cargos` y
    `explosion_por_partida`; `partidas_y_retiradas` lo sabe por el lugar de cada una
    (`_con_su_lugar`), que sale de las mismas filas. Con `filtro`, si tiene alguna de esas filas
    (`_partidas_entre`)."""
    propias, de_sus_conceptos = _sus_filas(version, **filtro)
    return Exists(propias) | Exists(de_sus_conceptos)


def _con_su_lugar(consulta: QuerySet[PartidaDeControl], version) -> QuerySet[PartidaDeControl]:
    """Las partidas de la consulta con su lugar en el árbol de `version` (como en `_sus_filas`):
    `orden`, el de su primera fila (el de su primer concepto vigente, en una de varios
    conceptos), y `fin`, el último renglón que cuelga de ellas."""

    def primera(campo: str, orden: str) -> Coalesce:
        return Coalesce(
            *(Subquery(f.order_by(orden).values(campo)[:1]) for f in _sus_filas(version))
        )

    return consulta.annotate(orden=primera("orden", "orden"), fin=primera("fin", "-fin"))


def renglones_ocupados(partidas) -> dict[int, PartidaDeControl]:
    """Los renglones que ocupan esas partidas (de cualquier versión), cada uno con la partida que
    lo ocupa: una partida de agrupador o de concepto, el suyo; una de varios conceptos, cada uno
    de sus conceptos, como si fuera una partida de concepto. El único lugar que lo dice. Una
    consulta si hay partidas de varios conceptos.

    Es lo que se le pregunta al árbol (`versiones.Arbol`), que solo sabe de renglones: la partida
    que contiene a otra, los conceptos sueltos, el reparto de conceptos por partida. Lo que el
    árbol responde por renglón se junta por partida con este mismo mapa."""
    partidas = list(partidas)
    resultado = {p.renglon_id: p for p in partidas if not p.es_de_varios_conceptos}
    de_varios = {p.pk: p for p in partidas if p.es_de_varios_conceptos}
    if de_varios:
        conceptos = ConceptoDeLaPartida.objects.filter(partida__in=de_varios)
        for renglon, partida in conceptos.values_list("renglon", "partida"):
            resultado[renglon] = de_varios[partida]
    return resultado


@dataclass(frozen=True)
class Importes:
    """Los importes de Opus de un presupuesto vigente: el costo directo (el `total` de Opus, con
    lo que va en porcentaje salvo con `sin_porcentaje`)."""

    partidas: dict[int, Decimal]  # por pk de cada partida vigente (o de las pedidas, con `solo`)
    no_cubierto: Decimal | None  # el de los conceptos sin partida de control; None con `solo`


def importes(
    presupuesto: Presupuesto, *, sin_porcentaje: bool = False, vigentes=None, solo=None
) -> Importes:
    """El importe de cada partida de control vigente y el que no cubre ninguna. El de una
    partida es el de los conceptos que cuelgan de ella: cada concepto cuenta en una sola
    partida, así que el de una que contiene a otra (anidada) no cuenta lo de la de adentro.

    Con `sin_porcentaje`, sin lo que va en porcentaje (`(%)mo`, la bolsa de la obra), como el
    visor del presupuesto a quien ve costos y no la bolsa: restando, no se deduce la bolsa.

    `vigentes`: todas las partidas vigentes del presupuesto (`partidas`), si quien pregunta ya
    las leyó; sin él, se leen aquí.

    `solo`: unas partidas vigentes leídas con su lugar en el árbol (las de `partidas`), como en
    `importes_del_fisico`: responde solo por ellas, con las mismas cifras, leyendo solo lo que
    cuelga de ellas; lo que ninguna cubre no se sabe (`no_cubierto` va en None). Con
    `vigentes`, un `TypeError`."""
    if solo is not None:
        if vigentes is not None:
            raise TypeError("`vigentes` es para la respuesta de todo el presupuesto, sin `solo`.")
        return Importes(
            _importes_de_unas(presupuesto, list(solo), sin_porcentaje=sin_porcentaje), None
        )
    if vigentes is None:
        vigentes = partidas(presupuesto)
    return _importes_de(presupuesto, vigentes, sin_porcentaje=sin_porcentaje)


def importe_de_opus(obra, *, con_bolsa: bool) -> Decimal:
    """El importe de Opus de la obra: el de los conceptos de sus presupuestos vigentes, vivienda y
    urbanización juntos, que Opus redondea uno por uno (difiere de la explosión por centavos). Con
    `con_bolsa`, con lo que va en porcentaje (`(%)mo`, la bolsa de la obra); sin él, el que el
    visor y Avance muestran a quien no ve la bolsa. Sin presupuestos vigentes, 0."""
    total = Decimal(0)
    for presupuesto in presupuestos(obra):
        de_este = importes(presupuesto, sin_porcentaje=not con_bolsa)
        total += sum(de_este.partidas.values(), de_este.no_cubierto)
    return total


def _importes_de(presupuesto: Presupuesto, vigentes, *, sin_porcentaje: bool) -> Importes:
    """`importes`, con las partidas vigentes del presupuesto ya leídas."""
    version = versiones.vigente_de(presupuesto)
    if version is None:
        return Importes({}, Decimal(0))
    arbol = versiones.arbol_de(version)
    de_cada_una, no_cubierto = _de_cada_una(
        version, arbol, vigentes, vigentes, sin_porcentaje=sin_porcentaje, de_todo=True
    )
    return Importes(de_cada_una, no_cubierto)


def _importes_de_unas(
    presupuesto: Presupuesto, pedidas, *, sin_porcentaje: bool = True
) -> dict[int, Decimal]:
    """El importe de cada una de las `pedidas` (vigentes, con su lugar: `partidas`), sin la
    bolsa salvo sin `sin_porcentaje`, como en `_importes_de`, leyendo solo lo que cuelga de
    ellas: su tramo del árbol (el de una de varios conceptos va de su primer concepto al último) y
    las demás partidas que ocupan algo de él, que pueden tomarles conceptos. Lo que ninguna cubre
    no se sabe."""
    version = versiones.vigente_de(presupuesto)
    if version is None or not pedidas:
        return {}
    tramos = [_tramo(p) for p in pedidas]
    arbol = versiones.arbol_de(version, tramos=tramos)
    demas = _las_suyas_en(
        version, presupuesto, renglon__in=versiones.renglones_en(version, tramos)
    ).exclude(pk__in=[p.pk for p in pedidas])
    de_cada_una, _ = _de_cada_una(
        version, arbol, [*pedidas, *demas], pedidas, sin_porcentaje=sin_porcentaje, de_todo=False
    )
    return de_cada_una


def _tramo(partida: PartidaDeControl) -> versiones.Tramo:
    """El de la partida en el preorden de la vigente, como lo trae `partidas`."""
    return (partida.orden, partida.fin)


def _de_cada_una(
    version, arbol, ocupantes, pedidas, *, sin_porcentaje: bool, de_todo: bool
) -> tuple[dict[int, Decimal], Decimal | None]:
    """El importe de cada una de las `pedidas`: el de los conceptos de `arbol` (el de la versión
    o unos tramos de él) que el árbol le da a ella de entre los `ocupantes`, las partidas que
    ocupan sus renglones (cada concepto, a la más cercana que lo contiene); y el de lo que
    ninguna cubre, que solo se suma con `de_todo`, el árbol entero con todas las vigentes (si no,
    None). La cuenta de `importes` y de `importes_del_fisico`, de todo el presupuesto o de unas
    partidas."""
    ocupados = renglones_ocupados(ocupantes)
    por_renglon = arbol.conceptos_por_partida(ocupados)
    # Lo que el árbol reparte por renglón ocupado, junto por partida.
    de_cada_una: dict[int, list[Nodo]] = {p.pk: [] for p in pedidas}
    for renglon, nodos in por_renglon.items():
        if renglon is not None and ocupados[renglon].pk in de_cada_una:
            de_cada_una[ocupados[renglon].pk] += nodos
    sin_partida = por_renglon.get(None, []) if de_todo else None
    if sin_porcentaje:
        todos = [n for nodos in [*de_cada_una.values(), sin_partida or []] for n in nodos]
        sin = {n.renglon_id: n for n in versiones.sin_porcentaje(version, todos)}
        de_cada_una = {pk: [sin[n.renglon_id] for n in nodos] for pk, nodos in de_cada_una.items()}
        if sin_partida is not None:
            sin_partida = [sin[n.renglon_id] for n in sin_partida]

    def suma(nodos) -> Decimal:
        return sum((n.total for n in nodos), Decimal(0))

    return (
        {pk: suma(nodos) for pk, nodos in de_cada_una.items()},
        None if sin_partida is None else suma(sin_partida),
    )


@dataclass(frozen=True)
class ImportesDelFisico:
    """Con qué se mide el % físico de un presupuesto vigente (`CONTEXT.md`, «% físico»): el importe
    de Opus de cada partida, sin la bolsa de la obra."""

    entran: dict[int, Decimal]  # por pk de cada partida que cuenta
    fuera_de_los_lotes: dict[int, Decimal]  # por pk de cada una que no: su paso no se mide
    # El de los conceptos sin partida de control: `no_cubierto`. None si se pidieron unas partidas.
    _no_cubierto: Decimal | None = field(repr=False)

    @property
    def no_cubierto(self) -> Decimal:
        """El de los conceptos sin partida de control; de unas partidas (`solo`) no se sabe:
        preguntarlo es un error de quien pregunta."""
        if self._no_cubierto is None:
            raise ValueError("Lo que ninguna partida cubre solo se sabe de todo el presupuesto.")
        return self._no_cubierto

    @property
    def no_entra(self) -> Decimal:
        """Lo que se avisa que no entra: lo que ninguna partida cubre y las fuera de los lotes.
        Como `no_cubierto`, solo de todo el presupuesto."""
        return self.no_cubierto + sum(self.fuera_de_los_lotes.values(), Decimal(0))


def importes_del_fisico(presupuesto: Presupuesto, solo=None, *, vigentes=None) -> ImportesDelFisico:
    """Los importes del % físico: la única definición de esas cifras, para que todas las pantallas
    den la misma. Se multiplican por el paso de cada partida y se dividen entre su suma.

    Una partida que una versión dejó fuera de los lotes no cuenta ni arriba ni abajo de la
    división: lo capturado se queda en su lote de antes, y vuelve a contar si otra versión la
    devuelve a él. Quién está fuera lo dice `PartidaDeControl.fuera_de_los_lotes`; el ganado por
    tipo de insumo del reporte de costo no se lo pregunta: confía en que su paso es 0, porque sin
    lote no se le captura.

    `solo`: unas partidas vigentes leídas con su lugar en el árbol (las de `partidas` o de
    `posiciones`), que no se vuelven a leer. Responde solo por esas, con las mismas cifras que de
    todo el presupuesto, leyendo solo lo que cuelga de ellas (`_importes_de_unas`); lo que ninguna
    partida cubre no se sabe (`no_cubierto` y `no_entra` no se preguntan).

    `vigentes`, sin `solo`: todas las partidas vigentes del presupuesto (`partidas`), si quien
    pregunta ya las leyó; sin él, se leen aquí. Con `solo` no tiene a qué responder: los dos
    juntos son un `TypeError`."""
    if solo is not None and vigentes is not None:
        raise TypeError("`vigentes` es para la respuesta de todo el presupuesto, sin `solo`.")
    if solo is None:
        vigentes = partidas(presupuesto) if vigentes is None else vigentes
        sin_bolsa = _importes_de(presupuesto, vigentes, sin_porcentaje=True)
        de_cada_una, no_cubierto = sin_bolsa.partidas, sin_bolsa.no_cubierto
    else:
        vigentes = list(solo)
        de_cada_una, no_cubierto = _importes_de_unas(presupuesto, vigentes), None
    fuera = {p.pk for p in vigentes if p.fuera_de_los_lotes}
    return ImportesDelFisico(
        {pk: importe for pk, importe in de_cada_una.items() if pk not in fuera},
        {pk: de_cada_una[pk] for pk in fuera},
        no_cubierto,
    )


def etiquetas(presupuesto: Presupuesto, la_rama: "RamaModelo | None" = None) -> list[str]:
    """Las etiquetas de ubicación del presupuesto, distintas y en el orden del árbol (la primera
    vez que salen), para agrupar la captura y los porcentajes (ADR 0011): en un prototipo, los
    niveles del prototipo (las de las partidas que mandan en la rama modelo y en las posiciones
    sin partida en ella, `RamaModelo`; no hay niveles por lote); sin lotes, las áreas de
    urbanización de todas sus partidas. Sin etiqueta no cuenta: es todo el edificio. Cada partida
    trae la suya en `partida.etiqueta`.

    Si alguna se edita en otro lote, va en el lugar que tiene dentro de su lote
    (`_en_el_orden_del_prototipo`): en el del árbol completo, un lote anterior adelantaría su
    nivel. `la_rama`: la del presupuesto, si quien pregunta ya la tiene (`partidas.Lectura`)."""
    usadas = _en_el_orden_del_prototipo(la_rama or rama_modelo(presupuesto))
    return [etiqueta for etiqueta in dict.fromkeys(p.etiqueta for p in usadas) if etiqueta]


def _en_el_orden_del_prototipo(la_rama: "RamaModelo") -> list[PartidaDeControl]:
    """Las que mandan en la rama modelo y fuera de los lotes, en el orden del árbol, con cada una de
    `en_otro_lote` justo después de la posición que la antecede dentro de su lote y que ya esté en
    la lista; sin ninguna, al principio. Se compara la posición, no su lugar dentro del lote: los
    lotes no tienen por qué tener la misma forma, y un agrupador de más recorre lo que le sigue.
    Entran en el orden del árbol: lo que antecede a una, si se edita en otro lote, ya entró."""
    de_la_rama = set(la_rama.de_la_rama)
    resultado = [
        p for p in la_rama.vigentes if p in de_la_rama or (p.lote_id is None and la_rama.manda(p))
    ]
    claves = [clave_de_posicion(p) for p in resultado]
    for partida in la_rama.en_otro_lote:
        del_lote = [p for p in la_rama.vigentes if p.lote_id == partida.lote_id]
        antes = del_lote[: del_lote.index(partida)]
        la_que_antecede = next(
            (c for c in map(clave_de_posicion, reversed(antes)) if c in claves), None
        )
        lugar = 0 if la_que_antecede is None else claves.index(la_que_antecede) + 1
        resultado.insert(lugar, partida)
        claves.insert(lugar, clave_de_posicion(partida))
    return resultado


@dataclass(frozen=True)
class Vivienda:
    """Una vivienda de un lote vigente. Su identidad es lote + nivel (`etiqueta`) + orientación;
    no lleva número ni nombre. En un prototipo sin niveles el lote es la vivienda: `etiqueta` vacía
    y la orientación de su ficha (vacía si no se ha capturado)."""

    lote: Lote
    etiqueta: str
    orientacion: str


def viviendas(cuales) -> dict[int, list[Vivienda]]:
    """Las viviendas de cada lote (lotes o sus pk, de cualquier presupuesto), por pk del lote.

    Las de un lote vertical son las de su ficha (`presupuesto.viviendas`: la réplica del
    prototipo con sus excepciones) en los niveles de hoy del prototipo (`etiquetas`), en ese
    orden y, dentro del nivel, en el que se capturaron; las de un nivel que el prototipo ya no
    tiene no cuentan. Sin niveles, el lote es una vivienda. Un lote retirado no tiene: los lotes
    retirados no reciben viviendas (conservan las suyas, que no cuentan). El que una versión trae
    de vuelta recibe al publicarse las del prototipo de hoy, salvo que tenga excepciones: entonces
    conserva las suyas (`presupuesto.viviendas.al_publicar`). Unas cuatro consultas por
    presupuesto."""
    pks = {pk_de(lote) for lote in cuales}
    resultado: dict[int, list[Vivienda]] = {pk: [] for pk in pks}
    por_presupuesto: dict[int, list[int]] = {}
    for pk, presupuesto in Lote.objects.filter(pk__in=pks).values_list(
        "pk", "renglon__presupuesto"
    ):
        por_presupuesto.setdefault(presupuesto, []).append(pk)
    for presupuesto in Presupuesto.objects.filter(pk__in=por_presupuesto):
        vigentes = {
            lote.pk: lote for lote in lotes(presupuesto, solo=por_presupuesto[presupuesto.pk])
        }
        niveles = etiquetas(presupuesto)
        if not niveles:
            for lote in vigentes.values():
                resultado[lote.pk] = [Vivienda(lote, "", lote.orientacion)]
            continue
        orden = {etiqueta: i for i, etiqueta in enumerate(niveles)}
        filas = ViviendaDelLote.objects.filter(lote__in=vigentes, etiqueta__in=niveles)
        # `sorted` es estable: dentro del nivel queda el orden de captura (`Meta.ordering`).
        for fila in sorted(filas, key=lambda f: orden[f.etiqueta]):
            resultado[fila.lote_id].append(
                Vivienda(vigentes[fila.lote_id], fila.etiqueta, fila.orientacion)
            )
    return resultado


def cuantas_viviendas(cuales) -> int:
    """Cuántas viviendas tienen esos lotes (lotes o sus pk), p. ej. los de un contrato o los de
    un prototipo (`viviendas`)."""
    return sum(len(de_un_lote) for de_un_lote in viviendas(cuales).values())


@dataclass(frozen=True)
class Posicion:
    """Una partida de control de la rama modelo junto con sus réplicas en los demás lotes: lo
    que se elige antes que los lotes. En un presupuesto sin lotes, y para una partida elegida a
    mano en otro lote, la posición es solo esa partida.

    Una versión puede dejar una de sus partidas vigente y sin lote, arriba del nivel de
    lotificación (`PartidaDeControl.fuera_de_los_lotes`), sea la de la rama modelo o una réplica:
    `partidas` la trae con las demás; `en_sus_lotes` y `fuera_de_los_lotes` las separan, y
    `con_lotes` responde por las que siguen en un lote, no por la que manda."""

    presupuesto: Presupuesto
    # Todas las vigentes, en el orden del árbol: las de sus lotes y la que quedó fuera de ellos.
    partidas: list[PartidaDeControl]
    # La que se edita (`RamaModelo.mandan`): su nombre y su etiqueta son los de la posición. La
    # primera del árbol puede ser una clave que llegó con su lote, a la que ya no le llega lo que
    # se cambia.
    manda: PartidaDeControl

    @property
    def nombre(self) -> str:
        return self.manda.nombre

    @property
    def partes_del_nombre(self) -> tuple[str, str]:
        return self.manda.partes_del_nombre

    @property
    def clave(self) -> int:
        """El pk de la partida que identifica la posición entre versiones: la de la rama modelo
        (aunque se haya retirado y sigan sus réplicas) o, sin réplicas, la partida misma. Lo que
        guarda otra app que liga algo a la posición (p. ej. un concepto del contrato)."""
        return clave_de_posicion(self.partidas[0])

    @property
    def con_lotes(self) -> bool:
        """Si tiene alguna partida en un lote. Falso sin lotes y en la posición cuya única
        partida quedó fuera de los lotes; para saber si el presupuesto tiene lotes,
        `presupuesto.nivel_de_lotificacion is not None`."""
        return bool(self.en_sus_lotes)

    @property
    def en_sus_lotes(self) -> list[PartidaDeControl]:
        """Las de la posición que están en un lote, en el orden del árbol: las que se eligen
        lote por lote. Ninguna en un presupuesto sin lotes."""
        return [p for p in self.partidas if p.lote_id is not None]

    @property
    def fuera_de_los_lotes(self) -> list[PartidaDeControl]:
        """Las que una versión dejó vigentes y sin lote (`PartidaDeControl.fuera_de_los_lotes`),
        en el orden del árbol: no tienen ubicación y quedan pendientes para control de obra.
        Ninguna en un presupuesto sin lotes."""
        return [p for p in self.partidas if p.fuera_de_los_lotes]

    @property
    def solo_fuera_de_los_lotes(self) -> bool:
        """Si el presupuesto tiene lotes y ninguna de sus partidas quedó en uno: lo que se le
        carga va a la de fuera que se elija (`se_ofrecen_sin_lote`), y donde se cuentan sus lotes
        va el rótulo «Fuera de los lotes». Falso sin lotes, donde `con_lotes` también lo es."""
        return bool(self.fuera_de_los_lotes) and not self.en_sus_lotes

    @property
    def se_ofrecen_sin_lote(self) -> list[PartidaDeControl]:
        """Las que un selector de partida (la requisición, la salida del almacén) ofrece cada una
        en su fila, sin paso de lotes, y a las que carga lo que se pide o se saca por ella: con
        todas sus partidas fuera de los lotes, cada una, en el orden del árbol; en un presupuesto
        sin lotes, la partida misma. Ninguna si tiene alguna en un lote: esas se ofrecen por sus
        lotes (`en_sus_lotes`)."""
        if self.en_sus_lotes:
            return []
        return self.partidas

    @property
    def no_se_ofrecen(self) -> list[PartidaDeControl]:
        """Las que quedaron fuera de los lotes cuando la posición tiene alguna en uno, en el orden
        del árbol: ningún selector las ofrece, lo que se carga sigue a las de sus lotes y la
        pantalla avisa de ellas. Ninguna si todas quedaron fuera (`se_ofrecen_sin_lote`) ni en un
        presupuesto sin lotes."""
        return self.fuera_de_los_lotes if self.en_sus_lotes else []

    @property
    def etiqueta(self) -> str:
        """La etiqueta de ubicación de la posición: la de la que manda (`agrupar.por_etiqueta`
        agrupa posiciones por ella)."""
        return self.manda.etiqueta

    @property
    def etiqueta_o_rotulo(self) -> str:
        """Su etiqueta o, sin ella, el rótulo único (`PartidaDeControl.etiqueta_o_rotulo`)."""
        return self.manda.etiqueta_o_rotulo


def posiciones(presupuesto: Presupuesto, vigentes=None) -> list[Posicion]:
    """Las posiciones del presupuesto en el orden del árbol (el de su primera partida).

    Una partida de la rama modelo que una versión movió a otro lote conserva sus réplicas: su
    posición puede juntar dos partidas del mismo lote (queda pendiente para control de obra).

    `vigentes`: todas las partidas vigentes del presupuesto (`partidas`), si quien pregunta ya
    las leyó (Avance › Posiciones, para sus pesos); sin él, se leen aquí."""
    la_rama = rama_modelo(presupuesto, partidas(presupuesto) if vigentes is None else vigentes)
    return [
        Posicion(presupuesto, suyas, la_rama.mandan[clave])
        for clave, suyas in la_rama.de_cada_posicion.items()
    ]


def con_posiciones_fuera_de_los_lotes(obra) -> set[int]:
    """Los pk de los presupuestos vigentes de la obra que tienen alguna posición con todas sus
    partidas fuera de los lotes (`Posicion.solo_fuera_de_los_lotes`): lo que «Agregar por insumo»
    ofrece como «Fuera de los lotes» en su paso de lotes.

    Sin leer todas las partidas de ningún presupuesto: una consulta trae las vigentes sin lote de
    los presupuestos con lotes, que casi nunca hay; solo si hay alguna, otra trae, de sus
    posiciones (`clave_de_posicion`), las vigentes que siguen en un lote."""
    fuera = list(
        _vigentes_de_la_obra(obra)
        .filter(lote__isnull=True, presupuesto__nivel_de_lotificacion__isnull=False)
        .values_list("presupuesto", "pk", "modelo")
    )
    if not fuera:
        return set()
    claves = {modelo or pk for _, pk, modelo in fuera}
    con_lote = set(
        _vigentes_de_la_obra(obra)
        .filter(Q(pk__in=claves) | Q(modelo__in=claves), lote__isnull=False)
        .annotate(clave=Coalesce("modelo", "pk"))
        .values_list("clave", flat=True)
    )
    return {presupuesto for presupuesto, pk, modelo in fuera if (modelo or pk) not in con_lote}


def _vigentes_de_la_obra(obra) -> QuerySet[PartidaDeControl]:
    """Las partidas de la obra que están en la versión vigente de su presupuesto
    (`_en_la_version`), sin leerlas."""
    return (
        PartidaDeControl.objects.filter(presupuesto__obra=obra, presupuesto__vigente__isnull=False)
        .annotate(version_vigente=F("presupuesto__vigente"))
        .filter(_en_la_version(OuterRef("version_vigente")))
    )


def clave_de_posicion(partida: PartidaDeControl) -> int:
    """La clave de la posición de una partida (`Posicion.clave`): la de su modelo de la rama
    modelo o, sin réplicas, la suya."""
    return partida.modelo_id or partida.pk


@dataclass(frozen=True)
class RamaModelo:
    """Qué lote es hoy la rama modelo y qué partida manda en cada posición: la que se edita
    (etiqueta, nombre corto, conceptos, quitar) y, si está en la rama modelo, la que se replica
    (ADR 0011). `modelo_id` solo dice de qué posición es una partida (`clave_de_posicion`), no
    si manda: la de un lote que sucedió a la rama modelo lleva la clave como modelo.

    `Presupuesto.rama_modelo` nunca queda en un lote retirado: al publicar lo sucede otro
    (`partidas.al_publicar`) o queda vacía, y será el próximo lote en que se elija. Una posición
    sin partida en la rama modelo se edita en su réplica del primer lote del árbol que la tenga
    (`en_otro_lote`), y esa no se replica.

    Se lee sobre la versión vigente; la de la revisión antes de publicar, sobre el árbol del
    archivo (`en_el_archivo`)."""

    presupuesto: Presupuesto
    lote: Lote | None
    _leidas: Iterable[PartidaDeControl] | None = field(default=None, repr=False)
    # El árbol del archivo y los renglones de los lotes que dejará retirados y siguen en él
    # (`en_el_archivo`); `_retirados`, también los de `_retirados_en_la_version` si ya se
    # preguntaron (`con_las_leidas`). Sin ellos, los de la versión vigente, leídos si hacen falta.
    _arbol: versiones.Arbol | None = field(default=None, repr=False)
    _retirados: frozenset[int] | None = field(default=None, repr=False)

    @classmethod
    def en_el_archivo(
        cls,
        presupuesto: Presupuesto,
        lote: Lote | None,
        *,
        partidas: Iterable[PartidaDeControl],
        arbol: versiones.Arbol,
        retirados: Iterable[int],
    ) -> "RamaModelo":
        """La rama modelo como quedará al publicar un archivo, para que la revisión antes de
        publicar le pregunte lo mismo que «Por revisar» después (`partidas.pendientes_al_publicar`):
        `lote`, el de la rama tras la sucesión; `partidas`, las que quedarán vigentes, en el orden
        de `arbol` (el del archivo) y con el lote y el lugar que tendrán en él, y `retirados`, los
        renglones de los lotes que el archivo retira y sigue trayendo."""
        return cls(presupuesto, lote, partidas, arbol, frozenset(retirados))

    @cached_property
    def vigentes(self) -> list[PartidaDeControl]:
        """Las partidas vigentes, en el orden del árbol. Se leen la primera vez que se preguntan."""
        return partidas(self.presupuesto) if self._leidas is None else list(self._leidas)

    @property
    def con_lotes_retirados(self) -> bool:
        """Si algún lote retirado sigue en la versión vigente, dentro de otro lote o fuera de los
        lotes: entonces qué manda en una posición puede depender de cualquiera de sus partidas en
        cualquier lote (`_la_que_manda`), y `pendientes` lee todas."""
        return bool(self._retirados_en_la_version)

    def con_las_leidas(self, leidas: Iterable[PartidaDeControl]) -> "RamaModelo":
        """La misma rama modelo (su lote y sus lotes retirados, que se preguntan aquí si aún no),
        decidida solo con esas partidas: todas las vigentes o las de `_las_que_deciden`, y responde
        bien solo de las que ellas deciden. No sale de este módulo."""
        return RamaModelo(
            self.presupuesto,
            self.lote,
            leidas,
            _arbol=self._arbol,
            _retirados=frozenset(self._retirados_en_la_version),
        )

    @cached_property
    def de_cada_posicion(self) -> dict[int, list[PartidaDeControl]]:
        """{`Posicion.clave`: sus partidas vigentes}, en el orden del árbol."""
        suyas: dict[int, list[PartidaDeControl]] = {}
        for partida in self.vigentes:
            suyas.setdefault(clave_de_posicion(partida), []).append(partida)
        return suyas

    @cached_property
    def mandan(self) -> dict[int, PartidaDeControl]:
        """{`Posicion.clave`: la partida que manda en esa posición}. Falta solo la posición sin
        partidas vigentes."""
        return {
            clave: self._la_que_manda(clave, de_la_posicion)
            for clave, de_la_posicion in self.de_cada_posicion.items()
        }

    def _la_que_manda(self, clave: int, de_la_posicion: list[PartidaDeControl]) -> PartidaDeControl:
        """La de la rama modelo o, sin ella, su clave si sigue vigente: la elegida a mano en otro
        lote, la que una versión sacó sola de la rama modelo, la del lote que vuelve (límite de la
        enmienda del 2026-11-04 al ADR 0011) y, sin lotes, cada partida. Con la clave retirada, la
        del primer lote del árbol que la tenga. Las que llegaron con su lote no cuentan si la
        posición tiene otras: quedan pendientes. Tampoco la clave que comparte el lote de la rama
        modelo con otra de su posición: queda pendiente (`partidas.pendientes`) sin saber cuál se
        movió, si entró la clave o una versión le metió la otra; manda la otra, y control de obra
        resuelve."""
        if len(de_la_posicion) == 1:
            return de_la_posicion[0]
        suyas = [p for p in de_la_posicion if p.pk not in self._llegaron_con_su_lote]
        suyas = suyas or de_la_posicion
        la_clave = next((p for p in suyas if p.pk == clave), None)
        en_la_rama = [p for p in suyas if self._en_la_rama(p) and p != la_clave]
        if en_la_rama:
            return en_la_rama[0]
        return la_clave or next((p for p in suyas if p.lote_id is not None), suyas[0])

    @cached_property
    def _llegaron_con_su_lote(self) -> set[int]:
        """Los pk de las vigentes que una versión metió con su lote en otro lote o dejó con él
        fuera de los lotes: las que son o cuelgan de un lote retirado que sigue en la versión.
        Lee el árbol solo si hay alguno, que casi nunca."""
        retirados = self._retirados_en_la_version
        if not retirados:
            return set()
        arbol = self._arbol
        if arbol is None:
            arbol = versiones.arbol_de(versiones.vigente_de(self.presupuesto))
        return {
            p.pk
            for p in self.vigentes
            if p.renglon_o_agrupador_id in retirados
            or arbol.contenedora(p.renglon_o_agrupador_id, retirados)
        }

    @cached_property
    def _retirados_en_la_version(self) -> set[int]:
        """Los renglones de los lotes retirados que siguen en la versión vigente, dentro de otro
        lote o fuera de los lotes (`con_lotes_retirados`).

        En dos pasos, con la lista de los retirados y no con su subconsulta: con estadísticas que
        dicen 0 filas (las de una tabla que autovacuum pasó a media prueba), Postgres cruzaba las
        dos con ciclos anidados sin índice, de segundos a minutos por llamada (#495). En el
        archivo (`en_el_archivo`) o ya preguntados (`con_las_leidas`), los que recibió, sin
        consultas."""
        if self._retirados is not None:
            return set(self._retirados)
        de_los_retirados = list(
            lotes_retirados(self.presupuesto).order_by().values_list("renglon", flat=True)
        )
        if not de_los_retirados:
            return set()
        return set(
            RenglonDeVersion.objects.filter(
                version=versiones.vigente_de(self.presupuesto), renglon__in=de_los_retirados
            ).values_list("renglon", flat=True)
        )

    @cached_property
    def _repetidas_en_su_lote(self) -> set[int]:
        """Los pk de las vigentes que comparten lote con otra de su posición sin que ningún dato
        diga cuál llegó: una versión sacó una sola del sucesor y las dos llevan la misma clave. No
        la clave vigente, porque una réplica nunca nace en el lote de su clave: si comparten lote,
        se movió la clave. Ni la que llegó con su lote, que se reconoce."""
        por_lote: dict[tuple[int, int], list[int]] = {}
        for partida in self.vigentes:
            clave = clave_de_posicion(partida)
            if (
                partida.lote_id is not None
                and partida.pk != clave
                and partida.pk not in self._llegaron_con_su_lote
            ):
                por_lote.setdefault((clave, partida.lote_id), []).append(partida.pk)
        return {pk for pks in por_lote.values() if len(pks) > 1 for pk in pks}

    def _en_la_rama(self, partida: PartidaDeControl) -> bool:
        return self.lote is not None and partida.lote_id == self.lote.pk

    def manda(self, partida: PartidaDeControl) -> bool:
        """Si esa partida es la que se edita en su posición."""
        return self.mandan.get(clave_de_posicion(partida)) == partida

    def de_mas(self, partida: PartidaDeControl) -> bool:
        """Si una versión la dejó de más en su posición, así que queda pendiente y quitarla quita
        solo esa: llegó con su lote y no manda, o comparte lote con otra de su posición y ningún
        dato dice cuál llegó (las dos, como las de una partida dentro de otra)."""
        return partida.pk in self._repetidas_en_su_lote or (
            partida.pk in self._llegaron_con_su_lote and not self.manda(partida)
        )

    def comparte_lote(self, partida: PartidaDeControl) -> bool:
        """Si en el lote de esa partida vigente hay otra vigente de su posición. Sin lote, no."""
        return partida.lote_id is not None and any(
            p != partida and p.lote_id == partida.lote_id
            for p in self.de_cada_posicion.get(clave_de_posicion(partida), [])
        )

    def clave_como_replica(self, partida: PartidaDeControl) -> bool:
        """Si esa partida, la clave vigente de su posición, es una réplica más: no manda, tiene lote
        y no lo comparte con otra de su posición. Es la del lote que una versión retiró y otra trajo
        de vuelta con los mismos ID, porque la rama modelo se quedó en el sucesor (ADR 0011). No la
        que llegó con su lote (`de_mas`), y la que comparte lote con otra se movió de verdad."""
        return (
            partida in self.de_cada_posicion.get(partida.pk, [])
            and partida.lote_id is not None
            and not self.manda(partida)
            and not self.de_mas(partida)
            and not self.comparte_lote(partida)
        )

    def es_replica(self, partida: PartidaDeControl) -> bool:
        """Si esa partida (vigente o retirada) se cambia en otra de su posición. La de una
        posición sin partidas vigentes, también, si no es su clave."""
        manda = self.mandan.get(clave_de_posicion(partida))
        return partida.modelo_id is not None if manda is None else manda != partida

    def se_edita_en_otro_lote(self, partida: PartidaDeControl) -> PartidaDeControl | None:
        """La que manda en la posición de esa partida, si está en un lote que no es la rama modelo,
        que entonces no tiene dónde editarla; None si se edita en la rama modelo o no tiene lote."""
        manda = self.mandan.get(clave_de_posicion(partida))
        if manda is None or manda.lote_id is None or self._en_la_rama(manda):
            return None
        return manda

    @property
    def de_la_rama(self) -> list[PartidaDeControl]:
        """Las que mandan en la rama modelo, en el orden del árbol: las que se replican en los
        lotes nuevos."""
        return [p for p in self.vigentes if self._en_la_rama(p) and self.manda(p)]

    @property
    def en_otro_lote(self) -> list[PartidaDeControl]:
        """Las que mandan en una posición sin partida en la rama modelo, en el orden del árbol: se
        editan en su lote y no se replican. No la clave de su posición, que es la elegida a mano
        en otro lote o la que una versión sacó sola de la rama modelo."""
        return [
            p
            for p in self.vigentes
            if p.lote_id is not None
            and not self._en_la_rama(p)
            and self.manda(p)
            and p.pk != clave_de_posicion(p)
        ]


def rama_modelo(presupuesto: Presupuesto, vigentes=None) -> RamaModelo:
    """La rama modelo como está en la base: la instancia pudo leerse antes de elegir. Una
    consulta; lo que manda en cada posición lee las partidas vigentes la primera vez que se
    pregunta. `vigentes`: esas partidas en el orden del árbol, si quien pregunta ya las tiene.

    Es para `presupuesto`: las demás apps preguntan por `Posicion` y `pendientes` (lo vigila
    `tests/test_el_presupuesto_visto_desde_fuera.py`). Vive aquí porque `etiquetas` y `posiciones`
    la necesitan y `partidas`, que también, importa este módulo."""
    lote = (
        Lote.objects.filter(
            pk__in=Presupuesto.objects.filter(pk=pk_de(presupuesto)).values("rama_modelo")
        )
        .select_related("renglon")
        .first()
    )
    return RamaModelo(presupuesto, lote, vigentes)


def posiciones_por_etiqueta(obra) -> list[Grupo]:
    """Lo que pinta el selector de partida de una captura (la requisición, la salida del almacén):
    los presupuestos vigentes de la obra agrupados por tipo (`ListaDePresupuestos.agrupando`:
    la vivienda primero y por nombre dentro de cada tipo; más de un grupo solo con los dos) y,
    en las `filas` de cada tipo, `(presupuesto, posiciones, grupos)`: sus posiciones y ellas
    agrupadas por etiqueta de ubicación (`agrupar.por_etiqueta`, con el rótulo de lo sin
    etiqueta según tenga lotes)."""

    def seccion(presupuesto):
        suyas = posiciones(presupuesto)
        return presupuesto, suyas, por_etiqueta(suyas, presupuesto)

    return lista_de_presupuestos(obra).agrupando(seccion)


def posicion(partida: PartidaDeControl) -> Posicion | None:
    """La posición de la partida, con las de los demás lotes; None si la partida se retiró. Lee
    solo las partidas de su posición, no las de todo el presupuesto como `posiciones`. Su clave, de
    la base: quitar una partida puede pasarla a otra (`partidas._borrar`), y la instancia pudo
    leerse antes."""
    presupuesto = Presupuesto.objects.get(pk=partida.presupuesto_id)
    clave = clave_de_posicion(PartidaDeControl.objects.only("modelo").get(pk=partida.pk))
    de_su_posicion = PartidaDeControl.objects.filter(Q(pk=clave) | Q(modelo=clave))
    vigentes = partidas(presupuesto, solo=de_su_posicion.values_list("pk", flat=True))
    # Aunque ella se haya retirado, las demás de su posición siguen saliendo.
    if not any(q.pk == partida.pk for q in vigentes):
        return None
    return Posicion(presupuesto, vigentes, rama_modelo(presupuesto, vigentes).mandan[clave])


def rutas_en_el_lote(presupuesto: Presupuesto) -> dict[PartidaDeControl, list[Nodo]]:
    """Cada partida vigente del presupuesto, en el orden de `partidas`, con su ruta dentro de su
    lote: los agrupadores debajo del lote hasta la partida, incluida (la de un concepto termina
    en el concepto, después de su agrupador; la de varios conceptos, en su agrupador). Sin
    lotes, desde debajo del catálogo (nivel 1). La partida que es el agrupador de su lote es
    toda su ruta.

    La regla es `Arbol.ruta_en_el_lote`, la misma con que se replican las partidas. El lote es
    el de hoy de la partida (`partida.lote`, que la publicación recalcula con `Arbol.lote_de`:
    la partida siempre cuelga de él)."""
    arbol = versiones.arbol_de(versiones.vigente_de(presupuesto))
    return {
        partida: arbol.ruta_en_el_lote(
            partida.renglon_o_agrupador_id,
            partida.lote.renglon_id if partida.lote_id else None,
        )
        for partida in partidas(presupuesto)
    }


class Cargo(Enum):
    """Si una partida de control admite cargos nuevos (requisiciones, salidas, entregas directas)
    y, si no, por qué. Los mensajes para el usuario son de cada llamador."""

    ADMITE = "admite cargos"
    DE_OTRA_OBRA = "de otra obra"
    LOTE_RETIRADO = "lote retirado"  # gana a la partida retirada: es lo que hay que cambiar
    PARTIDA_RETIRADA = "partida de control retirada"


def admite_cargos(obra, cargos) -> dict:
    """Si cada cargo admite cargarse en la obra: que la partida (de cualquier presupuesto) sea
    de la obra, que el lote del cargo sea vigente (`lotes`) y que la partida lo esté.

    Cada cargo es una partida (un cargo nuevo, y el renglón de requisición que se envía, que aún
    no está cargado: va al lote de hoy de la partida) o un par `(partida, lote o su pk)` de un
    cargo que ya guardó su lote (el renglón de requisición enviado que llega directo al frente):
    si una versión movió la partida a otro lote y quitó el viejo, la partida sigue vigente y su
    cargo no. Responde `{cargo: Cargo}` con los mismos cargos que recibe, y cada uno como si se
    preguntara solo. Una consulta, y otra si algún par trae un lote que no es el de hoy de ninguna
    partida de la pregunta.

    Por como se publica, una partida vigente tiene su lote de hoy vigente: ese lote retirado
    llega junto con la partida retirada y gana el lote."""
    cargos = list(cargos)
    pares = [c if isinstance(c, tuple) else (c, _DE_HOY) for c in cargos]
    filas = (
        PartidaDeControl.objects.filter(pk__in={p.pk for p, _ in pares})
        .annotate(vigente=F("presupuesto__vigente"))
        .annotate(
            de_la_obra=F("presupuesto__obra"),
            partida_vigente=_en_la_version(OuterRef("vigente")),
            lote_vigente=Exists(
                _filas_de_lote().filter(
                    version=OuterRef("vigente"), renglon=OuterRef("lote__renglon")
                )
            ),
        )
        .values_list("pk", "de_la_obra", "lote", "partida_vigente", "lote_vigente")
    )
    por_pk = {pk: _Partida(*resto) for pk, *resto in filas}
    # Un lote guardado que es el de hoy de cualquier partida de la pregunta, vigente o retirada,
    # ya se sabe si es vigente (`lote_vigente` es el del lote, no el de la partida); solo los
    # demás se consultan.
    vigencia_de_los_de_hoy = {
        p.lote_de_hoy: p.lote_vigente for p in por_pk.values() if p.lote_de_hoy
    }
    guardados = {pk_de(lote) for _, lote in pares if lote is not _DE_HOY}
    otros = guardados - vigencia_de_los_de_hoy.keys() - {None}
    lotes_vigentes = {lote for lote, vigente in vigencia_de_los_de_hoy.items() if vigente}
    if otros:
        lotes_vigentes |= _lotes_vigentes(otros)
    obra_id = pk_de(obra)

    def cargo(partida, lote) -> Cargo:
        hoy = por_pk[partida.pk]
        lote = hoy.lote_de_hoy if lote is _DE_HOY else pk_de(lote)
        if hoy.obra_id != obra_id:
            return Cargo.DE_OTRA_OBRA
        if lote is not None and lote not in lotes_vigentes:
            return Cargo.LOTE_RETIRADO
        if not hoy.vigente:
            return Cargo.PARTIDA_RETIRADA
        return Cargo.ADMITE

    return {c: cargo(*par) for c, par in zip(cargos, pares, strict=True)}


_DE_HOY = object()  # el cargo va al lote de hoy de la partida


class Causa(Enum):
    """Por qué una versión dejó pendiente una partida vigente (`EstadoDeLasPartidas.causas`): una
    por partida; si tiene dos, gana la primera, en este orden. Las de una partida dentro de otra van
    aparte (`EstadoDeLasPartidas.anidadas`): una partida puede estar ahí y en una de estas."""

    # La de la rama modelo (la clave de una posición con réplicas) cuyo lote ya no es el de la rama
    # modelo: una versión la movió a otro lote, sola o con su lote.
    SALIO_DE_LA_RAMA_MODELO = "salió de la rama modelo"
    # La misma, sin lote y mandando en su posición (`RamaModelo.manda`): una versión la dejó fuera
    # de los lotes, sola o con su lote. No se quita desde «Por revisar»: se llevaría su posición.
    SALIO_DE_LA_RAMA_MODELO_SIN_LOTE = "salió de la rama modelo y quedó fuera de los lotes"
    # Las demás que una versión dejó fuera de los lotes (`PartidaDeControl.fuera_de_los_lotes`):
    # réplicas, de una posición sin réplicas, la que llegó con su lote y quedó sin lote, o la clave
    # sin lote que ya no manda (otra de su posición entró a la rama modelo). Se quitan solas.
    FUERA_DE_LOS_LOTES = "quedó fuera de los lotes"
    # La que no manda en su posición y tiene en su lote otra vigente de ella
    # (`RamaModelo.comparte_lote`): la clave que ya no manda en el lote de la rama modelo, las que
    # quedaron de más sin que ningún dato diga cuál llegó y la que llegó con su lote a uno que ya
    # tenía la suya.
    COMPARTE_LOTE = "comparte lote con otra de su posición"
    # La que llegó con su lote a otro lote, sin otra de su posición en él, y no manda en ella: su
    # posición tiene partidas en otros lotes. También la clave que llegó con su lote al que ahora es
    # el de la rama modelo: no manda porque llegó (`RamaModelo._la_que_manda`).
    LLEGO_CON_SU_LOTE = "llegó con su lote a otro"


@dataclass(frozen=True)
class EstadoDeLasPartidas:
    """Qué partidas vigentes de un presupuesto dejó una versión nueva pendientes para control de
    obra (`estado_de_las_partidas`), y por qué, ya decidido: preguntarle otra vez no va a la base.
    Va en el orden del árbol; las listas de la pantalla de pendientes (`partidas.pendientes`)
    salen de aquí."""

    # {partida: por qué quedó pendiente}, una causa por partida (`Causa`).
    causas: dict[PartidaDeControl, Causa]
    # (la de adentro, la más cercana que la contiene): las que una versión dejó dentro de otra.
    anidadas: list[tuple[PartidaDeControl, PartidaDeControl]]

    def con_causa(self, *causas: Causa) -> list[PartidaDeControl]:
        """Las que quedaron pendientes por alguna de esas causas, en el orden del árbol."""
        return [p for p, suya in self.causas.items() if suya in causas]

    @cached_property
    def _pks(self) -> frozenset[int]:
        return frozenset(p.pk for p in (*self.causas, *(p for par in self.anidadas for p in par)))

    def pendientes(self, cuales) -> set[int]:
        """De esas partidas (o sus pk), las que quedaron pendientes; sin consultas."""
        return {pk_de(p) for p in cuales} & self._pks


def estado_de_las_partidas(
    presupuesto: Presupuesto, la_rama: RamaModelo | None = None
) -> EstadoDeLasPartidas:
    """Qué partidas vigentes del presupuesto dejó una versión nueva pendientes para control de obra
    (`pendientes`), sin armar el árbol: con las partidas vigentes, leídas una vez con su lote y su
    lugar en el árbol, y lo que dice `RamaModelo` (la de `la_rama`, si quien pregunta ya la tiene,
    leída con todas las vigentes). Es la respuesta completa, con por qué quedó pendiente cada una
    (`Causa`) y las de una dentro de otra: la de quien pregunta por todas (la pantalla
    «Por revisar»); quien pregunta por unas partidas le pregunta a `pendientes`.

    Una partida de la rama modelo que una versión movió a otro lote se reconoce porque es la clave
    de su posición, su posición tiene réplicas y su lote ya no es la rama modelo (sin réplicas, es
    como una elegida en ese lote), salvo la que quedó como una réplica más: la del lote que vuelve
    (`RamaModelo.clave_como_replica`). El lote es el guardado en la partida, que la publicación
    recalcula con el árbol (`partidas._recalcular_lotes`). También la clave que entró al lote de la
    rama modelo, que ya tenía otra de su posición: no manda. Lleve o no la clave, también queda
    pendiente la que una versión dejó de más en su posición (`RamaModelo.de_mas`). Y la que una
    versión dejó fuera de los lotes, sea de la rama modelo o réplica (enmienda del 2026-11-11 al
    ADR 0011): la de la rama modelo que manda en su posición, entre las que salieron de ella; las
    demás, aparte. Y las dos de una partida dentro de otra (`Arbol.anidadas_por_su_lugar`).

    La causa sale de lo mismo que ya se leyó para decidirlo (`_causa`): la de la rama modelo que
    no está en su lote salió de ella, salvo la que quedó sin lote y no manda; la que no manda y
    quedó sin lote, fuera de los lotes; la que no manda y tiene en su lote otra de su posición
    comparte lote con ella, y la que no, llegó con su lote a otro.

    La revisión antes de publicar le pregunta lo mismo con una `la_rama` armada sobre el árbol
    del archivo (`RamaModelo.en_el_archivo`): cada partida con el lote y el lugar que tendrá en
    él, y la rama modelo tras la sucesión (`partidas.pendientes_al_publicar`)."""
    return _estado_con(presupuesto, la_rama or rama_modelo(presupuesto))


def _estado_con(presupuesto: Presupuesto, la_rama: RamaModelo) -> EstadoDeLasPartidas:
    """`estado_de_las_partidas` con esa rama modelo, que puede venir decidida solo con unas
    partidas (`RamaModelo.con_las_leidas`): entonces responde bien solo de las que ellas
    deciden."""
    vigentes = la_rama.vigentes
    con_replicas = _claves_con_replicas(presupuesto)
    lote_de_la_rama = la_rama.lote and la_rama.lote.pk
    claves = [
        p
        for p in vigentes
        if p.pk == clave_de_posicion(p)
        and p.pk in con_replicas
        and not la_rama.clave_como_replica(p)
    ]
    # La que entró al lote de la rama modelo, que ya tenía otra de su posición, no sale de él:
    # se reconoce porque no manda (`RamaModelo._la_que_manda`).
    salieron = {p for p in claves if _fuera_de(p, lote_de_la_rama) or not la_rama.manda(p)}
    causas = {
        p: causa
        for p in vigentes
        if (causa := _causa(la_rama, p, salieron, lote_de_la_rama)) is not None
    }
    return EstadoDeLasPartidas(causas, _anidadas_entre(vigentes))


def anidadas(presupuesto: Presupuesto) -> list[tuple[PartidaDeControl, PartidaDeControl]]:
    """(la de adentro, la más cercana que la contiene): las partidas vigentes que una versión dejó
    dentro de otra, como las cuenta `estado_de_las_partidas`, sin la rama modelo: lee las
    vigentes una vez. La revisión antes de publicar no vuelve a anunciar estas parejas."""
    return _anidadas_entre(partidas(presupuesto))


def _anidadas_entre(
    vigentes: list[PartidaDeControl],
) -> list[tuple[PartidaDeControl, PartidaDeControl]]:
    """De esas partidas vigentes, leídas con su lugar en el árbol (`partidas`), las que están
    dentro de otra (`Arbol.anidadas_por_su_lugar`), con la más cercana que las contiene."""
    dentro = versiones.Arbol.anidadas_por_su_lugar(
        {p: _tramo(p) for p in vigentes},
        {p for p in vigentes if p.es_de_varios_conceptos},
    )
    return list(dentro.items())


def _causa(
    la_rama: RamaModelo,
    partida: PartidaDeControl,
    salieron: set[PartidaDeControl],
    lote_de_la_rama: int | None,
) -> Causa | None:
    """Por qué quedó pendiente esa partida vigente, la primera de sus causas (`Causa`); None si
    no quedó, o si solo quedó dentro de otra. `salieron`: las claves de una posición con réplicas
    que no son una réplica más y que no están en el lote de la rama modelo (`lote_de_la_rama`)
    o no mandan en él. Sin consultas: lo que pregunta ya lo leyó la regla."""
    if partida in salieron and _fuera_de(partida, lote_de_la_rama):
        if partida.lote_id is not None:
            return Causa.SALIO_DE_LA_RAMA_MODELO
        if la_rama.manda(partida):
            return Causa.SALIO_DE_LA_RAMA_MODELO_SIN_LOTE
        # Sin lote y sin mandar en su posición (otra de ella entró a la rama modelo, o llegó con
        # su lote): quitarla quita solo esa, como a las demás fuera de los lotes.
        return Causa.FUERA_DE_LOS_LOTES
    if partida in salieron or la_rama.de_mas(partida):
        # No manda en su posición: queda donde la dejó la versión.
        if partida.lote_id is None:
            return Causa.FUERA_DE_LOS_LOTES
        return Causa.COMPARTE_LOTE if la_rama.comparte_lote(partida) else Causa.LLEGO_CON_SU_LOTE
    if partida.fuera_de_los_lotes:
        return Causa.FUERA_DE_LOS_LOTES
    return None


def _fuera_de(partida: PartidaDeControl, lote_de_la_rama: int | None) -> bool:
    """Si la partida no está en el lote de la rama modelo: está en otro, o fuera de los lotes
    (`PartidaDeControl.fuera_de_los_lotes`) aunque la rama modelo se haya quedado sin lote (una
    versión retiró el suyo y ningún lote la sucedió). En un presupuesto sin lotes, ninguna."""
    return partida.lote_id != lote_de_la_rama or partida.fuera_de_los_lotes


def _claves_con_replicas(presupuesto: Presupuesto) -> set[int]:
    """Los pk de las claves de las posiciones con réplicas: su clave es el modelo de alguna
    partida, vigente o retirada. Trae cada clave una vez, no una fila por réplica."""
    return set(
        PartidaDeControl.objects.filter(presupuesto=presupuesto, modelo__isnull=False)
        .order_by()
        .values_list("modelo", flat=True)
        .distinct()
    )


def pendientes(cuales) -> set[int]:
    """De esas partidas (o sus pk, de cualquier presupuesto), las vigentes que una versión nueva
    dejó pendientes para control de obra (`estado_de_las_partidas`): la de la rama modelo que salió
    de su lote con réplicas, sola o con su lote, la que quedó de más en su posición
    (`RamaModelo.de_mas`), la que quedó fuera de los lotes, de la rama modelo o réplica, y las dos
    de una partida dentro de otra (con avance, ya no se podría quitar ninguna). Admiten cargos,
    pero su avance no se captura hasta que control de obra las revise. Una posición sin partida
    en la rama modelo no cuenta: «Por revisar» la señala, y su avance se sigue capturando.

    De cada presupuesto lee, sin armar su árbol, solo lo que esas partidas necesitan
    (`_las_que_deciden`), y la regla es la misma (`estado_de_las_partidas`). Lee todas sus
    vigentes si se le pregunta por todas o si un lote retirado sigue en la versión vigente
    (`RamaModelo.con_lotes_retirados`). Quien pregunta, pregunta directo, cada vez que lo
    necesita: la respuesta no se pasa de una función a otra (spec #599)."""
    pks = {pk_de(p) for p in cuales}
    resultado = set()
    preguntados = Presupuesto.objects.filter(partidas__in=pks).annotate(
        preguntadas=Count("partidas")
    )
    for presupuesto in preguntados:
        resultado |= _estado_de(presupuesto, pks, presupuesto.preguntadas).pendientes(pks)
    return resultado


def _estado_de(presupuesto: Presupuesto, pks: set[int], preguntadas: int) -> EstadoDeLasPartidas:
    """El estado de las partidas del presupuesto que responde bien de esas (pk; `preguntadas`,
    cuántas son de él): el de todas si se pregunta por todas o si un lote retirado sigue en la
    versión vigente; si no, el de las que deciden de ellas (`_las_que_deciden`). Lea todas o unas,
    cada cosa se pregunta a la base una vez: la versión vigente, la rama modelo y sus lotes
    retirados. Solo si hay alguno, `RamaModelo` vuelve a preguntar la versión para ver si siguen
    en ella."""
    la_rama = rama_modelo(presupuesto)
    version = versiones.vigente_de(presupuesto)
    todas = version is None or preguntadas >= _las_suyas_en(version, presupuesto).count()
    if todas or la_rama.con_lotes_retirados:
        con_todas = la_rama.con_las_leidas(_partidas_en(version, presupuesto))
        return estado_de_las_partidas(presupuesto, con_todas)
    leidas = _las_que_deciden(version, presupuesto, la_rama.lote, pks)
    return _estado_con(presupuesto, la_rama.con_las_leidas(leidas))


def _las_que_deciden(
    version: Version, presupuesto: Presupuesto, rama: Lote | None, pks
) -> list[PartidaDeControl]:
    """Las partidas del presupuesto vigentes en `version` (la vigente) con las que
    `estado_de_las_partidas` decide de esas (pk) lo mismo que con todas, en el orden del árbol y
    con su lugar en él: ellas, las de sus posiciones en sus lotes y en el de la rama modelo
    (`rama`), que dicen si una salió de la rama modelo o quedó de más (`RamaModelo`), y las que
    las contienen o caben en ellas, que dicen si quedaron una dentro de otra
    (`versiones.renglones_alrededor`). No las demás de sus lotes: lo que se lee crece con lo que
    cuelga de ellas, no con el tramo entre la primera y la última.

    Sin lotes retirados en la versión vigente: con alguno, qué manda en una posición puede
    depender de cualquiera de sus partidas (`RamaModelo.con_lotes_retirados`)."""
    suyas = list(_con_su_lugar(_las_suyas_en(version, presupuesto).filter(pk__in=pks), version))
    if not suyas:
        return []
    claves = {clave_de_posicion(p) for p in suyas}
    lotes = {p.lote_id for p in suyas} | {pk_de(rama) if rama else None}
    de_sus_posiciones = _las_suyas_en(version, presupuesto).filter(
        Q(pk__in=claves) | Q(modelo__in=claves), lote__in=lotes - {None}
    )
    alrededor = _las_suyas_en(
        version,
        presupuesto,
        renglon__in=versiones.renglones_alrededor(version, [_tramo(p) for p in suyas]),
    )
    return list(
        _con_su_lugar(de_sus_posiciones | alrededor, version)
        .select_related("presupuesto")
        .order_by("orden")
    )


def sin_partida(presupuesto: Presupuesto, *, con_importe: bool = False) -> list["LoteSinPartida"]:
    """Los conceptos de la versión vigente que no cuelgan de ninguna partida de control (los
    renglones pendientes de asignar: no se requisitan y su importe no se gana) por lote y
    agrupador, como en «Por revisar» de las partidas (`partidas.sin_partida_por_lote`). Con
    `con_importe`, cada uno con su importe sin lo que va en `(%)mo` (`.importe`, también del
    lote y del agrupador; lee la explosión de esos conceptos). Arma el árbol: una vez por
    pantalla."""
    from presupuesto import partidas as eleccion  # `partidas` lee el presupuesto por aquí

    return eleccion.sin_partida_por_lote(presupuesto, sin_porcentaje=con_importe)


class _Partida(NamedTuple):
    """Lo que `admite_cargos` lee de una partida."""

    obra_id: int
    lote_de_hoy: int | None  # su pk
    vigente: bool  # la partida está en la versión vigente
    lote_vigente: bool  # su lote de hoy lo está (False si no tiene)


def pk_de(fila_o_pk):
    """El pk de una fila (obra, lote, partida…) o el pk mismo."""
    return getattr(fila_o_pk, "pk", fila_o_pk)


def par_de_pk(cargo) -> tuple[int, int | None]:
    """Un cargo como par de pk `(partida, lote)`: el par `(partida, lote)` (filas o pk; lote None
    sin lotes) o la partida, con su lote de hoy."""
    if isinstance(cargo, tuple):
        return pk_de(cargo[0]), pk_de(cargo[1])
    return cargo.pk, cargo.lote_id


def _lotes_vigentes(pks) -> set[int]:
    """De esos lotes (pk), los vigentes en la versión vigente de su presupuesto (`lotes`)."""
    return set(
        Lote.objects.filter(pk__in=pks)
        .annotate(vigente=F("renglon__presupuesto__vigente"))
        .filter(
            Exists(
                _filas_de_lote().filter(version=OuterRef("vigente"), renglon=OuterRef("renglon"))
            )
        )
        .values_list("pk", flat=True)
    )


def explosion_por_partida(partidas) -> dict[PartidaDeControl, list[InsumoExplotado]]:
    """La explosión de insumos de cada partida (partidas o sus pk, de cualquier presupuesto),
    en el orden en que llegan; las que no estén en su versión vigente no salen. Lo que lee
    compras para el saldo por requisitar y almacén para «fuera de explosión».

    Cada concepto cuenta en una sola partida: si una versión dejó una partida dentro de otra
    (`Arbol.anidadas`), lo que cuelga de la de adentro no cuenta en la que la contiene. Solo
    se buscan las anidadas dentro de las pedidas: con una sola partida (la salida) se lee lo
    que cuelga de ella y no las 1,504 partidas de viv de Arboleda.
    """
    pks = list(dict.fromkeys(pk_de(p) for p in partidas))
    vigentes = {p.pk: p for p in _en_su_vigente(pks)}
    por_version: dict[int, list[PartidaDeControl]] = {}
    for partida in vigentes.values():
        por_version.setdefault(partida.version_vigente, []).append(partida)
    # Por pk de la partida, la explosión de cada renglón que ocupa.
    explosiones: dict[int, list[list[InsumoExplotado]]] = {}
    for version in Version.objects.filter(pk__in=por_version):
        elegidas = por_version[version.pk]
        # Entre la primera elegida y el fin de la última está todo lo que cuelga de ellas.
        tramo = (min(p.orden for p in elegidas), max(p.fin for p in elegidas))
        anidadas = versiones.arbol_de(version, tramos=[tramo]).anidadas(
            renglones_ocupados(_partidas_entre(version, tramo))
        )
        ocupados = renglones_ocupados(elegidas)
        for renglon, explosion in versiones.explosiones_en(
            version, ocupados, sin=list(anidadas)
        ).items():
            explosiones.setdefault(ocupados[renglon].pk, []).append(explosion)
    return {
        vigentes[pk]: versiones.sumar_explosiones(explosiones.get(pk, []))
        for pk in pks
        if pk in vigentes
    }


@dataclass(frozen=True)
class ManoDeObra:
    """La mano de obra de Opus de una partida en su lote: Σ `importe_a_salario_base` (None si a
    alguna de sus categorías le falta el salario base) y Σ `importe`, a salario real, de los
    insumos de su explosión que son mano de obra (`InsumoExplotado.es_mano_de_obra`: los de tipo
    2 de Opus, sin los que van en `(%)mo`)."""

    a_salario_base: Decimal | None
    a_salario_real: Decimal


def mano_de_obra(partidas) -> dict[int, ManoDeObra]:
    """La `ManoDeObra` de cada partida (partidas o sus pk, de cualquier presupuesto) que está en
    su versión vigente, por su pk, de su explosión (`explosion_por_partida`). La única regla: la
    leen el valor ganado de mano de obra (`nomina.valor_ganado`) y el importe de Opus del
    alcance de un destajo (`subcontratos.contratos`)."""
    de_cada_una = {}
    for partida, explosion in explosion_por_partida(partidas).items():
        suya = [i for i in explosion if i.es_mano_de_obra]
        bases = [i.importe_a_salario_base for i in suya]
        de_cada_una[partida.pk] = ManoDeObra(
            None if None in bases else sum(bases, Decimal(0)),
            sum((i.importe for i in suya), Decimal(0)),
        )
    return de_cada_una


@dataclass(frozen=True)
class Medida:
    """La medida del avance de una partida de control en un lote (ADR 0031): la cantidad total
    contra la que se mide su avance y su unidad, en la versión vigente."""

    total: Decimal
    unidad: str


def medidas(pares) -> dict[tuple[int, int | None], Medida | None]:
    """La medida del avance de cada par `(partida, lote)` (filas o pk; lote None sin lotes; o la
    partida, en su lote de hoy), por par de pk; None si no tiene. Dos consultas, una por cada forma
    de guardarse la partida (como `_sus_filas`), sin importar cuántos pares ni de cuántos
    presupuestos.

    En la versión vigente y en el lote de la captura, que es el de hoy de la partida (en otro no
    tiene). Una partida que es concepto se mide con su renglón; una de varios conceptos (ADR
    0020), con la suma de sus conceptos vigentes, en la unidad del primero, si todos van en la
    misma según la regla de unidades de Opus (`unidad_de_opus.misma`). No tienen medida el
    agrupador, la de unidades distintas, la de total cero, la de unidad vacía, el concepto en
    porcentaje (`formato_opus.es_porcentaje`) ni el concepto fuera de la vigente."""
    pares = {par_de_pk(par) for par in pares}
    if not pares:
        return {}
    pks = {partida for partida, _ in pares}
    conceptos = RenglonDeVersion.objects.filter(
        version=F("version__presupuesto__vigente"), tipo=TipoDeRenglon.CONCEPTO
    ).order_by("orden")
    propios = conceptos.filter(renglon__partida__in=pks).values_list(
        "renglon__partida", "renglon__partida__lote", "unidad", "cantidad"
    )
    de_varios = conceptos.filter(renglon__en_la_partida__partida__in=pks).values_list(
        "renglon__en_la_partida__partida",
        "renglon__en_la_partida__partida__lote",
        "unidad",
        "cantidad",
    )
    de_cada_una: dict[int, list[tuple[str, Decimal]]] = {}
    lote_de_hoy: dict[int, int | None] = {}
    for partida, lote, unidad, cantidad in [*propios, *de_varios]:
        de_cada_una.setdefault(partida, []).append((unidad, cantidad))
        lote_de_hoy[partida] = lote
    return {
        (partida, lote): (
            _medida(de_cada_una[partida])
            if partida in de_cada_una and lote_de_hoy[partida] == lote
            else None
        )
        for partida, lote in pares
    }


def _medida(conceptos: list[tuple[str, Decimal]]) -> Medida | None:
    """La medida de los conceptos vigentes de una partida, (unidad, cantidad) en el orden del
    árbol: su suma en la unidad del primero, si todos van en ella y no es vacía ni porcentaje, y
    si la suma es mayor que cero."""
    unidad = conceptos[0][0]
    if not unidad_de_opus.normalizada(unidad) or formato_opus.es_porcentaje(unidad):
        return None
    if not all(unidad_de_opus.misma(otra, unidad) for otra, _ in conceptos):
        return None
    total = sum((cantidad for _, cantidad in conceptos), Decimal(0))
    return Medida(total, unidad) if total > 0 else None


def explosion_de_las_leidas(
    version: Version, arbol: versiones.Arbol, ocupados: Mapping[int, PartidaDeControl]
) -> dict[PartidaDeControl, list[InsumoExplotado]]:
    """`explosion_por_partida` de unas partidas ya leídas en `version`, la vigente, con su árbol
    (`arbol`): `ocupados`, los renglones que ocupan, cada uno con su partida, como los da
    `renglones_ocupados` (o `partidas_alrededor`). En el orden de sus renglones.

    Lo de una anidada no cuenta en la que la contiene: las anidadas salen de ese árbol y de esas
    mismas partidas, así que quien pregunta trae todas las que ocupan lo que cuelga de ellas,
    como la explosión de un renglón dividida por partida de control (las que cuelgan de él). Sin
    releerlas por su pk ni leer el tramo entre la primera y la última, ni ese tramo del árbol:
    arriba de los lotes, lo que cuelga del renglón es todo el presupuesto."""
    anidadas = arbol.anidadas(ocupados)
    explosiones: dict[int, list[list[InsumoExplotado]]] = {}
    for renglon, explosion in versiones.explosiones_en(
        version, ocupados, sin=list(anidadas)
    ).items():
        explosiones.setdefault(ocupados[renglon].pk, []).append(explosion)
    return {
        partida: versiones.sumar_explosiones(explosiones.get(partida.pk, []))
        for partida in dict.fromkeys(ocupados.values())
    }


def _en_su_vigente(pks) -> QuerySet[PartidaDeControl]:
    """Las partidas que están en la versión vigente de su presupuesto, con esa versión
    (`version_vigente`), su `orden` y `fin` en ella y lo que hace falta para nombrarlas
    (`str(partida)`, `partida.presupuesto`) sin otra consulta."""
    vigentes = (
        PartidaDeControl.objects.filter(pk__in=pks)
        .annotate(version_vigente=F("presupuesto__vigente"))
        .filter(_en_la_version(OuterRef("version_vigente")))
    )
    return _con_su_lugar(vigentes, OuterRef("version_vigente")).select_related(
        *para_nombrar(partida="")
    )


def partidas_alrededor(
    presupuesto: Presupuesto, renglon: int, ancestros: Iterable[int]
) -> dict[int, PartidaDeControl]:
    """Las partidas de control vigentes que ocupan el renglón (id del `Renglon`) de la versión
    vigente, algo de lo que cuelga de él o alguno de sus `ancestros` (ids del `Renglon`, del
    árbol vigente), por los renglones que ocupan (`renglones_ocupados`) y con lo de nombrarlas.

    Es lo que el árbol necesita para decir de qué partida es el renglón y cada uno de sus hijos
    (la más cercana que los contiene puede ser un ancestro) y cuáles cuelgan de él, sin leer
    todas las partidas del presupuesto (`partidas`): el visor y la explosión de un renglón. {} si
    el renglón no está en la vigente."""
    version = versiones.vigente_de(presupuesto)
    tramo = (
        RenglonDeVersion.objects.filter(version=version, renglon=renglon)
        .values_list("orden", "fin")
        .first()
    )
    if tramo is None:
        return {}
    return renglones_ocupados(
        _partidas_entre(version, tramo, ancestros).select_related(*para_nombrar(partida=""))
    )


def _partidas_entre(
    version: Version, tramo: tuple[int, int], ancestros: Iterable[int] = ()
) -> QuerySet[PartidaDeControl]:
    """Las partidas de la versión que ocupan algún renglón de ese tramo del preorden o alguno de
    `ancestros` (ids del `Renglon`)."""
    consulta = _las_suyas_en(version, version.presupuesto_id, orden__range=tramo)
    if ancestros := list(ancestros):
        consulta |= _las_suyas_en(version, version.presupuesto_id, renglon__in=ancestros)
    return consulta


def explosion_del_presupuesto(presupuesto: Presupuesto) -> list[InsumoExplotado]:
    """La explosión de todo el presupuesto vigente (la de su raíz): lo que lee compras para la
    bolsa de la obra, el saldo de la obra y el catálogo de las compras previas."""
    version = versiones.vigente_de(presupuesto)
    if version is None:
        return []
    raiz = Renglon.objects.get(filas__version=version, filas__orden=0)
    return versiones.explosion_en(version, raiz)


def sin_salario_base(obra) -> dict[Presupuesto, SinSalarioBase]:
    """De cada presupuesto vigente de la obra (`lista_de_presupuestos`, en su orden), lo que le
    falta a su versión vigente para leer la mano de obra a salario base
    (`versiones.sin_salario_base`; sin `categorias` si no le falta nada): lo que lee la nómina
    para decidir si la obra se compara a salario base. Sin explotar nada y en las mismas
    consultas con un presupuesto que con varios."""
    vigentes = lista_de_presupuestos(obra).en_orden
    faltan = versiones.sin_salario_base(p.vigente_id for p in vigentes)
    return {presupuesto: faltan[presupuesto.vigente_id] for presupuesto in vigentes}


def les_falta_el_salario_base(
    faltan: Mapping[Presupuesto, SinSalarioBase],
) -> dict[Presupuesto, SinSalarioBase]:
    """De lo que les falta a los presupuestos (`sin_salario_base`, o lo que la explosión de la
    obra lee de cada uno), los que no traen el salario base de alguna categoría de mano de obra,
    cada uno con lo suyo, en el mismo orden. La regla, escrita una vez: con uno solo, la mano de
    obra de toda la obra se lee a salario real, para no mezclar las dos bases (el valor ganado de
    mano de obra de la nómina y el importe de Opus del alcance de un destajo); la explosión de la
    obra avisa de cada uno. Un presupuesto sin mano de obra no lo necesita."""
    return {presupuesto: falta for presupuesto, falta in faltan.items() if falta.categorias}


def partidas_retiradas(presupuesto: Presupuesto) -> QuerySet[PartidaDeControl]:
    """Conservan sus requisiciones y su avance como histórico; no admiten cargos nuevos. Por su
    renglón (`PartidasDeControl.por_su_renglon`)."""
    return (
        PartidaDeControl.objects.filter(presupuesto=presupuesto)
        .exclude(_en_la_version(versiones.vigente_de(presupuesto)))
        .select_related(*para_nombrar(partida=""))
        .por_su_renglon()
    )


def partidas_y_retiradas(
    presupuesto: Presupuesto,
) -> tuple[list[PartidaDeControl], list[PartidaDeControl]]:
    """Todas las partidas de control del presupuesto en una consulta y sin armar el árbol: las
    vigentes como las da `partidas` (en el orden del árbol, con su lugar y con lo que las nombra)
    y las partidas retiradas, con lo que las nombra y sin lugar. Para quien necesita las dos
    (`partidas.Lectura` al guardar en la rama modelo)."""
    todas = _con_su_lugar(
        PartidaDeControl.objects.filter(presupuesto=pk_de(presupuesto)),
        versiones.vigente_de(presupuesto),
    )
    vigentes, retiradas = [], []
    for partida in todas.select_related(*para_nombrar(partida="")).order_by("orden"):
        # Sin lugar en la vigente, no tiene filas en ella: es una partida retirada.
        (retiradas if partida.orden is None else vigentes).append(partida)
    return vigentes, retiradas

"""Agrupar por partida › lote las filas de otra app que están cargadas a una partida de control
y a un lote (los renglones de una requisición), para pintarlas con la banda de grupo (#338).

`por_partida_y_lote(filas, partida=, lote=) -> list[Grupo]`: un `Grupo` por partida, en el orden
del árbol, y en sus `subgrupos` uno por lote, en el orden de los lotes. La partida es su posición
(`vigente.Posicion`): las réplicas de la rama modelo en otros lotes van juntas, bajo el nombre de
la partida (ADR 0018), y un concepto se ordena por su modelo. Los presupuestos van en el orden
común (`tipo_de_presupuesto.en_orden`: la vivienda antes que la urbanización, cada tipo por nombre
en orden natural) y las partidas retiradas al final de todas, aunque las filas mezclen presupuestos,
cada una aparte y rotulada «· retirada» (`RETIRADA`); dentro de una partida, los lotes retirados
van al final, rotulados «· retirado» (`RETIRADO`). El lote se nombra con su manzana y su
etapa, si las tiene. Lo cargado sin lote en un presupuesto con lotes (a una partida que una
versión dejó fuera de ellos) es otro subgrupo, con clave y etiqueta «Fuera de los lotes»
(`ficha_del_lote.FUERA_DE_LOS_LOTES`), después de todos los lotes de su partida, también de los
retirados (ADR 0027); se decide por la fila y su presupuesto, no por el lote de hoy de la
partida, como en la requisición por insumo (#697). Sin lotes, la partida lleva un solo subgrupo
con clave None (y etiqueta vacía): la plantilla no le pone banda.

Dentro de cada lote las filas conservan el orden en que llegan: quien quiere otro (por clave del
insumo) las ordena antes. `partida(fila)` debe traer lo de `vigente.para_nombrar` (la consulta de
la fila), y `lote(fila)` es el de la fila, no el de hoy de la partida. Una consulta por cosa por
presupuesto (partidas, retiradas, lotes, lotes retirados), no una por fila.
"""

from collections.abc import Callable
from operator import attrgetter

from presupuesto import tipo_de_presupuesto, vigente
from presupuesto.agrupar import Grupo, agrupar
from presupuesto.ficha_del_lote import FUERA_DE_LOS_LOTES

# Lo que rotula una partida o un lote que ya no está en la versión vigente (el reporte de costo
# rotula igual sus lotes retirados).
RETIRADA = " · retirada"
RETIRADO = " · retirado"


def por_partida_y_lote(
    filas,
    *,
    partida: Callable = attrgetter("partida"),
    lote: Callable = attrgetter("lote"),
) -> list[Grupo]:
    filas = list(filas)
    # Los presupuestos en el orden común (`tipo_de_presupuesto.en_orden`), no en el de las filas.
    presupuestos = tipo_de_presupuesto.en_orden(
        agrupar(filas, lambda fila: partida(fila).presupuesto),
        del_presupuesto=attrgetter("clave"),
    )

    posicion: dict[int, tuple] = {}  # pk de la partida → clave de su grupo
    vigentes: list[tuple] = []  # las claves de las vigentes, presupuesto por presupuesto
    retiradas: list[tuple] = []  # y las de las retiradas, que van al final de todas
    lotes: dict[int, tuple[str, bool]] = {}  # pk del lote → (etiqueta, retirado)
    orden_de_lotes: list[int] = []
    for del_presupuesto in presupuestos:
        presupuesto, suyas = del_presupuesto.clave, del_presupuesto.filas
        cargadas = {partida(f).pk: partida(f) for f in suyas}
        # Con su modelo: la posición se ordena por la partida de la rama modelo.
        modelos = {p.modelo_id for p in cargadas.values() if p.modelo_id}
        for vigente_ in vigente.partidas(presupuesto, solo=set(cargadas) | modelos):
            clave = ("partida", vigente.clave_de_posicion(vigente_))
            if vigente_.pk in cargadas:
                posicion[vigente_.pk] = clave
            vigentes.append(clave)
        sin_vigente = [pk for pk in cargadas if pk not in posicion]
        if sin_vigente:
            for retirada in vigente.partidas_retiradas(presupuesto).filter(pk__in=sin_vigente):
                posicion[retirada.pk] = ("retirada", retirada.pk)
                retiradas.append(("retirada", retirada.pk))

        cargados = {lote(f).pk for f in suyas if lote(f) is not None}
        if cargados:
            for suyo in vigente.lotes(presupuesto, solo=cargados):
                lotes[suyo.pk] = (_nombre_del_lote(suyo), False)
                orden_de_lotes.append(suyo.pk)
            for suyo in vigente.lotes_retirados(presupuesto).filter(pk__in=cargados - set(lotes)):
                lotes[suyo.pk] = (f"{_nombre_del_lote(suyo)}{RETIRADO}", True)
                orden_de_lotes.append(suyo.pk)

    nombres = {}
    for fila in filas:
        if (suyo := lote(fila)) is not None:
            lotes.setdefault(suyo.pk, (suyo.nombre, False))
        suya = partida(fila)
        clave = posicion.setdefault(suya.pk, ("retirada", suya.pk))
        nombres.setdefault(clave, f"{suya.nombre}{RETIRADA if clave[0] == 'retirada' else ''}")

    def clave_del_lote(fila):
        if (suyo := lote(fila)) is not None:
            return suyo.pk
        con_lotes = partida(fila).presupuesto.nivel_de_lotificacion is not None
        return FUERA_DE_LOS_LOTES if con_lotes else None

    def etiqueta_del_lote(clave):
        return lotes[clave][0] if clave in lotes else clave or ""

    return [
        Grupo(
            grupo.clave,
            grupo.etiqueta,
            grupo.filas,
            subgrupos=tuple(
                agrupar(
                    grupo.filas,
                    clave_del_lote,
                    etiqueta=etiqueta_del_lote,
                    orden=[*orden_de_lotes, FUERA_DE_LOS_LOTES],
                )
            ),
        )
        for grupo in agrupar(
            filas,
            lambda fila: posicion[partida(fila).pk],
            etiqueta=nombres.__getitem__,
            orden=vigentes + retiradas,
        )
    ]


def _nombre_del_lote(lote) -> str:
    ficha = [c.nombre for c in (lote.manzana, lote.etapa) if c is not None]
    return " · ".join([lote.nombre, *ficha])

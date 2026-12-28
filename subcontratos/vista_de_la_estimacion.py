"""Los renglones de una estimación de subcontrato como los pintan el borrador y el impreso
(spec #329): agrupados por lote o, sin lote, por la etiqueta de ubicación de su partida.

    agrupada(contenido, *, con_montos, liga_al_avance=False) -> EstimacionAgrupada

`contenido` es `estimaciones.borrador(...)` o `estimaciones.de(...)`, con los renglones ya en su
orden (por lote, sin lote al final y, en cada uno, en el orden del árbol): aquí solo se agrupa.

- Los renglones con lote, un grupo por lote en ese orden; `GrupoDeLaEstimacion.lote` lleva el
  lote (con su manzana y su etapa) para la banda.
- Los sin lote (un contrato de urbanización), por la etiqueta de su partida con
  `agrupar.por_etiqueta`: lo sin etiqueta, al final con el rótulo único que decide su
  presupuesto («Sin área»: un renglón sin lote solo es de urbanización, porque la partida que una
  versión deja fuera de los lotes queda pendiente y no entra al alcance). Si son de más de un
  presupuesto, cada uno agrupa los suyos y la banda dice «presupuesto › etiqueta».
- `con_montos` (ver costos): cada grupo lleva su subtotal y la estimación su total (la suma de
  sus renglones, lo que bajó en negativo); sin él, son None y el pie no se pinta.
- `liga_al_avance` (quien mira abre el avance de la obra): el % al fin del periodo lleva a la
  partida en ese lote, donde están sus capturas, con quién, comentario y fotos.
"""

import dataclasses
from dataclasses import dataclass
from decimal import Decimal

from presupuesto.agrupar import Grupo, agrupar, por_etiqueta
from presupuesto.models import Lote
from subcontratos.estimaciones import CERO, Contenido, Renglon


@dataclass(frozen=True)
class GrupoDeLaEstimacion:
    grupo: Grupo  # filas: estimaciones.Renglon; subtotal: None sin costos
    lote: Lote | None  # el del grupo; None si agrupa por etiqueta


@dataclass(frozen=True)
class EstimacionAgrupada:
    grupos: list[GrupoDeLaEstimacion]
    total: Decimal | None  # None sin costos
    liga_al_avance: bool = False


def agrupada(
    contenido: Contenido, *, con_montos: bool, liga_al_avance: bool = False
) -> EstimacionAgrupada:
    subtotal = _suma if con_montos else None
    con_lote = [r for r in contenido.renglones if r.lote is not None]
    sin_lote = [r for r in contenido.renglones if r.lote is None]
    grupos = [
        GrupoDeLaEstimacion(grupo, grupo.clave)
        for grupo in agrupar(
            con_lote, lambda r: r.lote, etiqueta=lambda lote: lote.nombre, subtotal=subtotal
        )
    ]
    de_presupuestos = agrupar(sin_lote, lambda r: r.partida.presupuesto)
    for de_uno in de_presupuestos:
        presupuesto = de_uno.clave
        for grupo in por_etiqueta(de_uno.filas, presupuesto, etiqueta=_etiqueta):
            if len(de_presupuestos) > 1:
                grupo = dataclasses.replace(
                    grupo, etiqueta=f"{presupuesto.nombre} › {grupo.etiqueta}"
                )
            if subtotal is not None:
                grupo = dataclasses.replace(grupo, subtotal=subtotal(grupo.filas))
            grupos.append(GrupoDeLaEstimacion(grupo, None))
    total = _suma(contenido.renglones) if con_montos else None
    return EstimacionAgrupada(grupos, total, liga_al_avance)


def _etiqueta(renglon: Renglon) -> str:
    return renglon.partida.etiqueta


def _suma(renglones) -> Decimal:
    return sum((r.importe for r in renglones), CERO)

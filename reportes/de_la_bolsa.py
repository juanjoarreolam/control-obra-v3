"""El reporte de la bolsa de una obra: todo sale de lo que `compras` ya sabe y se calcula al
consultar; nada se guarda. Quién lo abre lo decide la pantalla (`reportes.acceso`).

    reporte(obra, al) -> DeLaBolsa

    reporte.bolsa -> compras.bolsa.Bolsa   # .total, .comprometido, .disponible: la de hoy, con la
                                           # versión vigente, porque no se saben a otra fecha
    reporte.por_presupuesto -> [Grupo]     # su `subtotal` y, en `filas`, cada `Herramienta`; la
                                           # `clave` es el presupuesto y la `etiqueta`, su nombre
                                           # con su tipo (la pantalla; el Excel, el nombre solo)
    reporte.recibido -> Decimal            # al día `al`, sin IVA, menos lo devuelto y al centavo
                                           # como lo pedido: el real del renglón de la bolsa del
                                           # reporte de costo
    reporte.semanas -> [DeLaSemana]        # .semana, .recibido: lo mismo, por semana de la obra
    reporte.articulos -> [DelArticulo]     # .articulo, .pedido (de hoy: suman lo comprometido),
                                           # .recibido (al día `al`: suman `reporte.recibido`)

Lo pedido por artículo sale de una sola fuente, los pedidos
(`comprometido.de_la_bolsa_por_articulo`), la única de `bolsa.COMPROMETIDO` hoy. Si se registra
otra, lo comprometido la suma y las filas no: su suma deja de cuadrar con
`reporte.bolsa.comprometido`, hasta que esa fuente diga también lo suyo por artículo.
"""

import datetime
from dataclasses import dataclass
from decimal import Decimal

from compras import bolsa, comprometido, recepciones
from compras.models import ArticuloDeLaBolsa
from obras.models import Obra
from presupuesto.agrupar import Grupo, agrupar
from programa import semanas

CERO = Decimal(0)


@dataclass(frozen=True)
class DeLaSemana:
    semana: semanas.Semana
    recibido: Decimal  # negativa, si esa semana se devolvió más de lo que llegó


@dataclass(frozen=True)
class DelArticulo:
    articulo: ArticuloDeLaBolsa
    pedido: Decimal  # el subtotal sin IVA en pedidos vigentes; cero si nada lo está
    recibido: Decimal  # sin IVA, menos lo devuelto, al centavo; cero si nada ha llegado


@dataclass(frozen=True)
class DeLaBolsa:
    obra: Obra
    al: datetime.date
    bolsa: bolsa.Bolsa
    por_presupuesto: list[Grupo]
    recibido: Decimal
    semanas: list[DeLaSemana]
    articulos: list[DelArticulo]


def reporte(obra: Obra, al: datetime.date) -> DeLaBolsa:
    de_hoy = bolsa.de(obra)
    recibido = recepciones.valuado(obra, al)
    return DeLaBolsa(
        obra=obra,
        al=al,
        bolsa=de_hoy,
        por_presupuesto=agrupar(
            de_hoy.herramientas,
            lambda herramienta: herramienta.presupuesto,
            etiqueta=lambda presupuesto: presupuesto.nombre_con_tipo,
            subtotal=lambda herramientas: sum((h.importe for h in herramientas), CERO),
        ),
        recibido=recibido.de_la_bolsa,
        semanas=_por_semana(obra, recibido.bolsa_por_dia, al),
        articulos=_por_articulo(obra, al),
    )


def _por_articulo(obra, al) -> list[DelArticulo]:
    pedido = comprometido.de_la_bolsa_por_articulo(obra)
    recibido = recepciones.valuado_por_articulo(obra, al)
    return [
        DelArticulo(articulo, pedido.get(articulo.pk, CERO), recibido.get(articulo.pk, CERO))
        for articulo in bolsa.articulos(obra)
    ]


def _por_semana(obra, por_dia: dict[datetime.date, Decimal], al) -> list[DeLaSemana]:
    """De la primera semana de la obra con algo a la que contiene `al`, sin saltar las que no
    tienen nada, como la vista por semana del reporte de costo."""
    recibido: dict[semanas.Semana, Decimal] = {}
    for dia, monto in por_dia.items():
        semana = semanas.de(obra, dia)
        recibido[semana] = recibido.get(semana, CERO) + monto
    if not recibido:
        return []
    filas = []
    semana, ultima = min(recibido), semanas.de(obra, al)
    while semana <= ultima:
        filas.append(DeLaSemana(semana, recibido.get(semana, CERO)))
        semana = semana.siguiente()
    return filas

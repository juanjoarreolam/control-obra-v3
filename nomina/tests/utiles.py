"""Obras con importes de mano de obra conocidos para las pruebas del valor ganado (#235, #524).

En el sintético cada m2 de muro lleva 0.1 jornada de la cuadrilla (800 la jornada): 80 de mano de
obra de Opus (tipo 2), a salario real. «Muros» de cada edificio (40 m2) lleva 3,200 y
«Cimentación» (Firme × 120.004, con 0.1 m2 de muro por m2), 960.032; la herramienta menor va en
`(%)mo` (tipo 3) y el cemento, la arena y la revolvedora no son mano de obra.

A salario base depende de los jornales de cada categoría:

- En el sintético de siempre la cuadrilla es 1 albañil ($369.14 de salario base, FSR 1.3545) y
  1 peón ($218.45, FSR 1.37332): 0.1 × 369.14 + 0.1 × 218.45 = 58.759 por m2 de muro; «Muros»,
  2,350.36, y «Cimentación», 12.0004 × 58.759 = 705.1315036.
- Con `muros_del_edificio_1_de` la cuadrilla es dispareja (`con_jornales_distintos`: 1.3
  albañiles y 0.5 peones, al mismo costo): 0.13 × 369.14 + 0.05 × 218.45 = 58.9107 por m2;
  «Muros» de 40 m2, 2,356.428, y «Cimentación», 706.95196428. Dividir entre un solo FSR da otra
  cifra (80 / 1.3545 = 59.06…, 80 / 1.37332 = 58.25…).
"""

import datetime
from decimal import Decimal as D

from avance.models import CapturaDeAvance
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import con_jornales_distintos

MURO_POR_M2 = D("113.40")


def muros_del_edificio_1_de(m2) -> bytes:
    """El sintético de cuadrilla dispareja (`con_jornales_distintos`) con «Muros» del Edificio 1
    (renglón 21, con su concepto 22) de `m2` m2 de muro: 80 × m2 de mano de obra a salario real y
    58.9107 × m2 a salario base (100 m2: 8,000 y 5,891.07)."""
    m2 = D(m2)
    extra = MURO_POR_M2 * (m2 - 40)
    renglones = []
    for renglon in opus_sintetico.renglones():
        rid = renglon["RenglonDePresupuestoId"]
        if rid == 22:
            renglon.update(Cantidad=m2, Total=MURO_POR_M2 * m2)
        elif rid == 21:
            renglon["Total"] = MURO_POR_M2 * m2
        elif rid in (1, 2, 3, 20):
            renglon["Total"] += extra
        renglones.append(renglon)
    proyecto = opus_sintetico.tablas().proyecto
    proyecto = {**proyecto, "ImporteTotal": proyecto["ImporteTotal"] + extra}
    return con_jornales_distintos(renglones=renglones, proyecto=proyecto)


def dar_a_un_contratista(alcance, *cargos) -> None:
    """Deja esos cargos en el alcance de un contrato con contratista, en la fuente falsa
    (`avance.tests.utiles.alcance_falso`): lo suyo no pide maistro ni gana."""
    alcance.dar(*cargos, contratista="Block y Acabados del Norte")


def antes_del_corte_7(capturadas) -> None:
    """Deja esas capturas sin maistro, como lo capturado antes del corte 7."""
    CapturaDeAvance.objects.filter(pk__in=[c.pk for c in capturadas]).update(maistro=None)


def el_dia(time_machine, dia: datetime.date) -> None:
    """Mueve el reloj a ese día a las 9 h de México: lo que se capture lleva esa fecha."""
    time_machine.move_to(
        datetime.datetime.combine(dia, datetime.time(15), tzinfo=datetime.UTC), tick=False
    )

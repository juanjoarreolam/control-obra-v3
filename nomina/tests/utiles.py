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
from presupuesto.tests.utiles import archivo_sintetico, con_jornales_distintos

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


def muros_del_edificio_1_de_2345_60_y_2600() -> bytes:
    """El sintético con «Muros» del Edificio 1 (renglón 21, con su concepto 22, 40 m2) de
    $2,345.60 de mano de obra a salario base y $2,600.00 a salario real, los del #22 de la spec
    #20. Su muro (703) lleva su propia cuadrilla (211: 1 albañil a $500 y 0.5 peones a $300, $650
    la jornada), 0.1 jornada por m2: 65 por m2 a salario real y, con el peón a $434.52 de salario
    base, 0.1 × (369.14 + 0.5 × 434.52) = 58.64 por m2 a salario base. Los muros de los otros
    edificios siguen con la cuadrilla de siempre."""
    recursos = [
        *opus_sintetico.recursos(),
        opus_sintetico.recurso(211, "CU-ALB-B", "Cuadrilla albañil + ½ peón", "jor", 2, "650", 2),
        opus_sintetico.recurso(703, "C-MURO-B", "Muro de block", "m2", 7, "97.95", 2),
    ]
    componentes = [
        *opus_sintetico.componentes(),
        opus_sintetico.linea(211, 201, "1", "500"),
        opus_sintetico.linea(211, 202, "0.5", "150"),
        opus_sintetico.linea(703, 601, "0.02", "26"),
        opus_sintetico.linea(703, 211, "0.1", "65"),
        opus_sintetico.linea(703, 301, "0.03", "1.95"),
        opus_sintetico.linea(703, 501, "0.05", "5"),
    ]
    mano_de_obra = [
        {**m, "SalarioBase": D("434.52")} if m["RecursoId"] == 202 else m
        for m in opus_sintetico.mano_de_obra()
    ] + [{"RecursoId": 211, "SalarioBase": D("650"), "FactorDeSalarioReal": D("1")}]
    menos = MURO_POR_M2 * 40 - D("3918.00")  # 4,536 del muro de siempre contra 40 × 97.95
    renglones = []
    for renglon in opus_sintetico.renglones():
        rid = renglon["RenglonDePresupuestoId"]
        if rid == 22:
            renglon.update(RecursoConceptoId=703, PrecioUnitario=D("97.95"), Total=D("3918.00"))
        elif rid == 21:
            renglon["Total"] = D("3918.00")
        elif rid in (1, 2, 3, 20):
            renglon["Total"] -= menos
        renglones.append(renglon)
    proyecto = opus_sintetico.tablas().proyecto
    proyecto = {**proyecto, "ImporteTotal": proyecto["ImporteTotal"] - menos}
    return archivo_sintetico(
        recursos=recursos,
        componentes=componentes,
        mano_de_obra=mano_de_obra,
        renglones=renglones,
        proyecto=proyecto,
    )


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

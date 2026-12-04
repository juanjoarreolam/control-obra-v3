"""El aviso diario de obra sin programa (lo corre el cron de `render.yaml` con el comando
`avisar_sin_programa`).

    sin_programa(obra, hoy=None) -> [Semana]     # de las 2 siguientes a la en curso, las vacías
    avisar_sin_programa(hoy=None) -> [Aviso]     # uno por obra a la que le falta programa

Una obra está sin programa si la semana siguiente a la en curso o la de después no tienen
ninguna actividad que cuente (las retiradas y pendientes no cuentan). Una obra sin partidas de
control vigentes aún no tiene qué programar y no se avisa. El aviso, en `obras.avisos`, va a
quienes capturan el programa (`programa.capturar`), a control de obra y a dirección, dice qué
semanas faltan y lleva al programa de la obra a quien lo abre (`programa.pantallas.PROGRAMA`;
a los demás les llega sin liga, #277); el nuevo reemplaza al anterior que cada quien no
haya leído (asunto «sin programa»): correrlo dos veces el mismo día deja uno sin leer, con liga
o sin ella. A la obra que ya no le falta programa (o que no tiene qué programar) se le retira el
aviso que nadie leyó, con liga o sin ella; lo leído se queda.

Control de obra es quien elige las partidas de control (`presupuestos.editar`) y dirección,
quien autoriza pedidos (`pedidos.autorizar`): las acciones que de serie solo tienen esos roles.
Si el administrador las reparte, el aviso sigue a la acción, no al nombre del rol (ADR 0002).
"""

import datetime

from django.urls import reverse
from django.utils import timezone

from cuentas.acciones import Accion
from cuentas.fechas import fecha
from obras import avisos
from obras.models import Aviso, Obra
from presupuesto import vigente
from programa import actividades, semanas
from programa.pantallas import PROGRAMA
from programa.semanas import Semana

ASUNTO = "sin programa"
A_QUIENES = [Accion.CAPTURAR_PROGRAMA, Accion.EDITAR_PRESUPUESTOS, Accion.AUTORIZAR_PEDIDOS]


def sin_programa(obra: Obra, hoy: datetime.date | None = None) -> list[Semana]:
    """De la semana siguiente a la en curso y la de después, las que no tienen ninguna
    actividad que cuente."""
    revisar = semanas.editables(obra, hoy)[:2]
    cuentan = actividades.que_cuentan(obra, actividades.de_la_obra(obra, revisar))
    con_actividades = {a.semana for a in cuentan}
    return [s for s in revisar if s.inicio not in con_actividades]


def avisar_sin_programa(hoy: datetime.date | None = None) -> list[Aviso]:
    hoy = hoy or timezone.localdate()
    emitidos = []
    for obra in Obra.objects.all():
        faltan = sin_programa(obra, hoy) if vigente.hay_partidas(obra) else []
        if not faltan:
            avisos.retirar(obra, ASUNTO)  # el de días anteriores ya no aplica
            continue
        aviso = avisos.avisar(
            obra,
            texto(faltan),
            a_quienes_puedan=A_QUIENES,
            enlace=reverse("programa:obra", args=[obra.pk]),
            asunto=ASUNTO,
            abre=PROGRAMA.abre,
        )
        if aviso is not None:
            emitidos.append(aviso)
    return emitidos


def texto(faltan: list[Semana]) -> str:
    if len(faltan) == 1:
        return f"Falta el programa semanal de la semana del {fecha(faltan[0].inicio)}."
    del_, y = (fecha(s.inicio) for s in faltan)
    return f"Falta el programa semanal de las semanas del {del_} y del {y}."

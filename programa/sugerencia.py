"""Reprogramación sugerida (ADR 0013): lo no cumplido la semana pasada, para la siguiente a la en
curso. La app no mueve actividades sola: la hoja del lote lo sugiere y quien captura el programa
lo acepta de golpe o lo descarta.

    de(presupuesto, lote=None, hoy=None, *, avance_conocido=None) -> Sugerencia | None
    aceptar(quien, presupuesto, lote=None, hoy=None) -> actividades.Guardado
    descartar(quien, presupuesto, lote=None, hoy=None)

Se sugiere cada actividad que cuenta de la semana pasada (la última terminada) del lote (sin
lotes, del presupuesto) que no se cumplió (`programa.cumplimiento`), con su mismo paso, salvo que:

- su partida ya tenga actividad en ese lote en una semana posterior: la en curso o una editable
  (ya se reprogramó o ya se sabe qué se espera de ella);
- su partida ya haya alcanzado ese paso a hoy, aunque haya sido tarde (no hay qué reprogramar).

Con el saldo inicial de avance de la obra abierto no se sugiere nada: la semana pasada aún no
tiene cumplimiento (`cumplimiento.AL_CIERRE_DEL_SALDO`): aceptar no programa nada y descartar no
guarda nada. Al cerrarse,
se sugiere lo que no alcanzaron las capturas del saldo. Quien ya preguntó por el saldo (la hoja,
una vez) lo pasa en `avance_conocido`; sin él, se pregunta aquí.

Aceptar guarda la sugerencia tal como se calcula al aceptar, por `actividades.guardar` y sus
reglas: lo que una regla rechace se devuelve en `rechazos` y no detiene lo demás. Descartar la
guarda como descartada para esa semana (`SugerenciaDescartada`): no vuelve a salir en esa hoja;
al congelarse la semana siguiente, la semana pasada es otra y su sugerencia, también.
"""

import datetime
from dataclasses import dataclass, replace

from django.db import transaction
from django.utils import timezone

from avance import capturas
from presupuesto.models import Lote, PartidaDeControl, Presupuesto
from programa import actividades, cumplimiento, reglas, semanas
from programa.models import ActividadProgramada, SugerenciaDescartada
from programa.reglas import Cambio
from programa.semanas import Semana


@dataclass(frozen=True)
class Sugerida:
    """Una actividad no cumplida: su partida, el paso que se esperaba y el que alcanzó."""

    partida: PartidaDeControl
    paso: int
    alcanzado: int  # en la semana pasada (`programa.cumplimiento`)


@dataclass(frozen=True)
class Sugerencia:
    pasada: Semana  # la de lo no cumplido
    para: Semana  # la siguiente a la en curso, donde se programaría
    lote: Lote | None
    actividades: list[Sugerida]


def de(
    presupuesto: Presupuesto,
    lote: Lote | None = None,
    hoy: datetime.date | None = None,
    *,
    avance_conocido: bool | None = None,
) -> Sugerencia | None:
    """La sugerencia de la hoja, o None si no hay nada que sugerir, se descartó o el saldo
    inicial de avance de la obra está abierto."""
    if avance_conocido is None:
        avance_conocido = reglas.avance_conocido(presupuesto.obra)
    if not avance_conocido:
        return None
    hoy = hoy or timezone.localdate()
    pasada = semanas.en_curso(presupuesto.obra, hoy).anterior()
    descartada = SugerenciaDescartada.objects.filter(
        presupuesto=presupuesto, lote=_pk(lote), semana=pasada.inicio
    ).exists()
    if descartada:
        return None
    return _calculada(presupuesto, lote, hoy)


@transaction.atomic
def aceptar(
    quien, presupuesto: Presupuesto, lote: Lote | None = None, hoy: datetime.date | None = None
) -> actividades.Guardado:
    """Programa lo sugerido en la semana siguiente a la en curso; sin sugerencia, nada.

    La sugerencia se calcula antes del candado de la obra, que toma `actividades.guardar`: lo
    que revisa del presupuesto (qué partidas están pendientes) lo pregunta antes de él, y bajo él
    no se lee el presupuesto. Lo que la sugerencia leyó de lo que el candado protege (lo ya
    programado después y el avance a hoy, `_sin_lo_ya_resuelto`) se vuelve a revisar bajo él:
    se acepta lo mismo que si se hubiera calculado ahí. Lo demás de lo que se guarda lo revisa
    `guardar` con sus reglas."""
    hoy = hoy or timezone.localdate()
    sugerencia = de(presupuesto, lote, hoy)
    if sugerencia is None:
        return actividades.Guardado()

    def aun_sugeridos(cambios: list[Cambio]) -> list[Cambio]:
        aun = _sin_lo_ya_resuelto(sugerencia, hoy)
        quedan = {s.partida.pk for s in aun.actividades} if aun else set()
        return [c for c in cambios if c.partida.pk in quedan]

    cambios = [
        Cambio(s.partida, lote, sugerencia.para.inicio, s.paso) for s in sugerencia.actividades
    ]
    return actividades.guardar(
        quien, presupuesto.obra, cambios, parcial=True, hoy=hoy, bajo_el_candado=aun_sugeridos
    )


def descartar(
    quien, presupuesto: Presupuesto, lote: Lote | None = None, hoy: datetime.date | None = None
) -> None:
    """Guarda la sugerencia de la semana pasada como descartada; con el saldo inicial de avance
    abierto, nada: aún no hay sugerencia, y al cierre la hoja la sugiere."""
    if not reglas.avance_conocido(presupuesto.obra):
        return
    pasada = semanas.en_curso(presupuesto.obra, hoy or timezone.localdate()).anterior()
    SugerenciaDescartada.objects.get_or_create(
        presupuesto=presupuesto,
        lote=lote,
        semana=pasada.inicio,
        defaults={"descartada_por": quien},
    )


def _calculada(presupuesto, lote, hoy) -> Sugerencia | None:
    """Con el avance ya conocido: `de` lo preguntó."""
    en_curso = semanas.en_curso(presupuesto.obra, hoy)
    pasada = en_curso.anterior()
    no_cumplidas = [
        Sugerida(e.partida, e.paso, e.alcanzado)
        for e in cumplimiento.del_lote(presupuesto, lote, pasada, avance_conocido=True).actividades
        if e.marca is None and not e.cumplida
    ]
    return _sin_lo_ya_resuelto(Sugerencia(pasada, en_curso.siguiente(), lote, no_cumplidas), hoy)


def _sin_lo_ya_resuelto(sugerencia: Sugerencia, hoy: datetime.date) -> Sugerencia | None:
    """La sugerencia sin las actividades cuya partida ya tiene actividad en su lote en una semana
    posterior a la pasada o ya alcanzó su paso a hoy; None si no queda ninguna. Lee solo lo que
    protege el candado de la obra (las actividades y el avance), no el presupuesto: `aceptar` lo
    vuelve a preguntar bajo él."""
    if not sugerencia.actividades:
        return None
    lote = _pk(sugerencia.lote)
    despues = set(
        ActividadProgramada.objects.filter(
            lote=lote,
            partida__in=[s.partida.pk for s in sugerencia.actividades],
            semana__gt=sugerencia.pasada.inicio,
        ).values_list("partida", flat=True)
    )
    a_hoy = capturas.pasos([(s.partida, lote) for s in sugerencia.actividades], al=hoy)
    quedan = [
        s
        for s in sugerencia.actividades
        if s.partida.pk not in despues and a_hoy[(s.partida.pk, lote)] < s.paso
    ]
    return replace(sugerencia, actividades=quedan) if quedan else None


def _pk(lote: Lote | None) -> int | None:
    return lote.pk if lote else None

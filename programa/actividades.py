"""Las actividades programadas de una obra: consultarlas y guardarlas.

    de_la_obra(obra, semanas=None) -> QuerySet[ActividadProgramada]  # con lo de nombrarlas
    con_marca_y_rotulo(obra, actividades) -> [(ActividadProgramada, Marcada | None)]
    con_marca(obra, actividades) -> [(ActividadProgramada, Marca | None)]       # sin el rótulo
    que_cuentan(obra, actividades) -> [ActividadProgramada]          # sin las marcadas
    guardar(quien, obra, cambios, *, mostrado=None, parcial=False, hoy=None,
            bajo_el_candado=None) -> Guardado

Las reglas son de `programa.reglas`. `guardar` es todo o nada (`ProgramaRechazado` con todos los
porqués), salvo lo que otra persona cambió: así se guarda la hoja de un lote. Con `parcial=True`
guarda lo que se puede y devuelve aparte lo rechazado, cada partida en su lote por su lado: así se
programan varias partidas en varios lotes (`programa.varios_lotes`). Un cambio que deja el paso
como estaba no cuenta como cambio ni se revisa.

La hoja manda además lo que mostraba cada semana al abrir (`mostrado`), y cada partida en su lote se
juzga entera, con todas sus semanas (`cuentas.lo_mostrado.juzgar`), contra lo guardado bajo el
candado: la que no se tocó no se escribe, y la que otra persona cambió mientras tanto se aparta sin
guardar ninguna de sus semanas. Se apartan antes de aplicar las reglas, que solo ven las demás: una
partida apartada nunca provoca un rechazo. Sin lo mostrado (varios lotes, la reprogramación
sugerida), se guarda como llega.

Lo aceptado se escribe en tres grupos, cada uno de una vez sea del tamaño que sea: lo que se
quita, lo que se crea y lo que cambia, este una vez por paso (a lo más cuatro); a lo más seis
escrituras por guardado. Lo que cambia lleva quién y cuándo de ese guardado, el mismo instante
para todo él; lo que se crea lo toma al crearse.

El candado es la obra (ADR 0010), como el de la captura de avance: dos capturas del programa de
la misma obra no se cruzan al revisar que las semanas no bajen. Si cada partida se programa en su
lote (`reglas.en_su_lote`) se pregunta antes de tomarlo, para todos los cambios: lee las partidas
del presupuesto, que publicar o elegir partidas protegen con el candado del presupuesto, no con
este. Bajo él solo se lee lo que protege: el avance validado y las actividades guardadas. El
presupuesto de una actividad nueva es el de su partida, que el cambio ya trae.
"""

import datetime
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from cuentas.lo_mostrado import NO_SE_SABE, Juicio, juzgar, los_que_otro_cambio
from obras.models import Obra
from presupuesto import vigente
from presupuesto.models import Lote, PartidaDeControl
from programa import reglas
from programa.models import ActividadProgramada
from programa.reglas import Cambio, Marca, Marcada, Porque


class ProgramaRechazado(Exception):
    """No se puede guardar el programa; el mensaje es para quien lo intentó."""

    def __init__(self, porques: list[str]):
        super().__init__(" ".join(porques))
        self.porques = porques


@dataclass(frozen=True)
class Rechazo:
    """Lo que no se guardó de una partida en un lote: la frase completa del porqué, su clase
    (`reglas.Porque`) y el avance validado que leyeron las reglas."""

    partida: PartidaDeControl
    lote: Lote | None
    porque: str
    clase: Porque
    avance: int


@dataclass
class Guardado:
    guardadas: list[ActividadProgramada] = field(default_factory=list)  # creadas o cambiadas
    borradas: int = 0
    rechazos: list[Rechazo] = field(default_factory=list)  # solo con `parcial=True`
    juicios: dict[tuple, Juicio] = field(default_factory=dict)  # de cada `Cambio.par`

    @property
    def cambiaron(self) -> list[tuple]:
        """El `Cambio.par` de cada partida que no se guardó porque otra persona la cambió."""
        return los_que_otro_cambio(self.juicios)


def de_la_obra(obra, semanas=None) -> QuerySet[ActividadProgramada]:
    """Las actividades de la obra (con `semanas`, solo las de esas `Semana`), con su partida y
    su lote listos para nombrarlos, en orden de semana."""
    consulta = ActividadProgramada.objects.filter(obra=obra).select_related(
        *vigente.para_nombrar(partida="partida", lote="lote")
    )
    if semanas is not None:
        consulta = consulta.filter(semana__in=[s.inicio for s in semanas])
    return consulta.order_by("semana", "pk")


def con_marca_y_rotulo(obra, actividades) -> list[tuple[ActividadProgramada, Marcada | None]]:
    """Cada actividad con su marca y lo que dice su fila (`reglas.marcadas`): None si cuenta.
    Una vez por pantalla."""
    actividades = list(actividades)
    marcadas = reglas.marcadas(obra, [(a.partida, a.lote_id) for a in actividades])
    return [(a, marcadas[(a.partida, a.lote_id)]) for a in actividades]


def con_marca(obra, actividades) -> list[tuple[ActividadProgramada, Marca | None]]:
    """Cada actividad con su marca (`con_marca_y_rotulo`, sin el rótulo): None si cuenta. Una vez
    por pantalla."""
    return [(a, m.marca if m else None) for a, m in con_marca_y_rotulo(obra, actividades)]


def que_cuentan(obra, actividades) -> list[ActividadProgramada]:
    """Las que cuentan en el cumplimiento y en los suministros: sin retiradas ni pendientes."""
    return [a for a, marca in con_marca(obra, actividades) if marca is None]


@transaction.atomic
def guardar(
    quien,
    obra,
    cambios,
    *,
    mostrado: Mapping[tuple, Mapping[datetime.date, int | None]] | None = None,
    parcial: bool = False,
    hoy: datetime.date | None = None,
    bajo_el_candado: Callable[[list[Cambio]], list[Cambio]] | None = None,
) -> Guardado:
    """Crea, cambia o borra las actividades de los cambios (`reglas.Cambio`). Si cada partida
    se programa en su lote (pendientes incluidas) lo pregunta antes del candado de la obra, solo
    por las partidas de los cambios; bajo él no lee el presupuesto.

    `mostrado`: `{Cambio.par: {semana: paso o None}}`, lo que la pantalla mostraba al abrir. La
    partida sin nada mostrado se guarda como llega. `Guardado.juicios` dice qué pasó con cada una.

    `bajo_el_candado`: de quien armó los cambios antes del candado con lo que él protege (la
    sugerencia: lo ya programado y el avance), lo que lo vuelve a revisar bajo él; recibe los
    cambios y devuelve los que siguen en pie, sin leer el presupuesto. Como `motivos` en
    `reglas.rechazos`, parte la operación alrededor del candado.

    Escribe lo aceptado bajo el candado en tres grupos, cada uno de una vez: un `delete` con lo
    que se quita, un `bulk_create` con lo que se crea y un `update` por paso con lo que cambia,
    con quién y `capturada_en` a mano (`update` no pasa por el `auto_now`), la misma para todo
    el guardado. `Guardado.guardadas` trae las creadas y las cambiadas en el orden de los
    cambios, ya con su pk."""
    cambios = list(cambios)
    en_su_lote = reglas.en_su_lote(obra, cambios)
    obra = Obra.objects.select_for_update(of=("self",)).get(pk=obra.pk)
    if bajo_el_candado is not None:
        cambios = bajo_el_candado(cambios)
    mostrado = mostrado or {}
    guardadas = {
        (a.partida_id, a.lote_id, a.semana): a
        for a in ActividadProgramada.objects.filter(
            obra=obra,
            partida__in={c.partida.pk for c in cambios},
            semana__in={c.semana for c in cambios}.union(
                *(mostrado.get(c.par, ()) for c in cambios)
            ),
        )
    }
    pasos = {donde: actividad.paso for donde, actividad in guardadas.items()}
    juicios = _juicios(cambios, mostrado, pasos)
    cambios = [c for c in cambios if juicios[c.par] is Juicio.SE_GUARDA]

    def actual(cambio: Cambio) -> ActividadProgramada | None:
        return guardadas.get((*cambio.par, cambio.semana))

    cambian = [c for c in cambios if c.paso != getattr(actual(c), "paso", None)]
    rechazados = reglas.rechazos(obra, cambian, hoy=hoy, motivos=en_su_lote)
    if rechazados and not parcial:
        raise ProgramaRechazado([n.frase for n in rechazados.values()])
    resultado = Guardado(juicios=juicios)
    por_reportar = dict(rechazados)
    for cambio in cambian:
        if cambio.par in por_reportar:  # uno por partida en su lote
            n = por_reportar.pop(cambio.par)
            resultado.rechazos.append(
                Rechazo(cambio.partida, cambio.lote, n.frase, n.clase, n.avance)
            )
    ahora = timezone.now()
    quitadas: list[int] = []
    nuevas: list[ActividadProgramada] = []
    por_paso: dict[int, list[int]] = defaultdict(list)
    for cambio in (c for c in cambian if c.par not in rechazados):
        actividad = actual(cambio)
        if cambio.paso is None:
            quitadas.append(actividad.pk)
            continue
        if actividad is None:
            actividad = ActividadProgramada(
                obra=obra,
                presupuesto_id=cambio.partida.presupuesto_id,
                partida=cambio.partida,
                lote=cambio.lote,
                semana=cambio.semana,
            )
            nuevas.append(actividad)
        else:
            actividad.capturada_en = ahora
            por_paso[cambio.paso].append(actividad.pk)
        actividad.paso = cambio.paso
        actividad.capturada_por = quien
        resultado.guardadas.append(actividad)
    if quitadas:
        ActividadProgramada.objects.filter(pk__in=quitadas).delete()
        resultado.borradas = len(quitadas)
    if nuevas:
        ActividadProgramada.objects.bulk_create(nuevas)
    for paso, pks in por_paso.items():
        ActividadProgramada.objects.filter(pk__in=pks).update(
            paso=paso, capturada_por=quien, capturada_en=ahora
        )
    return resultado


def _juicios(cambios: list[Cambio], mostrado: Mapping, pasos: Mapping) -> dict[tuple, Juicio]:
    """El juicio de cada partida en su lote (`Cambio.par`), con todas sus semanas juntas: las que
    se mandaron y las que se mostraban. La semana que no llegó vale lo mostrado, y la que no trae lo
    mostrado, lo de ahora (`pasos`: lo guardado, leído bajo el candado)."""
    enviado: dict[tuple, dict[datetime.date, int | None]] = defaultdict(dict)
    for cambio in cambios:
        enviado[cambio.par][cambio.semana] = cambio.paso
    juicios = {}
    for par, llega in enviado.items():
        visto = mostrado.get(par) or {}
        ahora = {semana: pasos.get((*par, semana)) for semana in {*llega, *visto}}
        mostraba = ahora | visto
        juicios[par] = juzgar(mostraba if visto else NO_SE_SABE, mostraba | llega, ahora)
    return juicios

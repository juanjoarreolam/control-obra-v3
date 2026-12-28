"""La hoja del programa de un lote (en urbanización, del presupuesto): lo que pinta la pantalla de
captura.

    de(presupuesto, lote=None, hoy=None) -> Hoja

Las partidas vigentes del lote, en el orden del presupuesto y agrupadas por etiqueta de ubicación
como en la hoja de avance, cada una con su avance, su responsable (el contratista que la tiene
en su alcance vigente, o propia: `avance.alcance.contratistas`) y una celda por semana visible:
la en curso en solo lectura y las 4 siguientes, editables si la partida se programa (ni
pendiente ni retirada: `programa.reglas.marcadas`). La de una partida al 100 % no recibe pasos
nuevos y solo deja quitar lo guardado (`programa.reglas.admite`): sin actividad, no se edita.
Cada celda lleva además lo que muestra (`Celda.tenia`), que la hoja manda de vuelta junto al paso
para no reescribir lo que no se tocó ni pisar lo que otra persona cambió.
Aparte, marcadas y en solo lectura, las que tienen actividades en este lote en las semanas
visibles y ya no son de él: retiradas, o movidas a otro lote o fuera de los lotes, y entonces su
fila dice dónde está hoy la partida. En un lote retirado nada se edita.
Sin importes. Lee solo las partidas del lote y las de esas actividades, no todas las del
presupuesto. Pregunta una vez si el avance de la obra ya se conoce (`reglas.avance_conocido`):
con el saldo inicial abierto se lee en 0 y la hoja lo avisa, pero funciona igual.
"""

import datetime
from dataclasses import dataclass

from django.utils import timezone

from avance import alcance, capturas
from cuentas.models import Contratista
from presupuesto import vigente
from presupuesto.agrupar import Grupo, por_etiqueta
from presupuesto.models import Lote, PartidaDeControl, Presupuesto
from programa import reglas, semanas
from programa.models import ActividadProgramada
from programa.reglas import Marca
from programa.semanas import Semana


@dataclass
class Celda:
    """Una semana de una partida: el paso esperado guardado (None sin actividad) y, si se edita,
    los pasos que se pueden elegir."""

    semana: Semana
    paso: int | None
    campo: str  # el del formulario (`nombre_del_campo`)
    editable: bool
    opciones: tuple[int, ...] = ()
    # Lo mostrado al abrir, como viaja: «» sin actividad; None no se manda (no se sabe).
    tenia: str | None = None
    ahora: str = ""  # lo que dice ahora, si otra persona cambió la partida

    @property
    def campo_de_lo_mostrado(self) -> str:
        """El campo oculto con `tenia`: `tenia-<partida>-<semana>`."""
        return f"tenia-{self.campo.removeprefix('paso-')}"


@dataclass
class Fila:
    """Una partida de control en la hoja, con su avance y una celda por semana."""

    partida: PartidaDeControl
    lote: Lote | None  # el de la hoja
    avance: int
    celdas: list[Celda]
    marca: Marca | None = None  # retirada o pendiente: se conserva, no se edita, no cuenta
    por_que: str = ""  # por qué no se programa (de la marcada, su rótulo); vacío si se programa
    responsable: Contratista | None = None  # el del alcance vigente; None, propia

    @property
    def en_curso(self) -> Celda:
        return self.celdas[0]

    @property
    def siguientes(self) -> list[Celda]:
        return self.celdas[1:]

    @property
    def editable(self) -> bool:
        return any(celda.editable for celda in self.celdas)

    @property
    def programada(self) -> bool:
        """¿Tiene alguna actividad en las semanas visibles?"""
        return any(celda.paso is not None for celda in self.celdas)


@dataclass
class Hoja:
    presupuesto: Presupuesto
    lote: Lote | None
    lote_retirado: bool
    semanas: list[Semana]  # las visibles: la en curso y las 4 siguientes
    grupos: list[Grupo]
    otras: list[Fila]  # con actividades aquí y que ya no son de aquí, marcadas
    presupuesto_con_partidas: bool  # sin ninguna, se habla con control de obra
    avance_conocido: bool = True  # False con el saldo inicial abierto: se lee en 0

    @property
    def filas(self) -> list[Fila]:
        return [fila for grupo in self.grupos for fila in grupo.filas]

    @property
    def editables(self) -> list[Fila]:
        return [fila for fila in self.filas if fila.editable]

    def fila(self, partida) -> Fila | None:
        """La de la partida (o su pk) en esta hoja, también marcada; None si no está."""
        pk = vigente.pk_de(partida)
        return next((f for f in self.filas + self.otras if f.partida.pk == pk), None)


def nombre_del_campo(partida, semana: Semana) -> str:
    """El campo del formulario con el paso de la partida en la semana."""
    return f"paso-{vigente.pk_de(partida)}-{semana.inicio.isoformat()}"


def de(
    presupuesto: Presupuesto,
    lote: Lote | None = None,
    hoy: datetime.date | None = None,
) -> Hoja:
    obra = presupuesto.obra
    hoy = hoy or timezone.localdate()
    visibles = semanas.visibles(obra, hoy)
    lote_pk = lote.pk if lote else None
    lote_retirado = lote is not None and not vigente.lotes(presupuesto, solo=[lote])
    programadas = list(
        ActividadProgramada.objects.filter(
            presupuesto=presupuesto, lote=lote_pk, semana__in=[s.inicio for s in visibles]
        ).select_related(*vigente.para_nombrar(partida="partida"))
    )
    del_lote = set(
        PartidaDeControl.objects.filter(presupuesto=presupuesto, lote=lote_pk).values_list(
            "pk", flat=True
        )
    )
    vigentes = vigente.partidas(presupuesto, solo=del_lote | {a.partida_id for a in programadas})
    suyas = [p for p in vigentes if p.lote_id == lote_pk]
    pasos = {(a.partida_id, a.semana): a.paso for a in programadas}
    de_aqui = {p.pk for p in suyas}
    ya_no = list(
        {a.partida.pk: a.partida for a in programadas if a.partida_id not in de_aqui}.values()
    )
    pares = [(p, lote_pk) for p in suyas + ya_no]
    marcadas = reglas.marcadas(obra, pares)
    avance = capturas.pasos(pares, al=hoy)
    de_quien = alcance.contratistas(pares)

    def fila(partida) -> Fila:
        hecho = avance[(partida.pk, lote_pk)]
        marcada = marcadas[(partida, lote_pk)]
        marca = marcada.marca if marcada else None
        se_conserva = lote_retirado or marca is not None  # no se edita ni cuenta
        porque = reglas.admite(hecho, None).porque  # depende solo del avance: el de toda la fila
        celdas = []
        for semana in visibles:
            paso = pasos.get((partida.pk, semana.inicio))
            admite = reglas.admite(hecho, paso)
            editable = (
                not se_conserva
                and not semana.congelada(hoy)  # la en curso, nunca
                and bool(admite.pasos or admite.quitar)
            )
            opciones = {p for p in admite.pasos if p > hecho} | ({paso} - {None})
            celdas.append(
                Celda(
                    semana,
                    paso,
                    nombre_del_campo(partida, semana),
                    editable,
                    tuple(sorted(opciones)) if editable else (),
                    tenia="" if paso is None else str(paso),
                )
            )
        if lote_retirado:
            por_que = "lote retirado"
        elif marcada:
            por_que = marcada.rotulo
        else:
            por_que = porque.value if porque else ""
        responsable = de_quien.get((partida.pk, lote_pk))
        return Fila(partida, lote, hecho, celdas, marca, por_que, responsable)

    grupos = por_etiqueta(
        [fila(p) for p in suyas], presupuesto, etiqueta=lambda f: f.partida.etiqueta
    )
    otras = [fila(p) for p in ya_no]
    con_partidas = bool(vigentes) or bool(vigente.cuantas_partidas(presupuesto))
    return Hoja(
        presupuesto,
        lote,
        lote_retirado,
        visibles,
        grupos,
        otras,
        con_partidas,
        reglas.avance_conocido(obra),
    )

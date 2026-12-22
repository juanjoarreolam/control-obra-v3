"""Las viviendas de un prototipo (un presupuesto con lotes) y las de cada uno de sus lotes.

Control de obra captura, para cada nivel del prototipo (las etiquetas de ubicación de su rama
modelo, `vigente.etiquetas`, en ese orden), cuántas viviendas hay (a lo más `POR_NIVEL`) y la
orientación de cada una: texto corto, único dentro del nivel. La app las replica en cada lote
vigente; en la ficha del lote se ajustan como excepción (quitar, agregar o cambiar orientación)
y, desde entonces, cambiar el prototipo ya no las replica en ese lote (avisa de él) hasta que
vuelve al prototipo.
Los lotes que una versión nueva trae reciben la réplica al publicarse, y también el lote retirado
que una versión trae de vuelta con sus mismos ID, salvo que tenga excepciones: ese conserva las
suyas y su marca, y la publicación avisa de él. Un prototipo sin niveles es horizontal: el lote es
la vivienda y su orientación se captura en la ficha del lote. Si aún no tiene partidas de control no
se sabe si lo es: mientras tanto cuenta y se captura igual, y la pantalla no lo llama horizontal.
Los lotes retirados no reciben viviendas ni se ajustan (conservan las suyas, que no cuentan).

Contar y leer las viviendas, también desde otras apps: `vigente.viviendas` y
`vigente.cuantas_viviendas`. Los permisos los pregunta la pantalla (`Accion.EDITAR_LOTES`, el
de la ficha del lote), no este módulo. Toda escritura bloquea el presupuesto.

- `prototipo(presupuesto) -> Prototipo`: sus niveles con sus orientaciones, si los tiene.
- `guardar_prototipo(quien, presupuesto, {nivel: [orientación]}) -> Replica`.
- `del_lote(lote) -> DelLote`: lo que muestra la ficha del lote.
- `agregar(lote, etiqueta, orientacion)`, `quitar(vivienda)`, `orientar(vivienda, orientacion)`:
  las excepciones de un lote vertical; `volver_al_prototipo(lote)` las deshace.
- `orientar_el_lote(lote, orientacion)`: la del lote de un prototipo sin niveles.
- `al_publicar(presupuesto, lotes, que_vuelven) -> [Lote]`: la réplica en los lotes nuevos de una
  versión y en los que vuelve sin excepciones; devuelve los que vuelven con ellas.
- `al_cambiar_los_niveles(presupuesto, antes, quedan) -> str`: el aviso de cuántas viviendas dejan
  de contar al guardar otras etiquetas en Partidas de control, o al quitar, juntar, elegir de una
  vez o cambiar de conceptos sus partidas; vacío si la cuenta no cambia.

Lo que no se puede hacer sale como `ViviendasRechazadas`, con el mensaje para el usuario.
"""

from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from itertools import islice

from django.db import transaction

from cuentas import historial
from presupuesto import vigente
from presupuesto.models import Lote, Presupuesto, ViviendaDelLote, ViviendaDelPrototipo

# La propuesta de la pantalla; se acepta cualquier texto corto.
ORIENTACIONES = ("Norte", "Sur", "Oriente", "Poniente")
POR_NIVEL = 50  # cuántas viviendas lleva a lo más un nivel del prototipo
_LARGO = ViviendaDelLote._meta.get_field("orientacion").max_length


class ViviendasRechazadas(Exception):
    """Algo de las viviendas que no se puede guardar; el texto es para el usuario."""


@dataclass(frozen=True)
class Nivel:
    etiqueta: str
    orientaciones: list[str]


@dataclass(frozen=True)
class Prototipo:
    """Las viviendas del prototipo por nivel, en el orden de sus niveles. Sin ellos
    (`sin_niveles`) es horizontal o, si aún no tiene partidas de control (`sin_partidas`), no se
    sabe: mientras tanto cuenta igual, una vivienda por lote."""

    niveles: list[Nivel]
    sin_partidas: bool

    @property
    def sin_niveles(self) -> bool:
        return not self.niveles

    @property
    def por_lote(self) -> int:
        return sum(len(nivel.orientaciones) for nivel in self.niveles)


@dataclass(frozen=True)
class Replica:
    """Lo que hizo guardar el prototipo: en cuántos lotes vigentes replicó y en cuáles no por
    tener excepciones."""

    replicados: int
    con_excepcion: list[Lote] = field(default_factory=list)


def prototipo(presupuesto: Presupuesto) -> Prototipo:
    capturadas: dict[str, list[str]] = {}
    for fila in ViviendaDelPrototipo.objects.filter(presupuesto=presupuesto):
        capturadas.setdefault(fila.etiqueta, []).append(fila.orientacion)
    niveles = [
        Nivel(etiqueta, capturadas.get(etiqueta, [])) for etiqueta in vigente.etiquetas(presupuesto)
    ]
    return Prototipo(niveles, _sin_partidas(presupuesto, niveles))


def _sin_partidas(presupuesto: Presupuesto, niveles: list) -> bool:
    """Si el prototipo aún no tiene partidas de control; con niveles, las tiene."""
    return not niveles and not vigente.cuantas_partidas(presupuesto)


@transaction.atomic
def guardar_prototipo(
    quien, presupuesto: Presupuesto, por_nivel: Mapping[str, Iterable[str]]
) -> Replica:
    """Las viviendas de cada nivel del prototipo (las orientaciones vacías no cuentan; un nivel
    que no viene se queda sin viviendas), replicadas en cada lote vigente sin excepciones."""
    presupuesto = _bloquear(presupuesto)
    niveles = _niveles(presupuesto)
    errores = [f"«{e}» no es un nivel del prototipo" for e in por_nivel if e not in niveles]
    limpias: dict[str, list[str]] = {}
    for etiqueta in niveles:
        limpias[etiqueta] = _orientaciones(etiqueta, por_nivel.get(etiqueta, []), errores)
    if errores:
        raise ViviendasRechazadas("; ".join(errores) + ".")
    ViviendaDelPrototipo.objects.filter(presupuesto=presupuesto).delete()
    ViviendaDelPrototipo.objects.bulk_create(
        ViviendaDelPrototipo(presupuesto=presupuesto, etiqueta=etiqueta, orientacion=orientacion)
        for etiqueta, orientaciones in limpias.items()
        for orientacion in orientaciones
    )
    lotes = vigente.lotes(presupuesto)
    sin_excepcion = [lote for lote in lotes if not lote.viviendas_con_excepcion]
    _replicar(presupuesto, sin_excepcion)
    por_lote = sum(len(o) for o in limpias.values())
    historial.registrar(
        quien,
        f"Cambió las viviendas del prototipo «{presupuesto}»: {por_lote} por lote.",
        detalle={"presupuesto": presupuesto.pk, "viviendas": limpias},
    )
    return Replica(len(sin_excepcion), [lote for lote in lotes if lote.viviendas_con_excepcion])


@dataclass(frozen=True)
class NivelDelLote:
    etiqueta: str
    viviendas: list[ViviendaDelLote]


@dataclass(frozen=True)
class DelLote:
    """Las viviendas de un lote como las muestra su ficha. Vertical: por cada nivel de hoy del
    prototipo, las suyas, y aparte las de niveles que el prototipo ya no tiene (no cuentan).
    Sin niveles (`sin_niveles`): el lote es la vivienda (`lote.orientacion`), porque es horizontal o
    mientras el prototipo no tiene partidas de control (`sin_partidas`). Un retirado no cuenta
    ninguna."""

    lote: Lote
    retirado: bool
    sin_niveles: bool
    sin_partidas: bool
    niveles: list[NivelDelLote]
    fuera: list[ViviendaDelLote]
    cuantas: int  # las que cuenta `vigente.cuantas_viviendas`, la misma regla en todas partes

    @property
    def con_excepcion(self) -> bool:
        return self.lote.viviendas_con_excepcion


def del_lote(lote) -> DelLote:
    """Las del lote (o su pk), releído."""
    lote = Lote.objects.select_related("renglon").get(pk=vigente.pk_de(lote))
    presupuesto = _presupuesto_de(lote)
    niveles = vigente.etiquetas(presupuesto)
    suyas = list(ViviendaDelLote.objects.filter(lote=lote))
    return DelLote(
        lote=lote,
        retirado=not vigente.lotes(presupuesto, solo=[lote]),
        sin_niveles=not niveles,
        sin_partidas=_sin_partidas(presupuesto, niveles),
        niveles=[NivelDelLote(e, [v for v in suyas if v.etiqueta == e]) for e in niveles],
        fuera=[v for v in suyas if v.etiqueta not in niveles],
        cuantas=vigente.cuantas_viviendas([lote]),
    )


@transaction.atomic
def agregar(lote: Lote, etiqueta: str, orientacion: str) -> ViviendaDelLote:
    """Una vivienda más en un nivel del prototipo, solo en este lote."""
    lote, niveles = _para_ajustar(lote)
    if etiqueta not in niveles:
        raise ViviendasRechazadas(f"«{etiqueta}» no es un nivel del prototipo.")
    orientacion = _nueva_orientacion(lote, etiqueta, orientacion)
    vivienda = ViviendaDelLote.objects.create(lote=lote, etiqueta=etiqueta, orientacion=orientacion)
    _con_excepcion(lote)
    return vivienda


@transaction.atomic
def quitar(vivienda: ViviendaDelLote) -> None:
    """Quita la vivienda solo de su lote."""
    lote, _ = _para_ajustar(vivienda.lote_id)
    ViviendaDelLote.objects.filter(pk=vivienda.pk).delete()
    _con_excepcion(lote)


@transaction.atomic
def orientar(vivienda: ViviendaDelLote, orientacion: str) -> None:
    """Cambia la orientación de la vivienda solo en su lote."""
    lote, _ = _para_ajustar(vivienda.lote_id)
    vivienda = ViviendaDelLote.objects.get(pk=vivienda.pk)
    vivienda.orientacion = _nueva_orientacion(lote, vivienda.etiqueta, orientacion, vivienda)
    vivienda.save(update_fields=["orientacion"])
    _con_excepcion(lote)


@transaction.atomic
def volver_al_prototipo(lote: Lote) -> None:
    """Deshace las excepciones del lote: vuelve a tener las viviendas del prototipo."""
    lote, _ = _para_ajustar(lote)
    _replicar(_presupuesto_de(lote), [lote])
    lote.viviendas_con_excepcion = False
    lote.save(update_fields=["viviendas_con_excepcion"])


@transaction.atomic
def orientar_el_lote(lote: Lote, orientacion: str) -> None:
    """La orientación del lote de un prototipo sin niveles (el lote es la vivienda); vacía, sin
    capturar."""
    presupuesto, lote = _vigente_con_su_presupuesto(lote)
    if vigente.etiquetas(presupuesto):
        raise ViviendasRechazadas(
            f"«{presupuesto}» tiene niveles: las orientaciones son las de sus viviendas."
        )
    lote.orientacion = _que_quepa(_orientacion(orientacion))
    lote.save(update_fields=["orientacion"])


def _presupuesto_de(lote) -> Presupuesto:
    """El presupuesto de un lote (o de su pk)."""
    return Presupuesto.objects.get(renglones__lote=vigente.pk_de(lote))


def _para_ajustar(lote) -> tuple[Lote, list[str]]:
    """El lote (o su pk) releído con el presupuesto bloqueado, y los niveles del prototipo; o
    `ViviendasRechazadas` si está retirado o el prototipo no tiene niveles."""
    presupuesto, lote = _vigente_con_su_presupuesto(lote)
    return lote, _niveles(presupuesto)


def _vigente_con_su_presupuesto(lote) -> tuple[Presupuesto, Lote]:
    """El presupuesto del lote, bloqueado, y el lote (o su pk) releído; o `ViviendasRechazadas`
    si está retirado."""
    presupuesto = _bloquear(_presupuesto_de(lote))
    lote = Lote.objects.select_related("renglon").get(pk=vigente.pk_de(lote))
    if not vigente.lotes(presupuesto, solo=[lote]):
        raise ViviendasRechazadas(f"«{lote}» está retirado: no recibe viviendas.")
    return presupuesto, lote


def _con_excepcion(lote: Lote) -> None:
    if not lote.viviendas_con_excepcion:
        lote.viviendas_con_excepcion = True
        lote.save(update_fields=["viviendas_con_excepcion"])


def _nueva_orientacion(lote: Lote, etiqueta: str, texto: str, vivienda=None) -> str:
    """La orientación limpia, si cabe y no la tiene ya otra vivienda del nivel en el lote."""
    orientacion = _que_quepa(_orientacion(texto))
    if not orientacion:
        raise ViviendasRechazadas("Escribe la orientación de la vivienda.")
    otras = ViviendaDelLote.objects.filter(
        lote=lote, etiqueta=etiqueta, orientacion__iexact=orientacion
    )
    if vivienda is not None:
        otras = otras.exclude(pk=vivienda.pk)
    if otras.exists():
        raise ViviendasRechazadas(
            f"Ya hay una vivienda «{orientacion}» en {etiqueta} de «{lote}»: la orientación es "
            "única dentro del nivel."
        )
    return orientacion


def al_publicar(
    presupuesto: Presupuesto, lotes: Iterable[Lote], que_vuelven: Iterable[Lote] = ()
) -> list[Lote]:
    """Los lotes nuevos (de una versión o de otro nivel de lotificación) reciben la réplica del
    prototipo de hoy, y también los que la versión trae de vuelta (`que_vuelven`,
    `lotificacion.que_vuelven`) sin excepciones: un lote que vuelve es vigente (spec #203, ADR
    0012). Los que vuelven con excepciones conservan sus viviendas y su marca, como al guardar el
    prototipo (`guardar_prototipo`), y se devuelven, en su orden, para avisar de ellos. En un
    prototipo horizontal no hay réplica: el lote que vuelve conserva la orientación de su ficha, y
    no se devuelve ninguno, aunque traiga la marca de cuando el prototipo tenía niveles: ni «Por
    lote» ni su ficha lo dicen «con excepción»."""
    que_vuelven = list(que_vuelven)
    _replicar(
        presupuesto, [*lotes, *(lote for lote in que_vuelven if not lote.viviendas_con_excepcion)]
    )
    con_excepcion = [lote for lote in que_vuelven if lote.viviendas_con_excepcion]
    if con_excepcion and not vigente.etiquetas(presupuesto):
        return []
    return con_excepcion


def al_cambiar_los_niveles(
    presupuesto: Presupuesto, antes: list[str], quedan: Collection[str]
) -> str:
    """El aviso para quien, en Partidas de control, cambió los niveles del prototipo (las etiquetas
    de sus partidas), al guardarlas o al crear o quitar partidas: cuántas viviendas de sus lotes
    vigentes dejan de contar y por qué, o que cada lote cuenta ya como una. Con los primeros
    niveles, dice que falta decir cuántas hay solo si a alguno le faltan en el prototipo: uno que
    vuelve conserva las suyas. `antes` y `quedan`: sus niveles antes y después
    (`vigente.etiquetas`). Vacío si la cuenta (`vigente.cuantas_viviendas`) no cambia o solo sube
    por un nivel que vuelve, y sin lotes. No lee las partidas, y sin cambio de niveles no consulta
    nada."""
    if presupuesto.nivel_de_lotificacion is None or set(antes) == set(quedan):
        return ""
    lotes = vigente.lotes(presupuesto)
    # Las capturadas en cada nivel, cuenten o no: cambiar las partidas no las toca.
    de_cada_nivel = Counter(
        ViviendaDelLote.objects.filter(lote__in=lotes).values_list("etiqueta", flat=True)
    )

    def cuentan(niveles: Collection[str]) -> int:
        return sum(de_cada_nivel[n] for n in niveles) if niveles else len(lotes)

    contaban, cuentan_hoy = cuentan(antes), cuentan(quedan)
    if contaban == cuentan_hoy:
        return ""
    if not quedan:
        return (
            "El prototipo ya no tiene niveles: cada lote cuenta como una vivienda"
            f" ({cuentan_hoy} en total)."
        )
    if not antes:
        if cuentan_hoy > contaban:
            return ""
        con_viviendas = ViviendaDelPrototipo.objects.filter(presupuesto=presupuesto)
        falta = set(quedan) - set(con_viviendas.values_list("etiqueta", flat=True))
        return (
            f"{_dejan_de_contar(contaban - cuentan_hoy)}: el prototipo ya tiene niveles"
            f"{' y falta decir cuántas hay en cada uno' if falta else ''}."
        )
    se_van = [n for n in antes if n not in quedan and de_cada_nivel[n]]
    if not se_van:
        return ""
    *primeros, ultimo = se_van
    if primeros:
        cuales = f"los niveles {', '.join(primeros)} y {ultimo} ya no están"
    else:
        cuales = f"el nivel {ultimo} ya no está"
    return f"{_dejan_de_contar(cuentan(se_van))}: {cuales} en el prototipo."


def _dejan_de_contar(n: int) -> str:
    return "1 vivienda deja de contar" if n == 1 else f"{n} viviendas dejan de contar"


def _replicar(presupuesto: Presupuesto, lotes: list[Lote]) -> None:
    ViviendaDelLote.objects.filter(lote__in=lotes).delete()
    del_prototipo = list(ViviendaDelPrototipo.objects.filter(presupuesto=presupuesto))
    ViviendaDelLote.objects.bulk_create(
        ViviendaDelLote(lote=lote, etiqueta=fila.etiqueta, orientacion=fila.orientacion)
        for lote in lotes
        for fila in del_prototipo
    )


def _bloquear(presupuesto: Presupuesto) -> Presupuesto:
    return Presupuesto.objects.select_for_update(of=("self",)).get(pk=vigente.pk_de(presupuesto))


def _niveles(presupuesto: Presupuesto) -> list[str]:
    """Los niveles de un prototipo vertical, o `ViviendasRechazadas`."""
    if presupuesto.nivel_de_lotificacion is None:
        raise ViviendasRechazadas(f"«{presupuesto}» no tiene lotes: no tiene viviendas.")
    niveles = vigente.etiquetas(presupuesto)
    if not niveles:
        raise ViviendasRechazadas(
            f"«{presupuesto}» no tiene niveles: cada lote es una vivienda y su orientación se "
            "captura en la ficha del lote."
        )
    return niveles


def _orientacion(texto: str) -> str:
    return " ".join((texto or "").split())


def _que_quepa(orientacion: str) -> str:
    if len(orientacion) > _LARGO:
        raise ViviendasRechazadas(f"La orientación es demasiado larga (hasta {_LARGO} caracteres).")
    return orientacion


def _orientaciones(etiqueta: str, textos: Iterable[str], errores: list[str]) -> list[str]:
    """Las orientaciones de un nivel, sin espacios de más ni vacías; anota en `errores` las que
    no caben y las repetidas (sin distinguir mayúsculas) o, si son más de `POR_NIVEL`, solo eso,
    sin leer las demás."""
    escritas = list(islice(filter(None, map(_orientacion, textos)), POR_NIVEL + 1))
    if len(escritas) > POR_NIVEL:
        errores.append(
            f"{etiqueta} trae más de {POR_NIVEL} viviendas: un nivel lleva a lo más {POR_NIVEL}"
        )
        return []
    vistas: set[str] = set()
    limpias = []
    for orientacion in escritas:
        if len(orientacion) > _LARGO:
            errores.append(f"«{orientacion}» es demasiado larga (hasta {_LARGO} caracteres)")
        elif orientacion.casefold() in vistas:
            errores.append(
                f"Dos viviendas «{orientacion}» en {etiqueta}: la orientación es única dentro "
                "del nivel"
            )
        else:
            vistas.add(orientacion.casefold())
            limpias.append(orientacion)
    return limpias

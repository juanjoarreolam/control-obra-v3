"""Nivel de lotificación y lotes de un presupuesto (ADR 0009).

    propuesta(niveles)  -> el nivel que se propone al publicar la versión base (o None), sobre
                           los niveles del árbol (`versiones.Arbol.niveles`)
    nivel_que_propone(niveles) -> ese nivel como `NivelDelArbol`, con sus agrupadores y cuántos
                           son idénticos (o None): lo que guarda la revisión de un archivo
    lotificar(arbol, nivel) -> crea (y devuelve) los lotes que falten en una versión recién
                           publicada (su árbol)
    que_vuelven(presupuesto, arbol) -> los lotes retirados que esa versión trae de vuelta
    cambiar_nivel(quien, presupuesto, nivel)   -> rehace los lotes; rechazado por las causas de
                           `por_que_no_se_cambia`
    por_que_no_se_cambia(presupuesto) -> `CausasDelRechazo`: las partidas de control y los lotes
                           con algo cargado que hoy impiden cambiar el nivel (ninguna si se puede)
    usos(presupuesto)   -> {Lote: ["requisiciones", …]}: los lotes con algo cargado
    registrar_usos_de_lotes(nombre, fuente)    -> otra app declara qué lotes usa

Los lotes se leen con `presupuesto.vigente.lotes(presupuesto)`.

Las requisiciones viven en `compras`, que `presupuesto` no puede conocer (capas). Por eso cada
app que carga cosas a los lotes registra, en su `AppConfig.ready`, una fuente de usos
(`presupuesto.usos`): una función que recibe un QuerySet de `Lote` y devuelve los pk de los que
tienen algo cargado::

    def lotes_requisitados(lotes):
        return RenglonDeRequisicion.objects.filter(lote__in=lotes).values_list("lote", flat=True)

    registrar_usos_de_lotes("requisiciones", lotes_requisitados)

Los niveles salen del árbol en memoria (`Arbol.niveles`), el del archivo en revisión o el de la
versión vigente: la pantalla del nivel de lotificación no vuelve a leer el archivo. Comparan la
**firma** del subárbol de cada agrupador (lo que cuelga de él, sin su propio nombre ni IDs) con
la de sus hermanos, y se propone el nivel más alto del árbol (el `Nivel`
de Opus más bajo) con al menos dos agrupadores en el que el mayor grupo de hermanos idénticos
cubre más de la mitad del nivel. Así sale el nivel 2 en la vivienda de Arboleda (47 de 47),
ninguno en la urbanización y el 1 en Cumbres (15 de 16, con un lote distinto).
"""

from dataclasses import dataclass

from django.db import transaction
from django.utils.text import capfirst

from cuentas import historial
from presupuesto import versiones, vigente, viviendas
from presupuesto.models import (
    Lote,
    PartidaDeControl,
    Presupuesto,
)
from presupuesto.usos import FuentesDeUsos
from presupuesto.versiones import Arbol, NivelDelArbol


def propuesta(niveles: list[NivelDelArbol]) -> int | None:
    """El nivel en el que los hermanos son idénticos, o None si no hay (sin lotes)."""
    nivel = nivel_que_propone(niveles)
    return None if nivel is None else nivel.nivel


def nivel_que_propone(niveles: list[NivelDelArbol]) -> NivelDelArbol | None:
    """El nivel de `propuesta`, con sus agrupadores y cuántos son idénticos; None si no hay."""
    for nivel in niveles:
        if nivel.agrupadores >= 2 and nivel.identicos / nivel.agrupadores > 0.5:
            return nivel
    return None


def lotificar(arbol: Arbol, nivel: int | None) -> list[Lote]:
    """Hace lote cada agrupador del nivel de lotificación `nivel` en el árbol de una versión
    (`Arbol.lotes`) que todavía no lo sea, y devuelve los lotes nuevos.

    Los lotes se heredan por ID: uno que la versión ya no trae queda retirado, no se borra.
    """
    agrupadores = [n.renglon_id for n in arbol.lotes(nivel)]
    ya_son_lote = set(
        Lote.objects.filter(renglon__in=agrupadores).values_list("renglon_id", flat=True)
    )
    return Lote.objects.bulk_create(
        Lote(renglon_id=renglon_id) for renglon_id in agrupadores if renglon_id not in ya_son_lote
    )


def que_vuelven(presupuesto: Presupuesto, arbol: Arbol) -> list[Lote]:
    """Los lotes retirados de hoy que la versión nueva (`arbol`) trae de vuelta con sus mismos ID:
    su agrupador está en el árbol nuevo, en el nivel de lotificación. En el orden del árbol.

    Se lee con la versión que se va (`publicar`, antes de `lotificar` y de cambiar la vigente):
    después, los lotes nuevos contarían como retirados y los que vuelven ya no."""
    agrupadores = [n.renglon_id for n in arbol.lotes(presupuesto.nivel_de_lotificacion)]
    retirados = {
        lote.renglon_id: lote
        for lote in vigente.lotes_retirados(presupuesto).filter(renglon__in=agrupadores)
    }
    return [retirados[renglon_id] for renglon_id in agrupadores if renglon_id in retirados]


class CambioDeNivelRechazado(Exception):
    """No se puede cambiar el nivel de lotificación; el mensaje es para el administrador."""


_usos_de_lotes = FuentesDeUsos()
# Declara qué lotes tienen algo cargado, p. ej. `"requisiciones"`. `None` la quita.
registrar_usos_de_lotes = _usos_de_lotes.registrar


def usos(presupuesto: Presupuesto) -> dict[Lote, list[str]]:
    """Los lotes del presupuesto (vigentes o retirados) con algo cargado, y qué tienen."""
    return _usos_de_lotes.de(
        Lote.objects.filter(renglon__presupuesto=presupuesto)
        .select_related("renglon")
        .order_by("renglon__opus_id")
    )


# Qué hacer con las partidas de control: lo dicen igual el recuadro y el rechazo.
_QUITARLAS = "control de obra tiene que quitarlas antes."


@dataclass(frozen=True)
class CausasDelRechazo:
    """Por qué hoy no se puede cambiar el nivel de lotificación del presupuesto: cuántas partidas
    de control tiene y qué lotes (vigentes o retirados) tienen algo cargado (`usos`). Si no
    `impiden`, el nivel se puede cambiar. La página las pinta (`renglones`) y la operación
    rechaza con ellas (`rechazo`), así que no pueden decir cosas distintas."""

    presupuesto: Presupuesto
    partidas_de_control: int
    lotes_cargados: dict[Lote, list[str]]  # {lote: ["requisiciones", …]}, de `usos`

    @property
    def impiden(self) -> bool:
        return bool(self.partidas_de_control or self.lotes_cargados)

    def _partidas(self) -> str:
        n = self.partidas_de_control
        return f"{n} partida{'' if n == 1 else 's'} de control"

    def _lotes(self) -> list[str]:
        return [
            f"«{lote.nombre}» tiene {' y '.join(cargos)}"
            for lote, cargos in self.lotes_cargados.items()
        ]

    @property
    def renglones(self) -> list[str]:
        """Los renglones del recuadro «Hoy no se puede cambiar»: primero las partidas."""
        partidas = (
            [f"El presupuesto tiene {self._partidas()}: {_QUITARLAS}"]
            if self.partidas_de_control
            else []
        )
        return partidas + self._lotes()

    @property
    def rechazo(self) -> str:
        """El mensaje de `CambioDeNivelRechazado`: el de las partidas si las hay, aunque también
        haya lotes con algo cargado."""
        inicio = f"No se puede cambiar el nivel de lotificación de «{self.presupuesto}»: "
        if self.partidas_de_control:
            return f"{inicio}tiene {self._partidas()}. {capfirst(_QUITARLAS)}"
        return f"{inicio}{'; '.join(self._lotes())}."


def por_que_no_se_cambia(presupuesto: Presupuesto) -> CausasDelRechazo:
    """Las causas que hoy impiden cambiar el nivel de lotificación: las partidas de control del
    presupuesto y sus lotes, ni retirados, con algo cargado (`usos`)."""
    return CausasDelRechazo(
        presupuesto=presupuesto,
        partidas_de_control=PartidaDeControl.objects.filter(presupuesto=presupuesto).count(),
        lotes_cargados=usos(presupuesto),
    )


@transaction.atomic
def cambiar_nivel(quien, presupuesto: Presupuesto, nivel: int | None) -> None:
    """Cambia el nivel de lotificación sobre la versión vigente y rehace los lotes.

    Solo mientras el presupuesto no tenga partidas de control y ningún lote, ni retirado, tenga
    algo cargado (`por_que_no_se_cambia`); si no, `CambioDeNivelRechazado`, primero por las
    partidas. `None` deja el presupuesto sin lotes.
    """
    presupuesto = Presupuesto.objects.select_for_update(of=("self",)).get(pk=presupuesto.pk)
    anterior = presupuesto.nivel_de_lotificacion
    if nivel == anterior:
        return
    # Las partidas cuelgan de los lotes y la rama modelo es un lote: con otro nivel no
    # significan lo mismo. Control de obra las quita (las que no tengan requisiciones ni avance)
    # y las vuelve a elegir después del cambio. Lo cargado en un lote se perdería al rehacerlos.
    causas = por_que_no_se_cambia(presupuesto)
    if causas.impiden:
        raise CambioDeNivelRechazado(causas.rechazo)
    arbol = versiones.arbol_de(presupuesto.vigente)
    if nivel is not None and not arbol.lotes(nivel):
        raise CambioDeNivelRechazado(
            f"La versión vigente no tiene agrupadores en el nivel {nivel}."
        )
    Lote.objects.filter(renglon__presupuesto=presupuesto).delete()
    presupuesto.nivel_de_lotificacion = nivel
    presupuesto.save(update_fields=["nivel_de_lotificacion"])
    # Los lotes nuevos reciben las viviendas del prototipo (sin partidas no tiene niveles: no
    # cuentan hasta que control de obra vuelva a elegirlas con sus niveles).
    viviendas.al_publicar(presupuesto, lotificar(arbol, nivel))
    lotes = Lote.objects.filter(renglon__presupuesto=presupuesto).count()
    historial.registrar(
        quien,
        f"Cambió el nivel de lotificación de «{presupuesto}» de {_nombre_de_nivel(anterior)} "
        f"a {_nombre_de_nivel(nivel)} ({lotes} lotes).",
        detalle={"presupuesto": presupuesto.pk, "antes": anterior, "despues": nivel},
    )


def _nombre_de_nivel(nivel: int | None) -> str:
    return "sin lotes" if nivel is None else f"nivel {nivel}"

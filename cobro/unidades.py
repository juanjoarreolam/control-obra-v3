"""Las unidades de conteo terminadas de los conceptos del contrato (ADR 0006, 0011 y 0012).

    terminadas(contrato, al=None) -> [DelConcepto]  # los conceptos con posiciones ligadas, con
                                                    # sus unidades terminadas y las que no
    guardada(unidad_de_la_estimacion, partidas=()) -> Unidad
    cuentan_asi_hoy(guardadas) -> [UnidadEstimada]  # las que su concepto todavía cuenta así
    emitidas() -> QuerySet[UnidadEstimada]          # las de una estimación emitida (ADR 0022)

Una unidad cuenta cuando todas sus partidas ligadas tienen avance al 100 % en ese lote a la
fecha `al` (hoy si no se da; `avance.capturas.pasos`), por la fecha de la captura: lo capturado
el 16 cuenta desde el 16. No hay unidades parciales. Las partidas de un concepto en un lote son
las de sus posiciones ligadas que están hoy en ese lote (la regla de los porcentajes: lo
capturado en un lote que ya no es el de la partida no cuenta). Solo cuentan los lotes vigentes
del contrato.

- **Edificio**: el lote cuenta 1 si todas sus partidas ligadas están al 100 %.
- **Nivel**: cada nivel del prototipo (`vigente.etiquetas`) cuenta 1 si las partidas ligadas del
  lote con esa etiqueta están al 100 %. Las posiciones sin etiqueta no forman nivel: no cuentan y
  se avisan (`DelConcepto.sin_etiqueta`).
- **Vivienda**: un nivel completo cuenta tantas unidades como viviendas tenga en ese lote
  (`vigente.viviendas`); en un prototipo horizontal el lote completo es la vivienda.

Cada unidad lleva su identidad (lote, nivel y orientación) para que el borrador de estimación la
guarde como texto. Rebasar la cantidad contractual avisa (`DelConcepto.rebasa`), no bloquea.
Los conceptos sin posiciones ligadas se estiman a mano: aquí no salen.
"""

import datetime
from collections import defaultdict
from dataclasses import dataclass, field

from django.db.models import QuerySet
from django.utils import timezone

from avance import capturas
from cobro import contratos
from cobro.models import (
    ConceptoDelContrato,
    Contrato,
    EstadoDeEstimacion,
    PosicionLigada,
    UnidadDeConteo,
    UnidadEstimada,
)
from presupuesto import vigente
from presupuesto.models import Lote, PartidaDeControl

_COMPLETO = 100


@dataclass(frozen=True)
class Unidad:
    """Una unidad de conteo: el lote (edificio), el lote y un nivel, o una vivienda del nivel.
    Es la terminada de hoy y la que lleva una estimación al cliente (`cobro.estimaciones`), con
    lo que imprime su generador: manzana, lote o edificio, nivel y orientación."""

    lote: Lote
    etiqueta: str = ""
    orientacion: str = ""
    # Las partidas ligadas que la completan (sus fotos de avance son las del concepto); no son
    # parte de su identidad.
    partidas: tuple[PartidaDeControl, ...] = field(default=(), compare=False, repr=False)
    # El lote y la manzana como los imprime el generador. None: los de hoy; una unidad guardada
    # en una estimación trae los que tenía entonces.
    guardados: tuple[str, str] | None = field(default=None, compare=False, repr=False)

    @property
    def clave(self) -> tuple[int, str, str]:
        """Su identidad: lote, nivel y orientación."""
        return (self.lote.pk, self.etiqueta, self.orientacion)

    @property
    def texto(self) -> str:
        """Dónde está dentro del lote: «PB», «PB Norte» o, la de un edificio, «Lote completo»."""
        return " ".join(t for t in (self.etiqueta, self.orientacion) if t) or "Lote completo"

    @property
    def nombre_del_lote(self) -> str:
        return self.guardados[0] if self.guardados else self.lote.nombre

    @property
    def manzana(self) -> str:
        return self.guardados[1] if self.guardados else str(self.lote.manzana or "")

    def para_guardar(self) -> dict:
        """Su identidad como la guarda una estimación (`UnidadEstimada`, `UnidadExcluida`)."""
        return {
            "lote": self.lote,
            "nombre_del_lote": self.nombre_del_lote,
            "manzana": self.manzana,
            "etiqueta": self.etiqueta,
            "orientacion": self.orientacion,
        }


def guardada(unidad, partidas=()) -> Unidad:
    """La unidad que guardó una estimación (`UnidadEstimada` o `UnidadExcluida`), con su lote y
    su manzana como quedaron entonces."""
    return Unidad(
        unidad.lote,
        unidad.etiqueta,
        unidad.orientacion,
        tuple(partidas),
        (unidad.nombre_del_lote, unidad.manzana),
    )


def cuentan_asi_hoy(guardadas) -> list:
    """De las unidades que guardó una estimación (`UnidadEstimada` con su `concepto`), las que la
    unidad de conteo de su concepto cuenta hoy así. Se lee en su identidad: un edificio no lleva
    nivel ni orientación; un nivel, solo su etiqueta; una vivienda, su orientación, que puede
    faltarle en un lote horizontal, donde la vivienda es el lote completo."""
    guardadas = list(guardadas)
    por_preguntar = {
        u.lote_id
        for u in guardadas
        if u.concepto.unidad_de_conteo == UnidadDeConteo.VIVIENDA
        and not (u.etiqueta or u.orientacion)
    }
    horizontales = {
        pk
        for pk, suyas in vigente.viviendas(por_preguntar).items()
        if any(not v.etiqueta for v in suyas)
    }

    def cuenta(unidad) -> bool:
        como = unidad.concepto.unidad_de_conteo
        if unidad.orientacion:
            return como == UnidadDeConteo.VIVIENDA
        if unidad.etiqueta:
            return como == UnidadDeConteo.NIVEL
        return como == UnidadDeConteo.EDIFICIO or (
            como == UnidadDeConteo.VIVIENDA and unidad.lote_id in horizontales
        )

    return [u for u in guardadas if cuenta(u)]


def emitidas() -> QuerySet[UnidadEstimada]:
    """Las unidades en una estimación emitida: lo cobrado, que se queda como se cobró y en el
    contrato que lo cobró (ADR 0022). Una cancelada o una unidad excluida no cuentan."""
    return UnidadEstimada.objects.filter(estimacion__estado=EstadoDeEstimacion.EMITIDA)


@dataclass(frozen=True)
class DelConcepto:
    concepto: ConceptoDelContrato
    por_lote: list[tuple[Lote, list[Unidad]]]  # los lotes con unidades terminadas, en orden
    sin_etiqueta: list[str]  # las posiciones ligadas que no forman nivel (se avisan)
    # Las que cuenta hoy y alguna de sus partidas no está al 100 % (`cobro.estimaciones` lo avisa
    # de lo ya estimado).
    sin_terminar: list[Unidad]

    @property
    def unidades(self) -> list[Unidad]:
        return [unidad for _, suyas in self.por_lote for unidad in suyas]

    @property
    def terminadas(self) -> int:
        return len(self.unidades)

    @property
    def rebasa(self) -> bool:
        return self.terminadas > self.concepto.cantidad


def terminadas(contrato: Contrato, *, al: datetime.date | None = None) -> list[DelConcepto]:
    """Los conceptos del contrato con posiciones ligadas, en su orden, con sus unidades
    terminadas a la fecha `al` (hoy si no se da) lote por lote."""
    al = al or timezone.localdate()
    de_quien = dict(
        PosicionLigada.objects.filter(contrato=contrato).values_list("partida", "concepto")
    )
    conceptos = list(ConceptoDelContrato.objects.filter(pk__in=set(de_quien.values())))
    if not conceptos:
        return []
    unidad_de = {c.pk: c.unidad_de_conteo for c in conceptos}

    por_presupuesto: dict = defaultdict(list)
    for fila in contratos.lotes(contrato):
        if not fila.retirado:
            por_presupuesto[fila.presupuesto].append(fila.lote)
    lotes: list[Lote] = []
    niveles: dict[int, list[str]] = {}  # por pk del lote: los niveles de su prototipo
    ligadas: dict[tuple[int, int], list[PartidaDeControl]] = defaultdict(list)  # (concepto, lote)
    sin_etiqueta: dict[int, list[str]] = defaultdict(list)
    for presupuesto, suyos in por_presupuesto.items():
        del_prototipo = vigente.etiquetas(presupuesto)
        lotes += suyos
        niveles |= dict.fromkeys((lote.pk for lote in suyos), del_prototipo)
        en_el_contrato = {lote.pk for lote in suyos}
        for posicion in vigente.posiciones(presupuesto):
            concepto = de_quien.get(posicion.clave)
            if concepto is None:
                continue
            # Sin etiqueta no forma nivel (en horizontal, la vivienda es el lote completo).
            por_niveles = unidad_de[concepto] == UnidadDeConteo.NIVEL or (
                unidad_de[concepto] == UnidadDeConteo.VIVIENDA and del_prototipo
            )
            if por_niveles and not posicion.etiqueta:
                sin_etiqueta[concepto].append(posicion.nombre)
            for partida in posicion.partidas:
                if partida.lote_id in en_el_contrato:
                    ligadas[(concepto, partida.lote_id)].append(partida)

    pasos = capturas.pasos(
        [(p, p.lote_id) for partidas in ligadas.values() for p in partidas], al=al
    )
    por_vivienda = UnidadDeConteo.VIVIENDA in unidad_de.values()
    de_cada_lote = vigente.viviendas(lotes) if por_vivienda else {}

    def completas(partidas) -> bool:
        return all(pasos[(p.pk, p.lote_id)] == _COMPLETO for p in partidas)

    def de_un_lote(concepto: ConceptoDelContrato, lote: Lote) -> list[Unidad]:
        """Las unidades que el concepto cuenta hoy en el lote, terminadas o no: las que tienen
        alguna partida ligada."""
        partidas = tuple(ligadas.get((concepto.pk, lote.pk), []))
        unidad = concepto.unidad_de_conteo
        if not partidas:
            return []
        if unidad == UnidadDeConteo.EDIFICIO:
            return [Unidad(lote, partidas=partidas)]
        if unidad == UnidadDeConteo.VIVIENDA and not niveles[lote.pk]:
            # Horizontal: el lote completo es la vivienda.
            return [
                Unidad(lote, v.etiqueta, v.orientacion, partidas)
                for v in de_cada_lote.get(lote.pk, [])
            ]
        del_nivel = {
            etiqueta: tuple(p for p in partidas if p.etiqueta == etiqueta)
            for etiqueta in niveles[lote.pk]
        }
        if unidad == UnidadDeConteo.NIVEL:
            return [Unidad(lote, e, partidas=suyas) for e, suyas in del_nivel.items() if suyas]
        return [
            Unidad(lote, v.etiqueta, v.orientacion, del_nivel[v.etiqueta])
            for v in de_cada_lote.get(lote.pk, [])
            if del_nivel.get(v.etiqueta)
        ]

    resultado = []
    for concepto in conceptos:
        por_lote, sin_terminar = [], []
        for lote in lotes:
            suyas = de_un_lote(concepto, lote)
            hechas = [u for u in suyas if completas(u.partidas)]
            if hechas:
                por_lote.append((lote, hechas))
            sin_terminar += [u for u in suyas if u not in hechas]
        resultado.append(
            DelConcepto(concepto, por_lote, sin_etiqueta.get(concepto.pk, []), sin_terminar)
        )
    return resultado

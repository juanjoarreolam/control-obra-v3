"""La requisición leída por insumo (spec #621): cada insumo una vez, con su total, sus lotes y sus
partidas ya sumados y ordenados. No guarda nada ni pregunta por permisos: recibe los renglones
y la pantalla lo pinta.

- `por_insumo(renglones, marcados=, existencias=) -> list[DeInsumo]`: los insumos por clave. Cada
  uno con sus `lotes` (`EnLote`, en el orden de los lotes del árbol) y sus `partidas`
  (`EnPartida`, en el orden del árbol), el orden de las bandas de hoy
  (`presupuesto.por_partida`): la partida retirada al final, rotulada «· retirada», y el lote
  retirado al final de los de su presupuesto, «· retirado».
- Una partida es su posición: «Muros» en siete lotes es una.
- Los renglones sin lote van en un `EnLote` por presupuesto, en el lugar de su presupuesto: en
  un presupuesto sin lotes, con el nombre del presupuesto; en uno con lotes (lo cargado a una
  partida que una versión dejó fuera de ellos), «Fuera de los lotes»
  (`ficha_del_lote.FUERA_DE_LOS_LOTES`), al final de su presupuesto, después de todos sus
  lotes, también de los retirados (ADR 0027): así se surte después de ellos.
- Los totales van en la unidad de los renglones del insumo si todos traen la misma unidad de
  compra (el nombre y el factor, `almacen.unidades.Unidad.es_la_misma`) y, si no, en la de Opus
  (`DeInsumo.unidad`): dos kilos de distinto factor suman en la de Opus. Igual lo que propuso el
  programa (`DeInsumo.propuesto`).
- Los totales del insumo, del lote, de la partida y del agrupador cuentan lo vivo (`VIVOS`: por
  pedir y pedido); lo cancelado y lo rechazado se cuenta en su estado, sin sumar. Un insumo con
  todo cancelado o rechazado sigue, en cero.
- El estado de la enviada (spec #623): `DeInsumo.renglones_por_pedir`, cuántos de sus renglones
  siguen por pedir, y `estados` del insumo y de cada lote, cuántos renglones hay en cada estado,
  con su texto en plural cuando toca («1 por pedir», «2 cancelados»); y `por_tomar` y `en_parte`,
  cuántos toman «Rechazar lo por pedir» y «Cancelar lo por pedir» del insumo
  (`RenglonDeRequisicion.sin_nada_pedido`) y cuántos pedidos en parte, que no.
- «Por agrupador» (`agrupadores` del insumo o de un lote): sus partidas sumadas por su agrupador,
  lo que va antes de «›» en su nombre (`PartidaDeControl.partes_del_nombre`); la partida que es
  agrupador es su propio agrupador.
- Las marcas (`Marcas`) del insumo y de cada lote: si alguno de sus renglones rebasa el saldo
  (`RenglonDeRequisicion.dice_que_rebasa`: sin enviar, lo que rebasa hoy; enviado, lo que
  registró al enviarse) y si alguno lo marca la revisión de la propuesta (`marcados`).
- `DeInsumo.en_el_almacen_comun`: con `existencias` (`propuestas.existencia_sin_restar`), cuánto
  hay del insumo en el almacén común, en unidad de Opus.
- `lugar_en_el_arbol(renglones)`: el lugar de cada renglón en el orden del árbol, el lote y luego
  la partida (`LugarEnElArbol`), con la clave y el nombre de su lote y de su partida como aquí;
  con él `compras.insumo_del_pedido` ordena el reparto y lee el insumo del pedido por lote y
  partida.
- `elegir(insumos, insumo=, lote=)`: el insumo y el lote que pide la dirección; lo que no exista
  (un insumo que ya no está, un lote sin renglones de ese insumo) cae en el primer insumo por
  clave y en «Todos los lotes» (lote None).

`renglones` trae lo de `vigente.para_nombrar(partida="partida", lote="lote")` y el insumo, como
la consulta de la pantalla: aparte, las de `por_partida_y_lote` (unas cuantas por presupuesto) y
una para el lugar de los lotes, no una por renglón.
"""

from dataclasses import dataclass, replace
from decimal import Decimal

from almacen.unidades import en_una_sola
from compras.models import VIVOS, EstadoDeRenglon
from presupuesto import tipo_de_presupuesto, vigente
from presupuesto.ficha_del_lote import FUERA_DE_LOS_LOTES
from presupuesto.por_partida import RETIRADA, por_partida_y_lote

CERO = Decimal(0)


@dataclass(frozen=True)
class EnEstado:
    """Cuántos renglones hay en un estado (`valor`, el de `EstadoDeRenglon`), con su `texto`:
    «1 por pedir», «2 cancelados»."""

    valor: str
    texto: str


# El texto de cada estado en singular y en plural. Se leen en el orden de `EstadoDeRenglon`: un
# estado nuevo sin su texto aquí falla (KeyError) en vez de dejar sus renglones fuera de la cuenta.
_TEXTOS = {
    EstadoDeRenglon.POR_PEDIR: ("por pedir", "por pedir"),
    EstadoDeRenglon.PEDIDO: ("pedido", "pedidos"),
    EstadoDeRenglon.CANCELADO: ("cancelado", "cancelados"),
    EstadoDeRenglon.RECHAZADO: ("rechazado", "rechazados"),
}


def _estados(renglones) -> list[EnEstado]:
    """Los estados que tienen renglones, cada uno con cuántos."""
    estados = []
    for valor in EstadoDeRenglon:
        uno, varios = _TEXTOS[valor]
        cuantos = sum(1 for r in renglones if r.estado == valor)
        if cuantos:
            estados.append(EnEstado(valor, f"{cuantos} {uno if cuantos == 1 else varios}"))
    return estados


@dataclass(frozen=True)
class EnPartida:
    """Una partida (su posición) con lo del insumo en ella: en todos los lotes del insumo
    (`DeInsumo.partidas`) o en uno (`EnLote.partidas`). `lotes`: en cuántos está.

    Su nombre en dos partes (`PartidaDeControl.partes_del_nombre`): `agrupador`, lo que va antes
    de «›» (vacío si no lleva), y `propio`, lo demás, con su «· retirada»."""

    clave: tuple
    nombre: str
    total: Decimal
    lotes: int
    renglones: list
    agrupador: str = ""
    propio: str = ""

    @property
    def su_agrupador(self) -> str:
        """El de «Por agrupador»: la partida que es agrupador es su propio agrupador."""
        return self.agrupador or self.propio.removesuffix(RETIRADA)


@dataclass(frozen=True)
class Agrupador:
    """Las partidas de un agrupador (por su nombre), sumadas, en el orden del árbol."""

    nombre: str
    total: Decimal
    partidas: list[EnPartida]


def _por_agrupador(partidas: list[EnPartida]) -> list[Agrupador]:
    suyas: dict[str, list[EnPartida]] = {}
    for partida in partidas:
        suyas.setdefault(partida.su_agrupador, []).append(partida)
    return [
        Agrupador(nombre, sum((p.total for p in de_el), CERO), de_el)
        for nombre, de_el in suyas.items()
    ]


@dataclass(frozen=True)
class EnLote:
    """Un lote (o lo sin lote de un presupuesto) con lo del insumo en él, por partida, en el
    orden del árbol. `clave`: la que va en la dirección."""

    clave: str
    nombre: str
    total: Decimal
    partidas: list[EnPartida]
    marcas: "Marcas"

    @property
    def renglones(self) -> list:
        return [renglon for partida in self.partidas for renglon in partida.renglones]

    @property
    def agrupadores(self) -> list[Agrupador]:
        return _por_agrupador(self.partidas)

    @property
    def estados(self) -> list[EnEstado]:
        return _estados(self.renglones)

    # Para pintarlo con la banda de grupo (`templates/_banda_de_grupo.html`): su nombre y cuántos
    # renglones lleva.
    @property
    def etiqueta(self) -> str:
        return self.nombre

    @property
    def cuenta(self) -> int:
        return len(self.renglones)


@dataclass(frozen=True)
class Marcas:
    """Lo que dicen sus renglones: `rebasa`, si alguno dice «Rebasa el saldo por…»
    (`RenglonDeRequisicion.dice_que_rebasa`): sin enviar, si hoy rebasa el saldo por requisitar
    (`requisiciones.lo_que_rebasa`), aunque no guarde motivo, y no por guardarlo; enviado, si
    registró exceso al enviarse. `programa_cambio`, si alguno va marcado por la revisión de la
    propuesta (`propuestas.revision`)."""

    rebasa: bool
    programa_cambio: bool

    @classmethod
    def de(cls, renglones, marcados) -> "Marcas":
        return cls(
            any(r.dice_que_rebasa for r in renglones), any(r.pk in marcados for r in renglones)
        )


@dataclass(frozen=True)
class DeInsumo:
    """`propuesto`: lo que propuso el programa en sus renglones, en `unidad`; None si ninguno es
    propuesto (un borrador, o solo lo agregado a mano). `en_el_almacen_comun`: lo que hay en el
    almacén que la obra comparte, en unidad de Opus, si la propuesta no lo restó; si no, None."""

    insumo: object
    unidad: str
    total: Decimal
    renglones: list
    lotes: list[EnLote]
    partidas: list[EnPartida]
    marcas: Marcas
    propuesto: Decimal | None
    en_el_almacen_comun: Decimal | None = None

    def lote(self, clave: str | None) -> EnLote | None:
        return next((lote for lote in self.lotes if lote.clave == clave), None)

    @property
    def agrupadores(self) -> list[Agrupador]:
        return _por_agrupador(self.partidas)

    @property
    def renglones_por_pedir(self) -> int:
        """Cuántos de sus renglones siguen por pedir (también el pedido en parte)."""
        return sum(1 for r in self.renglones if r.estado == EstadoDeRenglon.POR_PEDIR)

    @property
    def estados(self) -> list[EnEstado]:
        return _estados(self.renglones)

    @property
    def por_tomar(self) -> int:
        """Cuántos toman «Rechazar lo por pedir» y «Cancelar lo por pedir» del insumo
        (`requisiciones.por_tomar`): los por pedir de los que nada se ha pedido."""
        return sum(1 for r in self.renglones if r.sin_nada_pedido)

    @property
    def en_parte(self) -> int:
        """Cuántos de sus renglones por pedir ya están pedidos en parte: esos no se toman."""
        return sum(1 for r in self.renglones if r.pedido_en_parte)


def por_insumo(
    renglones, *, marcados=frozenset(), existencias: dict[int, Decimal] | None = None
) -> list[DeInsumo]:
    """`marcados`: los pk de los renglones que marca la revisión de la propuesta. `existencias`: las
    del almacén común por pk del insumo, si la propuesta no las restó
    (`propuestas.existencia_sin_restar`); el insumo que no sale no tiene."""
    renglones = list(renglones)
    if not renglones:
        return []
    partida_de, lote_de = _lugares(renglones)

    def en_orden(r):
        return (partida_de[r.pk][0], lote_de[r.pk][0], r.pk)

    por_su_insumo: dict[int, list] = {}
    for renglon in sorted(renglones, key=en_orden):
        por_su_insumo.setdefault(renglon.insumo_id, []).append(renglon)
    insumos = [_de_insumo(suyos, partida_de, lote_de, marcados) for suyos in por_su_insumo.values()]
    if existencias is not None:
        insumos = [
            replace(d, en_el_almacen_comun=existencias.get(d.insumo.pk, CERO)) for d in insumos
        ]
    return sorted(insumos, key=lambda d: d.insumo.clave)


def elegir(
    insumos: list[DeInsumo], *, insumo: str | None, lote: str | None
) -> tuple[DeInsumo | None, EnLote | None]:
    """El insumo (por su pk, como texto) y el lote (por su `EnLote.clave`) de la dirección."""
    if not insumos:
        return None, None
    elegido = next((d for d in insumos if str(d.insumo.pk) == insumo), insumos[0])
    return elegido, elegido.lote(lote)


def clave_del_lote(renglon) -> str:
    """La `EnLote.clave` del lote del renglón: la que va en la dirección para volver a él."""
    if renglon.lote_id is None:
        return f"presupuesto-{renglon.partida.presupuesto_id}"
    return str(renglon.lote_id)


@dataclass(frozen=True)
class LugarEnElArbol:
    """El lugar de un renglón de requisición en el árbol: `orden`, el de su lote (presupuesto por
    presupuesto, el retirado al final de los de su presupuesto y, después de todos, lo de fuera de
    los lotes) y, en él, el de su partida. Con lo que nombra su lote y su partida como
    `por_insumo`: la clave y el nombre del lote (los de `EnLote`) y la clave de la partida (su
    posición, con la retirada aparte) con su nombre en dos partes (los de `EnPartida`)."""

    orden: tuple
    clave_del_lote: str
    nombre_del_lote: str
    clave_de_la_partida: tuple
    agrupador: str
    propio: str


def lugar_en_el_arbol(renglones) -> dict[int, LugarEnElArbol]:
    """De cada renglón de requisición (por su pk), su lugar en el árbol (`LugarEnElArbol`).
    Ordenar por su `orden` pone el lote primero y luego el concepto, al revés que la lista de
    `por_insumo` (partida y luego lote). Las mismas consultas que `por_insumo`."""
    renglones = list(renglones)
    if not renglones:
        return {}
    partida_de, lote_de = _lugares(renglones)

    def lugar(r) -> LugarEnElArbol:
        orden_del_lote, clave_del_lote, nombre_del_lote = lote_de[r.pk]
        orden_de_la_partida, clave_de_la_partida, _ = partida_de[r.pk]
        return LugarEnElArbol(
            (orden_del_lote, orden_de_la_partida),
            clave_del_lote,
            nombre_del_lote,
            clave_de_la_partida,
            *_en_dos(r.partida, retirada=_es_retirada(clave_de_la_partida)),
        )

    return {r.pk: lugar(r) for r in renglones}


def _de_insumo(renglones, partida_de, lote_de, marcados) -> DeInsumo:
    insumo = renglones[0].insumo
    misma = en_una_sola(r.su_unidad for r in renglones)
    unidad = renglones[0].unidad if misma else insumo.unidad

    def suma(suyos) -> Decimal:
        """Lo vivo: lo cancelado y lo rechazado no suman."""
        vivos = (r for r in suyos if r.estado in VIVOS)
        return sum((r.cantidad if misma else r.cantidad_en_opus for r in vivos), CERO)

    propuestos = [r for r in renglones if r.es_propuesto]
    propuesto = (
        sum(
            (r.propuesta_en_su_unidad if misma else r.cantidad_propuesta for r in propuestos),
            CERO,
        )
        if propuestos
        else None
    )

    def partidas(suyos) -> list[EnPartida]:
        """Las de esos renglones (ya en el orden del árbol), cada una con los suyos."""
        por_partida: dict[tuple, list] = {}
        for renglon in suyos:
            por_partida.setdefault(partida_de[renglon.pk][1], []).append(renglon)
        return [
            EnPartida(
                clave,
                partida_de[de_ella[0].pk][2],
                suma(de_ella),
                len({lote_de[r.pk][1] for r in de_ella}),
                de_ella,
                *_en_dos(de_ella[0].partida, retirada=_es_retirada(clave)),
            )
            for clave, de_ella in por_partida.items()
        ]

    por_lote: dict[str, list] = {}
    for renglon in sorted(renglones, key=lambda r: lote_de[r.pk][0]):
        por_lote.setdefault(lote_de[renglon.pk][1], []).append(renglon)
    return DeInsumo(
        insumo=insumo,
        unidad=unidad,
        total=suma(renglones),
        renglones=renglones,
        lotes=[
            EnLote(
                clave,
                lote_de[suyos[0].pk][2],
                suma(suyos),
                partidas(suyos),
                Marcas.de(suyos, marcados),
            )
            for clave, suyos in por_lote.items()
        ],
        partidas=partidas(renglones),
        marcas=Marcas.de(renglones, marcados),
        propuesto=propuesto,
    )


def _es_retirada(clave_de_la_partida: tuple) -> bool:
    """¿Es la clave de una partida retirada? Las agrupa así `presupuesto.por_partida`:
    `("retirada", pk)`, aparte de las vigentes, que van por posición."""
    return clave_de_la_partida[0] == "retirada"


def _en_dos(partida, *, retirada: bool) -> tuple[str, str]:
    """(agrupador, propio) de la partida; lo propio de la retirada, rotulado como su etiqueta."""
    agrupador, propio = partida.partes_del_nombre
    return agrupador, f"{propio}{RETIRADA if retirada else ''}"


def _nombre_sin_lote(presupuesto) -> str:
    """El de lo que va sin lote: fuera de los lotes en un presupuesto con lotes (la partida que
    una versión dejó arriba de ellos) y, sin lotes, el presupuesto. Se decide por el renglón y su
    presupuesto, no por el lote de hoy de la partida: una versión pudo regresarla a un lote."""
    if presupuesto.nivel_de_lotificacion is None:
        return presupuesto.nombre
    return FUERA_DE_LOS_LOTES


def _sin_lote(suyo, presupuesto) -> tuple:
    """El lugar de lo que va sin lote: en un presupuesto con lotes (fuera de los lotes), al final
    del suyo, después de los vigentes (`(suyo, 0, …)`) y de los retirados (`(suyo, 1, …)`); sin
    lotes, el del presupuesto, el único que hay en él. Como su nombre, por el renglón y su
    presupuesto, no por el lote de hoy de la partida."""
    if presupuesto.nivel_de_lotificacion is None:
        return (suyo,)
    return (suyo, 2)


def _lugares(renglones) -> tuple[dict, dict]:
    """De cada renglón (por su pk): (lugar, clave, nombre) de su partida y de su lote."""
    partida_de, nombre_del_lote = {}, {}
    # El lote retirado, donde salió primero en las bandas, que lo ponen tras los vigentes de su
    # partida y en el orden de `vigente.lotes_retirados`.
    en_las_bandas: dict[int, int] = {}
    for lugar, grupo in enumerate(por_partida_y_lote(renglones)):
        for renglon in grupo.filas:
            partida_de[renglon.pk] = (lugar, grupo.clave, grupo.etiqueta)
        for sub in grupo.subgrupos:
            en_las_bandas.setdefault(sub.clave, len(en_las_bandas))
            for renglon in sub.filas:
                nombre_del_lote[renglon.pk] = sub.etiqueta

    presupuesto = tipo_de_presupuesto.lugares(r.partida.presupuesto for r in renglones)
    en_el_arbol = vigente.lugares_de_los_lotes({r.lote_id for r in renglones if r.lote_id})

    def del_lote(r) -> tuple:
        suyo = presupuesto[r.partida.presupuesto_id]
        if r.lote_id is None:
            del_renglon = r.partida.presupuesto
            return _sin_lote(suyo, del_renglon), clave_del_lote(r), _nombre_sin_lote(del_renglon)
        if r.lote_id in en_el_arbol:
            lugar = (suyo, 0, en_el_arbol[r.lote_id][1])
        else:  # retirado: `lugares_de_los_lotes` no lo trae
            lugar = (suyo, 1, en_las_bandas[r.lote_id])
        return lugar, clave_del_lote(r), nombre_del_lote[r.pk]

    return partida_de, {r.pk: del_lote(r) for r in renglones}

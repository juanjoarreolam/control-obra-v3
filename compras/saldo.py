"""Saldo por requisitar: lo que falta por requisitar de cada insumo en cada partida de control.

    saldo por requisitar = explosión de la partida (en su lote) - descuentos, en unidad de Opus

Es el único lugar donde se calcula. Los **descuentos** son las fuentes de `DESCUENTOS`, cada una
con su nombre: «requisiciones» (renglones por pedir o pedidos de requisiciones ya enviadas) y
«compras previas» (lo comprado antes de la fecha de corte con partida de control). Para sumar
otra, agrega una función con la misma firma:

    def fuente(partidas: list[PartidaDeControl], borrador) -> dict[Clave, Decimal]
    DESCUENTOS["nombre"] = fuente

**Saldo de la obra por insumo** (`de_la_obra`): explosión de las raíces de los presupuestos
vigentes - lo requisitado en toda la obra - todas las compras previas (con o sin partida). La
requisición lo muestra cuando el insumo tiene compras previas sin partida, que no descuentan de
ninguna partida. Sus fuentes están en `DESCUENTOS_DE_LA_OBRA` (por obra, por pk del insumo).

`Saldo.descuentos` conserva cada fuente por separado para mostrarla.

**Lo que se lee** (`lectura`) de lo que le queda a un insumo en varias partidas de control (cada
una en su lote), o en la obra: la cifra y si está agotado, con el umbral de la captura (0.0001). En
una unidad de compra (`se_lee_en`), lo que suman las partes del «Máx» de cada lote en ella.

Solo cuentan los insumos requisitables (`compras.models.es_requisitable`); un insumo fuera de la
explosión de la partida tiene explosión cero, y si algo lo descuenta, saldo negativo.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Q, Sum

from almacen import topes
from almacen.unidades import Unidad
from compras.models import (
    DECIMALES_DE_LA_CAPTURA,
    SIN_ENVIAR,
    VIVOS,
    CompraPrevia,
    RenglonDeRequisicion,
    como_se_lee,
    es_requisitable,
    se_puede_pedir,
)
from presupuesto import vigente
from presupuesto.models import Insumo, PartidaDeControl

Clave = tuple[int, int]  # (pk de la partida de control, pk del insumo)
Descuento = Callable[[list[PartidaDeControl], object], Mapping[Clave, Decimal]]

CERO = Decimal(0)


@dataclass(frozen=True)
class Saldo:
    explosion: Decimal
    descuentos: Mapping[str, Decimal] = field(default_factory=dict)

    @property
    def descontado(self) -> Decimal:
        return sum(self.descuentos.values(), CERO)

    @property
    def por_requisitar(self) -> Decimal:
        """Puede ser negativo: rebasarlo se permite con motivo."""
        return self.explosion - self.descontado

    @property
    def leido(self) -> "Lectura":
        """Lo que se lee de este saldo solo (`lectura` de uno), como el de la obra: la cifra y si
        está agotado."""
        return lectura([self.por_requisitar])


def requisitado(partidas: list[PartidaDeControl], borrador=None) -> dict[Clave, Decimal]:
    """Lo requisitado en esas partidas: renglones por pedir o pedidos de requisiciones enviadas
    (en cualquier estado después del borrador), más los del `borrador` que se está armando (un
    borrador o una propuesta).

    Los borradores de los demás y las propuestas sin enviar no cuentan (`SIN_ENVIAR`).
    """
    enviadas = ~Q(requisicion__estado__in=SIN_ENVIAR)
    if borrador is not None:
        enviadas |= Q(requisicion=borrador)
    renglones = RenglonDeRequisicion.objects.filter(
        enviadas, partida__in=partidas, estado__in=VIVOS
    )
    sumas = renglones.values("partida", "insumo").annotate(total=Sum("cantidad_en_opus"))
    return {(s["partida"], s["insumo"]): s["total"] for s in sumas}


def comprado_antes(partidas: list[PartidaDeControl], borrador=None) -> dict[Clave, Decimal]:
    """Las compras previas a la fecha de corte cargadas a esas partidas (#43)."""
    compras = CompraPrevia.objects.filter(partida__in=partidas)
    sumas = compras.values("partida", "insumo").annotate(total=Sum("cantidad_en_opus"))
    return {(s["partida"], s["insumo"]): s["total"] for s in sumas}


DESCUENTOS: dict[str, Descuento] = {
    "requisiciones": requisitado,
    "compras previas": comprado_antes,
}


def saldos(partidas: Iterable[PartidaDeControl], *, borrador=None) -> dict[Clave, Saldo]:
    """El saldo de cada insumo requisitable en las `partidas` que están en el presupuesto
    vigente (pueden ser de varios presupuestos de la obra), más los insumos que algo descuenta
    aunque no estén en la explosión.

    `borrador`: la requisición que se está armando; sus renglones también descuentan.
    """
    explosiones = vigente.explosion_por_partida(partidas)
    elegidas = list(explosiones)
    explosion: dict[Clave, Decimal] = {}
    for partida, insumos in explosiones.items():
        for explotado in insumos:
            if explotado.cantidad is not None and es_requisitable(explotado.insumo):
                explosion[(partida.pk, explotado.insumo.pk)] = explotado.cantidad
    descuentos = {nombre: fuente(elegidas, borrador) for nombre, fuente in DESCUENTOS.items()}
    claves = set(explosion).union(*descuentos.values())
    return {
        clave: Saldo(
            explosion.get(clave, CERO),
            {nombre: d[clave] for nombre, d in descuentos.items() if clave in d},
        )
        for clave in claves
    }


def de(partida: PartidaDeControl, insumo: Insumo, *, borrador=None) -> Saldo:
    """El saldo de un insumo en una partida de control."""
    todos = saldos([partida], borrador=borrador)
    return todos.get((partida.pk, insumo.pk), Saldo(CERO))


def sumados_por_insumo(de_cada_partida: Mapping[Clave, Saldo]) -> dict[int, Saldo]:
    """Lo que dio `saldos`, sumado por pk del insumo: para quien también necesita el de cada
    partida y no quiere leer la explosión dos veces."""
    sumados: dict[int, Saldo] = {}
    for (_, insumo), uno in de_cada_partida.items():
        sumados[insumo] = sumar(sumados[insumo], uno) if insumo in sumados else uno
    return sumados


def sumar(a: Saldo, b: Saldo) -> Saldo:
    descuentos = dict(a.descuentos)
    for nombre, valor in b.descuentos.items():
        descuentos[nombre] = descuentos.get(nombre, CERO) + valor
    return Saldo(a.explosion + b.explosion, descuentos)


@dataclass(frozen=True)
class Lectura:
    """Lo que se lee de lo que le queda a un insumo (`se_lee`, en la de Opus) y si está agotado."""

    se_lee: Decimal
    agotado: bool


def lectura(quedan: Iterable[Decimal]) -> Lectura:
    """Lo que se lee de lo que le queda a un insumo en cada partida de control (cada una en su
    lote), en la de Opus. Lo que a una partida le queda a menos de 0.0001 de cero, de un lado o
    del otro, cuenta 0 (`como_se_lee`): un resto no se suma con los de otros lotes (#689). La
    cifra es la suma, leída como un solo saldo: a menos de 0.0001 de cero, «0», porque un rebase
    grande puede anular casi todo el saldo de otro lote (-2.00003 y 2). Agotado si la suma no
    llega a 0.0001 (`se_puede_pedir`). Lo rebasado desde 0.0001 resta (-0.0001 exacto incluido).

    Con un solo saldo, el de la obra, es la regla del paso 1 de «Agregar por insumo» (#740)."""
    suma = sum((como_se_lee(queda) for queda in quedan), CERO)
    return Lectura(como_se_lee(suma), not se_puede_pedir(suma))


def se_lee_en(unidad: Unidad, quedan: list[Decimal]) -> Decimal:
    """Lo que se lee en una unidad de compra (`unidad`) de lo que le queda a un insumo en cada
    partida de control (`quedan`, cada una en su lote, en la de Opus): lo que suman las partes del
    «Máx» de cada lote en ella (`almacen.topes.maximo_en`, hacia abajo a los decimales de la
    captura: 0.00004 bulto son 0.002 kilo), y lo rebasado de cada lote desde 0.0001 resta,
    convertido sin redondear; un rebase menor cuenta 0, como en `lectura`. La suma se lee hacia
    abajo a los decimales de la captura y queda bajo cero solo si en la de Opus se lee bajo cero
    (`lectura`): lo que ahí se lee «0» no es «-0.0001 caja» (#740)."""
    partes = topes.maximo_en(unidad, quedan, decimales=DECIMALES_DE_LA_CAPTURA).sin_motivo
    rebasado = sum((queda for queda in quedan if como_se_lee(queda) < 0), CERO)
    # Las partes ya van en los decimales de la captura: bajar lo rebasado es bajar la suma.
    suma = partes + unidad.tope_desde_opus(rebasado, DECIMALES_DE_LA_CAPTURA)
    if lectura(quedan).se_lee < 0:
        return suma
    return max(suma, CERO)


# Saldo de la obra por insumo: lo que muestra la requisición cuando hay compras previas sin
# partida de control (que no descuentan de ninguna partida).

DescuentoDeLaObra = Callable[[object, object], Mapping[int, Decimal]]


def requisitado_en_la_obra(obra, borrador=None) -> dict[int, Decimal]:
    """Como `requisitado`, en todas las partidas de la obra, por pk del insumo."""
    enviadas = ~Q(requisicion__estado__in=SIN_ENVIAR)
    if borrador is not None:
        enviadas |= Q(requisicion=borrador)
    renglones = RenglonDeRequisicion.objects.filter(
        enviadas, requisicion__obra=obra, estado__in=VIVOS
    )
    sumas = renglones.values("insumo").annotate(total=Sum("cantidad_en_opus"))
    return {s["insumo"]: s["total"] for s in sumas}


def comprado_antes_en_la_obra(obra, borrador=None) -> dict[int, Decimal]:
    """Todas las compras previas de la obra, con partida de control o sin ella."""
    sumas = (
        CompraPrevia.objects.filter(obra=obra)
        .values("insumo")
        .annotate(total=Sum("cantidad_en_opus"))
    )
    return {s["insumo"]: s["total"] for s in sumas}


DESCUENTOS_DE_LA_OBRA: dict[str, DescuentoDeLaObra] = {
    "requisiciones": requisitado_en_la_obra,
    "compras previas": comprado_antes_en_la_obra,
}


def de_la_obra(obra, *, borrador=None) -> dict[int, Saldo]:
    """El saldo de la obra por insumo requisitable, por pk del insumo:

        explosión total (de las raíces de los presupuestos vigentes) - requisitado - compras previas

    Más los insumos que algo descuenta aunque no estén en ninguna explosión (saldo negativo).
    """
    explosion: dict[int, Decimal] = {}
    for presupuesto in vigente.presupuestos(obra):
        for explotado in vigente.explosion_del_presupuesto(presupuesto):
            if explotado.cantidad is not None and es_requisitable(explotado.insumo):
                pk = explotado.insumo.pk
                explosion[pk] = explosion.get(pk, CERO) + explotado.cantidad
    descuentos = {
        nombre: fuente(obra, borrador) for nombre, fuente in DESCUENTOS_DE_LA_OBRA.items()
    }
    insumos = set(explosion).union(*descuentos.values())
    return {
        pk: Saldo(
            explosion.get(pk, CERO),
            {nombre: d[pk] for nombre, d in descuentos.items() if pk in d},
        )
        for pk in insumos
    }

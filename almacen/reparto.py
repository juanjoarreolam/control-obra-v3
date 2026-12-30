"""Cómo se reparte la diferencia de un inventario inicial entre las obras que surte su almacén
(ADR 0016, enmienda del 2026-12-29).

    de(conteo) -> Reparto                    # las reglas para ese inventario inicial, sin escribir
        .costo_de_sobrante(insumo) -> Decimal | None  # a cuánto entra; None: como un ajuste
        .es_comun(insumo, en_mas) -> bool    # la diferencia no es de ninguna obra
        .registrar(movimientos)              # al resolverlo: quiénes entraron y sus partes
    faltan(obra) -> [Obra]                   # las de su almacén con compras previas que no han
                                             # entrado en ninguno
    sobrantes(obra) -> {clave: Sobrante}     # lo que se descuenta de sus compras previas
    repartir(total, pesos, *, decimales) -> {obra_pk: Decimal}  # en proporción; suma exacto
    registrar_precios_previos(fuente)        # `compras` da lo comprado antes de la app

**Quiénes entran**: las obras que surte el almacén y que no han entrado en otro
(`ObraEnInventarioInicial`, una vez por obra). Con un conteo abierto nadie se conecta ni se separa,
así que son las mismas al abrirlo y al autorizarlo.

**El primero del almacén.** El **sobrante** es material de las compras previas: entra a su precio
promedio ponderado entre todas las obras y es de cada una en proporción a lo que compró de esa
clave. Si nadie compró, entra al costo de Opus y no es de ninguna. El **faltante** es consumo previo
sin partida, en proporción a lo que cada obra recibió de la clave en el almacén, menos lo devuelto a
proveedor (`libro.recibido`); si ninguna recibió, en partes iguales. Si entra una sola obra, todo
es suyo, haya comprado o no.

**Uno más**, por las obras con compras previas que llegaron después (`faltan`). Las demás ya fijaron
lo suyo: el sobrante es de lo que compraron las que entran, a su precio, y lo que ellas no compraron
es un ajuste **común**, al costo de cualquier ajuste. El faltante siempre es común: desde el primero
toda salida se registra.

**Las partes** (`ParteDelInventarioInicial`) se escriben al autorizar y no cambian aunque después se
capture otra compra previa. Un movimiento sin partes es del almacén. Cada parte se redondea hacia
abajo, por obra en orden de pk, y la última se lleva el resto, que así nunca es negativo; la que da
cero no se escribe. El tope del descuento (lo que cada obra compró) no se guarda: lo pone
`compras.previas.importes` al consultar.

`compras` está arriba de `almacen`: registra en su `AppConfig.ready` una fuente
`fuente(obras) -> {(pk de la obra, clave): Comprado}`. Sin fuente, nadie compró nada antes.
"""

import datetime
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import NamedTuple

from django.db.models import ExpressionWrapper, F
from django.db.models.functions import TruncDate

from almacen import libro, unidades
from almacen.models import (
    Conteo,
    Movimiento,
    ObraEnInventarioInicial,
    ParteDelInventarioInicial,
    Sentido,
)
from obras.models import Obra
from presupuesto.models import Insumo

_DECIMALES_DE_LA_CANTIDAD = Movimiento._meta.get_field("cantidad").decimal_places


class Comprado(NamedTuple):
    """Lo que una obra compró de una clave antes de la app."""

    importe: Decimal  # sin IVA
    cantidad: Decimal  # en unidad de Opus


class Sobrante(NamedTuple):
    """Lo que de una clave sobró en un inventario inicial, de quién es y cuándo se registró."""

    por_obra: dict[int, Decimal]  # pk de la obra -> su parte × costo, sin redondear y sin IVA
    registrado: datetime.date  # la fecha local de su movimiento, con la que el cuadre lo corta

    @property
    def importe(self) -> Decimal:
        return sum(self.por_obra.values(), Decimal(0))


FuenteDePrecios = Callable[[list[Obra]], dict[tuple[int, str], Comprado]]

_precios_previos: FuenteDePrecios | None = None


def registrar_precios_previos(fuente: FuenteDePrecios | None) -> FuenteDePrecios | None:
    """Declara de dónde sale lo comprado antes de la app; devuelve la fuente anterior."""
    global _precios_previos
    anterior, _precios_previos = _precios_previos, fuente
    return anterior


@dataclass(frozen=True)
class Reparto:
    conteo: Conteo
    es_el_primero: bool  # del almacén
    entran: list[Obra]  # por pk
    comprado: dict[tuple[int, str], Comprado]  # (pk de la obra, clave), de las que entran

    def costo_de_sobrante(self, insumo: Insumo) -> Decimal | None:
        """Por unidad de Opus y sin IVA. None: el de cualquier ajuste en más."""
        suyo = [c for (_, clave), c in self.comprado.items() if clave == insumo.clave]
        if suyo:
            return sum(c.importe for c in suyo) / sum(c.cantidad for c in suyo)
        return insumo.costo if self.es_el_primero else None

    def es_comun(self, insumo: Insumo, en_mas: bool) -> bool:
        """¿La diferencia es un ajuste del almacén, y no de las compras previas ni del consumo
        previo de las que entran? Solo en uno que no es el primero."""
        if self.es_el_primero:
            return False
        return not (en_mas and self._lo_comprado(insumo.clave))

    def registrar(self, movimientos: list[Movimiento]) -> None:
        """Deja fijo el reparto: las obras que entraron y las partes de cada movimiento de sus
        ajustes. Dentro de la transacción que resuelve el conteo."""
        ObraEnInventarioInicial.objects.bulk_create(
            ObraEnInventarioInicial(conteo=self.conteo, obra=obra) for obra in self.entran
        )
        recibido = self._recibido([m for m in movimientos if m.sentido == Sentido.SALIDA])
        ParteDelInventarioInicial.objects.bulk_create(
            ParteDelInventarioInicial(movimiento=movimiento, obra_id=obra, cantidad=cantidad)
            for movimiento in movimientos
            for obra, cantidad in self._partes(movimiento, recibido).items()
            if cantidad
        )

    def _partes(self, movimiento: Movimiento, recibido) -> dict[int, Decimal]:
        clave = movimiento.insumo.clave
        if self.es_el_primero and len(self.entran) == 1:
            return {self.entran[0].pk: movimiento.cantidad}
        if movimiento.sentido == Sentido.ENTRADA:
            pesos = self._lo_comprado(clave)
        elif self.es_el_primero:
            netos = {obra.pk: recibido.get((obra.pk, clave), Decimal(0)) for obra in self.entran}
            pesos = {obra: neto for obra, neto in netos.items() if neto > 0}
            pesos = pesos or dict.fromkeys(netos, Decimal(1))
        else:
            pesos = {}
        return repartir(movimiento.cantidad, pesos, decimales=_DECIMALES_DE_LA_CANTIDAD)

    def _lo_comprado(self, clave: str) -> dict[int, Decimal]:
        return {
            obra.pk: self.comprado[obra.pk, clave].cantidad
            for obra in self.entran
            if (obra.pk, clave) in self.comprado
        }

    def _recibido(self, salidas: list[Movimiento]) -> dict[tuple[int, str], Decimal]:
        if not salidas or not self.es_el_primero or len(self.entran) == 1:
            return {}
        return libro.recibido(self.entran, {m.insumo.clave for m in salidas})


def de(conteo: Conteo) -> Reparto:
    """El de ese inventario inicial, con lo comprado hasta ahora. Uno ya resuelto se lee como
    cuando se hizo: con las que entraron en él, sin contar los que se hicieron después."""
    entradas = ObraEnInventarioInicial.objects.filter(conteo__almacen=conteo.almacen_id)
    en_cual = dict(entradas.values_list("obra", "conteo"))
    es_el_primero = not any(otro < conteo.pk for otro in en_cual.values())
    entran = [
        obra
        for obra in Obra.objects.filter(en_su_almacen__almacen=conteo.almacen_id).order_by("pk")
        if en_cual.get(obra.pk, conteo.pk) >= conteo.pk
    ]
    if conteo.pk in en_cual.values():
        entran = [obra for obra in entran if en_cual.get(obra.pk) == conteo.pk]
    return Reparto(conteo, es_el_primero, entran, _comprado_por(entran))


def faltan(obra) -> list[Obra]:
    """Las obras del almacén de `obra` con compras previas que no han entrado en ningún inventario
    inicial, por nombre. Por ellas se hace otro en el almacén que ya hizo el suyo."""
    del_almacen = Obra.objects.filter(en_su_almacen__almacen__surte__obra=obra)
    ya_entraron = ObraEnInventarioInicial.objects.filter(obra__in=del_almacen)
    sin_entrar = list(del_almacen.exclude(pk__in=ya_entraron.values("obra")).order_by("nombre"))
    con_compras = {de_quien for de_quien, _ in _comprado_por(sin_entrar)}
    return [suya for suya in sin_entrar if suya.pk in con_compras]


def sobrantes(obra) -> dict[str, Sobrante]:
    """Por clave, el sobrante del inventario inicial en que la obra tiene parte, con la de cada una
    de las demás: el importe con que entró al almacén, cantidad × costo de su movimiento sin
    redondear (el que suma `libro.cuadre`, no el de `conteos.importes`, que va a centavos). El
    faltante no está: es consumo previo. Una consulta."""
    con_parte_suya = ParteDelInventarioInicial.objects.filter(
        obra=obra, movimiento__sentido=Sentido.ENTRADA
    )
    filas = (
        ParteDelInventarioInicial.objects.filter(movimiento__in=con_parte_suya.values("movimiento"))
        .order_by("obra")
        .annotate(
            importe=ExpressionWrapper(
                F("cantidad") * F("movimiento__costo_unitario"), output_field=libro.IMPORTE
            ),
            registrado=TruncDate("movimiento__registrado_en"),
        )
        .values_list("movimiento__insumo__clave", "obra", "importe", "registrado")
    )
    por_clave: dict[str, Sobrante] = {}
    for clave, de_quien, importe, registrado in filas:
        por_clave.setdefault(clave, Sobrante({}, registrado)).por_obra[de_quien] = importe
    return por_clave


def repartir(total: Decimal, pesos: dict[int, Decimal], *, decimales: int) -> dict[int, Decimal]:
    """`total` en proporción a `pesos` (todos mayores que cero), en su orden: cada parte, redondeada
    hacia abajo a `decimales`, y la última se lleva el resto, así que suman `total` exacto. Sin
    pesos, nada."""
    if not pesos:
        return {}
    *primeras, ultima = pesos
    with localcontext(prec=80):  # con los 28 dígitos de siempre, redondear antes podría pasarse
        suma = sum(pesos.values())
        partes = {
            quien: unidades.hacia_abajo(total * pesos[quien] / suma, decimales)
            for quien in primeras
        }
        partes[ultima] = total - sum(partes.values())
    return partes


def _comprado_por(obras: list[Obra]) -> dict[tuple[int, str], Comprado]:
    return _precios_previos(obras) if _precios_previos and obras else {}

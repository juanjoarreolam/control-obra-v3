"""Material entre obras (`CONTEXT.md`, ADR 0016 y 0038): en un almacén que surte a varias obras, por
insumo y obra, cuánto entró por ella, cuánto usó y cuánto tomó de lo que no entró por ella.

    de(obras, al) -> [DelInsumo]     # solo lo de `obras`, una o varias del mismo almacén
    del_insumo.insumo / .renglones -> [Renglon]   # uno por obra, en el orden de `obras`
    renglon.insumo / .obra
    renglon.entro / .importe_de_lo_que_entro
    renglon.uso / .importe_de_lo_que_uso
    renglon.tomo / .importe_de_lo_que_tomo

Lo que entró y lo que usó cada una lo dice el libro (`libro.entro_y_uso`), con lo registrado hasta
el día `al` inclusive. **Tomó** es lo que usó de más sobre lo que entró por ella, en ese insumo: lo
que le sobra de uno no tapa lo que tomó de otro. Nunca es negativo, y se valúa al costo promedio de
lo que ella usó, no al del almacén: es parte de su costo. De qué obra vino no se dice, porque el
material de un almacén común no se distingue.

Cada renglón se calcula solo con lo de su obra, así que quien ve los costos de una la lee sin saber
nada de las demás: por eso `de` recibe las obras que se pueden enseñar y no lee otras. Las
cantidades van en unidad de Opus y los importes, sin IVA. Un renglón lleva la descripción y la
unidad del insumo de su obra o, si ella no tiene la clave (le tocó una parte del faltante del
inventario inicial), las del que la representa (`almacenes.vistos_desde`). Lo que en pantalla se lee
cero, el resto de convertir entre unidades (`unidades.TOPE_DEL_RESTO`), no es material: ni se tomó
ni da renglón.
"""

import datetime
from dataclasses import dataclass
from decimal import Decimal

from almacen import almacenes, libro, unidades
from obras.models import Obra
from presupuesto.models import Insumo


@dataclass(frozen=True, kw_only=True)
class Renglon(libro.EntroYUso):
    """Lo de un insumo en una obra: lo que entró por ella, lo que usó y lo que tomó."""

    insumo: Insumo
    obra: Obra

    @property
    def tomo(self) -> Decimal:
        de_mas = self.uso - self.entro
        return Decimal(0) if _se_lee_cero(de_mas) or de_mas < 0 else de_mas

    @property
    def importe_de_lo_que_tomo(self) -> Decimal:
        # Lo que tomó no pasa de lo que usó: si tomó algo, usó algo.
        return self.tomo * self.importe_de_lo_que_uso / self.uso if self.tomo else Decimal(0)


@dataclass(frozen=True)
class DelInsumo:
    """Los renglones de una clave: `insumo` es el del primero."""

    renglones: list[Renglon]

    @property
    def insumo(self) -> Insumo:
        return self.renglones[0].insumo


def de(obras: list[Obra], al: datetime.date) -> list[DelInsumo]:
    """Por la descripción de cada insumo, como Existencias. Hasta cinco consultas, que no crecen con
    los insumos ni con las obras."""
    leido = {
        par: suyo
        for par, suyo in libro.entro_y_uso(obras, al=al).items()
        if not (_se_lee_cero(suyo.entro) and _se_lee_cero(suyo.uso))
    }
    if not leido:
        return []
    vistos = almacenes.vistos_desde([o.pk for o in obras], {clave for clave, _ in leido})
    en_orden = dict.fromkeys(clave for _, clave in vistos)
    return [
        DelInsumo(
            [
                Renglon(**vars(leido[clave, o.pk]), insumo=vistos[o.pk, clave], obra=o)
                for o in obras
                if (clave, o.pk) in leido
            ]
        )
        for clave in en_orden
    ]


def _se_lee_cero(cantidad: Decimal) -> bool:
    return abs(cantidad) <= unidades.TOPE_DEL_RESTO

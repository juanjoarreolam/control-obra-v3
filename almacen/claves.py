"""Dar de alta en una obra una clave que no tiene, al moverla en el almacén.

    dar_de_alta(obra, insumo) -> Insumo             # el de la clave en la obra; si no lo hay, copia
    en_otra_unidad(obra, insumo) -> Insumo | None   # el de una obra de su almacén que la tiene en
                                                    # otra unidad de Opus

Los insumos son por obra y clave, y todo lo del almacén apunta a uno. Una obra puede sacar lo que
compró otra de su almacén, y recibir en un traspaso lo que nunca ha tenido: la clave se da de alta
en ella como la del insumo del que se copia (descripción, unidad, tipo, naturaleza y costo de Opus),
aunque no esté en sus presupuestos. Si después se publica en la obra un presupuesto con esa clave,
la publicación lo toma como suyo. Fuera de publicar, es el único lugar que crea un insumo.

Quien llama lo hace dentro de su transacción, para que un rechazo no deje la clave en la obra, y
rechaza con su propio mensaje si la unidad no es la misma: no hay cómo convertir lo que se mueve. La
compara **después** de dar de alta: si otro dio de alta la clave a la vez (una publicación), el
insumo es el suyo y no la copia.

La **salida** da de alta dentro de su unidad de trabajo, abierta con `altas_en=[obra]` para que
ninguna obra entre al almacén mientras se compara (ADR 0010), y compara con todas las obras del
almacén (`en_otra_unidad`). El **traspaso** da de alta al final, fuera de su unidad, y compara solo
con el insumo de la obra de destino: si otra obra de ese almacén tiene la clave en otra unidad, no
lo nota (pendiente: ticket #217).
"""

from almacen import almacenes
from presupuesto import unidad_de_opus
from presupuesto.models import Insumo

_LO_QUE_SE_COPIA = ("descripcion", "unidad", "tipo", "naturaleza", "costo")


def dar_de_alta(obra, insumo: Insumo) -> Insumo:
    """El insumo de `obra` con la clave de `insumo`; si no la tiene, uno nuevo como `insumo`. Si
    otro lo está dando de alta, espera y es ese."""
    suyo, _ = Insumo.objects.get_or_create(
        obra=obra,
        clave=insumo.clave,
        defaults={campo: getattr(insumo, campo) for campo in _LO_QUE_SE_COPIA},
    )
    return suyo


def en_otra_unidad(obra, insumo: Insumo) -> Insumo | None:
    """De las obras que surte el almacén de `obra`, también ella, el primer insumo (por nombre de su
    obra) con la clave de `insumo` en otra unidad de Opus; None si todas la tienen en la misma.
    Comparadas como en el catálogo: «TON» y «Ton.» son la misma. Una consulta."""
    en_el_almacen = (
        Insumo.objects.filter(clave=insumo.clave, obra__in=almacenes.obras_del_de(obra))
        .select_related("obra")
        .order_by("obra__nombre")
    )
    return next(
        (i for i in en_el_almacen if not unidad_de_opus.misma(i.unidad, insumo.unidad)), None
    )

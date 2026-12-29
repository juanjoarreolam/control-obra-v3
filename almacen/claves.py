"""Dar de alta en una obra una clave que no tiene, al moverla en el almacén.

    dar_de_alta(obra, insumo) -> Insumo             # el de la clave en la obra; si no lo hay, copia
    en_otra_unidad(obra, insumo) -> Insumo | None   # el de una obra de su almacén que la tiene en
                                                    # otra unidad de Opus
    por_la_otra_unidad(obra, insumo, accion) -> str # por eso, el rechazo de quien la mueve; vacío
                                                    # si todas la tienen en la misma

Los insumos son por obra y clave, y todo lo del almacén apunta a uno. Una obra puede sacar lo que
compró otra de su almacén, y recibir en un traspaso lo que nunca ha tenido: la clave se da de alta
en ella como la del insumo del que se copia (descripción, unidad, tipo, naturaleza y costo de Opus),
aunque no esté en sus presupuestos. Si después se publica en la obra un presupuesto con esa clave,
la publicación lo toma como suyo. Fuera de publicar, es el único lugar que crea un insumo.

Quien llama lo hace dentro de su transacción, para que un rechazo no deje la clave en la obra, y
rechaza con su propia excepción si la unidad no es la misma: no hay cómo convertir lo que se mueve.
La compara **después** de dar de alta: si otro dio de alta la clave a la vez (una publicación), el
insumo es el suyo y no la copia.

Los dos que dan de alta abren su unidad de trabajo con `altas_en`, para que ninguna obra entre al
almacén mientras se compara (ADR 0010), y comparan con todas las obras del almacén
(`en_otra_unidad`). La **salida** da de alta dentro de su unidad, en la obra que usa el material. El
**traspaso**, al final y fuera de ella, y solo la clave que ninguna obra del destino tiene, en una
de ellas (`almacenes.donde_dar_de_alta`).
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


def por_la_otra_unidad(obra, insumo: Insumo, accion: str) -> str:
    """Por qué no se puede `accion` («sacar», «traspasar») `insumo` del almacén de `obra`: alguna de
    sus obras tiene la clave en otra unidad de Opus (`en_otra_unidad`). Vacío si todas la tienen en
    la misma. La de `insumo` es la que vio quien capturó: en ella escribió la cantidad."""
    if (otro := en_otra_unidad(obra, insumo)) is None:
        return ""
    return (
        f"{insumo.descripcion}: la clave {insumo.clave} está en {otro.unidad} en {otro.obra} y "
        f"en {insumo.unidad} en {insumo.obra}; no se puede {accion}."
    )

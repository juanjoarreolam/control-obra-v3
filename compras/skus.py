"""El SKU recordado (spec #86): la clave con que un proveedor identifica lo que vende, recordada
por proveedor, clave de insumo, unidad de Opus y nombre de la unidad en que se pide.

    recordado(proveedor, insumo, unidad) -> str     # "" si no se conoce
    recordar(proveedor, insumo, unidad, sku)         # guarda el último; vacío no borra

`insumo` es el de Opus de cualquier obra: cuentan su clave y su unidad de Opus normalizada, como en
la unidad de compra (ADR 0019), así que lo recordado en una obra vale en todas las que tienen esa
clave. `unidad` es el nombre de la unidad en que se pide (el del catálogo de unidades, o la unidad
de Opus): se compara normalizado («pza.» es «PZA», `almacen.unidades.normalizado`) y sin el
factor, así que corregir el factor de una unidad de compra no lo pierde. Los artículos de la bolsa
no se recuerdan: no tienen clave.

El SKU se guarda sin espacios a los lados; uno vacío no borra el recordado. No es único entre
insumos: el mismo SKU puede ir en dos claves del mismo proveedor.
"""

from almacen.unidades import normalizado
from compras.models import Proveedor, SkuRecordado
from presupuesto.models import Insumo


def recordado(proveedor: Proveedor, insumo: Insumo, unidad: str) -> str:
    """El SKU recordado de `proveedor` para `insumo` pedido en `unidad`; "" si no hay."""
    guardado = SkuRecordado.objects.filter(**_llave(proveedor, insumo, unidad)).first()
    return guardado.sku if guardado else ""


def recordar(proveedor: Proveedor, insumo: Insumo, unidad: str, sku: str) -> None:
    """Guarda `sku` como el de `proveedor` para `insumo` en `unidad`, encima del que hubiera.
    Vacío (o solo espacios) no hace nada: no borra el recordado."""
    sku = sku.strip()
    if not sku:
        return
    SkuRecordado.objects.bulk_create(
        [SkuRecordado(**_llave(proveedor, insumo, unidad), sku=sku)],
        update_conflicts=True,
        unique_fields=["proveedor", "clave", "unidad_de_opus_normalizada", "unidad_normalizada"],
        update_fields=["sku"],
    )


def _llave(proveedor: Proveedor, insumo: Insumo, unidad: str) -> dict:
    return {
        "proveedor": proveedor,
        "clave": insumo.clave,
        "unidad_de_opus_normalizada": normalizado(insumo.unidad),
        "unidad_normalizada": normalizado(unidad),
    }

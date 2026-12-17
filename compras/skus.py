"""El SKU recordado (spec #86): la clave con que un proveedor identifica lo que vende, recordada
por proveedor, clave de insumo, unidad de Opus y nombre de la unidad en que se pide.

    recordado(proveedor, insumo, unidad) -> str     # "" si no se conoce
    recordados(proveedor, insumos) -> [str]          # los de varios (insumo, unidad), de una vez
    recordar(proveedor, insumo, unidad, sku)         # guarda el último; vacío no borra
    limpio(sku) -> str                               # como se guarda: sin espacios a los lados
    al_renombrar_la_unidad(anterior, nuevo)          # lo lleva al nombre nuevo del catálogo

`insumo` es el de Opus de cualquier obra: cuentan su clave y su unidad de Opus normalizada, como en
la unidad de compra (ADR 0019), así que lo recordado en una obra vale en todas las que tienen esa
clave. `unidad` es el nombre de la unidad en que se pide (el del catálogo de unidades, o la unidad
de Opus): se compara normalizado («pza.» es «PZA», `almacen.unidades.normalizado`) y sin el
factor, así que corregir el factor de una unidad de compra no lo pierde. Los artículos de la bolsa
no se recuerdan: no tienen clave.

El SKU se guarda sin espacios a los lados (`limpio`, la regla de todo SKU, también el del pedido);
None es vacío, y uno vacío no borra el recordado. No es único entre insumos: el mismo SKU puede ir
en dos claves del mismo proveedor.
"""

from django.db.models import Exists, OuterRef

from almacen.unidades import normalizado
from compras.models import Proveedor, SkuRecordado
from presupuesto.models import Insumo


def recordado(proveedor: Proveedor, insumo: Insumo, unidad: str) -> str:
    """El SKU recordado de `proveedor` para `insumo` pedido en `unidad`; "" si no hay. Es
    `recordados` de uno solo: la misma lectura que hace la propuesta del pedido."""
    return recordados(proveedor, [(insumo, unidad)])[0]


def recordados(proveedor: Proveedor, insumos: list[tuple[Insumo, str]]) -> list[str]:
    """El SKU recordado de `proveedor` para cada (insumo, unidad en que se pide) de `insumos`, en
    su orden ("" si no hay), en una sola consulta: la propuesta del pedido los lee todos."""
    llaves = [_llave(proveedor, insumo, unidad) for insumo, unidad in insumos]
    if not llaves:
        return []
    guardados = {
        (s.clave, s.unidad_de_opus_normalizada, s.unidad_normalizada): s.sku
        for s in SkuRecordado.objects.filter(
            proveedor=proveedor, clave__in={llave["clave"] for llave in llaves}
        )
    }
    return [
        guardados.get(
            (llave["clave"], llave["unidad_de_opus_normalizada"], llave["unidad_normalizada"]), ""
        )
        for llave in llaves
    ]


def recordar(proveedor: Proveedor, insumo: Insumo, unidad: str, sku: str | None) -> None:
    """Guarda `sku` como el de `proveedor` para `insumo` en `unidad`, encima del que hubiera.
    Vacío (o solo espacios, o None) no hace nada: no borra el recordado."""
    sku = limpio(sku)
    if not sku:
        return
    SkuRecordado.objects.bulk_create(
        [SkuRecordado(**_llave(proveedor, insumo, unidad), sku=sku)],
        update_conflicts=True,
        unique_fields=["proveedor", "clave", "unidad_de_opus_normalizada", "unidad_normalizada"],
        update_fields=["sku"],
    )


def al_renombrar_la_unidad(anterior: str, nuevo: str) -> None:
    """Los recordados con el nombre normalizado `anterior` pasan a `nuevo`, en todas las claves
    y para todos los proveedores: renombrar un nombre del catálogo de unidades no los pierde (#91;
    lo llama `almacen.unidades.renombrar`). Si una llave ya tiene uno con `nuevo` (lo recordado en
    una unidad de Opus que ya ningún insumo trae, cuyo nombre salió del catálogo), se conserva ese
    y el de `anterior` se descarta. Si `anterior` y `nuevo` son iguales, no hay nada que
    llevar: no toca ninguno."""
    if anterior == nuevo:
        return
    con_el_nuevo = SkuRecordado.objects.filter(
        unidad_normalizada=nuevo,
        proveedor=OuterRef("proveedor"),
        clave=OuterRef("clave"),
        unidad_de_opus_normalizada=OuterRef("unidad_de_opus_normalizada"),
    )
    con_el_anterior = SkuRecordado.objects.filter(unidad_normalizada=anterior)
    con_el_anterior.filter(Exists(con_el_nuevo)).delete()
    con_el_anterior.update(unidad_normalizada=nuevo)


def limpio(sku: str | None) -> str:
    """`sku` como se guarda, en el recordado y en el pedido: sin espacios a los lados; None es
    vacío."""
    return (sku or "").strip()


def _llave(proveedor: Proveedor, insumo: Insumo, unidad: str) -> dict:
    return {
        "proveedor": proveedor,
        "clave": insumo.clave,
        "unidad_de_opus_normalizada": normalizado(insumo.unidad),
        "unidad_normalizada": normalizado(unidad),
    }

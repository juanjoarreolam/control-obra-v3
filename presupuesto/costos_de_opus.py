"""El costo de Opus de cada insumo en la versión vigente de un presupuesto: el del archivo del
importador con que se publicó. `Insumo.costo` es de la obra (el de la última versión que lo
trajo, de cualquier presupuesto); este es el de la versión de ese presupuesto, el que congela cada
renglón de pedido al crearse (`compras.pedidos`, spec #2).

    de_las_vigentes(presupuestos) -> {pk del presupuesto: {clave: Decimal}}

De ese archivo se leen solo los recursos y las líneas de la explosión, que traen igual todos sus
formatos: `presupuesto.opus.archivo.leer` lee solo el de hoy, y la vigente pudo publicarse con uno
anterior. Como al publicar (`PresupuestoOpus.hojas_por_clave`), los insumos de la versión son los
recursos hoja de su explosión, y el costo de una clave es el de su primer recurso hoja por id. La
migración `compras.0025_costo_de_opus_de_los_pedidos_existentes` lleva su propia copia de esta
regla, porque una migración no importa código de las apps: si una cambia, la otra también.
"""

import gzip
import json
from collections.abc import Iterable
from decimal import Decimal

from presupuesto.models import Presupuesto


def de_las_vigentes(presupuestos: Iterable[int]) -> dict[int, dict[str, Decimal]]:
    """Por presupuesto (su pk), el costo de Opus de cada insumo de su versión vigente, por clave;
    uno sin versión vigente no sale. Lee cada archivo una vez, en una sola consulta."""
    archivos = Presupuesto.objects.filter(
        pk__in=set(presupuestos), vigente__isnull=False
    ).values_list("pk", "vigente__archivo__contenido")
    return {pk: _del_archivo(bytes(contenido)) for pk, contenido in archivos}


def _del_archivo(contenido: bytes) -> dict[str, Decimal]:
    datos = json.loads(gzip.decompress(contenido))
    hojas = {int(linea[0]) for fila in datos["explosion_por_unidad"] for linea in fila["insumos"]}
    costos: dict[str, Decimal] = {}
    for recurso in sorted(datos["recursos"], key=lambda r: int(r["id"])):
        if int(recurso["id"]) in hojas:
            costos.setdefault(str(recurso["clave"]), Decimal(recurso["costo"]))
    return costos

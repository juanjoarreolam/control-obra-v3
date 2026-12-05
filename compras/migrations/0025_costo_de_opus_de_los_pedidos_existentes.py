"""Los renglones de pedido creados antes de que guardaran su costo de Opus (0024, ticket #7) lo
toman ahora (ticket #8, spec #2), para que el ahorro de compra cubra toda la historia de la obra:
el de su insumo en la versión de su presupuesto (el de la partida de su renglón de requisición)
que estaba vigente al crearse el pedido, la última publicada hasta ese instante.

Queda vacío, y el renglón no cuenta en el ahorro, si a esa hora su presupuesto no tenía versión
publicada o si el insumo no venía en ella. Los de la bolsa no tienen costo de Opus. Lo que ya tiene
costo de Opus no se toca.

El costo de un insumo en una versión vieja solo está en el archivo del importador con que se
publicó: el insumo es de la obra y guarda el de la última versión que lo trajo, y el importe de la
explosión es el de Opus, no la cantidad por el costo. De ese archivo se leen solo los recursos y
las líneas de la explosión, que traen igual todos sus formatos (la versión 1 no traía salarios), y
no con `presupuesto.opus.archivo.leer`, que lee solo el de hoy. Como al publicar
(`PresupuestoOpus.hojas_por_clave`), los insumos de la versión son los recursos hoja de su
explosión y el costo de una clave es el de su primer recurso hoja por id.
"""

import gzip
import json
from decimal import Decimal

from django.db import migrations
from django.db.models import F, OuterRef, Subquery


def costos_del_archivo(contenido: bytes) -> dict[str, Decimal]:
    """El costo de Opus de cada insumo del archivo del importador, por clave."""
    datos = json.loads(gzip.decompress(contenido))
    hojas = {int(linea[0]) for fila in datos["explosion_por_unidad"] for linea in fila["insumos"]}
    costos: dict[str, Decimal] = {}
    for recurso in sorted(datos["recursos"], key=lambda r: int(r["id"])):
        if int(recurso["id"]) in hojas:
            costos.setdefault(str(recurso["clave"]), Decimal(recurso["costo"]))
    return costos


def llenar(apps, schema_editor):
    RenglonDePedido = apps.get_model("compras", "RenglonDePedido")
    Version = apps.get_model("presupuesto", "Version")
    vigente_al_crearse = (
        Version.objects.filter(
            presupuesto=OuterRef("renglon_de_requisicion__partida__presupuesto"),
            publicada_en__lte=OuterRef("pedido__creado_en"),
        )
        .order_by("-publicada_en", "-numero")
        .values("pk")[:1]
    )
    sin_costo = (
        RenglonDePedido.objects.filter(
            costo_de_opus__isnull=True, renglon_de_requisicion__isnull=False
        )
        .annotate(
            version_vigente=Subquery(vigente_al_crearse),
            clave_del_insumo=F("renglon_de_requisicion__insumo__clave"),
        )
        .filter(version_vigente__isnull=False)
        .values_list("version_vigente", "clave_del_insumo", "pk")
    )
    por_version: dict[int, dict[str, list[int]]] = {}
    for version, clave, pk in sin_costo:
        por_version.setdefault(version, {}).setdefault(clave, []).append(pk)
    for version, por_clave in por_version.items():
        contenido = (
            Version.objects.filter(pk=version).values_list("archivo__contenido", flat=True).get()
        )
        costos = costos_del_archivo(bytes(contenido))
        for clave, renglones in por_clave.items():
            if clave in costos:
                RenglonDePedido.objects.filter(pk__in=renglones).update(costo_de_opus=costos[clave])


class Migration(migrations.Migration):
    dependencies = [
        ("compras", "0024_costo_de_opus_del_renglon_de_pedido"),
        ("presupuesto", "0014_salarios_de_la_version"),
    ]

    operations = [
        migrations.RunPython(llenar, migrations.RunPython.noop),
    ]

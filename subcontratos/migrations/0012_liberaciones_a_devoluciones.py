"""Las liberaciones pasan a devoluciones de retención (spec #3, ticket #12). Cada retención de una
estimación sobrescrita en negativo (el truco con que se le devolvía al contratista lo retenido)
queda sobrescrita en $0.00 con el mismo motivo, más una devolución de esa retención (la «Retención»
que les dio `0007`) por el valor absoluto: la estimación ni retiene ni deja de devolver lo mismo y
su líquido congelado no cambia.

De regreso, cada devolución vuelve a restarse de su retención sobrescrita (la aplicada menos lo
devuelto; con el motivo que tenía o «Devolución de retención»). No se regresa si hay una enviada
que solo devuelve (con importe cero): antes no cabía."""

from django.db import migrations

MOTIVO_DE_REGRESO = "Devolución de retención"


def a_devoluciones(apps, schema_editor):
    RetencionDeLaEstimacion = apps.get_model("subcontratos", "RetencionDeLaEstimacion")
    DevolucionDeRetencion = apps.get_model("subcontratos", "DevolucionDeRetencion")
    negativas = list(RetencionDeLaEstimacion.objects.filter(sobrescrita__lt=0).order_by("pk"))
    DevolucionDeRetencion.objects.bulk_create(
        DevolucionDeRetencion(
            estimacion_id=suya.estimacion_id,
            retencion_id=suya.retencion_id,
            monto=-suya.sobrescrita,
        )
        for suya in negativas
    )
    RetencionDeLaEstimacion.objects.filter(pk__in=[suya.pk for suya in negativas]).update(
        sobrescrita=0
    )


def regresar(apps, schema_editor):
    EstimacionDeSubcontrato = apps.get_model("subcontratos", "EstimacionDeSubcontrato")
    RetencionDeLaEstimacion = apps.get_model("subcontratos", "RetencionDeLaEstimacion")
    DevolucionDeRetencion = apps.get_model("subcontratos", "DevolucionDeRetencion")
    if EstimacionDeSubcontrato.objects.exclude(estado="borrador").filter(importe=0).exists():
        raise RuntimeError(
            "Hay estimaciones enviadas que solo devuelven (con importe cero): antes no se "
            "enviaban y no caben de regreso."
        )
    for devolucion in DevolucionDeRetencion.objects.order_by("pk"):
        suya, _ = RetencionDeLaEstimacion.objects.get_or_create(
            estimacion_id=devolucion.estimacion_id, retencion_id=devolucion.retencion_id
        )
        aplicada = suya.sobrescrita if suya.sobrescrita is not None else suya.calculada or 0
        suya.sobrescrita = aplicada - devolucion.monto
        suya.motivo = suya.motivo or MOTIVO_DE_REGRESO
        suya.save(update_fields=["sobrescrita", "motivo"])
    DevolucionDeRetencion.objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ("subcontratos", "0011_devoluciones_de_retencion"),
    ]

    operations = [
        migrations.RunPython(a_devoluciones, regresar),
    ]

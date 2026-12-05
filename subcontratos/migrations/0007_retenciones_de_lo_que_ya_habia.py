"""Lo que había pasa a la lista de retenciones al contratista (spec #3, ticket #10), con el nombre
«Retención». La recibe cada contrato con % o retención acumulada a la fecha de alta distinto de
cero, con ese % y ese acumulado como lo retenido a la fecha de alta; y también el que, con los dos
en cero, ya retuvo algo en una estimación (un cambio le bajó el % a cero) o tiene una retención
sobrescrita, para que esa estimación no la pierda. Cada estimación de esos contratos con la
retención calculada (enviada) o sobrescrita guarda las tres (calculada, sobrescrita y motivo)
como su retención «Retención»; su líquido congelado no cambia. Una enviada sin retención de un
contrato que no la recibe se queda sin ella: retenía cero.

De regreso, la «Retención» vuelve a la retención única de su contrato y de sus estimaciones; si
la lista lleva otras, no se regresa: se perderían."""

from django.db import migrations
from django.db.models import Q

NOMBRE = "Retención"


def pasar_a_la_lista(apps, schema_editor):
    ContratoConContratista = apps.get_model("subcontratos", "ContratoConContratista")
    EstimacionDeSubcontrato = apps.get_model("subcontratos", "EstimacionDeSubcontrato")
    RetencionDelContrato = apps.get_model("subcontratos", "RetencionDelContrato")
    RetencionDeLaEstimacion = apps.get_model("subcontratos", "RetencionDeLaEstimacion")
    con_retencion = Q(retencion_calculada__isnull=False) | Q(retencion_sobrescrita__isnull=False)
    retuvieron = EstimacionDeSubcontrato.objects.filter(
        Q(retencion_sobrescrita__isnull=False)
        | Q(retencion_calculada__isnull=False) & ~Q(retencion_calculada=0)
    )
    contratos = ContratoConContratista.objects.filter(
        ~Q(retencion=0) | ~Q(retencion_acumulada=0) | Q(pk__in=retuvieron.values("contrato"))
    ).order_by("pk")
    suyas = {
        contrato.pk: RetencionDelContrato.objects.create(
            contrato=contrato,
            nombre=NOMBRE,
            porcentaje=contrato.retencion,
            retenido_al_alta=contrato.retencion_acumulada,
        )
        for contrato in contratos
    }
    estimaciones = EstimacionDeSubcontrato.objects.filter(con_retencion, contrato__in=list(suyas))
    RetencionDeLaEstimacion.objects.bulk_create(
        RetencionDeLaEstimacion(
            estimacion=estimacion,
            retencion=suyas[estimacion.contrato_id],
            calculada=estimacion.retencion_calculada,
            sobrescrita=estimacion.retencion_sobrescrita,
            motivo=estimacion.motivo_de_la_retencion,
        )
        for estimacion in estimaciones.order_by("pk")
    )


def regresar(apps, schema_editor):
    ContratoConContratista = apps.get_model("subcontratos", "ContratoConContratista")
    EstimacionDeSubcontrato = apps.get_model("subcontratos", "EstimacionDeSubcontrato")
    RetencionDelContrato = apps.get_model("subcontratos", "RetencionDelContrato")
    RetencionDeLaEstimacion = apps.get_model("subcontratos", "RetencionDeLaEstimacion")
    if RetencionDelContrato.objects.exclude(nombre=NOMBRE).exists():
        raise RuntimeError(
            "Hay retenciones al contratista que no son la «Retención»: la retención única no las "
            "cabe y se perderían."
        )
    for retencion in RetencionDelContrato.objects.all():
        ContratoConContratista.objects.filter(pk=retencion.contrato_id).update(
            retencion=retencion.porcentaje, retencion_acumulada=retencion.retenido_al_alta
        )
    for suya in RetencionDeLaEstimacion.objects.all():
        EstimacionDeSubcontrato.objects.filter(pk=suya.estimacion_id).update(
            retencion_calculada=suya.calculada,
            retencion_sobrescrita=suya.sobrescrita,
            motivo_de_la_retencion=suya.motivo,
        )
    EstimacionDeSubcontrato.objects.exclude(estado="borrador").filter(
        retencion_calculada__isnull=True
    ).update(retencion_calculada=0)
    RetencionDeLaEstimacion.objects.all().delete()
    RetencionDelContrato.objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ("subcontratos", "0006_retenciones_del_contrato"),
    ]

    operations = [
        migrations.RunPython(pasar_a_la_lista, regresar),
    ]

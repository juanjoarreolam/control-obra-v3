"""Los cambios al contrato que ya movieron el % de retención quedan como cambios del % de su
«Retención» (spec #3, ticket #13): cada fila nombra la «Retención» del contrato (la de `0007`). La
de un cambio autorizado dice de qué % pasó: el que dejó el cambio autorizado anterior del mismo
contrato; el primero no lo sabe (lo que traía el contrato al alta no se guardó) y se queda vacío.
La de uno por autorizar pasa del % de hoy; si el contrato no lleva «Retención» y el cambio le da un
% distinto de cero, queda como la retención nueva «Retención», que es lo que su autorización
haría. La de uno rechazado no sabe de qué % pasaba.

De regreso, las filas vuelven a ser del % de retención del contrato; si hay cambios de otras
retenciones, o que agregan o quitan una, no se regresa: la retención única no los cabe."""

from django.db import migrations

NOMBRE = "Retención"


def nombrar_la_retencion(apps, schema_editor):
    ModificacionDelCambio = apps.get_model("subcontratos", "ModificacionDelCambio")
    RetencionDelContrato = apps.get_model("subcontratos", "RetencionDelContrato")
    filas = ModificacionDelCambio.objects.filter(que="retencion").select_related("cambio")
    suyas = {
        r.contrato_id: r
        for r in RetencionDelContrato.objects.filter(
            nombre=NOMBRE, contrato__in=filas.values("cambio__contrato")
        )
    }
    anterior = {}  # por contrato: el % que dejó su último cambio autorizado
    for fila in filas.order_by("cambio__contrato", "cambio__resuelto_en", "cambio__numero", "pk"):
        contrato, estado = fila.cambio.contrato_id, fila.cambio.estado
        fila.nombre, fila.retencion = NOMBRE, suyas.get(contrato)
        if estado == "autorizado":
            fila.porcentaje_anterior = anterior.get(contrato)
            anterior[contrato] = fila.porcentaje
        elif estado == "por_autorizar":
            if fila.retencion is not None:
                fila.porcentaje_anterior = fila.retencion.porcentaje
            elif fila.porcentaje:
                fila.que = "retencion_nueva"
            else:
                fila.porcentaje_anterior = 0
        fila.save(update_fields=["que", "nombre", "retencion", "porcentaje_anterior"])


def regresar(apps, schema_editor):
    ModificacionDelCambio = apps.get_model("subcontratos", "ModificacionDelCambio")
    nuevas = ModificacionDelCambio.objects.filter(que="retencion_nueva", nombre=NOMBRE)
    otras = ModificacionDelCambio.objects.filter(
        que__in=["retencion", "retencion_nueva", "sin_retencion"]
    ).exclude(que__in=["retencion", "retencion_nueva"], nombre=NOMBRE)
    if otras.exists():
        raise RuntimeError(
            "Hay cambios al contrato de otras retenciones, o que quitan una: el % de retención "
            "único no los cabe y se perderían."
        )
    nuevas.update(que="retencion")


class Migration(migrations.Migration):
    dependencies = [
        ("subcontratos", "0009_cambios_a_las_retenciones"),
    ]

    operations = [
        migrations.RunPython(nombrar_la_retencion, regresar),
    ]

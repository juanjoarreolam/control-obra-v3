"""Los días de crédito del contrato con contratista y de su estimación de subcontrato van de 0 a
999, como los de la cotización. Antes de poner la restricción revisa los guardados: si alguno pasa
del tope, no corre y dice cuáles, sin cambiarlos. Qué días llevan lo decide quien los capturó."""

from django.db import migrations, models

TOPE = 999


def revisar_los_guardados(apps, schema_editor):
    ContratoConContratista = apps.get_model("subcontratos", "ContratoConContratista")
    EstimacionDeSubcontrato = apps.get_model("subcontratos", "EstimacionDeSubcontrato")
    pasados = [
        f"contrato C-{c.numero} de {c.obra.nombre} (pk {c.pk}): {c.dias_de_credito} días"
        for c in ContratoConContratista.objects.filter(dias_de_credito__gt=TOPE)
        .select_related("obra")
        .order_by("pk")
    ]
    pasados += [
        f"estimación {e.numero} del contrato C-{e.contrato.numero} de {e.contrato.obra.nombre} "
        f"(pk {e.pk}): {e.dias_de_credito} días"
        for e in EstimacionDeSubcontrato.objects.filter(dias_de_credito__gt=TOPE)
        .select_related("contrato__obra")
        .order_by("pk")
    ]
    if pasados:
        raise RuntimeError(
            f"Los días de crédito van de 0 a {TOPE} y hay guardados que lo pasan: "
            f"{'; '.join(pasados)}. Corrígelos y vuelve a migrar: esta migración no los cambia."
        )


class Migration(migrations.Migration):
    dependencies = [
        ("subcontratos", "0016_el_cambio_que_agrego_el_anticipo"),
    ]

    operations = [
        migrations.RunPython(revisar_los_guardados, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="contratoconcontratista",
            constraint=models.CheckConstraint(
                condition=models.Q(("dias_de_credito__gte", 0), ("dias_de_credito__lte", 999)),
                name="dias_de_credito_del_contrato_de_0_a_999",
            ),
        ),
        migrations.AddConstraint(
            model_name="estimaciondesubcontrato",
            constraint=models.CheckConstraint(
                condition=models.Q(("dias_de_credito__gte", 0), ("dias_de_credito__lte", 999)),
                name="dias_de_credito_de_la_estimacion_de_0_a_999",
            ),
        ),
    ]

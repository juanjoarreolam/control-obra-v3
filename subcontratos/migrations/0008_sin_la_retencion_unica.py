"""Sin la retención única del contrato ni la de la estimación: ya están en la lista de
retenciones al contratista (`0007`)."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("subcontratos", "0007_retenciones_de_lo_que_ya_habia"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="contratoconcontratista",
            name="retencion",
        ),
        migrations.RemoveField(
            model_name="contratoconcontratista",
            name="retencion_acumulada",
        ),
        migrations.RemoveField(
            model_name="estimaciondesubcontrato",
            name="motivo_de_la_retencion",
        ),
        migrations.RemoveField(
            model_name="estimaciondesubcontrato",
            name="retencion_calculada",
        ),
        migrations.RemoveField(
            model_name="estimaciondesubcontrato",
            name="retencion_sobrescrita",
        ),
    ]

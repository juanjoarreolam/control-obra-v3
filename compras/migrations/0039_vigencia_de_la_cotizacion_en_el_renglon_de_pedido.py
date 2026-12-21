"""Cada renglón de pedido guarda la vigencia que tenía su cotización al crear el pedido. Los que ya
existían toman la que su cotización tiene hoy; uno sin cotización, o con una sin vigencia, queda
vacío."""

from django.db import migrations, models
from django.db.models import OuterRef, Subquery


def llenar(apps, schema_editor):
    Cotizacion = apps.get_model("compras", "Cotizacion")
    RenglonDePedido = apps.get_model("compras", "RenglonDePedido")
    la_suya = Cotizacion.objects.filter(pk=OuterRef("cotizacion")).values("vigencia")
    RenglonDePedido.objects.filter(cotizacion__isnull=False).update(
        vigencia_de_la_cotizacion=Subquery(la_suya)
    )


class Migration(migrations.Migration):
    dependencies = [
        ("compras", "0038_purga_de_lo_que_no_cumple_la_regla"),
    ]

    operations = [
        migrations.AddField(
            model_name="renglondepedido",
            name="vigencia_de_la_cotizacion",
            field=models.DateField(
                editable=False,
                help_text="La que tenía su cotización al crear el pedido: corregirla después no la "
                "cambia. Vacía si no la dijo o el renglón no tiene cotización.",
                null=True,
                verbose_name="vigencia de la cotización",
            ),
        ),
        migrations.RunPython(llenar, migrations.RunPython.noop),
    ]

"""Condiciones de la cotización (#183): vigencia, tiempo de entrega, flete y forma de pago, todas
opcionales. El texto libre de condiciones se queda como «otras condiciones»."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("compras", "0014_lote_de_cada_compra_previa"),
    ]

    operations = [
        migrations.RenameField(
            model_name="cotizacion",
            old_name="condiciones",
            new_name="otras_condiciones",
        ),
        migrations.AlterField(
            model_name="cotizacion",
            name="otras_condiciones",
            field=models.TextField(blank=True, help_text="Lo que no cabe en los campos."),
        ),
        migrations.AddField(
            model_name="cotizacion",
            name="vigencia",
            field=models.DateField(blank=True, help_text="Hasta cuándo vale el precio.", null=True),
        ),
        migrations.AddField(
            model_name="cotizacion",
            name="dias_de_entrega",
            field=models.PositiveSmallIntegerField(
                blank=True, help_text="Tiempo de entrega, en días.", null=True
            ),
        ),
        migrations.AddField(
            model_name="cotizacion",
            name="flete",
            field=models.CharField(
                blank=True,
                choices=[("incluido", "Flete incluido"), ("aparte", "Flete aparte")],
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="cotizacion",
            name="forma_de_pago",
            field=models.CharField(
                blank=True,
                choices=[("contado", "Contado"), ("credito", "Crédito")],
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="cotizacion",
            name="dias_de_credito",
            field=models.PositiveSmallIntegerField(
                blank=True, help_text="Solo con crédito.", null=True
            ),
        ),
        migrations.AddConstraint(
            model_name="cotizacion",
            constraint=models.CheckConstraint(
                condition=models.Q(dias_de_credito__isnull=True)
                | models.Q(forma_de_pago="credito", dias_de_credito__gt=0),
                name="dias_de_credito_solo_con_credito",
            ),
        ),
    ]

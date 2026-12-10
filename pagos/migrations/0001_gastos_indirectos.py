"""Los gastos indirectos de una obra (spec #36, ticket #53): concepto, fecha y monto sin IVA,
mayor que cero, con quién y cuándo lo capturó o lo corrigió por última vez."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("obras", "0009_porcentaje_de_indirectos"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="GastoIndirecto",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("concepto", models.CharField(max_length=200)),
                ("fecha", models.DateField()),
                (
                    "monto",
                    models.DecimalField(decimal_places=2, help_text="Sin IVA.", max_digits=16),
                ),
                ("capturado_en", models.DateTimeField(auto_now=True)),
                (
                    "capturado_por",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "obra",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="obras.obra",
                    ),
                ),
            ],
            options={
                "verbose_name": "gasto indirecto",
                "verbose_name_plural": "gastos indirectos",
                "indexes": [
                    models.Index(fields=["obra", "fecha"], name="gasto_indirecto_por_fecha")
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("monto__gt", 0)), name="gasto_indirecto_mayor_que_cero"
                    )
                ],
            },
        ),
    ]

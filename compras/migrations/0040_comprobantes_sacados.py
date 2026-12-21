"""Los comprobantes que el administrador saca de la app porque no debieron entrar: su UUID, quién,
cuándo y el motivo. Aditiva: no llena datos."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("compras", "0039_vigencia_de_la_cotizacion_en_el_renglon_de_pedido"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ComprobanteSacado",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "uuid",
                    models.CharField(
                        help_text="Del timbre fiscal, en mayúsculas.",
                        max_length=36,
                        unique=True,
                        verbose_name="UUID",
                    ),
                ),
                ("motivo", models.CharField(max_length=300)),
                ("sacado_en", models.DateTimeField()),
                (
                    "sacado_por",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "comprobante sacado",
                "verbose_name_plural": "comprobantes sacados",
                "ordering": ["sacado_en", "pk"],
            },
        ),
    ]

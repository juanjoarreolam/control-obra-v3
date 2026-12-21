"""El umbral de autorización de la obra va de 0 en adelante. Lo revisa el formulario: la base no
cambia, ni las obras que ya existen."""

from decimal import Decimal

import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("obras", "0009_porcentaje_de_indirectos"),
    ]

    operations = [
        migrations.AlterField(
            model_name="obra",
            name="umbral_de_autorizacion",
            field=models.DecimalField(
                decimal_places=2,
                help_text="Los pedidos por encima de este importe requieren autorización de "
                "dirección.",
                max_digits=14,
                validators=[django.core.validators.MinValueValidator(Decimal("0"))],
                verbose_name="umbral de autorización de pedidos",
            ),
        ),
    ]

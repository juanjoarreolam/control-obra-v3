"""El % de indirectos de la obra (spec #36, ticket #50): las obras que ya existen quedan en 0."""

import django.core.validators
from decimal import Decimal
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('obras', '0008_residente_de_la_obra'),
    ]

    operations = [
        migrations.AddField(
            model_name='obra',
            name='porcentaje_de_indirectos',
            field=models.DecimalField(decimal_places=2, default=Decimal('0.00'), help_text='De 0 a 100, sobre el importe de Opus de la obra sin la bolsa de la obra.', max_digits=5, validators=[django.core.validators.MinValueValidator(Decimal('0')), django.core.validators.MaxValueValidator(Decimal('100'))], verbose_name='% de indirectos'),
        ),
    ]

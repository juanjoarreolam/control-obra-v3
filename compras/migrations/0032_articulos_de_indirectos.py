"""Cada artículo va a la bolsa de la obra o a la de indirectos (spec #36, ticket #52). Los que ya
existen son de la bolsa de la obra."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('compras', '0031_fechas_puestas_en_pagos'),
    ]

    operations = [
        migrations.AddField(
            model_name='articulodelabolsa',
            name='bolsa',
            field=models.CharField(choices=[('obra', 'bolsa de la obra'), ('indirectos', 'bolsa de indirectos')], default='obra', max_length=20),
        ),
    ]

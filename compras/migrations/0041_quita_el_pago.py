"""Quita el pago de antes (spec #172, ticket #173): ya pasó a las transferencias (`0040`)."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("compras", "0040_los_pagos_pasan_a_transferencias"),
    ]

    operations = [
        migrations.DeleteModel(name="Pago"),
    ]

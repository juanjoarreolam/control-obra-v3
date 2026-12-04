"""Cada movimiento guarda su lote junto con su partida (#246): su imputación queda fijada el día
del registro. Solo esquema: no hay movimientos que migrar."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0009_lote_de_cada_salida'),
        ('presupuesto', '0007_viviendas'),
    ]

    operations = [
        migrations.AddField(
            model_name='movimiento',
            name='lote',
            field=models.ForeignKey(blank=True, help_text='Imputación: el lote al que se carga con la partida, el de su origen al registrarlo (no cambia si una versión mueve la partida a otro lote). Vacío sin partida o en urbanización.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='presupuesto.lote'),
        ),
    ]

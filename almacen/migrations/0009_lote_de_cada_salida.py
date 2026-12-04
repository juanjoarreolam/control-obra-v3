"""Cada salida guarda su lote: si una versión nueva mueve su partida a otro lote, lo que ya salió
conserva el suyo (#69). Las existentes se quedan con el lote que hoy tiene su partida."""

import django.db.models.deletion
from django.db import migrations, models
from django.db.models import OuterRef, Subquery


def llenar(apps, schema_editor):
    Salida = apps.get_model("almacen", "Salida")
    PartidaDeControl = apps.get_model("presupuesto", "PartidaDeControl")
    Salida.objects.update(
        lote=Subquery(PartidaDeControl.objects.filter(pk=OuterRef("partida")).values("lote")[:1])
    )


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0008_saldo_en_cada_movimiento'),
        ('presupuesto', '0003_partidas_de_control'),
    ]

    operations = [
        migrations.AddField(
            model_name='salida',
            name='lote',
            field=models.ForeignKey(editable=False, help_text='El de la partida al registrarla; vacío sin lotes. No cambia si una versión nueva mueve la partida a otro lote.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='presupuesto.lote'),
        ),
        migrations.RunPython(llenar, migrations.RunPython.noop),
    ]

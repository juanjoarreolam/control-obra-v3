"""Cada renglón de requisición guarda su lote: si una versión nueva mueve su partida a otro lote,
lo ya requisitado conserva el suyo (#69). Los existentes se quedan con el lote que hoy tiene su
partida."""

import django.db.models.deletion
from django.db import migrations, models
from django.db.models import OuterRef, Subquery


def llenar(apps, schema_editor):
    RenglonDeRequisicion = apps.get_model("compras", "RenglonDeRequisicion")
    PartidaDeControl = apps.get_model("presupuesto", "PartidaDeControl")
    RenglonDeRequisicion.objects.update(
        lote=Subquery(PartidaDeControl.objects.filter(pk=OuterRef("partida")).values("lote")[:1])
    )


class Migration(migrations.Migration):

    dependencies = [
        ('compras', '0010_entregas_directas'),
        ('presupuesto', '0003_partidas_de_control'),
    ]

    operations = [
        migrations.AddField(
            model_name='renglonderequisicion',
            name='lote',
            field=models.ForeignKey(editable=False, help_text='El de la partida al enviar la requisición (en el borrador, el de hoy); vacío sin lotes. No cambia si una versión nueva mueve la partida a otro lote.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='presupuesto.lote'),
        ),
        migrations.RunPython(llenar, migrations.RunPython.noop),
    ]

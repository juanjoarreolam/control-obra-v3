"""Cada compra previa guarda su lote: si una versión nueva mueve su partida a otro lote, la compra
conserva el suyo y lo sigue protegiendo (#53, como #69 con requisiciones y salidas). Las
existentes se quedan con el lote que hoy tiene su partida."""

import django.db.models.deletion
from django.db import migrations, models
from django.db.models import OuterRef, Subquery


def llenar(apps, schema_editor):
    CompraPrevia = apps.get_model("compras", "CompraPrevia")
    PartidaDeControl = apps.get_model("presupuesto", "PartidaDeControl")
    CompraPrevia.objects.filter(partida__isnull=False).update(
        lote=Subquery(PartidaDeControl.objects.filter(pk=OuterRef("partida")).values("lote")[:1])
    )


class Migration(migrations.Migration):

    dependencies = [
        ('compras', '0013_token_de_un_solo_uso_del_pedido'),
        ('presupuesto', '0003_partidas_de_control'),
    ]

    operations = [
        migrations.AddField(
            model_name='compraprevia',
            name='lote',
            field=models.ForeignKey(editable=False, help_text='El de la partida al capturarla o al cambiarla de partida; vacío sin lotes o sin partida. No cambia si una versión nueva mueve la partida a otro lote.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='presupuesto.lote'),
        ),
        migrations.RunPython(llenar, migrations.RunPython.noop),
    ]

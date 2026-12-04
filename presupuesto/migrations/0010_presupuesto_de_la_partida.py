"""Cada partida de control guarda su presupuesto (#377, spec #375): una partida de varios
conceptos no tendrá renglón propio. Las que ya hay lo toman de su renglón. El campo queda
obligatorio en la siguiente migración, en su propia transacción: en PostgreSQL, cambiar la
columna después de llenarla en la misma deja eventos de la llave foránea pendientes."""

import django.db.models.deletion
from django.db import migrations, models
from django.db.models import OuterRef, Subquery


def llenar_presupuestos(apps, schema_editor):
    PartidaDeControl = apps.get_model("presupuesto", "PartidaDeControl")
    Renglon = apps.get_model("presupuesto", "Renglon")
    del_renglon = Renglon.objects.filter(pk=OuterRef("renglon")).values("presupuesto")[:1]
    PartidaDeControl.objects.update(presupuesto=Subquery(del_renglon))


class Migration(migrations.Migration):

    dependencies = [
        ('presupuesto', '0009_nombre_corto_de_la_partida'),
    ]

    operations = [
        migrations.AddField(
            model_name='partidadecontrol',
            name='presupuesto',
            field=models.ForeignKey(editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='partidas', to='presupuesto.presupuesto'),
        ),
        migrations.RunPython(llenar_presupuestos, migrations.RunPython.noop),
    ]

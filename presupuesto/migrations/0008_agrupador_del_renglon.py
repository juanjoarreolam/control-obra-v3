"""Cada renglón guarda el renglón del que colgaba en la última versión que lo trajo, para nombrar
a un concepto que es partida de control con su agrupador (#321, ADR 0018). Los de las versiones
ya publicadas lo toman de la última versión de su presupuesto que los trajo."""

import django.db.models.deletion
from django.db import migrations, models
from django.db.models import OuterRef, Subquery


def llenar_agrupadores(apps, schema_editor):
    Renglon = apps.get_model("presupuesto", "Renglon")
    RenglonDeVersion = apps.get_model("presupuesto", "RenglonDeVersion")
    ultima = (
        RenglonDeVersion.objects.filter(renglon=OuterRef("pk"))
        .order_by("-version__numero")
        .values("padre")[:1]
    )
    Renglon.objects.update(padre=Subquery(ultima))


class Migration(migrations.Migration):

    dependencies = [
        ('presupuesto', '0007_viviendas'),
    ]

    operations = [
        migrations.AddField(
            model_name='renglon',
            name='padre',
            field=models.ForeignKey(db_index=False, help_text='El renglón del que colgaba en la última versión que lo trajo; vacío en la raíz.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='presupuesto.renglon'),
        ),
        migrations.RunPython(llenar_agrupadores, migrations.RunPython.noop),
    ]

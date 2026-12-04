"""El presupuesto de cada partida de control, ya lleno (0010), es obligatorio (#377)."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('presupuesto', '0010_presupuesto_de_la_partida'),
    ]

    operations = [
        migrations.AlterField(
            model_name='partidadecontrol',
            name='presupuesto',
            field=models.ForeignKey(editable=False, on_delete=django.db.models.deletion.PROTECT, related_name='partidas', to='presupuesto.presupuesto'),
        ),
    ]

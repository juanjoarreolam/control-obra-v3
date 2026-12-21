"""Un aviso puede no ser de una obra: los que reciben quienes tienen Dirección cuando alguien
restablece una contraseña o da Dirección en todas las obras (ADR 0002). Solo suelta la
restricción de la columna; no hay datos que tocar."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('obras', '0010_umbral_de_autorizacion_desde_cero'),
    ]

    operations = [
        migrations.AlterField(
            model_name='aviso',
            name='obra',
            field=models.ForeignKey(blank=True, help_text='Vacía: no es de una obra.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='avisos', to='obras.obra'),
        ),
    ]

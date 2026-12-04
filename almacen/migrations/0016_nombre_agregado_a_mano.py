"""Un nombre del catálogo agregado a mano guarda quién, cuándo y desde qué obra: así llega a los
pendientes del administrador hasta que lo revisa. Solo esquema: no hay nada que migrar."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0015_correcciones_de_factor'),
        ('obras', '0007_sin_dia_definitivo'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='nombredeunidad',
            name='agregado_desde',
            field=models.ForeignKey(blank=True, help_text='La obra desde la que se agregó a mano.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='obras.obra'),
        ),
        migrations.AddField(
            model_name='nombredeunidad',
            name='agregado_en',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='nombredeunidad',
            name='agregado_por',
            field=models.ForeignKey(blank=True, help_text='Quien lo agregó a mano.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
    ]

"""Quienes contaron un conteo: los que agregaron, quitaron, contaron o vaciaron un renglón. Con
quien lo abrió y quien lo envió, son sus autores, que no lo autorizan salvo dirección. Solo esquema:
de los conteos que ya había, sus columnas ya guardan a quien lo abrió y a quien lo envió."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0019_un_inventario_inicial_sin_los_rechazados'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='conteo',
            name='intervinieron',
            field=models.ManyToManyField(blank=True, help_text='Quienes lo contaron: agregaron, quitaron, contaron o vaciaron un renglón. Con quien lo abrió y quien lo envió, sus autores, que no lo autorizan salvo dirección.', related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AlterField(
            model_name='conteo',
            name='enviado_por',
            field=models.ForeignKey(blank=True, help_text='Quien lo envió a autorizar (o lo cerró): uno de sus autores.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
    ]

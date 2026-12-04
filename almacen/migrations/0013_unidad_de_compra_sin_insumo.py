"""Unidades de compra compartidas por clave (ADR 0019), paso 3 de 3: la unidad suelta el insumo
y su nombre de texto (ahora es el del catálogo), y es única por clave, unidad de Opus y nombre."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0012_unidades_por_clave'),
        ('obras', '0007_sin_dia_definitivo'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='unidaddecompra',
            options={'ordering': ['clave', 'unidad_de_opus_normalizada', 'del_catalogo__normalizado'], 'verbose_name': 'unidad de compra', 'verbose_name_plural': 'unidades de compra'},
        ),
        migrations.RemoveField(
            model_name='unidaddecompra',
            name='insumo',
        ),
        migrations.RemoveField(
            model_name='unidaddecompra',
            name='nombre',
        ),
        migrations.AlterField(
            model_name='unidaddecompra',
            name='del_catalogo',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='unidades_de_compra', to='almacen.nombredeunidad'),
        ),
        migrations.AlterField(
            model_name='unidaddecompra',
            name='obra',
            field=models.ForeignKey(help_text='Desde la que se dio de alta.', on_delete=django.db.models.deletion.PROTECT, related_name='+', to='obras.obra'),
        ),
        migrations.AlterField(
            model_name='unidaddecompra',
            name='dada_de_alta_por',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AlterField(
            model_name='cambiodeunidaddecompra',
            name='obra',
            field=models.ForeignKey(help_text='Desde la que se hizo.', on_delete=django.db.models.deletion.PROTECT, related_name='+', to='obras.obra'),
        ),
        migrations.AddConstraint(
            model_name='unidaddecompra',
            constraint=models.UniqueConstraint(fields=('clave', 'unidad_de_opus_normalizada', 'del_catalogo'), name='unidad_de_compra_unica_por_clave'),
        ),
    ]

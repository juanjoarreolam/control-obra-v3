"""Unidades de compra compartidas por clave, con catálogo de nombres (ADR 0019), paso 1 de 3:
el catálogo y los campos nuevos, todavía vacíos. La 0012 los llena desde el insumo de cada unidad
y la 0013 suelta el insumo. Van en tres porque Postgres no altera una tabla con filas que la
misma transacción ya cambió."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0010_lote_de_cada_movimiento'),
        ('obras', '0007_sin_dia_definitivo'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='NombreDeUnidad',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nombre', models.CharField(max_length=40)),
                ('normalizado', models.CharField(max_length=40, unique=True)),
                ('revisado', models.BooleanField(default=False, help_text='Ya lo revisó el administrador.')),
            ],
            options={
                'verbose_name': 'nombre del catálogo de unidades',
                'verbose_name_plural': 'catálogo de unidades',
                'ordering': ['normalizado'],
            },
        ),
        migrations.RemoveConstraint(
            model_name='unidaddecompra',
            name='unidad_de_compra_unica_por_insumo',
        ),
        migrations.AddField(
            model_name='unidaddecompra',
            name='del_catalogo',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='unidades_de_compra', to='almacen.nombredeunidad'),
        ),
        migrations.AddField(
            model_name='unidaddecompra',
            name='clave',
            field=models.CharField(default='', max_length=100, verbose_name='clave del insumo'),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='unidaddecompra',
            name='unidad_de_opus',
            field=models.CharField(default='', help_text='Como la escribe el insumo con que se dio de alta.', max_length=40),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='unidaddecompra',
            name='unidad_de_opus_normalizada',
            field=models.CharField(default='', max_length=40),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='unidaddecompra',
            name='obra',
            field=models.ForeignKey(help_text='Desde la que se dio de alta.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='obras.obra'),
        ),
        migrations.AddField(
            model_name='unidaddecompra',
            name='dada_de_alta_por',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='unidaddecompra',
            name='revisada',
            field=models.BooleanField(default=False, help_text='Ya la revisó el administrador.'),
        ),
        migrations.AddField(
            model_name='cambiodeunidaddecompra',
            name='obra',
            field=models.ForeignKey(help_text='Desde la que se hizo.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='obras.obra'),
        ),
    ]

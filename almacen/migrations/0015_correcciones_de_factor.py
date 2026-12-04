"""Correcciones de factor de las unidades de compra (#369): compras propone y el administrador
autoriza o rechaza; a lo más una pendiente por unidad. Solo esquema: no hay nada que migrar."""

import django.core.validators
import django.db.models.deletion
from decimal import Decimal
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0014_unidad_por_omision'),
        ('obras', '0007_sin_dia_definitivo'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='CorreccionDeFactor',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('factor', models.DecimalField(decimal_places=10, max_digits=24, validators=[django.core.validators.MinValueValidator(Decimal('1E-10'))], verbose_name='factor propuesto')),
                ('motivo', models.TextField()),
                ('propuesta_en', models.DateTimeField(auto_now_add=True)),
                ('estado', models.CharField(choices=[('pendiente', 'Pendiente'), ('autorizada', 'Autorizada'), ('rechazada', 'Rechazada'), ('reemplazada', 'Reemplazada')], default='pendiente', max_length=12)),
                ('resuelta_en', models.DateTimeField(blank=True, null=True)),
                ('motivo_de_rechazo', models.TextField(blank=True)),
                ('obra', models.ForeignKey(help_text='Desde la que se propuso.', on_delete=django.db.models.deletion.PROTECT, related_name='+', to='obras.obra')),
                ('propuesta_por', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('resuelta_por', models.ForeignKey(blank=True, help_text='Quien la autorizó o la rechazó, o quien propuso la que la reemplazó.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('unidad', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='correcciones', to='almacen.unidaddecompra')),
            ],
            options={
                'verbose_name': 'corrección de factor',
                'verbose_name_plural': 'correcciones de factor',
                'ordering': ['-propuesta_en', '-pk'],
                'constraints': [models.UniqueConstraint(condition=models.Q(('estado', 'pendiente')), fields=('unidad',), name='una_correccion_pendiente_por_unidad')],
            },
        ),
    ]

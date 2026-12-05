"""Las fotos de una salida (de cero a cinco), en el bucket: la tabla guarda su clave. Solo
esquema: no hay nada que migrar."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0016_nombre_agregado_a_mano'),
    ]

    operations = [
        migrations.CreateModel(
            name='FotoDeSalida',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('clave', models.CharField(max_length=300)),
                ('salida', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='fotos', to='almacen.salida')),
            ],
            options={
                'verbose_name': 'foto de salida',
                'verbose_name_plural': 'fotos de salida',
                'ordering': ['pk'],
                'constraints': [models.UniqueConstraint(fields=('salida', 'clave'), name='foto_de_salida_unica')],
            },
        ),
    ]

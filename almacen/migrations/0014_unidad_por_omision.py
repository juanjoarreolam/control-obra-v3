"""Unidad por omisión (#361): la última unidad con que se capturó cada insumo en cada tipo de
documento. Arranca vacía: sin anotar, cada captura arranca en la de Opus."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0013_unidad_de_compra_sin_insumo'),
        ('presupuesto', '0009_nombre_corto_de_la_partida'),
    ]

    operations = [
        migrations.CreateModel(
            name='UnidadPorOmision',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo', models.CharField(choices=[('requisicion', 'requisición'), ('compra_previa', 'compra previa'), ('recepcion', 'recepción'), ('devolucion_a_proveedor', 'devolución a proveedor'), ('salida', 'salida'), ('devolucion_al_almacen', 'devolución al almacén'), ('envio_de_traspaso', 'envío de traspaso'), ('recepcion_de_traspaso', 'recepción de traspaso'), ('ajuste', 'ajuste'), ('conteo', 'conteo')], max_length=30)),
                ('anotada_en', models.DateTimeField(auto_now=True)),
                ('insumo', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='presupuesto.insumo')),
                ('unidad', models.ForeignKey(blank=True, help_text='Vacía: la de Opus.', null=True, on_delete=django.db.models.deletion.CASCADE, related_name='+', to='almacen.unidaddecompra')),
            ],
            options={
                'verbose_name': 'unidad por omisión',
                'verbose_name_plural': 'unidades por omisión',
                'constraints': [models.UniqueConstraint(fields=('insumo', 'tipo'), name='una_unidad_por_omision_por_insumo_y_tipo')],
            },
        ),
    ]

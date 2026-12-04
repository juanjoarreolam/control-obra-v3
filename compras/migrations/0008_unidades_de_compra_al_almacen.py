"""Compras suelta las unidades de compra, que ahora son del almacén
(`almacen/0003_unidades_de_compra`, que ya renombró las tablas). Solo cambia el estado: las
llaves foráneas de la base ya apuntan a la tabla renombrada.
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0003_unidades_de_compra'),
        ('compras', '0007_recepciones'),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveField(
                    model_name='cambiodeunidaddecompra',
                    name='quien',
                ),
                migrations.RemoveField(
                    model_name='cambiodeunidaddecompra',
                    name='unidad',
                ),
                migrations.RemoveConstraint(
                    model_name='unidaddecompra',
                    name='unidad_de_compra_unica_por_insumo',
                ),
                migrations.AlterField(
                    model_name='renglondecotizacion',
                    name='unidad_de_compra',
                    field=models.ForeignKey(blank=True, help_text='Vacía: en la unidad de Opus (o en la del artículo de la bolsa).', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='almacen.unidaddecompra'),
                ),
                migrations.AlterField(
                    model_name='renglondepedido',
                    name='unidad_de_compra',
                    field=models.ForeignKey(blank=True, help_text='Vacía: en la unidad de Opus (o en la del artículo de la bolsa).', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='almacen.unidaddecompra'),
                ),
                migrations.AlterField(
                    model_name='compraprevia',
                    name='unidad_de_compra',
                    field=models.ForeignKey(blank=True, help_text='Vacía: se capturó en la unidad de Opus.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='almacen.unidaddecompra'),
                ),
                migrations.AlterField(
                    model_name='renglonderequisicion',
                    name='unidad_de_compra',
                    field=models.ForeignKey(blank=True, help_text='Vacía: se capturó en la unidad de Opus.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='almacen.unidaddecompra'),
                ),
                migrations.DeleteModel(
                    name='CambioDeUnidadDeCompra',
                ),
                migrations.DeleteModel(
                    name='UnidadDeCompra',
                ),
            ],
        ),
    ]

"""Las unidades de compra pasan de `compras` al almacén, con las mismas filas.

El almacén (que está abajo de compras) también cuenta en ellas. Solo cambia de dueño el modelo:
las tablas se renombran (`compras_*` → `almacen_*`) sin copiar nada, los pk se conservan y las
llaves foráneas de compras siguen apuntando a la misma tabla. Los tipos de contenido también
cambian de app, para que lo que los use (permisos, historial) siga encontrándolos. El estado de
compras suelta los modelos en `compras/0008_unidades_de_compra_al_almacen`.
"""

import django.core.validators
import django.db.models.deletion
import django.db.models.functions.text
from decimal import Decimal
from django.conf import settings
from django.db import migrations, models

TABLAS = ["unidaddecompra", "cambiodeunidaddecompra"]


def _renombrar(de, a):
    return [
        migrations.RunSQL(
            f'ALTER TABLE "{de}_{tabla}" RENAME TO "{a}_{tabla}"',
            f'ALTER TABLE "{a}_{tabla}" RENAME TO "{de}_{tabla}"',
        )
        for tabla in TABLAS
    ]


def _mover_tipos(de, a):
    def mover(apps, schema_editor):
        ContentType = apps.get_model("contenttypes", "ContentType")
        for modelo in TABLAS:
            if not ContentType.objects.filter(app_label=a, model=modelo).exists():
                ContentType.objects.filter(app_label=de, model=modelo).update(app_label=a)

    return mover


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0002_imputacion_de_movimientos'),
        ('compras', '0007_recepciones'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('presupuesto', '0003_partidas_de_control'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=_renombrar("compras", "almacen"),
            state_operations=[
                migrations.CreateModel(
                    name='UnidadDeCompra',
                    fields=[
                        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                        ('nombre', models.CharField(max_length=40)),
                        ('factor', models.DecimalField(decimal_places=10, help_text='Cuántas unidades de Opus son una de esta unidad.', max_digits=24, validators=[django.core.validators.MinValueValidator(Decimal('1E-10'))])),
                        ('insumo', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='presupuesto.insumo')),
                    ],
                    options={
                        'verbose_name': 'unidad de compra',
                        'verbose_name_plural': 'unidades de compra',
                        'ordering': ['insumo', 'nombre'],
                    },
                ),
                migrations.CreateModel(
                    name='CambioDeUnidadDeCompra',
                    fields=[
                        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                        ('factor', models.DecimalField(decimal_places=10, max_digits=24)),
                        ('descripcion', models.CharField(max_length=300)),
                        ('cuando', models.DateTimeField(auto_now_add=True)),
                        ('quien', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                        ('unidad', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='cambios', to='almacen.unidaddecompra')),
                    ],
                    options={
                        'verbose_name': 'cambio de unidad de compra',
                        'verbose_name_plural': 'cambios de unidades de compra',
                        'ordering': ['-cuando', '-pk'],
                    },
                ),
                migrations.AddConstraint(
                    model_name='unidaddecompra',
                    constraint=models.UniqueConstraint(models.F('insumo'), django.db.models.functions.text.Lower('nombre'), name='unidad_de_compra_unica_por_insumo'),
                ),
            ],
        ),
        migrations.RunPython(_mover_tipos("compras", "almacen"), _mover_tipos("almacen", "compras")),
    ]

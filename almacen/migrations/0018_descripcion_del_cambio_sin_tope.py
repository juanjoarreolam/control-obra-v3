"""La descripción de un cambio de unidad de compra, sin tope: lleva dentro el motivo completo. Solo
esquema: lo ya guardado cabe igual."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0017_fotos_de_salida'),
    ]

    operations = [
        migrations.AlterField(
            model_name='cambiodeunidaddecompra',
            name='descripcion',
            field=models.TextField(),
        ),
    ]

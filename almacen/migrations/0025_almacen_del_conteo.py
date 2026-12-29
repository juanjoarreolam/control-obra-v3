"""El conteo pasa a ser del almacén: aquí, la columna, todavía vacía."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("almacen", "0024_movimiento_con_existencia_obligatoria")]

    operations = [
        migrations.AddField(
            model_name="conteo",
            name="almacen",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="almacen.almacen",
            ),
        ),
        migrations.AlterField(
            model_name="conteo",
            name="obra",
            field=models.ForeignKey(
                help_text="Desde la que se abrió: una de las que surte el almacén.",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="obras.obra",
            ),
        ),
    ]

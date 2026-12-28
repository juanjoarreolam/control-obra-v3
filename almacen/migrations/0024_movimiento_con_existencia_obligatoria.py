"""Todo movimiento es de una existencia: la 0023 ya se la puso a los que había."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("almacen", "0023_cada_obra_con_su_almacen")]

    operations = [
        migrations.AlterField(
            model_name="movimiento",
            name="existencia",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="almacen.existencia",
            ),
        ),
    ]

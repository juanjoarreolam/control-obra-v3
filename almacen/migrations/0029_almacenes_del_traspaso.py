"""Los dos almacenes de cada traspaso, por llenar en la que sigue: mientras tanto la versión
anterior sigue escribiendo solo sus dos obras.

Las columnas conservan estos nombres cuando el origen y el destino pasen a ser ellos: si quedaran
en `origen_id` y `destino_id`, la versión anterior escribiría en ellas el número de una obra, que
valdría por el de otro almacén."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("almacen", "0028_cada_inventario_inicial_con_sus_obras")]

    operations = [
        migrations.AddField(
            model_name="traspaso",
            name="almacen_origen",
            field=models.ForeignKey(
                db_column="almacen_de_origen_id",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="almacen.almacen",
            ),
        ),
        migrations.AddField(
            model_name="traspaso",
            name="almacen_destino",
            field=models.ForeignKey(
                db_column="almacen_de_destino_id",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="almacen.almacen",
            ),
        ),
    ]

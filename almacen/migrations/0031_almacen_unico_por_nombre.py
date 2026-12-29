"""El nombre de un almacén es único sin distinguir mayúsculas, como el de una empresa. La 0023 copió
el de cada obra tal cual, y dos obras se pueden llamar «Cumbres» y «CUMBRES»: el almacén de la que se
dio de alta después queda como si hubiera nacido hoy, con el siguiente libre, «CUMBRES (2)»."""

from itertools import count

import django.db.models.functions.text
from django.db import migrations, models


def sin_repetidos(apps, schema_editor):
    todos = list(apps.get_model("almacen", "Almacen").objects.order_by("pk"))
    tomados = {almacen.nombre.lower() for almacen in todos}
    vistos = set()
    for almacen in todos:
        if almacen.nombre.lower() in vistos:
            siguientes = (f"{almacen.nombre} ({n})" for n in count(2))
            almacen.nombre = next(uno for uno in siguientes if uno.lower() not in tomados)
            almacen.save(update_fields=["nombre"])
            tomados.add(almacen.nombre.lower())
        vistos.add(almacen.nombre.lower())


class Migration(migrations.Migration):
    dependencies = [("almacen", "0030_cada_traspaso_entre_dos_almacenes")]

    operations = [
        migrations.RunPython(sin_repetidos, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="almacen",
            name="nombre",
            field=models.CharField(max_length=140),
        ),
        migrations.AddConstraint(
            model_name="almacen",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("nombre"), name="almacen_unico_por_nombre"
            ),
        ),
    ]

"""El conteo es del almacén: a lo más uno abierto, y un inventario inicial, por almacén y no por obra
(spec #210, ticket #215). `obra` queda como la obra desde la que se abrió.

El almacén de cada conteo de antes es el de su obra, exacto: una obra con un conteo ya no cambia de
almacén. Va en una sola transacción, como la 0023: ningún conteo se abre entre el llenado y el
obligatorio. De regreso, mientras ningún almacén surta a dos obras."""

from importlib import import_module

import django.db.models.deletion
from django.db import migrations, models

_ABIERTO = models.Q(("estado__in", ("capturando", "por_autorizar")))
_INICIAL = models.Q(("inicial", True), models.Q(("estado", "rechazado"), _negated=True))


def llenar(apps, schema_editor):
    # La obra dada de alta por la versión anterior mientras se despliega aún no tiene el suyo.
    import_module("almacen.migrations.0022_almacenes").un_almacen_por_obra(apps, schema_editor)
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE almacen_conteo c
            SET almacen_id = s.almacen_id
            FROM almacen_obradelalmacen s
            WHERE s.obra_id = c.obra_id
            """
        )
        # Sin esto quedan pendientes los eventos de las llaves y no se puede cambiar la tabla.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


def exigir_que_nadie_comparta(apps, schema_editor):
    """Al revertir: el conteo de un almacén que surte a varias obras no es de una."""
    de_los_movimientos = import_module("almacen.migrations.0023_la_existencia_de_cada_movimiento")
    de_los_movimientos.exigir_que_nadie_comparta(apps, schema_editor)


class Migration(migrations.Migration):

    dependencies = [
        ("almacen", "0023_la_existencia_de_cada_movimiento"),
    ]

    operations = [
        migrations.AddField(
            model_name="conteo",
            name="almacen",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="almacen.almacen"),
        ),
        migrations.RunPython(llenar, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="conteo",
            name="almacen",
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="almacen.almacen"),
        ),
        migrations.AlterField(
            model_name="conteo",
            name="obra",
            field=models.ForeignKey(help_text="Desde la que se abrió: sus insumos nombran lo que se cuenta y dan su costo.", on_delete=django.db.models.deletion.PROTECT, related_name="+", to="obras.obra"),
        ),
        migrations.RemoveConstraint(model_name="conteo", name="un_conteo_abierto_por_obra"),
        migrations.RemoveConstraint(model_name="conteo", name="un_inventario_inicial_por_obra"),
        migrations.AddConstraint(
            model_name="conteo",
            constraint=models.UniqueConstraint(condition=_ABIERTO, fields=("almacen",), name="un_conteo_abierto_por_almacen"),
        ),
        migrations.AddConstraint(
            model_name="conteo",
            constraint=models.UniqueConstraint(condition=_INICIAL, fields=("almacen",), name="un_inventario_inicial_por_almacen"),
        ),
        # La última, porque al revertir es la primera: se niega sin deshacer nada.
        migrations.RunPython(migrations.RunPython.noop, exigir_que_nadie_comparta),
    ]

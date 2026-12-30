"""El inventario inicial es del almacén y su diferencia se reparte entre las obras que entran (spec
#210, ticket #216): qué obras entraron en cada uno (`ObraEnInventarioInicial`) y qué le tocó a cada
una (`ParteDelInventarioInicial`). La obra, única, sustituye a «un inventario inicial por almacén»:
puede haber otro por una obra que llegó después.

Los de antes son de una sola obra, la suya: entró ella, y cada movimiento de sus ajustes es entero
de ella. Así su consumo y sus compras previas dan las mismas cifras. Va en una sola transacción, como
la 0023. De regreso, mientras ningún almacén surta a dos obras."""

from importlib import import_module

import django.db.models.deletion
from django.db import migrations, models


def llenar(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    # En una base nueva todavía no hay tipos de contenido, ni movimientos.
    del_ajuste = list(
        ContentType.objects.filter(app_label="almacen", model="ajuste").values_list("pk", flat=True)
    )
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO almacen_obraeninventarioinicial (conteo_id, obra_id)
            SELECT c.id, c.obra_id
            FROM almacen_conteo c
            WHERE c.inicial AND c.estado IN ('cerrado', 'autorizado')
            ORDER BY c.id
            """
        )
        cursor.execute(
            """
            INSERT INTO almacen_partedelinventarioinicial (movimiento_id, obra_id, cantidad)
            SELECT m.id, c.obra_id, m.cantidad
            FROM almacen_movimiento m
            JOIN almacen_ajuste a ON a.id = m.origen_id
            JOIN almacen_conteo c ON c.id = a.conteo_id
            WHERE m.origen_tipo_id = ANY(%s) AND c.inicial
            ORDER BY m.id
            """,
            [del_ajuste],
        )
        # Sin esto quedan pendientes los eventos de las llaves y no se puede cambiar la tabla.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


def exigir_que_nadie_comparta(apps, schema_editor):
    """Al revertir: las partes de un almacén que surte a varias obras no caben en una."""
    de_los_movimientos = import_module("almacen.migrations.0023_la_existencia_de_cada_movimiento")
    de_los_movimientos.exigir_que_nadie_comparta(apps, schema_editor)


class Migration(migrations.Migration):

    dependencies = [
        ("almacen", "0024_el_conteo_es_del_almacen"),
    ]

    operations = [
        migrations.CreateModel(
            name="ObraEnInventarioInicial",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("conteo", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="almacen.conteo")),
                ("obra", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="obras.obra")),
            ],
            options={
                "verbose_name": "obra en un inventario inicial",
                "verbose_name_plural": "obras en un inventario inicial",
                "ordering": ["conteo", "obra"],
            },
        ),
        migrations.CreateModel(
            name="ParteDelInventarioInicial",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("cantidad", models.DecimalField(decimal_places=10, help_text="En unidad de Opus; siempre positiva.", max_digits=24)),
                ("movimiento", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="partes", to="almacen.movimiento")),
                ("obra", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="obras.obra")),
            ],
            options={
                "verbose_name": "parte del inventario inicial",
                "verbose_name_plural": "partes del inventario inicial",
                "ordering": ["movimiento", "obra"],
                "constraints": [
                    models.UniqueConstraint(fields=("movimiento", "obra"), name="una_parte_por_movimiento_y_obra"),
                    models.CheckConstraint(condition=models.Q(("cantidad__gt", 0)), name="parte_con_cantidad_positiva"),
                ],
            },
        ),
        migrations.RunPython(llenar, migrations.RunPython.noop),
        migrations.RemoveConstraint(model_name="conteo", name="un_inventario_inicial_por_almacen"),
        migrations.AlterField(
            model_name="conteo",
            name="inicial",
            field=models.BooleanField(default=False, help_text="Inventario inicial: fija las existencias del almacén al autorizarse."),
        ),
        # La última, porque al revertir es la primera: se niega sin deshacer nada.
        migrations.RunPython(migrations.RunPython.noop, exigir_que_nadie_comparta),
    ]

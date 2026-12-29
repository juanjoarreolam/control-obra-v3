"""Cada conteo que ya hay queda en el almacén que surte a la obra desde la que se abrió, y desde
aquí hay a lo más uno abierto por almacén, en lugar de por obra.

Mientras se despliega, la versión anterior pudo abrir uno sin almacén, y también en una obra que dio
de alta sin él después de la 0024: por eso cada obra recibe primero el suyo y los conteos se llenan
con la tabla tomada, para que no entre otro antes de que la base lo exija (como en la 0024). Son
pocos.
Al regresar vuelve a haber a lo más uno abierto por obra: la columna la quita la 0025."""

import itertools

import django.db.models.deletion
from django.db import migrations, models

ABIERTOS = models.Q(("estado__in", ("capturando", "por_autorizar")))
# De entrada y no al cambiar la columna: quien ya la leyó y va a escribir se trabaría con esto.
TOMAR = "LOCK TABLE almacen_conteo IN ACCESS EXCLUSIVE MODE"
OBRAS_SIN_ALMACEN = """
    SELECT o.id, o.nombre FROM obras_obra o
    WHERE NOT EXISTS (SELECT 1 FROM almacen_obradelalmacen l WHERE l.obra_id = o.id)
    ORDER BY o.id
"""
NUEVO_ALMACEN = """
    INSERT INTO almacen_almacen (nombre) VALUES (%s) ON CONFLICT (nombre) DO NOTHING RETURNING id
"""
LLENAR = [
    """
    UPDATE almacen_conteo c SET almacen_id = l.almacen_id
    FROM almacen_obradelalmacen l
    WHERE l.obra_id = c.obra_id AND c.almacen_id IS NULL
    """,
    # Revisa ya las llaves foráneas de lo escrito: Postgres no altera una tabla que las tiene por
    # revisar.
    "SET CONSTRAINTS ALL IMMEDIATE",
]


def llenar(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(TOMAR)
        cursor.execute(OBRAS_SIN_ALMACEN)
        for obra, nombre in cursor.fetchall():
            for n in itertools.count(1):  # el nombre pudo quedar tomado: «Torre Norte (2)»
                cursor.execute(NUEVO_ALMACEN, [nombre if n == 1 else f"{nombre} ({n})"])
                if nuevo := cursor.fetchone():
                    break
            cursor.execute(
                "INSERT INTO almacen_obradelalmacen (obra_id, almacen_id) VALUES (%s, %s)",
                [obra, nuevo[0]],
            )
        for sentencia in LLENAR:
            cursor.execute(sentencia)


class Migration(migrations.Migration):
    dependencies = [("almacen", "0025_almacen_del_conteo")]

    operations = [
        migrations.RunPython(llenar, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="conteo",
            name="almacen",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="almacen.almacen",
            ),
        ),
        migrations.RemoveConstraint(model_name="conteo", name="un_conteo_abierto_por_obra"),
        migrations.AddConstraint(
            model_name="conteo",
            constraint=models.UniqueConstraint(
                condition=ABIERTOS, fields=("almacen",), name="un_conteo_abierto_por_almacen"
            ),
        ),
    ]

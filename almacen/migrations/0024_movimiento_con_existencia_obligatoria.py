"""Todo movimiento es de una existencia: la 0023 ya se la puso a los que había.

Mientras se despliega, la versión anterior sigue atendiendo y pudo registrar movimientos sin
existencia, o dar de alta obras sin almacén, después de la 0023. Aquí se completan, con la tabla
tomada para que no entre otro antes de que la base los exija. Son pocos: el candado dura poco, y por
eso no va en la 0023, que recorre toda la historia."""

import itertools

import django.db.models.deletion
from django.db import migrations, models

# De entrada y no al cambiar la columna: quien ya la leyó y va a escribir se trabaría con esto.
TOMAR = "LOCK TABLE almacen_movimiento IN ACCESS EXCLUSIVE MODE"
OBRAS_SIN_ALMACEN = """
    SELECT o.id, o.nombre FROM obras_obra o
    WHERE NOT EXISTS (SELECT 1 FROM almacen_obradelalmacen l WHERE l.obra_id = o.id)
    ORDER BY o.id
"""
NUEVO_ALMACEN = """
    INSERT INTO almacen_almacen (nombre) VALUES (%s) ON CONFLICT (nombre) DO NOTHING RETURNING id
"""
COMPLETAR = [
    """
    INSERT INTO almacen_existencia (almacen_id, clave)
    SELECT DISTINCT l.almacen_id, i.clave
    FROM almacen_movimiento m
    JOIN presupuesto_insumo i ON i.id = m.insumo_id
    JOIN almacen_obradelalmacen l ON l.obra_id = i.obra_id
    WHERE m.existencia_id IS NULL
    ORDER BY l.almacen_id, i.clave
    ON CONFLICT (almacen_id, clave) DO NOTHING
    """,
    """
    UPDATE almacen_movimiento m
    SET existencia_id = e.id,
        obra_id = CASE
            WHEN t.app_label = 'almacen' AND t.model IN ('traspaso', 'ajuste') THEN NULL
            ELSE i.obra_id
        END
    FROM presupuesto_insumo i, almacen_obradelalmacen l, almacen_existencia e,
        django_content_type t
    WHERE m.existencia_id IS NULL AND i.id = m.insumo_id AND l.obra_id = i.obra_id
        AND t.id = m.origen_tipo_id AND e.almacen_id = l.almacen_id AND e.clave = i.clave
    """,
    # Revisa ya las llaves foráneas de lo escrito: Postgres no altera una tabla que las tiene por
    # revisar.
    "SET CONSTRAINTS ALL IMMEDIATE",
]


def completar(apps, schema_editor):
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
        for sentencia in COMPLETAR:
            cursor.execute(sentencia)


class Migration(migrations.Migration):
    dependencies = [("almacen", "0023_cada_obra_con_su_almacen")]

    operations = [
        migrations.RunPython(completar, migrations.RunPython.noop),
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

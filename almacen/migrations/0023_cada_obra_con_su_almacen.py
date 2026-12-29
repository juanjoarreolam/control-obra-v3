"""Cada obra que ya existe recibe su almacén, con su nombre, y sus movimientos pasan a él: a la
existencia de su clave y, si no son de un traspaso o de un ajuste, a su obra. El saldo, el valor y
el costo promedio de cada movimiento no se tocan: con una obra por almacén, la existencia de una
clave es la del insumo de siempre.

Al regresar se vacía lo que llenó, para poder volver a correrla. Si un almacén con movimientos ya
surte a varias obras se niega: sus saldos son de todas y, por insumo de cada obra, quedarían
falsos."""

from django.db import migrations

LLENAR = [
    "INSERT INTO almacen_almacen (nombre) SELECT nombre FROM obras_obra ORDER BY id",
    """
    INSERT INTO almacen_obradelalmacen (obra_id, almacen_id)
    SELECT o.id, a.id FROM obras_obra o JOIN almacen_almacen a ON a.nombre = o.nombre
    ORDER BY o.id
    """,
    """
    INSERT INTO almacen_existencia (almacen_id, clave)
    SELECT DISTINCT l.almacen_id, i.clave
    FROM almacen_movimiento m
    JOIN presupuesto_insumo i ON i.id = m.insumo_id
    JOIN almacen_obradelalmacen l ON l.obra_id = i.obra_id
    ORDER BY l.almacen_id, i.clave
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
    WHERE i.id = m.insumo_id AND l.obra_id = i.obra_id AND t.id = m.origen_tipo_id
        AND e.almacen_id = l.almacen_id AND e.clave = i.clave
    """,
]
VACIAR = [
    "UPDATE almacen_movimiento SET existencia_id = NULL, obra_id = NULL",
    "DELETE FROM almacen_existencia",
    "DELETE FROM almacen_obradelalmacen",
    "DELETE FROM almacen_almacen",
]
COMPARTIDOS_CON_MOVIMIENTOS = """
    SELECT count(*) FROM almacen_almacen a
    WHERE (SELECT count(*) FROM almacen_obradelalmacen l WHERE l.almacen_id = a.id) > 1
        AND EXISTS (
            SELECT 1 FROM almacen_movimiento m JOIN almacen_existencia e ON e.id = m.existencia_id
            WHERE e.almacen_id = a.id
        )
"""


def llenar(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        for sentencia in LLENAR:
            cursor.execute(sentencia)


def vaciar(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(COMPARTIDOS_CON_MOVIMIENTOS)
        (compartidos,) = cursor.fetchone()
        if compartidos:
            raise RuntimeError(
                f"No se revierte: {compartidos} almacén(es) con movimientos surten a varias obras "
                "y sus existencias no se pueden repartir entre ellas."
            )
        for sentencia in VACIAR:
            cursor.execute(sentencia)


class Migration(migrations.Migration):
    dependencies = [
        ("almacen", "0022_almacenes_y_existencias"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(llenar, vaciar)]

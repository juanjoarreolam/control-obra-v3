"""En cada inventario inicial que ya hay entró la obra desde la que se abrió, y de uno ya hecho
(autorizado, o cerrado, también los que se cerraban sin autorización) es suya toda la diferencia: una
parte por ajuste, con la cantidad y el importe de su movimiento. Así su consumo previo sigue siendo
el mismo cuando a su almacén se le conecte otra obra. Desde aquí una obra puede abrir otro, para las
que se conectaron después: se quita la restricción de uno por obra.

La tabla de conteos se toma de entrada, como en la 0026: quien está autorizando uno termina antes y
su diferencia también queda.

Al regresar se vacía lo que llenó. Se niega si en un almacén entró más de una obra: la versión
anterior solo sabe de un inventario inicial por obra, con toda su diferencia."""

from django.db import migrations, models

LLENAR = [
    "LOCK TABLE almacen_conteo IN ACCESS EXCLUSIVE MODE",
    """
    INSERT INTO almacen_obradelinventarioinicial (conteo_id, obra_id)
    SELECT id, obra_id FROM almacen_conteo WHERE inicial ORDER BY id
    """,
    """
    INSERT INTO almacen_partedeajuste (ajuste_id, obra_id, cantidad, importe)
    SELECT a.id, c.obra_id, m.cantidad, m.cantidad * m.costo_unitario
    FROM almacen_conteo c
    JOIN almacen_ajuste a ON a.conteo_id = c.id
    JOIN django_content_type t ON t.app_label = 'almacen' AND t.model = 'ajuste'
    JOIN almacen_movimiento m ON m.origen_tipo_id = t.id AND m.origen_id = a.id
    WHERE c.inicial AND c.estado IN ('cerrado', 'autorizado')
    ORDER BY a.id
    """,
    # Postgres no altera una tabla con llaves foráneas por revisar.
    "SET CONSTRAINTS ALL IMMEDIATE",
]
CON_VARIAS_OBRAS = """
    SELECT count(*) FROM (
        SELECT c.almacen_id
        FROM almacen_obradelinventarioinicial e JOIN almacen_conteo c ON c.id = e.conteo_id
        WHERE c.estado <> 'rechazado'
        GROUP BY c.almacen_id HAVING count(*) > 1
    ) almacenes
"""
VACIAR = [
    "DELETE FROM almacen_partedeajuste",
    "DELETE FROM almacen_obradelinventarioinicial",
    "SET CONSTRAINTS ALL IMMEDIATE",
]


def llenar(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        for sentencia in LLENAR:
            cursor.execute(sentencia)


def vaciar(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(CON_VARIAS_OBRAS)
        (almacenes,) = cursor.fetchone()
        if almacenes:
            raise RuntimeError(
                f"No se revierte: en {almacenes} almacén(es) entró más de una obra en su "
                "inventario inicial y su diferencia no se puede dejar toda a una."
            )
        for sentencia in VACIAR:
            cursor.execute(sentencia)


class Migration(migrations.Migration):
    dependencies = [
        ("almacen", "0027_obras_y_partes_del_inventario_inicial"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(llenar, migrations.RunPython.noop),
        migrations.RemoveConstraint(model_name="conteo", name="un_inventario_inicial_por_obra"),
        migrations.AlterField(
            model_name="conteo",
            name="inicial",
            field=models.BooleanField(
                default=False,
                help_text="Inventario inicial: fija las existencias del almacén al autorizarse.",
            ),
        ),
        # Al regresar corre primero: se niega antes de volver a poner la restricción.
        migrations.RunPython(migrations.RunPython.noop, vaciar),
    ]

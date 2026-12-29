"""Cada traspaso que ya hay queda entre los almacenes que surten a sus dos obras, y desde aquí su
origen y su destino son esos almacenes.

Mientras se despliega, la versión anterior pudo registrar uno sin ellos, y también en una obra que
dio de alta sin almacén: por eso cada obra recibe primero el suyo y los traspasos se llenan con la
tabla tomada, como en la 0026.

No borra ninguna columna. La versión anterior sigue atendiendo hasta que entra esta, y cuenta los
traspasos por recibir de cada obra en el menú de todas sus páginas: sin `destino_id` ninguna abriría
a quien edita el almacén. Las dos quedan con lo que tenían y admiten ir vacías:

- `origen_id` pasa a ser la de `enviado_desde`, la obra desde la que se envió;
- `destino_id` sale solo del estado de Django: nadie la vuelve a escribir. La borra una migración de
  la versión siguiente, con `ALTER TABLE almacen_traspaso DROP COLUMN destino_id`.

Al regresar, el origen y el destino vuelven a ser obras: las de sus insumos de cada lado o, si no
llevara renglones, la primera de cada almacén."""

import itertools

import django.db.models.deletion
from django.db import migrations, models

# De entrada y no al cambiar las columnas: quien ya la leyó y va a escribir se trabaría con esto.
TOMAR = "LOCK TABLE almacen_traspaso IN ACCESS EXCLUSIVE MODE"
OBRAS_SIN_ALMACEN = """
    SELECT o.id, o.nombre FROM obras_obra o
    WHERE NOT EXISTS (SELECT 1 FROM almacen_obradelalmacen l WHERE l.obra_id = o.id)
    ORDER BY o.id
"""
NUEVO_ALMACEN = """
    INSERT INTO almacen_almacen (nombre) VALUES (%s) ON CONFLICT (nombre) DO NOTHING RETURNING id
"""
LLENAR = """
    UPDATE almacen_traspaso t
    SET almacen_de_origen_id = o.almacen_id, almacen_de_destino_id = d.almacen_id
    FROM almacen_obradelalmacen o, almacen_obradelalmacen d
    WHERE o.obra_id = t.origen_id AND d.obra_id = t.destino_id
      AND (t.almacen_de_origen_id IS NULL OR t.almacen_de_destino_id IS NULL)
"""
VOLVER_A_LAS_OBRAS = """
    UPDATE almacen_traspaso t
    SET origen_id = COALESCE(
            (SELECT i.obra_id FROM almacen_renglondetraspaso r
             JOIN presupuesto_insumo i ON i.id = r.insumo_id
             WHERE r.traspaso_id = t.id ORDER BY r.id LIMIT 1),
            (SELECT MIN(l.obra_id) FROM almacen_obradelalmacen l
             WHERE l.almacen_id = t.almacen_de_origen_id)
        ),
        destino_id = COALESCE(
            (SELECT i.obra_id FROM almacen_renglondetraspaso r
             JOIN presupuesto_insumo i ON i.id = r.insumo_destino_id
             WHERE r.traspaso_id = t.id ORDER BY r.id LIMIT 1),
            (SELECT MIN(l.obra_id) FROM almacen_obradelalmacen l
             WHERE l.almacen_id = t.almacen_de_destino_id)
        )
"""
# Revisa ya las llaves foráneas de lo escrito: Postgres no altera una tabla que las tiene por
# revisar.
REVISAR = "SET CONSTRAINTS ALL IMMEDIATE"


def llenar(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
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
        cursor.execute(LLENAR)
        cursor.execute(REVISAR)


def volver_a_las_obras(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(VOLVER_A_LAS_OBRAS)
        cursor.execute(REVISAR)


def _obra(**kwargs):
    return models.ForeignKey(
        on_delete=django.db.models.deletion.PROTECT, related_name="+", to="obras.obra", **kwargs
    )


def _almacen(columna):
    return models.ForeignKey(
        db_column=columna,
        on_delete=django.db.models.deletion.PROTECT,
        related_name="+",
        to="almacen.almacen",
    )


class Migration(migrations.Migration):
    dependencies = [("almacen", "0029_almacenes_del_traspaso")]

    operations = [
        migrations.RunSQL(TOMAR, migrations.RunSQL.noop),
        # Desde aquí admiten ir vacías: la nueva no escribe el destino, y al regresar se llenan.
        # Con el nombre de su columna escrito, renombrar el campo no la renombra.
        migrations.AlterField(
            model_name="traspaso", name="origen", field=_obra(null=True, db_column="origen_id")
        ),
        migrations.AlterField(model_name="traspaso", name="destino", field=_obra(null=True)),
        migrations.RunPython(llenar, volver_a_las_obras),
        migrations.RemoveConstraint(model_name="traspaso", name="traspaso_entre_dos_obras"),
        migrations.RenameField(
            model_name="traspaso", old_name="origen", new_name="enviado_desde"
        ),
        migrations.SeparateDatabaseAndState(
            state_operations=[migrations.RemoveField(model_name="traspaso", name="destino")]
        ),
        migrations.RenameField(
            model_name="traspaso", old_name="almacen_origen", new_name="origen"
        ),
        migrations.RenameField(
            model_name="traspaso", old_name="almacen_destino", new_name="destino"
        ),
        migrations.AlterField(
            model_name="traspaso", name="origen", field=_almacen("almacen_de_origen_id")
        ),
        migrations.AlterField(
            model_name="traspaso", name="destino", field=_almacen("almacen_de_destino_id")
        ),
        migrations.AddConstraint(
            model_name="traspaso",
            constraint=models.CheckConstraint(
                condition=models.Q(("origen", models.F("destino")), _negated=True),
                name="traspaso_entre_dos_almacenes",
            ),
        ),
    ]

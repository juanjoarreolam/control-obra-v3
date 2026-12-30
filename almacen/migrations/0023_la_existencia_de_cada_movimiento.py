"""Cada movimiento dice qué existencia mueve (la clave de su insumo en el almacén de su obra) y de
qué obra es: el de una recepción, una devolución a proveedor, una salida o una devolución al
almacén, la de su insumo; el de un traspaso, un ajuste o un conteo es del almacén y queda sin obra
(spec #210, ticket #211; ADR 0039).

No recalcula `saldo`, `valor` ni `promedio`: con un almacén por obra, la clave en el almacén y el
insumo son uno a uno, y lo que cada movimiento guardó sigue valiendo tal cual, también sus
residuos de redondeo.

Va en una sola transacción a propósito, al revés que `presupuesto/0010`: agregar las columnas deja
tomada la tabla hasta el final, y ningún movimiento de la versión anterior, que sigue atendiendo
mientras se despliega, se cuela entre el llenado y el obligatorio. Los eventos pendientes de las
llaves que aquella evitaba se revisan aquí con `SET CONSTRAINTS ALL IMMEDIATE`, al terminar de
llenar.

De regreso se quitan las columnas y las cifras quedan intactas, mientras ningún almacén surta a
dos obras: con uno compartido, los saldos ya no son de un insumo, y se niega antes de deshacer
nada.
"""

from importlib import import_module

import django.db.models.deletion
from django.db import migrations, models


def llenar(apps, schema_editor):
    import_module("almacen.migrations.0022_almacenes").un_almacen_por_obra(apps, schema_editor)
    ContentType = apps.get_model("contenttypes", "ContentType")
    # En una base nueva todavía no hay tipos de contenido, ni movimientos.
    del_almacen = list(
        ContentType.objects.filter(
            app_label="almacen", model__in=["traspaso", "ajuste"]
        ).values_list("pk", flat=True)
    )
    with schema_editor.connection.cursor() as cursor:
        # Ya hay si solo se revirtió esta y se vuelve a aplicar.
        cursor.execute(
            """
            INSERT INTO almacen_existencia (almacen_id, clave)
            SELECT DISTINCT s.almacen_id, i.clave
            FROM presupuesto_insumo i
            JOIN almacen_obradelalmacen s ON s.obra_id = i.obra_id
            WHERE EXISTS (SELECT 1 FROM almacen_movimiento m WHERE m.insumo_id = i.id)
            ORDER BY s.almacen_id, i.clave
            ON CONFLICT DO NOTHING
            """
        )
        cursor.execute(
            """
            UPDATE almacen_movimiento m
            SET existencia_id = e.id,
                obra_id = CASE WHEN m.origen_tipo_id = ANY(%s) THEN NULL ELSE i.obra_id END
            FROM presupuesto_insumo i
            JOIN almacen_obradelalmacen s ON s.obra_id = i.obra_id
            JOIN almacen_existencia e ON e.almacen_id = s.almacen_id AND e.clave = i.clave
            WHERE i.id = m.insumo_id
            """,
            [del_almacen],
        )
        _comprobar(cursor, del_almacen)
        # Sin esto quedan pendientes los eventos de las llaves y no se puede cambiar la tabla.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


def _comprobar(cursor, del_almacen):
    """Lo que debe quedar cierto; si no, se deshace todo."""
    revisiones = [
        (
            "movimientos sin existencia",
            "SELECT count(*) FROM almacen_movimiento WHERE existencia_id IS NULL",
            [],
        ),
        (
            "existencias con movimientos de varios insumos",
            "SELECT count(*) FROM (SELECT 1 FROM almacen_movimiento GROUP BY existencia_id"
            " HAVING count(DISTINCT insumo_id) > 1) varias",
            [],
        ),
        (
            "movimientos con la obra que no les toca",
            "SELECT count(*) FROM almacen_movimiento"
            " WHERE (obra_id IS NULL) <> (origen_tipo_id = ANY(%s))",
            [del_almacen],
        ),
    ]
    for que, consulta, datos in revisiones:
        cursor.execute(consulta, datos)
        (cuantos,) = cursor.fetchone()
        if cuantos:
            raise RuntimeError(f"Al pasar los movimientos a su almacén hay {que}: {cuantos}.")


def exigir_que_nadie_comparta(apps, schema_editor):
    """Al revertir: con un almacén que surte a varias obras no hay a qué insumo regresar sus
    saldos."""
    Almacen = apps.get_model("almacen", "Almacen")
    ObraDelAlmacen = apps.get_model("almacen", "ObraDelAlmacen")
    varias = (
        ObraDelAlmacen.objects.order_by()
        .values("almacen")
        .annotate(cuantas=models.Count("pk"))
        .filter(cuantas__gt=1)
    )
    if almacen := Almacen.objects.filter(pk__in=varias.values("almacen")).first():
        obras = ", ".join(
            ObraDelAlmacen.objects.filter(almacen=almacen)
            .order_by("obra__nombre")
            .values_list("obra__nombre", flat=True)
        )
        raise RuntimeError(
            f"El almacén «{almacen.nombre}» surte a varias obras: {obras}. Con existencias "
            "compartidas, no se revierte."
        )


class Migration(migrations.Migration):

    dependencies = [
        ("almacen", "0022_almacenes"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.AddField(
            model_name="movimiento",
            name="existencia",
            field=models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="movimientos", to="almacen.existencia"),
        ),
        migrations.AddField(
            model_name="movimiento",
            name="obra",
            field=models.ForeignKey(blank=True, help_text="De qué obra es; vacía: del almacén (traspaso, ajuste o conteo).", null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="obras.obra"),
        ),
        migrations.RunPython(llenar, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="movimiento",
            name="existencia",
            field=models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name="movimientos", to="almacen.existencia"),
        ),
        migrations.RemoveIndex(
            model_name="movimiento",
            name="movimiento_por_insumo",
        ),
        migrations.AddIndex(
            model_name="movimiento",
            index=models.Index(fields=["existencia", "id"], name="movimiento_por_existencia"),
        ),
        migrations.AddConstraint(
            model_name="movimiento",
            constraint=models.CheckConstraint(condition=models.Q(("partida__isnull", True), ("obra__isnull", False), _connector="OR"), name="movimiento_con_partida_es_de_una_obra"),
        ),
        # La última, porque al revertir es la primera: se niega sin deshacer nada.
        migrations.RunPython(migrations.RunPython.noop, exigir_que_nadie_comparta),
    ]

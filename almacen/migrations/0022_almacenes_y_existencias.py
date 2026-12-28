"""El almacén deja de ser la obra (ADR 0038): el almacén con su nombre, la obra que surte, la
existencia de cada clave en un almacén, y en cada movimiento su existencia y su obra. Aquí solo el
esquema, con la existencia vacía; la 0023 la llena y la 0024 la hace obligatoria (en migraciones
aparte: Postgres no altera una tabla con llaves foráneas por revisar en la misma transacción)."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("almacen", "0021_quien_conto_el_conteo"),
        # La última de `obras`: una prueba que la regresa se lleva también estas, y al volver cada
        # obra que haya creado recibe su almacén.
        ("obras", "0013_ultimo_cambio_del_maistro"),
        ("presupuesto", "0015_textos_de_etiqueta_y_nuevo"),
    ]

    operations = [
        migrations.CreateModel(
            name="Almacen",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("nombre", models.CharField(max_length=140, unique=True)),
            ],
            options={
                "verbose_name": "almacén",
                "verbose_name_plural": "almacenes",
                "ordering": ["nombre"],
            },
        ),
        migrations.CreateModel(
            name="ObraDelAlmacen",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "obra",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="obras.obra",
                    ),
                ),
                (
                    "almacen",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="ligas",
                        to="almacen.almacen",
                    ),
                ),
            ],
            options={
                "verbose_name": "obra del almacén",
                "verbose_name_plural": "obras del almacén",
                "ordering": ["obra"],
            },
        ),
        migrations.CreateModel(
            name="Existencia",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("clave", models.CharField(max_length=100, verbose_name="clave del insumo")),
                (
                    "almacen",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="almacen.almacen",
                    ),
                ),
            ],
            options={
                "verbose_name": "existencia",
                "verbose_name_plural": "existencias",
                "ordering": ["almacen", "clave"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("almacen", "clave"), name="una_existencia_por_almacen_y_clave"
                    )
                ],
            },
        ),
        migrations.AddField(
            model_name="movimiento",
            name="existencia",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="almacen.existencia",
            ),
        ),
        migrations.AddField(
            model_name="movimiento",
            name="obra",
            field=models.ForeignKey(
                blank=True,
                help_text="De qué obra es. Vacía: del almacén (traspasos, ajustes y conteos).",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="obras.obra",
            ),
        ),
        migrations.AlterField(
            model_name="movimiento",
            name="partida",
            field=models.ForeignKey(
                blank=True,
                help_text="Imputación: la salida se carga a la partida de control y a su lote; una "
                "entrada con partida (devolución al almacén) le resta. Vacía: sin partida.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="presupuesto.partidadecontrol",
            ),
        ),
        migrations.RemoveIndex(model_name="movimiento", name="movimiento_por_insumo"),
        migrations.AddIndex(
            model_name="movimiento",
            index=models.Index(fields=["existencia", "id"], name="movimiento_por_existencia"),
        ),
    ]

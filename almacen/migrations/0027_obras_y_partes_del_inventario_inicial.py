"""Las obras que entran en cada inventario inicial y la parte de cada obra en cada uno de sus
ajustes. Solo esquema: la 0028 las llena con lo que ya hay."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("almacen", "0026_cada_conteo_con_su_almacen"),
        ("obras", "0013_ultimo_cambio_del_maistro"),
    ]

    operations = [
        migrations.CreateModel(
            name="ObraDelInventarioInicial",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "conteo",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="entrantes",
                        to="almacen.conteo",
                    ),
                ),
                (
                    "obra",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="obras.obra",
                    ),
                ),
            ],
            options={
                "verbose_name": "obra del inventario inicial",
                "verbose_name_plural": "obras del inventario inicial",
                "ordering": ["obra_id"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("conteo", "obra"), name="obra_una_vez_por_inventario_inicial"
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="ParteDeAjuste",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "cantidad",
                    models.DecimalField(
                        decimal_places=10,
                        help_text="En unidad de Opus; siempre positiva.",
                        max_digits=24,
                    ),
                ),
                (
                    "importe",
                    models.DecimalField(
                        decimal_places=20,
                        help_text="Cantidad × costo del movimiento, sin redondear y sin IVA "
                        "(`libro.IMPORTE`).",
                        max_digits=52,
                    ),
                ),
                (
                    "ajuste",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="partes",
                        to="almacen.ajuste",
                    ),
                ),
                (
                    "obra",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="obras.obra",
                    ),
                ),
            ],
            options={
                "verbose_name": "parte de ajuste",
                "verbose_name_plural": "partes de ajuste",
                "ordering": ["obra_id"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("ajuste", "obra"), name="una_parte_por_ajuste_y_obra"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("cantidad__gt", 0)),
                        name="parte_de_ajuste_con_cantidad_positiva",
                    ),
                ],
            },
        ),
    ]

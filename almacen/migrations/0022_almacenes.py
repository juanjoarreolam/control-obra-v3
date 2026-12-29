"""El almacén deja de ser la obra misma (spec #210, ticket #211; ADR 0039): `Almacen`, qué obras
surte (`ObraDelAlmacen`) y la `Existencia`, una clave en un almacén. Cada obra que ya existe recibe
el suyo, con su nombre, también la que no tiene movimientos. Los movimientos pasan a su existencia
en la siguiente.
"""

import django.db.models.deletion
from django.db import migrations, models


def _nombre_libre(Almacen, nombre):
    """Copia de `almacen.almacenes.nombre_libre` al escribir la migración."""
    ocupados = set(
        Almacen.objects.filter(nombre__startswith=nombre).values_list("nombre", flat=True)
    )
    libre, n = nombre, 1
    while libre in ocupados:
        n += 1
        libre = f"{nombre} ({n})"
    return libre


def un_almacen_por_obra(apps, schema_editor):
    """Un almacén a cada obra que no tiene. La 0023 lo repite, por una obra dada de alta entre las
    dos."""
    Obra = apps.get_model("obras", "Obra")
    Almacen = apps.get_model("almacen", "Almacen")
    ObraDelAlmacen = apps.get_model("almacen", "ObraDelAlmacen")
    con_almacen = ObraDelAlmacen.objects.values("obra")
    for pk, nombre in Obra.objects.exclude(pk__in=con_almacen).order_by("pk").values_list(
        "pk", "nombre"
    ):
        almacen = Almacen.objects.create(nombre=_nombre_libre(Almacen, nombre))
        ObraDelAlmacen.objects.create(obra_id=pk, almacen=almacen)


class Migration(migrations.Migration):

    dependencies = [
        ("almacen", "0021_quien_conto_el_conteo"),
        # La que ya pedía el almacén, y no la última de obras: así, las pruebas que regresan obras
        # a una anterior no deshacen esta.
        ("obras", "0007_sin_dia_definitivo"),
    ]

    operations = [
        migrations.CreateModel(
            name="Almacen",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("nombre", models.CharField(help_text="Cabe el de una obra más « (2)».", max_length=140)),
            ],
            options={
                "verbose_name": "almacén",
                "verbose_name_plural": "almacenes",
                "ordering": ["nombre"],
                "constraints": [
                    models.CheckConstraint(condition=~models.Q(nombre=""), name="almacen_con_nombre"),
                    models.UniqueConstraint(condition=~models.Q(nombre=""), fields=("nombre",), name="un_almacen_por_nombre"),
                ],
            },
        ),
        migrations.CreateModel(
            name="ObraDelAlmacen",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("almacen", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="surte", to="almacen.almacen")),
                ("obra", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="en_su_almacen", to="obras.obra")),
            ],
            options={
                "verbose_name": "obra del almacén",
                "verbose_name_plural": "obras del almacén",
                "ordering": ["almacen", "obra"],
            },
        ),
        migrations.CreateModel(
            name="Existencia",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("clave", models.CharField(max_length=100, verbose_name="clave del insumo")),
                ("almacen", models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name="existencias", to="almacen.almacen")),
            ],
            options={
                "verbose_name": "existencia",
                "verbose_name_plural": "existencias",
                "ordering": ["almacen", "clave"],
                "constraints": [
                    models.UniqueConstraint(fields=("almacen", "clave"), name="una_existencia_por_almacen_y_clave"),
                ],
            },
        ),
        migrations.RunPython(un_almacen_por_obra, migrations.RunPython.noop),
    ]

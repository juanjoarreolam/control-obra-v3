"""Cada movimiento guarda cómo deja al insumo (saldo, valor y costo promedio): la salida y el costo
promedio parten del último y ya no recorren la historia. Los existentes se llenan recorriendo la
historia de cada insumo en orden de pk, como lo hace `almacen.libro` desde ahora."""

from decimal import Decimal

from django.db import migrations, models

_DIEZ_DECIMALES = Decimal("1E-10")


def llenar(apps, schema_editor):
    Movimiento = apps.get_model("almacen", "Movimiento")
    cambiados = []
    insumo = None
    for movimiento in Movimiento.objects.order_by("insumo", "pk").iterator():
        if movimiento.insumo_id != insumo:
            insumo, cantidad, valor, promedio = movimiento.insumo_id, Decimal(0), Decimal(0), None
        signo = -1 if movimiento.sentido == "salida" else 1
        cantidad += signo * movimiento.cantidad
        valor += signo * movimiento.cantidad * movimiento.costo_unitario
        if cantidad > 0:
            promedio = (valor / cantidad).quantize(_DIEZ_DECIMALES)
        else:
            valor = Decimal(0)
        movimiento.saldo, movimiento.valor, movimiento.promedio = cantidad, valor, promedio
        cambiados.append(movimiento)
    Movimiento.objects.bulk_update(cambiados, ["saldo", "valor", "promedio"], batch_size=1000)


class Migration(migrations.Migration):
    dependencies = [
        ("almacen", "0007_inventario_inicial"),
    ]

    operations = [
        migrations.AddField(
            model_name="movimiento",
            name="saldo",
            field=models.DecimalField(
                decimal_places=10,
                default=0,
                help_text="Existencia tras el movimiento.",
                max_digits=24,
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="movimiento",
            name="valor",
            field=models.DecimalField(
                decimal_places=20,
                default=0,
                help_text="Valor de la existencia tras el movimiento.",
                max_digits=40,
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="movimiento",
            name="promedio",
            field=models.DecimalField(
                decimal_places=10,
                default=0,
                help_text="Costo promedio tras el movimiento.",
                max_digits=28,
            ),
            preserve_default=False,
        ),
        migrations.AddIndex(
            model_name="movimiento",
            index=models.Index(fields=["insumo", "id"], name="movimiento_por_insumo"),
        ),
        migrations.RunPython(llenar, migrations.RunPython.noop),
    ]

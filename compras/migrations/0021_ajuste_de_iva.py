from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("compras", "0020_logo_firma_y_uso_del_cfdi"),
    ]

    operations = [
        migrations.AddField(
            model_name="pedido",
            name="ajuste_de_iva",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0"),
                help_text="En pesos y con signo, lo que se suma al IVA calculado de todo el "
                "pedido; fijo al crearlo. Baja en proporción al IVA calculado de lo que sigue "
                "pedido.",
                max_digits=14,
                verbose_name="ajuste de IVA",
            ),
        ),
    ]

"""El último pedido del que se desligó cada factura (spec #172): en él se queda el pago que la nombra
si ya no cuenta. Sin datos que pasar: ningún pago de antes de la spec nombra una factura.
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("compras", "0042_quita_el_pago"),
    ]

    operations = [
        migrations.AddField(
            model_name="comprobante",
            name="ultimo_pedido",
            field=models.ForeignKey(
                help_text="El último pedido del que se desligó.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="compras.pedido",
            ),
        ),
    ]

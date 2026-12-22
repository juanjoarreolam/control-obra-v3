"""El pago a un proveedor como una transferencia con renglones (spec #172, ticket #173): la
transferencia, de una empresa a un proveedor, con su fecha, su referencia y su monto, y cada
renglón, de una factura o de un pedido sin factura, nunca los dos ni ninguno. Los pagos de antes
pasan a ellas en `0041`, y `0042` quita el modelo de antes.
"""

from decimal import Decimal

import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("compras", "0039_vigencia_de_la_cotizacion_en_el_renglon_de_pedido"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Transferencia",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("fecha", models.DateField()),
                (
                    "monto",
                    models.DecimalField(
                        decimal_places=4,
                        help_text="Con IVA.",
                        max_digits=18,
                        validators=[django.core.validators.MinValueValidator(Decimal("0.01"))],
                    ),
                ),
                (
                    "referencia",
                    models.CharField(help_text="De la transferencia o el cheque.", max_length=100),
                ),
                ("registrado_en", models.DateTimeField(auto_now_add=True)),
                (
                    "empresa",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="transferencias",
                        to="compras.empresa",
                    ),
                ),
                (
                    "proveedor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="transferencias",
                        to="compras.proveedor",
                    ),
                ),
                (
                    "registrado_por",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "transferencia",
                "verbose_name_plural": "transferencias",
                "ordering": ["fecha", "pk"],
            },
        ),
        migrations.CreateModel(
            name="RenglonDeTransferencia",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "monto",
                    models.DecimalField(
                        decimal_places=4,
                        help_text="Con IVA.",
                        max_digits=18,
                        validators=[django.core.validators.MinValueValidator(Decimal("0.01"))],
                    ),
                ),
                (
                    "folio_de_factura",
                    models.CharField(
                        blank=True,
                        help_text="El folio de factura capturado como texto en un pago sin "
                        "factura; solo se muestra.",
                        max_length=60,
                    ),
                ),
                (
                    "factura",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="pagos",
                        to="compras.comprobante",
                    ),
                ),
                (
                    "pedido",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="pagos_sin_factura",
                        to="compras.pedido",
                    ),
                ),
                (
                    "transferencia",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="renglones",
                        to="compras.transferencia",
                    ),
                ),
            ],
            options={
                "verbose_name": "renglón de transferencia",
                "verbose_name_plural": "renglones de transferencia",
                "ordering": ["transferencia", "pk"],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("factura__isnull", False), ("pedido__isnull", True)),
                            models.Q(("factura__isnull", True), ("pedido__isnull", False)),
                            _connector="OR",
                        ),
                        name="renglon_de_transferencia_de_una_factura_o_de_un_pedido",
                    )
                ],
            },
        ),
    ]

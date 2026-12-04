from django.db import migrations, models


class Migration(migrations.Migration):
    """Quita los validadores de la cantidad y del precio de la compra previa, que nunca corrían:
    los revisa `compras.previas`, con la regla de la carga y de la pantalla. No cambia la base."""

    dependencies = [
        ("compras", "0022_token_de_la_devolucion"),
    ]

    operations = [
        migrations.AlterField(
            model_name="compraprevia",
            name="cantidad",
            field=models.DecimalField(decimal_places=10, max_digits=24),
        ),
        migrations.AlterField(
            model_name="compraprevia",
            name="precio",
            field=models.DecimalField(
                decimal_places=4, help_text="Por unidad, sin IVA.", max_digits=18
            ),
        ),
    ]

"""La descripción del renglón de pedido, sin tope, como la del insumo que copia: varchar a text, que
en PostgreSQL no reescribe la tabla ni toca lo guardado."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("compras", "0046_comprobantes_sacados")]

    operations = [
        migrations.AlterField(
            model_name="renglondepedido",
            name="descripcion",
            field=models.TextField(help_text="La del insumo o el artículo al crear el pedido."),
        )
    ]

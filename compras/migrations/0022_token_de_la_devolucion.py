from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("compras", "0021_ajuste_de_iva"),
    ]

    operations = [
        migrations.AddField(
            model_name="devolucionaproveedor",
            name="token",
            field=models.UUIDField(
                editable=False,
                help_text="Del formulario que la registró: repetir el envío no registra otra. "
                "Las de antes del token no lo tienen.",
                null=True,
                unique=True,
            ),
        ),
    ]

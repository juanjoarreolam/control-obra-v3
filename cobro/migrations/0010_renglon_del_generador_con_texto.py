from django.db import migrations, models


class Migration(migrations.Migration):
    """El renglón del generador dice dónde en texto (`texto`), no una «ubicación»: en el
    vocabulario del proyecto la ubicación es el lote (CONTEXT.md, ADR 0011)."""

    dependencies = [
        ("cobro", "0009_borrador_que_reemplaza_a_la_cancelada"),
    ]

    operations = [
        migrations.RenameField(
            model_name="renglondelgenerador",
            old_name="ubicacion",
            new_name="texto",
        ),
        migrations.AlterField(
            model_name="renglondelgenerador",
            name="texto",
            field=models.CharField(max_length=200, verbose_name="dónde"),
        ),
    ]

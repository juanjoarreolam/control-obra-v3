"""El nombre corto opcional de una partida de control (#326, ADR 0018)."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('presupuesto', '0008_agrupador_del_renglon'),
    ]

    operations = [
        migrations.AddField(
            model_name='partidadecontrol',
            name='nombre_corto',
            field=models.CharField(blank=True, editable=False, help_text='El que le pone control de obra («Fierro», «Escaleras»); vacío, el de Opus. Solo nombra (ADR 0018).', max_length=120),
        ),
    ]

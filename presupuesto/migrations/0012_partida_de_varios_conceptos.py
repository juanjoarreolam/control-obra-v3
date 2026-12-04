"""Una partida de control puede juntar varios conceptos de un agrupador (#378, ADR 0020): no
tiene renglón propio, guarda su agrupador y sus conceptos. Las partidas que ya hay tienen su
renglón: ninguna es de varios conceptos, y no hay nada que llenar."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('presupuesto', '0011_presupuesto_de_la_partida_obligatorio'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='ConceptoDeLaPartida',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ],
            options={
                'verbose_name': 'concepto de la partida',
                'verbose_name_plural': 'conceptos de la partida',
            },
        ),
        migrations.AddField(
            model_name='partidadecontrol',
            name='agrupador',
            field=models.ForeignKey(editable=False, help_text='Solo en una partida de varios conceptos: el agrupador del que son sus conceptos. Le da su lote, su etiqueta propuesta y el inicio de su nombre (ADR 0020).', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='partidas_de_varios_conceptos', to='presupuesto.renglon'),
        ),
        migrations.AlterField(
            model_name='partidadecontrol',
            name='renglon',
            field=models.OneToOneField(help_text='El agrupador o el concepto que es la partida; vacío en una de varios conceptos.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='partida', to='presupuesto.renglon'),
        ),
        migrations.AddConstraint(
            model_name='partidadecontrol',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('agrupador__isnull', True), ('renglon__isnull', False)), models.Q(('agrupador__isnull', False), ('renglon__isnull', True)), _connector='OR'), name='partida_de_un_renglon_o_de_varios_conceptos'),
        ),
        migrations.AddField(
            model_name='conceptodelapartida',
            name='partida',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='conceptos', to='presupuesto.partidadecontrol'),
        ),
        migrations.AddField(
            model_name='conceptodelapartida',
            name='renglon',
            field=models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='en_la_partida', to='presupuesto.renglon'),
        ),
    ]

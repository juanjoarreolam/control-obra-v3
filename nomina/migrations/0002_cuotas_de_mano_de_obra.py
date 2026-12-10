"""Las cuotas de mano de obra (spec #36, ticket #51): lo pagado en un mes de IMSS, de Infonavit y
de impuesto sobre nómina por obra, una por obra, mes y tipo."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('nomina', '0001_nomina_semanal_y_previa'),
        ('obras', '0009_porcentaje_de_indirectos'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='CuotaDeManoDeObra',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('mes', models.DateField(help_text='El día 1 del mes.')),
                ('tipo', models.CharField(choices=[('imss', 'IMSS'), ('infonavit', 'Infonavit'), ('isn', 'Impuesto sobre nómina')], max_length=10)),
                ('monto', models.DecimalField(decimal_places=2, max_digits=16)),
                ('capturada_en', models.DateTimeField(auto_now=True)),
                ('capturada_por', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('obra', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='obras.obra')),
            ],
            options={
                'verbose_name': 'cuota de mano de obra',
                'verbose_name_plural': 'cuotas de mano de obra',
                'constraints': [models.UniqueConstraint(fields=('obra', 'mes', 'tipo'), name='una_cuota_por_mes_y_tipo'), models.CheckConstraint(condition=models.Q(('monto__gte', 0)), name='cuota_sin_monto_negativo'), models.CheckConstraint(condition=models.Q(('mes__day', 1)), name='cuota_del_dia_1_del_mes')],
            },
        ),
    ]

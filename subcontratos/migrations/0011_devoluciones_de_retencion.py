"""Las devoluciones de retención de la estimación de subcontrato (spec #3, ticket #12), y una
estimación enviada puede llevar importe cero (la que solo devuelve). Lo retenido que ya se
devolvió como retención sobrescrita en negativo pasa a devoluciones en `0012`."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('subcontratos', '0010_los_cambios_de_retencion_que_ya_habia'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='DevolucionDeRetencion',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('monto', models.DecimalField(decimal_places=2, max_digits=16, verbose_name='monto sin IVA')),
            ],
            options={
                'verbose_name': 'devolución de retención',
                'verbose_name_plural': 'devoluciones de retención',
                'ordering': ['estimacion', 'pk'],
            },
        ),
        migrations.RemoveConstraint(
            model_name='estimaciondesubcontrato',
            name='estimacion_enviada_congelada',
        ),
        migrations.AlterField(
            model_name='retenciondelaestimacion',
            name='sobrescrita',
            field=models.DecimalField(decimal_places=2, help_text='De cero o más: lo retenido se regresa con una devolución de retención.', max_digits=16, null=True),
        ),
        migrations.AddConstraint(
            model_name='estimaciondesubcontrato',
            constraint=models.CheckConstraint(condition=models.Q(('estado', 'borrador'), models.Q(('amortizacion_calculada__isnull', False), ('enviada_en__isnull', False), ('enviada_por__isnull', False), ('fin__isnull', False), ('importe__gte', 0), ('inicio__isnull', False), ('iva__isnull', False), ('liquido__gte', 0), ('monto_del_contrato__isnull', False), ('por_amortizar_inicial__isnull', False), ('por_descontar__gte', 0), ('tasa_de_iva__isnull', False)), _connector='OR'), name='estimacion_enviada_congelada'),
        ),
        migrations.AddField(
            model_name='devolucionderetencion',
            name='estimacion',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='devoluciones', to='subcontratos.estimaciondesubcontrato'),
        ),
        migrations.AddField(
            model_name='devolucionderetencion',
            name='retencion',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='subcontratos.retenciondelcontrato'),
        ),
        migrations.AddConstraint(
            model_name='devolucionderetencion',
            constraint=models.CheckConstraint(condition=models.Q(('monto__gt', 0)), name='devolucion_de_retencion_positiva'),
        ),
    ]

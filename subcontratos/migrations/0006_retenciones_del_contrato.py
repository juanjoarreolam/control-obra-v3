"""Las retenciones al contratista pasan a ser una lista (spec #3, ticket #10), en tres pasos para
que los datos no se muevan en la misma transacción que cambia las tablas: aquí las tablas nuevas y
las condiciones de la base sin la retención única; en `0007`, lo que había pasa a la lista; en
`0008`, se quitan la retención única del contrato y la de la estimación."""

import django.db.models.deletion
import django.db.models.functions.text
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('subcontratos', '0005_tasa_de_iva_de_los_pagos_del_anticipo'),
    ]

    operations = [
        migrations.CreateModel(
            name='RetencionDeLaEstimacion',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('calculada', models.DecimalField(decimal_places=2, help_text='Vacía en el borrador.', max_digits=16, null=True)),
                ('sobrescrita', models.DecimalField(decimal_places=2, help_text='Negativa: liberación de retención.', max_digits=16, null=True)),
                ('motivo', models.TextField(blank=True)),
            ],
            options={
                'verbose_name': 'retención de la estimación',
                'verbose_name_plural': 'retenciones de la estimación',
                'ordering': ['estimacion', 'retencion'],
            },
        ),
        migrations.CreateModel(
            name='RetencionDelContrato',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nombre', models.CharField(max_length=80)),
                ('porcentaje', models.DecimalField(decimal_places=2, max_digits=5, verbose_name='% de retención')),
                ('retenido_al_alta', models.DecimalField(decimal_places=2, default=0, max_digits=16, verbose_name='retenido a la fecha de alta')),
            ],
            options={
                'verbose_name': 'retención del contrato',
                'verbose_name_plural': 'retenciones del contrato',
                'ordering': ['contrato', 'pk'],
            },
        ),
        migrations.RemoveConstraint(
            model_name='contratoconcontratista',
            name='porcentajes_del_contrato_con_contratista',
        ),
        migrations.RemoveConstraint(
            model_name='contratoconcontratista',
            name='saldos_a_la_fecha_de_alta_no_negativos',
        ),
        migrations.RemoveConstraint(
            model_name='estimaciondesubcontrato',
            name='estimacion_enviada_congelada',
        ),
        migrations.RemoveConstraint(
            model_name='estimaciondesubcontrato',
            name='retencion_de_subcontrato_sobrescrita_con_motivo',
        ),
        migrations.AddConstraint(
            model_name='contratoconcontratista',
            constraint=models.CheckConstraint(condition=models.Q(('iva__gte', 0), ('iva__lte', 100)), name='porcentajes_del_contrato_con_contratista'),
        ),
        migrations.AddConstraint(
            model_name='contratoconcontratista',
            constraint=models.CheckConstraint(condition=models.Q(('anticipo_por_amortizar__gte', 0), ('ya_estimado__gte', 0)), name='saldos_a_la_fecha_de_alta_no_negativos'),
        ),
        migrations.AddConstraint(
            model_name='estimaciondesubcontrato',
            constraint=models.CheckConstraint(condition=models.Q(('estado', 'borrador'), models.Q(('amortizacion_calculada__isnull', False), ('enviada_en__isnull', False), ('enviada_por__isnull', False), ('fin__isnull', False), ('importe__gt', 0), ('inicio__isnull', False), ('iva__isnull', False), ('liquido__gte', 0), ('monto_del_contrato__isnull', False), ('por_amortizar_inicial__isnull', False), ('por_descontar__gte', 0), ('tasa_de_iva__isnull', False)), _connector='OR'), name='estimacion_enviada_congelada'),
        ),
        migrations.AddField(
            model_name='retenciondelaestimacion',
            name='estimacion',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='retenciones', to='subcontratos.estimaciondesubcontrato'),
        ),
        migrations.AddField(
            model_name='retenciondelcontrato',
            name='contrato',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='retenciones', to='subcontratos.contratoconcontratista'),
        ),
        migrations.AddField(
            model_name='retenciondelaestimacion',
            name='retencion',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='subcontratos.retenciondelcontrato'),
        ),
        migrations.AddConstraint(
            model_name='retenciondelcontrato',
            constraint=models.UniqueConstraint(models.F('contrato'), django.db.models.functions.text.Lower('nombre'), name='un_nombre_por_retencion_del_contrato'),
        ),
        migrations.AddConstraint(
            model_name='retenciondelcontrato',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('nombre', ''), _negated=True), ('porcentaje__gte', 0), ('porcentaje__lte', 100)), name='retencion_del_contrato_con_nombre_y_porcentaje'),
        ),
        migrations.AddConstraint(
            model_name='retenciondelcontrato',
            constraint=models.CheckConstraint(condition=models.Q(('retenido_al_alta__gte', 0)), name='retenido_al_alta_no_negativo'),
        ),
        migrations.AddConstraint(
            model_name='retenciondelaestimacion',
            constraint=models.UniqueConstraint(fields=('estimacion', 'retencion'), name='una_vez_cada_retencion_por_estimacion'),
        ),
        migrations.AddConstraint(
            model_name='retenciondelaestimacion',
            constraint=models.CheckConstraint(condition=models.Q(('sobrescrita__isnull', True), models.Q(('motivo', ''), _negated=True), _connector='OR'), name='retencion_de_la_estimacion_sobrescrita_con_motivo'),
        ),
    ]

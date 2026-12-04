"""Validación del avance reportado (#225): el estado del reporte de un externo, quién lo validó
o ajustó y cuándo, y la fecha de validación. Lo ya capturado (todo de internos, validado al
capturarse) queda validado el día de su captura: `fecha_de_validacion = fecha`."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def validadas_el_dia_de_su_captura(apps, schema_editor):
    CapturaDeAvance = apps.get_model("avance", "CapturaDeAvance")
    CapturaDeAvance.objects.filter(validada=True).update(fecha_de_validacion=models.F("fecha"))


class Migration(migrations.Migration):

    dependencies = [
        ('avance', '0002_saldo_inicial_de_avance'),
        ('obras', '0004_semana_de_la_obra'),
        ('presupuesto', '0007_viviendas'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='capturadeavance',
            name='ajusta_a',
            field=models.OneToOneField(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='ajuste', to='avance.capturadeavance'),
        ),
        migrations.AddField(
            model_name='capturadeavance',
            name='comentario_del_ajuste',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='capturadeavance',
            name='estado',
            field=models.CharField(blank=True, choices=[('pendiente', 'Por validar'), ('aceptado', 'Aceptado'), ('ajustado', 'Ajustado'), ('reemplazado', 'Reemplazado'), ('superado', 'Superado')], max_length=12),
        ),
        migrations.AddField(
            model_name='capturadeavance',
            name='fecha_de_validacion',
            field=models.DateField(help_text='Desde cuándo cuenta para pagos y estimaciones; vacía sin validar.', null=True),
        ),
        migrations.AddField(
            model_name='capturadeavance',
            name='paso_ajustado',
            field=models.PositiveSmallIntegerField(choices=[(0, '0 %'), (25, '25 %'), (50, '50 %'), (75, '75 %'), (100, '100 %')], help_text='El paso al que se ajustó el reporte.', null=True),
        ),
        migrations.AddField(
            model_name='capturadeavance',
            name='validada_en',
            field=models.DateTimeField(null=True),
        ),
        migrations.AddField(
            model_name='capturadeavance',
            name='validada_por',
            field=models.ForeignKey(help_text='Quien aceptó o ajustó el reporte.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.RunPython(validadas_el_dia_de_su_captura, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='capturadeavance',
            constraint=models.UniqueConstraint(condition=models.Q(('estado', 'pendiente')), fields=('partida', 'lote'), name='un_reporte_pendiente_por_pareja', nulls_distinct=False),
        ),
        migrations.AddConstraint(
            model_name='capturadeavance',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('fecha_de_validacion__isnull', False), ('validada', True)), models.Q(('fecha_de_validacion__isnull', True), ('validada', False)), _connector='OR'), name='validada_con_fecha_de_validacion'),
        ),
        migrations.AddConstraint(
            model_name='capturadeavance',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('estado__in', ['', 'aceptado']), ('validada', True)), models.Q(models.Q(('estado__in', ['', 'aceptado']), _negated=True), ('validada', False)), _connector='OR'), name='solo_cuenta_lo_validado'),
        ),
        migrations.AddConstraint(
            model_name='capturadeavance',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('estado', 'ajustado'), _negated=True), models.Q(('paso_ajustado__isnull', False), ('validada_por__isnull', False)), _connector='OR'), name='ajustado_a_un_paso'),
        ),
    ]

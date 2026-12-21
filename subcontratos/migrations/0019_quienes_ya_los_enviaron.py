"""Quien envió un contrato con contratista en borrador o por autorizar, o una estimación de
subcontrato por autorizar, queda entre quienes intervinieron: así un rechazo o un reenvío posterior
no lo pierde como autor. De lo que ya estaba en curso no consta quién lo llenó: lo protegen solo
quien lo creó y quien lo envió. Lo autorizado no cambia: ya no se autoriza otra vez."""

from django.db import migrations


def copiar_a_quienes_lo_enviaron(apps, schema_editor):
    Contrato = apps.get_model('subcontratos', 'ContratoConContratista')
    Estimacion = apps.get_model('subcontratos', 'EstimacionDeSubcontrato')
    en_curso = Contrato.objects.filter(
        estado__in=['borrador', 'por_autorizar'], enviado_por__isnull=False
    )
    for contrato in en_curso:
        contrato.intervinieron.add(contrato.enviado_por_id)
    por_autorizar = Estimacion.objects.filter(estado='por_autorizar', enviada_por__isnull=False)
    for estimacion in por_autorizar:
        estimacion.intervinieron.add(estimacion.enviada_por_id)


class Migration(migrations.Migration):

    dependencies = [
        ('subcontratos', '0018_quienes_intervinieron'),
    ]

    operations = [
        migrations.RunPython(copiar_a_quienes_lo_enviaron, migrations.RunPython.noop),
    ]

"""Quienes llenaron o enviaron un contrato con contratista o una estimación de subcontrato: con quien
creó el contrato y quien envió cada uno, sus autores, que no los autorizan salvo dirección. Solo
esquema; la siguiente copia a quienes ya los habían enviado."""

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('subcontratos', '0017_tope_de_los_dias_de_credito'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='contratoconcontratista',
            name='intervinieron',
            field=models.ManyToManyField(blank=True, help_text='Quienes lo llenaron o lo enviaron en cualquier momento (ni un rechazo ni un reenvío los borra): con quien lo creó y quien lo envió, sus autores, que no lo autorizan salvo dirección.', related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='estimaciondesubcontrato',
            name='intervinieron',
            field=models.ManyToManyField(blank=True, help_text='Quienes la llenaron o la enviaron en cualquier momento (ni un rechazo ni un reenvío los borra): con quien la envió, sus autores, que no la autorizan salvo dirección.', related_name='+', to=settings.AUTH_USER_MODEL),
        ),
    ]

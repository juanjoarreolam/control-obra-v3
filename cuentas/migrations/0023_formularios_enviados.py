"""El registro común de formularios ya enviados (spec #61, ticket #64; ADR 0032): un renglón por
token apartado, con su formulario, lo que registró, quién y cuándo."""

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('cuentas', '0022_los_articulos_de_indirectos_en_editar_requisiciones'),
    ]

    operations = [
        migrations.CreateModel(
            name='FormularioEnviado',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('token', models.UUIDField(unique=True)),
                ('clase', models.CharField(help_text='La clase de formulario, como la da su pantalla: «pedido nuevo».', max_length=80)),
                ('de', models.PositiveBigIntegerField(help_text='El pk del documento o de la obra de la pantalla del formulario.')),
                ('registrado', models.PositiveBigIntegerField(help_text='El pk del documento al que lleva el segundo envío; vacío, a ninguno.', null=True)),
                ('enviado_en', models.DateTimeField(default=django.utils.timezone.now)),
                ('enviado_por', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'formulario enviado',
                'verbose_name_plural': 'formularios enviados',
            },
        ),
    ]

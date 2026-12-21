"""Cada intento fallido dice de qué pantalla es: los de «Cambiar contraseña» se cuentan aparte de
los de la entrada (ADR 0004). Los que ya están son de la entrada. El valor por omisión va también
en la base: mientras se despliega, la versión anterior sigue anotando sin esta columna."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('cuentas', '0024_la_facultad_de_subir_facturas_valida_proveedores'),
    ]

    operations = [
        migrations.AddField(
            model_name='intentofallido',
            name='pantalla',
            field=models.CharField(choices=[('entrada', 'Entrada'), ('cambio', 'Cambiar contraseña')], db_default='entrada', default='entrada', help_text='Cada una cuenta los suyos.', max_length=10),
        ),
    ]

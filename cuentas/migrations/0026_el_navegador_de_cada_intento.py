"""Cada intento fallido dice desde qué navegador conocido se hizo: el de un navegador donde ese
usuario ya entró lleva su propia cuenta (ADR 0004). Los que ya están son de navegadores
desconocidos, como los que se anoten sin la cookie. El valor por omisión va también en la base:
mientras se despliega, la versión anterior sigue anotando sin esta columna. Sin índice nuevo: el de
(usuario, -creado) basta. El día del despliegue nadie tiene la cookie; cada quien la recibe la
próxima vez que entre, y las sesiones abiertas siguen abiertas."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('cuentas', '0025_los_intentos_de_cada_pantalla'),
    ]

    operations = [
        migrations.AddField(
            model_name='intentofallido',
            name='navegador',
            field=models.CharField(blank=True, db_default='', default='', help_text='El navegador conocido; vacío, uno desconocido.', max_length=32),
        ),
    ]

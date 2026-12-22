"""El inventario inicial de una obra es uno, sin contar los rechazados: uno rechazado no cuenta
como el de la obra y se puede abrir otro. Solo esquema: quita el índice y lo vuelve a poner con la
condición nueva; ninguno está rechazado al desplegar, así que no falla por los datos."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0018_descripcion_del_cambio_sin_tope'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='conteo',
            name='un_inventario_inicial_por_obra',
        ),
        migrations.AddConstraint(
            model_name='conteo',
            constraint=models.UniqueConstraint(condition=models.Q(('inicial', True), models.Q(('estado', 'rechazado'), _negated=True)), fields=('obra',), name='un_inventario_inicial_por_obra'),
        ),
        migrations.AlterField(
            model_name='conteo',
            name='inicial',
            field=models.BooleanField(default=False, help_text='Inventario inicial: fija las existencias de la obra al autorizarse, una vez.'),
        ),
    ]

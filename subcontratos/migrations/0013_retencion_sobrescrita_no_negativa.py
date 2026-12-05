"""La retención de una estimación se sobrescribe con cero o más (spec #3, ticket #12): lo retenido
se devuelve con una devolución de retención. Va aparte de `0012`, que deja las negativas en cero,
para no cambiar la tabla en la misma transacción que sus datos."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('subcontratos', '0012_liberaciones_a_devoluciones'),
    ]

    operations = [
        migrations.AddConstraint(
            model_name='retenciondelaestimacion',
            constraint=models.CheckConstraint(condition=models.Q(('sobrescrita__isnull', True), ('sobrescrita__gte', 0), _connector='OR'), name='retencion_de_la_estimacion_sobrescrita_no_negativa'),
        ),
    ]

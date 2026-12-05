"""Un cambio al contrato agrega una retención al contratista, le cambia el % a una o quita una
(spec #3, ticket #13): cada modificación de una retención nombra cuál (`retencion` y `nombre`) y
el % del que pasa (`porcentaje_anterior`). Lo que ya había lo pasa `0010`, aparte, para que los
datos no se muevan en la misma transacción que cambia las tablas."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('subcontratos', '0008_sin_la_retencion_unica'),
    ]

    operations = [
        migrations.AddField(
            model_name='modificaciondelcambio',
            name='nombre',
            field=models.CharField(blank=True, max_length=80),
        ),
        migrations.AddField(
            model_name='modificaciondelcambio',
            name='porcentaje_anterior',
            field=models.DecimalField(decimal_places=2, max_digits=5, null=True),
        ),
        migrations.AddField(
            model_name='modificaciondelcambio',
            name='retencion',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='subcontratos.retenciondelcontrato'),
        ),
        migrations.AlterField(
            model_name='modificaciondelcambio',
            name='que',
            field=models.CharField(choices=[('entra', 'Entra al alcance'), ('sale', 'Sale del alcance'), ('precio', 'Precio'), ('iva', '% de IVA'), ('retencion', '% de retención'), ('retencion_nueva', 'Retención nueva'), ('sin_retencion', 'Retención que se quita'), ('anticipo', 'Anticipo nuevo'), ('sin_anticipo', 'Anticipo que se quita')], max_length=20),
        ),
    ]

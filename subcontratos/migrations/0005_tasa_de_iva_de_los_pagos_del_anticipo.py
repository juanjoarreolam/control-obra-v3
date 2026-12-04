"""Cada pago del anticipo guarda la tasa de IVA con que se pagó (spec #846, ADR 0028). Los que ya
existen se llenan con el IVA que su contrato tiene al migrar: es el correcto en todo contrato que
no cambió de IVA después de pagar su anticipo (los demás se cuentan antes de liberar la spec). Los
de una estimación quedan vacíos: la estimación ya congela su tasa. Ya llenos, la base exige la
tasa en el pago del anticipo y la deja vacía en el de una estimación."""

from django.db import migrations, models
from django.db.models import OuterRef, Subquery


def llenar(apps, schema_editor):
    ContratoConContratista = apps.get_model("subcontratos", "ContratoConContratista")
    PagoDelContrato = apps.get_model("subcontratos", "PagoDelContrato")
    del_contrato = ContratoConContratista.objects.filter(pk=OuterRef("contrato")).values("iva")
    PagoDelContrato.objects.filter(estimacion__isnull=True).update(
        tasa_de_iva=Subquery(del_contrato)
    )


class Migration(migrations.Migration):
    dependencies = [
        ("subcontratos", "0004_tasa_de_iva_del_pago"),
    ]

    operations = [
        migrations.RunPython(llenar, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="pagodelcontrato",
            constraint=models.CheckConstraint(
                condition=models.Q(estimacion__isnull=True, tasa_de_iva__isnull=False)
                | models.Q(estimacion__isnull=False, tasa_de_iva__isnull=True),
                name="tasa_de_iva_solo_del_pago_del_anticipo",
            ),
        ),
    ]

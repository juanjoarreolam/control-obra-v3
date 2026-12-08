"""Cada anticipo del contrato guarda el cambio al contrato que lo agregó (spec #35, ticket #49): el
pasivo del reporte de pagos cuenta un anticipo desde la autorización de su contrato o desde la del
cambio que lo agregó. Vacío, entró con el alta.

Los anticipos que ya había: la app no guardaba qué cambio agregó cada uno, pero cada cambio
autorizado guardó el monto y la fecha de cada anticipo que agregó, y su autorización creó el
anticipo después de los que ya tenía el contrato (con un pk mayor). Así que, del cambio autorizado
más reciente al más antiguo, cada anticipo que agregó se liga al anticipo de su contrato con ese
monto y esa fecha que aún no tiene cambio, el de pk mayor: un anticipo igual a uno del alta se lo
lleva el cambio, y el del alta se queda sin cambio. Un anticipo que un cambio agregó y otro quitó
ya no está (quitar lo borra): su fila no liga nada. De regreso, el campo se va con lo que tenía."""

from collections import defaultdict

import django.db.models.deletion
from django.db import migrations, models


def ligar_al_cambio(apps, schema_editor):
    AnticipoDelContrato = apps.get_model("subcontratos", "AnticipoDelContrato")
    ModificacionDelCambio = apps.get_model("subcontratos", "ModificacionDelCambio")
    filas = list(
        ModificacionDelCambio.objects.filter(que="anticipo", cambio__estado="autorizado")
        .select_related("cambio")
        .order_by("-cambio__resuelto_en", "-cambio__numero", "-pk")
    )
    sin_cambio = defaultdict(list)  # por contrato, del pk mayor al menor
    for anticipo in AnticipoDelContrato.objects.filter(
        contrato__in={f.cambio.contrato_id for f in filas}
    ).order_by("-pk"):
        sin_cambio[anticipo.contrato_id].append(anticipo)
    for fila in filas:
        suyos = sin_cambio[fila.cambio.contrato_id]
        agregado = next(
            (a for a in suyos if (a.monto, a.fecha) == (fila.monto, fila.fecha)), None
        )
        if agregado is None:
            continue
        suyos.remove(agregado)
        agregado.cambio_id = fila.cambio_id
        agregado.save(update_fields=["cambio"])


class Migration(migrations.Migration):
    dependencies = [
        ("subcontratos", "0015_fechas_puestas_en_pagos"),
    ]

    operations = [
        migrations.AddField(
            model_name="anticipodelcontrato",
            name="cambio",
            field=models.ForeignKey(
                blank=True,
                help_text="El cambio al contrato que lo agregó; vacío, entró con el alta.",
                null=True,
                on_delete=django.db.models.deletion.RESTRICT,
                related_name="anticipos_que_agrego",
                to="subcontratos.cambioalcontrato",
            ),
        ),
        migrations.RunPython(ligar_al_cambio, migrations.RunPython.noop),
    ]

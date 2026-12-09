"""Cada anticipo del contrato guarda el cambio al contrato que lo agregó (spec #35, ticket #49): el
pasivo del reporte de pagos cuenta un anticipo desde la autorización de su contrato o desde la del
cambio que lo agregó. Vacío, entró con el alta.

Los anticipos que ya había: la app no guardaba qué cambio agregó cada uno, pero cada cambio
autorizado guardó el monto y la fecha de cada anticipo que agregó o quitó, y su autorización creó
el anticipo que agregó después de los que ya tenía el contrato (con un pk mayor) y borró el que
quitó. Así que se recorren los cambios autorizados del más reciente al más antiguo, con los
anticipos de cada contrato que aún no tienen cambio, del pk mayor al menor:

- cada anticipo que el cambio agregó se liga al primero de ellos con ese monto y esa fecha, el más
  nuevo: un anticipo igual a uno del alta se lo lleva el cambio, y el del alta se queda sin cambio;
- cada anticipo que el cambio quitó vuelve a ellos, el primero, como uno que ya no está: antes de
  ese cambio estaba, y con su monto y su fecha era el más nuevo. Si un cambio anterior lo había
  agregado, se lo lleva ese cambio, y no liga nada.

Así, si un cambio agregó un anticipo igual a uno del alta y otro cambio lo quitó después, el del
alta se queda sin cambio. De regreso, el campo se va con lo que tenía."""

from collections import defaultdict
from itertools import groupby
from typing import NamedTuple

import django.db.models.deletion
from django.db import migrations, models


class _Quitado(NamedTuple):
    """Un anticipo que un cambio quitó: ya no está en la base."""

    monto: object
    fecha: object


def ligar_al_cambio(apps, schema_editor):
    AnticipoDelContrato = apps.get_model("subcontratos", "AnticipoDelContrato")
    ModificacionDelCambio = apps.get_model("subcontratos", "ModificacionDelCambio")
    filas = list(
        ModificacionDelCambio.objects.filter(
            que__in=["anticipo", "sin_anticipo"], cambio__estado="autorizado"
        )
        .select_related("cambio")
        .order_by("-cambio__resuelto_en", "-cambio__numero", "-cambio_id", "-pk")
    )
    sin_cambio = defaultdict(list)  # por contrato, del más nuevo al más antiguo
    for anticipo in AnticipoDelContrato.objects.filter(
        contrato__in={f.cambio.contrato_id for f in filas}
    ).order_by("-pk"):
        sin_cambio[anticipo.contrato_id].append(anticipo)
    for _, del_cambio in groupby(filas, key=lambda f: f.cambio_id):
        del_cambio = list(del_cambio)
        suyos = sin_cambio[del_cambio[0].cambio.contrato_id]
        for fila in (f for f in del_cambio if f.que == "anticipo"):
            agregado = next(
                (a for a in suyos if (a.monto, a.fecha) == (fila.monto, fila.fecha)), None
            )
            if agregado is None:
                continue
            suyos.remove(agregado)
            if not isinstance(agregado, _Quitado):
                agregado.cambio_id = fila.cambio_id
                agregado.save(update_fields=["cambio"])
        for fila in (f for f in del_cambio if f.que == "sin_anticipo"):
            suyos.insert(0, _Quitado(fila.monto, fila.fecha))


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

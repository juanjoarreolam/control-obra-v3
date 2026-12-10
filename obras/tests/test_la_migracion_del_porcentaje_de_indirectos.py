"""La migración del % de indirectos (spec #36, ticket #50): una obra que ya existía queda en 0.00 %.

La obra se crea como estaba en la migración de antes, con sus modelos de entonces."""

import datetime
from decimal import Decimal as D

import pytest

from obras.models import Obra
from tests.migraciones import como_antes

ANTES = ("obras", "0008_residente_de_la_obra")


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_una_obra_que_ya_existia_queda_en_cero():
    with como_antes(ANTES) as entonces:
        vieja = entonces.get_model("obras", "Obra").objects.create(
            nombre="Bosques Arboleda",
            fecha_de_corte=datetime.date(2026, 10, 1),
            umbral_de_autorizacion=D("50000.00"),
        )

    assert Obra.objects.get(pk=vieja.pk).porcentaje_de_indirectos == D("0.00")

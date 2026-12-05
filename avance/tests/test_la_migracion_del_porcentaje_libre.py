"""La migración del % libre (#22, spec #20: `0009`): las capturas y los pasos del saldo inicial
que ya existían, en los pasos de antes, siguen iguales. La prueba regresa la base a `0008`, guarda
una captura y un paso del saldo en cada paso con los modelos de entonces y migra otra vez hasta hoy.
Mueve la estructura de la base: es transaccional y, al terminar, la base queda migrada aunque
falle."""

import contextlib
import datetime

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from avance import capturas
from avance.models import PasoDelSaldoInicial
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_usuario

ANTES = ("avance", "0008_de_contratista_en_la_captura")


@contextlib.contextmanager
def _como_antes():
    ejecutor = MigrationExecutor(connection)
    (ultima,) = [nodo for nodo in ejecutor.loader.graph.leaf_nodes() if nodo[0] == "avance"]
    ejecutor.migrate([ANTES])
    try:
        yield MigrationExecutor(connection).loader.project_state([ANTES]).apps
    finally:
        MigrationExecutor(connection).migrate([ultima])


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_los_pasos_de_antes_siguen_iguales_despues_de_la_migracion():
    """Muros de los edificios 1 a 3 y Cimentación de los dos primeros, en 0, 25, 50, 75 y 100: cada
    captura y cada paso del saldo sigue en el suyo. La que estaba al 75 % sigue al 75 %."""
    g = arboleda()
    control = crear_usuario("control-de-la-migracion")
    asignar(control, "control-de-obra", g.obra)
    pasos = dict(
        zip(
            [g.muros(1), g.muros(2), g.muros(3), g.cimentacion(1), g.cimentacion(2)],
            [0, 25, 50, 75, 100],
            strict=True,
        )
    )
    with _como_antes() as apps:
        captura = apps.get_model("avance", "CapturaDeAvance")
        saldo = apps.get_model("avance", "SaldoInicialDeAvance").objects.create(
            obra_id=g.obra.pk, abierto_por_id=control.pk
        )
        paso_del_saldo = apps.get_model("avance", "PasoDelSaldoInicial")
        for partida, paso in pasos.items():
            captura.objects.create(
                obra_id=g.obra.pk,
                partida_id=partida.pk,
                lote_id=partida.lote_id,
                paso=paso,
                fecha=datetime.date(2026, 10, 1),
                capturada_por_id=g.residente.pk,
            )
            paso_del_saldo.objects.create(
                saldo=saldo, partida_id=partida.pk, lote_id=partida.lote_id, paso=paso
            )

    assert capturas.pasos(list(pasos)) == {
        (partida.pk, partida.lote_id): paso for partida, paso in pasos.items()
    }
    assert dict(PasoDelSaldoInicial.objects.values_list("partida", "paso")) == {
        partida.pk: paso for partida, paso in pasos.items()
    }
    assert capturas.pasos([g.cimentacion(1)]) == {
        (g.cimentacion(1).pk, g.cimentacion(1).lote_id): 75
    }

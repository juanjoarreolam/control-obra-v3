"""La captura de avance y el paso del saldo inicial guardan la instantánea de la medida con que se
capturaron (#23, spec #20, ADR 0031): la cantidad, el total y la unidad. La base exige que vayan
los tres juntos o ninguno (lo capturado en %), con total mayor que cero y cantidad mayor o igual a
cero; no topa la cantidad en el total."""

import contextlib
import datetime
from decimal import Decimal as D

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

from avance import capturas
from avance.models import CapturaDeAvance, PasoDelSaldoInicial, SaldoInicialDeAvance
from compras.tests.utiles import arboleda

SIN_MEDIDA = {}


def _captura(g, **medida) -> CapturaDeAvance:
    muros = g.muros(1)
    return CapturaDeAvance.objects.create(
        obra=g.obra,
        partida=muros,
        lote=muros.lote,
        paso=45,
        fecha=datetime.date(2026, 10, 20),
        capturada_por=g.residente,
        **medida,
    )


def _paso_del_saldo(g, **medida) -> PasoDelSaldoInicial:
    muros = g.muros(1)
    saldo = SaldoInicialDeAvance.objects.create(obra=g.obra, abierto_por=g.residente)
    return PasoDelSaldoInicial.objects.create(
        saldo=saldo, partida=muros, lote=muros.lote, paso=45, **medida
    )


def _medida(cantidad=None, total=None, unidad=None) -> dict:
    """La instantánea que se guarda; sin `unidad`, sin el campo (queda vacío)."""
    medida = {
        "medida_cantidad": cantidad and D(cantidad),
        "medida_total": total and D(total),
    }
    if unidad is not None:
        medida["medida_unidad"] = unidad
    return medida


SE_GUARDA = [
    pytest.param(_medida("18", "40", "M2"), id="18_de_40_M2"),
    pytest.param(SIN_MEDIDA, id="en_porcentaje"),
    pytest.param(_medida("18", "0.000001", "M2"), id="total_0.000001"),
    pytest.param(_medida("0", "40", "M2"), id="cantidad_0"),
    pytest.param(_medida("130", "120", "M2"), id="130_de_120"),
]
SE_RECHAZA = [
    pytest.param(_medida("18", "40"), id="sin_unidad"),
    pytest.param(_medida("18", "40", ""), id="unidad_vacia"),
    pytest.param(_medida("18"), id="sin_total_ni_unidad"),
    pytest.param(_medida(None, "40", "M2"), id="sin_cantidad"),
    pytest.param(_medida("18", "0", "M2"), id="total_0"),
    pytest.param(_medida("18", "-40", "M2"), id="total_-40"),
    pytest.param(_medida("-0.000001", "40", "M2"), id="cantidad_-0.000001"),
]
GUARDADOS = [pytest.param(_captura, id="captura"), pytest.param(_paso_del_saldo, id="saldo")]


@pytest.mark.django_db
@pytest.mark.parametrize("guardar", GUARDADOS)
@pytest.mark.parametrize("medida", SE_GUARDA)
def test_la_base_guarda_la_instantanea_completa_o_ninguna(guardar, medida):
    g = arboleda()

    guardado = guardar(g, **medida)

    guardado.refresh_from_db()
    assert guardado.medida_cantidad == medida.get("medida_cantidad")
    assert guardado.medida_total == medida.get("medida_total")
    assert guardado.medida_unidad == medida.get("medida_unidad", "")


@pytest.mark.django_db
@pytest.mark.parametrize("guardar", GUARDADOS)
@pytest.mark.parametrize("medida", SE_RECHAZA)
def test_la_base_rechaza_la_instantanea_a_medias_o_fuera_de_su_rango(guardar, medida):
    g = arboleda()

    with pytest.raises(IntegrityError), transaction.atomic():
        guardar(g, **medida)

    # Control positivo: en la misma obra, la instantánea completa sí se guarda.
    assert guardar(g, **_medida("18", "40", "M2")).pk is not None


ANTES = ("avance", "0009_porcentaje_libre_de_0_a_100")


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
def test_las_capturas_de_antes_siguen_valiendo_sin_medida_y_se_leen_igual():
    """Una captura al 50 % y un paso del saldo al 50 %, guardados antes de la instantánea: siguen
    en 50 %, sin medida, y se pueden volver a guardar."""
    g = arboleda()
    muros = g.muros(1)
    with _como_antes() as apps:
        apps.get_model("avance", "CapturaDeAvance").objects.create(
            obra_id=g.obra.pk,
            partida_id=muros.pk,
            lote_id=muros.lote_id,
            paso=50,
            fecha=datetime.date(2026, 10, 1),
            capturada_por_id=g.residente.pk,
        )
        saldo = apps.get_model("avance", "SaldoInicialDeAvance").objects.create(
            obra_id=g.obra.pk, abierto_por_id=g.residente.pk
        )
        apps.get_model("avance", "PasoDelSaldoInicial").objects.create(
            saldo=saldo, partida_id=muros.pk, lote_id=muros.lote_id, paso=50
        )

    assert capturas.pasos([muros]) == {(muros.pk, muros.lote_id): 50}
    (captura,) = capturas.historial(muros, muros.lote)
    paso = PasoDelSaldoInicial.objects.get()
    for vieja in (captura, paso):
        assert (vieja.paso, vieja.medida_cantidad, vieja.medida_total, vieja.medida_unidad) == (
            50,
            None,
            None,
            "",
        )
        vieja.save()  # la base la sigue aceptando

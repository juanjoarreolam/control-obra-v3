"""La migración de las liberaciones a devoluciones de retención (spec #3, ticket #12: `0012` y
`0013`): cada retención de una estimación sobrescrita en negativo (el truco con que se le devolvía
al contratista lo retenido) pasa a sobrescrita en $0.00 con el mismo motivo, más una devolución de
esa retención por el valor absoluto; el líquido congelado no cambia. La prueba regresa la base a
`0011` (la tabla de devoluciones ya está y la retención aún acepta negativos), le pone la
liberación con los modelos de entonces y migra otra vez hasta hoy. Mueve la estructura de la base:
es transaccional, como las de navegador, y al terminar la base queda migrada aunque falle."""

import contextlib
import datetime
from decimal import Decimal as D

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from subcontratos import contratos, estimaciones
from subcontratos.models import (
    ContratoConContratista,
    EstadoDeContrato,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
    RetencionDeLaEstimacion,
    RetencionDelContrato,
)
from subcontratos.tests.utiles import contratista

ANTES = ("subcontratos", "0011_devoluciones_de_retencion")


@contextlib.contextmanager
def _como_antes():
    """La base en `ANTES` y sus modelos de entonces; al salir, migrada otra vez hasta la última de
    `subcontratos`, aunque la prueba falle."""
    ejecutor = MigrationExecutor(connection)
    (ultima,) = [nodo for nodo in ejecutor.loader.graph.leaf_nodes() if nodo[0] == ANTES[0]]
    ejecutor.migrate([ANTES])
    try:
        yield MigrationExecutor(connection).loader.project_state([ANTES]).apps
    finally:
        MigrationExecutor(connection).migrate([ultima])


@pytest.fixture
def con_retencion(obra, control):
    """Un subcontrato autorizado hecho directo en la base, con su «Retención» de 5 % y $3,000.00
    retenidos a la fecha de alta."""
    elegido = ContratoConContratista.objects.create(
        obra=obra,
        numero=1,
        tipo="subcontrato",
        contratista=contratista(),
        estado=EstadoDeContrato.AUTORIZADO,
        iva=D("16"),
        creado_por=control,
        autorizado_por=control,
        autorizado_en=timezone.now(),
    )
    RetencionDelContrato.objects.create(
        contrato=elegido,
        nombre=contratos.RETENCION,
        porcentaje=D("5"),
        retenido_al_alta=D("3000"),
    )
    return elegido


def _autorizada(elegido, quien, numero: int, liquido: str) -> EstimacionDeSubcontrato:
    """La estimación `numero` del contrato, autorizada, con los montos de los datos comunes
    congelados, su «Retención» calculada en $617.28 y su líquido."""
    autorizada = EstimacionDeSubcontrato.objects.create(
        contrato=elegido,
        numero=numero,
        estado=EstadoDeEstimacion.AUTORIZADA,
        inicio=datetime.date(2026, 10, numero),
        fin=datetime.date(2026, 10, numero),
        importe=D("12345.67"),
        por_descontar=D("0"),
        amortizacion_calculada=D("1234.57"),
        tasa_de_iva=D("16"),
        iva=D("1777.78"),
        liquido=D(liquido),
        monto_del_contrato=D("100000"),
        por_amortizar_inicial=D("1234.57"),
        enviada_por=quien,
        enviada_en=timezone.now(),
        autorizada_por=quien,
        autorizada_en=timezone.now(),
    )
    RetencionDeLaEstimacion.objects.create(
        estimacion=autorizada,
        retencion=contratos.la_retencion(elegido),
        calculada=D("617.28"),
    )
    return autorizada


def _como_queda(estimacion) -> tuple:
    """(retenciones: (nombre, calculada, sobrescrita, motivo), devoluciones: (nombre, monto),
    líquido congelado, líquido de su carátula)."""
    fila = estimaciones.de(estimacion).caratula.actual
    return (
        [(r.retencion.nombre, r.calculada, r.sobrescrita, r.motivo) for r in fila.retenciones],
        [(d.retencion.nombre, d.monto) for d in fila.devoluciones],
        EstimacionDeSubcontrato.objects.get(pk=estimacion.pk).liquido,
        fila.liquido,
    )


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_la_liberacion_pasa_a_retencion_en_cero_mas_una_devolucion_sin_cambiar_el_liquido(
    con_retencion, control
):
    # Con la liberación de -$2,000.00 en lugar de los $617.28: 11,111.10 + 1,777.78 + 2,000.00.
    liberada = _autorizada(con_retencion, control, 1, "14888.88")
    # Control: una sobrescrita de cero o más se queda como estaba.
    ajustada = _autorizada(con_retencion, control, 2, "12588.88")

    with _como_antes() as entonces:
        de_entonces = entonces.get_model("subcontratos", "RetencionDeLaEstimacion")
        de_entonces.objects.filter(estimacion=liberada.pk).update(
            sobrescrita=D("-2000"), motivo="Libera fondo"
        )
        de_entonces.objects.filter(estimacion=ajustada.pk).update(
            sobrescrita=D("300"), motivo="Ajuste"
        )

    retencion = contratos.RETENCION
    assert _como_queda(liberada) == (
        [(retencion, D("617.28"), D("0.00"), "Libera fondo")],
        [(retencion, D("2000.00"))],
        D("14888.88"),
        D("14888.88"),
    )
    assert _como_queda(ajustada) == (
        [(retencion, D("617.28"), D("300.00"), "Ajuste")],
        [],
        D("12588.88"),
        D("12588.88"),
    )

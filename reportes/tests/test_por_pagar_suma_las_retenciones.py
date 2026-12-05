"""«Por pagar a contratistas» y las retenciones al contratista en lista (spec #3, ticket #10): la
retención del renglón es la suma de las retenciones aplicadas de la estimación (la sobrescrita si
la hay), y el renglón de una estimación que ya estaba es el mismo antes y después de la migración
que las pasa a la lista (`subcontratos` `0006` a `0008`).

Los datos, hechos directo en la base como en las demás pruebas del reporte (`utiles_por_pagar`):
la «Retención» de 5 % del contrato hace de «Fondo de garantía», y «Vicios ocultos» se le pone
directo en la lista (el alta con varias es de otro ticket)."""

import contextlib
from decimal import Decimal as D

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from reportes import por_pagar
from reportes.tests.utiles_por_pagar import autorizada, contrato, deducir
from subcontratos.models import RetencionDeLaEstimacion, RetencionDelContrato

ANTES = ("subcontratos", "0006_retenciones_del_contrato")


def _renglones(director) -> list[tuple]:
    (obra,) = por_pagar.reporte(director).obras
    return [
        (r.folio, r.importe, r.amortizacion, r.retencion, r.iva, r.deducciones, r.liquido)
        for r in obra.renglones
    ]


@pytest.mark.django_db
def test_la_retencion_del_renglon_es_la_suma_de_las_aplicadas(bosques, admin, director):
    elegido = contrato(bosques, "Ramírez", admin, tipo="subcontrato")
    vicios = RetencionDelContrato.objects.create(
        contrato=elegido, nombre="Vicios ocultos", porcentaje=D("2")
    )
    datos_comunes = {
        "importe": "12345.67",
        "amortizacion": "1234.57",
        "retencion": "617.28",
        "iva": "1777.78",
    }
    con_las_dos = autorizada(elegido, admin, 1, liquido="11874.69", **datos_comunes)
    RetencionDeLaEstimacion.objects.create(
        estimacion=con_las_dos, retencion=vicios, calculada=D("246.91")
    )
    sin_vicios = autorizada(elegido, admin, 2, liquido="12121.60", **datos_comunes)
    RetencionDeLaEstimacion.objects.create(
        estimacion=sin_vicios,
        retencion=vicios,
        calculada=D("246.91"),
        sobrescrita=D("0"),
        motivo="Sin vicios",
    )
    deducir(con_las_dos, "150")
    deducir(sin_vicios, "150")

    assert _renglones(director) == [
        (
            "C-1 · E-1",
            D("12345.67"),
            D("1234.57"),
            D("864.19"),
            D("1777.78"),
            D("150.00"),
            D("11874.69"),
        ),
        (
            "C-1 · E-2",
            D("12345.67"),
            D("1234.57"),
            D("617.28"),
            D("1777.78"),
            D("150.00"),
            D("12121.60"),
        ),
    ]


@contextlib.contextmanager
def _como_antes():
    """La base en `ANTES` (con la retención única de la estimación y la lista vacía), y sus
    modelos de entonces; al salir, migrada otra vez hasta la última de `subcontratos`, aunque la
    prueba falle."""
    ejecutor = MigrationExecutor(connection)
    (ultima,) = [nodo for nodo in ejecutor.loader.graph.leaf_nodes() if nodo[0] == ANTES[0]]
    ejecutor.migrate([ANTES])
    try:
        yield MigrationExecutor(connection).loader.project_state([ANTES]).apps
    finally:
        MigrationExecutor(connection).migrate([ultima])


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_el_renglon_es_el_mismo_antes_y_despues_de_migrar(bosques, admin, director):
    elegido = contrato(bosques, "Ramírez", admin, tipo="subcontrato")
    calculada = autorizada(
        elegido,
        admin,
        1,
        importe="10000",
        amortizacion="1500",
        retencion="500",
        iva="1280",
        liquido="9280",
    )
    liberacion = autorizada(
        elegido,
        admin,
        2,
        importe="10000",
        amortizacion="1500",
        retencion="500",
        iva="1280",
        liquido="9980",
    )
    deducir(calculada, "150")

    with _como_antes() as entonces:
        de_entonces = entonces.get_model("subcontratos", "EstimacionDeSubcontrato")
        de_entonces.objects.filter(pk=calculada.pk).update(
            retencion_calculada=D("500"), retencion_sobrescrita=None
        )
        de_entonces.objects.filter(pk=liberacion.pk).update(
            retencion_calculada=D("500"),
            retencion_sobrescrita=D("-200"),
            motivo_de_la_retencion="Liberación",
        )

    # Lo que el reporte decía con la retención única: la calculada, o la sobrescrita si la hay. La
    # liberación (la sobrescrita en negativo) queda en cero más una devolución (`0010`, #12): el
    # líquido es el mismo.
    assert _renglones(director) == [
        (
            "C-1 · E-1",
            D("10000.00"),
            D("1500.00"),
            D("500.00"),
            D("1280.00"),
            D("150.00"),
            D("9280.00"),
        ),
        (
            "C-1 · E-2",
            D("10000.00"),
            D("1500.00"),
            D("0.00"),
            D("1280.00"),
            D("0.00"),
            D("9980.00"),
        ),
    ]
    (obra,) = por_pagar.reporte(director).obras
    assert [r.devoluciones for r in obra.renglones] == [D("0.00"), D("200.00")]

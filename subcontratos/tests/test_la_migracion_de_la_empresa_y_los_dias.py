"""La migración de la empresa y los días de crédito (spec #35, ticket #39: `0014`): los contratos
con contratistas que ya existían quedan sin empresa y con cero días, y sus estimaciones ya
autorizadas, con cero días. La prueba regresa la base a `0013`, pone un subcontrato autorizado con
dos estimaciones autorizadas con los modelos de entonces y migra otra vez hasta hoy. Mueve la
estructura de la base: es transaccional, como las de navegador, y al terminar la base queda
migrada aunque falle."""

from decimal import Decimal as D

import pytest
from django.utils import timezone

from subcontratos.models import ContratoConContratista, EstimacionDeSubcontrato
from subcontratos.tests.utiles import contratista
from tests.migraciones import como_antes

ANTES = ("subcontratos", "0013_retencion_sobrescrita_no_negativa")


def _autorizada(Estimacion, contrato, quien, numero: int):
    """La estimación `numero`, autorizada, con los modelos de antes."""
    ahora = timezone.now()
    return Estimacion.objects.create(
        contrato=contrato,
        numero=numero,
        estado="autorizada",
        inicio=ahora.date(),
        fin=ahora.date(),
        importe=D("12345.67"),
        por_descontar=D("0"),
        amortizacion_calculada=D("0"),
        tasa_de_iva=D("16"),
        iva=D("1975.31"),
        liquido=D("14320.98"),
        monto_del_contrato=D("100000"),
        por_amortizar_inicial=D("0"),
        enviada_por_id=quien.pk,
        enviada_en=ahora,
        autorizada_por_id=quien.pk,
        autorizada_en=ahora,
    )


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_el_subcontrato_de_antes_queda_sin_empresa_y_de_contado_y_sus_estimaciones_en_cero(
    obra, control, direccion
):
    with como_antes(ANTES) as apps:
        Contrato = apps.get_model("subcontratos", "ContratoConContratista")
        Estimacion = apps.get_model("subcontratos", "EstimacionDeSubcontrato")
        de_antes = Contrato.objects.create(
            obra_id=obra.pk,
            numero=1,
            tipo="subcontrato",
            contratista_id=contratista().pk,
            estado="autorizado",
            iva=D("16"),
            creado_por_id=control.pk,
            autorizado_por_id=direccion.pk,
            autorizado_en=timezone.now(),
        )
        for numero in (1, 2):
            _autorizada(Estimacion, de_antes, direccion, numero)

    migrado = ContratoConContratista.objects.get(pk=de_antes.pk)
    assert (migrado.empresa, migrado.dias_de_credito) == (None, 0)
    assert list(
        EstimacionDeSubcontrato.objects.filter(contrato=migrado)
        .order_by("numero")
        .values_list("numero", "estado", "dias_de_credito")
    ) == [(1, "autorizada", 0), (2, "autorizada", 0)]

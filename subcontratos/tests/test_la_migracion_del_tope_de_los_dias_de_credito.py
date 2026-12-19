"""La migración del tope de los días de crédito (`0017`): el contrato con contratista y su
estimación los guardan de 0 a 999. Si alguno guardado lo pasa, la migración no corre y dice cuáles,
sin cambiarlos; corregidos, corre. La prueba regresa la base a `0016` y los pone con los modelos
de entonces. Mueve la estructura de la base: es transaccional, como las de navegador, y al terminar
la base queda migrada aunque falle."""

from decimal import Decimal as D

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from subcontratos.models import ContratoConContratista, EstimacionDeSubcontrato
from subcontratos.tests.utiles import autorizada_a_mano, contratista
from tests.migraciones import como_antes

ANTES = ("subcontratos", "0016_el_cambio_que_agrego_el_anticipo")
LA_DEL_TOPE = ("subcontratos", "0017_tope_de_los_dias_de_credito")


def _autorizado(obra, quien, numero: int, dias: int) -> ContratoConContratista:
    return ContratoConContratista.objects.create(
        obra=obra,
        numero=numero,
        tipo="subcontrato",
        contratista=contratista(),
        dias_de_credito=dias,
        estado="autorizado",
        iva=D("16"),
        creado_por=quien,
        autorizado_por=quien,
        autorizado_en=timezone.now(),
    )


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_con_dias_de_mas_guardados_no_migra_y_dice_cuales_y_corregidos_si(obra, control):
    pasado = _autorizado(obra, control, 1, 30)
    al_tope = _autorizado(obra, control, 2, 999)
    de_al_tope = autorizada_a_mano(al_tope, control, 3, "1160.00")

    with como_antes(ANTES) as entonces:
        contratos = entonces.get_model("subcontratos", "ContratoConContratista").objects
        estimaciones = entonces.get_model("subcontratos", "EstimacionDeSubcontrato").objects
        contratos.filter(pk=pasado.pk).update(dias_de_credito=1000)
        estimaciones.filter(pk=de_al_tope.pk).update(dias_de_credito=20261218)
        try:
            with pytest.raises(RuntimeError) as fallo:
                MigrationExecutor(connection).migrate([LA_DEL_TOPE])

            dicho = str(fallo.value)
            assert f"contrato C-1 de {obra.nombre} (pk {pasado.pk}): 1000 días" in dicho
            assert (
                f"estimación 3 del contrato C-2 de {obra.nombre} (pk {de_al_tope.pk}): "
                "20261218 días" in dicho
            )
            # El que está en el tope no sale: solo los dos que lo pasan.
            assert dicho.count("días;") + dicho.count("días.") == 2
            assert contratos.get(pk=pasado.pk).dias_de_credito == 1000
            assert estimaciones.get(pk=de_al_tope.pk).dias_de_credito == 20261218
        finally:
            contratos.filter(pk=pasado.pk).update(dias_de_credito=60)
            estimaciones.filter(pk=de_al_tope.pk).update(dias_de_credito=999)

    assert [
        ContratoConContratista.objects.get(pk=c.pk).dias_de_credito for c in (pasado, al_tope)
    ] == [60, 999]
    assert EstimacionDeSubcontrato.objects.get(pk=de_al_tope.pk).dias_de_credito == 999

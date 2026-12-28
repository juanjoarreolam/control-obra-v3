"""La migración de quienes ya los habían enviado (`0019`): quien envió un contrato con contratista
en borrador o por autorizar, o una estimación de subcontrato por autorizar, queda entre quienes
intervinieron, para que un rechazo o un reenvío posterior no lo pierda como autor. Lo autorizado
no cambia. La prueba regresa la base a `0017` y pone a quienes los enviaron con los modelos de
entonces. Mueve la estructura de la base: es transaccional, como las de navegador, y al terminar
la base queda migrada aunque falle."""

from decimal import Decimal as D

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from obras.tests.utiles import con_rol, crear_usuario
from subcontratos import contratos, estimaciones
from subcontratos.models import ContratoConContratista, EstimacionDeSubcontrato
from subcontratos.tests.utiles import autorizada_a_mano, capturado, contratista
from tests.migraciones import como_antes

ANTES = ("subcontratos", "0017_tope_de_los_dias_de_credito")
LA_DE_QUIENES = ("subcontratos", "0019_quienes_ya_los_enviaron")
CAPTURA_Y_AUTORIZA = (
    "subcontratos.ver",
    "subcontratos.editar",
    "subcontratos.autorizar",
    "costos.ver",
)


def _autorizado(obra, quien, numero: int) -> ContratoConContratista:
    return ContratoConContratista.objects.create(
        obra=obra,
        numero=numero,
        tipo="subcontrato",
        contratista=contratista(),
        estado="autorizado",
        iva=D("16"),
        creado_por=quien,
        enviado_por=quien,
        enviado_en=timezone.now(),
        autorizado_por=quien,
        autorizado_en=timezone.now(),
    )


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_quien_los_envio_sigue_siendo_autor_tras_rechazar_y_reenviar(obra, direccion, muros):
    ana, beto, carla, diego, marta = (
        con_rol(direccion, crear_usuario(n), obra, *CAPTURA_Y_AUTORIZA)
        for n in ("ana", "beto", "carla", "diego", "marta")
    )
    por_autorizar = capturado(obra, ana, muros["Muro PB"], envia=beto)  # el C-1
    ya_autorizado = _autorizado(obra, ana, 2)
    de_carla = autorizada_a_mano(ya_autorizado, ana, 1, "11874.69")
    autorizada = autorizada_a_mano(ya_autorizado, ana, 2, "11874.69")

    with como_antes(ANTES) as entonces:
        viejas = entonces.get_model("subcontratos", "EstimacionDeSubcontrato").objects
        viejas.filter(pk=de_carla.pk).update(
            estado="por_autorizar", enviada_por=carla.pk, autorizada_por=None, autorizada_en=None
        )
        viejas.filter(pk=autorizada.pk).update(enviada_por=diego.pk)
        MigrationExecutor(connection).migrate([LA_DE_QUIENES])

    assert contratos.autores(ContratoConContratista.objects.get(pk=por_autorizar.pk)) == {
        ana.pk,
        beto.pk,
    }
    de_carla = EstimacionDeSubcontrato.objects.get(pk=de_carla.pk)
    assert estimaciones.autores(de_carla) == {carla.pk}
    # Lo autorizado no cambia: ya no se autoriza otra vez.
    assert list(ya_autorizado.intervinieron.all()) == []
    assert list(EstimacionDeSubcontrato.objects.get(pk=autorizada.pk).intervinieron.all()) == []

    contratos.rechazar(direccion, por_autorizar, "Faltan precios")
    contratos.enviar(diego, por_autorizar)
    por_autorizar.refresh_from_db()
    assert por_autorizar.enviado_por == diego
    assert not contratos.le_toca_autorizar(beto, por_autorizar)
    assert contratos.le_toca_autorizar(marta, por_autorizar)

    estimaciones.rechazar(direccion, de_carla, "Revisa el periodo")
    de_carla.refresh_from_db()
    assert de_carla.enviada_por is None
    assert carla.pk in estimaciones.autores(de_carla)

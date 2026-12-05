"""La migración de los cambios al contrato que ya movieron el % de retención (spec #3, ticket #13:
`0009` y `0010`): quedan como cambios del % de «Retención». Cada prueba regresa la base a como
estaba antes (`0008`: los cambios de retención sin decir de cuál retención ni de qué % pasan), les
pone lo que había con los modelos de entonces y migra otra vez hasta hoy. Mueve la estructura de la
base: son transaccionales, como las de navegador, y al terminar la base queda migrada aunque
fallen."""

import contextlib
import datetime
from decimal import Decimal as D

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from subcontratos import contratos, pantallas
from subcontratos.models import CambioAlContrato
from subcontratos.tests.utiles import del_caso_base

ANTES = ("subcontratos", "0008_sin_la_retencion_unica")

transaccional = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@contextlib.contextmanager
def _como_antes():
    """La base en `ANTES`, y sus modelos de entonces para ponerle lo que había; al salir, migrada
    otra vez hasta la última de `subcontratos`, aunque la prueba falle."""
    ejecutor = MigrationExecutor(connection)
    (ultima,) = [nodo for nodo in ejecutor.loader.graph.leaf_nodes() if nodo[0] == ANTES[0]]
    ejecutor.migrate([ANTES])
    try:
        yield MigrationExecutor(connection).loader.project_state([ANTES]).apps
    finally:
        MigrationExecutor(connection).migrate([ultima])


def _cambio_de_entonces(entonces, elegido, quien, numero, estado, porcentaje, dia=None):
    """El cambio `numero` al contrato que movió su % de retención a `porcentaje`, como lo
    guardaba la app antes: `estado` y, si se resolvió, el `dia` de octubre en que se resolvió."""
    Cambio = entonces.get_model("subcontratos", "CambioAlContrato")
    Modificacion = entonces.get_model("subcontratos", "ModificacionDelCambio")
    resuelto = {}
    if dia is not None:
        en = datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC)
        resuelto = {"resuelto_por_id": quien.pk, "resuelto_en": en}
    cambio = Cambio.objects.create(
        contrato_id=elegido.pk,
        numero=numero,
        descripcion=f"Retención a {porcentaje} %",
        propuesto_por_id=quien.pk,
        estado=estado,
        motivo="No se justifica" if estado == "rechazado" else "",
        **resuelto,
    )
    Modificacion.objects.create(cambio=cambio, que="retencion", porcentaje=D(porcentaje))
    return cambio.pk


def _dice(pk) -> list[str]:
    return pantallas.modificaciones(CambioAlContrato.objects.get(pk=pk), con_montos=True)


@transaccional
def test_el_cambio_autorizado_de_5_a_7_dice_retencion_de_5_a_7(
    obra, control, direccion, muros, time_machine
):
    time_machine.move_to(datetime.datetime(2026, 10, 6, 18, tzinfo=datetime.UTC), tick=False)
    elegido = del_caso_base(obra, control, direccion, muros)  # su «Retención», a 5 %

    with _como_antes() as entonces:
        # Un primer cambio la pasó de lo que traía al alta a 5 %; el segundo, de 5 % a 7 %; uno
        # rechazado la quería en 9 % y otro, por autorizar, en 3 %.
        a_5 = _cambio_de_entonces(entonces, elegido, control, 1, "autorizado", "5", dia=7)
        a_7 = _cambio_de_entonces(entonces, elegido, control, 2, "autorizado", "7", dia=8)
        a_9 = _cambio_de_entonces(entonces, elegido, control, 3, "rechazado", "9", dia=9)
        a_3 = _cambio_de_entonces(entonces, elegido, control, 4, "por_autorizar", "3")
        Retencion = entonces.get_model("subcontratos", "RetencionDelContrato")
        Retencion.objects.filter(contrato_id=elegido.pk).update(porcentaje=D("7"))

    assert _dice(a_7) == ["Retención: de 5 % a 7 %"]
    # El primero no sabe lo que traía al alta: lo que se capturó entonces no se guardó.
    assert _dice(a_5) == ["Retención: pasa a 5 %"]
    assert _dice(a_9) == ["Retención: pasa a 9 %"]
    # El que espera dice de qué % pasa hoy, y autorizado mueve la «Retención».
    assert _dice(a_3) == ["Retención: de 7 % a 3 %"]
    contratos.autorizar_cambio(direccion, CambioAlContrato.objects.get(pk=a_3))
    assert contratos.la_retencion(elegido).porcentaje == D("3.00")
    assert _dice(a_3) == ["Retención: de 7 % a 3 %"]


@transaccional
def test_el_que_espera_en_un_contrato_sin_retencion_se_la_agrega(
    obra, control, direccion, muros, time_machine
):
    time_machine.move_to(datetime.datetime(2026, 10, 6, 18, tzinfo=datetime.UTC), tick=False)
    sin = del_caso_base(obra, control, direccion, muros, retencion=D("0"))
    con = del_caso_base(obra, control, direccion, muros, "Herrería Hermanos Soto", 2)

    with _como_antes() as entonces:
        a_5 = _cambio_de_entonces(entonces, sin, control, 1, "por_autorizar", "5")
        # Control: el del contrato que sí la lleva cambia su %.
        a_2 = _cambio_de_entonces(entonces, con, control, 1, "por_autorizar", "2")

    assert _dice(a_5) == ["Retención: retención nueva de 5 %"]
    assert _dice(a_2) == ["Retención: de 5 % a 2 %"]
    contratos.autorizar_cambio(direccion, CambioAlContrato.objects.get(pk=a_5))
    assert contratos.la_retencion(sin).porcentaje == D("5.00")

"""La propuesta (ADR 0013) es de la obra: varios editores la cambian, envían o descartan a la vez.
Editar las cantidades de un insumo o descartarla mientras otro la envía no toca la ya enviada:
toman el candado de la requisición, como `enviar` (ADR 0010), y al tenerlo la ven enviada.

El envío se detiene dentro de su transacción (en cuanto avisa del exceso, ya con su folio y sus
renglones guardados) mientras el otro corre en otro hilo con su propia conexión.
"""

import datetime
from decimal import Decimal as D

import pytest

from compras import propuestas, requisiciones
from compras.models import EstadoDeRequisicion, Requisicion
from compras.propuestas import Propuesto
from compras.tests.utiles import arboleda
from obras import avisos
from obras.tests.utiles import asignar, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

SEMANA = datetime.date(2026, 10, 26)


def _propuesta_que_rebasa(g) -> Requisicion:
    """Con 3 de los 4 bultos de cemento de Muros 1 ya requisitados, una propuesta de 4 bultos y
    1 m3 de arena: al enviarla rebasa (con el motivo de la app) y se avisa del exceso."""
    requisitada = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisitada, [g.muros(1)], g.insumo("MAT-CEM"), D("3"))
    requisiciones.enviar(g.residente, requisitada)
    muros = g.muros(1)
    return propuestas.crear(
        g.obra,
        SEMANA,
        [
            Propuesto(g.insumo("MAT-CEM"), muros, D("4")),
            Propuesto(g.insumo("MAT-ARE"), muros, D(1)),
        ],
        necesidades={},
    )


def _mientras_se_envia(g, monkeypatch, propuesta, operacion):
    """Envía la propuesta y, detenido el envío ya con todo guardado, corre `operacion` de otro
    editor en otro hilo; devuelve ese hilo cuando el envío ya terminó."""
    detenido = hilos.detener(monkeypatch, avisos, "avisar")
    envio, otra = hilos.la_segunda_espera(
        detenido,
        lambda: requisiciones.enviar(g.residente, Requisicion.objects.get(pk=propuesta.pk)),
        operacion,
    )
    envio.resultado()
    return otra


def _otro_editor(g):
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    return otro


def test_descartar_la_propuesta_mientras_otro_la_envia_no_borra_la_enviada(monkeypatch):
    g = arboleda()
    propuesta = _propuesta_que_rebasa(g)
    otro = _otro_editor(g)
    vista_por_el_otro = Requisicion.objects.get(pk=propuesta.pk)

    descarte = _mientras_se_envia(
        g, monkeypatch, propuesta, lambda: requisiciones.descartar(otro, vista_por_el_otro)
    )

    with pytest.raises(requisiciones.RequisicionRechazada, match="ya se envió"):
        descarte.resultado()
    propuesta.refresh_from_db()
    assert propuesta.estado == EstadoDeRequisicion.ENVIADA and propuesta.folio == "R-2"
    assert propuesta.renglones.count() == 2


def test_editar_un_insumo_mientras_otro_envia_la_propuesta_no_cambia_la_enviada(monkeypatch):
    g = arboleda()
    propuesta = _propuesta_que_rebasa(g)
    otro = _otro_editor(g)
    vista_por_el_otro = Requisicion.objects.get(pk=propuesta.pk)
    arena = propuesta.renglones.get(insumo__clave="MAT-ARE")

    # Vaciar su campo: quitarla.
    editado = _mientras_se_envia(
        g,
        monkeypatch,
        propuesta,
        lambda: requisiciones.editar_cantidades(
            otro, vista_por_el_otro, g.insumo("MAT-ARE"), {arena.pk: None}
        ),
    )

    with pytest.raises(requisiciones.RequisicionRechazada, match="ya se envió"):
        editado.resultado()
    assert propuesta.renglones.filter(pk=arena.pk).exists()

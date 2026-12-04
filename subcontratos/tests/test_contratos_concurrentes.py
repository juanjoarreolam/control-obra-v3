"""Dos contratos con la misma partida × lote que dirección autoriza a la vez: la base deja uno
solo vigente y el otro se rechaza nombrando al que la tomó (ADR 0003).

El primero se detiene dentro de su transacción en cuanto lee los pasos base
(`avance.capturas.pasos`), con su contrato bloqueado; el segundo, que bloquea otro contrato, no
lo espera y termina."""

from decimal import Decimal as D

import pytest

from avance import capturas
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import prototipo_de_cuatro_niveles
from subcontratos import contratos
from subcontratos.models import EstadoDeContrato, PartidaDelAlcance
from subcontratos.tests.utiles import HERRERIA, con_alcance, contrato
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_dos_autorizaciones_a_la_vez_dejan_la_partida_en_un_solo_contrato(monkeypatch):
    obra = crear_obra()
    control, direccion = crear_usuario("control"), crear_usuario("direccion")
    asignar(control, "control-de-obra", obra)
    asignar(direccion, "direccion", obra)
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=2)
    pb = next(p for p in vigente.posiciones(presupuesto) if p.nombre == "Muro PB")
    de_block = con_alcance(contrato(obra, control), pb, D("1000"), 1)
    de_herreria = con_alcance(contrato(obra, control, HERRERIA), pb, D("900"), 1)
    contratos.enviar(control, de_block)
    contratos.enviar(control, de_herreria)

    detenida = hilos.detener(monkeypatch, capturas, "pasos")
    primero = hilos.en_otro_hilo(lambda: contratos.autorizar(direccion, de_block))
    detenida.esperar()
    segundo = hilos.en_otro_hilo(lambda: contratos.autorizar(direccion, de_herreria))
    segundo.resultado()  # otro contrato, otro candado: no espera al primero
    detenida.soltar()

    with pytest.raises(contratos.ContratoRechazado, match=f"C-2 de {HERRERIA}"):
        primero.resultado()
    de_block.refresh_from_db()
    assert de_block.estado == EstadoDeContrato.POR_AUTORIZAR
    (vigente_,) = PartidaDelAlcance.objects.filter(vigente=True)
    assert vigente_.renglon.contrato_id == de_herreria.pk

"""Dos «crear borrador» a la vez en el mismo contrato: el segundo espera al primero en el candado
del contrato y se rechaza; queda un solo borrador.

El primero se detiene dentro de su transacción, en cuanto cierra el catálogo original
(`catalogo.cerrar`), mientras el segundo corre en otro hilo con su propia conexión.
"""

import pytest

from cobro import borradores, catalogo
from cobro.models import EstimacionAlCliente
from cobro.tests.utiles import a_mano, contrato
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_dos_borradores_a_la_vez_crean_uno_solo(monkeypatch):
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    del_valle = contrato(obra, quien=control)
    a_mano(del_valle, control)

    detenida = hilos.detener(monkeypatch, catalogo, "cerrar")
    primero = hilos.en_otro_hilo(lambda: borradores.crear(control, del_valle))
    detenida.esperar()
    segundo = hilos.en_otro_hilo(lambda: borradores.crear(control, del_valle))
    assert not segundo.termina_en(1)  # espera al primero, en el candado del contrato
    detenida.soltar()

    assert primero.resultado().numero == 1
    with pytest.raises(borradores.EstimacionRechazada, match="ya tiene un borrador"):
        segundo.resultado()
    assert EstimacionAlCliente.objects.count() == 1

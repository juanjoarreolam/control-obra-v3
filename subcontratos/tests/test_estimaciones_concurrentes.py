"""Dos «enviar» a la vez del mismo borrador de estimación: el segundo espera al primero en el
candado del contrato y se rechaza; queda una sola estimación por autorizar.

El primero se detiene dentro de su transacción, en cuanto arma la carátula (`caratula.de`),
mientras el segundo corre en otro hilo con su propia conexión.
"""

from decimal import Decimal as D

import pytest

from avance.tests.utiles import el_maistro
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import prototipo_de_cuatro_niveles
from subcontratos import caratula, estimaciones
from subcontratos.models import EstadoDeEstimacion, EstimacionDeSubcontrato
from subcontratos.tests.utiles import autorizado, con_alcance, contrato, en_lotes
from tests import hilos
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _con_avance_por_estimar(archivos_en_memoria):
    """Un contrato autorizado con «Muro PB» del edificio 1 capturado de 0 a 50: hay qué enviar."""
    obra = crear_obra()
    control, residente, direccion = (crear_usuario(n) for n in ("control", "res", "direccion"))
    asignar(control, "control-de-obra", obra)
    asignar(residente, "residente", obra)
    asignar(direccion, "direccion", obra)
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=1)
    pb = next(p for p in vigente.posiciones(presupuesto) if p.nombre == "Muro PB")
    elegido = autorizado(con_alcance(contrato(obra, control), pb, D("1000"), 1), control, direccion)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 50, maistro=el_maistro(obra)
    )
    return control, elegido


def test_dos_envios_a_la_vez_dejan_una_sola_por_autorizar(monkeypatch, archivos_en_memoria):
    control, elegido = _con_avance_por_estimar(archivos_en_memoria)
    # Con una deducción el borrador ya tiene fila: los dos envían la misma.
    estimaciones.agregar_deduccion(elegido.creado_por, elegido, texto="Préstamo", monto=D("10"))

    detenida = hilos.detener(monkeypatch, caratula, "de")
    primero = hilos.en_otro_hilo(lambda: estimaciones.enviar(control, elegido))
    detenida.esperar()
    segundo = hilos.en_otro_hilo(lambda: estimaciones.enviar(control, elegido))
    assert not segundo.termina_en(1)  # espera al primero, en el candado del contrato
    detenida.soltar()

    assert primero.resultado().numero == 1
    with pytest.raises(estimaciones.EstimacionRechazada, match="está por autorizar"):
        segundo.resultado()
    assert list(EstimacionDeSubcontrato.objects.values_list("estado", flat=True)) == [
        EstadoDeEstimacion.POR_AUTORIZAR
    ]


def test_dos_envios_sin_fila_de_borrador_tampoco_duplican(monkeypatch, archivos_en_memoria):
    control, elegido = _con_avance_por_estimar(archivos_en_memoria)

    detenida = hilos.detener(monkeypatch, caratula, "de")
    primero = hilos.en_otro_hilo(lambda: estimaciones.enviar(control, elegido))
    detenida.esperar()
    segundo = hilos.en_otro_hilo(lambda: estimaciones.enviar(control, elegido))
    assert not segundo.termina_en(1)
    detenida.soltar()

    assert primero.resultado().numero == 1
    with pytest.raises(estimaciones.EstimacionRechazada, match="está por autorizar"):
        segundo.resultado()
    assert EstimacionDeSubcontrato.objects.count() == 1

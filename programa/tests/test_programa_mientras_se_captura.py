"""Guardar el programa mientras una captura de avance confirma sus fotos con el almacenamiento
(spec #792): la captura las confirma antes del candado de la obra, así que el programa, que
toma ese candado, no la espera.

Hoy es el martes 20/10/2026 (`conftest`): las semanas editables van del 26/10 al 16/11. La
captura es la del residente, Muros del Edificio 1 a 50 % con 2 fotos, detenida al confirmar la
primera (`tests.hilos`), mientras el programa se guarda en otro hilo con su propia conexión."""

import pytest

import archivos
from avance import capturas
from avance.tests.utiles import el_maistro
from compras.tests.utiles import arboleda
from programa.tests.utiles import programado, programar
from tests import hilos
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_guardar_el_programa_no_espera_a_la_captura_que_confirma_sus_fotos(
    monkeypatch, archivos_en_memoria
):
    g = arboleda()
    chuy = el_maistro(g.obra)
    muros_1, muros_3 = g.muros(1), g.muros(3)

    detenida = hilos.detener(monkeypatch, archivos, "confirmar")
    captura = hilos.en_otro_hilo(
        lambda: capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [muros_1], 50, cuantas_fotos=2, maistro=chuy
        )
    )
    detenida.esperar()
    guardar = hilos.en_otro_hilo(lambda: programar(g.residente, g.obra, muros_3, 1, 50))
    try:
        assert guardar.termina_en(hilos.PAUSA / 2)  # la captura aún no toma el candado
    finally:
        detenida.soltar()
        guardar.termina_en(hilos.ESPERA)  # que ninguna siga corriendo si la prueba falla

    assert len(guardar.resultado().guardadas) == 1
    assert programado(muros_3) == {1: 50}
    # Control: la captura detenida también se guarda al soltarla.
    assert len(captura.resultado()) == 1
    assert capturas.pasos([muros_1]) == {(muros_1.pk, muros_1.lote_id): 50}

"""Guardar el programa mientras una captura de avance confirma sus fotos con el almacenamiento
(spec #792): la captura las confirma antes del candado de la obra, así que el programa, que
toma ese candado, no la espera.

Hoy es el martes 20/10/2026 (`conftest`): las semanas editables van del 26/10 al 16/11. La
captura es la del residente, Muros del Edificio 1 a 50 % con 2 fotos, detenida al confirmar la
primera (`tests.hilos`), mientras el programa se guarda en otro hilo con su propia conexión.

Y dos hojas del mismo lote a la vez (spec #186): lo mostrado se compara con lo guardado bajo el
candado de la obra, así que la segunda ve lo que la primera acaba de guardar."""

import pytest
from django.urls import reverse

import archivos
from avance import capturas
from avance.tests.utiles import el_maistro
from compras.tests.utiles import arboleda
from programa import reglas
from programa.tests.utiles import programado, programar, semana
from tests import hilos
from tests.elementos import elementos, mensajes, texto
from tests.envio import lo_que_manda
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


def _dos_hojas_a_la_vez(monkeypatch, g, de_ana: tuple, de_beto: tuple) -> list:
    """Dos hojas del Edificio 1 abiertas con el programa vacío; cada una elige `(partida, semana,
    paso)` y las dos se mandan a la vez: la de Beto llega al candado mientras la de Ana, que ya lo
    tiene, aplica las reglas. Devuelve las dos respuestas."""
    lote = g.muros(1).lote_id
    url = reverse("programa:lote", args=[g.presupuesto.pk, lote])
    envios = []
    for cliente, (partida, n, paso) in zip(
        hilos.dos_clientes(g.residente), (de_ana, de_beto), strict=True
    ):
        datos = dict(lo_que_manda(cliente.get(url).text, "[data-hoja-del-programa]"))
        campo = f"paso-{partida.pk}-{semana(n).isoformat()}"
        assert datos[campo] == ""
        datos[campo] = paso
        envios.append(lambda cliente=cliente, datos=datos: cliente.post(url, datos, follow=True))
    detenida = hilos.detener(monkeypatch, reglas, "rechazos")
    return [hilo.resultado() for hilo in hilos.la_segunda_espera(detenida, *envios)]


def test_dos_capturas_de_la_misma_partida_a_la_vez_no_dejan_semanas_que_bajan(monkeypatch):
    g = arboleda()
    cimentacion = g.cimentacion(1)

    ana, beto = _dos_hojas_a_la_vez(monkeypatch, g, (cimentacion, 1, "75"), (cimentacion, 2, "50"))

    assert programado(cimentacion) == {1: 75}
    assert mensajes(ana.text) == ["Programa guardado: 1 actividad programada."]
    assert mensajes(beto.text) == [
        "1 partida cambió mientras capturabas: no se guardó. Vuelve a revisarla."
    ]
    assert texto(elementos(beto.text, "[data-cambio]")[0]) == "ahora dice 75 %"


def test_dos_capturas_de_partidas_distintas_a_la_vez_se_guardan_las_dos(monkeypatch):
    g = arboleda()
    cimentacion, muros = g.cimentacion(1), g.muros(1)

    respuestas = _dos_hojas_a_la_vez(monkeypatch, g, (cimentacion, 1, "75"), (muros, 1, "25"))

    assert programado(cimentacion) == {1: 75}
    assert programado(muros) == {1: 25}
    for respuesta in respuestas:
        assert mensajes(respuesta.text) == ["Programa guardado: 1 actividad programada."]

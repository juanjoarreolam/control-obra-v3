"""Dos «enviar» a la vez del mismo borrador de estimación: el segundo espera al primero en el
candado del contrato y se rechaza; queda una sola estimación por autorizar. Y autorizar mientras
otros la rechazan y la reenvían: lo que se vio se compara con el contrato ya bloqueado.

El primero se detiene dentro de su transacción, en cuanto arma la carátula (`caratula.de`),
mientras el segundo corre en otro hilo con su propia conexión.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.db import transaction
from django.test import Client
from django.urls import reverse

from avance.tests.utiles import el_maistro
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import prototipo_de_cuatro_niveles
from subcontratos import caratula, estimaciones
from subcontratos.models import EstadoDeEstimacion, EstimacionDeSubcontrato
from subcontratos.tests.utiles import autorizado, con_alcance, contrato, en_lotes
from tests import hilos
from tests.elementos import mensajes
from tests.envio import envio_al_abrir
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


def _al_dia(direccion, enviada):
    """La pestaña de dirección con la página al día: su cliente y lo que manda «Autorizar»."""
    cliente = Client()
    cliente.force_login(direccion)
    url = reverse("subcontratos:estimacion", args=[enviada.pk])
    return cliente, envio_al_abrir(cliente, url, "[data-autorizar-estimacion]")


def _oprimir_autorizar(cliente, enviada, envio) -> list[str]:
    url = reverse("subcontratos:autorizar_estimacion", args=[enviada.pk])
    return mensajes(cliente.post(url, envio, follow=True).text)


@pytest.fixture
def con_el_reloj_andando(con_la_tercera, time_machine):
    """El arnés de hilos mide sus esperas con el reloj, que `con_la_tercera` deja quieto."""
    time_machine.move_to(datetime.datetime(2026, 10, 9, 18, tzinfo=datetime.UTC), tick=True)
    return con_la_tercera


def test_si_la_reenvian_distinta_antes_de_tomar_el_contrato_no_se_autoriza(
    monkeypatch, control, residente, gerente, direccion, con_el_reloj_andando
):
    elegido = con_el_reloj_andando
    enviada = estimaciones.enviar(control, elegido)
    cliente, envio = _al_dia(direccion, enviada)

    @transaction.atomic
    def rechazarla_y_reenviarla():
        estimaciones.rechazar(gerente, enviada, "Falta la devolución")
        fondo = elegido.retenciones.get()
        estimaciones.agregar_devolucion(residente, elegido, fondo, monto=D("15000"))
        estimaciones.enviar(residente, elegido)

    # Dirección ya pasó la pantalla y espera el contrato, que tienen los otros dos.
    detenida = hilos.detener(monkeypatch, caratula, "de")
    otros, de_direccion = hilos.la_segunda_espera(
        detenida, rechazarla_y_reenviarla, lambda: _oprimir_autorizar(cliente, enviada, envio)
    )

    otros.resultado()
    assert de_direccion.resultado() == [
        "La Estimación 3 del C-1 cambió desde que abriste la pantalla: revísala y vuelve a "
        "autorizar."
    ]
    enviada.refresh_from_db()
    assert (enviada.estado, enviada.liquido) == (EstadoDeEstimacion.POR_AUTORIZAR, D("95000.00"))


def test_sin_nada_entre_medio_se_autoriza(control, direccion, con_el_reloj_andando):
    enviada = estimaciones.enviar(control, con_el_reloj_andando)
    cliente, envio = _al_dia(direccion, enviada)

    assert _oprimir_autorizar(cliente, enviada, envio) == ["Estimación 3 del C-1 autorizada."]
    enviada.refresh_from_db()
    assert (enviada.estado, enviada.liquido) == (EstadoDeEstimacion.AUTORIZADA, D("80000.00"))

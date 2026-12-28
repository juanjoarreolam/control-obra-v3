"""Dos contratos con la misma partida × lote que dirección autoriza a la vez: la base deja uno
solo vigente y el otro se rechaza nombrando al que la tomó (ADR 0003). Y autorizar mientras otro
cambia el contrato o captura avance: lo que se vio se compara con el contrato ya bloqueado, y la
base que se guarda es la que se comparó (spec #186). Lo mismo al autorizar un cambio al contrato.

El primero se detiene dentro de su transacción en cuanto lee los pasos base
(`avance.capturas.pasos`), con su contrato bloqueado; el segundo, que bloquea otro contrato, no
lo espera y termina."""

import datetime
from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse

from avance import capturas
from avance.tests.utiles import el_maistro
from cuentas import historial
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import prototipo_de_cuatro_niveles
from subcontratos import contratos
from subcontratos.models import EstadoDeCambio, EstadoDeContrato, PartidaDelAlcance
from subcontratos.tests.utiles import HERRERIA, con_alcance, contrato, en_lotes
from tests import hilos
from tests.elementos import elemento, mensajes
from tests.envio import como_datos, envio_al_abrir, lo_que_manda
from tests.fotos_de_avance import capturar_con_foto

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


@pytest.fixture
def el_reloj_andando(time_machine):
    """El 6 oct; el arnés de hilos mide sus esperas con el reloj."""
    time_machine.move_to(datetime.datetime(2026, 10, 6, 18, tzinfo=datetime.UTC), tick=True)


@pytest.fixture
def c1(el_reloj_andando, c1_por_autorizar):
    return c1_por_autorizar


def _al_dia(direccion, elegido):
    """La pestaña de dirección con la página al día: su cliente y lo que manda «Autorizar»."""
    cliente = Client()
    cliente.force_login(direccion)
    url = reverse("subcontratos:contrato", args=[elegido.pk])
    return cliente, envio_al_abrir(cliente, url, "[data-autorizar-contrato]")


def _oprimir_autorizar(cliente, elegido, envio) -> list[str]:
    url = reverse("subcontratos:autorizar", args=[elegido.pk])
    return mensajes(cliente.post(url, envio, follow=True).text)


def test_si_cambian_los_dias_mientras_se_autoriza_no_se_autoriza(
    monkeypatch, control, direccion, c1
):
    cliente, envio = _al_dia(direccion, c1)

    # Control de obra ya guardó los 45 días y no termina: dirección espera el contrato.
    detenida = hilos.detener(monkeypatch, historial, "registrar")
    de_control, de_direccion = hilos.la_segunda_espera(
        detenida,
        lambda: contratos.cambiar_empresa_y_dias(
            control, c1, empresa=c1.empresa, dias_de_credito=45
        ),
        lambda: _oprimir_autorizar(cliente, c1, envio),
    )

    de_control.resultado()
    assert de_direccion.resultado() == [
        "El C-1 cambió desde que abriste la pantalla: revísalo y vuelve a autorizar."
    ]
    c1.refresh_from_db()
    assert (c1.estado, c1.dias_de_credito) == (EstadoDeContrato.POR_AUTORIZAR, 45)


def test_la_base_que_se_guarda_es_la_que_se_comparo(
    monkeypatch, obra, residente, direccion, muros, archivos_en_memoria, c1
):
    lote_1 = en_lotes(muros["Muro PB"], 1)
    cliente, envio = _al_dia(direccion, c1)

    # Dirección ya leyó el avance; antes de que termine, el residente captura 50 %.
    detenida = hilos.detener(monkeypatch, capturas, "pasos")
    de_direccion = hilos.en_otro_hilo(lambda: _oprimir_autorizar(cliente, c1, envio))
    detenida.esperar()
    capturar_con_foto(archivos_en_memoria, residente, obra, lote_1, 50, maistro=el_maistro(obra))
    detenida.soltar()
    de_direccion.resultado()

    c1.refresh_from_db()
    del_lote_1 = PartidaDelAlcance.objects.get(renglon__contrato=c1, partida=lote_1[0])
    assert (c1.estado, del_lote_1.paso_base) in (
        (EstadoDeContrato.AUTORIZADO, 25),
        (EstadoDeContrato.POR_AUTORIZAR, None),
    )


@pytest.fixture
def presupuesto(obra, control):
    return prototipo_de_cuatro_niveles(obra, control, edificios=4)


@pytest.fixture
def dos_cambios(el_reloj_andando, c1_con_dos_cambios):
    """El cambio 1, que sube el precio, y el cambio 2, que mete los Lotes 3 y 4."""
    return c1_con_dos_cambios.cambios.order_by("numero")


def _en_su_pagina(quien, cambio):
    """La pestaña de `quien` con la página al día: su cliente, lo que dice del cambio y lo que
    manda «Autorizar cambio»."""
    cliente = Client()
    cliente.force_login(quien)
    pagina = cliente.get(reverse("subcontratos:contrato", args=[cambio.contrato_id])).text
    del_cambio = elemento(pagina, f"#cambio-{cambio.pk}")
    return cliente, del_cambio, como_datos(lo_que_manda(del_cambio, "[data-autorizar-cambio]"))


def _oprimir_autorizar_cambio(cliente, cambio, envio) -> list[str]:
    url = reverse("subcontratos:autorizar_cambio", args=[cambio.pk])
    return mensajes(cliente.post(url, envio, follow=True).text)


def test_si_el_otro_cambio_se_autoriza_a_la_vez_el_segundo_espera_y_no_se_autoriza(
    monkeypatch, direccion, gerente, dos_cambios
):
    uno, dos = dos_cambios
    de_direccion, _, envio_del_uno = _en_su_pagina(direccion, uno)
    del_gerente, decia, envio_del_dos = _en_su_pagina(gerente, dos)
    assert "$80,000.00" in decia

    # El cambio 1 ya se aplicó y no termina: el gerente espera el contrato.
    detenida = hilos.detener(monkeypatch, historial, "registrar")
    primero, segundo = hilos.la_segunda_espera(
        detenida,
        lambda: _oprimir_autorizar_cambio(de_direccion, uno, envio_del_uno),
        lambda: _oprimir_autorizar_cambio(del_gerente, dos, envio_del_dos),
    )

    assert primero.resultado() == ["Cambio 1 al C-1 autorizado."]
    assert segundo.resultado() == [
        "El cambio 2 del C-1 cambió desde que abriste la pantalla: revísalo y vuelve a autorizar."
    ]
    dos.refresh_from_db()
    assert (dos.estado, dos.resuelto_por) == (EstadoDeCambio.POR_AUTORIZAR, None)


def test_la_base_del_lote_que_entra_es_la_que_se_comparo(
    monkeypatch, obra, residente, direccion, muros, archivos_en_memoria, dos_cambios
):
    dos = dos_cambios[1]
    lote_3 = en_lotes(muros["Muro PB"], 3)
    cliente, _, envio = _en_su_pagina(direccion, dos)

    # Dirección ya leyó el avance; antes de que termine, el residente captura 25 %.
    detenida = hilos.detener(monkeypatch, capturas, "pasos")
    de_direccion = hilos.en_otro_hilo(lambda: _oprimir_autorizar_cambio(cliente, dos, envio))
    detenida.esperar()
    capturar_con_foto(archivos_en_memoria, residente, obra, lote_3, 25, maistro=el_maistro(obra))
    detenida.soltar()
    de_direccion.resultado()

    dos.refresh_from_db()
    pasos = PartidaDelAlcance.objects.filter(partida=lote_3[0]).values_list("paso_base", flat=True)
    assert (dos.estado, list(pasos)) in (
        (EstadoDeCambio.AUTORIZADO, [0]),
        (EstadoDeCambio.POR_AUTORIZAR, []),
    )

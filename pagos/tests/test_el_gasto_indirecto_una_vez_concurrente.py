"""Dos envíos a la vez de la captura de un gasto indirecto (spec #92, ticket #95; ADR 0032), por la
pantalla, con el arnés de hilos y dos clientes de C1: el primero se detiene dentro de su
operación, con el token ya apartado en el registro común, y el segundo espera ese token. Capturar
no toma ningún candado: lo único que los ordena es el token, así que dos formularios distintos no
se esperan.

Los datos están en `pagos.tests.casos_de_los_gastos_indirectos`, sin sus gastos: Arboleda al
6.03 % (bolsa de indirectos de $3,215.04) con «Vigilancia nocturna» por $850.50 ya capturada por C1.
Con una sola renta de $1,200.00 lo disponible queda en $1,164.54; con una duplicada, en -$35.46, y
daría un aviso de rebase.
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from cuentas import doble_envio
from obras.models import Aviso
from pagos import bolsa_de_indirectos
from pagos.models import GastoIndirecto
from pagos.tests.casos_de_los_gastos_indirectos import RENTA, VIGILANCIA, Gastos, dia
from tests import hilos
from tests.elementos import mensajes_con_su_nivel
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

URL = reverse("pagos:gastos_indirectos")
YA_SE_HABIA_ENVIADO = (
    "Ese formulario ya se había enviado: no se capturó otro gasto indirecto. Para capturar otro, "
    "abre el formulario de nuevo.",
    "info",
)


@pytest.fixture
def c(time_machine):
    casos = Gastos(time_machine, con_gastos=False)
    casos.capturar(casos.c1, casos.arboleda, VIGILANCIA, dia(10, 14), "850.50")
    return casos


@pytest.fixture
def clientes(c):
    return hilos.dos_clientes(c.c1)


def _lista(obra) -> str:
    return f"{URL}?obra={obra.pk}"


def _renta(cliente, c, **cambios) -> dict:
    """Lo que manda la captura abierta por `cliente`, con la renta del 5 oct en Arboleda."""
    renta = {"obra": str(c.arboleda.pk), "concepto": RENTA, "fecha": "2026-10-05"}
    renta |= {"monto": "1200.00", **cambios}
    return {**envio_al_abrir(cliente, URL), **{campo: [v] for campo, v in renta.items()}}


def _rentas(c) -> int:
    return GastoIndirecto.objects.filter(obra=c.arboleda, concepto=RENTA).count()


def _mensajes_en_la_lista(cliente, c) -> list[tuple[str, str]]:
    return mensajes_con_su_nivel(cliente.get(_lista(c.arboleda)).content.decode())


def test_el_mismo_formulario_a_la_vez_captura_una_sola_renta(monkeypatch, clientes, c):
    primera_detenida = hilos.detener(monkeypatch, doble_envio, "apartar")
    envio = _renta(clientes[0], c)

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: clientes[0].post(URL, envio),
        lambda: clientes[1].post(URL, envio),
    )

    destinos = [r["Location"] for r in (primera.resultado(), segunda.resultado())]
    assert destinos == [_lista(c.arboleda)] * 2
    assert _rentas(c) == 1
    assert _mensajes_en_la_lista(clientes[0], c) == [
        (f"Gasto indirecto «{RENTA}» capturado en Arboleda.", "success")
    ]
    assert _mensajes_en_la_lista(clientes[1], c) == [YA_SE_HABIA_ENVIADO]
    # Con una sola renta no se rebasa: ningún aviso.
    assert bolsa_de_indirectos.de(c.arboleda).disponible == D("1164.54")
    assert not Aviso.objects.exists()


def test_dos_formularios_distintos_a_la_vez_capturan_las_dos_rentas(monkeypatch, clientes, c):
    primera_detenida = hilos.detener(monkeypatch, doble_envio, "apartar")
    uno, otro = _renta(clientes[0], c), _renta(clientes[1], c)

    primera = hilos.en_otro_hilo(lambda: clientes[0].post(URL, uno))
    primera_detenida.esperar()
    try:
        # El otro formulario no espera al primero: no comparten token ni candado.
        segunda = hilos.en_otro_hilo(lambda: clientes[1].post(URL, otro))
        assert segunda.termina_en(hilos.PAUSA), "el otro formulario esperó al primero"
    finally:
        primera_detenida.soltar()

    assert [h.resultado()["Location"] for h in (primera, segunda)] == [_lista(c.arboleda)] * 2
    assert _rentas(c) == 2
    assert bolsa_de_indirectos.de(c.arboleda).disponible == D("-35.46")


def test_el_segundo_envio_sin_concepto_mientras_el_primero_se_captura_ve_el_mensaje(
    monkeypatch, clientes, c
):
    """El segundo envío llega sin concepto y pregunta por el token cuando el primero aún no se
    captura; el primero termina antes de que el segundo pinte su rechazo: la pantalla vuelve a
    preguntar, y el mensaje le gana."""
    envio = _renta(clientes[0], c)
    ya_pregunto = hilos.detener(monkeypatch, doble_envio, "preguntar")

    segunda = hilos.en_otro_hilo(lambda: clientes[1].post(URL, {**envio, "concepto": [""]}))
    ya_pregunto.esperar()  # la segunda preguntó: nadie había mandado ese formulario
    try:
        primera = hilos.en_otro_hilo(lambda: clientes[0].post(URL, envio)).resultado()
    finally:
        ya_pregunto.soltar()

    assert primera["Location"] == _lista(c.arboleda)
    # La segunda no se queda en la captura (200) con «Este campo es obligatorio.»: va a la lista.
    assert segunda.resultado().get("Location") == _lista(c.arboleda)
    assert GastoIndirecto.objects.filter(obra=c.arboleda).count() == 2
    assert _mensajes_en_la_lista(clientes[1], c) == [YA_SE_HABIA_ENVIADO]

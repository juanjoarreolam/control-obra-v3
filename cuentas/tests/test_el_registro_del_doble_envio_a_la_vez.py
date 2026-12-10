"""Dos envíos a la vez del mismo token en el registro común de formularios ya enviados
(`cuentas.doble_envio`, ADR 0032), y apartar fuera de una transacción. El token es único en toda
la base: el segundo que lo aparta espera a que el primero termine. Si el primero registró, el
segundo se entera de que ya se envió, con lo que anotó el primero; si el primero se rechazó, el
segundo aparta y sigue. Ninguno de esos choques rompe la transacción de quien aparta.

Cada envío corre en su hilo, con su conexión (`tests.hilos`); el primero se detiene con el token
ya apartado, dentro de su transacción. Los formularios son datos sueltos: «los pagos del pedido 7»
y «Recibir del pedido 7»."""

import uuid

import pytest
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.transaction import TransactionManagementError

from cuentas import doble_envio
from cuentas.doble_envio import Formulario
from cuentas.models import FormularioEnviado
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

LOS_PAGOS_DEL_PEDIDO_7 = Formulario("pagos de un pedido", 7)
RECIBIR_DEL_PEDIDO_7 = Formulario("recibir", 7)


class _Rechazada(Exception):
    """El rechazo de la operación del primer envío: lo que apartó se deshace con ella."""


@pytest.fixture
def contabilidad():
    return get_user_model().objects.create_user("contabilidad")


@pytest.fixture
def almacenista():
    return get_user_model().objects.create_user("almacenista")


def _envio(token, formulario, quien, registrado: int, *, rechazado: bool = False):
    """La operación de un envío: aparta el token, anota lo que registró y cierra (o se rechaza).
    Si el registro contesta que ya se envió o que caducó, devuelve esa respuesta y cuántos
    renglones tiene el registro, leídos en la misma transacción: sigue utilizable."""

    def operacion():
        with transaction.atomic():
            try:
                doble_envio.apartar(token, formulario, quien)
            except (doble_envio.YaSeEnvio, doble_envio.Caduco) as respuesta:
                return respuesta, FormularioEnviado.objects.count()
            doble_envio.anotar(token, registrado)
            if rechazado:
                raise _Rechazada
            return None, registrado

    return operacion


def test_el_segundo_espera_al_primero_y_se_entera_de_lo_que_anoto(monkeypatch, contabilidad):
    token = uuid.uuid4()
    detenida = hilos.detener(monkeypatch, doble_envio, "anotar")

    primero, segundo = hilos.la_segunda_espera(
        detenida,
        _envio(token, LOS_PAGOS_DEL_PEDIDO_7, contabilidad, 41),
        _envio(token, LOS_PAGOS_DEL_PEDIDO_7, contabilidad, 99),
    )

    assert primero.resultado() == (None, 41)
    ya, renglones = segundo.resultado()
    assert isinstance(ya, doble_envio.YaSeEnvio)
    assert ya.registrado == 41
    assert renglones == 1
    assert FormularioEnviado.objects.get().registrado == 41


def test_si_el_primero_se_rechaza_el_segundo_aparta_y_sigue(monkeypatch, contabilidad, almacenista):
    token = uuid.uuid4()
    detenida = hilos.detener(monkeypatch, doble_envio, "apartar")

    primero, segundo = hilos.la_segunda_espera(
        detenida,
        _envio(token, LOS_PAGOS_DEL_PEDIDO_7, contabilidad, 41, rechazado=True),
        _envio(token, LOS_PAGOS_DEL_PEDIDO_7, almacenista, 42),
    )

    with pytest.raises(_Rechazada):
        primero.resultado()
    assert segundo.resultado() == (None, 42)
    (enviado,) = FormularioEnviado.objects.all()
    assert (enviado.enviado_por, enviado.registrado) == (almacenista, 42)


def test_el_mismo_token_por_dos_formularios_a_la_vez_caduca_al_segundo(
    monkeypatch, contabilidad, almacenista
):
    token = uuid.uuid4()
    detenida = hilos.detener(monkeypatch, doble_envio, "anotar")

    primero, segundo = hilos.la_segunda_espera(
        detenida,
        _envio(token, LOS_PAGOS_DEL_PEDIDO_7, contabilidad, 41),
        _envio(token, RECIBIR_DEL_PEDIDO_7, almacenista, 42),
    )

    # Ninguno se queda esperando sin fin: los dos terminan.
    assert primero.resultado() == (None, 41)
    caduco, renglones = segundo.resultado()
    assert isinstance(caduco, doble_envio.Caduco)
    assert renglones == 1
    (enviado,) = FormularioEnviado.objects.all()
    assert (enviado.clase, enviado.registrado) == ("pagos de un pedido", 41)


def test_dos_tokens_del_mismo_formulario_no_se_esperan(monkeypatch, contabilidad):
    uno, otro = uuid.uuid4(), uuid.uuid4()
    detenida = hilos.detener(monkeypatch, doble_envio, "anotar")

    primero = hilos.en_otro_hilo(_envio(uno, LOS_PAGOS_DEL_PEDIDO_7, contabilidad, 41))
    detenida.esperar()
    try:
        segundo = hilos.en_otro_hilo(_envio(otro, LOS_PAGOS_DEL_PEDIDO_7, contabilidad, 42))
        # Termina mientras el primero sigue detenido con su token apartado: no lo esperó.
        assert segundo.termina_en(hilos.PAUSA)
    finally:
        detenida.soltar()

    assert primero.resultado() == (None, 41)
    assert segundo.resultado() == (None, 42)
    assert sorted(FormularioEnviado.objects.values_list("registrado", flat=True)) == [41, 42]


def test_apartar_fuera_de_una_transaccion_es_un_error_de_programacion(contabilidad):
    with pytest.raises(TransactionManagementError) as error:
        doble_envio.apartar(uuid.uuid4(), LOS_PAGOS_DEL_PEDIDO_7, contabilidad)

    # No es un rechazo para el usuario.
    assert not isinstance(error.value, doble_envio.YaSeEnvio | doble_envio.Caduco)
    assert not FormularioEnviado.objects.exists()
    # Control: dentro de una transacción, aparta.
    with transaction.atomic():
        doble_envio.apartar(uuid.uuid4(), LOS_PAGOS_DEL_PEDIDO_7, contabilidad)
    assert FormularioEnviado.objects.count() == 1

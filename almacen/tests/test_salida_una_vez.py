"""La salida del almacén a una partida enviada dos veces registra una sola (spec #61, ticket #67;
ADR 0032), y la pantalla de la salida pregunta por el token antes de decidir cuál de sus dos
formularios pinta: el de la salida a una partida y el de la salida a varios conceptos cuentan como
el mismo. Datos y ayudas: `almacen.tests.salida_una_vez`."""

import uuid
from decimal import Decimal as D

import pytest
from django.db import transaction

from almacen import libro, salidas, traspasos, unidades
from almacen.tests.salida_una_vez import (
    REGISTRADA,
    TRES_REGISTRADAS,
    YA_ENVIADA,
    YA_ENVIADAS,
    a_la_partida,
    a_varios_conceptos,
    abierta,
    cantidades,
    con_requisiciones,
    en_la_lista,
    en_la_salida,
    errores,
    fuera_de_explosion,
    manda,
    mensajes,
    registradas,
)
from almacen.tests.test_salidas import obra_con_almacen
from cuentas import doble_envio
from cuentas.doble_envio import CADUCO
from cuentas.models import FormularioEnviado
from obras.tests.utiles import asignar, crear_usuario
from presupuesto.tests.utiles import publicar_sintetico, sin_el_edificio_1
from tests.elementos import elemento
from tests.enviar_una_vez import CAMPO, declaradas, revisar
from tests.envio import PROTEGIDO

pytestmark = pytest.mark.django_db

SIN_EXISTENCIA = "Cemento gris: Sale más de la existencia: hay 0 bulto."
MUROS_1_RETIRADA = (
    "«Muros · Entrega de Edificio 1» ya no está en el presupuesto vigente: no admite cargos nuevos."
)


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def cemento(g):
    return g.entra("MAT-CEM", "10")


@pytest.fixture
def almacenista(client, g):
    client.force_login(g.almacenista)
    return client


@pytest.fixture
def de_requisiciones(g):
    with con_requisiciones(g):
        yield


def _a_muros(g, cemento, edificio: int = 1) -> str:
    return a_la_partida(g, cemento, g.muros(edificio))


def _abierta(client, g, cemento, cantidad: str, edificio: int = 1) -> dict:
    """Una apertura de la salida del cemento a Muros de la entrega `edificio`, con `cantidad`."""
    return abierta(client, _a_muros(g, cemento, edificio), {"cantidad": cantidad})


# La salida a una partida enviada dos veces registra una sola.


def test_dos_envios_del_mismo_formulario_registran_una_sola_salida(almacenista, g, cemento):
    url = _a_muros(g, cemento)
    envio = _abierta(almacenista, g, cemento, "3")

    primero = manda(almacenista, url, envio)
    segundo = manda(almacenista, url, envio)

    (salida,) = salidas.de_la_obra(g.obra)
    assert (salida.partida, salida.cantidad, salida.fuera_de_explosion) == (g.muros(1), 3, False)
    assert libro.existencia(cemento) == D("7")
    assert en_la_salida(primero, salida) and mensajes(primero) == [REGISTRADA]
    assert en_la_salida(segundo, salida) and mensajes(segundo) == [YA_ENVIADA]


def test_el_segundo_envio_sin_existencia_ve_el_mensaje_y_no_el_rechazo(almacenista, g):
    cemento = g.entra("MAT-CEM", "3")
    url = _a_muros(g, cemento)
    envio = _abierta(almacenista, g, cemento, "3")

    manda(almacenista, url, envio)
    segundo = manda(almacenista, url, envio)

    (salida,) = salidas.de_la_obra(g.obra)
    assert en_la_salida(segundo, salida) and mensajes(segundo) == [YA_ENVIADA]
    assert SIN_EXISTENCIA not in segundo.content.decode()
    assert libro.existencia(cemento) == 0
    # Control: un formulario nuevo con lo mismo sí ve el rechazo, sin registrar.
    otro = manda(almacenista, url, _abierta(almacenista, g, cemento, "3"))
    assert errores(otro) == [SIN_EXISTENCIA]
    assert salidas.de_la_obra(g.obra).count() == 1


def test_en_kilo_dos_envios_registran_una_salida_de_150_kilo(almacenista, g, cemento):
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    url = _a_muros(g, cemento)
    envio = abierta(almacenista, url, {"cantidad": "150", "unidad": str(kilo.pk)})

    manda(almacenista, url, envio)
    segundo = manda(almacenista, url, envio)

    (salida,) = salidas.de_la_obra(g.obra)
    assert (salida.cantidad, salida.unidad, salida.cantidad_en_opus) == (150, "kilo", 3)
    assert libro.existencia(cemento) == D("7")
    assert mensajes(segundo) == [YA_ENVIADA]


def test_atras_con_otra_cantidad_no_cambia_nada(almacenista, g, cemento):
    url = _a_muros(g, cemento)
    envio = _abierta(almacenista, g, cemento, "3")

    manda(almacenista, url, envio)
    segundo = manda(almacenista, url, envio, {"cantidad": "5"})

    (salida,) = salidas.de_la_obra(g.obra)
    assert en_la_salida(segundo, salida) and mensajes(segundo) == [YA_ENVIADA]
    assert salida.cantidad == 3
    assert libro.existencia(cemento) == D("7")


def test_el_segundo_envio_con_la_cantidad_en_0_ve_el_mensaje_y_no_un_error(almacenista, g, cemento):
    url = _a_muros(g, cemento)
    envio = _abierta(almacenista, g, cemento, "3")

    manda(almacenista, url, envio)
    segundo = manda(almacenista, url, envio, {"cantidad": "0"})

    (salida,) = salidas.de_la_obra(g.obra)
    assert en_la_salida(segundo, salida) and mensajes(segundo) == [YA_ENVIADA]
    assert salida.cantidad == 3
    assert libro.existencia(cemento) == D("7")


def test_el_segundo_envio_lleva_a_su_salida_aunque_otra_se_registre_despues(
    almacenista, g, cemento
):
    url = _a_muros(g, cemento)
    envio = _abierta(almacenista, g, cemento, "3")
    manda(almacenista, url, envio)
    otro = _abierta(almacenista, g, cemento, "2", edificio=2)
    manda(almacenista, _a_muros(g, cemento, 2), otro)

    segundo = manda(almacenista, url, envio)

    de_3, de_2 = salidas.de_la_obra(g.obra).order_by("pk")
    assert registradas(g) == [(g.muros(1), 3), (g.muros(2), 2)]
    assert en_la_salida(segundo, de_3) and mensajes(segundo) == [YA_ENVIADA]
    assert not en_la_salida(segundo, de_2)
    assert libro.existencia(cemento) == D("5")


def test_el_formulario_abierto_de_nuevo_registra_otra_salida(almacenista, g, cemento):
    url = _a_muros(g, cemento)
    manda(almacenista, url, _abierta(almacenista, g, cemento, "3"))

    otra = manda(almacenista, url, _abierta(almacenista, g, cemento, "3"))

    primera, segunda = salidas.de_la_obra(g.obra).order_by("pk")
    assert registradas(g) == [(g.muros(1), 3), (g.muros(1), 3)]
    assert libro.existencia(cemento) == D("4")
    assert (primera.fuera_de_explosion, segunda.fuera_de_explosion) == (False, True)
    assert en_la_salida(otra, segunda)
    assert mensajes(otra) == [REGISTRADA, fuera_de_explosion("6")]


def test_dos_pestanas_abiertas_a_la_vez_registran_las_dos(almacenista, g, cemento):
    url = _a_muros(g, cemento)
    una = _abierta(almacenista, g, cemento, "3")
    otra = _abierta(almacenista, g, cemento, "2")
    assert una["token"] != otra["token"]

    manda(almacenista, url, una)
    segunda = manda(almacenista, url, otra)

    # 3 y 2 rebasan los 4 de su explosión: la segunda queda fuera.
    assert mensajes(segunda) == [REGISTRADA, fuera_de_explosion("5")]
    assert registradas(g) == [(g.muros(1), 3), (g.muros(1), 2)]
    assert libro.existencia(cemento) == D("5")


# La pregunta va antes de decidir cuál de las dos se pinta, y acepta el token de cualquiera.


def test_el_token_de_una_salida_a_una_partida_en_la_de_varios_conceptos_lleva_a_ella(
    almacenista, g, cemento, de_requisiciones
):
    envio = _abierta(almacenista, g, cemento, "3")
    manda(almacenista, _a_muros(g, cemento), envio)
    varios = a_varios_conceptos(g, cemento)
    con_ese_token = {
        **abierta(almacenista, varios, cantidades(g, {1: "3", 2: "2", 3: "1"})),
        "token": envio["token"],
    }

    respuesta = manda(almacenista, varios, con_ese_token)

    (salida,) = salidas.de_la_obra(g.obra)
    assert en_la_salida(respuesta, salida) and mensajes(respuesta) == [YA_ENVIADA]
    assert libro.existencia(cemento) == D("7")


def test_el_token_de_una_salida_a_varios_conceptos_en_la_de_una_partida_lleva_a_la_lista(
    almacenista, g, de_requisiciones
):
    cemento = g.entra("MAT-CEM", "12")
    varios = a_varios_conceptos(g, cemento)
    envio = abierta(almacenista, varios, cantidades(g, {1: "3", 2: "2", 3: "1"}))
    manda(almacenista, varios, envio)
    con_ese_token = {**_abierta(almacenista, g, cemento, "3"), "token": envio["token"]}

    respuesta = manda(almacenista, _a_muros(g, cemento), con_ese_token)

    assert en_la_lista(respuesta, g.obra) and mensajes(respuesta) == [YA_ENVIADAS]
    assert registradas(g) == [(g.muros(1), 3), (g.muros(2), 2), (g.muros(3), 1)]
    assert libro.existencia(cemento) == D("6")


def test_el_segundo_envio_a_una_partida_que_dejo_de_admitir_cargos_lleva_a_la_salida(
    almacenista, g, cemento
):
    muros_1 = g.muros(1)
    url = a_la_partida(g, cemento, muros_1)
    envio = _abierta(almacenista, g, cemento, "3")
    manda(almacenista, url, envio)
    publicar_sintetico(g.obra, sin_el_edificio_1())  # Muros del Edificio 1 ya no admite cargos

    segundo = manda(almacenista, url, envio)

    (salida,) = salidas.de_la_obra(g.obra)
    assert en_la_salida(segundo, salida) and mensajes(segundo) == [YA_ENVIADA]
    assert MUROS_1_RETIRADA not in segundo.content.decode()
    # Control: un formulario nuevo a esa misma partida se rechaza, sin registrar, como hoy.
    nuevo = manda(almacenista, url, abierta(almacenista, url, {"cantidad": "3"}))
    assert nuevo.status_code == 200
    assert errores(nuevo) == [MUROS_1_RETIRADA]
    assert salidas.de_la_obra(g.obra).count() == 1
    assert libro.existencia(cemento) == D("7")


# El permiso va antes que la pregunta por el token.


def test_quien_solo_ve_el_almacen_recibe_403_aunque_el_formulario_ya_se_haya_enviado(
    client, g, cemento
):
    contabilidad = crear_usuario("contabilidad")
    asignar(contabilidad, "contabilidad", g.obra)
    client.force_login(g.almacenista)
    url = _a_muros(g, cemento)
    envio = _abierta(client, g, cemento, "3")
    manda(client, url, envio)

    client.force_login(contabilidad)
    respuesta = client.post(url, envio)
    despues = client.get(_a_muros(g, cemento)).content.decode()

    assert respuesta.status_code == 403
    assert "ya se había enviado" not in respuesta.content.decode()
    assert "ya se había enviado" not in despues
    # Control: el almacenista con ese token llega a la salida con el mensaje.
    client.force_login(g.almacenista)
    (salida,) = salidas.de_la_obra(g.obra)
    otra_vez = manda(client, url, envio)
    assert en_la_salida(otra_vez, salida) and mensajes(otra_vez) == [YA_ENVIADA]
    assert libro.existencia(cemento) == D("7")


# Sin token, con uno ilegible o con el de otro formulario: «caducó», y no se registra nada.


# La existencia con que abre cada una.
_EXISTENCIA = {"a una partida": "10", "a varios conceptos": "12"}


def _pantalla(g, cemento, cual: str) -> tuple[str, dict]:
    """La URL de la salida a una partida (con 3 a Muros del Edificio 1) o de la de varios conceptos
    (con 3, 2 y 1), y lo que manda."""
    if cual == "a una partida":
        return _a_muros(g, cemento), {"cantidad": "3"}
    return a_varios_conceptos(g, cemento), cantidades(g, {1: "3", 2: "2", 3: "1"})


def _lo_que_registra(g, cual: str) -> tuple[tuple[str, str], list[tuple]]:
    """El mensaje y las salidas (partida, cantidad) que registra lo que manda `_pantalla`."""
    if cual == "a una partida":
        return REGISTRADA, [(g.muros(1), 3)]
    return TRES_REGISTRADAS, [(g.muros(1), 3), (g.muros(2), 2), (g.muros(3), 1)]


@pytest.mark.parametrize("token", [None, "no-es-un-token"], ids=["sin-token", "ilegible"])
@pytest.mark.parametrize("cual", ["a una partida", "a varios conceptos"])
def test_sin_token_o_con_uno_ilegible_caduco_y_no_se_registra_nada(
    almacenista, g, de_requisiciones, cual, token
):
    cemento = g.entra("MAT-CEM", _EXISTENCIA[cual])
    url, datos = _pantalla(g, cemento, cual)
    envio = abierta(almacenista, url, datos)
    if token is None:
        del envio["token"]
    else:
        envio["token"] = token

    respuesta = manda(almacenista, url, envio)

    assert respuesta.status_code == 200 and respuesta.redirect_chain == []
    assert errores(respuesta) == [CADUCO]
    assert libro.existencia(cemento) == D(_EXISTENCIA[cual])
    assert not salidas.de_la_obra(g.obra).exists()
    # Control: abierto de nuevo, se registra lo que manda.
    abierto = manda(almacenista, url, abierta(almacenista, url, datos))
    mensaje, salen = _lo_que_registra(g, cual)
    assert mensajes(abierto) == [mensaje]
    assert registradas(g) == salen


def test_el_token_de_una_salida_de_cumbres_en_arboleda_caduca_y_no_lleva_a_ella(client, g, cemento):
    cumbres = obra_con_almacen("Cumbres")
    de_cumbres = cumbres.entra("MAT-CEM", "10")
    client.force_login(cumbres.almacenista)
    en_cumbres = a_la_partida(cumbres, de_cumbres, cumbres.muros(1))
    envio = abierta(client, en_cumbres, {"cantidad": "3"})
    manda(client, en_cumbres, envio)
    (salida_de_cumbres,) = salidas.de_la_obra(cumbres.obra)

    client.force_login(g.almacenista)
    url = _a_muros(g, cemento)
    respuesta = manda(client, url, {**_abierta(client, g, cemento, "3"), "token": envio["token"]})

    assert respuesta.redirect_chain == []
    assert errores(respuesta) == [CADUCO]
    assert not salidas.de_la_obra(g.obra).exists()
    assert libro.existencia(cemento) == D("10")
    # Control: ese token, en Cumbres, lleva a su salida con el mensaje.
    client.force_login(cumbres.almacenista)
    en_la_suya = manda(client, en_cumbres, envio)
    assert en_la_salida(en_la_suya, salida_de_cumbres) and mensajes(en_la_suya) == [YA_ENVIADA]
    assert salidas.de_la_obra(cumbres.obra).count() == 1


@pytest.mark.parametrize("cual", ["a una partida", "a varios conceptos"])
def test_el_token_apartado_por_el_traspaso_que_envia_arboleda_caduca(
    almacenista, g, de_requisiciones, cual
):
    """El token que el registro tiene apartado por «Enviar a otro almacén» de Arboleda (ticket #69),
    con el formulario que le da `traspasos`."""
    cemento = g.entra("MAT-CEM", _EXISTENCIA[cual])
    url, datos = _pantalla(g, cemento, cual)
    token = uuid.uuid4()
    with transaction.atomic():
        doble_envio.apartar(token, traspasos.formulario_del_envio(g.obra), g.almacenista)

    respuesta = manda(almacenista, url, abierta(almacenista, url, datos), {"token": str(token)})

    assert respuesta.redirect_chain == []
    assert errores(respuesta) == [CADUCO]
    assert libro.existencia(cemento) == D(_EXISTENCIA[cual])
    assert not salidas.de_la_obra(g.obra).exists()


@pytest.mark.parametrize("cual", ["a una partida", "a varios conceptos"])
def test_el_token_de_otro_formulario_caduca_tambien_si_ademas_falta_la_cantidad(
    almacenista, g, de_requisiciones, cual
):
    cemento = g.entra("MAT-CEM", _EXISTENCIA[cual])
    url, datos = _pantalla(g, cemento, cual)
    sin_cantidad = dict.fromkeys(datos, "")
    token = uuid.uuid4()
    with transaction.atomic():
        doble_envio.apartar(token, traspasos.formulario_del_envio(g.obra), g.almacenista)

    respuesta = manda(
        almacenista, url, abierta(almacenista, url, datos), {**sin_cantidad, "token": str(token)}
    )

    assert respuesta.redirect_chain == []
    assert CADUCO in errores(respuesta)
    assert not salidas.de_la_obra(g.obra).exists()
    # Control: con su propio token y sin cantidad, se rechaza sin decir que caducó.
    con_el_suyo = manda(almacenista, url, abierta(almacenista, url, datos), sin_cantidad)
    assert con_el_suyo.status_code == 200 and con_el_suyo.redirect_chain == []
    assert CADUCO not in con_el_suyo.content.decode()


# Los dos formularios llevan la marca con el campo y el script.


def test_las_dos_pantallas_traen_la_marca_el_campo_y_el_script(
    almacenista, g, cemento, de_requisiciones
):
    a_una = almacenista.get(_a_muros(g, cemento)).content.decode()
    a_varios = almacenista.get(a_varios_conceptos(g, cemento)).content.decode()

    for pagina, campo in (
        (a_una, 'name="cantidad"'),
        (a_varios, f'name="cantidad-{g.muros(3).pk}"'),
    ):
        assert revisar(pagina) == []
        formulario = elemento(pagina, PROTEGIDO)
        assert campo in formulario and CAMPO in formulario
    # La guarda las recoge: las pantallas están declaradas con su plantilla.
    assert {
        ("la salida a una partida", ("almacen/salida_captura.html",)),
        ("la salida a varios conceptos", ("almacen/salida_por_concepto.html",)),
    } <= {(pantalla.nombre, pantalla.plantillas) for pantalla in declaradas()}


# Las operaciones se siguen llamando sin token.


def test_registrar_dos_veces_sin_token_registra_dos_salidas_y_no_anota_nada(g, cemento):
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("3"), recibe="Don Chuy")
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("3"), recibe="Don Chuy")

    assert registradas(g) == [(g.muros(1), 3), (g.muros(1), 3)]
    assert libro.existencia(cemento) == D("4")
    assert not FormularioEnviado.objects.exists()


def test_registrar_un_envio_dos_veces_sin_token_registra_las_dos_veces(g):
    cemento = g.entra("MAT-CEM", "12")
    por_partida = {g.muros(1): D("3"), g.muros(2): D("2"), g.muros(3): D("1")}

    salidas.registrar_envio(g.almacenista, cemento, por_partida, recibe="Don Chuy")
    salidas.registrar_envio(g.almacenista, cemento, por_partida, recibe="Don Chuy")

    assert len(registradas(g)) == 6
    assert libro.existencia(cemento) == D("0")
    assert not FormularioEnviado.objects.exists()


# La operación aparta el token como lo primero: antes de validar nada y de confirmar las fotos.


def test_registrar_con_el_token_que_ya_registro_dice_que_ya_se_envio_antes_que_un_rechazo(
    g, cemento
):
    token = uuid.uuid4()
    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("3"), recibe="Don Chuy", token=token
    )
    de_cumbres = obra_con_almacen("Cumbres").muros(1)

    with pytest.raises(doble_envio.YaSeEnvio) as ya:
        salidas.registrar(
            g.almacenista, cemento, de_cumbres, D("3"), recibe="Don Chuy", token=token
        )

    assert ya.value.registrado == salida.pk
    # Control: con otro token, la misma salida se rechaza por su partida.
    with pytest.raises(salidas.SalidaRechazada, match="es de otra obra"):
        salidas.registrar(
            g.almacenista, cemento, de_cumbres, D("3"), recibe="Don Chuy", token=uuid.uuid4()
        )
    assert registradas(g) == [(g.muros(1), 3)]


def test_registrar_un_envio_con_el_token_que_ya_registro_dice_que_ya_se_envio_antes_que_un_rechazo(
    g,
):
    cemento = g.entra("MAT-CEM", "12")
    token = uuid.uuid4()
    salidas.registrar_envio(
        g.almacenista, cemento, {g.muros(1): D("3")}, recibe="Don Chuy", token=token
    )

    with pytest.raises(doble_envio.YaSeEnvio):
        salidas.registrar_envio(g.almacenista, cemento, {}, recibe="Don Chuy", token=token)

    # Control: con otro token, el envío sin cantidades se rechaza.
    with pytest.raises(salidas.SalidaRechazada, match="Anota cuánto sale"):
        salidas.registrar_envio(g.almacenista, cemento, {}, recibe="Don Chuy", token=uuid.uuid4())
    assert registradas(g) == [(g.muros(1), 3)]

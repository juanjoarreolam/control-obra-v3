"""La devolución al almacén enviada dos veces regresa el material una sola vez (spec #61, ticket
#68; ADR 0032). Su formulario vive en la pantalla de la salida, con su propio token, distinto en
cada apertura; el formulario es «la devolución al almacén de esa salida». No se vuelve a pintar:
todo rechazo es un mensaje de error en la lista de mensajes de la salida, que abre el formulario
con un token nuevo.

Datos: en Arboleda hay 10 bultos de «Cemento gris» y una salida de 3 a Muros de la Entrega de
Edificio 1: la existencia queda en 7 y hay 3 por devolver. Cada envío se arma con lo que la
pantalla de la salida pinta (`tests.envio.envio_al_abrir`), como el navegador sin JavaScript."""

import uuid
from decimal import Decimal as D

import pytest
from django.db import transaction
from django.urls import reverse

from almacen import libro, salidas
from almacen.models import Salida
from almacen.tests.test_salidas import obra_con_almacen
from cuentas import doble_envio
from cuentas.doble_envio import CADUCO, Formulario
from cuentas.models import FormularioEnviado
from obras.tests.utiles import asignar, crear_usuario
from tests.consultas import alrededor_del_candado, altas_de, anotar_consultas
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.enviar_una_vez import CAMPO, MARCA, SCRIPT, declaradas, revisar
from tests.envio import PROTEGIDO, como_datos, envio_al_abrir, lo_que_manda

pytestmark = pytest.mark.django_db

REGISTRADA = ("Devolución al almacén registrada.", "success")
YA_ENVIADO = (
    "Ese formulario ya se había enviado: no se registró otra devolución. Para registrar otra, "
    "abre el formulario de nuevo.",
    "info",
)
ANOTA = ("Anota cuánto regresa: una cantidad mayor que cero.", "error")


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def cemento(g):
    return g.entra("MAT-CEM", "10")


@pytest.fixture
def salida(g, cemento):
    """La salida de 3 bultos a Muros de la Entrega de Edificio 1: existencia 7, 3 por devolver."""
    return salidas.registrar(g.almacenista, cemento, g.muros(1), D("3"), recibe="Don Chuy")


@pytest.fixture
def almacenista(client, g):
    client.force_login(g.almacenista)
    return client


def _detalle(salida) -> str:
    return reverse("almacen:salida", args=[salida.pk])


def _abierta(client, salida) -> dict[str, list[str]]:
    """Lo que manda el formulario de la devolución de una apertura de la salida, con su token."""
    return envio_al_abrir(client, _detalle(salida))


def _devuelve(client, salida, envio, cantidad: str | None, **cambios):
    """Manda `envio` a la devolución de `salida` con `cantidad` (None: sin el campo) y sigue la
    redirección."""
    datos = {**envio, **cambios}
    if cantidad is None:
        datos.pop("cantidad", None)
    else:
        datos["cantidad"] = cantidad
    return client.post(reverse("almacen:devolver", args=[salida.pk]), datos, follow=True)


def _mensajes(respuesta) -> list[tuple[str, str]]:
    return mensajes_con_su_nivel(respuesta.content.decode())


def _en_la_salida(respuesta, salida) -> bool:
    return respuesta.redirect_chain == [(_detalle(salida), 302)]


def _estado(salida, cemento) -> tuple[int, D, D]:
    """Cuántas devoluciones tiene la salida, la existencia y lo que queda por devolver."""
    return salida.devoluciones.count(), libro.existencia(cemento), salidas.por_devolver(salida)


# La devolución enviada dos veces regresa el material una sola vez.


def test_dos_envios_del_mismo_formulario_devuelven_una_sola_vez(almacenista, salida, cemento):
    envio = _abierta(almacenista, salida)

    primero = _devuelve(almacenista, salida, envio, "1")
    segundo = _devuelve(almacenista, salida, envio, "1")

    assert _estado(salida, cemento) == (1, D("8"), D("2"))
    assert _en_la_salida(primero, salida) and _mensajes(primero) == [REGISTRADA]
    assert _en_la_salida(segundo, salida) and _mensajes(segundo) == [YA_ENVIADO]


def test_el_segundo_envio_de_una_devolucion_total_ve_el_mensaje_y_no_el_rechazo(
    almacenista, salida, cemento
):
    envio = _abierta(almacenista, salida)

    primero = _devuelve(almacenista, salida, envio, "3")
    segundo = _devuelve(almacenista, salida, envio, "3")

    assert _mensajes(primero) == [REGISTRADA]
    assert _mensajes(segundo) == [YA_ENVIADO]
    assert _estado(salida, cemento) == (1, D("10"), D("0"))


def test_atras_con_otra_cantidad_no_cambia_nada(almacenista, salida, cemento):
    envio = _abierta(almacenista, salida)

    _devuelve(almacenista, salida, envio, "1")
    segundo = _devuelve(almacenista, salida, envio, "2")

    assert _mensajes(segundo) == [YA_ENVIADO]
    assert [d.cantidad for d in salida.devoluciones.all()] == [D("1")]
    assert _estado(salida, cemento) == (1, D("8"), D("2"))


def test_el_segundo_envio_sin_cantidad_ve_el_mensaje_y_no_anota_cuanto(
    almacenista, salida, cemento
):
    envio = _abierta(almacenista, salida)

    _devuelve(almacenista, salida, envio, "1")
    segundo = _devuelve(almacenista, salida, envio, "")

    assert _en_la_salida(segundo, salida) and _mensajes(segundo) == [YA_ENVIADO]
    assert _estado(salida, cemento) == (1, D("8"), D("2"))


def test_la_salida_abierta_de_nuevo_registra_otra_devolucion(almacenista, salida, cemento):
    _devuelve(almacenista, salida, _abierta(almacenista, salida), "1")

    otra = _devuelve(almacenista, salida, _abierta(almacenista, salida), "1")

    assert _mensajes(otra) == [REGISTRADA]
    assert _estado(salida, cemento) == (2, D("9"), D("1"))


def test_dos_pestanas_de_la_misma_salida_devuelven_las_dos(almacenista, salida, cemento):
    una, otra = _abierta(almacenista, salida), _abierta(almacenista, salida)
    assert una["token"] != otra["token"]

    _devuelve(almacenista, salida, una, "1")
    segunda = _devuelve(almacenista, salida, otra, "1")

    assert _mensajes(segunda) == [REGISTRADA]
    assert _estado(salida, cemento) == (2, D("9"), D("1"))


# El permiso va antes que la pregunta por el token.


def test_quien_solo_ve_el_almacen_recibe_403_aunque_el_formulario_ya_se_haya_enviado(
    client, g, salida, cemento
):
    contabilidad = crear_usuario("contabilidad")
    asignar(contabilidad, "contabilidad", g.obra)
    client.force_login(g.almacenista)
    envio = _abierta(client, salida)
    _devuelve(client, salida, envio, "1")

    client.force_login(contabilidad)
    respuesta = client.post(reverse("almacen:devolver", args=[salida.pk]), envio)
    despues = client.get(_detalle(salida)).content.decode()

    assert respuesta.status_code == 403
    assert "ya se había enviado" not in respuesta.content.decode()
    assert "ya se había enviado" not in despues
    # Control: el almacenista con ese token llega a la salida con el mensaje.
    client.force_login(g.almacenista)
    assert _mensajes(_devuelve(client, salida, envio, "1")) == [YA_ENVIADO]
    assert _estado(salida, cemento) == (1, D("8"), D("2"))


# Un rechazo no anota nada, y la salida abre el formulario con un token nuevo.


def test_un_rechazo_no_devuelve_nada_y_la_salida_abre_un_formulario_nuevo(
    almacenista, salida, cemento
):
    envio = _abierta(almacenista, salida)

    rechazo = _devuelve(almacenista, salida, envio, "4")

    # La salida se vuelve a pintar ahí mismo, con lo escrito, y no con una redirección.
    assert rechazo.redirect_chain == []
    assert _mensajes(rechazo) == [
        ("No se devuelve más de lo que salió. Quedan 3 bulto por devolver.", "error")
    ]
    assert _estado(salida, cemento) == (0, D("7"), D("3"))
    assert not FormularioEnviado.objects.exists()
    nuevo = como_datos(lo_que_manda(rechazo.content.decode(), PROTEGIDO))
    assert nuevo["token"] != envio["token"]
    assert nuevo["cantidad"] == ["4"]

    registrada = _devuelve(almacenista, salida, nuevo, "3")

    assert _mensajes(registrada) == [REGISTRADA]
    assert _estado(salida, cemento) == (1, D("10"), D("0"))


def test_el_envio_rechazado_otra_vez_con_su_token_y_otra_cantidad_se_registra(
    almacenista, salida, cemento
):
    envio = _abierta(almacenista, salida)
    _devuelve(almacenista, salida, envio, "4")

    otra_vez = _devuelve(almacenista, salida, envio, "3")

    assert _mensajes(otra_vez) == [REGISTRADA]
    assert _estado(salida, cemento) == (1, D("10"), D("0"))


def test_con_token_y_sin_cantidad_pide_cuanto_regresa(almacenista, salida, cemento):
    respuesta = _devuelve(almacenista, salida, _abierta(almacenista, salida), "")

    assert respuesta.redirect_chain == [] and _mensajes(respuesta) == [ANOTA]
    assert _estado(salida, cemento) == (0, D("7"), D("3"))


# Sin token, con uno ilegible o con el de otro formulario: «caducó».


@pytest.mark.parametrize("cantidad", ["1", "", None], ids=["con-1", "vacia", "sin-el-campo"])
def test_sin_token_caduco(almacenista, salida, cemento, cantidad):
    envio = _abierta(almacenista, salida)
    del envio["token"]

    respuesta = _devuelve(almacenista, salida, envio, cantidad)

    assert _en_la_salida(respuesta, salida)
    assert _mensajes(respuesta) == [(CADUCO, "error")]
    assert _estado(salida, cemento) == (0, D("7"), D("3"))


def test_con_un_token_ilegible_caduco(almacenista, salida, cemento):
    envio = _abierta(almacenista, salida)

    respuesta = _devuelve(almacenista, salida, envio, "1", token="no-es-un-token")

    assert _mensajes(respuesta) == [(CADUCO, "error")]
    assert _estado(salida, cemento) == (0, D("7"), D("3"))


def test_el_token_que_ya_devolvio_en_otra_salida_caduca_y_no_lleva_a_ella(
    g, almacenista, salida, cemento
):
    otra = salidas.registrar(g.almacenista, cemento, g.muros(2), D("2"), recibe="Don Chuy")
    de_la_otra = _abierta(almacenista, otra)
    _devuelve(almacenista, otra, de_la_otra, "1")

    respuesta = _devuelve(almacenista, salida, de_la_otra, "1")

    assert _en_la_salida(respuesta, salida)
    assert _mensajes(respuesta) == [(CADUCO, "error")]
    assert salidas.por_devolver(salida) == D("3")
    assert otra.devoluciones.count() == 1
    # Control: en su salida, ese token lleva a ella con el mensaje de ya enviado.
    en_la_suya = _devuelve(almacenista, otra, de_la_otra, "1")
    assert _en_la_salida(en_la_suya, otra) and _mensajes(en_la_suya) == [YA_ENVIADO]
    assert (otra.devoluciones.count(), salidas.por_devolver(otra)) == (1, D("1"))


def test_el_token_apartado_por_la_salida_a_una_partida_caduca(g, almacenista, salida, cemento):
    """El formulario de la salida a una partida de Arboleda: su token se aparta directo con la
    interface del registro."""
    token = uuid.uuid4()
    with transaction.atomic():
        doble_envio.apartar(token, Formulario("salida a una partida", g.obra.pk), g.almacenista)

    respuesta = _devuelve(almacenista, salida, _abierta(almacenista, salida), "1", token=str(token))

    assert _mensajes(respuesta) == [(CADUCO, "error")]
    assert _estado(salida, cemento) == (0, D("7"), D("3"))


# El formulario lleva la marca con el campo y el script.


def test_la_salida_con_algo_por_devolver_trae_la_marca_el_campo_y_el_script(almacenista, salida):
    pagina = almacenista.get(_detalle(salida)).content.decode()

    assert revisar(pagina) == []
    formulario = elemento(pagina, PROTEGIDO)
    assert 'name="cantidad"' in formulario and CAMPO in formulario
    # La guarda la recoge: la pantalla está declarada con su plantilla.
    assert ("la devolución al almacén", ("almacen/salida.html",)) in [
        (pantalla.nombre, pantalla.plantillas) for pantalla in declaradas()
    ]


def test_la_salida_ya_devuelta_entera_no_pinta_el_formulario(g, almacenista, salida):
    salidas.devolver(g.almacenista, salida, D("3"))

    pagina = almacenista.get(_detalle(salida)).content.decode()

    assert MARCA not in pagina and CAMPO not in pagina and not SCRIPT.search(pagina)
    assert 'name="cantidad"' not in pagina
    # Control: la pantalla sí pinta la salida, con su devolución.
    assert texto(elemento(pagina, "#devoluciones")) == "Devoluciones al almacén 1"


# La operación se sigue llamando sin token.


def test_la_operacion_sin_token_devuelve_cada_vez_y_no_anota_en_el_registro(g, salida, cemento):
    salidas.devolver(g.almacenista, salida, D("1"))
    salidas.devolver(g.almacenista, salida, D("1"))

    assert _estado(salida, cemento) == (2, D("9"), D("1"))
    assert not FormularioEnviado.objects.exists()


def test_la_operacion_aparta_el_token_despues_del_candado_de_la_salida(g, salida):
    """Quien aparta el token ya tiene tomado su documento (ADR 0010): al revés, dos formularios
    con el mismo token mandado a mano podrían esperarse uno al otro."""
    with anotar_consultas() as consultas:
        salidas.devolver(g.almacenista, salida, D("1"), token=uuid.uuid4())

    antes, despues = alrededor_del_candado(consultas, de=Salida)
    assert altas_de(antes, FormularioEnviado) == 0
    assert altas_de(despues, FormularioEnviado) == 1

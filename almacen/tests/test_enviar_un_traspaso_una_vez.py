"""Enviar dos veces el mismo traspaso saca el material del almacén una sola vez y deja un solo
traspaso en tránsito (spec #61, ticket #69; ADR 0032). El formulario es «el traspaso que envía esa
obra», con cualquier destino: no tiene documento, así que la operación aparta el token como lo
primero y anota el traspaso. Un envío rechazado se vuelve a pintar con el mismo token y lo
capturado, y se corrige desde la misma pantalla. Recibir un traspaso no cambia.

Datos: Bosques Arboleda tiene 3 bultos de «Cemento gris» y los envía a Cumbres, cuyo cemento
también va en bultos; Cumbres tiene 2 bultos en su almacén. Cada envío se arma con lo que la
pantalla pinta (`tests.envio.envio_al_abrir`), como el navegador sin JavaScript."""

import uuid
from decimal import Decimal as D

import pytest
from django.db import transaction
from django.urls import reverse

from almacen import almacenes, libro, traspasos
from almacen.models import Traspaso
from almacen.tests.test_salidas import obra_con_almacen
from cuentas import doble_envio
from cuentas.doble_envio import CADUCO, Formulario
from cuentas.models import FormularioEnviado
from obras.tests.utiles import asignar, crear_usuario
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.enviar_una_vez import CAMPO, MARCA, SCRIPT, declaradas, revisar
from tests.envio import PROTEGIDO, como_datos, envio_al_abrir, lo_que_manda

pytestmark = pytest.mark.django_db

YA_ENVIADO = (
    "Ese formulario ya se había enviado: no se envió otro traspaso. Para enviar otro, abre el "
    "formulario de nuevo.",
    "info",
)
ERRORES = "[data-errores-del-envio]"


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def cumbres():
    """Cumbres, con 2 bultos de cemento gris en su almacén."""
    cumbres = obra_con_almacen("Cumbres")
    cumbres.entra("MAT-CEM", "2")
    return cumbres


@pytest.fixture
def cemento(g):
    return g.entra("MAT-CEM", "3")


@pytest.fixture
def almacenista(client, g):
    client.force_login(g.almacenista)
    return client


def _url(obra) -> str:
    return reverse("almacen:enviar_traspaso", args=[obra.pk])


def _abierto(client, obra) -> dict[str, list[str]]:
    """Lo que manda el formulario de enviar de una apertura de la pantalla, con su token."""
    return envio_al_abrir(client, _url(obra))


def _envia(client, obra, envio, insumo, cantidad: str, destino, **cambios):
    """Manda `envio` a la pantalla de enviar de `obra`: `cantidad` de `insumo` a `destino`, y
    sigue la redirección."""
    datos = {
        **envio,
        "destino": str(almacenes.de(destino).pk),
        f"cantidad-{insumo.pk}": cantidad,
        **cambios,
    }
    return client.post(_url(obra), datos, follow=True)


def _mensajes(respuesta) -> list[tuple[str, str]]:
    return mensajes_con_su_nivel(respuesta.content.decode())


def _enviados(obra) -> list[Traspaso]:
    return list(Traspaso.objects.filter(origen=almacenes.de(obra)).order_by("pk"))


def _liga(traspaso, obra) -> str:
    return f"{reverse('almacen:traspaso', args=[traspaso.pk])}?obra={obra.pk}"


def _en_el_traspaso(respuesta, traspaso, obra) -> bool:
    return respuesta.redirect_chain == [(_liga(traspaso, obra), 302)]


def _enviado(traspaso) -> tuple[str, str]:
    return (f"Traspaso {traspaso.pk} enviado a Cumbres.", "success")


def _errores(respuesta) -> str:
    """Los errores del formulario de la pantalla vuelta a pintar."""
    assert respuesta.status_code == 200 and not respuesta.redirect_chain
    return texto(elemento(respuesta.content.decode(), ERRORES))


def _enviada(traspaso) -> list[D]:
    return [r.enviada for r in traspaso.renglones.all()]


# Enviar dos veces el mismo traspaso deja uno solo, y el segundo envío lleva a él con el mensaje.


def test_dos_envios_del_mismo_formulario_envian_un_solo_traspaso(almacenista, g, cumbres, cemento):
    envio = _abierto(almacenista, g.obra)

    primero = _envia(almacenista, g.obra, envio, cemento, "1", cumbres.obra)
    segundo = _envia(almacenista, g.obra, envio, cemento, "1", cumbres.obra)

    (traspaso,) = _enviados(g.obra)
    assert traspaso.en_transito and _enviada(traspaso) == [D("1")]
    assert libro.existencia(cemento) == D("2")
    assert _en_el_traspaso(primero, traspaso, g.obra)
    assert _mensajes(primero) == [_enviado(traspaso)]
    assert _en_el_traspaso(segundo, traspaso, g.obra)
    assert _mensajes(segundo) == [YA_ENVIADO]


def test_el_segundo_envio_de_toda_la_existencia_ve_el_mensaje_y_no_el_rechazo(
    almacenista, g, cumbres, cemento
):
    envio = _abierto(almacenista, g.obra)

    _envia(almacenista, g.obra, envio, cemento, "3", cumbres.obra)
    segundo = _envia(almacenista, g.obra, envio, cemento, "3", cumbres.obra)

    (traspaso,) = _enviados(g.obra)
    assert _en_el_traspaso(segundo, traspaso, g.obra)
    assert _mensajes(segundo) == [YA_ENVIADO]
    assert "Cemento gris: Sale más de la existencia: hay 0 bulto." not in segundo.content.decode()
    assert libro.existencia(cemento) == 0


def test_atras_con_otra_cantidad_no_cambia_nada(almacenista, g, cumbres, cemento):
    envio = _abierto(almacenista, g.obra)

    _envia(almacenista, g.obra, envio, cemento, "1", cumbres.obra)
    segundo = _envia(almacenista, g.obra, envio, cemento, "2", cumbres.obra)

    (traspaso,) = _enviados(g.obra)
    assert _mensajes(segundo) == [YA_ENVIADO]
    assert _enviada(traspaso) == [D("1")]
    assert libro.existencia(cemento) == D("2")


def test_el_segundo_envio_con_la_cantidad_borrada_ve_el_mensaje(almacenista, g, cumbres, cemento):
    envio = _abierto(almacenista, g.obra)

    _envia(almacenista, g.obra, envio, cemento, "1", cumbres.obra)
    segundo = _envia(almacenista, g.obra, envio, cemento, "", cumbres.obra)

    (traspaso,) = _enviados(g.obra)
    assert _en_el_traspaso(segundo, traspaso, g.obra)
    assert _mensajes(segundo) == [YA_ENVIADO]
    assert "Escribe cuánto se envía de al menos un insumo." not in segundo.content.decode()
    assert libro.existencia(cemento) == D("2")


def test_si_otro_formulario_envia_en_medio_el_segundo_envio_lleva_al_primero(
    almacenista, g, cumbres, cemento
):
    envio = _abierto(almacenista, g.obra)
    _envia(almacenista, g.obra, envio, cemento, "1", cumbres.obra)
    _envia(almacenista, g.obra, _abierto(almacenista, g.obra), cemento, "1", cumbres.obra)

    segundo = _envia(almacenista, g.obra, envio, cemento, "1", cumbres.obra)

    primero, ultimo = _enviados(g.obra)
    assert _en_el_traspaso(segundo, primero, g.obra)
    assert not _en_el_traspaso(segundo, ultimo, g.obra)
    assert _mensajes(segundo) == [YA_ENVIADO]
    assert libro.existencia(cemento) == D("1")


def test_el_formulario_abierto_de_nuevo_envia_otro_traspaso(almacenista, g, cumbres, cemento):
    _envia(almacenista, g.obra, _abierto(almacenista, g.obra), cemento, "1", cumbres.obra)

    otro = _envia(almacenista, g.obra, _abierto(almacenista, g.obra), cemento, "1", cumbres.obra)

    _, segundo = _enviados(g.obra)
    assert _en_el_traspaso(otro, segundo, g.obra)
    assert _mensajes(otro) == [_enviado(segundo)]
    assert libro.existencia(cemento) == D("1")


def test_dos_pestanas_abiertas_a_la_vez_envian_las_dos(almacenista, g, cumbres, cemento):
    una, otra = _abierto(almacenista, g.obra), _abierto(almacenista, g.obra)
    assert una["token"] != otra["token"]

    _envia(almacenista, g.obra, una, cemento, "1", cumbres.obra)
    segunda = _envia(almacenista, g.obra, otra, cemento, "1", cumbres.obra)

    _, segundo = _enviados(g.obra)
    assert _mensajes(segunda) == [_enviado(segundo)]
    assert libro.existencia(cemento) == D("1")


# El permiso va antes que la pregunta por el token.


def test_quien_solo_ve_el_almacen_recibe_403_aunque_el_formulario_ya_se_haya_enviado(
    client, g, cumbres, cemento
):
    residente = crear_usuario("residente-arboleda")
    asignar(residente, "residente", g.obra)
    client.force_login(g.almacenista)
    envio = _abierto(client, g.obra)
    _envia(client, g.obra, envio, cemento, "1", cumbres.obra)

    client.force_login(residente)
    respuesta = client.post(
        _url(g.obra),
        {**envio, "destino": str(almacenes.de(cumbres.obra).pk), f"cantidad-{cemento.pk}": "1"},
    )
    despues = client.get(reverse("almacen:traspasos", args=[g.obra.pk])).content.decode()

    assert respuesta.status_code == 403
    assert "ya se había enviado" not in respuesta.content.decode()
    assert "ya se había enviado" not in despues
    # Control: el almacenista con ese token llega al traspaso con el mensaje.
    client.force_login(g.almacenista)
    otra_vez = _envia(client, g.obra, envio, cemento, "1", cumbres.obra)
    (traspaso,) = _enviados(g.obra)
    assert _en_el_traspaso(otra_vez, traspaso, g.obra)
    assert _mensajes(otra_vez) == [YA_ENVIADO]
    assert libro.existencia(cemento) == D("2")


# Un traspaso rechazado se corrige y se manda otra vez desde la misma pantalla.


def test_el_rechazo_se_corrige_y_se_envia_desde_la_misma_pantalla(almacenista, g, cumbres, cemento):
    envio = _abierto(almacenista, g.obra)

    rechazo = _envia(almacenista, g.obra, envio, cemento, "4", cumbres.obra)

    assert _errores(rechazo) == "Cemento gris: Sale más de la existencia: hay 3 bulto."
    assert not _enviados(g.obra) and not FormularioEnviado.objects.exists()
    corregido = como_datos(lo_que_manda(rechazo.content.decode(), PROTEGIDO))
    assert corregido["token"] == envio["token"]
    assert corregido[f"cantidad-{cemento.pk}"] == ["4"]  # lo capturado sigue ahí

    enviado = _envia(almacenista, g.obra, corregido, cemento, "3", cumbres.obra)

    (traspaso,) = _enviados(g.obra)
    assert _en_el_traspaso(enviado, traspaso, g.obra)
    assert _mensajes(enviado) == [_enviado(traspaso)]
    assert _enviada(traspaso) == [D("3")] and libro.existencia(cemento) == 0


# Sin token, con uno ilegible o con el de otro formulario, «caducó» y no se envía nada.


@pytest.mark.parametrize("token", [None, "no-es-un-token"], ids=["sin-token", "ilegible"])
def test_sin_token_o_con_uno_ilegible_caduco(almacenista, g, cumbres, cemento, token):
    envio = _abierto(almacenista, g.obra)
    if token is None:
        del envio["token"]
    else:
        envio["token"] = [token]

    respuesta = _envia(almacenista, g.obra, envio, cemento, "1", cumbres.obra)

    assert _errores(respuesta) == CADUCO
    assert not _enviados(g.obra)
    assert libro.existencia(cemento) == D("3")
    # Control: abierto de nuevo, se envía.
    otra_vez = _envia(
        almacenista, g.obra, _abierto(almacenista, g.obra), cemento, "1", cumbres.obra
    )
    (traspaso,) = _enviados(g.obra)
    assert _mensajes(otra_vez) == [_enviado(traspaso)]
    assert libro.existencia(cemento) == D("2")


def test_el_token_que_ya_envio_desde_cumbres_caduca_en_arboleda(client, g, cumbres, cemento):
    client.force_login(cumbres.almacenista)
    de_cumbres = _abierto(client, cumbres.obra)
    cemento_de_cumbres = cumbres.insumo("MAT-CEM")
    _envia(client, cumbres.obra, de_cumbres, cemento_de_cumbres, "1", g.obra)
    (desde_cumbres,) = _enviados(cumbres.obra)

    client.force_login(g.almacenista)
    envio = {**_abierto(client, g.obra), "token": de_cumbres["token"]}
    respuesta = _envia(client, g.obra, envio, cemento, "1", cumbres.obra)

    assert _errores(respuesta) == CADUCO
    assert _liga(desde_cumbres, cumbres.obra) not in respuesta.content.decode()
    assert not _enviados(g.obra)
    assert libro.existencia(cemento) == D("3")
    # Control: en Cumbres, ese token lleva a su traspaso con el mensaje.
    client.force_login(cumbres.almacenista)
    en_cumbres = _envia(client, cumbres.obra, de_cumbres, cemento_de_cumbres, "1", g.obra)
    assert _en_el_traspaso(en_cumbres, desde_cumbres, cumbres.obra)
    assert _mensajes(en_cumbres) == [YA_ENVIADO]
    assert _enviados(cumbres.obra) == [desde_cumbres]


def test_el_token_apartado_por_la_salida_a_una_partida_caduca(almacenista, g, cumbres, cemento):
    """El formulario de la salida a una partida de Arboleda: su token se aparta directo con la
    interface del registro."""
    token = uuid.uuid4()
    with transaction.atomic():
        doble_envio.apartar(token, Formulario("salida a una partida", g.obra.pk), g.almacenista)
    envio = {**_abierto(almacenista, g.obra), "token": str(token)}

    respuesta = _envia(almacenista, g.obra, envio, cemento, "1", cumbres.obra)

    assert _errores(respuesta) == CADUCO
    assert not _enviados(g.obra)
    assert libro.existencia(cemento) == D("3")


def test_el_token_de_otro_formulario_caduca_aunque_ademas_falte_la_cantidad(
    almacenista, g, cumbres, cemento
):
    """Un formulario con el token de otro no valida: «caducó» va entre sus errores aunque no llegue
    a la operación."""
    token = uuid.uuid4()
    with transaction.atomic():
        doble_envio.apartar(token, Formulario("salida a una partida", g.obra.pk), g.almacenista)
    envio = {**_abierto(almacenista, g.obra), "token": str(token)}

    respuesta = _envia(almacenista, g.obra, envio, cemento, "", cumbres.obra)

    assert CADUCO in _errores(respuesta)
    assert not _enviados(g.obra)


# Recibir un traspaso sigue igual.


def test_recibir_dos_veces_el_mismo_traspaso_dice_que_ya_se_recibio(
    almacenista, client, g, cumbres, cemento
):
    _envia(almacenista, g.obra, _abierto(almacenista, g.obra), cemento, "1", cumbres.obra)
    (traspaso,) = _enviados(g.obra)
    (renglon,) = traspaso.renglones.all()
    client.force_login(cumbres.almacenista)
    url = reverse("almacen:recibir_traspaso", args=[traspaso.pk])

    primero = client.post(url, {f"recibida-{renglon.pk}": "1"}, follow=True)
    segundo = client.post(url, {f"recibida-{renglon.pk}": "1"}, follow=True)

    assert _mensajes(primero) == [(f"Traspaso {traspaso.pk} recibido en Cumbres.", "success")]
    assert _en_el_traspaso(segundo, traspaso, cumbres.obra)
    assert _mensajes(segundo) == [(f"El Traspaso {traspaso.pk} ya se recibió.", "info")]
    assert "Ese formulario ya se había enviado:" not in segundo.content.decode()
    assert libro.existencia(cumbres.insumo("MAT-CEM")) == D("3")


def test_la_pantalla_de_recibir_no_trae_la_marca_ni_el_campo_y_la_de_enviar_si(
    almacenista, client, g, cumbres, cemento
):
    enviar = almacenista.get(_url(g.obra)).content.decode()
    _envia(almacenista, g.obra, _abierto(almacenista, g.obra), cemento, "1", cumbres.obra)
    (traspaso,) = _enviados(g.obra)
    client.force_login(cumbres.almacenista)

    recibir = client.get(reverse("almacen:recibir_traspaso", args=[traspaso.pk]))

    pagina = recibir.content.decode()
    assert recibir.status_code == 200
    assert "Registrar lo que llegó" in texto(elemento(pagina, "[data-recibir-traspaso]"))
    assert MARCA not in pagina and CAMPO not in pagina and not SCRIPT.search(pagina)
    # Control: la de enviar sí.
    assert MARCA in enviar and CAMPO in enviar and SCRIPT.search(enviar)


# El formulario de enviar lleva la marca con el campo y el script.


def test_la_pantalla_de_enviar_trae_la_marca_el_campo_y_el_script(almacenista, g, cemento):
    pagina = almacenista.get(_url(g.obra)).content.decode()

    assert revisar(pagina) == []
    formulario = elemento(pagina, PROTEGIDO)
    assert f'name="cantidad-{cemento.pk}"' in formulario and CAMPO in formulario
    # La guarda la recoge: la pantalla está declarada con su plantilla.
    assert ("enviar un traspaso", ("almacen/enviar_traspaso.html",)) in [
        (pantalla.nombre, pantalla.plantillas) for pantalla in declaradas()
    ]


# La operación se sigue llamando sin token; con token, aparta y anota su traspaso.


def test_la_operacion_sin_token_envia_cada_vez_y_no_anota_en_el_registro(g, cumbres, cemento):
    por_enviar = [traspasos.PorEnviar(cemento, D("1"))]

    traspasos.enviar(g.almacenista, g.obra, cumbres.obra, por_enviar)
    traspasos.enviar(g.almacenista, g.obra, cumbres.obra, por_enviar)

    assert len(_enviados(g.obra)) == 2
    assert libro.existencia(cemento) == D("1")
    assert not FormularioEnviado.objects.exists()


def test_la_operacion_con_el_mismo_token_envia_una_vez_y_anota_el_traspaso(g, cumbres, cemento):
    token = uuid.uuid4()
    por_enviar = [traspasos.PorEnviar(cemento, D("1"))]
    traspaso = traspasos.enviar(g.almacenista, g.obra, cumbres.obra, por_enviar, token=token)

    with pytest.raises(doble_envio.YaSeEnvio) as ya:
        traspasos.enviar(g.almacenista, g.obra, cumbres.obra, por_enviar, token=token)

    assert ya.value.formulario == traspasos.formulario_del_envio(g.obra)
    assert ya.value.registrado == traspaso.pk
    assert _enviados(g.obra) == [traspaso]
    assert libro.existencia(cemento) == D("2")

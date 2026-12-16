"""Devolver al proveedor no registra dos veces el mismo formulario (spec #765, historias 20 a 22;
ticket #772; spec #61, ticket #66): su token está en el registro común de formularios ya enviados
(`cuentas.doble_envio`, ADR 0032). El formulario es Devolver de esa recepción. El segundo envío
no registra nada y lleva a la recepción con un mensaje informativo, aunque traiga otros datos y
aunque lo escrito ya no cupiera.

Caso base de la recepción: el pedido a Cemex lleva cemento 4 bultos en Muros E1 y 6 en Muros E2
(R-1) y 5 en Muros E3 (R-2), y arena 0.8 m3 en Muros E1 (R-2): $3,745.64 con IVA. El almacenista
lo recibe todo al almacén. Lo devuelto del cemento se descuenta primero de R-2 Muros E3 y luego de
R-1 Muros E2. El almacén no tiene más cemento.
"""

import uuid
from decimal import Decimal as D

import pytest
from django.urls import reverse

import archivos
from almacen import libro
from compras import (
    devoluciones,
    empresas,
    pedidos,
    proveedores,
    recepciones,
    recibido_por_insumo,
    requisiciones,
)
from compras.models import Pedido
from compras.tests import test_devolver_solo_lo_que_queda as solo_lo_que_queda
from compras.tests.test_recepcion_y_devolucion_por_insumo import _por_pedir_del_cemento
from compras.tests.utiles import (
    cantidad_en_el_pedido_nuevo,
    cemento_en_tres_lotes,
    envio_de_devolver,
)
from cuentas import doble_envio
from cuentas.acciones import Accion
from cuentas.models import FormularioEnviado
from obras.tests.utiles import con_rol, crear_administrador, crear_usuario
from tests.consultas import alrededor_del_candado, altas_de, anotar_consultas
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

# Las fixtures de `test_devolver_solo_lo_que_queda`: Arboleda, su almacenista y la recepción del
# caso base, toda al almacén.
g, almacenista, recepcion = (
    solo_lo_que_queda.g,
    solo_lo_que_queda.almacenista,
    solo_lo_que_queda.recepcion,
)

YA_ENVIADO = (
    "Ese formulario ya se había enviado: no se registró otra devolución. Para registrar otra, "
    "abre el formulario de nuevo."
)
CADUCO = "El formulario caducó: vuelve a abrirlo."


def _abierto(client, recepcion, cantidades: dict[str, str], *, motivo="Llegó dañado"):
    """Devolver recién abierto y lo que su formulario manda con `cantidades` ({descripción del
    insumo: cantidad}): la ruta y el envío, con su token."""
    envio = envio_de_devolver(client, recepcion, cantidades, motivo=motivo)
    return reverse("compras:devolver", args=[recepcion.pk]), envio


def _devuelto_del_cemento(client, recepcion) -> str:
    """Lo que el detalle de la recepción dice que se devolvió del cemento."""
    pantalla = solo_lo_que_queda._detalle(client, recepcion)
    return texto(elemento(pantalla, "[data-devuelto]"))


def _errores(respuesta) -> str:
    """Los errores del formulario de la pantalla que volvió."""
    assert respuesta.status_code == 200
    return texto(elemento(respuesta.content.decode(), "[data-errores-de-la-devolucion]"))


def _a_la_recepcion(recepcion) -> list[tuple[str, int]]:
    return [(reverse("compras:recepcion", args=[recepcion.pk]), 302)]


# Enviada dos veces, una sola devolución.


def test_devuelve_5_dos_veces_y_registra_una_sola_devolucion(client, g, almacenista, recepcion):
    assert libro.existencia(g.insumo("MAT-CEM")) == D("15")
    client.force_login(almacenista)
    url, envio = _abierto(client, recepcion, {"Cemento gris": "5"})

    primero = client.post(url, envio)
    client.post(url, envio)

    assert primero.status_code == 302
    assert recepcion.devoluciones.count() == 1
    assert _devuelto_del_cemento(client, recepcion) == "Devuelto: 5 bulto"
    assert libro.existencia(g.insumo("MAT-CEM")) == D("10")
    assert _por_pedir_del_cemento(g) == {"E1": 0, "E2": 0, "E3": 5}
    pedido = recepcion.pedido
    pedido.refresh_from_db()
    assert pedido.total == D("2614.64")


def test_el_primero_dice_su_exito_y_el_segundo_lleva_a_la_recepcion_con_el_mensaje(
    client, almacenista, recepcion
):
    client.force_login(almacenista)
    url, envio = _abierto(client, recepcion, {"Cemento gris": "5"})
    primero = client.post(url, envio, follow=True)

    segundo = client.post(url, envio, follow=True)

    assert primero.redirect_chain == segundo.redirect_chain == _a_la_recepcion(recepcion)
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]
    # Control: el primero sí se registró, con su propio mensaje, de éxito.
    assert mensajes_con_su_nivel(primero.content.decode()) == [
        (
            "Devolución registrada: volvieron a quedar por pedir 5 bulto de «Cemento gris».",
            "success",
        )
    ]


def test_devuelve_los_15_y_repite_y_el_segundo_ve_el_mensaje_y_no_que_quedan_0(
    client, g, almacenista, recepcion
):
    client.force_login(almacenista)
    url, envio = _abierto(client, recepcion, {"Cemento gris": "15"})
    client.post(url, envio, follow=True)  # lee su mensaje: el del segundo sale solo

    segundo = client.post(url, envio, follow=True)

    assert recepcion.devoluciones.count() == 1
    pantalla = segundo.content.decode()
    assert mensajes_con_su_nivel(pantalla) == [(YA_ENVIADO, "info")]
    no_queda = "De «Cemento gris» en esta recepción solo quedan 0 bulto por devolver."
    assert no_queda not in pantalla
    assert _por_pedir_del_cemento(g) == {"E1": 4, "E2": 6, "E3": 5}
    # Control: lo mismo, con el token de un formulario abierto de nuevo (que ya no ofrece el
    # cemento), sí lo dice.
    _, de_nuevo = _abierto(client, recepcion, {})
    assert _errores(client.post(url, envio | {"token": de_nuevo["token"]})) == no_queda


def test_atras_con_otra_cantidad_8_en_vez_de_5_no_cambia_nada(client, g, almacenista, recepcion):
    client.force_login(almacenista)
    url, envio = _abierto(client, recepcion, {"Cemento gris": "5"})
    client.post(url, envio, follow=True)
    con_8 = _abierto(client, recepcion, {"Cemento gris": "8"})[1] | {"token": envio["token"]}

    segundo = client.post(url, con_8, follow=True)

    assert segundo.redirect_chain == _a_la_recepcion(recepcion)
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]
    assert recepcion.devoluciones.count() == 1
    assert _devuelto_del_cemento(client, recepcion) == "Devuelto: 5 bulto"
    assert libro.existencia(g.insumo("MAT-CEM")) == D("10")


def test_el_segundo_envio_sin_motivo_ve_el_mensaje_y_no_que_anote_el_motivo(
    client, almacenista, recepcion
):
    client.force_login(almacenista)
    url, envio = _abierto(client, recepcion, {"Cemento gris": "5"})
    client.post(url, envio, follow=True)

    segundo = client.post(url, envio | {"motivo": ""}, follow=True)

    assert segundo.redirect_chain == _a_la_recepcion(recepcion)
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]
    assert "Anota el motivo de la devolución." not in segundo.content.decode()
    assert recepcion.devoluciones.count() == 1


def test_dos_formularios_abiertos_por_separado_de_5_registran_dos_devoluciones(
    client, g, almacenista, recepcion
):
    client.force_login(almacenista)
    url, primero = _abierto(client, recepcion, {"Cemento gris": "5"})
    _, segundo = _abierto(client, recepcion, {"Cemento gris": "5"})

    assert client.post(url, primero).status_code == 302
    assert client.post(url, segundo).status_code == 302

    assert primero["token"] != segundo["token"]
    assert recepcion.devoluciones.count() == 2
    assert _devuelto_del_cemento(client, recepcion) == "Devuelto: 10 bulto"
    assert _por_pedir_del_cemento(g) == {"E1": 0, "E2": 5, "E3": 5}


def test_devolver_con_el_token_de_su_formulario_ya_enviado_no_registra_otra(
    g, almacenista, recepcion
):
    """En la operación: el segundo envío del mismo formulario sale con `YaSeEnvio`, sin
    registrar nada, aunque ya no cupiera; el registro dice que ese formulario ya se envió."""
    e3 = recepcion.renglones.get(renglon__renglon_de_requisicion__partida=g.muros(3))
    token = uuid.uuid4()
    devoluciones.devolver(almacenista, recepcion, {e3: D("5")}, motivo="Rotos", token=token)

    with pytest.raises(doble_envio.YaSeEnvio) as ya:
        devoluciones.devolver(almacenista, recepcion, {e3: D("5")}, motivo="Rotos", token=token)

    assert ya.value.formulario == devoluciones.formulario(recepcion)
    assert isinstance(
        doble_envio.preguntar(str(token), devoluciones.formulario(recepcion)),
        doble_envio.YaSeEnvio,
    )
    assert recepcion.devoluciones.count() == 1
    assert _por_pedir_del_cemento(g) == {"E1": 0, "E2": 0, "E3": 5}
    # Control: otro token sí registra otra.
    e2 = recepcion.renglones.get(renglon__renglon_de_requisicion__partida=g.muros(2))
    devoluciones.devolver(almacenista, recepcion, {e2: D("1")}, motivo="Rotos", token=uuid.uuid4())
    assert recepcion.devoluciones.count() == 2


# El permiso va antes, un envío rechazado no anota y un token ilegible o ajeno caduca.


def test_quien_solo_ve_el_almacen_y_los_pedidos_con_el_token_ya_devuelto_recibe_403(
    client, g, almacenista, recepcion
):
    client.force_login(almacenista)
    url, envio = _abierto(client, recepcion, {"Cemento gris": "5"})
    client.post(url, envio, follow=True)
    solo_ve = crear_usuario("solo-ve")
    con_rol(
        crear_administrador("admin-del-rol"),
        solo_ve,
        g.obra,
        Accion.VER_ALMACEN,
        Accion.VER_PEDIDOS,
    )
    client.force_login(solo_ve)

    assert client.post(url, envio).status_code == 403

    # Abre la recepción, y no lleva el mensaje pendiente.
    detalle = solo_lo_que_queda._detalle(client, recepcion)
    assert "Devuelto: 5 bulto" in texto(elemento(detalle, "[data-devuelto]"))
    assert "Ese formulario ya se había enviado" not in detalle
    assert recepcion.devoluciones.count() == 1
    # Control: el almacenista, con ese mismo token, llega a la recepción con el mensaje.
    client.force_login(almacenista)
    del_almacenista = client.post(url, envio, follow=True)
    assert del_almacenista.redirect_chain == _a_la_recepcion(recepcion)
    assert mensajes_con_su_nivel(del_almacenista.content.decode()) == [(YA_ENVIADO, "info")]


def test_sin_motivo_se_rechaza_y_con_el_motivo_el_mismo_formulario_la_registra(
    client, almacenista, recepcion
):
    client.force_login(almacenista)
    url, envio = _abierto(client, recepcion, {"Cemento gris": "5"}, motivo="")

    sin_motivo = client.post(url, envio)

    assert sin_motivo.status_code == 200
    motivo = texto(elemento(sin_motivo.content.decode(), "[data-motivo-de-la-devolucion]"))
    assert "Anota el motivo de la devolución." in motivo
    assert not recepcion.devoluciones.exists()

    con_motivo = client.post(url, envio | {"motivo": "Llegó dañado"}, follow=True)

    assert con_motivo.redirect_chain == _a_la_recepcion(recepcion)
    assert mensajes_con_su_nivel(con_motivo.content.decode()) == [
        (
            "Devolución registrada: volvieron a quedar por pedir 5 bulto de «Cemento gris».",
            "success",
        )
    ]
    assert _devuelto_del_cemento(client, recepcion) == "Devuelto: 5 bulto"


def test_devolver_16_se_rechaza_y_corregido_a_5_el_mismo_formulario_la_registra(
    client, g, almacenista, recepcion
):
    client.force_login(almacenista)
    url, envio = _abierto(client, recepcion, {"Cemento gris": "16"})

    assert _errores(client.post(url, envio)) == (
        "De «Cemento gris» en esta recepción solo quedan 15 bulto por devolver."
    )
    assert not recepcion.devoluciones.exists()

    campo = next(c for c, v in envio.items() if v == "16")
    corregida = client.post(url, envio | {campo: "5"}, follow=True)

    assert corregida.redirect_chain == _a_la_recepcion(recepcion)
    assert mensajes_con_su_nivel(corregida.content.decode()) == [
        (
            "Devolución registrada: volvieron a quedar por pedir 5 bulto de «Cemento gris».",
            "success",
        )
    ]
    assert _devuelto_del_cemento(client, recepcion) == "Devuelto: 5 bulto"
    assert libro.existencia(g.insumo("MAT-CEM")) == D("10")


@pytest.mark.parametrize("token", [None, "no-es-un-token"], ids=["sin-token", "ilegible"])
def test_sin_token_o_con_uno_ilegible_caduca_y_abierta_de_nuevo_registra(
    client, g, almacenista, recepcion, token
):
    client.force_login(almacenista)
    url, envio = _abierto(client, recepcion, {"Cemento gris": "5"})
    if token is None:
        del envio["token"]  # una pantalla abierta antes del despliegue
    else:
        envio["token"] = token

    assert _errores(client.post(url, envio)) == CADUCO

    assert not recepcion.devoluciones.exists()
    # Control: abierta otra vez, registra.
    url, envio = _abierto(client, recepcion, {"Cemento gris": "5"})
    assert client.post(url, envio).status_code == 302
    assert recepcion.devoluciones.count() == 1
    assert _por_pedir_del_cemento(g) == {"E1": 0, "E2": 0, "E3": 5}


@pytest.fixture
def en_dos_recepciones(g, almacenista, archivos_en_memoria):
    """El pedido del caso base recibido en dos, todo al almacén: la recepción del cemento y la de
    la arena."""
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )
    cemento_en_tres_lotes(g, cemex)
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    recibidas = []
    for clave in ("MAT-CEM", "MAT-ARE"):
        foto = solo_lo_que_queda.FOTO + clave.encode()
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(foto))
        archivos_en_memoria.subir(subida.url, foto, subida.cabeceras)
        llegan = {r: r.cantidad for r in pedido.renglones.all() if r.insumo.clave == clave}
        recibidas.append(
            recepciones.recibir(almacenista, pedido, llegan, ficha_de_la_foto=subida.ficha)
        )
    return recibidas


def test_el_token_que_ya_devolvio_en_la_recepcion_del_cemento_caduca_en_la_de_la_arena(
    client, almacenista, en_dos_recepciones
):
    """Solo se alcanza mandando a mano el token a otra dirección: el formulario de una recepción
    no es el de otra."""
    del_cemento, de_la_arena = en_dos_recepciones
    client.force_login(almacenista)
    url, envio = _abierto(client, del_cemento, {"Cemento gris": "5"})
    assert client.post(url, envio).status_code == 302
    url_de_la_arena, a_la_arena = _abierto(client, de_la_arena, {"Arena": "0.1"})

    assert _errores(client.post(url_de_la_arena, {**a_la_arena, "token": envio["token"]})) == (
        CADUCO
    )

    assert not de_la_arena.devoluciones.exists()
    assert del_cemento.devoluciones.count() == 1
    # Control: con el token de su formulario, la de la arena sí registra.
    assert client.post(url_de_la_arena, a_la_arena).status_code == 302
    assert de_la_arena.devoluciones.count() == 1


def test_el_token_de_otra_recepcion_caduca_tambien_si_ademas_falta_el_motivo(
    client, almacenista, en_dos_recepciones
):
    del_cemento, de_la_arena = en_dos_recepciones
    client.force_login(almacenista)
    url, envio = _abierto(client, del_cemento, {"Cemento gris": "5"})
    assert client.post(url, envio).status_code == 302
    url_de_la_arena, sin_motivo = _abierto(client, de_la_arena, {"Arena": "0.1"}, motivo="")

    assert _errores(client.post(url_de_la_arena, {**sin_motivo, "token": envio["token"]})) == (
        CADUCO
    )

    assert not de_la_arena.devoluciones.exists()
    # Control: con el token de su formulario y sin motivo, el rechazo es el del motivo, sin
    # «caducó».
    con_el_suyo = client.post(url_de_la_arena, sin_motivo)
    assert _errores(con_el_suyo) == ""
    motivo = elemento(con_el_suyo.content.decode(), "[data-motivo-de-la-devolucion]")
    assert "Anota el motivo de la devolución." in texto(motivo)


def test_el_token_de_un_pedido_nuevo_ya_creado_en_la_devolucion_caduca(
    client, g, almacenista, recepcion
):
    """Compras pide 3 bultos de cemento más para Muros E1 y crea su pedido a Cemex desde el pedido
    nuevo; con ese token, el almacenista manda la devolución de 5 bultos."""
    cemex = recepcion.pedido.proveedor
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("3"), motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)
    client.force_login(g.compras)
    url_del_pedido = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    del_pedido = envio_al_abrir(client, url_del_pedido)
    del_pedido[cantidad_en_el_pedido_nuevo(renglon)] = ["3"]
    assert client.post(url_del_pedido, del_pedido).status_code == 302
    assert Pedido.objects.count() == 2
    client.force_login(almacenista)
    url, envio = _abierto(client, recepcion, {"Cemento gris": "5"})

    assert _errores(client.post(url, envio | {"token": del_pedido["token"][0]})) == CADUCO

    assert not recepcion.devoluciones.exists()
    # Control: con el token de su formulario, registra.
    assert client.post(url, envio).status_code == 302
    assert recepcion.devoluciones.count() == 1


# Las operaciones siguen sirviendo sin token.


def _cinco_del_cemento(recepcion):
    """5 bultos de cemento de la recepción, repartidos como en Devolver."""
    (cemento,) = [
        i for i in recibido_por_insumo.de_la_recepcion(recepcion) if i.descripcion == "Cemento gris"
    ]
    return devoluciones.repartir(cemento.en_el_almacen, D("5"))


def test_devolver_dos_veces_5_sin_token_registra_dos_devoluciones(g, almacenista, recepcion):
    for _ in range(2):
        devoluciones.devolver(almacenista, recepcion, _cinco_del_cemento(recepcion), motivo="Rotos")

    assert recepcion.devoluciones.count() == 2
    assert libro.existencia(g.insumo("MAT-CEM")) == D("5")
    assert _por_pedir_del_cemento(g) == {"E1": 0, "E2": 5, "E3": 5}
    assert not FormularioEnviado.objects.exists()


def test_devolver_aparta_el_token_despues_del_candado_del_pedido(g, almacenista, recepcion):
    """Quien aparta el token ya tiene tomado su documento (ADR 0010): al revés, dos formularios
    del mismo pedido, con el mismo token mandado a mano, podrían esperarse uno al otro."""
    e3 = recepcion.renglones.get(renglon__renglon_de_requisicion__partida=g.muros(3))
    with anotar_consultas() as consultas:
        devoluciones.devolver(
            almacenista, recepcion, {e3: D("5")}, motivo="Rotos", token=uuid.uuid4()
        )

    antes, despues = alrededor_del_candado(consultas, de=Pedido)
    assert altas_de(antes, FormularioEnviado) == 0
    assert altas_de(despues, FormularioEnviado) == 1

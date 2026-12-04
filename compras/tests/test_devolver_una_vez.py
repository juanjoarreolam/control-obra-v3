"""Devolver al proveedor no registra dos veces el mismo formulario (spec #765, historias 20 a 22;
ticket #772): cada formulario lleva un token de un solo uso y cada devolución guarda el suyo. El
segundo envío lleva a la recepción con un aviso, también si lo escrito ya no cabría.

Caso base de la recepción: el pedido a Cemex lleva cemento 4 bultos en Muros E1 y 6 en Muros E2
(R-1) y 5 en Muros E3 (R-2), y arena 0.8 m3 en Muros E1 (R-2): $3,745.64 con IVA. El almacenista
lo recibe todo al almacén. Lo devuelto del cemento se descuenta primero de R-2 Muros E3 y luego de
R-1 Muros E2.
"""

import uuid
from decimal import Decimal as D

import pytest
from django.urls import reverse

import archivos
from almacen import libro
from compras import devoluciones, empresas, pedidos, proveedores, recepciones
from compras.tests import test_devolver_solo_lo_que_queda as solo_lo_que_queda
from compras.tests.test_recepcion_y_devolucion_por_insumo import _por_pedir_del_cemento
from compras.tests.utiles import cemento_en_tres_lotes, envio_de_devolver
from obras.tests.utiles import crear_administrador
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

# Las fixtures de `test_devolver_solo_lo_que_queda`: Arboleda, su almacenista y la recepción del
# caso base, toda al almacén.
g, almacenista, recepcion = (
    solo_lo_que_queda.g,
    solo_lo_que_queda.almacenista,
    solo_lo_que_queda.recepcion,
)

YA_ENVIADO = "Ese formulario ya se había enviado: no se registró otra devolución."


def _abierto(client, recepcion, cantidades: dict[str, str]) -> tuple[str, dict[str, str]]:
    """Devolver recién abierto y lo que su formulario manda con `cantidades` ({descripción del
    insumo: cantidad}): la ruta y el envío, con su token."""
    envio = envio_de_devolver(client, recepcion, cantidades, motivo="Llegó dañado")
    return reverse("compras:devolver", args=[recepcion.pk]), envio


def _devuelto_del_cemento(client, recepcion) -> str:
    """Lo que el detalle de la recepción dice que se devolvió del cemento."""
    pantalla = solo_lo_que_queda._detalle(client, recepcion)
    return texto(elemento(pantalla, "[data-devuelto]"))


def test_el_mismo_formulario_enviado_dos_veces_registra_una_sola_devolucion(
    client, g, almacenista, recepcion
):
    client.force_login(almacenista)
    url, envio = _abierto(client, recepcion, {"Cemento gris": "5"})

    primero = client.post(url, envio)
    client.post(url, envio)

    assert primero.status_code == 302
    assert recepcion.devoluciones.count() == 1
    assert _devuelto_del_cemento(client, recepcion) == "Devuelto: 5 bulto"
    assert _por_pedir_del_cemento(g) == {"E1": 0, "E2": 0, "E3": 5}
    assert libro.existencia(g.insumo("MAT-CEM")) == D("10")
    pedido = recepcion.pedido
    pedido.refresh_from_db()
    assert pedido.total == D("2614.64")


def test_el_segundo_envio_lleva_a_la_recepcion_con_el_aviso(client, almacenista, recepcion):
    client.force_login(almacenista)
    url, envio = _abierto(client, recepcion, {"Cemento gris": "5"})
    primero = client.post(url, envio, follow=True)

    segundo = client.post(url, envio, follow=True)

    detalle = reverse("compras:recepcion", args=[recepcion.pk])
    assert segundo.redirect_chain == [(detalle, 302)]
    assert texto(elemento(segundo.content.decode(), "[data-mensajes]")) == YA_ENVIADO
    # Control: el primero sí se registró, con su propio aviso.
    assert texto(elemento(primero.content.decode(), "[data-mensajes]")) == (
        "Devolución registrada: lo devuelto volvió a quedar por pedir."
    )


def test_cuando_ya_no_cabria_el_segundo_envio_tambien_lleva_al_aviso(
    client, g, almacenista, recepcion
):
    client.force_login(almacenista)
    url, envio = _abierto(client, recepcion, {"Cemento gris": "15"})
    client.post(url, envio, follow=True)  # lee su aviso: el del segundo sale solo

    segundo = client.post(url, envio, follow=True)

    assert recepcion.devoluciones.count() == 1
    pantalla = segundo.content.decode()
    assert texto(elemento(pantalla, "[data-mensajes]")) == YA_ENVIADO
    assert "solo quedan 0 bulto por devolver" not in pantalla
    assert _por_pedir_del_cemento(g) == {"E1": 4, "E2": 6, "E3": 5}


def test_dos_formularios_abiertos_por_separado_registran_dos_devoluciones(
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


def test_devolver_con_un_token_que_ya_registro_devuelve_esa_devolucion(g, almacenista, recepcion):
    e3 = recepcion.renglones.get(renglon__renglon_de_requisicion__partida=g.muros(3))
    token = uuid.uuid4()

    primera = devoluciones.devolver(
        almacenista, recepcion, {e3: D("5")}, motivo="Rotos", token=token
    )
    segunda = devoluciones.devolver(
        almacenista, recepcion, {e3: D("5")}, motivo="Rotos", token=token
    )

    assert segunda == primera
    assert devoluciones.ya_registrada(recepcion, str(token)) == primera
    assert recepcion.devoluciones.count() == 1
    assert _por_pedir_del_cemento(g) == {"E1": 0, "E2": 0, "E3": 5}
    # Control: otro token sí registra otra.
    e2 = recepcion.renglones.get(renglon__renglon_de_requisicion__partida=g.muros(2))
    otra = devoluciones.devolver(
        almacenista, recepcion, {e2: D("1")}, motivo="Rotos", token=uuid.uuid4()
    )
    assert otra != primera
    assert recepcion.devoluciones.count() == 2


# El token es de la recepción de su formulario.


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


def test_el_token_de_una_recepcion_enviado_a_otra_caduca_sin_registrar_nada(
    client, almacenista, en_dos_recepciones
):
    """Solo se alcanza mandando a mano el token a otra dirección: el token es único en la base, y
    el de una devolución de otra recepción no es de este formulario."""
    del_cemento, de_la_arena = en_dos_recepciones
    client.force_login(almacenista)
    url, envio = _abierto(client, del_cemento, {"Cemento gris": "5"})
    assert client.post(url, envio).status_code == 302
    url_de_la_arena, a_la_arena = _abierto(client, de_la_arena, {"Arena": "0.1"})

    respuesta = client.post(url_de_la_arena, {**a_la_arena, "token": envio["token"]})

    assert respuesta.status_code == 200
    errores = elemento(respuesta.content.decode(), "[data-errores-de-la-devolucion]")
    assert texto(errores) == "El formulario caducó: vuelve a abrirlo."
    assert not de_la_arena.devoluciones.exists()
    assert del_cemento.devoluciones.count() == 1
    # Control: con el token de su formulario, la de la arena sí registra.
    assert client.post(url_de_la_arena, a_la_arena).status_code == 302
    assert de_la_arena.devoluciones.count() == 1


# Un formulario sin token caduca, y las devoluciones de antes no estorban.


def test_un_envio_sin_token_caduca_y_abierto_otra_vez_registra(client, g, almacenista, recepcion):
    client.force_login(almacenista)
    url, envio = _abierto(client, recepcion, {"Cemento gris": "5"})
    del envio["token"]  # una pantalla abierta antes del despliegue

    respuesta = client.post(url, envio)

    assert respuesta.status_code == 200
    errores = elemento(respuesta.content.decode(), "[data-errores-de-la-devolucion]")
    assert texto(errores) == "El formulario caducó: vuelve a abrirlo."
    assert not recepcion.devoluciones.exists()
    # Control: abierto otra vez, registra.
    url, envio = _abierto(client, recepcion, {"Cemento gris": "5"})
    assert client.post(url, envio).status_code == 302
    assert recepcion.devoluciones.count() == 1
    assert _por_pedir_del_cemento(g) == {"E1": 0, "E2": 0, "E3": 5}


def test_un_token_que_no_se_entiende_tambien_caduca(client, almacenista, recepcion):
    client.force_login(almacenista)
    url, envio = _abierto(client, recepcion, {"Cemento gris": "5"})

    respuesta = client.post(url, {**envio, "token": "no-es-un-token"})

    assert respuesta.status_code == 200
    errores = elemento(respuesta.content.decode(), "[data-errores-de-la-devolucion]")
    assert texto(errores) == "El formulario caducó: vuelve a abrirlo."
    assert not recepcion.devoluciones.exists()


def test_las_devoluciones_sin_token_de_antes_se_listan_y_una_nueva_se_registra(
    client, g, almacenista, recepcion
):
    e3 = recepcion.renglones.get(renglon__renglon_de_requisicion__partida=g.muros(3))
    for cantidad in ("2", "1"):  # registradas antes del cambio: sin token
        devoluciones.devolver(almacenista, recepcion, {e3: D(cantidad)}, motivo="Rotos")
    assert list(recepcion.devoluciones.values_list("token", flat=True)) == [None, None]
    client.force_login(almacenista)
    listadas = solo_lo_que_queda._devoluciones_listadas(client, recepcion)
    assert listadas.startswith("Devoluciones al proveedor 2")

    url, envio = _abierto(client, recepcion, {"Cemento gris": "4"})
    assert client.post(url, envio).status_code == 302

    assert recepcion.devoluciones.count() == 3
    assert recepcion.devoluciones.get(token__isnull=False).token == uuid.UUID(envio["token"])
    assert _por_pedir_del_cemento(g) == {"E1": 0, "E2": 2, "E3": 5}

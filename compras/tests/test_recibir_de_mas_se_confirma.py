"""Recibir más de lo que falta se confirma en la misma pantalla: antes de registrar nada, dice lo
que se escribió en la unidad del pedido y en la de Opus, y lo que faltaba. Una cifra mal tecleada
(metros donde van rollos, un cero de más) se ve antes de entrar al almacén. El aviso a compras
lleva las cifras del insumo completo.

El pedido base a Cemex pide 500 kilos de cemento (1 kilo = 0.02 bulto)."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

import archivos
from almacen import libro
from compras import empresas, pedidos, proveedores, recepciones
from compras.tests.utiles import (
    arboleda,
    campos_por_insumo,
    cemento_en_tres_lotes,
    pedido_de_cemento_en_kilos,
)
from obras import avisos
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.elementos import elemento, elementos, texto
from tests.envio import como_datos, lo_que_manda
from tests.navegador import CELULAR, abrir

FORMULARIO = "[data-subida]"
FOTO = b"\xff\xd8\xff remision 12"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def pedido(g, cemex, robledo):
    return pedido_de_cemento_en_kilos(g, cemex, robledo, m3_de_arena="0.8")


def _ficha(pedido, archivos_en_memoria) -> str:
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    return subida.ficha


def _url(pedido) -> str:
    return reverse("compras:recibir", args=[pedido.pk])


def _escribir(client, pedido, ficha, **llegan) -> dict:
    """Recibir recién abierto, con la foto subida y lo que llegó de cada insumo."""
    html = client.get(_url(pedido)).text
    campos = campos_por_insumo(html)
    datos = como_datos(lo_que_manda(html, FORMULARIO)) | {"foto": ficha, "remision": "4471"}
    return datos | {campos[descripcion]: llego for descripcion, llego in llegan.items()}


def _renglon(html: str, descripcion: str) -> str:
    (renglon,) = [
        r
        for r in elementos(html, "[data-insumo-del-pedido]")
        if texto(elemento(r, "[data-insumo]")) == descripcion
    ]
    return renglon


@pytest.mark.django_db
def test_mas_de_lo_que_falta_se_confirma_antes_de_registrar(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    ficha = _ficha(pedido, archivos_en_memoria)
    datos = _escribir(client, pedido, ficha, **{"Cemento gris": "3000", "Arena": "0.8"})

    respuesta = client.post(_url(pedido), datos)

    # Nada se registró: la misma pantalla dice qué se escribió, en las dos unidades.
    assert respuesta.status_code == 200
    assert not pedido.recepciones.exists()
    html = respuesta.text
    del_cemento = _renglon(html, "Cemento gris")
    assert "Escribiste 3,000 kilo = 60 bulto; faltaban 500." in texto(del_cemento)
    assert "Así llegó: 3,000 kilo" in texto(elemento(del_cemento, "[data-confirma-de-mas]"))
    assert " autofocus" in elemento(del_cemento, "[data-confirma-de-mas]")
    # Control: la arena llega justa y no pide nada.
    assert elementos(_renglon(html, "Arena"), "[data-confirma-de-mas]") == []
    # Lo escrito y la foto siguen ahí: basta marcar la casilla y volver a enviar.
    de_nuevo = como_datos(lo_que_manda(html, FORMULARIO))
    assert de_nuevo["foto"] == [ficha]
    assert de_nuevo["remision"] == ["4471"]

    # Sin marcarla se vuelve a pedir.
    assert client.post(_url(pedido), de_nuevo).status_code == 200
    assert not pedido.recepciones.exists()

    casilla = campos_por_insumo(html)["Cemento gris"].replace("cantidad-", "de-mas-")
    respuesta = client.post(_url(pedido), de_nuevo | {casilla: "3000"})

    recepcion = pedido.recepciones.get()
    assert respuesta["Location"] == reverse("compras:recepcion", args=[recepcion.pk])
    assert libro.existencia(g.insumo("MAT-CEM")) == D("60")


@pytest.mark.django_db
def test_de_dos_por_confirmar_el_foco_va_a_la_primera_que_falta(
    client, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    ficha = _ficha(pedido, archivos_en_memoria)
    datos = _escribir(client, pedido, ficha, **{"Cemento gris": "3000", "Arena": "8"})

    def casillas(html: str) -> list[str]:
        return elementos(html, "[data-confirma-de-mas]")

    html = client.post(_url(pedido), datos).text
    assert [" autofocus" in c for c in casillas(html)] == [True, False]

    # Confirmada la primera, le toca a la segunda.
    (primera, valor), *_ = [
        (campo.replace("cantidad-", "de-mas-"), datos[campo])
        for campo in campos_por_insumo(html).values()
    ]
    confirmada = como_datos(lo_que_manda(html, FORMULARIO)) | {primera: valor}
    html = client.post(_url(pedido), confirmada).text
    assert [" autofocus" in c for c in casillas(html)] == [False, True]
    assert not pedido.recepciones.exists()


@pytest.mark.django_db
def test_lo_que_no_pasa_de_lo_que_falta_se_registra_sin_confirmar(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    ficha = _ficha(pedido, archivos_en_memoria)

    respuesta = client.post(
        _url(pedido), _escribir(client, pedido, ficha, **{"Cemento gris": "500"})
    )

    assert respuesta.status_code == 302
    assert libro.existencia(g.insumo("MAT-CEM")) == D("10")


@pytest.mark.django_db
def test_confirmar_una_cantidad_no_confirma_otra(client, almacenista, pedido, archivos_en_memoria):
    client.force_login(almacenista)
    ficha = _ficha(pedido, archivos_en_memoria)
    datos = _escribir(client, pedido, ficha, **{"Cemento gris": "520"})
    html = client.post(_url(pedido), datos).text
    cantidad = campos_por_insumo(html)["Cemento gris"]
    casilla = cantidad.replace("cantidad-", "de-mas-")

    # Marca los 520 y, antes de enviar, cambia la cantidad a 5200.
    respuesta = client.post(_url(pedido), datos | {casilla: "520", cantidad: "5200"})

    assert respuesta.status_code == 200
    assert not pedido.recepciones.exists()
    assert "Escribiste 5,200 kilo = 104 bulto; faltaban 500." in texto(
        _renglon(respuesta.text, "Cemento gris")
    )


@pytest.mark.django_db
def test_lo_confirmado_sigue_marcado_si_falta_otra_cosa(
    client, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    datos = _escribir(client, pedido, "", **{"Cemento gris": "520"})
    casilla = campos_por_insumo(client.get(_url(pedido)).text)["Cemento gris"].replace(
        "cantidad-", "de-mas-"
    )

    html = client.post(_url(pedido), datos | {casilla: "520"}).text

    assert "Falta la foto de la remisión" in texto(elemento(html, "[data-foto-de-remision]"))
    assert "Escribiste" not in texto(_renglon(html, "Cemento gris"))
    assert como_datos(lo_que_manda(html, FORMULARIO))[casilla] == ["520"]


@pytest.mark.django_db
def test_de_un_insumo_que_ya_llego_completo_dice_que_ya_no_faltaba(
    client, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    completo = _escribir(
        client, pedido, _ficha(pedido, archivos_en_memoria), **{"Cemento gris": "500"}
    )
    assert client.post(_url(pedido), completo).status_code == 302

    respuesta = client.post(
        _url(pedido),
        _escribir(client, pedido, _ficha(pedido, archivos_en_memoria), **{"Cemento gris": "50"}),
    )

    assert "Escribiste 50 kilo = 1 bulto; ya no faltaba nada." in texto(
        _renglon(respuesta.text, "Cemento gris")
    )
    assert pedido.recepciones.count() == 1


@pytest.mark.django_db
def test_el_aviso_a_compras_lleva_lo_pedido_y_lo_que_va_del_insumo_completo(
    client, g, almacenista, cemex, robledo, archivos_en_memoria
):
    """El cemento se pidió para tres lotes (4, 6 y 5 bultos) y llega en dos entregas: las cifras
    son las del insumo, no las del renglón que se llevó lo de más (de 5, 7)."""
    cemento_en_tres_lotes(g, cemex)
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    primera, ultima = _ficha(pedido, archivos_en_memoria), _ficha(pedido, archivos_en_memoria)
    renglones = list(pedido.renglones.filter(renglon_de_requisicion__insumo__clave="MAT-CEM"))
    falta = recepciones.por_recibir(renglones, {})
    recepciones.recibir(
        almacenista,
        pedido,
        recepciones.repartir([(r, falta[r.pk]) for r in renglones], D("7")),
        ficha_de_la_foto=primera,
    )
    assert not [r for r in avisos.bandeja(g.compras) if "llegó más" in r.aviso.texto]

    falta = recepciones.por_recibir(renglones, recepciones.recibido(pedido))
    recepciones.recibir(
        almacenista,
        pedido,
        recepciones.repartir([(r, falta[r.pk]) for r in renglones], D("10")),
        ficha_de_la_foto=ultima,
    )

    (aviso,) = [r.aviso.texto for r in avisos.bandeja(g.compras) if "llegó más" in r.aviso.texto]
    assert aviso.endswith(
        "llegó más de lo pedido de «Cemento gris» (se pidieron 15 bulto, van 17)."
    )


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_en_el_celular_la_pantalla_vuelve_en_la_casilla_por_confirmar(
    navegador, almacenista, pedido, archivos_en_memoria
):
    """La pantalla que regresa se abre en la casilla, sin que el botón fijo la tape."""
    pagina = abrir(navegador, almacenista, _url(pedido), CELULAR)
    pagina.locator("input[name=foto]").evaluate(
        "(campo, ficha) => { campo.value = ficha; }", _ficha(pedido, archivos_en_memoria)
    )
    cemento = pagina.locator("[data-insumo-del-pedido]", has_text="Cemento gris")
    cemento.locator("input[type=number]").fill("3000")
    pagina.get_by_role("button", name="Registrar recepción").click()

    casilla = cemento.get_by_role("checkbox", name="Así llegó: 3,000 kilo")
    expect(casilla).to_be_focused()
    boton = pagina.get_by_role("button", name="Registrar recepción")
    caja, fijo = casilla.bounding_box(), boton.bounding_box()
    assert caja["y"] >= 0
    assert caja["y"] + caja["height"] <= fijo["y"]
    assert not pedido.recepciones.exists()

    casilla.check()
    boton.click()

    pagina.wait_for_url("**/compras/recepciones/*/")
    assert pedido.recepciones.count() == 1

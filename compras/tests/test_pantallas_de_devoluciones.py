"""Pantallas de devolución a proveedor: el almacenista o compras devuelven desde la recepción lo
que regresa al proveedor; no se muestran montos."""

import re
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

import archivos
from almacen import libro, unidades
from compras import bolsa, cotizaciones, empresas, pedidos, proveedores, recepciones, requisiciones
from compras.cotizaciones import Precio
from compras.tests.utiles import (
    arboleda,
    campos_por_insumo,
    envio_de_devolver,
    formulario_de_devolver,
)
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from presupuesto import partidas
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import renglon_de_opus
from tests.capturas import botones_de_maximo, capturas
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision 9"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def pedido(g):
    """100 bultos de cemento pedidos a Cemex a 187.65 sin IVA."""
    cemento = g.insumo("MAT-CEM")
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("100"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(cemento, D("187.65"))])
    return pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))


def _recibir(almacenista, pedido, archivos_en_memoria, bultos, **opciones):
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    return recepciones.recibir(
        almacenista,
        pedido,
        {pedido.renglones.get(): D(bultos)},
        ficha_de_la_foto=subida.ficha,
        **opciones,
    )


@pytest.fixture
def recepcion(almacenista, pedido, archivos_en_memoria):
    """Llegaron al almacén los 100 bultos."""
    return _recibir(almacenista, pedido, archivos_en_memoria, "100")


def test_el_almacenista_devuelve_desde_la_recepcion(client, g, almacenista, recepcion):
    client.force_login(almacenista)
    detalle = reverse("compras:recepcion", args=[recepcion.pk])
    url = reverse("compras:devolver", args=[recepcion.pk])
    assert url in client.get(detalle).content.decode()

    assert client.get(url).status_code == 200
    respuesta = client.post(
        url,
        envio_de_devolver(client, recepcion, {"Cemento gris": "10"}, motivo="Bultos rotos"),
    )

    assert respuesta.status_code == 302
    assert respuesta["Location"] == detalle
    assert libro.existencia(g.insumo("MAT-CEM")) == D("90")
    pantalla = client.get(detalle).content.decode()
    assert "Bultos rotos" in pantalla
    # Con la unidad: «Devuelto: 100» también contiene «Devuelto: 10».
    assert "Devuelto: 10 bulto" in elemento(pantalla, "[data-devuelto]")


def test_compras_tambien_devuelve_y_quien_no_edita_ni_almacen_ni_pedidos_no(client, g, recepcion):
    url = reverse("compras:devolver", args=[recepcion.pk])

    client.force_login(g.residente)
    assert client.get(url).status_code == 403
    client.force_login(g.compras)
    client.post(url, envio_de_devolver(client, recepcion, {"Cemento gris": "10"}, motivo="Rotos"))

    assert libro.existencia(g.insumo("MAT-CEM")) == D("90")


def test_lo_que_no_se_puede_devolver_se_explica_en_la_pantalla(client, almacenista, recepcion):
    client.force_login(almacenista)

    respuesta = client.post(
        reverse("compras:devolver", args=[recepcion.pk]),
        envio_de_devolver(client, recepcion, {"Cemento gris": "101"}, motivo="Rotos"),
    )

    assert respuesta.status_code == 200
    assert "solo quedan 100" in respuesta.content.decode()
    assert not recepcion.devoluciones.exists()


def test_lo_que_ya_salio_del_almacen_no_se_devuelve_y_la_pantalla_dice_cuanto_queda(
    client, g, almacenista, recepcion
):
    cemento = g.insumo("MAT-CEM")
    libro.registrar_salida(cemento, unidades.Cantidad(D("95")), origen=recepcion, quien=almacenista)
    client.force_login(almacenista)

    respuesta = client.post(
        reverse("compras:devolver", args=[recepcion.pk]),
        envio_de_devolver(client, recepcion, {"Cemento gris": "10"}, motivo="Rotos"),
    )

    assert respuesta.status_code == 200
    assert (
        f"{cemento.descripcion}: Sale más de la existencia: hay 5 bulto."
    ) in respuesta.content.decode()
    assert not recepcion.devoluciones.exists()


def test_la_pantalla_de_devolucion_no_muestra_montos(client, g, recepcion):
    # 100 bultos a 187.65: 18,765.00 sin IVA, 21,767.40 con IVA.
    client.force_login(g.compras)
    assert muestra_monto(
        client.get(reverse("compras:pedido", args=[recepcion.pedido_id])), D("21767.40")
    )

    texto = client.get(reverse("compras:devolver", args=[recepcion.pk])).content.decode()

    assert not muestra_monto(texto, D("187.65"))
    assert not muestra_monto(texto, D("21767.40"))


def test_lo_que_llego_directo_al_frente_no_se_ofrece_para_devolver(
    client, g, almacenista, pedido, archivos_en_memoria
):
    al_almacen = _recibir(almacenista, pedido, archivos_en_memoria, "60")
    directa = _recibir(
        almacenista, pedido, archivos_en_memoria, "40", directo_al_frente={pedido.renglones.get()}
    )
    client.force_login(almacenista)
    url = reverse("compras:devolver", args=[directa.pk])
    # El campo del insumo, leído de Devolver de la recepción que sí lo ofrece: es el mismo insumo
    # del pedido.
    campo = campos_por_insumo(formulario_de_devolver(client, al_almacen)[0])["Cemento gris"]

    assert url not in client.get(reverse("compras:recepcion", args=[directa.pk])).content.decode()
    pantalla, token = formulario_de_devolver(client, directa)
    assert campo not in pantalla
    assert "directo al frente" in pantalla
    respuesta = client.post(url, {campo: "10", "motivo": "Rotos", "token": token})

    assert respuesta.status_code == 200
    assert not directa.devoluciones.exists()
    assert libro.existencia(g.insumo("MAT-CEM")) == D("60")


def test_la_devolucion_trae_lo_que_se_puede_devolver_de_cada_renglon_como_maximo(
    client, g, almacenista, recepcion
):
    url = reverse("compras:devolver", args=[recepcion.pk])
    client.force_login(almacenista)
    client.post(url, envio_de_devolver(client, recepcion, {"Cemento gris": "10"}, motivo="Rotos"))

    pantalla = client.get(url).content.decode()

    (captura,) = capturas(pantalla)
    assert [(u["tope"], u["cifra"], u["opus"]) for u in captura] == [("90", "90", "")]
    assert botones_de_maximo(pantalla) == 1
    respuesta = client.post(
        url, envio_de_devolver(client, recepcion, {"Cemento gris": "90"}, motivo="Todo mal")
    )
    assert respuesta.status_code == 302
    assert libro.existencia(g.insumo("MAT-CEM")) == D("0")


def _texto(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _de_tres_origenes(sufijo, archivos_en_memoria):
    """Otra obra (usuarios con `sufijo`) y una recepción con tres renglones de origen distinto:
    cemento de R-1 cargado al muro del Edificio 1 (un concepto, «Muros › Block»), arena de R-2
    cargada a la Cimentación del Edificio 2 (un agrupador) y guantes de la bolsa de la obra
    (B-1). Devuelve (obra, almacenista, recepción)."""
    g = arboleda(obra=f"Real del Valle{sufijo}", con_partidas=False, sufijo=sufijo)
    control = get_user_model().objects.get(username=f"control{sufijo}")
    muro = renglon_de_opus(g.presupuesto, 22)
    partidas.elegir(
        control, g.presupuesto, [muro, renglon_de_opus(g.presupuesto, 23)], nombres={muro: "Block"}
    )
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    for partida, insumo, cantidad in (
        (PartidaDeControl.objects.get(renglon=muro), cemento, "3"),
        (g.cimentacion(2), arena, "2"),
    ):
        requisicion = requisiciones.crear(g.residente, g.obra)
        requisiciones.agregar(requisicion, [partida], insumo, D(cantidad), motivo="Prueba")
        requisiciones.enviar(g.residente, requisicion)
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, f"Cemex{sufijo}")
    precios = [
        Precio(cemento, D("195.30")),
        Precio(arena, D("412.70")),
        Precio(guantes, D("17.40")),
    ]
    cotizaciones.capturar(g.compras, g.obra, cemex, precios)
    robledo = empresas.dar_de_alta(
        crear_administrador(f"admin{sufijo}"),
        f"Robledo{sufijo}",
        clave=f"A{sufijo}",
        rfc="ARR990101AB2",
    )
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    almacenista = crear_usuario(f"almacenista{sufijo}")
    asignar(almacenista, "almacenista", g.obra)
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    recepcion = recepciones.recibir(
        almacenista,
        pedido,
        {r: r.cantidad for r in pedido.renglones.all()},
        ficha_de_la_foto=subida.ficha,
    )
    return g, almacenista, recepcion


def test_cada_renglon_dice_a_que_requisicion_partida_y_lote_regresa(client, archivos_en_memoria):
    g, almacenista, recepcion = _de_tres_origenes("-o", archivos_en_memoria)
    client.force_login(almacenista)

    pantalla = client.get(reverse("compras:devolver", args=[recepcion.pk])).content.decode()

    origenes = {}
    for renglon in elementos(pantalla, "[data-captura]"):
        descripcion = _texto(elemento(renglon, "[data-insumo]"))
        origenes[descripcion] = _texto(elemento(renglon, "[data-origen]"))
    assert origenes == {
        g.insumo("MAT-CEM").descripcion: "Regresa a R-1 · Muros › Block · Entrega de Edificio 1",
        g.insumo("MAT-ARE").descripcion: "Regresa a R-2 · Cimentación · Entrega de Edificio 2",
        "Guantes de carnaza": "Regresa a la Bolsa de la obra · B-1",
    }
    for precio in ("195.30", "412.70", "17.40"):
        assert not muestra_monto(pantalla, D(precio))


def test_el_origen_de_los_renglones_no_agrega_una_consulta_por_renglon(
    client, almacenista, recepcion, archivos_en_memoria
):
    _, otro_almacenista, de_tres = _de_tres_origenes("-o", archivos_en_memoria)
    assert recepcion.renglones.count() == 1
    assert de_tres.renglones.count() == 3

    consultas = []
    for quien, una in ((almacenista, recepcion), (otro_almacenista, de_tres)):
        client.force_login(quien)
        with CaptureQueriesContext(connection) as capturadas:
            pantalla = client.get(reverse("compras:devolver", args=[una.pk])).content.decode()
        origenes = elementos(pantalla, "[data-origen]")
        assert len(origenes) == una.renglones.count()  # control: sí pinta el origen
        assert all("Regresa a" in origen for origen in origenes)
        consultas.append(len(capturadas))

    assert consultas[0] == consultas[1]

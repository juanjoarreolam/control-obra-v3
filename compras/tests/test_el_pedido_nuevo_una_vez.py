"""El pedido nuevo enviado dos veces crea un solo pedido (spec #61, ticket #66; ADR 0032): su
token pasa al registro común de formularios ya enviados (`cuentas.doble_envio`). El formulario es
el pedido nuevo de la obra, con cualquier proveedor. El segundo envío no crea nada y lleva al
pedido que creó el primero, con un mensaje informativo, aunque traiga otros datos.

Arboleda tiene 10 bultos de cemento por pedir a «Materiales CIMA», a $195.00, y Constructora
Robledo (clave CA) compra; su umbral de autorización es de $100,000.00. Cumbres tiene 7 bultos por
pedir al mismo proveedor y un umbral de $500.00: un pedido de 4 bultos, $904.80 con IVA, lo
rebasa.
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido, Pedido, RenglonDeRequisicion
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    arboleda,
    cantidad_en_el_pedido_nuevo,
    envio_de_devolver,
    recibir_el_caso_base,
)
from cuentas.acciones import Accion
from cuentas.models import FormularioEnviado
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

CADUCO = "El formulario caducó: vuelve a abrirlo."
YA_ENVIADO = (
    "Ese formulario ya se había enviado: no se creó otro pedido. Para crear otro, abre el "
    "formulario de nuevo."
)


@pytest.fixture
def cima():
    return proveedores.obtener_o_dar_de_alta(crear_administrador("admin-cima"), "Materiales CIMA")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador("admin-robledo"),
        "Constructora Robledo SA de CV",
        clave="CA",
        rfc="CAA010101AB1",
    )


def _por_pedir_a(g, proveedor, bultos: str, umbral: str):
    """La obra de `g` con `umbral` y una requisición enviada de `bultos` de cemento en Muros E1,
    cotizada a $195 por `proveedor`. Su renglón queda en `g.renglon`."""
    g.obra.umbral_de_autorizacion = D(umbral)
    g.obra.save()
    requisicion = requisiciones.crear(g.residente, g.obra)
    (g.renglon,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D(bultos), motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(g.insumo("MAT-CEM"), D("195"))])
    return g


@pytest.fixture
def a(cima, robledo):
    """Arboleda, con 10 bultos por pedir a Materiales CIMA."""
    return _por_pedir_a(arboleda(), cima, "10", "100000")


@pytest.fixture
def cumbres(cima, robledo):
    """Cumbres, con 7 bultos por pedir a Materiales CIMA y un umbral de $500.00."""
    return _por_pedir_a(arboleda(obra="Cumbres", sufijo="-cumbres"), cima, "7", "500")


def _url(g, proveedor) -> str:
    return reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={proveedor.pk}"


def _abierto(client, g, proveedor, cantidad: str, **otros: str) -> dict[str, list[str]]:
    """El pedido nuevo de la obra de `g` recién abierto por compras: lo que manda su formulario,
    token incluido, con `cantidad` bultos del renglón por pedir y `otros` campos."""
    client.force_login(g.compras)
    envio = envio_al_abrir(client, _url(g, proveedor))
    cambios = {cantidad_en_el_pedido_nuevo(g.renglon): cantidad, **otros}
    return envio | {campo: [valor] for campo, valor in cambios.items()}


def _caduco(respuesta) -> bool:
    """¿La pantalla volvió con «caducó» entre los errores del formulario, y solo con él?"""
    assert respuesta.status_code == 200
    return texto(elemento(respuesta.content.decode(), "[data-errores-del-pedido]")) == CADUCO


def _por_pedir(g) -> D:
    g.renglon.refresh_from_db()
    return g.renglon.por_pedir


def _al_pedido(pedido) -> list[tuple[str, int]]:
    return [(reverse("compras:pedido", args=[pedido.pk]), 302)]


# Enviado dos veces, un solo pedido.


def test_pide_4_de_10_dos_veces_y_crea_solo_ca_1_y_quedan_6(client, a, cima):
    envio = _abierto(client, a, cima, "4")

    client.post(_url(a, cima), envio)
    client.post(_url(a, cima), envio)

    (pedido,) = Pedido.objects.all()
    assert pedido.folio == "CA-1"
    assert pedido.renglones.get().cantidad == D("4")
    assert _por_pedir(a) == D("6")


def test_el_primero_dice_su_exito_y_el_segundo_lleva_a_ca_1_con_el_mensaje_informativo(
    client, a, cima
):
    envio = _abierto(client, a, cima, "4")

    primero = client.post(_url(a, cima), envio, follow=True)
    segundo = client.post(_url(a, cima), envio, follow=True)

    ca_1 = Pedido.objects.get()
    assert ca_1.folio == "CA-1"
    assert primero.redirect_chain == segundo.redirect_chain == _al_pedido(ca_1)
    assert mensajes_con_su_nivel(primero.content.decode()) == [("Pedido CA-1 emitido.", "success")]
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]


def test_pide_los_10_y_repite_y_el_segundo_lleva_al_pedido_y_no_a_que_no_hay_nada(client, a, cima):
    envio = _abierto(client, a, cima, "10")
    client.post(_url(a, cima), envio, follow=True)
    assert _por_pedir(a) == D("0")

    segundo = client.post(_url(a, cima), envio, follow=True)

    assert segundo.redirect_chain == _al_pedido(Pedido.objects.get())
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]


def test_atras_con_otros_datos_pide_6_en_vez_de_4_y_no_cambia_nada(client, a, cima):
    envio = _abierto(client, a, cima, "4")
    client.post(_url(a, cima), envio, follow=True)
    campo = cantidad_en_el_pedido_nuevo(a.renglon)

    segundo = client.post(_url(a, cima), envio | {campo: ["6"]}, follow=True)

    ca_1 = Pedido.objects.get()
    assert segundo.redirect_chain == _al_pedido(ca_1)
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]
    assert ca_1.renglones.get().cantidad == D("4")
    assert _por_pedir(a) == D("6")


def test_el_segundo_con_una_cantidad_de_menos_1_lleva_a_ca_1_y_no_a_un_error_del_formulario(
    client, a, cima
):
    envio = _abierto(client, a, cima, "4")
    client.post(_url(a, cima), envio, follow=True)
    campo = cantidad_en_el_pedido_nuevo(a.renglon)
    # Control: un formulario nuevo con -1 sí vuelve con su error.
    con_menos_1 = _abierto(client, a, cima, "-1")
    assert client.post(_url(a, cima), con_menos_1).status_code == 200

    segundo = client.post(_url(a, cima), envio | {campo: ["-1"]}, follow=True)

    assert segundo.redirect_chain == _al_pedido(Pedido.objects.get())
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]


def test_si_entre_los_dos_envios_otro_formulario_crea_ca_2_el_segundo_lleva_a_ca_1(client, a, cima):
    primero = _abierto(client, a, cima, "4")
    client.post(_url(a, cima), primero, follow=True)
    otro = _abierto(client, a, cima, "3")
    client.post(_url(a, cima), otro, follow=True)

    segundo = client.post(_url(a, cima), primero, follow=True)

    ca_1, ca_2 = sorted(Pedido.objects.all(), key=lambda p: p.folio)
    assert (ca_1.folio, ca_2.folio) == ("CA-1", "CA-2")
    assert segundo.redirect_chain == _al_pedido(ca_1)
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]
    assert _por_pedir(a) == D("3")


def test_en_cumbres_el_primero_queda_por_autorizar_y_el_segundo_lleva_a_ese_pedido(
    client, cumbres, cima
):
    envio = _abierto(client, cumbres, cima, "4", motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION)

    primero = client.post(_url(cumbres, cima), envio, follow=True)
    segundo = client.post(_url(cumbres, cima), envio, follow=True)

    (por_autorizar,) = Pedido.objects.all()
    assert (por_autorizar.estado, por_autorizar.total) == (
        EstadoDePedido.POR_AUTORIZAR,
        D("904.80"),
    )
    assert primero.redirect_chain == segundo.redirect_chain == _al_pedido(por_autorizar)
    assert mensajes_con_su_nivel(primero.content.decode()) == [
        ("El pedido rebasa el umbral de la obra: quedó por autorizar.", "success")
    ]
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]


def test_el_formulario_abierto_de_nuevo_con_los_mismos_datos_crea_ca_2_y_quedan_2(client, a, cima):
    primero = _abierto(client, a, cima, "4")
    client.post(_url(a, cima), primero)

    de_nuevo = client.post(_url(a, cima), _abierto(client, a, cima, "4"), follow=True)

    assert sorted(p.folio for p in Pedido.objects.all()) == ["CA-1", "CA-2"]
    assert mensajes_con_su_nivel(de_nuevo.content.decode()) == [("Pedido CA-2 emitido.", "success")]
    assert _por_pedir(a) == D("2")


def test_dos_pestanas_abiertas_a_la_vez_de_4_y_de_3_crean_ca_1_y_ca_2_y_quedan_3(client, a, cima):
    de_4 = _abierto(client, a, cima, "4")
    de_3 = _abierto(client, a, cima, "3")

    client.post(_url(a, cima), de_4)
    client.post(_url(a, cima), de_3)

    pedidos_creados = sorted(Pedido.objects.all(), key=lambda p: p.folio)
    assert [(p.folio, p.renglones.get().cantidad) for p in pedidos_creados] == [
        ("CA-1", D("4")),
        ("CA-2", D("3")),
    ]
    assert _por_pedir(a) == D("3")


# El permiso va antes, un envío rechazado no anota y un token ilegible o ajeno caduca.


def test_quien_solo_ve_los_pedidos_con_el_token_de_ca_1_recibe_403_sin_el_mensaje(client, a, cima):
    envio = _abierto(client, a, cima, "4")
    client.post(_url(a, cima), envio, follow=True)
    ca_1 = Pedido.objects.get()
    solo_ve = crear_usuario("solo-ve-pedidos")
    con_rol(crear_administrador("admin-del-rol"), solo_ve, a.obra, Accion.VER_PEDIDOS)
    client.force_login(solo_ve)

    assert client.post(_url(a, cima), envio).status_code == 403

    # Abre CA-1, y no lleva el mensaje pendiente.
    detalle = client.get(reverse("compras:pedido", args=[ca_1.pk]))
    assert detalle.status_code == 200
    assert "Ese formulario ya se había enviado" not in detalle.content.decode()
    # Control: compras, con ese mismo token, llega a CA-1 con el mensaje.
    client.force_login(a.compras)
    de_compras = client.post(_url(a, cima), envio, follow=True)
    assert de_compras.redirect_chain == _al_pedido(ca_1)
    assert mensajes_con_su_nivel(de_compras.content.decode()) == [(YA_ENVIADO, "info")]


def test_en_cumbres_sin_motivo_se_rechaza_y_con_el_motivo_el_mismo_formulario_lo_crea(
    client, cumbres, cima
):
    envio = _abierto(client, cumbres, cima, "4")

    sin_motivo = client.post(_url(cumbres, cima), envio)

    assert sin_motivo.status_code == 200
    motivo = texto(elemento(sin_motivo.content.decode(), "[data-motivo-de-autorizacion]"))
    assert "El pedido rebasa el umbral de la obra: escribe por qué." in motivo
    assert not Pedido.objects.exists()

    con_motivo = client.post(
        _url(cumbres, cima),
        envio | {"motivo_de_autorizacion": [MOTIVO_DE_AUTORIZACION]},
        follow=True,
    )

    (pedido,) = Pedido.objects.all()
    assert con_motivo.redirect_chain == _al_pedido(pedido)
    assert mensajes_con_su_nivel(con_motivo.content.decode()) == [
        ("El pedido rebasa el umbral de la obra: quedó por autorizar.", "success")
    ]
    assert _por_pedir(cumbres) == D("3")


@pytest.mark.parametrize("token", [None, "no-es-un-token"], ids=["sin-token", "ilegible"])
def test_sin_token_o_con_uno_ilegible_caduca_y_abierto_de_nuevo_crea_el_pedido(
    client, a, cima, token
):
    envio = _abierto(client, a, cima, "4")
    if token is None:
        del envio["token"]
    else:
        envio["token"] = [token]

    assert _caduco(client.post(_url(a, cima), envio))

    assert not Pedido.objects.exists()
    assert _por_pedir(a) == D("10")
    # Control: abierto de nuevo, crea el pedido.
    assert client.post(_url(a, cima), _abierto(client, a, cima, "4")).status_code == 302
    assert Pedido.objects.get().folio == "CA-1"


@pytest.mark.parametrize("cantidad", ["4", "-1"], ids=["del-caso", "cantidad-invalida"])
def test_el_token_de_un_pedido_de_arboleda_en_el_pedido_nuevo_de_cumbres_caduca(
    client, a, cumbres, cima, cantidad
):
    """También cuando además la cantidad no vale: «caducó» sale entre los errores del formulario."""
    de_arboleda = _abierto(client, a, cima, "4")
    client.post(_url(a, cima), de_arboleda, follow=True)
    del_de_arboleda = Pedido.objects.get()
    a_cumbres = _abierto(
        client, cumbres, cima, cantidad, motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION
    ) | {"token": de_arboleda["token"]}

    assert _caduco(client.post(_url(cumbres, cima), a_cumbres))

    assert list(Pedido.objects.all()) == [del_de_arboleda]
    assert _por_pedir(cumbres) == D("7")
    # Control: ese token, en Arboleda, lleva a su pedido con el mensaje.
    client.force_login(a.compras)
    en_arboleda = client.post(_url(a, cima), de_arboleda, follow=True)
    assert en_arboleda.redirect_chain == _al_pedido(del_de_arboleda)
    assert mensajes_con_su_nivel(en_arboleda.content.decode()) == [(YA_ENVIADO, "info")]


def test_el_token_de_una_devolucion_a_proveedor_en_el_pedido_nuevo_caduca(
    client, archivos_en_memoria
):
    """El caso base de la recepción en Arboleda (el pedido CA-1 a Cemex): su almacenista devuelve
    5 bultos de cemento, que vuelven a quedar por pedir en Muros E3. Con el token de esa
    devolución, compras manda el pedido nuevo a Cemex de 4 de esos 5."""
    g = arboleda()
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    recepcion = recibir_el_caso_base(g, almacenista, archivos_en_memoria, b"\xff\xd8\xff 66")
    client.force_login(almacenista)
    devolucion = envio_de_devolver(client, recepcion, {"Cemento gris": "5"}, motivo="Rotos")
    url_de_devolver = reverse("compras:devolver", args=[recepcion.pk])
    assert client.post(url_de_devolver, devolucion).status_code == 302
    cemex = recepcion.pedido.proveedor
    g.renglon = RenglonDeRequisicion.objects.get(partida=g.muros(3), insumo__clave="MAT-CEM")
    envio = _abierto(client, g, cemex, "4")

    assert _caduco(client.post(_url(g, cemex), envio | {"token": [devolucion["token"]]}))

    assert list(Pedido.objects.all()) == [recepcion.pedido]
    assert _por_pedir(g) == D("5")
    # Control: con el token de su formulario, se crea.
    assert client.post(_url(g, cemex), envio).status_code == 302
    assert Pedido.objects.count() == 2


# Las operaciones siguen sirviendo sin token.


def test_crear_dos_pedidos_iguales_sin_token_crea_dos_y_el_registro_queda_vacio(a, cima, robledo):
    for _ in range(2):
        a_pedir = [pedidos.Renglon(a.renglon, D("4"), D("195"))]
        pedidos.crear(a.compras, a.obra, cima, robledo, a_pedir)

    assert sorted(p.folio for p in Pedido.objects.all()) == ["CA-1", "CA-2"]
    assert _por_pedir(a) == D("2")
    assert not FormularioEnviado.objects.exists()

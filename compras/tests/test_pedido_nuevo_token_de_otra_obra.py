"""El pedido nuevo contesta «El formulario caducó» al token que ya creó un pedido en otra obra
(spec #845, N3; ticket #858), como Devolver: el token es único en la base y antes el alta chocaba
con un error 500. Desde la spec #61 (ticket #66) el token está en el registro común de formularios
ya enviados (`cuentas.doble_envio`): el del pedido nuevo de otra obra es de otro formulario.

Solo se alcanza mandando a mano el token a otra dirección: cada apertura trae uno nuevo y el
formulario envía a su propia obra. La obra A (Bosques Arboleda) y la obra B (Los Fresnos) piden
cemento a Cemex: 10 bultos en A y 7 en B, en Muros del Edificio 1.
"""

import uuid
from decimal import Decimal as D

import pytest
from django.db import IntegrityError
from django.urls import reverse

from compras import cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import Pedido
from compras.tests.utiles import arboleda
from cuentas import doble_envio
from obras.tests.utiles import crear_administrador
from tests.elementos import elemento, texto
from tests.envio import como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

CADUCO = "El formulario caducó: vuelve a abrirlo."


@pytest.fixture
def cemex():
    return proveedores.obtener_o_dar_de_alta(crear_administrador(), "Cemex")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador("admin-robledo"),
        "Constructora Robledo SA de CV",
        clave="CA",
        rfc="CAA010101AB1",
    )


def _lista_para_pedir(g, proveedor, cantidad: str):
    """Una requisición enviada de `cantidad` bultos de cemento en Muros E1, cotizada a $195."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D(cantidad), motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(g.insumo("MAT-CEM"), D("195"))])
    return renglon


@pytest.fixture
def a(cemex, robledo):
    g = arboleda()
    _lista_para_pedir(g, cemex, "10")
    return g


@pytest.fixture
def b(cemex, robledo):
    g = arboleda(obra="Los Fresnos", sufijo="-b")
    g.renglon = _lista_para_pedir(g, cemex, "7")
    return g


def _url(g, proveedor) -> str:
    return reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={proveedor.pk}"


def _envio(client, g, proveedor) -> dict[str, list[str]]:
    """Lo que manda el formulario del pedido nuevo de la obra recién abierto, como lo pinta."""
    client.force_login(g.compras)
    pantalla = client.get(_url(g, proveedor)).content.decode()
    return como_datos(lo_que_manda(pantalla, "[data-enviar-una-vez]"))


@pytest.fixture
def creado_en_a(client, a, cemex):
    """El pedido que la obra A creó con su formulario, y lo que ese formulario mandó."""
    envio = _envio(client, a, cemex)
    respuesta = client.post(_url(a, cemex), envio)
    assert respuesta.status_code == 302
    return Pedido.objects.get(obra=a.obra), envio


def test_el_token_que_ya_creo_un_pedido_en_otra_obra_caduca(client, a, b, cemex, creado_en_a):
    del_a, envio_de_a = creado_en_a
    envio_de_b = _envio(client, b, cemex)

    respuesta = client.post(_url(b, cemex), {**envio_de_b, "token": envio_de_a["token"]})

    assert respuesta.status_code == 200
    errores = elemento(respuesta.content.decode(), "[data-errores-del-pedido]")
    assert texto(errores) == CADUCO
    assert not Pedido.objects.filter(obra=b.obra).exists()
    b.renglon.refresh_from_db()
    assert b.renglon.por_pedir == D("7")
    assert list(Pedido.objects.filter(obra=a.obra)) == [del_a]
    assert del_a.renglones.get().cantidad == D("10")


def test_el_mismo_token_otra_vez_en_su_obra_lleva_al_pedido_ya_creado(
    client, a, cemex, creado_en_a
):
    del_a, envio_de_a = creado_en_a

    respuesta = client.post(_url(a, cemex), envio_de_a)

    assert respuesta.status_code == 302
    assert respuesta.url == reverse("compras:pedido", args=[del_a.pk])
    assert list(Pedido.objects.filter(obra=a.obra)) == [del_a]


def test_un_formulario_recien_abierto_en_la_otra_obra_crea_su_pedido(
    client, a, b, cemex, creado_en_a
):
    del_a, envio_de_a = creado_en_a
    envio_de_b = _envio(client, b, cemex)

    respuesta = client.post(_url(b, cemex), envio_de_b)

    del_b = Pedido.objects.get(obra=b.obra)
    assert respuesta.url == reverse("compras:pedido", args=[del_b.pk])
    assert envio_de_b["token"] != envio_de_a["token"]
    assert del_b.renglones.get().cantidad == D("7")
    assert list(Pedido.objects.filter(obra=a.obra)) == [del_a]


@pytest.mark.parametrize("token", [None, "no-es-un-token"], ids=["sin-token", "no-se-entiende"])
def test_un_envio_sin_token_o_con_uno_que_no_se_entiende_caduca(client, b, cemex, token):
    envio = _envio(client, b, cemex)
    if token is None:
        del envio["token"]
    else:
        envio["token"] = [token]

    respuesta = client.post(_url(b, cemex), envio)

    assert respuesta.status_code == 200
    errores = elemento(respuesta.content.decode(), "[data-errores-del-pedido]")
    assert texto(errores) == CADUCO
    assert not Pedido.objects.exists()
    # Control: el mismo formulario con su token sí crea el pedido.
    assert client.post(_url(b, cemex), _envio(client, b, cemex)).status_code == 302
    assert Pedido.objects.filter(obra=b.obra).count() == 1


def test_crear_con_el_token_de_un_pedido_de_otra_obra_se_rechaza(a, b, cemex, robledo):
    token = uuid.uuid4()
    pedidos.crear(a.compras, a.obra, cemex, robledo, pedidos.propuesta(a.obra, cemex), token=token)

    with pytest.raises(doble_envio.Caduco) as rechazo:
        pedidos.crear(
            b.compras, b.obra, cemex, robledo, pedidos.propuesta(b.obra, cemex), token=token
        )

    assert str(rechazo.value) == CADUCO
    assert not Pedido.objects.filter(obra=b.obra).exists()
    b.renglon.refresh_from_db()
    assert b.renglon.por_pedir == D("7")


def test_un_pedido_que_no_se_pudo_guardar_no_deja_apartado_su_token(monkeypatch, a, cemex, robledo):
    """Si el alta del pedido choca por otra causa, el error sigue su curso, no se lee como
    «caducó», y el token apartado se deshace con la operación: el mismo formulario, después, crea
    su pedido."""
    token = uuid.uuid4()
    crear = Pedido.objects.create

    def choca(**campos):
        raise IntegrityError("otra restricción del pedido")

    monkeypatch.setattr(Pedido.objects, "create", choca)

    with pytest.raises(IntegrityError, match="otra restricción del pedido"):
        pedidos.crear(
            a.compras, a.obra, cemex, robledo, pedidos.propuesta(a.obra, cemex), token=token
        )

    assert doble_envio.preguntar(token, pedidos.formulario_nuevo(a.obra)) is None
    # Control: sin el choque, el mismo token crea el pedido y queda apartado con él.
    monkeypatch.setattr(Pedido.objects, "create", crear)
    pedido = pedidos.crear(
        a.compras, a.obra, cemex, robledo, pedidos.propuesta(a.obra, cemex), token=token
    )
    assert doble_envio.preguntar(token, pedidos.formulario_nuevo(a.obra)).registrado == pedido.pk

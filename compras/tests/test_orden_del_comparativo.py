"""El orden de las ofertas del comparativo: a quien no puede ver costos en la obra del comparativo,
las ofertas le salen por nombre del proveedor, sin distinguir mayúsculas ni acentos; quien ve
costos las sigue viendo de la más barata a la más cara. El orden también dice cuál cotizó
más barato, así que a quien no ve los precios no se le entrega ordenado por ellos (ADR 0002).

Lo vigilan el comparativo de un insumo, lo por cotizar de la obra y «Cotizaciones de este insumo»
del pedido por autorizar. Cemento gris, 100 bultos por pedir en «Bosques Arboleda», con tres
cotizaciones por bulto sin IVA: «Barros del Bajío» $100.00, «aceros Zeta» $200.00 y «Ángel
Cementos» $300.00. Ordenar con `.lower()` daría aceros, Barros, Ángel; ordenar sin normalizar,
Barros, aceros, Ángel: las dos fallan aquí.
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import comparativo, cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, arboleda
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

POR_NOMBRE = ["aceros Zeta", "Ángel Cementos", "Barros del Bajío"]
POR_PRECIO = ["Barros del Bajío", "aceros Zeta", "Ángel Cementos"]


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def g(admin):
    g = arboleda()
    g.almacenista = crear_usuario("almacenista")
    asignar(g.almacenista, "almacenista", g.obra)
    g.cemento = _con_tres_cotizaciones(g)
    return g


def _con_tres_cotizaciones(g):
    """Los 100 bultos de cemento por pedir en la obra de `g`, con las tres cotizaciones."""
    cemento = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("100"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    for nombre, precio in (
        ("Barros del Bajío", "100"),
        ("aceros Zeta", "200"),
        ("Ángel Cementos", "300"),
    ):
        proveedor = proveedores.obtener_o_dar_de_alta(g.compras, nombre)
        cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(cemento, D(precio))])
    return cemento


def _proveedor(nombre: str):
    return proveedores.buscar(nombre)


def _comparativo(client, usuario, insumo) -> str:
    """La tabla de las ofertas del comparativo de `insumo`, como la ve `usuario`."""
    client.force_login(usuario)
    respuesta = client.get(reverse("compras:comparativo_de_insumo", args=[insumo.pk]))
    assert respuesta.status_code == 200
    return elemento(respuesta.text, "[data-comparativo]")


def _en_el_comparativo(tabla: str) -> list[str]:
    return [texto(elemento(o, "[data-oferta-de]")) for o in elementos(tabla, "[data-oferta]")]


def _antes_del_punto(ofertas: str) -> list[str]:
    """El proveedor de cada oferta de una lista «Proveedor · $precio / unidad · …»."""
    return [texto(o).split(" · ")[0] for o in elementos(ofertas, "[data-oferta]")]


# El comparativo de un insumo.


def test_a_quien_no_ve_costos_las_ofertas_le_salen_por_nombre_y_sin_cifras(client, g):
    tabla = _comparativo(client, g.almacenista, g.cemento)

    assert _en_el_comparativo(tabla) == POR_NOMBRE
    assert "$" not in texto(tabla)


def test_quien_ve_costos_las_sigue_viendo_de_la_mas_barata_a_la_mas_cara(client, g):
    tabla = _comparativo(client, g.compras, g.cemento)

    assert _en_el_comparativo(tabla) == POR_PRECIO
    ofertas = elementos(tabla, "[data-oferta]")
    precios = [texto(elemento(o, "[data-etiqueta=Precio sin IVA]")) for o in ofertas]
    assert precios == ["$100.00 / bulto", "$200.00 / bulto", "$300.00 / bulto"]


def test_la_elegida_a_mano_sale_en_su_lugar_por_nombre_y_marcada(client, g):
    comparativo.elegir(g.compras, g.cemento, _proveedor("Ángel Cementos"))

    tabla = _comparativo(client, g.almacenista, g.cemento)

    assert _en_el_comparativo(tabla) == POR_NOMBRE
    segunda = elementos(tabla, "[data-oferta]")[1]
    assert texto(elemento(segunda, "[data-oferta-de]")) == "Ángel Cementos"
    assert "Elegido" in texto(segunda)
    # Control: elegir no mueve el orden de quien ve costos.
    assert _en_el_comparativo(_comparativo(client, g.compras, g.cemento)) == POR_PRECIO


def test_cada_comparativo_usa_el_orden_de_su_obra(client, g, admin):
    b = arboleda(obra="Cumbres del Sur", sufijo="-b")
    cemento_de_b = _con_tres_cotizaciones(b)
    lucia = crear_usuario("lucia")
    con_rol(admin, lucia, g.obra, Accion.VER_PEDIDOS)
    con_rol(admin, lucia, b.obra, Accion.VER_PEDIDOS, Accion.VER_COSTOS)

    assert _en_el_comparativo(_comparativo(client, lucia, g.cemento)) == POR_NOMBRE
    assert _en_el_comparativo(_comparativo(client, lucia, cemento_de_b)) == POR_PRECIO


def test_con_el_mismo_precio_los_dos_ven_el_orden_por_nombre(client, admin):
    g = arboleda()
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    cemento = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("100"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    for nombre in ("Beta", "Alfa"):
        proveedor = proveedores.obtener_o_dar_de_alta(g.compras, nombre)
        cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(cemento, D("230"))])

    assert _en_el_comparativo(_comparativo(client, almacenista, cemento)) == ["Alfa", "Beta"]
    assert _en_el_comparativo(_comparativo(client, g.compras, cemento)) == ["Alfa", "Beta"]


# Lo por cotizar de la obra.


def _por_cotizar(client, usuario, g) -> str:
    client.force_login(usuario)
    respuesta = client.get(reverse("compras:cotizaciones", args=[g.obra.pk]))
    assert respuesta.status_code == 200
    (pendiente,) = elementos(respuesta.text, "[data-pendiente]")
    return pendiente


def test_en_lo_por_cotizar_cada_quien_ve_el_orden_que_le_toca(client, g):
    del_almacenista = _por_cotizar(client, g.almacenista, g)
    de_compras = _por_cotizar(client, g.compras, g)

    assert _antes_del_punto(del_almacenista) == POR_NOMBRE
    assert "$" not in texto(del_almacenista)
    assert _antes_del_punto(de_compras) == POR_PRECIO
    assert [texto(o).split(" · ")[1] for o in elementos(de_compras, "[data-oferta]")] == [
        "$100.00 / bulto",
        "$200.00 / bulto",
        "$300.00 / bulto",
    ]


# El pedido por autorizar.


def test_en_el_pedido_por_autorizar_cada_quien_ve_el_orden_que_le_toca(client, g, admin):
    g.obra.umbral_de_autorizacion = D("500")
    g.obra.save()
    barros = _proveedor("Barros del Bajío")
    comparativo.elegir(g.compras, g.cemento, barros)
    empresa = empresas.dar_de_alta(admin, "Constructora Robledo", clave="CR", rfc="CRO010101AB1")
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        barros,
        empresa,
        pedidos.propuesta(g.obra, barros),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    sin_costos = con_rol(
        admin, crear_usuario("autoriza"), g.obra, Accion.VER_PEDIDOS, Accion.AUTORIZAR_PEDIDOS
    )
    url = reverse("compras:pedido", args=[pedido.pk])

    def ofertas(usuario) -> str:
        client.force_login(usuario)
        return elemento(client.get(url).text, "[data-ofertas]")

    del_que_no_ve_costos = ofertas(sin_costos)
    assert _antes_del_punto(del_que_no_ve_costos) == POR_NOMBRE
    assert "$" not in texto(del_que_no_ve_costos)
    de_direccion = ofertas(g.direccion)
    assert _antes_del_punto(de_direccion) == POR_PRECIO
    assert "$100.00 / bulto" in texto(de_direccion)

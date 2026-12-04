"""La salida propone la partida de control (y su lote) de las requisiciones con que llegó el
material al almacén. `almacen` no conoce las requisiciones: compras le registra la fuente."""

from decimal import Decimal as D

import pytest

from almacen import salidas, unidades
from compras import cotizaciones, pedidos, recepciones, requisiciones
from compras.cotizaciones import Precio
from compras.tests import test_recepciones as base
from presupuesto.tests.utiles import modificado_en_opus, publicar_sintetico

pytestmark = pytest.mark.django_db

# Las fixtures de `test_recepciones`: la obra, el almacenista, Cemex, la empresa y la foto.
g, almacenista, cemex, robledo, foto = (
    base.g,
    base.almacenista,
    base.cemex,
    base.robledo,
    base.foto,
)
_pedido_de_cemento_en_kilos = base.pedido_de_cemento_en_kilos


def _pedir_cemento(g, proveedor, empresa, partidas, bultos):
    cemento = g.insumo("MAT-CEM")
    (kilo,) = unidades.de(cemento)
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, partidas, cemento, D(bultos), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(cemento, D("4"), kilo)])
    return pedidos.crear(
        g.compras, g.obra, proveedor, empresa, pedidos.propuesta(g.obra, proveedor)
    )


def test_propone_las_partidas_de_lo_que_llego_al_almacen_la_mas_reciente_primero(
    g, almacenista, cemex, robledo, foto
):
    primero = _pedido_de_cemento_en_kilos(g, cemex, robledo)  # Muros del Edificio 1
    recepciones.recibir(
        almacenista, primero, {primero.renglones.get(): D("100")}, ficha_de_la_foto=foto(primero)
    )
    segundo = _pedir_cemento(g, cemex, robledo, [g.muros(2)], "2")
    recepciones.recibir(
        almacenista, segundo, {segundo.renglones.get(): D("100")}, ficha_de_la_foto=foto(segundo)
    )
    sin_llegar = _pedir_cemento(g, cemex, robledo, [g.cimentacion(3)], "2")

    assert sin_llegar.recepciones.count() == 0
    assert salidas.propuestas(g.insumo("MAT-CEM")) == [g.muros(2), g.muros(1)]
    assert salidas.propuestas(g.insumo("MAT-ARE")) == []


def test_no_propone_lo_que_llego_directo_al_frente(g, almacenista, cemex, robledo, foto):
    pedido = _pedido_de_cemento_en_kilos(g, cemex, robledo)
    (kilos,) = pedido.renglones.all()
    recepciones.recibir(
        almacenista,
        pedido,
        {kilos: D("100")},
        ficha_de_la_foto=foto(pedido),
        directo_al_frente={kilos},
    )

    assert salidas.propuestas(g.insumo("MAT-CEM")) == []


def test_no_propone_una_partida_retirada(g, almacenista, cemex, robledo, foto):
    primero = _pedido_de_cemento_en_kilos(g, cemex, robledo)  # Muros del Edificio 1
    for pedido in (primero, _pedir_cemento(g, cemex, robledo, [g.muros(3)], "2")):
        recepciones.recibir(
            almacenista, pedido, {pedido.renglones.get(): D("100")}, ficha_de_la_foto=foto(pedido)
        )

    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»

    assert salidas.propuestas(g.insumo("MAT-CEM")) == [g.muros(1)]

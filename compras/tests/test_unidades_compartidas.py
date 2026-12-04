"""Unidades de compra compartidas por clave (ADR 0019), vistas desde compras: la requisición,
la cotización, el pedido y las compras previas aceptan una unidad que aplica al insumo, aunque
se haya dado de alta en otra obra, y rechazan una de otra clave.

Arboleda y Fresnos tienen el mismo presupuesto (las mismas claves en las mismas unidades de
Opus). En Fresnos se dieron de alta «1 kilo = 0.02 bulto» del cemento y «1 lata = 0.019 m3» de
la arena.
"""

import datetime
from dataclasses import dataclass
from decimal import Decimal as D

import pytest

from almacen import unidades
from compras import cotizaciones, empresas, pedidos, previas, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.tests.utiles import Arboleda, arboleda
from obras.tests.utiles import crear_administrador

pytestmark = pytest.mark.django_db


@dataclass
class _Dos:
    g: Arboleda
    kilo: object  # del cemento, dado de alta en Fresnos
    lata: object  # de la arena, dada de alta en Fresnos

    @property
    def cemento(self):
        return self.g.insumo("MAT-CEM")


@pytest.fixture
def d():
    g, fresnos = arboleda(obra="Arboleda"), arboleda(obra="Fresnos", sufijo="-f")
    kilo = unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "kilo", D("0.02"))
    lata = unidades.definir(fresnos.compras, fresnos.insumo("MAT-ARE"), "lata", D("0.019"))
    return _Dos(g, kilo, lata)


def test_la_requisicion_acepta_la_unidad_que_aplica_y_rechaza_la_de_otra_clave(d):
    g = d.g
    requisicion = requisiciones.crear(g.residente, g.obra)

    with pytest.raises(requisiciones.RequisicionRechazada, match="«lata» no es una unidad"):
        requisiciones.agregar(requisicion, [g.muros(1)], d.cemento, D("50"), unidad=d.lata)
    (renglon,) = requisiciones.agregar(requisicion, [g.muros(1)], d.cemento, D("50"), unidad=d.kilo)
    assert (renglon.unidad, renglon.factor, renglon.cantidad_en_opus) == ("kilo", D("0.02"), D("1"))

    # Al editarlo, igual: en la de Opus y de vuelta en el kilo de Fresnos, sí; en la lata, no.
    def editar(cantidad, unidad):
        requisiciones.editar_cantidades(
            g.residente, requisicion, d.cemento, {renglon.pk: cantidad}, unidad=unidad
        )
        renglon.refresh_from_db()
        return (renglon.cantidad, renglon.unidad, renglon.cantidad_en_opus)

    assert editar(D("1"), None) == (D("1"), "bulto", D("1"))
    with pytest.raises(requisiciones.RequisicionRechazada, match="«lata» no es una unidad"):
        editar(D("2"), d.lata)
    assert editar(D("75"), d.kilo) == (D("75"), "kilo", D("1.5"))


def test_la_cotizacion_acepta_la_unidad_que_aplica_y_rechaza_la_de_otra_clave(d):
    g = d.g
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")

    with pytest.raises(cotizaciones.CotizacionRechazada, match="«lata» no es una unidad"):
        cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(d.cemento, D("4.1"), d.lata)])
    cotizacion = cotizaciones.capturar(
        g.compras, g.obra, cemex, [Precio(d.cemento, D("4.1"), d.kilo)]
    )
    (renglon,) = cotizacion.renglones.all()
    assert (renglon.unidad, renglon.factor, renglon.precio) == ("kilo", D("0.02"), D("4.1"))


def test_el_pedido_acepta_la_unidad_que_aplica_y_rechaza_la_de_otra_clave(d):
    g = d.g
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(requisicion, [g.muros(1)], d.cemento, D("3"))
    requisiciones.enviar(g.residente, requisicion)
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )

    def pedir(unidad):
        en = pedidos.Renglon(renglon, D("150"), D("4.1"), unidad_de_compra=unidad)
        return pedidos.crear(g.compras, g.obra, cemex, robledo, [en])

    with pytest.raises(pedidos.PedidoRechazado, match="«lata» no es una unidad"):
        pedir(d.lata)
    (pedido,) = pedir(d.kilo).renglones.all()
    assert (pedido.cantidad, pedido.unidad, pedido.factor, pedido.cantidad_en_opus) == (
        D("150"),
        "kilo",
        D("0.02"),
        D("3"),
    )


def test_las_compras_previas_usan_la_unidad_que_aplica_y_no_la_de_otra_clave(d):
    g = d.g
    compra = {
        "clave": "MAT-CEM",
        "cantidad": 250,
        "precio": 4.1,
        "fecha": datetime.date(2026, 8, 14),
        "proveedor": "Materiales del Valle",
        "referencia": "F-1234",
    }

    # La lata es de la arena: para el cemento sería una unidad nueva, que pide su factor.
    with pytest.raises(previas.CompraRechazada) as rechazo:
        previas.guardar(g.compras, g.obra, {**compra, "unidad": "lata"})
    assert [e.mensaje for e in rechazo.value.errores] == [
        "«lata» es una unidad nueva para MAT-CEM: falta su factor a bulto."
    ]
    # El kilo, de Fresnos, ya le aplica: sin factor, con el suyo.
    guardada = previas.guardar(g.compras, g.obra, {**compra, "unidad": "kilo"})
    assert (guardada.unidad, guardada.factor, guardada.unidad_de_compra) == (
        "kilo",
        D("0.02"),
        d.kilo,
    )

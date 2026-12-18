"""El cuadre, los pagos y la factura al ligarla cuentan el ajuste de IVA (spec #681, ticket #685).

La cifra «Pedido» del cuadre es el total con el ajuste que vale hoy (`Pedido.total`); «Recibido»
lleva el ajuste en proporción al IVA calculado de lo recibido neto (lo recibido menos lo devuelto al
proveedor), sin tope. El saldo por pagar, la lista de pagos y la factura propuesta al ligar leen
`Pedido.total`.

El caso base, el del ticket #682 (`test_ajuste_de_iva`): el pedido a Cemex con cemento (4 bultos
en Muros E1 y 6 en Muros E2, a 195, al 16 %) y arena (0.8 m3 en Muros E1, a 380, al 0 %), con
ajuste +12.50. Importes 780.00, 1,170.00 y 304.00 (2,254.00); IVA calculado 124.80, 187.20 y 0.00
(312.00); total 2,578.50. Cemex lleva el RFC del emisor de los XML de `compras.tests.cfdis` y la
empresa el del receptor, para ligarle facturas.
"""

from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from compras import cuadre, devoluciones, empresas, facturas, pagos, recepciones
from compras.models import Pedido
from compras.tests import test_ajuste_de_iva as base
from compras.tests.cfdis import EMISOR, RECEPTOR, factura_por
from compras.tests.utiles import requisitar
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

g, almacenista, foto = base.g, base.almacenista, base.foto
FACTURADO_SOBRE_PEDIDO = cuadre.TipoDeDiferencia.FACTURADO_SOBRE_PEDIDO


@pytest.fixture
def admin(g):
    return crear_administrador()


@pytest.fixture
def cemex(admin, robledo, g):
    """La emisora de los XML de prueba: proveedor validado, con un pedido emitido de Robledo."""
    return proveedor_validado(robledo, EMISOR, "Cemex", quien=admin, obra=g.obra)


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(admin, "Constructora Robledo SA de CV", clave="CA", rfc=RECEPTOR)


@pytest.fixture
def contabilidad(g):
    usuario = crear_usuario("contabilidad")
    asignar(usuario, "contabilidad", g.obra)
    return usuario


@pytest.fixture
def pedido(g, cemex, robledo):
    """El del caso base, con ajuste +12.50."""
    base._caso_base(g, cemex)
    return base._pedir(g, cemex, robledo, "12.50")


def _renglones(g, pedido):
    """Sus renglones: cemento en Muros E1, cemento en Muros E2 y arena en Muros E1."""
    return (
        base._renglon(g, pedido, "MAT-CEM", 1),
        base._renglon(g, pedido, "MAT-CEM", 2),
        base._renglon(g, pedido, "MAT-ARE", 1),
    )


def _recibir(almacenista, foto, pedido, llegan):
    return recepciones.recibir(almacenista, pedido, llegan, ficha_de_la_foto=foto(pedido))


def _todo(pedido):
    return {r: r.cantidad for r in pedido.renglones.all()}


def _cifras(pedido):
    del_pedido = cuadre.de(pedido)
    return del_pedido.pedido, del_pedido.recibido


def _ligar(g, admin, pedido, subtotal, iva):
    (resultado,) = facturas.subir(admin, [("1.xml", factura_por(1, subtotal, iva))])
    assert resultado.que_paso == facturas.QuePaso.NUEVA, resultado
    facturas.ligar(g.compras, resultado.comprobante, pedido)


def _pagar(contabilidad, pedido, monto):
    pagos.registrar(
        contabilidad, pedido, fecha=timezone.localdate(), monto=D(monto), referencia="SPEI"
    )


# Lo pedido del cuadre lleva el ajuste, y lo recibido lo lleva en proporción.


def test_sin_nada_recibido_lo_pedido_lleva_el_ajuste_de_iva_y_lo_recibido_es_cero(pedido):
    # Sin el ajuste, lo pedido sería 2,566.00.
    assert _cifras(pedido) == (D("2578.50"), D("0.00"))


def test_lo_recibido_lleva_el_ajuste_de_iva_en_proporcion_a_su_iva_calculado(
    g, pedido, almacenista, foto
):
    e1, _, arena = _renglones(g, pedido)

    _recibir(almacenista, foto, pedido, {e1: D("4"), arena: D("0.8")})

    # 904.80 + 304.00 = 1,208.80, más 12.50 × 124.80 ÷ 312.00 = 5.00. Con el ajuste completo,
    # 1,221.30; contra el importe sin IVA (12.50 × 1,084 ÷ 2,254 = 6.01), 1,214.81.
    assert _cifras(pedido) == (D("2578.50"), D("1213.80"))


def test_recibido_completo_cuadra_con_lo_pedido(g, pedido, almacenista, foto):
    _recibir(almacenista, foto, pedido, _todo(pedido))

    assert _cifras(pedido) == (D("2578.50"), D("2578.50"))


def test_tras_cerrar_con_faltante_el_de_e2_lo_pedido_y_lo_recibido_cuadran(
    g, pedido, almacenista, foto
):
    e1, _, arena = _renglones(g, pedido)
    _recibir(almacenista, foto, pedido, {e1: D("4"), arena: D("0.8")})

    recepciones.cerrar_con_faltante(g.compras, pedido)

    assert _cifras(pedido) == (D("1213.80"), D("1213.80"))


# Lo recibido de más y lo devuelto mueven el ajuste en la misma proporción.


def test_lo_recibido_de_mas_lleva_mas_que_el_ajuste_de_iva_completo(g, pedido, almacenista, foto):
    e1, e2, arena = _renglones(g, pedido)

    _recibir(almacenista, foto, pedido, {e1: D("4"), e2: D("7"), arena: D("0.8")})

    # 904.80 + 1,583.40 + 304.00 = 2,792.20; IVA calculado 124.80 + 218.40 = 343.20, que lleva
    # 12.50 × 343.20 ÷ 312.00 = 13.75. Con tope en el ajuste completo, 2,804.70.
    assert _cifras(pedido) == (D("2578.50"), D("2805.95"))


def test_lo_devuelto_al_proveedor_baja_el_ajuste_de_iva_de_lo_recibido(
    g, pedido, almacenista, foto
):
    _, e2, _ = _renglones(g, pedido)
    recepcion = _recibir(almacenista, foto, pedido, _todo(pedido))
    assert _cifras(pedido) == (D("2578.50"), D("2578.50"))
    (recibidos_de_e2,) = recepcion.renglones.filter(renglon=e2)

    devoluciones.devolver(almacenista, recepcion, {recibidos_de_e2: D("6")}, motivo="Rotos")

    assert _cifras(pedido) == (D("1213.80"), D("1213.80"))


def test_el_cuadre_de_varios_con_ajuste_de_iva_sigue_en_un_numero_fijo_de_consultas(
    g, cemex, robledo, pedido, almacenista, foto
):
    elegidos = [pedido]
    e1, _, arena = _renglones(g, pedido)
    _recibir(almacenista, foto, pedido, {e1: D("4"), arena: D("0.8")})

    def agregar(cuantos):
        for _ in range(cuantos):
            requisitar(g, (g.muros(1), "MAT-CEM", "4"), (g.muros(2), "MAT-CEM", "6"))
            requisitar(g, (g.muros(1), "MAT-ARE", "0.8"))
            elegidos.append(base._pedir(g, cemex, robledo, "12.50"))

    def consultas():
        with CaptureQueriesContext(connection) as hechas:
            cuadres = cuadre.de_varios(elegidos)
        # Control: cada uno con su ajuste, y el primero con lo recibido en proporción.
        assert [(c.pedido, c.recibido) for c in cuadres.values()] == [
            (D("2578.50"), D("1213.80"))
        ] + [(D("2578.50"), D("0.00"))] * (len(elegidos) - 1)
        return len(hechas)

    agregar(1)
    con_2 = consultas()
    agregar(3)

    assert consultas() == con_2


def test_el_cuadre_no_vuelve_a_leer_el_pedido_ni_los_renglones_que_ya_trae(pedido):
    con_renglones = Pedido.objects.prefetch_related("renglones").get(pk=pedido.pk)

    with CaptureQueriesContext(connection) as hechas:
        del_pedido = cuadre.de(con_renglones)

    assert (del_pedido.pedido, del_pedido.recibido) == (D("2578.50"), D("0.00"))
    tablas = ('FROM "compras_pedido"', 'FROM "compras_renglondepedido"')
    assert [c["sql"] for c in hechas if any(t in c["sql"] for t in tablas)] == []


# El saldo por pagar es el total con el ajuste menos lo pagado.


def test_el_saldo_por_pagar_y_la_lista_de_pagos_llevan_el_ajuste_de_iva(g, pedido, contabilidad):
    _pagar(contabilidad, pedido, "1000.00")

    assert pagos.saldo_por_pagar(pedido) == D("1578.50")
    assert [(c.pedido, c.total, c.pagado, c.saldo) for c in pagos.cuenta(g.obra)] == [
        (pedido, D("2578.50"), D("1000.00"), D("1578.50"))
    ]


def test_tras_cerrar_con_faltante_el_de_e2_el_saldo_baja_con_el_ajuste_de_iva(
    g, pedido, contabilidad, almacenista, foto
):
    e1, _, arena = _renglones(g, pedido)
    _pagar(contabilidad, pedido, "1000.00")
    _recibir(almacenista, foto, pedido, {e1: D("4"), arena: D("0.8")})

    recepciones.cerrar_con_faltante(g.compras, pedido)

    # 1,213.80 - 1,000.00. Con el ajuste completo, 221.30; sin ajuste, 208.80.
    assert pagos.saldo_por_pagar(pedido) == D("213.80")


# La factura se compara con el total con el ajuste.


@pytest.mark.parametrize(
    ("subtotal", "iva", "cercania"),
    [
        ("2254.00", "324.00", D("0.50")),  # 2,578.00
        ("2254.00", "312.00", D("12.50")),  # 2,566.00, sin el ajuste
    ],
)
def test_al_ligar_la_factura_se_compara_con_el_total_con_el_ajuste_de_iva(
    g, admin, pedido, archivos_en_memoria, subtotal, iva, cercania
):
    """El total que se propone y la cercanía que ordena las facturas por ligar del pedido
    (`facturas.cercanias`) llevan el ajuste de IVA."""
    (resultado,) = facturas.subir(admin, [("1.xml", factura_por(1, subtotal, iva))])
    factura = resultado.comprobante

    (propuesto,) = facturas.propuestos(g.compras, factura).pedidos

    assert (propuesto.pedido, propuesto.total) == (pedido, D("2578.50"))
    assert facturas.cercanias(pedido, [factura]) == {factura.pk: cercania}


@pytest.mark.parametrize(
    ("iva", "marca"),
    [
        ("325.50", []),  # 2,579.50: un peso sobre lo pedido
        ("325.51", [(FACTURADO_SOBRE_PEDIDO, D("1.01"))]),  # 2,579.51
    ],
)
def test_lo_facturado_sobre_lo_pedido_se_mide_contra_el_total_con_el_ajuste_de_iva(
    g, admin, pedido, archivos_en_memoria, iva, marca
):
    _ligar(g, admin, pedido, "2254.00", iva)

    diferencias = cuadre.de(pedido).diferencias

    # Nada recibido: lo facturado sobre lo recibido se marca siempre; es el control.
    assert [d.tipo for d in diferencias][-1] == cuadre.TipoDeDiferencia.FACTURADO_SOBRE_RECIBIDO
    assert [(d.tipo, d.monto) for d in diferencias if d.tipo == FACTURADO_SOBRE_PEDIDO] == marca

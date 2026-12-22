"""Cómo quedaría el pedido (#131): lo facturado y la falta por facturar con un conjunto supuesto
de ligadas, las de hoy más unas facturas o menos una, y los egresos que cambian, por la interfaz de
`compras.cuadre`, como en `test_cuadre.py`.

Los datos comunes del ticket, todo al 16 % de IVA. Constructora Ejemplar (CEJ, EJE000101AA1), con
las obras Sur y Norte, y el proveedor validado Materiales Prueba (MPR000202BB2). Cada comprobante
lleva el UUID «00000000-0000-4000-8000-00000000» con los cuatro dígitos de su folio.

| PE-412 | Sur, $23,200.00 ($20,000.00 + $3,200.00). Ligadas: BV-1301 $8,120.00 ($7,000.00 +     |
|        | $1,120.00), BV-1302 $5,800.00 y BV-1303 $2,320.00, cancelada en el SAT. NC-7           |
|        | -$1,160.00 acredita a BV-1301 y resta; NC-22 -$232.00 acredita solo a BV-1303 y no    |
|        | resta. Hoy: facturado $12,760.00 y falta $10,440.00                                    |
| PE-418 | Norte, $5,800.00, con BV-1290 ligada, de $2,320.00                                     |
| PE-415 | Sur, $20,000.00 ($17,241.38 + $2,758.62), sin ligadas                                  |

Por ligar: BV-1310 $11,600.00 (NC-12 -$1,160.00 la acredita); BV-1311 $10,000.00 + $1,600.00 con
$400.00 retenidos (total $11,200.00); BV-1312 $3,480.00 (NC-17 -$580.00 acredita a BV-1302 y a
ella); BV-1313 $4,640.00 (NC-13 -$464.00, cancelado en el SAT); BV-1314 $2,320.00 (NC-14 de
50.00 USD); BV-1315 $6,960.00 (NC-15 -$1,160.00; NC-16 -$580.00 sustituye a NC-15 y también la
acredita); BV-1316 de 500.00 USD; BV-1317 $1,160.00 (NC-18 -$116.00 acredita también a BV-1290);
BV-1319 $2,320.00 (NC-23 -$232.00 acredita también a una factura sin subir). De PE-415: BV-1320 (A)
$11,600.00, BV-1321 (B) $8,400.00 y BV-1322 (C) $2,900.00; NC-9 -$1,160.00 acredita a A y B, y
NC-10 -$348.00 a A, B y C.
"""

from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from cfdi.estatus import CANCELADO, NO_ENCONTRADO
from compras import cuadre, empresas, facturas, pedidos, por_pagar, requisiciones
from compras.models import Comprobante, EstadoDePedido, Pedido, SituacionDeLaFactura
from compras.tests.cfdis import EMISOR, RECEPTOR, egreso_por, factura_por, uuid_de_la_factura
from compras.tests.cfdis import uuid_del_egreso as uuid_del_egreso_de_prueba
from compras.tests.utiles import Arboleda, arboleda
from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

EJEMPLAR = "EJE000101AA1"
MATERIALES_PRUEBA = "MPR000202BB2"
NO_SE_HA_SUBIDO = 1318  # el folio de la otra factura que acredita NC-23

ESTA_CANCELADO = "no resta: está cancelado"
NO_ES_EN_PESOS = "no resta: no es en pesos"
LO_SUSTITUYE = "no resta: lo sustituye otro egreso"


def _uuid(folio: int) -> str:
    return f"00000000-0000-4000-8000-{folio:012d}"


def _de_materiales_prueba(contenido: bytes, uuid: str, folio: int) -> bytes:
    """El XML de `compras.tests.cfdis` de Materiales Prueba a Constructora Ejemplar, con el UUID
    de su folio."""
    for antes, despues in (
        (uuid.lower(), _uuid(folio)),
        (f'Rfc="{EMISOR}"', f'Rfc="{MATERIALES_PRUEBA}"'),
        (f'Rfc="{RECEPTOR}"', f'Rfc="{EJEMPLAR}"'),
    ):
        assert antes.encode() in contenido, antes
        contenido = contenido.replace(antes.encode(), despues.encode())
    return contenido


def _bv(folio: int, subtotal: str, iva: str, **opciones) -> bytes:
    """La factura BV-`folio` (sin descuento: su importe con IVA es `subtotal` + `iva`)."""
    contenido = factura_por(folio, subtotal, iva, **opciones).replace(b'Serie="A"', b'Serie="BV-"')
    return _de_materiales_prueba(contenido, uuid_de_la_factura(folio), folio)


def _nc(folio: int, subtotal: str, iva: str, *acredita: int, sustituye: int = 0, **opciones):
    """El egreso NC-`folio` que acredita (01) las facturas con esos folios y, con `sustituye`,
    sustituye (04) al egreso con ese folio."""
    relaciona = (("04", _uuid(sustituye)),) if sustituye else ()
    relaciona += tuple(("01", _uuid(f)) for f in acredita)
    contenido = egreso_por(folio, subtotal, iva, relaciona, **opciones)
    contenido = contenido.replace(b' Folio="', b' Serie="NC-" Folio="', 1)
    return _de_materiales_prueba(contenido, uuid_del_egreso_de_prueba(folio), folio)


def _pedido(g: Arboleda, proveedor, empresa, precio: str) -> Pedido:
    """Un pedido emitido de un bulto de cemento a `precio`, más IVA de 16 %."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("1"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        proveedor,
        empresa,
        [pedidos.Renglon(requisicion.renglones.get(), D("1"), D(precio))],
    )
    assert pedido.estado == EstadoDePedido.EMITIDO
    return pedido


def _subir(admin, *contenidos: bytes) -> list[Comprobante]:
    """Los sube en este orden, de a lo más `facturas.COMPROBANTES_POR_SUBIDA` por subida."""
    subidos = []
    tope = facturas.COMPROBANTES_POR_SUBIDA
    for desde in range(0, len(contenidos), tope):
        lote = contenidos[desde : desde + tope]
        resultados = facturas.subir(admin, [(f"{i}.xml", c) for i, c in enumerate(lote)])
        for resultado in resultados:
            assert resultado.que_paso == facturas.QuePaso.NUEVA, resultado
        subidos += [r.comprobante for r in resultados]
    return subidos


def _en_el_sat_cancelado(comprobante: Comprobante) -> None:
    _en_el_sat(comprobante, CANCELADO)


def _en_el_sat(comprobante: Comprobante, estado: str) -> None:
    """El SAT reporta así al comprobante, ya consultado."""
    Comprobante.objects.filter(pk=comprobante.pk).update(
        estado=estado, consultado_en=timezone.now()
    )


@dataclass
class Datos:
    admin: object
    sur: Arboleda
    norte: Arboleda
    ejemplar: object
    proveedor: object
    pe412: Pedido
    pe415: Pedido
    pe418: Pedido
    bv: dict[int, Comprobante]  # las facturas, por su folio
    nc: dict[int, Comprobante]  # los egresos, por su folio


@pytest.fixture
def d(archivos_en_memoria) -> Datos:
    admin = crear_administrador()
    ejemplar = empresas.dar_de_alta(admin, "Constructora Ejemplar", clave="CEJ", rfc=EJEMPLAR)
    sur = arboleda(obra="Sur")
    norte = arboleda(obra="Norte", sufijo="-norte")
    proveedor = proveedor_validado(
        ejemplar, MATERIALES_PRUEBA, "Materiales Prueba", quien=admin, obra=sur.obra
    )
    pe412 = _pedido(sur, proveedor, ejemplar, "20000.00")
    pe415 = _pedido(sur, proveedor, ejemplar, "17241.38")
    pe418 = _pedido(norte, proveedor, ejemplar, "5000.00")
    subidos = _subir(
        admin,
        _bv(1290, "2000.00", "320.00"),
        _bv(1301, "7000.00", "1120.00"),
        _bv(1302, "5000.00", "800.00"),
        _bv(1303, "2000.00", "320.00"),
        _bv(1310, "10000.00", "1600.00"),
        _bv(1311, "10000.00", "1600.00", retenido="400.00"),
        _bv(1312, "3000.00", "480.00"),
        _bv(1313, "4000.00", "640.00"),
        _bv(1314, "2000.00", "320.00"),
        _bv(1315, "6000.00", "960.00"),
        _bv(1316, "431.03", "68.97", moneda="USD"),
        _bv(1317, "1000.00", "160.00"),
        _bv(1319, "2000.00", "320.00"),
        _bv(1320, "10000.00", "1600.00"),
        _bv(1321, "7241.38", "1158.62"),
        _bv(1322, "2500.00", "400.00"),
        _nc(7, "1000.00", "160.00", 1301),
        _nc(9, "1000.00", "160.00", 1320, 1321),
        _nc(10, "300.00", "48.00", 1320, 1321, 1322),
        _nc(12, "1000.00", "160.00", 1310),
        _nc(13, "400.00", "64.00", 1313),
        _nc(14, "43.10", "6.90", 1314, moneda="USD"),
        _nc(15, "1000.00", "160.00", 1315),
        _nc(16, "500.00", "80.00", 1315, sustituye=15),
        _nc(17, "500.00", "80.00", 1302, 1312),
        _nc(18, "100.00", "16.00", 1317, 1290),
        _nc(22, "200.00", "32.00", 1303),
        _nc(23, "200.00", "32.00", 1319, NO_SE_HA_SUBIDO),
    )
    bv = {int(c.folio): c for c in subidos if c.serie == "BV-"}
    nc = {int(c.folio): c for c in subidos if c.serie == "NC-"}
    for folio in (1301, 1302, 1303):
        facturas.ligar(sur.compras, bv[folio], pe412)
    facturas.ligar(norte.compras, bv[1290], pe418)
    _en_el_sat_cancelado(bv[1303])
    _en_el_sat_cancelado(nc[13])
    for comprobante in subidos:
        comprobante.refresh_from_db()
    return Datos(admin, sur, norte, ejemplar, proveedor, pe412, pe415, pe418, bv, nc)


def _como(pedido, mas=(), menos=()) -> cuadre.ComoQuedaria:
    return cuadre.como_quedaria(pedido, mas=mas, menos=menos)


def _cifras(como: cuadre.ComoQuedaria) -> tuple[D, D]:
    return como.facturado, como.falta_por_facturar


def _egresos(cambios: list[cuadre.EgresoQueCambia]) -> list[tuple[str, D]]:
    return [(c.egreso.folio_mostrado, c.importe) for c in cambios]


def _con_motivo(cambios: list[cuadre.EgresoQueCambia]) -> list[tuple[str, str]]:
    return [(c.egreso.folio_mostrado, c.no_resta.label) for c in cambios]


def _les_faltan(cambios: list[cuadre.EgresoQueCambia]) -> list[tuple[str, list[str]]]:
    return [(c.egreso.folio_mostrado, [f.folio_mostrado for f in c.le_faltan]) for c in cambios]


def _de(d: Datos, *folios: int) -> list[Comprobante]:
    return [d.bv[f] for f in folios]


# Con unas facturas más.


def test_sin_facturas_de_mas_da_lo_mismo_que_su_cuadre_de_hoy(d):
    como = _como(d.pe412)
    hoy = cuadre.de(d.pe412)

    assert _cifras(como) == (D("12760.00"), D("10440.00"))
    assert (hoy.facturado, hoy.falta_por_facturar) == (D("12760.00"), D("10440.00"))
    assert (como.empiezan_a_restar, como.dejan_de_restar, como.no_empiezan, como.incompletos) == (
        [],
        [],
        [],
        [],
    )


@pytest.mark.parametrize(
    "folios, facturado, falta, empiezan",
    [
        ((1310,), "23200.00", "0.00", [("NC-12", D("-1160.00"))]),
        # El importe con IVA, $11,600.00, y no el total de $11,200.00, que daría -$760.00.
        ((1311,), "24360.00", "-1160.00", []),
        ((1316,), "12760.00", "10440.00", []),  # en USD: no suma
        ((1310, 1312), "26100.00", "-2900.00", [("NC-12", D("-1160.00")), ("NC-17", D("-580.00"))]),
        ((1310, 1316), "23200.00", "0.00", [("NC-12", D("-1160.00"))]),
    ],
)
def test_con_unas_facturas_mas_da_lo_facturado_la_falta_y_los_egresos_que_empezarian_a_restar(
    d, folios, facturado, falta, empiezan
):
    como = _como(d.pe412, mas=_de(d, *folios))

    assert _cifras(como) == (D(facturado), D(falta))
    assert _egresos(como.empiezan_a_restar) == empiezan
    assert (como.dejan_de_restar, como.no_empiezan, como.incompletos) == ([], [], [])


# La que el SAT no encuentra no cuenta, ni de más ni ligada (ADR 0035).


def test_la_de_mas_que_el_sat_no_encuentra_no_sube_lo_facturado(d):
    _en_el_sat(d.bv[1311], NO_ENCONTRADO)

    como = _como(d.pe412, mas=_de(d, 1311))

    assert _cifras(como) == (D("12760.00"), D("10440.00"))  # como hoy: no cuenta
    # Control: otra de más, que el SAT sí encuentra, cuenta.
    assert _cifras(_como(d.pe412, mas=_de(d, 1311, 1310))) == (D("23200.00"), D("0.00"))


def test_la_ligada_que_el_sat_no_encuentra_no_cuenta_y_su_egreso_no_resta(d):
    _en_el_sat(d.bv[1301], NO_ENCONTRADO)  # $8,120.00, con NC-7 de $1,160.00

    como = _como(d.pe412)

    # 12,760.00 - 8,120.00 + 1,160.00: como en su cuadre de hoy.
    assert _cifras(como) == (D("5800.00"), D("17400.00"))
    assert cuadre.de(d.pe412).facturado == D("5800.00")
    assert (como.empiezan_a_restar, como.dejan_de_restar) == ([], [])


# Un egreso que acredita a varias facturas.


@pytest.mark.parametrize(
    "folios, facturado, falta, empiezan, incompletos",
    [
        (
            (1320,),
            "11600.00",
            "8400.00",
            [],
            [("NC-9", ["BV-1321"]), ("NC-10", ["BV-1321", "BV-1322"])],
        ),
        (
            (1321,),
            "8400.00",
            "11600.00",
            [],
            [("NC-9", ["BV-1320"]), ("NC-10", ["BV-1320", "BV-1322"])],
        ),
        ((1320, 1321), "18840.00", "1160.00", [("NC-9", D("-1160.00"))], [("NC-10", ["BV-1322"])]),
        (
            (1320, 1321, 1322),
            "21392.00",
            "-1392.00",
            [("NC-9", D("-1160.00")), ("NC-10", D("-348.00"))],
            [],
        ),
    ],
)
def test_el_egreso_de_varias_facturas_resta_solo_con_todas_y_dice_cuales_le_faltan(
    d, folios, facturado, falta, empiezan, incompletos
):
    como = _como(d.pe415, mas=_de(d, *folios))

    assert _cifras(como) == (D(facturado), D(falta))
    assert _egresos(como.empiezan_a_restar) == empiezan
    assert _les_faltan(como.incompletos) == incompletos


def test_el_egreso_de_una_ligada_y_una_supuesta_empezaria_a_restar(d):
    como = _como(d.pe412, mas=_de(d, 1312))

    assert _cifras(como) == (D("15660.00"), D("7540.00"))
    # Su otra factura, BV-1302, ya está ligada a PE-412.
    assert _egresos(como.empiezan_a_restar) == [("NC-17", D("-580.00"))]
    assert como.incompletos == []
    # En el cuadre de hoy no resta; NC-7 sí (el control).
    hoy = [e.folio_mostrado for e in cuadre.de(d.pe412).egresos_que_restan]
    assert hoy == ["NC-7"]


def test_el_egreso_con_otra_factura_ligada_a_otro_pedido_no_resta_ni_le_falta_nada(d):
    como = _como(d.pe412, mas=_de(d, 1317))

    assert _cifras(como) == (D("13920.00"), D("9280.00"))
    # BV-1290 está ligada a PE-418: ligar nada más lo haría restar de PE-412.
    assert (como.empiezan_a_restar, como.no_empiezan, como.incompletos) == ([], [], [])


def test_el_egreso_con_otra_factura_sin_subir_no_resta_ni_le_falta_nada(d):
    como = _como(d.pe412, mas=_de(d, 1319))

    # No resta sus $232.00 (daría $14,848.00).
    assert _cifras(como) == (D("15080.00"), D("8120.00"))
    assert (como.empiezan_a_restar, como.no_empiezan, como.incompletos) == ([], [], [])


def test_al_egreso_de_varias_le_faltan_solo_si_las_que_faltan_se_ligarian_a_este_pedido(d):
    """El control de los dos de arriba: con BV-1320, a NC-9 sí le falta BV-1321; si BV-1321 se
    liga a PE-418, ya no."""
    assert _les_faltan(_como(d.pe415, mas=_de(d, 1320)).incompletos)[0] == ("NC-9", ["BV-1321"])

    facturas.ligar(d.sur.compras, d.bv[1321], d.pe412)

    assert _como(d.pe415, mas=_de(d, 1320)).incompletos == []


def test_al_egreso_de_varias_no_le_falta_la_que_el_sat_cancelo(d):
    """Una cancelada ya no se liga: con BV-1320, NC-9 no «empezaría a restar si se liga también
    BV-1321» si el SAT canceló BV-1321. A NC-10 le faltaría además BV-1322, que sigue vigente."""
    antes = _les_faltan(_como(d.pe415, mas=_de(d, 1320)).incompletos)
    assert antes == [("NC-9", ["BV-1321"]), ("NC-10", ["BV-1321", "BV-1322"])]  # control

    _en_el_sat_cancelado(d.bv[1321])

    como = _como(d.pe415, mas=_de(d, 1320))
    assert como.incompletos == []
    assert (como.empiezan_a_restar, como.no_empiezan) == ([], [])
    assert _cifras(como) == (D("11600.00"), D("8400.00"))


# Un egreso con un motivo para no restar.


@pytest.mark.parametrize(
    "folio, facturado, falta, empiezan, no_empiezan",
    [
        # No resta sus $464.00.
        (1313, "17400.00", "5800.00", [], [("NC-13", ESTA_CANCELADO)]),
        (1314, "15080.00", "8120.00", [], [("NC-14", NO_ES_EN_PESOS)]),
        # Ni -$1,160.00 ni los dos (-$1,740.00): solo NC-16.
        (1315, "19140.00", "4060.00", [("NC-16", D("-580.00"))], [("NC-15", LO_SUSTITUYE)]),
    ],
)
def test_el_egreso_con_un_motivo_para_no_restar_no_empieza_y_sale_con_su_motivo(
    d, folio, facturado, falta, empiezan, no_empiezan
):
    como = _como(d.pe412, mas=_de(d, folio))

    assert _cifras(como) == (D(facturado), D(falta))
    assert _egresos(como.empiezan_a_restar) == empiezan
    assert _con_motivo(como.no_empiezan) == no_empiezan
    assert como.incompletos == []


def test_el_egreso_que_acredita_solo_una_supuesta_que_ya_no_cuenta_sale_con_su_motivo(d):
    """La regla del cuadre aplicada al conjunto supuesto: si el SAT cancela BV-1310, ya no suma, y
    NC-12, que solo la acredita, no resta (como NC-22 con BV-1303 en el cuadre de hoy)."""
    _en_el_sat_cancelado(d.bv[1310])
    d.bv[1310].refresh_from_db()

    como = _como(d.pe412, mas=_de(d, 1310))

    assert _cifras(como) == (D("12760.00"), D("10440.00"))
    assert como.empiezan_a_restar == []
    assert _con_motivo(como.no_empiezan) == [
        ("NC-12", "no resta: acredita facturas que ya no cuentan")
    ]


def test_el_egreso_que_hoy_ya_no_resta_no_sale_entre_los_que_no_empiezan(d):
    """NC-22 acredita solo a BV-1303, la cancelada: ya es de PE-412 y no resta. Con BV-1313, NC-13
    sí sale (el control)."""
    como = _como(d.pe412, mas=_de(d, 1313))

    assert [c.egreso.folio_mostrado for c in como.no_empiezan] == ["NC-13"]


# Sin una ligada.


@pytest.mark.parametrize(
    "folio, facturado, falta, dejan",
    [
        (1301, "5800.00", "17400.00", [("NC-7", D("-1160.00"))]),
        # NC-7 sigue restando; NC-17, que también acredita a BV-1302, hoy no resta.
        (1302, "6960.00", "16240.00", []),
        # La cancelada: NC-22, que la acredita, ya no restaba.
        (1303, "12760.00", "10440.00", []),
    ],
)
def test_sin_una_ligada_da_lo_facturado_la_falta_y_los_egresos_que_dejarian_de_restar(
    d, folio, facturado, falta, dejan
):
    como = _como(d.pe412, menos=_de(d, folio))

    assert _cifras(como) == (D(facturado), D(falta))
    assert _egresos(como.dejan_de_restar) == dejan
    assert (como.empiezan_a_restar, como.no_empiezan, como.incompletos) == ([], [], [])


# La forma por lotes.


def test_la_forma_por_lotes_da_en_una_llamada_lo_mismo_que_cada_caso_solo(d):
    solas = [cuadre.Supuesto(d.pe412, mas=[d.bv[f]]) for f in range(1310, 1318)]
    marcadas = cuadre.Supuesto(d.pe412, mas=_de(d, 1310, 1312))
    sin_bv_1301 = cuadre.Supuesto(d.pe412, menos=[d.bv[1301]])
    supuestos = [*solas, marcadas, sin_bv_1301]

    en_lote = cuadre.como_quedarian(supuestos)

    for supuesto in supuestos:
        assert en_lote[supuesto] == _como(d.pe412, mas=supuesto.mas, menos=supuesto.menos)
    assert en_lote[solas[0]].falta_por_facturar == D("0.00")
    assert _egresos(en_lote[solas[0]].empiezan_a_restar) == [("NC-12", D("-1160.00"))]
    assert en_lote[marcadas].falta_por_facturar == D("-2900.00")
    assert en_lote[sin_bv_1301].falta_por_facturar == D("17400.00")
    # De BV-1310 a BV-1317.
    faltas = ["0.00", "-1160.00", "7540.00", "5800.00", "8120.00", "4060.00", "10440.00", "9280.00"]
    assert [en_lote[s].falta_por_facturar for s in solas] == [D(f) for f in faltas]


def test_la_forma_por_lotes_con_dos_pedidos_da_a_cada_uno_sus_cifras(d):
    a_pe412 = cuadre.Supuesto(d.pe412, mas=[d.bv[1310]])
    a_pe415 = cuadre.Supuesto(d.pe415, mas=[d.bv[1320]])
    marcadas = cuadre.Supuesto(d.pe415, mas=_de(d, 1320, 1321))
    sin_bv_1301 = cuadre.Supuesto(d.pe412, menos=[d.bv[1301]])

    en_lote = cuadre.como_quedarian([a_pe412, a_pe415, marcadas, sin_bv_1301])

    assert {s: _cifras(c) for s, c in en_lote.items()} == {
        a_pe412: (D("23200.00"), D("0.00")),
        a_pe415: (D("11600.00"), D("8400.00")),
        marcadas: (D("18840.00"), D("1160.00")),
        sin_bv_1301: (D("5800.00"), D("17400.00")),
    }
    assert _les_faltan(en_lote[a_pe415].incompletos)[0] == ("NC-9", ["BV-1321"])


def _candidatas(d: Datos, cuantas: int) -> list[Comprobante]:
    """`cuantas` facturas más por ligar, BV-2000 en adelante, de $1,160.00 cada una, cada una con
    su egreso (NC-3000 en adelante) de -$116.00; además NC-2900 acredita a las dos primeras, y
    NC-2902, de -$58.00, sustituye a NC-2901, de -$116.00, que acredita a la tercera."""
    xml = [_bv(2000 + i, "1000.00", "160.00") for i in range(cuantas)]
    xml += [_nc(3000 + i, "100.00", "16.00", 2000 + i) for i in range(cuantas)]
    xml += [
        _nc(2900, "100.00", "16.00", 2000, 2001),
        _nc(2901, "100.00", "16.00", 2002),
        _nc(2902, "50.00", "8.00", 2002, sustituye=2901),
    ]
    subidas = _subir(d.admin, *xml)
    return [c for c in subidas if c.serie == "BV-"]


def _supuestos(pedido, candidatas, sin):
    """Los tres casos: cada candidata sola, las tres primeras marcadas y el pedido sin `sin`."""
    return [
        *(cuadre.Supuesto(pedido, mas=[c]) for c in candidatas),
        cuadre.Supuesto(pedido, mas=candidatas[:3]),
        cuadre.Supuesto(pedido, menos=[sin]),
    ]


def _consultas(supuestos) -> tuple[int, dict]:
    with CaptureQueriesContext(connection) as consultas:
        resultado = cuadre.como_quedarian(supuestos)
    return len(consultas), resultado


def test_la_forma_por_lotes_con_10_y_con_60_candidatas_hace_las_mismas_consultas(d):
    candidatas = _candidatas(d, 60)
    sin_bv_1301 = d.bv[1301]

    con_10, de_10 = _consultas(
        _supuestos(Pedido.objects.get(pk=d.pe412.pk), candidatas[:10], sin_bv_1301)
    )
    con_60, de_60 = _consultas(
        _supuestos(Pedido.objects.get(pk=d.pe412.pk), candidatas, sin_bv_1301)
    )

    assert con_10 == con_60
    marcadas = cuadre.Supuesto(d.pe412, mas=candidatas[:3])
    # Las tres primeras, $3,480.00, con sus tres egresos (-$348.00), NC-2900 (-$116.00) y
    # NC-2902 (-$58.00), y sin NC-2901, el sustituido: $12,760.00 + $3,480.00 - $522.00.
    assert _cifras(de_60[marcadas]) == (D("15718.00"), D("7482.00"))
    assert _con_motivo(de_60[marcadas].no_empiezan) == [("NC-2901", LO_SUSTITUYE)]
    assert _cifras(de_10[cuadre.Supuesto(d.pe412, menos=[sin_bv_1301])]) == (
        D("5800.00"),
        D("17400.00"),
    )


def test_la_forma_por_lotes_con_1_y_con_30_pedidos_hace_las_mismas_consultas(d):
    candidatas = _candidatas(d, 3)
    # Los 29 al mismo proveedor se miden juntos contra el umbral (ADR 0036): se sube para que se
    # emitan al crearse.
    d.sur.obra.umbral_de_autorizacion = D("1000000.00")
    d.sur.obra.save()
    otros = [_pedido(d.sur, d.proveedor, d.ejemplar, "1000.00") for _ in range(29)]
    ligadas = _subir(d.admin, *(_bv(4000 + i, "100.00", "16.00") for i in range(29)))
    for pedido, ligada in zip(otros, ligadas, strict=True):
        facturas.ligar(d.sur.compras, ligada, pedido)
    _subir(d.admin, *(_nc(5000 + i, "10.00", "1.60", 4000 + i) for i in range(29)))

    def de_cada_uno(los_pedidos):
        frescos = list(Pedido.objects.filter(pk__in=[p.pk for p in los_pedidos]))
        return [cuadre.Supuesto(p, mas=[c]) for p in frescos for c in candidatas]

    con_1, _ = _consultas(de_cada_uno([d.pe412]))
    con_30, de_30 = _consultas(de_cada_uno([d.pe412, *otros]))

    assert con_1 == con_30
    # Cada otro pedido, de $1,160.00: su ligada de $116.00 menos su egreso de $11.60, y la
    # candidata de $1,160.00 menos el suyo de $116.00; NC-2900 aún no resta.
    otro = Pedido.objects.get(pk=otros[0].pk)
    assert _cifras(de_30[cuadre.Supuesto(otro, mas=[candidatas[0]])]) == (
        D("1148.40"),
        D("11.60"),
    )


# No escribe nada.


def test_no_escribe_nada_y_el_cuadre_de_hoy_no_cambia(d):
    por_pagar_antes = por_pagar.de(d.pe412).por_pagar
    cambios_antes = Cambio.objects.count()

    with CaptureQueriesContext(connection) as consultas:
        cuadre.como_quedarian(
            [
                cuadre.Supuesto(d.pe412, mas=[d.bv[1310]]),
                cuadre.Supuesto(d.pe412, menos=[d.bv[1301]]),
            ]
        )

    assert [q["sql"] for q in consultas if not q["sql"].lstrip().upper().startswith("SELECT")] == []
    hoy = cuadre.de(d.pe412)
    assert hoy.facturado == D("12760.00")
    assert [e.folio_mostrado for e in hoy.egresos_que_restan] == ["NC-7"]
    assert "NC-12" not in [e.folio_mostrado for e in hoy.egresos]
    d.bv[1310].refresh_from_db()
    d.bv[1301].refresh_from_db()
    assert (d.bv[1310].situacion, d.bv[1310].pedido) == (SituacionDeLaFactura.POR_LIGAR, None)
    assert (d.bv[1301].situacion, d.bv[1301].pedido) == (SituacionDeLaFactura.LIGADA, d.pe412)
    assert por_pagar.de(d.pe412).por_pagar == por_pagar_antes
    assert Cambio.objects.count() == cambios_antes

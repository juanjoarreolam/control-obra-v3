"""Lo por pagar en Pagos (#41): un renglón por cada factura con saldo y uno por lo por facturar
de cada pedido, de todas las obras donde el usuario abre Pagos; lo a favor, aparte; y los filtros
de empresa y de obra. La consulta recibe al usuario y el día.

Los datos están en `pagos.tests.casos`.
"""

import datetime
from collections import Counter
from decimal import Decimal as D

import pytest

from compras import por_pagar
from compras.models import EstadoDePedido
from pagos import lo_por_pagar, registrar_pago
from pagos.tests.casos import HOY, Casos
from tests.pagos_por_factura import marcados_en_registrar_pago

pytestmark = pytest.mark.django_db

CA1_F2 = ("CA-1", "F2", datetime.date(2026, 10, 20), D("2032.50"))
CA1_POR_FACTURAR = ("CA-1", "por facturar", None, D("3480.00"))
CI2_G1 = ("CI-2", "G1", datetime.date(2026, 10, 15), D("1740.00"))
CI1_POR_FACTURAR = ("CI-1", "por facturar", None, D("2320.00"))
CN1_POR_FACTURAR = ("CN-1", "por facturar", None, D("580.00"))
LOS_CINCO = [CA1_F2, CA1_POR_FACTURAR, CI2_G1, CI1_POR_FACTURAR, CN1_POR_FACTURAR]


@pytest.fixture
def c(archivos_en_memoria):
    return Casos(archivos_en_memoria)


def _renglones(lectura) -> list[tuple]:
    """Cada renglón: el folio de su pedido, el de su factura (o «por facturar»), la fecha de la
    factura y su saldo con IVA."""
    return [
        (r.pedido.folio, r.folio or "por facturar", r.fecha, r.saldo) for r in lectura.renglones
    ]


def _a_favor(lectura) -> list[tuple]:
    return [(a.pedido.folio, a.monto) for a in lectura.a_favor]


def _iguales(renglones: list[tuple], esperados: list[tuple]) -> bool:
    """Los mismos renglones, cada uno las mismas veces, sin importar el orden (el orden llega con
    las fechas, #44)."""
    return Counter(renglones) == Counter(esperados)


# Un renglón por factura con saldo y uno por lo por facturar de cada pedido.


def test_desde_cada_renglon_se_propone_su_saldo_y_no_el_por_pagar_de_todo_su_pedido(c, client):
    """«Registrar pago» trae marcado el documento del renglón (spec #172, ticket #178), solo él:
    CA-1 debe $5,512.50, pero desde F2 se proponen sus $2,032.50 y desde lo por facturar, sus
    $3,480.00."""
    client.force_login(c.contabilidad)
    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    propuestos = []
    for r in lectura.renglones:
        marcados = marcados_en_registrar_pago(client.get(r.para_registrar).text)
        assert list(marcados) == [registrar_pago.clave(r.documento)]
        (monto,) = marcados.values()
        propuestos.append((r.pedido.folio, r.folio or "por facturar", monto))
    assert _iguales(
        propuestos,
        [
            ("CA-1", "F2", "2032.50"),
            ("CA-1", "por facturar", "3480.00"),
            ("CI-2", "G1", "1740.00"),
            ("CI-1", "por facturar", "2320.00"),
            ("CN-1", "por facturar", "580.00"),
        ],
    )


def test_contabilidad_ve_los_cinco_renglones_de_las_dos_obras(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    assert _iguales(_renglones(lectura), LOS_CINCO)


def test_cada_renglon_dice_su_proveedor_su_empresa_y_su_obra(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    assert _iguales(
        [
            (r.pedido.folio, r.folio, r.proveedor.nombre, r.empresa.nombre, r.obra.nombre)
            for r in lectura.renglones
        ],
        [
            ("CA-1", "F2", "Materiales del Bosque", "Constructora Robledo", "Arboleda"),
            ("CA-1", "", "Materiales del Bosque", "Constructora Robledo", "Arboleda"),
            ("CI-2", "G1", "Materiales del Bosque", "Grupo CIMA", "Arboleda"),
            ("CI-1", "", "Materiales del Bosque", "Grupo CIMA", "Cumbres"),
            ("CN-1", "", "Materiales del Bosque", "Desarrollos Norte", "Cumbres"),
        ],
    )


def test_no_salen_las_facturas_pagadas(c):
    facturas = {r.factura for r in lo_por_pagar.de(c.contabilidad, HOY).renglones}

    assert c.f1 not in facturas
    assert c.s1 not in facturas
    assert {c.f2, c.g1} <= facturas  # control: las que tienen saldo sí


def test_no_sale_lo_por_facturar_en_cero(c):
    por_facturar = {
        r.pedido for r in lo_por_pagar.de(c.contabilidad, HOY).renglones if r.factura is None
    }

    assert c.ci2 not in por_facturar
    assert c.cs1 not in por_facturar
    assert por_facturar == {c.ca1, c.ci1, c.cn1}  # control


def test_no_sale_el_pedido_por_autorizar_sin_folio(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    assert c.ca8.numero is None
    assert c.ca8 not in {r.pedido for r in lectura.renglones}
    assert c.ca8 not in {a.pedido for a in lectura.a_favor}
    # Control: sin folio, lo pedido con IVA sí tendría algo por facturar.
    assert c.ca8.total == D("58000.00")


def test_los_dos_renglones_de_ca1_suman_su_por_pagar(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    de_ca1 = sum((r.saldo for r in lectura.renglones if r.pedido == c.ca1), D(0))
    assert de_ca1 == D("5512.50") == por_pagar.de(c.ca1).por_pagar


# Lo a favor sale aparte y no se descuenta de ningún renglón.


def test_lo_a_favor_sale_aparte_tambien_el_del_pedido_cancelado(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    assert _a_favor(lectura) == [("CA-5", D("1160.00")), ("CA-7", D("500.00"))]
    assert c.ca7.estado == EstadoDePedido.CANCELADO
    assert not {c.ca5, c.ca7} & {r.pedido for r in lectura.renglones}


def test_lo_a_favor_no_se_descuenta_de_los_renglones_de_ca1(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    assert [r for r in _renglones(lectura) if r[0] == "CA-1"] == [CA1_F2, CA1_POR_FACTURAR]
    assert sum(r.saldo for r in lectura.renglones if r.pedido == c.ca1) == D("5512.50")


# Los filtros de empresa y de obra.


def test_el_filtro_de_empresa_ofrece_las_que_tienen_algo_por_pagar_o_pagado(c):
    ofrecidas = set(lo_por_pagar.empresas(c.contabilidad))

    assert ofrecidas == {c.robledo, c.cima, c.sierra, c.norte}
    assert c.valle not in ofrecidas


def test_sierra_se_ofrece_aunque_no_tiene_nada_por_pagar_porque_tiene_pagado(c):
    assert c.sierra in lo_por_pagar.empresas(c.contabilidad)
    assert lo_por_pagar.de(c.contabilidad, HOY, empresa=c.sierra).renglones == []


def test_con_robledo_salen_los_dos_renglones_de_ca1_y_aparte_ca5_y_ca7(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY, empresa=c.robledo)

    assert _iguales(_renglones(lectura), [CA1_F2, CA1_POR_FACTURAR])
    assert _a_favor(lectura) == [("CA-5", D("1160.00")), ("CA-7", D("500.00"))]


def test_con_cima_salen_g1_y_lo_por_facturar_de_ci1(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY, empresa=c.cima)

    assert _iguales(_renglones(lectura), [CI2_G1, CI1_POR_FACTURAR])
    assert _a_favor(lectura) == []


def test_con_sierra_no_sale_ningun_renglon(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY, empresa=c.sierra)

    assert (lectura.renglones, lectura.a_favor) == ([], [])


def test_con_la_obra_cumbres_sale_lo_por_facturar_de_ci1_y_de_cn1(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY, obra=c.cumbres)

    assert _iguales(_renglones(lectura), [CI1_POR_FACTURAR, CN1_POR_FACTURAR])
    assert _a_favor(lectura) == []


def test_con_la_obra_arboleda_y_la_empresa_cima_sale_solo_g1(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY, empresa=c.cima, obra=c.arboleda)

    assert _renglones(lectura) == [CI2_G1]


def test_el_filtro_de_obra_le_ofrece_a_contabilidad_las_dos(c):
    assert list(lo_por_pagar.obras(c.contabilidad)) == [c.arboleda, c.cumbres]


# Una obra entra a Pagos si el usuario tiene ahí «Ver pagos» o «Registrar pagos», y ve costos.


def test_direccion_con_ver_pagos_y_ver_costos_en_las_dos_ve_los_cinco(c):
    assert _iguales(_renglones(lo_por_pagar.de(c.direccion, HOY)), LOS_CINCO)


def test_sin_ver_costos_en_cumbres_no_ve_sus_renglones(c):
    lectura = lo_por_pagar.de(c.repartido, HOY)

    assert _iguales(_renglones(lectura), [CA1_F2, CA1_POR_FACTURAR, CI2_G1])
    assert _a_favor(lectura) == [("CA-5", D("1160.00")), ("CA-7", D("500.00"))]


def test_sin_ver_costos_en_cumbres_el_filtro_de_obra_le_ofrece_solo_arboleda(c):
    assert list(lo_por_pagar.obras(c.repartido)) == [c.arboleda]


def test_sin_ver_costos_en_cumbres_no_se_le_ofrece_norte(c):
    ofrecidas = set(lo_por_pagar.empresas(c.repartido))

    assert ofrecidas == {c.robledo, c.cima, c.sierra}
    assert c.norte not in ofrecidas


def test_sin_ver_costos_en_cumbres_pedirla_no_le_trae_nada_de_cumbres(c):
    lectura = lo_por_pagar.de(c.repartido, HOY, obra=c.cumbres)

    assert (lectura.renglones, lectura.a_favor) == ([], [])
    # Control: contabilidad, con la misma obra pedida, sí ve sus renglones.
    assert len(lo_por_pagar.de(c.contabilidad, HOY, obra=c.cumbres).renglones) == 2


def test_con_solo_registrar_pagos_y_ver_costos_en_arboleda_ve_los_renglones_de_arboleda(c):
    lectura = lo_por_pagar.de(c.registra, HOY)

    assert _iguales(_renglones(lectura), [CA1_F2, CA1_POR_FACTURAR, CI2_G1])
    assert list(lo_por_pagar.obras(c.registra)) == [c.arboleda]


def test_con_ver_pedidos_y_ver_costos_sin_pagos_no_ve_nada(c):
    lectura = lo_por_pagar.de(c.ve_pedidos, HOY)

    assert (lectura.renglones, lectura.a_favor) == ([], [])
    assert list(lo_por_pagar.obras(c.ve_pedidos)) == []
    assert list(lo_por_pagar.empresas(c.ve_pedidos)) == []

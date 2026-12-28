"""Los contratos con contratista en lo por pagar de Pagos (#42): cada estimación autorizada con
saldo y cada anticipo que cuenta de un contrato autorizado, con lo pagado del anticipo aplicado del
más antiguo al más nuevo y lo de más, aparte, a favor del contrato; cada renglón con la empresa del
contrato o sin ella, y el acceso por obra de los pedidos. La consulta recibe al usuario y el día.

Los datos están en `pagos.tests.casos_de_contratos`; los de los pedidos, en `pagos.tests.casos`.
"""

import datetime
import re
from collections import Counter
from decimal import Decimal as D

import pytest

from pagos import filtro, lo_por_pagar
from pagos.tests.casos import Casos
from pagos.tests.casos_de_contratos import AHORA, HOY, Base, Contratos
from subcontratos import contratos, pagos
from subcontratos.models import ContratoConContratista
from subcontratos.tests.utiles import contrato
from tests.elementos import etiqueta

pytestmark = pytest.mark.django_db


@pytest.fixture
def reloj(time_machine):
    time_machine.move_to(AHORA, tick=False)


@pytest.fixture
def c(reloj):
    return Contratos(Base())


def _de_los_contratos(c, lectura) -> list[tuple[str, D]]:
    """Cada renglón de un contrato: su documento como lo nombran los casos y su saldo con IVA."""
    return [(c.nombre(r), r.saldo) for r in lectura.renglones if r.contrato is not None]


def _iguales(renglones: list[tuple], esperados: list[tuple]) -> bool:
    """Los mismos renglones, cada uno las mismas veces, sin importar el orden (el orden llega con
    las fechas, #44)."""
    return Counter(renglones) == Counter(esperados)


def _estimaciones(c, lectura) -> list[tuple[str, D]]:
    return [r for r in _de_los_contratos(c, lectura) if "estimación" in r[0]]


# Cada estimación autorizada con saldo es un renglón.


def test_contabilidad_ve_las_estimaciones_autorizadas_con_su_saldo(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    assert _iguales(
        _estimaciones(c, lectura),
        [
            ("C-1, estimación 1", D("5120.00")),
            ("C-1, estimación 2", D("4060.00")),
            ("D-1, estimación 1", D("1500.00")),
        ],
    )


def test_la_estimacion_por_autorizar_no_sale(c):
    documentos = {r.estimacion for r in lo_por_pagar.de(c.contabilidad, HOY).renglones}

    assert c.e3 not in documentos
    assert {c.e1, c.e2} <= documentos  # control: las autorizadas del mismo contrato sí


def test_la_estimacion_autorizada_y_pagada_completa_no_sale(c):
    c.pagar(c.e2, "4060.00")

    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    assert c.e2 not in {r.estimacion for r in lectura.renglones}
    # Control: la 1, con saldo, sigue en su renglón.
    assert ("C-1, estimación 1", D("5120.00")) in _estimaciones(c, lectura)


# Cada anticipo que cuenta de un contrato autorizado es un renglón, y lo pagado del anticipo se
# aplica a sus anticipos del más antiguo al más nuevo.


def _anticipos(c, lectura) -> list[tuple[str, D]]:
    return [r for r in _de_los_contratos(c, lectura) if "estimación" not in r[0]]


def test_los_8000_pagados_cubren_parte_de_a1_y_a2_queda_completo(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    assert _anticipos(c, lectura) == [("C-1, A1", D("3600.00")), ("C-1, A2", D("5800.00"))]
    # Suman lo que falta del anticipo de C-1.
    assert D("3600.00") + D("5800.00") == D("9400.00") == pagos.saldo_por_pagar(c.c1)


def test_con_otro_pago_de_3600_a1_no_sale_y_a2_sigue_completo(c):
    c.pagar_el_anticipo(c.c1, "3600.00")  # $11,600.00 pagados

    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    assert _anticipos(c, lectura) == [("C-1, A2", D("5800.00"))]
    assert c.a1 not in {r.anticipo for r in lectura.renglones}


@pytest.fixture
def con_un_pago_de_5800(reloj):
    """C-1 con un solo pago del anticipo, de $5,800.00 a la tasa de 16 %, y después un cambio
    que le pone IVA de 8 %."""
    c = Contratos(Base(), pago_del_anticipo="5800.00")
    c.cambiar_el_iva(c.c1, "8")
    return c


def test_con_el_cambio_a_8_el_pago_de_5800_cubre_5400_de_a1(con_un_pago_de_5800):
    c = con_un_pago_de_5800
    assert c.c1.iva == D("8")

    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    assert _anticipos(c, lectura) == [("C-1, A1", D("5400.00")), ("C-1, A2", D("5400.00"))]
    # A1 vale $10,800.00 con el IVA de hoy: el pago cubre $5,400.00 de él.
    (los_de_c1,) = pagos.los_anticipos(ContratoConContratista.objects.filter(pk=c.c1.pk))
    assert [(a.anticipo, a.total) for a in los_de_c1.anticipos] == [
        (c.a1, D("10800.00")),
        (c.a2, D("5400.00")),
    ]


def test_con_el_cambio_a_8_los_anticipos_suman_lo_que_falta(con_un_pago_de_5800):
    c = con_un_pago_de_5800

    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    suma = sum((saldo for _, saldo in _anticipos(c, lectura)), D(0))
    assert suma == D("10800.00") == pagos.saldo_por_pagar(c.c1)
    # Los $15,000.00 de anticipos valen $16,200.00 a 8 %: el pago cubre $5,400.00.
    assert D("16200.00") - suma == D("5400.00")


def test_el_anticipo_de_c2_por_autorizar_no_sale(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    assert c.c2 not in {r.contrato for r in lectura.renglones}
    assert c.c2.anticipos.exists()
    # Control: los de C-1, autorizado, sí.
    assert {"C-1, A1", "C-1, A2"} <= {nombre for nombre, _ in _anticipos(c, lectura)}


def test_el_anticipo_hasta_el_alta_de_un_contrato_que_ya_iba_no_sale(c):
    ya_iba = c.uno_que_ya_iba()

    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    de_c3 = [(r.fecha, r.saldo) for r in lectura.renglones if r.contrato == ya_iba]
    # El de $30,000.00 del 1 oct, el día de su alta, no cuenta; control: el del 20 oct sí.
    assert de_c3 == [(datetime.date(2026, 10, 20), D("5800.00"))]


def test_a_centavos_los_anticipos_suman_lo_que_falta_del_anticipo(c):
    # $33,333.33 y $11,111.11 a 8 %, $18,000.00 pagados a 8 % y un cambio a 16 %: el pago cubre
    # $19,333.33…, A1 vale $38,666.66… y lo que falta del anticipo, $51,555.55… menos lo cubierto.
    otro = c.otro(
        "C-2",
        iva="8",
        anticipos=[
            ("33333.33", datetime.date(2026, 9, 1)),
            ("11111.11", datetime.date(2026, 10, 15)),
        ],
    )
    c.pagar_el_anticipo(otro, "18000.00")
    c.cambiar_el_iva(otro, "16")

    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    de_otro = [(r.fecha, r.saldo) for r in lectura.renglones if r.contrato == otro]
    assert de_otro == [
        (datetime.date(2026, 9, 1), D("19333.33")),
        (datetime.date(2026, 10, 15), D("12888.89")),
    ]
    assert D("19333.33") + D("12888.89") == D("32222.22") == pagos.saldo_por_pagar(otro)


# Lo pagado de más al anticipo queda a favor del contrato, aparte, sin bajar sus estimaciones.


@pytest.fixture
def con_a2_quitado_ya_pagado(reloj):
    """C-1 con $17,400.00 pagados del anticipo (A1 y A2 completos), y después un cambio que
    quita A2."""
    c = Contratos(Base(), pago_del_anticipo="17400.00")
    c.quitar(c.a2)
    return c


def test_lo_pagado_de_a2_quitado_queda_a_favor_de_c1_aparte(con_a2_quitado_ya_pagado):
    c = con_a2_quitado_ya_pagado

    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    assert [(c.nombre_del_contrato(a.contrato), a.monto) for a in lectura.a_favor] == [
        ("C-1", D("5800.00"))
    ]
    assert _anticipos(c, lectura) == []  # A1 no sale


def test_lo_a_favor_del_anticipo_no_baja_las_estimaciones(con_a2_quitado_ya_pagado):
    c = con_a2_quitado_ya_pagado

    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    assert [r for r in _estimaciones(c, lectura) if r[0].startswith("C-1")] == [
        ("C-1, estimación 1", D("5120.00")),
        ("C-1, estimación 2", D("4060.00")),
    ]


def test_desde_un_anticipo_se_propone_todo_lo_que_falta_y_desde_una_estimacion_su_saldo(c, client):
    client.force_login(c.contabilidad)
    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    propuestos = []
    for r in lectura.renglones:
        monto = etiqueta(client.get(r.para_registrar).text, "#id_monto")
        propuestos.append((c.nombre(r), re.search(r'value="([^"]*)"', monto)[1]))
    assert _iguales(
        propuestos,
        [
            ("C-1, A1", "9400.00"),
            ("C-1, A2", "9400.00"),
            ("C-1, estimación 1", "5120.00"),
            ("C-1, estimación 2", "4060.00"),
            ("D-1, estimación 1", "1500.00"),
        ],
    )


# Cada renglón de un contrato lleva la empresa del contrato, o «Sin empresa».


def test_los_renglones_de_c1_dicen_robledo_y_el_de_d1_no_tiene_empresa(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    assert _iguales(
        [(c.nombre(r), r.empresa) for r in lectura.renglones if r.contrato is not None],
        [
            ("C-1, A1", c.robledo),
            ("C-1, A2", c.robledo),
            ("C-1, estimación 1", c.robledo),
            ("C-1, estimación 2", c.robledo),
            ("D-1, estimación 1", None),
        ],
    )


def test_el_filtro_sin_empresa_trae_solo_la_estimacion_de_d1(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY, empresa=filtro.SIN_EMPRESA)

    assert _de_los_contratos(c, lectura) == [("D-1, estimación 1", D("1500.00"))]
    assert lectura.renglones[0].contrato == c.d1
    assert lectura.a_favor == []


def test_el_filtro_ofrece_robledo_y_sin_empresa(c):
    assert lo_por_pagar.empresas(c.contabilidad) == [c.robledo, filtro.SIN_EMPRESA]


def test_con_robledo_salen_los_renglones_de_c1_junto_con_los_de_sus_pedidos(
    reloj, archivos_en_memoria
):
    c = Contratos(Casos(archivos_en_memoria))

    lectura = lo_por_pagar.de(c.contabilidad, HOY, empresa=c.robledo)

    assert _iguales(
        [
            (r.pedido.folio, r.folio or "por facturar", r.saldo)
            for r in lectura.renglones
            if r.pedido is not None
        ],
        [("CA-1", "F2", D("2032.50")), ("CA-1", "por facturar", D("3480.00"))],
    )
    assert _iguales(
        _de_los_contratos(c, lectura),
        [
            ("C-1, A1", D("3600.00")),
            ("C-1, A2", D("5800.00")),
            ("C-1, estimación 1", D("5120.00")),
            ("C-1, estimación 2", D("4060.00")),
        ],
    )
    # Control: sin filtro salen también los de CIMA y Norte, y D-1.
    todos = lo_por_pagar.de(c.contabilidad, HOY)
    assert {r.empresa for r in todos.renglones} == {c.robledo, c.base.cima, c.base.norte, None}


def test_con_cima_en_d1_su_renglon_dice_cima_y_ya_no_se_ofrece_sin_empresa(c):
    contratos.cambiar_empresa_y_dias(c.control, c.d1, empresa=c.cima, dias_de_credito=0)

    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    assert [r.empresa for r in lectura.renglones if r.contrato == c.d1] == [c.cima]
    assert lo_por_pagar.empresas(c.contabilidad) == [c.robledo, c.cima]
    assert lo_por_pagar.de(c.contabilidad, HOY, empresa=filtro.SIN_EMPRESA).renglones == []


def test_un_contrato_en_borrador_sin_empresa_y_sin_nada_tambien_ofrece_sin_empresa(c):
    contratos.cambiar_empresa_y_dias(c.control, c.d1, empresa=c.cima, dias_de_credito=0)
    assert lo_por_pagar.empresas(c.contabilidad) == [c.robledo, c.cima]  # ya ninguno sin ella
    # Uno de antes de Pagos, en borrador: la migración lo dejó sin empresa.
    borrador = contrato(c.arboleda, c.control, "Pintores del Centro", empresa=c.robledo)
    ContratoConContratista.objects.filter(pk=borrador.pk).update(empresa=None)

    assert lo_por_pagar.empresas(c.contabilidad) == [c.robledo, c.cima, filtro.SIN_EMPRESA]
    assert lo_por_pagar.de(c.contabilidad, HOY, empresa=filtro.SIN_EMPRESA).renglones == []


def test_sin_empresa_se_ofrece_aunque_d1_ya_no_tiene_nada_por_pagar_porque_tiene_pagado(c):
    c.pagar(c.d1_e1, "1500.00")

    assert filtro.SIN_EMPRESA in lo_por_pagar.empresas(c.contabilidad)
    assert lo_por_pagar.de(c.contabilidad, HOY, empresa=filtro.SIN_EMPRESA).renglones == []


def test_sin_ver_costos_en_cumbres_no_se_le_ofrece_sin_empresa(c):
    assert filtro.SIN_EMPRESA not in lo_por_pagar.empresas(c.repartido)
    assert lo_por_pagar.empresas(c.repartido) == [c.robledo]  # D-1 está en Cumbres
    # Control: a contabilidad sí se le ofrece.
    assert filtro.SIN_EMPRESA in lo_por_pagar.empresas(c.contabilidad)


# El acceso por obra es el de los pedidos.


def test_sin_ver_costos_en_cumbres_ve_los_renglones_de_c1_y_no_el_de_d1(c):
    lectura = lo_por_pagar.de(c.repartido, HOY)

    assert {r.contrato for r in lectura.renglones} == {c.c1}
    # Control: contabilidad ve los dos.
    assert {r.contrato for r in lo_por_pagar.de(c.contabilidad, HOY).renglones} == {c.c1, c.d1}


def test_con_la_obra_cumbres_sale_solo_la_estimacion_de_d1(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY, obra=c.cumbres)

    assert _de_los_contratos(c, lectura) == [("D-1, estimación 1", D("1500.00"))]
    # Sin ver costos en Cumbres, pedirla no trae nada.
    assert lo_por_pagar.de(c.repartido, HOY, obra=c.cumbres).renglones == []

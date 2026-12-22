"""Capturar un gasto indirecto con la marca de su formulario (spec #92, ticket #95; ADR 0032), en
la operación: sin marca captura cada vez, como la llaman las siembras y las pruebas; con la misma
marca, la segunda dice que ese formulario ya se envió; un rechazo deja la marca libre; y el
formulario se aparta como lo primero, antes del alta del gasto, sin bloquear ninguna fila (ADR
0010, enmiendas del 2026-12-09 y del 2026-12-10).

Los datos están en `pagos.tests.casos_de_los_gastos_indirectos`, sin sus gastos: el reloj, en el
miércoles 21 oct a las 10:00; Arboleda al 6.03 %, con «Vigilancia nocturna» del 14 oct por $850.50
ya capturada por C1; Cumbres al 0 % y sin gastos.
"""

import uuid
from decimal import Decimal as D

import pytest

from compras import pagos as de_compras
from cuentas import doble_envio
from cuentas.models import FormularioEnviado
from pagos import gastos_indirectos
from pagos.models import GastoIndirecto
from pagos.tests.casos_de_los_gastos_indirectos import RENTA, Gastos, con_la_vigilancia, dia
from tests.consultas import altas_de, anotar_consultas

pytestmark = pytest.mark.django_db


@pytest.fixture
def c(time_machine):
    return con_la_vigilancia(time_machine)


def _renta(c, token=None, monto="1200.00"):
    """C1 captura en Arboleda la renta del 5 oct."""
    return gastos_indirectos.capturar(c.c1, c.arboleda, RENTA, dia(10, 5), D(monto), token=token)


def _rentas(c) -> list[D]:
    return list(
        GastoIndirecto.objects.filter(obra=c.arboleda, concepto=RENTA).values_list(
            "monto", flat=True
        )
    )


def test_sin_marca_captura_cada_vez_y_no_aparta_ningun_formulario(c):
    _renta(c)
    _renta(c)

    assert _rentas(c) == [D("1200.00"), D("1200.00")]
    assert not FormularioEnviado.objects.exists()


def test_con_la_misma_marca_la_segunda_dice_que_ese_formulario_ya_se_envio(c):
    token = uuid.uuid4()
    _renta(c, token)

    with pytest.raises(doble_envio.YaSeEnvio) as ya:
        _renta(c, token)

    assert ya.value.formulario == doble_envio.Formulario("gasto indirecto", c.arboleda.pk)
    assert ya.value.formulario == gastos_indirectos.formulario(c.arboleda)
    assert _rentas(c) == [D("1200.00")]
    # Control: con otra marca, otro formulario, sí se captura.
    _renta(c, uuid.uuid4())
    assert _rentas(c) == [D("1200.00"), D("1200.00")]


def test_la_marca_ya_usada_por_registrar_pago_caduco(time_machine):
    c = Gastos(time_machine, con_gastos=False, con_el_pedido=True)
    token = uuid.uuid4()
    de_compras.registrar_transferencia(
        c.c1,
        c.ca1.empresa,
        c.ca1.proveedor,
        fecha=dia(10, 20),
        referencia="SPEI 2",
        monto=D("100.00"),
        renglones=[(c.ca1, D("100.00"))],
        token=token,
    )

    with pytest.raises(doble_envio.Caduco):
        _renta(c, token)

    assert _rentas(c) == []
    assert [p.monto for p in de_compras.de(c.ca1)] == [D("1000.00"), D("100.00")]


def test_un_rechazo_deja_la_marca_libre(c):
    token = uuid.uuid4()

    with pytest.raises(gastos_indirectos.GastoRechazado) as rechazo:
        gastos_indirectos.capturar(
            c.c1, c.arboleda, "Papelería", dia(10, 20), D("0.00"), token=token
        )

    assert rechazo.value.porques == ["El monto del gasto indirecto debe ser mayor que cero."]
    assert not FormularioEnviado.objects.filter(token=token).exists()
    papeleria = gastos_indirectos.capturar(
        c.c1, c.arboleda, "Papelería", dia(10, 20), D("99.00"), token=token
    )
    assert papeleria.monto == D("99.00")
    assert FormularioEnviado.objects.get(token=token).de == c.arboleda.pk


def test_el_formulario_se_aparta_antes_del_alta_del_gasto_sin_bloquear_filas(c):
    with anotar_consultas() as consultas:
        _renta(c, uuid.uuid4())

    altas = [
        i
        for i, consulta in enumerate(consultas)
        if altas_de([consulta], FormularioEnviado) or altas_de([consulta], GastoIndirecto)
    ]
    apartado, gasto = altas
    assert altas_de(consultas[apartado : apartado + 1], FormularioEnviado) == 1
    assert altas_de(consultas[gasto : gasto + 1], GastoIndirecto) == 1
    assert not any("FOR UPDATE" in consulta.sql for consulta in consultas)
    # Control: el formulario se apartó con la obra de la captura.
    assert FormularioEnviado.objects.get().de == c.arboleda.pk

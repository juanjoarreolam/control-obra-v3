"""El aviso de un contrato que ya iba, con saldo del anticipo por amortizar y sin su anticipo
original: sale en el contrato y en sus estimaciones sin autorizar, y deja enviar y autorizar.

El contrato es de $300,000.00: $100,000.00 ya estimados y «Muro PB» a 200 000, con $60,000.00 por
amortizar, dado de alta el 6 oct. A 25 %, su estimación es de $50,000.00."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from subcontratos import contratos, estimaciones
from subcontratos.models import EstadoDeContrato, EstadoDeEstimacion
from subcontratos.tests.utiles import (
    a_mediodia,
    anticipo_por_cambio,
    autorizado,
    con_alcance,
    con_rol,
    contrato,
    detalle,
    en_lotes,
)
from tests.elementos import elemento, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

AVISO = (
    "Falta el anticipo original: hay $60,000.00 por amortizar y ningún anticipo con fecha hasta el "
    "alta. Sin él, las estimaciones no lo descuentan."
)
SIN_MONTOS = (
    "Falta el anticipo original: sin él, las estimaciones no descuentan el anticipo por amortizar."
)
MARCA = "data-falta-el-anticipo"


@pytest.fixture
def que_ya_iba(obra, control, muros, time_machine):
    """`que_ya_iba(*anticipos, por_amortizar=...)`: el contrato, en borrador, con anticipos de
    (monto, día de octubre)."""
    a_mediodia(time_machine, 6)

    def dado_de_alta(*anticipos, por_amortizar="60000"):
        elegido = contrato(
            obra, control, ya_estimado=D("100000"), anticipo_por_amortizar=D(por_amortizar)
        )
        con_alcance(elegido, muros["Muro PB"], D("200000"), 1)
        for monto, dia in anticipos:
            fecha = datetime.date(2026, 10, dia)
            contratos.editar(control, elegido, contratos.Anticipo(D(monto), fecha))
        return elegido

    return dado_de_alta


@pytest.fixture
def al_25(obra, residente, muros, time_machine, archivos_en_memoria):
    def capturado():
        a_mediodia(time_machine, 8)
        pb = en_lotes(muros["Muro PB"], 1)
        capturar_con_foto(archivos_en_memoria, residente, obra, pb, 25)

    return capturado


def _pagina(client, quien, nombre, pk) -> str:
    client.force_login(quien)
    respuesta = client.get(reverse(f"subcontratos:{nombre}", args=[pk]))
    assert respuesta.status_code == 200
    return respuesta.text


def _aviso(html) -> str:
    aviso = elemento(html, f"[{MARCA}]")
    # No se imprime.
    assert "sin-imprimir" in aviso.split(">", 1)[0]
    return texto(aviso)


def test_avisa_en_cada_estado_del_contrato_y_deja_enviarlo_y_autorizarlo(
    client, obra, control, direccion, que_ya_iba
):
    sin_costos = con_rol(obra, direccion, "Consulta", "subcontratos.ver")
    elegido = que_ya_iba()

    def lo_dice(estado):
        elegido.refresh_from_db()
        assert elegido.estado == estado
        assert _aviso(detalle(client, control, elegido)) == AVISO
        ajeno = detalle(client, sin_costos, elegido)
        assert _aviso(ajeno) == SIN_MONTOS
        assert "$" not in elemento(ajeno, "#contenido")

    lo_dice(EstadoDeContrato.BORRADOR)
    contratos.enviar(control, elegido)
    lo_dice(EstadoDeContrato.POR_AUTORIZAR)
    contratos.autorizar(direccion, elegido)
    lo_dice(EstadoDeContrato.AUTORIZADO)


def test_avisa_en_la_estimacion_hasta_que_se_autoriza(
    client, control, direccion, que_ya_iba, al_25
):
    elegido = autorizado(que_ya_iba(), control, direccion)
    al_25()

    # La fórmula no cambia: sin anticipos capturados no descuenta nada.
    fila = estimaciones.borrador(elegido).caratula.actual
    assert (fila.importe, fila.amortizacion.aplicada) == (D("50000.00"), D("0.00"))
    assert _aviso(_pagina(client, control, "borrador", elegido.pk)) == AVISO

    enviada = estimaciones.enviar(control, elegido)
    assert _aviso(_pagina(client, direccion, "estimacion", enviada.pk)) == AVISO

    estimaciones.autorizar(direccion, enviada)
    enviada.refresh_from_db()
    assert enviada.estado == EstadoDeEstimacion.AUTORIZADA
    autorizada = _pagina(client, direccion, "estimacion", enviada.pk)
    assert MARCA not in autorizada and "líquido a pagar" in autorizada
    # Control: el contrato lo sigue diciendo.
    assert _aviso(detalle(client, control, elegido)) == AVISO


@pytest.mark.parametrize(
    ("anticipos", "por_amortizar", "avisa"),
    [
        (((90000, 5),), "60000", False),
        (((90000, 6),), "60000", False),  # el día del alta
        (((5000, 7),), "60000", True),
        ((), "0", False),
        ((), "60000", True),
    ],
    ids=["original", "del-dia-del-alta", "solo-uno-posterior", "nada-por-amortizar", "ninguno"],
)
def test_avisa_solo_si_hay_por_amortizar_y_ningun_anticipo_hasta_el_alta(
    client, control, direccion, que_ya_iba, al_25, anticipos, por_amortizar, avisa
):
    elegido = que_ya_iba(*anticipos, por_amortizar=por_amortizar)
    en_borrador = detalle(client, control, elegido)
    autorizado(elegido, control, direccion)
    al_25()
    borrador = _pagina(client, control, "borrador", elegido.pk)

    for html in (en_borrador, borrador):
        if avisa:
            assert _aviso(html) == AVISO
        else:
            assert MARCA not in html


def test_con_el_anticipo_original_la_estimacion_descuenta_y_ya_no_avisa(
    client, control, direccion, que_ya_iba, al_25
):
    elegido = autorizado(que_ya_iba(), control, direccion)
    al_25()
    assert _aviso(_pagina(client, control, "borrador", elegido.pk)) == AVISO

    anticipo_por_cambio(elegido, control, direccion, 90000, 5)

    assert MARCA not in _pagina(client, control, "borrador", elegido.pk)
    amortiza = estimaciones.borrador(elegido).caratula.actual.amortizacion.aplicada
    assert amortiza == D("15000.00")


def test_lo_amortizado_a_mano_en_una_autorizada_ya_no_esta_por_amortizar(
    client, control, direccion, que_ya_iba, al_25
):
    elegido = autorizado(que_ya_iba(), control, direccion)
    al_25()
    estimaciones.sobrescribir_amortizacion(
        control, elegido, monto=D("15000"), motivo="La de siempre"
    )
    estimaciones.autorizar(direccion, estimaciones.enviar(control, elegido))

    assert _aviso(detalle(client, control, elegido)) == AVISO.replace("$60,000.00", "$45,000.00")


@pytest.mark.parametrize("monto", ["15000", "20000"], ids=["todo", "de-mas"])
def test_con_todo_amortizado_a_mano_ya_no_avisa(
    client, control, direccion, que_ya_iba, al_25, monto
):
    elegido = autorizado(que_ya_iba(por_amortizar="15000"), control, direccion)
    al_25()
    estimaciones.sobrescribir_amortizacion(control, elegido, monto=D(monto), motivo="La de siempre")
    enviada = estimaciones.enviar(control, elegido)
    # Control: mientras no se autoriza, sigue por amortizar.
    assert "$15,000.00" in _aviso(detalle(client, control, elegido))

    estimaciones.autorizar(direccion, enviada)
    assert MARCA not in detalle(client, control, elegido)

"""El renglón de la estimación de subcontrato es la diferencia de dos acumulados (enmienda del
2026-11-11 del ADR 0021): lo que vale la fila de su paso base al paso de hoy, menos lo que valía de
su paso base al último paso estimado, cada uno a centavos. Así un precio con centavos estimado en
varios pasos suma lo que la fila cuenta en el monto, y el saldo por ejercer cierra en cero.

Los contratos llevan IVA de 16 % y retención de 5 % (los de `subcontratos.tests.utiles.contrato`):
el renglón, el importe acumulado y el saldo por ejercer van sin IVA ni retención (ADR 0012)."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance import capturas
from avance.tests.utiles import el_maistro
from subcontratos import contratos, estimaciones
from subcontratos.tests.utiles import (
    autorizado,
    con_alcance,
    contrato,
    en_lotes,
    estimacion_autorizada,
)
from tests.elementos import elemento
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


def _hoy(time_machine, dia: int):
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


@pytest.fixture
def capturar(archivos_en_memoria, residente, obra):
    def a_paso(posicion, paso):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(posicion, 1),
            paso,
            maistro=el_maistro(obra),
        )

    return a_paso


@pytest.fixture
def estimar(control, direccion):
    """Los importes de los renglones del borrador, por partida; luego lo envía y dirección lo
    autoriza."""

    def la_siguiente(elegido) -> dict[str, D]:
        importes = {r.partida.nombre: r.importe for r in estimaciones.borrador(elegido).renglones}
        estimacion_autorizada(elegido, control, direccion)
        return importes

    return la_siguiente


def _de(obra, control, direccion, posicion, precio):
    elegido = con_alcance(contrato(obra, control), posicion, precio, 1)
    return autorizado(elegido, control, direccion)


def _en_cuatro_pasos(time_machine, capturar, estimar, elegido, posicion) -> list[D]:
    """Estimada de 25 en 25, un día cada paso, desde el 6."""
    renglones = []
    for dia, paso in zip((6, 7, 8, 9), (25, 50, 75, 100), strict=True):
        _hoy(time_machine, dia)
        capturar(posicion, paso)
        renglones.append(estimar(elegido)[posicion.nombre])
    return renglones


def test_a_1250_50_los_cuatro_renglones_suman_el_monto_y_la_caratula_cierra_en_cero(
    client, obra, control, direccion, muros, capturar, estimar, time_machine
):
    pb = muros["Muro PB"]
    _hoy(time_machine, 5)
    elegido = _de(obra, control, direccion, pb, D("1250.50"))

    renglones = _en_cuatro_pasos(time_machine, capturar, estimar, elegido, pb)

    assert renglones == [D("312.63"), D("312.62"), D("312.63"), D("312.62")]
    cuarta = estimaciones.del_contrato(elegido)[0]
    assert cuarta.numero == 4
    client.force_login(control)
    pantalla = client.get(reverse("subcontratos:estimacion", args=[cuarta.pk])).text
    assert "$1,250.50" in elemento(pantalla, "[data-importe-acumulado]")
    assert "$0.00" in elemento(pantalla, "[data-saldo-por-ejercer]")
    assert "se le estimó más que el monto" not in pantalla


def test_a_1000_01_lo_estimado_suma_el_monto_sin_dejar_un_centavo(
    obra, control, direccion, muros, capturar, estimar, time_machine
):
    pb = muros["Muro PB"]
    _hoy(time_machine, 5)
    elegido = _de(obra, control, direccion, pb, D("1000.01"))

    renglones = _en_cuatro_pasos(time_machine, capturar, estimar, elegido, pb)

    assert sum(renglones) == D("1000.01")
    la_caratula = estimaciones.de(estimaciones.del_contrato(elegido)[0]).caratula
    assert (la_caratula.importe_acumulado, la_caratula.saldo_por_ejercer) == (
        D("1000.01"),
        D("0.00"),
    )


def test_con_base_25_a_333_33_los_tres_pasos_suman_el_monto(
    obra, control, direccion, muros, capturar, estimar, time_machine
):
    pb = muros["Muro PB"]
    _hoy(time_machine, 5)
    capturar(pb, 25)
    elegido = _de(obra, control, direccion, pb, D("333.33"))
    assert contratos.monto(elegido) == D("250.00")

    renglones = []
    for dia, paso in zip((6, 7, 8), (50, 75, 100), strict=True):
        _hoy(time_machine, dia)
        capturar(pb, paso)
        renglones.append(estimar(elegido)["Muro PB"])

    assert renglones == [D("83.33"), D("83.34"), D("83.33")]
    assert sum(renglones) == D("250.00")


def test_lo_que_baja_y_vuelve_a_subir_sale_de_los_mismos_acumulados(
    obra, control, residente, direccion, muros, capturar, estimar, time_machine
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    _hoy(time_machine, 5)
    elegido = con_alcance(contrato(obra, control), pb, D("1250.50"), 1)
    con_alcance(elegido, n1, D("2000"), 1)  # paga la estimación en que «Muro PB» baja
    autorizado(elegido, control, direccion)

    _hoy(time_machine, 6)
    capturar(pb, 50)
    assert estimar(elegido) == {"Muro PB": D("625.25")}

    _hoy(time_machine, 7)
    capturas.capturar(
        residente, obra, en_lotes(pb, 1), 25, motivo="Se demolió", maistro=el_maistro(obra)
    )
    capturar(n1, 100)
    assert estimar(elegido) == {"Muro PB": D("-312.62"), "Muro N1": D("2000.00")}

    _hoy(time_machine, 8)
    capturar(pb, 50)
    assert estimar(elegido) == {"Muro PB": D("312.62")}


def test_control_en_pesos_cerrados_y_en_un_solo_paso_el_renglon_es_precio_por_incremento(
    obra, control, direccion, muros, capturar, estimar, time_machine
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    _hoy(time_machine, 5)
    elegido = con_alcance(contrato(obra, control), pb, D("1000"), 1)
    con_alcance(elegido, n1, D("1250.50"), 1)
    autorizado(elegido, control, direccion)

    _hoy(time_machine, 6)
    capturar(pb, 25)
    capturar(n1, 25)
    # «Muro N1» se estima de un solo paso: el redondeo de 312.625 es el de siempre.
    assert estimar(elegido) == {"Muro PB": D("250.00"), "Muro N1": D("312.63")}
    renglones = []
    for dia, paso in zip((7, 8, 9), (50, 75, 100), strict=True):
        _hoy(time_machine, dia)
        capturar(pb, paso)
        renglones.append(estimar(elegido)["Muro PB"])
    assert renglones == [D("250.00"), D("250.00"), D("250.00")]


@pytest.mark.parametrize(
    ("dia", "paso", "renglon", "iva", "retencion", "liquido"),
    [
        (6, 33, "412.67", "66.03", "20.63", "458.07"),
        (7, 67, "425.17", "68.03", "21.26", "471.94"),
        (8, 100, "412.66", "66.03", "20.63", "458.06"),
    ],
    ids=["al_33", "al_67", "al_100"],
)
def test_a_1250_50_en_pasos_libres_cada_estimacion_cuadra_con_iva_y_retencion(
    obra,
    control,
    direccion,
    muros,
    capturar,
    estimar,
    time_machine,
    dia,
    paso,
    renglon,
    iva,
    retencion,
    liquido,
):
    """El % libre (#22): al 33, al 67 y al 100 %, cada renglón es la diferencia de dos acumulados
    (al 33 % no son los 312.63 del 25 %), con su IVA de 16 % y su retención de 5 %."""
    renglon, iva, retencion, liquido = (D(c) for c in (renglon, iva, retencion, liquido))
    pb = muros["Muro PB"]
    _hoy(time_machine, 5)
    elegido = _de(obra, control, direccion, pb, D("1250.50"))
    for anterior_dia, anterior in ((6, 33), (7, 67), (8, 100)):
        if anterior_dia == dia:
            break
        _hoy(time_machine, anterior_dia)
        capturar(pb, anterior)
        estimar(elegido)

    _hoy(time_machine, dia)
    capturar(pb, paso)
    borrador = estimaciones.borrador(elegido)

    assert {r.partida.nombre: r.importe for r in borrador.renglones} == {"Muro PB": renglon}
    actual = borrador.caratula.actual
    assert (actual.importe, actual.iva, actual.retenido, actual.liquido) == (
        renglon,
        iva,
        retencion,
        liquido,
    )


def test_a_1250_50_al_33_67_y_100_los_renglones_suman_el_monto_y_el_saldo_cierra_en_cero(
    obra, control, direccion, muros, capturar, estimar, time_machine
):
    pb = muros["Muro PB"]
    _hoy(time_machine, 5)
    elegido = _de(obra, control, direccion, pb, D("1250.50"))
    assert contratos.monto(elegido) == D("1250.50")

    renglones = []
    for dia, paso in zip((6, 7, 8), (33, 67, 100), strict=True):
        _hoy(time_machine, dia)
        capturar(pb, paso)
        renglones.append(estimar(elegido)["Muro PB"])

    # Redondeado cada incremento (412.67, 412.67 y 425.17) darían 1,250.51 y un saldo de -0.01.
    assert renglones == [D("412.67"), D("425.17"), D("412.66")]
    assert sum(renglones) == D("1250.50")
    la_caratula = estimaciones.de(estimaciones.del_contrato(elegido)[0]).caratula
    assert (la_caratula.importe_acumulado, la_caratula.saldo_por_ejercer) == (
        D("1250.50"),
        D("0.00"),
    )


def test_a_1250_50_lo_que_sale_del_alcance_al_33_deja_el_monto_en_lo_devengado(
    obra, control, direccion, muros, capturar, time_machine
):
    pb = muros["Muro PB"]
    _hoy(time_machine, 5)
    elegido = _de(obra, control, direccion, pb, D("1250.50"))
    _hoy(time_machine, 6)
    capturar(pb, 33)

    _hoy(time_machine, 7)
    cambio = contratos.proponer_cambio(control, elegido, "Sale", contratos.Sale(en_lotes(pb, 1)))
    contratos.autorizar_cambio(direccion, cambio)

    assert contratos.monto(elegido) == D("412.67")

"""El cambio de precio por autorizar dice, a quien ve costos, de cuánto a cuánto pasa el precio, en
cuántos lotes y cómo queda el monto del contrato, con lo que su autorización aplicaría hoy
(`contratos.plan_del_cambio`).

El caso base, autorizado el día 6: «Muro PB» a $21,000.00 en los edificios 1 y 2 (el 2 entró con
25 %: cuenta $15,750.00), «Muro N3» a $30,000.00 en el 1 y «Muro N2» a $8,000.00 en el 3. Su monto
es $74,750.00."""

import datetime
from decimal import Decimal as D

import pytest

from avance.tests.utiles import el_maistro
from presupuesto import vigente
from subcontratos import contratos
from subcontratos.models import PartidaDelAlcance
from subcontratos.tests.utiles import autorizado, con_alcance, con_rol, contrato, detalle, en_lotes
from tests.a_la_hora import a_las
from tests.consultas import anotar_consultas, lecturas_de
from tests.elementos import elemento, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

SUBE_PB = (
    "Cambia el precio de «Muro PB» de $21,000.00 a $22,500.00 por lote, en 2 lotes: "
    "el monto pasa de $74,750.00 a $77,375.00 (+$2,625.00)"
)


def _hoy(time_machine, dia: int):
    a_las(time_machine, datetime.date(2026, 10, dia), 12)


@pytest.fixture
def capturar(archivos_en_memoria, residente, obra):
    def a_paso(cargos, paso):
        capturar_con_foto(
            archivos_en_memoria, residente, obra, cargos, paso, maistro=el_maistro(obra)
        )

    return a_paso


@pytest.fixture
def c1(obra, control, direccion, muros, capturar, time_machine):
    _hoy(time_machine, 5)
    capturar(en_lotes(muros["Muro PB"], 2), 25)
    _hoy(time_machine, 6)
    elegido = contrato(obra, control)
    con_alcance(elegido, muros["Muro PB"], D("21000"), 1, 2)
    con_alcance(elegido, muros["Muro N3"], D("30000"), 1)
    con_alcance(elegido, muros["Muro N2"], D("8000"), 3)
    autorizado(elegido, control, direccion)
    assert contratos.monto(elegido) == D("74750")
    return elegido


def _sube_pb(quien, c1, muros):
    return contratos.proponer_cambio(
        quien, c1, "Sube el block", contratos.Precio(muros["Muro PB"].clave, D("22500"))
    )


def _el_cambio(client, quien, cambio) -> str:
    html = detalle(client, quien, cambio.contrato)
    return texto(elemento(html, f"#cambio-{cambio.pk}"))


def test_dice_de_cuanto_a_cuanto_pasan_el_precio_y_el_monto_y_eso_queda(
    client, control, direccion, c1, muros
):
    cambio = _sube_pb(control, c1, muros)

    assert SUBE_PB in _el_cambio(client, direccion, cambio)

    contratos.autorizar_cambio(direccion, cambio)
    assert contratos.monto(c1) == D("77375")
    # Ya autorizado, el contrato tiene ese precio: el cambio dice el que se propuso.
    de_despues = _el_cambio(client, direccion, cambio)
    assert "Cambia el precio de «Muro PB» a $22,500.00" in de_despues
    assert "el monto pasa" not in de_despues


def test_quien_no_ve_costos_lee_solo_de_que_posicion_cambia_el_precio(
    client, obra, control, direccion, c1, muros
):
    cambio = _sube_pb(control, c1, muros)
    sin_costos = con_rol(obra, direccion, "Supervisor", "subcontratos.ver")

    dice = _el_cambio(client, sin_costos, cambio)

    assert "Cambia el precio de «Muro PB»" in dice
    assert "$" not in dice and "el monto" not in dice


def test_con_lo_que_entra_y_sale_en_el_mismo_cambio_el_ultimo_monto_es_el_que_queda(
    client, control, direccion, c1, muros, capturar, time_machine
):
    """«Muro N3» sale con 50 % ($15,000.00 devengados) y «Muro N1» entra a $5,000.00: con eso el
    monto es $64,750.00, y de ahí parten los precios, en el orden en que se leen."""
    _hoy(time_machine, 7)
    capturar(en_lotes(muros["Muro N3"], 1), 50)
    cambio = contratos.proponer_cambio(
        control,
        c1,
        "Se ajusta todo",
        contratos.Precio(muros["Muro PB"].clave, D("20000")),
        contratos.Precio(muros["Muro N2"].clave, D("9000.50")),
        contratos.Sale(en_lotes(muros["Muro N3"], 1)),
        contratos.Entra(muros["Muro N1"].clave, en_lotes(muros["Muro N1"], 1), D("5000")),
    )

    dice = _el_cambio(client, direccion, cambio)

    assert (
        "Cambia el precio de «Muro PB» de $21,000.00 a $20,000.00 por lote, en 2 lotes: "
        "el monto pasa de $64,750.00 a $63,000.00 (\N{MINUS SIGN}$1,750.00) "
        "Cambia el precio de «Muro N2» de $8,000.00 a $9,000.50 por lote, en 1 lote: "
        "el monto pasa de $63,000.00 a $64,000.50 (+$1,000.50)"
    ) in dice
    contratos.autorizar_cambio(direccion, cambio)
    assert contratos.monto(c1) == D("64000.50")


def test_el_lote_que_entra_a_la_misma_posicion_se_cuenta_en_su_renglon(
    client, control, direccion, c1, muros
):
    pb = muros["Muro PB"]
    cambio = contratos.proponer_cambio(
        control,
        c1,
        "Un lote más y otro precio",
        contratos.Entra(pb.clave, en_lotes(pb, 3), D("22500")),
        contratos.Precio(pb.clave, D("22500")),
    )

    dice = _el_cambio(client, direccion, cambio)

    entra = "Entra «Muro PB» en Entrega de Edificio 3 a $22,500.00 por lote"
    assert f"{entra}: suma $22,500.00 al monto" in dice
    assert "en 2 lotes: el monto pasa de $97,250.00 a $99,875.00 (+$2,625.00)" in dice
    contratos.autorizar_cambio(direccion, cambio)
    assert contratos.monto(c1) == D("99875")


def test_si_el_precio_solo_toca_lo_que_ya_no_cuenta_el_monto_no_cambia(
    client, control, direccion, c1, muros
):
    """«Muro N2» sale sin avance en el mismo cambio que le sube el precio."""
    cambio = contratos.proponer_cambio(
        control,
        c1,
        "Sale el N2",
        contratos.Sale(en_lotes(muros["Muro N2"], 3)),
        contratos.Precio(muros["Muro N2"].clave, D("9000")),
    )

    dice = _el_cambio(client, direccion, cambio)

    assert (
        "Cambia el precio de «Muro N2» de $8,000.00 a $9,000.00 por lote: el monto no cambia"
    ) in dice


def test_de_una_posicion_sin_lotes_no_dice_en_cuantos(client, obra, control, direccion, accesos):
    posicion = vigente.posiciones(accesos)[0]
    elegido = contrato(obra, control)
    contratos.editar(
        control, elegido, contratos.Entra(posicion.clave, posicion.partidas, D("40000"))
    )
    autorizado(elegido, control, direccion)
    cambio = contratos.proponer_cambio(
        control, elegido, "Sube", contratos.Precio(posicion.clave, D("45000"))
    )

    assert (
        f"Cambia el precio de «{posicion.nombre}» de $40,000.00 a $45,000.00 por lote: "
        "el monto pasa de $40,000.00 a $45,000.00 (+$5,000.00)"
    ) in _el_cambio(client, direccion, cambio)


def test_el_detalle_no_vuelve_a_leer_el_alcance_por_cada_cambio_de_precio(
    client, control, direccion, c1, muros
):
    def lecturas() -> int:
        detalle(client, direccion, c1)  # lo que se queda en la sesión
        with anotar_consultas() as consultas:
            detalle(client, direccion, c1)
        return lecturas_de(consultas, PartidaDelAlcance)

    _sube_pb(control, c1, muros)
    con_uno = lecturas()
    otro = _sube_pb(control, c1, muros)

    assert SUBE_PB in _el_cambio(client, direccion, otro)  # control: sí dice el monto
    assert lecturas() == con_uno

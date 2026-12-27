"""El monto de un contrato con contratista cuenta cada fila desde su paso base, más lo que ya traía
estimado a su fecha de alta (enmienda del ADR 0021): así el saldo por ejercer llega a cero al
terminar y el anticipo amortiza completo."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from avance.tests.utiles import el_maistro
from cuentas.models import Rol
from obras.asignaciones import asignar_rol
from obras.tests.utiles import crear_usuario
from presupuesto import vigente
from subcontratos import contratos, estimaciones
from subcontratos.tests.utiles import autorizado, con_alcance, contrato, en_lotes
from tests.elementos import elemento, elementos
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


def _hoy(time_machine, dia: int):
    """Las 22 h de ese día en la obra: en UTC ya es el siguiente."""
    time_machine.move_to(datetime.datetime(2026, 10, dia + 1, 4, tzinfo=datetime.UTC), tick=False)


@pytest.fixture
def capturar(archivos_en_memoria, residente, obra):
    def a_paso(partidas, paso, **datos):
        capturar_con_foto(
            archivos_en_memoria, residente, obra, partidas, paso, maistro=el_maistro(obra), **datos
        )

    return a_paso


def test_un_contratista_nuevo_cuenta_cada_fila_de_su_paso_base_a_100(
    obra, control, direccion, muros, capturar, time_machine
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 50)
    elegido = contrato(obra, control)
    con_alcance(elegido, pb, D("1000"), 1)  # entra en 50 %: le quedan 500
    con_alcance(elegido, n1, D("700"), 1)  # entra en 0 %: le quedan 700
    autorizado(elegido, control, direccion)

    assert contratos.monto(elegido) == D("1200")


def test_un_contratista_nuevo_termina_sin_saldo_y_amortiza_todo_su_anticipo(
    obra, control, direccion, muros, capturar, time_machine
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 50)
    elegido = contrato(obra, control)
    con_alcance(elegido, pb, D("1000"), 1)
    con_alcance(elegido, n1, D("700"), 1)
    contratos.editar(
        elegido.creado_por, elegido, contratos.Anticipo(D("200"), datetime.date(2026, 10, 5))
    )
    autorizado(elegido, control, direccion)

    _hoy(time_machine, 7)
    capturar(en_lotes(pb, 1), 100)
    capturar(en_lotes(n1, 1), 100)

    la_caratula = estimaciones.borrador(elegido).caratula
    assert la_caratula.monto == D("1200")
    assert la_caratula.actual.importe == D("1200.00")
    assert la_caratula.saldo_por_ejercer == D("0.00")
    assert la_caratula.actual.amortizacion.aplicada == D("200.00")
    assert la_caratula.saldo_por_amortizar == D("0.00")


def test_una_fila_con_base_cero_cuenta_lo_mismo_que_a_precio_completo(
    obra, control, direccion, muros
):
    elegido = con_alcance(contrato(obra, control), muros["Muro PB"], D("333.33"), 1, 2)
    autorizado(elegido, control, direccion)

    (renglon,) = contratos.alcance(elegido)
    assert renglon.monto == D("666.66")
    assert contratos.monto(elegido) == D("666.66")


def test_cada_fila_cuenta_desde_su_propio_paso_base(
    obra, control, direccion, muros, capturar, time_machine
):
    pb = muros["Muro PB"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 75)
    capturar(en_lotes(pb, 2), 25)
    elegido = con_alcance(contrato(obra, control), pb, D("1000"), 1, 2, 3)
    autorizado(elegido, control, direccion)

    (renglon,) = contratos.alcance(elegido)
    assert renglon.monto == D("2000")  # 250 + 750 + 1000
    assert contratos.monto(elegido) == D("2000")


def test_el_monto_redondea_a_centavos_por_cada_fila_como_la_estimacion(
    obra, control, direccion, muros, capturar, time_machine
):
    pb = muros["Muro PB"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1, 2), 25)
    elegido = con_alcance(contrato(obra, control), pb, D("333.33"), 1, 2)
    autorizado(elegido, control, direccion)

    # 249.9975 de cada una son 250.00; el total sin redondear daría 499.99.
    assert contratos.monto(elegido) == D("500.00")


def test_una_vez_autorizado_el_avance_de_despues_no_mueve_el_monto(
    obra, control, direccion, muros, capturar, time_machine
):
    pb = muros["Muro PB"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 50)
    elegido = con_alcance(contrato(obra, control), pb, D("1000"), 1)
    autorizado(elegido, control, direccion)
    assert contratos.monto(elegido) == D("500")

    _hoy(time_machine, 7)
    capturar(en_lotes(pb, 1), 100)

    assert contratos.monto(elegido) == D("500")


def test_lo_que_ya_traia_estimado_cuenta_en_el_monto_y_termina_sin_saldo(
    obra, control, direccion, muros, capturar, time_machine
):
    pb = muros["Muro PB"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 50)
    elegido = con_alcance(contrato(obra, control, ya_estimado=D("500")), pb, D("1000"), 1)
    autorizado(elegido, control, direccion)

    assert contratos.monto(elegido) == D("1000")

    _hoy(time_machine, 7)
    capturar(en_lotes(pb, 1), 100)

    la_caratula = estimaciones.borrador(elegido).caratula
    assert la_caratula.monto == D("1000")
    assert la_caratula.importe_acumulado == D("1000.00")
    assert la_caratula.saldo_por_ejercer == D("0.00")


def test_si_lo_que_faltaba_sale_al_100_el_contrato_que_ya_iba_conserva_su_monto_y_termina_sin_saldo(
    obra, control, direccion, muros, capturar, time_machine
):
    pb = en_lotes(muros["Muro PB"], 1)
    _hoy(time_machine, 6)
    capturar(pb, 50)
    elegido = contrato(obra, control, ya_estimado=D("500"))
    con_alcance(elegido, muros["Muro PB"], D("1000"), 1)
    autorizado(elegido, control, direccion)

    _hoy(time_machine, 7)
    capturar(pb, 100)
    cambio = contratos.proponer_cambio(control, elegido, "Sale", contratos.Sale(pb))
    contratos.autorizar_cambio(direccion, cambio)

    assert contratos.monto(elegido) == D("1000")

    _hoy(time_machine, 8)
    la_caratula = estimaciones.borrador(elegido).caratula
    assert la_caratula.actual.importe == D("500.00")
    assert la_caratula.saldo_por_ejercer == D("0.00")


def test_en_borrador_y_por_autorizar_cuenta_con_el_paso_de_hoy_y_al_autorizarlo_no_cambia(
    obra, control, direccion, muros, capturar, time_machine
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 50)
    elegido = contrato(obra, control, ya_estimado=D("300"))
    con_alcance(elegido, pb, D("1000"), 1)
    con_alcance(elegido, n1, D("700"), 1)
    assert contratos.monto(elegido) == D("1500")  # 300 + 500 + 700, en borrador

    contratos.enviar(control, elegido)
    assert contratos.monto(elegido) == D("1500")  # por autorizar

    _hoy(time_machine, 7)
    capturar(en_lotes(pb, 1), 75)
    assert contratos.monto(elegido) == D("1250")  # sigue el paso de hoy: aún no hay base

    contratos.autorizar(direccion, elegido)
    elegido.refresh_from_db()
    assert contratos.monto(elegido) == D("1250")  # la cifra que dirección vio al autorizar

    _hoy(time_machine, 8)
    capturar(en_lotes(pb, 1), 100)
    assert contratos.monto(elegido) == D("1250")  # control: ya quedó en su paso base


# Lo que dicen las pantallas: la lista, el detalle y la carátula, la misma cifra.


def _url(nombre, *args):
    return reverse(f"subcontratos:{nombre}", args=args)


def _texto(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


@pytest.fixture
def que_ya_iba(obra, control, direccion, muros, capturar, time_machine):
    """Traía 500 estimados y sigue una fila de 1,000 que entró en 50 %: su monto es 1,000."""
    pb = muros["Muro PB"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 50)
    elegido = con_alcance(contrato(obra, control, ya_estimado=D("500")), pb, D("1000"), 1)
    return autorizado(elegido, control, direccion)


def test_la_lista_el_detalle_y_la_caratula_dicen_la_misma_cifra(client, obra, control, que_ya_iba):
    client.force_login(control)

    lista = client.get(_url("contratos", obra.pk)).text
    detalle = client.get(_url("contrato", que_ya_iba.pk)).text
    borrador = client.get(_url("borrador", que_ya_iba.pk)).text

    assert "$1,000.00" in elemento(lista, "[data-monto-en-la-lista]")
    assert _texto(elemento(detalle, "[data-monto-del-titulo]")) == "$1,000.00 monto sin IVA"
    assert _texto(elemento(detalle, "[data-monto-en-el-resumen]")) == "$1,000.00"
    assert "Total $1,000.00" in _texto(elemento(detalle, "[data-total-del-alcance]"))
    assert _texto(elemento(borrador, "[data-monto-del-contrato]")) == "$1,000.00"


def test_la_lista_dice_cada_monto_sin_una_consulta_por_contrato(client, obra, control, muros):
    con_alcance(contrato(obra, control), muros["Muro PB"], D("1000"), 1)
    client.force_login(control)

    def consultas_y_montos() -> tuple[int, list[str]]:
        with CaptureQueriesContext(connection) as hechas:
            html = client.get(_url("contratos", obra.pk)).text
        return len(hechas), [_texto(m) for m in elementos(html, "[data-monto-en-la-lista]")]

    consultas_y_montos()  # lo que se queda en la sesión
    con_uno, montos_con_uno = consultas_y_montos()
    con_alcance(contrato(obra, control), muros["Muro N1"], D("700"), 1, 2)
    con_alcance(contrato(obra, control, ya_estimado=D("50")), muros["Muro N2"], D("100"), 3)

    con_tres, montos_con_tres = consultas_y_montos()

    assert montos_con_uno == ["$1,000.00"]
    assert montos_con_tres == ["$1,000.00", "$1,400.00", "$150.00"]
    assert con_tres == con_uno


def test_el_pie_del_alcance_muestra_lo_ya_estimado_para_que_la_suma_se_pueda_leer(
    client, control, que_ya_iba
):
    client.force_login(control)

    html = client.get(_url("contrato", que_ya_iba.pk)).text

    (renglon,) = elementos(html, "[data-renglon]")
    assert _texto(elemento(renglon, "[data-monto-del-renglon]")) == (
        "$500.00 descuenta $500.00 ya hechos en 1 lote"
    )
    assert _texto(elemento(html, "[data-ya-estimado-en-el-pie]")) == (
        "Ya estimado a la fecha de alta $500.00"
    )
    assert "Total $1,000.00" in _texto(elemento(html, "[data-total-del-alcance]"))


def test_sin_ya_estimado_el_pie_del_alcance_solo_lleva_el_total(
    client, obra, control, direccion, muros
):
    elegido = con_alcance(contrato(obra, control), muros["Muro PB"], D("1000"), 1)
    autorizado(elegido, control, direccion)
    client.force_login(control)

    html = client.get(_url("contrato", elegido.pk)).text

    assert "Total $1,000.00" in _texto(elemento(html, "[data-total-del-alcance]"))  # control
    assert elementos(html, "[data-ya-estimado-en-el-pie]") == []


def test_sin_costos_el_pie_del_alcance_no_dice_lo_ya_estimado(client, obra, direccion, que_ya_iba):
    sin_costos = crear_usuario("sin-costos")
    rol = Rol.objects.create(nombre="Solo contratos", permisos=["subcontratos.ver"])
    asignar_rol(direccion, sin_costos, rol, obra)
    client.force_login(sin_costos)

    html = client.get(_url("contrato", que_ya_iba.pk)).text

    assert "Muro PB" in elemento(html, "[data-renglon]")  # control: sí ve el alcance
    assert elementos(html, "[data-ya-estimado-en-el-pie]") == []
    assert "500.00" not in html


def test_el_contrato_en_borrador_dice_el_monto_con_el_paso_de_hoy_en_la_lista_y_en_el_detalle(
    client, obra, control, muros, capturar, time_machine
):
    pb = muros["Muro PB"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 25)
    elegido = con_alcance(contrato(obra, control, ya_estimado=D("100")), pb, D("1000"), 1)
    client.force_login(control)

    lista = client.get(_url("contratos", obra.pk)).text
    detalle = client.get(_url("contrato", elegido.pk)).text

    assert "$850.00" in elemento(lista, "[data-monto-en-la-lista]")
    assert _texto(elemento(detalle, "[data-monto-del-titulo]")) == "$850.00 monto sin IVA"
    assert _texto(elemento(detalle, "[data-monto-del-renglon]")) == (
        "$750.00 descuenta $250.00 ya hechos en 1 lote"
    )
    assert "Total $850.00" in _texto(elemento(detalle, "[data-total-del-alcance]"))


def test_en_borrador_y_por_autorizar_cada_lote_dice_desde_que_paso_cuenta_en_el_monto(
    client, obra, control, direccion, muros, capturar, time_machine
):
    pb = muros["Muro PB"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 25)
    capturar(en_lotes(pb, 2), 50)
    elegido = con_alcance(contrato(obra, control), pb, D("1000"), 1, 2, 3)
    client.force_login(control)

    def lotes_y_monto() -> tuple[list[str], str]:
        html = client.get(_url("contrato", elegido.pk)).text
        (renglon,) = elementos(elemento(html, "[data-alcance]"), "[data-renglon]")
        lotes = [_texto(li) for li in elementos(renglon, "[data-lote-del-alcance]")]
        return lotes, _texto(elemento(renglon, "[data-monto-del-renglon]"))

    assert lotes_y_monto() == (
        [
            "Entrega de Edificio 1 · desde 25 % hoy",
            "Entrega de Edificio 2 · desde 50 % hoy",
            "Entrega de Edificio 3",  # sin avance: cuenta completo
        ],
        "$2,250.00 descuenta $750.00 ya hechos en 2 lotes",  # 750 + 500 + 1,000
    )

    contratos.enviar(control, elegido)
    _hoy(time_machine, 7)
    capturar(en_lotes(pb, 1), 75)
    assert lotes_y_monto() == (
        [
            "Entrega de Edificio 1 · desde 75 % hoy",
            "Entrega de Edificio 2 · desde 50 % hoy",
            "Entrega de Edificio 3",
        ],
        # El monto bajó con el avance: 250 + 500 + 1,000.
        "$1,750.00 descuenta $1,250.00 ya hechos en 2 lotes",
    )

    contratos.autorizar(direccion, elegido)
    assert lotes_y_monto() == (  # control: autorizado, cuenta desde su paso base
        [
            "Entrega de Edificio 1 · base 75 % desde el 7 Oct 2026",
            "Entrega de Edificio 2 · base 50 % desde el 7 Oct 2026",
            "Entrega de Edificio 3 · base 0 % desde el 7 Oct 2026",
        ],
        "$1,750.00 descuenta $1,250.00 ya hechos en 2 lotes",
    )


def test_lo_que_descuenta_el_monto_explica_por_que_no_es_el_precio_por_los_lotes(
    client, obra, control, direccion, muros, accesos, capturar, time_machine
):
    """Ocho mil quinientos por lote en dos lotes son $17,000.00: el monto es $14,875.00 porque uno
    ya va en 25 %. El renglón sin avance no descuenta nada, el de una posición sin lotes no dice
    en cuántos, y quien no ve costos no lee ninguna cifra."""
    pb, sin_lotes = muros["Muro PB"], vigente.posiciones(accesos)[0]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 25)
    capturar(list(sin_lotes.partidas), 50)
    elegido = con_alcance(contrato(obra, control), pb, D("8500"), 1, 2)
    con_alcance(elegido, muros["Muro N3"], D("300"), 1)
    contratos.editar(
        control, elegido, contratos.Entra(sin_lotes.clave, sin_lotes.partidas, D("640"))
    )
    contratos.enviar(control, elegido)
    sin_costos = crear_usuario("sin-costos")
    rol = Rol.objects.create(nombre="Solo contratos", permisos=["subcontratos.ver"])
    asignar_rol(direccion, sin_costos, rol, obra)

    client.force_login(direccion)
    html = client.get(_url("contrato", elegido.pk)).text
    client.force_login(sin_costos)
    de_quien_no_los_ve = client.get(_url("contrato", elegido.pk)).text

    montos = {
        _texto(elemento(r, "[data-posicion]")): _texto(elemento(r, "[data-monto-del-renglon]"))
        for r in elementos(html, "[data-renglon]")
    }
    assert montos == {
        "Muro PB": "$14,875.00 descuenta $2,125.00 ya hechos en 1 lote",
        "Muro N3": "$300.00",
        sin_lotes.nombre: "$320.00 descuenta $320.00 ya hechos",
    }
    assert "Muro PB" in elemento(de_quien_no_los_ve, "[data-alcance]")  # control
    assert "ya hechos" not in de_quien_no_los_ve and "2,125.00" not in de_quien_no_los_ve

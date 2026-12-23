"""El aviso de lo ya estimado que hoy no se propone dice la causa solo cuando el código la sabe
(#475): si la unidad se sigue contando y alguna de sus partidas bajó, lo dice; si hoy el concepto ya
no la cuenta (se quitó la vivienda del lote), no le inventa una bajada. Y antes de cobrarla: la que
entra terminada al fin del periodo y una captura posterior bajó avisa a cuánto está hoy. Cada aviso
lleva su marca, y las pruebas los separan por ella. Con datos inventados."""

import datetime
import re

import pytest
from django.urls import reverse

from cobro import borradores, emision
from cobro.tests.utiles import capturar, emitir, ligado
from presupuesto import viviendas
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

BAJO = "alguna de sus partidas no está al 100 %"
NO_CUENTA = "hoy no se cuenta en este concepto"


@pytest.fixture
def muro(obra, control, presupuesto, del_valle, lotes, muros, archivos_en_memoria):
    """«4.2.1 Muros» cuenta por vivienda, ligado a la PB (Norte y Sur), terminada en los Edificios
    1 y 2: cuatro viviendas."""
    viviendas.guardar_prototipo(control, presupuesto, {"PB": ["Norte", "Sur"]})
    concepto = ligado(del_valle, control, "vivienda", [muros["Muro PB"]])
    for lote in lotes[:2]:
        capturar(archivos_en_memoria, obra, control, lote, [muros["Muro PB"]])
    return concepto


def _quitar_la_del_sur(lote):
    (sur,) = [v for v in viviendas.del_lote(lote).niveles[0].viviendas if v.orientacion == "Sur"]
    viviendas.quitar(sur)


def _del_concepto(client, borrador, concepto) -> str:
    html = client.get(reverse("cobro:borrador", args=[borrador.pk])).text
    return elemento(html, f"[data-concepto={concepto.pk}]")


def _de_quien(avisos) -> list[str]:
    """«lote · unidad» de cada aviso, en su orden."""
    return [re.search(r">([^<·]+ · PB \w+) ", a)[1] for a in avisos]


def test_la_vivienda_cobrada_que_se_quito_del_lote_no_avisa_una_bajada_y_la_que_bajo_si(
    client, obra, control, del_valle, lotes, muros, muro, archivos_en_memoria
):
    emitir(borradores.crear(control, del_valle))
    _quitar_la_del_sur(lotes[0])
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro PB"]], 75)
    client.force_login(control)

    concepto = _del_concepto(client, borradores.crear(control, del_valle), muro)

    no_cuentan = elementos(concepto, "[data-ya-estimada-que-no-cuenta]")
    bajaron = elementos(concepto, "[data-ya-estimada-que-bajo]")
    assert _de_quien(no_cuentan) == [f"{lotes[0].nombre} · PB Sur"]
    (quitada,) = no_cuentan
    assert NO_CUENTA in quitada
    assert "ya se estimó en la 1" in quitada
    assert "No se vuelve a proponer ni se descuenta." in quitada
    assert BAJO not in quitada
    # Control: las del Edificio 2 se siguen contando y su PB bajó al 75 %; la del Norte del
    # Edificio 1 sigue al 100 %, sin aviso.
    assert _de_quien(bajaron) == [f"{lotes[1].nombre} · PB Norte", f"{lotes[1].nombre} · PB Sur"]
    for bajo in bajaron:
        assert BAJO in bajo
        assert NO_CUENTA not in bajo


def test_la_precargada_que_se_quito_del_lote_no_avisa_una_bajada_y_la_que_bajo_si(
    client, obra, control, del_valle, lotes, muros, muro, archivos_en_memoria
):
    cancelada = emitir(borradores.crear(control, del_valle))
    nuevo = emision.cancelar(control, cancelada, "Revisar")
    _quitar_la_del_sur(lotes[0])
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro PB"]], 75)
    client.force_login(control)

    concepto = _del_concepto(client, nuevo, muro)

    no_cuentan = elementos(concepto, "[data-precargada-que-no-cuenta]")
    sin_terminar = elementos(concepto, "[data-precargada-sin-terminar]")
    assert _de_quien(no_cuentan) == [f"{lotes[0].nombre} · PB Sur"]
    (quitada,) = no_cuentan
    assert NO_CUENTA in quitada
    assert "viene de la estimación cancelada" in quitada
    assert "Entra precargada: exclúyela si no se cobra." in quitada
    assert BAJO not in quitada
    # Control: las del Edificio 2 se siguen contando y su PB bajó al 75 %; la del Norte del
    # Edificio 1 sigue al 100 %, sin aviso.
    assert _de_quien(sin_terminar) == [
        f"{lotes[1].nombre} · PB Norte",
        f"{lotes[1].nombre} · PB Sur",
    ]
    for bajo in sin_terminar:
        assert BAJO in bajo
        assert NO_CUENTA not in bajo


# Lo que se bajó después del fin del periodo.

DESPUES = "[data-bajo-despues-del-periodo]"


def _hoy(time_machine, dia):
    time_machine.move_to(datetime.datetime(2026, 11, dia, 18, tzinfo=datetime.UTC), tick=False)


def _del_1_al_15(quien, contrato):
    """El borrador de la primera quincena de noviembre."""
    borrador = borradores.crear(quien, contrato)
    borradores.cambiar(
        borrador, inicio=datetime.date(2026, 11, 1), fin=datetime.date(2026, 11, 15), viviendas=None
    )
    return borrador


def test_la_que_se_bajo_despues_del_periodo_avisa_a_cuanto_esta_hoy_y_sigue_entrando(
    client, obra, control, del_valle, lotes, muros, archivos_en_memoria, time_machine
):
    """La PB de los Edificios 1 y 2 terminó el 10; el 16 la del 1 se corrigió a 75 %, y el borrador
    del 1 al 15 se arma el 17."""
    concepto = ligado(del_valle, control, "nivel", [muros["Muro PB"]])
    _hoy(time_machine, 10)
    for lote in lotes[:2]:
        capturar(archivos_en_memoria, obra, control, lote, [muros["Muro PB"]])
    _hoy(time_machine, 16)
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]], 75)
    _hoy(time_machine, 17)
    borrador = _del_1_al_15(control, del_valle)
    client.force_login(control)

    fila = _del_concepto(client, borrador, concepto)

    # Solo la del Edificio 1: la del 2 sigue al 100 %.
    aviso = (
        f"{lotes[0].nombre} · PB se terminó en el periodo, pero hoy está al 75 %: exclúyela si no "
        "se cobra."
    )
    assert [texto(a) for a in elementos(fila, DESPUES)] == [aviso]
    casillas = re.findall(r'<input type="checkbox" name="unidad" value="([^"]*)"([^>]*)>', fila)
    assert casillas == [(f"{lote.pk}|PB|", " checked") for lote in lotes[:2]]

    # También en el que nace de cancelarla, una sola vez.
    nuevo = emision.cancelar(control, emitir(borrador), "Revisar")
    fila = _del_concepto(client, nuevo, concepto)
    assert [texto(a) for a in elementos(fila, DESPUES)] == [aviso]
    assert elementos(fila, "[data-precargada-sin-terminar]") == []

    # Excluida, ya no hay de qué avisar.
    borradores.elegir_unidades(nuevo, concepto, excluidas=[(lotes[0], "PB", "")])
    assert elementos(_del_concepto(client, nuevo, concepto), DESPUES) == []


def test_la_de_varias_partidas_dice_el_paso_de_la_mas_atrasada(
    client, obra, control, del_valle, lotes, muros, archivos_en_memoria, time_machine
):
    suyos = [muros["Muro PB"], muros["Muro N1"], muros["Muro N2"]]
    concepto = ligado(del_valle, control, "edificio", suyos)
    _hoy(time_machine, 10)
    capturar(archivos_en_memoria, obra, control, lotes[0], suyos)
    _hoy(time_machine, 16)
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro N1"]], 50)
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro N2"]], 75)
    client.force_login(control)

    fila = _del_concepto(client, _del_1_al_15(control, del_valle), concepto)

    (aviso,) = elementos(fila, DESPUES)
    assert texto(aviso) == (
        f"{lotes[0].nombre} · Lote completo se terminó en el periodo, pero hoy una de sus partidas "
        "está al 50 %: exclúyela si no se cobra."
    )


def test_la_precargada_que_ya_avisa_que_no_esta_terminada_no_lo_dice_dos_veces(
    client, obra, control, del_valle, lotes, muros, muro, archivos_en_memoria
):
    """Cancelada el mismo día en que bajó: ni al fin del periodo está terminada."""
    nuevo = emision.cancelar(control, emitir(borradores.crear(control, del_valle)), "Revisar")
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro PB"]], 75)
    client.force_login(control)

    fila = _del_concepto(client, nuevo, muro)

    assert len(elementos(fila, "[data-precargada-sin-terminar]")) == 2  # control: Norte y Sur
    assert elementos(fila, DESPUES) == []

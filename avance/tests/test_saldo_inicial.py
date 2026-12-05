"""Saldo inicial de avance (#195): el paso de cada partida de control en cada lote a la fecha de
corte de una obra en curso. Control de obra lo abre (a lo más uno por obra y solo sin capturas),
lo captura lote por lote y lo cierra una vez; mientras está abierto nadie captura avance.

En la obra sintética (`compras.tests.utiles.arboleda`) cada «Entrega de Edificio n» es un lote
con «Cimentación» y «Muros» como partidas de control, en ese orden."""

import datetime

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

from avance import capturas, saldo_inicial
from avance.models import PasoDelSaldoInicial, SaldoInicialDeAvance
from avance.saldo_inicial import SaldoRechazado
from avance.tests.utiles import el_maistro
from compras.tests.utiles import arboleda
from cuentas.models import Cambio
from obras.tests.utiles import asignar, crear_usuario
from presupuesto import partidas
from presupuesto.tests.utiles import (
    con_el_firme_en_su_edificio,
    muros_del_3_en_el_edificio_4,
    muros_dentro_de_la_cimentacion,
    partida_de_opus,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def control(g):
    usuario = crear_usuario("control-del-saldo")
    asignar(usuario, "control-de-obra", g.obra)
    return usuario


def test_con_el_saldo_abierto_nadie_captura_en_esa_obra_y_si_en_otra(
    g, control, archivos_en_memoria
):
    otra = arboleda(obra="Bosques Arboleda II", sufijo="-2")

    saldo_inicial.abrir(control, g.obra)

    with pytest.raises(capturas.CapturaRechazada, match="saldo inicial"):
        capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=el_maistro(g.obra)
        )
    assert capturar_con_foto(
        archivos_en_memoria,
        otra.residente,
        otra.obra,
        [otra.muros(1)],
        50,
        maistro=el_maistro(otra.obra),
    )


def test_con_el_saldo_abierto_lo_que_no_se_captura_dice_su_porque_antes_que_el_del_saldo(
    g, control, archivos_en_memoria
):
    """La partida se valida antes del candado y el saldo, bajo él. De las dos maneras se rechaza."""
    saldo_inicial.abrir(control, g.obra)
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())  # los del Edificio 1, pendientes

    with pytest.raises(capturas.CapturaRechazada, match="pendiente para control de obra"):
        capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=el_maistro(g.obra)
        )
    with pytest.raises(capturas.CapturaRechazada, match="saldo inicial"):
        capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [g.muros(3)], 50, maistro=el_maistro(g.obra)
        )
    assert capturas.pasos([g.muros(1), g.muros(3)]) == {
        (g.muros(1).pk, g.muros(1).lote_id): 0,
        (g.muros(3).pk, g.muros(3).lote_id): 0,
    }


def test_no_se_abre_si_la_obra_ya_tiene_una_captura_de_avance(g, control, archivos_en_memoria):
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 25, maistro=el_maistro(g.obra)
    )

    with pytest.raises(SaldoRechazado, match="ya tiene capturas de avance"):
        saldo_inicial.abrir(control, g.obra)
    assert saldo_inicial.de(g.obra) is None


def test_no_se_abre_un_segundo_saldo_inicial(g, control):
    saldo_inicial.abrir(control, g.obra)

    with pytest.raises(SaldoRechazado, match="ya tiene su saldo inicial"):
        saldo_inicial.abrir(control, g.obra)


def _guardar_lote(g, edificio: int, paso: int):
    muros = g.muros(edificio)
    saldo_inicial.guardar(g.presupuesto, muros.lote, {g.cimentacion(edificio): paso, muros: paso})


def test_se_guarda_lote_por_lote_y_se_retoma_con_sus_pasos(g, control):
    saldo_inicial.abrir(control, g.obra)

    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.cimentacion(1): 100, g.muros(1): 50})
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.muros(1): 75})

    filas = saldo_inicial.filas(g.presupuesto, g.muros(1).lote)
    assert [(f.partida, f.paso) for f in filas] == [(g.cimentacion(1), 100), (g.muros(1), 75)]
    assert [f.paso for f in saldo_inicial.filas(g.presupuesto, g.muros(2).lote)] == [0, 0]
    assert capturas.pasos([g.muros(1)]) == {(g.muros(1).pk, g.muros(1).lote_id): 0}


def test_cerrar_crea_capturas_solo_de_lo_que_paso_de_0_con_la_fecha_de_corte(
    g, control, time_machine
):
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    saldo_inicial.abrir(control, g.obra)
    _guardar_lote(g, 1, 100)
    _guardar_lote(g, 3, 0)

    creadas = saldo_inicial.cerrar(control, g.obra).capturas

    assert sorted((c.partida.pk, c.paso) for c in creadas) == sorted(
        [(g.cimentacion(1).pk, 100), (g.muros(1).pk, 100)]
    )
    for captura in creadas:
        assert captura.fecha == g.obra.fecha_de_corte == datetime.date(2026, 10, 1)
        assert captura.saldo_inicial
        assert captura.lote == g.muros(1).lote
        assert (captura.motivo, list(captura.fotos.all())) == ("", [])
    assert capturas.pasos([g.muros(3)]) == {(g.muros(3).pk, g.muros(3).lote_id): 0}
    assert not saldo_inicial.abierto(g.obra)


def test_cerrado_no_se_reabre_y_se_corrige_con_capturas_de_hoy(
    g, control, time_machine, archivos_en_memoria
):
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    saldo_inicial.abrir(control, g.obra)
    _guardar_lote(g, 1, 75)
    saldo_inicial.cerrar(control, g.obra)

    with pytest.raises(SaldoRechazado, match="ya tiene su saldo inicial"):
        saldo_inicial.abrir(control, g.obra)
    with pytest.raises(SaldoRechazado, match="ya se cerró"):
        _guardar_lote(g, 2, 50)
    with pytest.raises(SaldoRechazado, match="ya se cerró"):
        saldo_inicial.cerrar(control, g.obra)

    (captura,) = capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(2)], 25, maistro=el_maistro(g.obra)
    )
    assert (captura.fecha, captura.saldo_inicial) == (datetime.date(2026, 10, 20), False)
    (corregida,) = capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 100, maistro=el_maistro(g.obra)
    )
    assert corregida.fecha == datetime.date(2026, 10, 20)
    assert [c.saldo_inicial for c in capturas.historial(g.muros(1), g.muros(1).lote)] == [
        False,
        True,
    ]


def test_despues_de_cerrar_una_partida_nueva_arranca_en_0_y_se_captura_con_la_fecha_de_hoy(
    time_machine,
    archivos_en_memoria,
):
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    g = arboleda(con_partidas=False)
    control = crear_usuario("control-del-saldo")
    asignar(control, "control-de-obra", g.obra)
    partidas.elegir(control, g.presupuesto, [renglon_de_opus(g.presupuesto, 23)])  # Cimentación
    saldo_inicial.abrir(control, g.obra)
    saldo_inicial.guardar(g.presupuesto, g.cimentacion(1).lote, {g.cimentacion(1): 100})
    saldo_inicial.cerrar(control, g.obra)

    partidas.elegir(control, g.presupuesto, [renglon_de_opus(g.presupuesto, 21)])  # Muros
    muros = g.muros(1)

    assert capturas.pasos([muros]) == {(muros.pk, muros.lote_id): 0}
    (captura,) = capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 50, maistro=el_maistro(g.obra)
    )
    assert (captura.fecha, captura.saldo_inicial) == (datetime.date(2026, 10, 20), False)


def test_no_se_cierra_mientras_la_obra_tenga_partidas_pendientes_para_control_de_obra(g, control):
    saldo_inicial.abrir(control, g.obra)
    _guardar_lote(g, 1, 50)
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())  # Muros queda en Cimentación

    with pytest.raises(SaldoRechazado, match="pendiente para control de obra"):
        saldo_inicial.cerrar(control, g.obra)
    assert saldo_inicial.abierto(g.obra)

    partidas.quitar(control, g.muros(1))  # control de obra resuelve: quita una de las dos
    cierre = saldo_inicial.cerrar(control, g.obra)
    assert [(c.partida, c.paso) for c in cierre.capturas] == [(g.cimentacion(1), 50)]


def test_al_cerrar_dice_cuantas_guardadas_se_omitieron_por_retiradas(g, control):
    saldo_inicial.abrir(control, g.obra)
    _guardar_lote(g, 1, 25)
    _guardar_lote(g, 3, 50)
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())  # el lote del Edificio 3 se va

    cierre = saldo_inicial.cerrar(control, g.obra)

    assert len(cierre.capturas) == 2  # las del Edificio 1
    assert cierre.omitidas == 2  # Cimentación y Muros en el lote retirado


def test_con_una_replica_fuera_de_los_lotes_el_cierre_se_rechaza_y_no_queda_en_el_historial(
    g, control
):
    """Muros del 2, una réplica, sube arriba de los lotes: queda pendiente (#486) y el saldo no se
    cierra. Cuando una versión la regresa a su lote, su guardada entra: dos del Edificio 1 y ella,
    3 capturas; el lote del 3 se fue con sus dos, 2 omitidas."""
    saldo_inicial.abrir(control, g.obra)
    _guardar_lote(g, 1, 25)
    saldo_inicial.guardar(g.presupuesto, g.muros(2).lote, {g.muros(2): 50})
    _guardar_lote(g, 3, 75)
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4(arriba=11))

    with pytest.raises(SaldoRechazado, match="«Muros»: pendiente para control de obra"):
        saldo_inicial.cerrar(control, g.obra)
    assert saldo_inicial.abierto(g.obra)
    assert not Cambio.objects.filter(descripcion__startswith="Cerró").exists()
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())
    cierre = saldo_inicial.cerrar(control, g.obra)

    assert (g.muros(2), 50) in [(c.partida, c.paso) for c in cierre.capturas]
    cambio = Cambio.objects.first()
    assert cambio.descripcion == (
        "Cerró el saldo inicial de avance de Bosques Arboleda (3 capturas al 01/10/2026; "
        "2 omitidas por retiradas o movidas)."
    )
    assert cambio.detalle == {
        "obra": g.obra.pk,
        "capturas": 3,
        "omitidas": 2,
    }


def test_la_que_quedo_fuera_de_los_lotes_cuando_su_lote_del_saldo_se_retiro_no_deja_cerrar(
    control_firme,
):
    """Opus sube el Edificio 3 arriba del nivel de lotificación: su lote, el del saldo, se retira y
    su Firme, que cuelga directo de él, sigue vigente y sin lote. Queda pendiente (#486), así que
    el saldo no se cierra hasta que control de obra la resuelve; antes se cerraba y la nombraba
    como fuera de los lotes (#472). Control: quitada, el saldo cierra y la del Edificio 1 entra."""
    g, control = control_firme
    firme = partida_de_opus(34)
    saldo_inicial.abrir(control, g.obra)
    saldo_inicial.guardar(g.presupuesto, firme.lote, {firme: 50})
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.muros(1): 25})
    publicar_sintetico(g.obra, con_el_firme_en_su_edificio(edificio_3_arriba=True))
    assert partida_de_opus(34).lote is None

    with pytest.raises(SaldoRechazado) as rechazo:
        saldo_inicial.cerrar(control, g.obra)
    partidas.quitar(control, partida_de_opus(34))
    cierre = saldo_inicial.cerrar(control, g.obra)

    assert str(rechazo.value).startswith(
        "«Entrega de Edificio 3 › Firme de concreto»: pendiente para control de obra"
    )
    assert cierre.omitidas == 0
    assert [(c.partida, c.paso) for c in cierre.capturas] == [(g.muros(1), 25)]


@pytest.fixture
def control_firme():
    """Arboleda con «Muros» del Edificio 1 y el «Firme» del 3, que cuelga directo de él."""
    g = arboleda(contenido=con_el_firme_en_su_edificio(), con_partidas=False)
    del_sistema = get_user_model().objects.get(username="control")
    partidas.elegir(
        del_sistema,
        g.presupuesto,
        [renglon_de_opus(g.presupuesto, 21), renglon_de_opus(g.presupuesto, 34)],
    )
    usuario = crear_usuario("control-del-saldo")
    asignar(usuario, "control-de-obra", g.obra)
    return g, usuario


def test_sin_abrir_no_se_guarda_ni_se_cierra(g, control):
    with pytest.raises(SaldoRechazado, match="no tiene saldo inicial"):
        _guardar_lote(g, 1, 50)
    with pytest.raises(SaldoRechazado, match="no tiene saldo inicial"):
        saldo_inicial.cerrar(control, g.obra)


def test_solo_se_guardan_porcentajes_de_0_a_100_y_partidas_de_ese_lote(g, control):
    saldo_inicial.abrir(control, g.obra)

    with pytest.raises(SaldoRechazado, match="entero de 0 a 100"):
        saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.muros(1): 160})
    with pytest.raises(SaldoRechazado, match="no es de"):
        saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.muros(2): 50})


def test_no_se_cierra_antes_de_la_fecha_de_corte_y_si_el_dia_de_corte(g, control, time_machine):
    # 30 sep a las 23:30 en la obra (ya 1 oct en UTC): todavía es el día anterior al corte.
    time_machine.move_to(datetime.datetime(2026, 10, 1, 5, 30, tzinfo=datetime.UTC), tick=False)
    saldo_inicial.abrir(control, g.obra)
    _guardar_lote(g, 1, 50)

    with pytest.raises(SaldoRechazado) as rechazo:
        saldo_inicial.cerrar(control, g.obra)
    assert str(rechazo.value) == "Se cierra a partir del 01/10/2026, la fecha de corte de la obra."
    assert saldo_inicial.abierto(g.obra)
    assert capturas.pasos([g.muros(1)]) == {(g.muros(1).pk, g.muros(1).lote_id): 0}

    time_machine.move_to(datetime.datetime(2026, 10, 1, 6, 30, tzinfo=datetime.UTC), tick=False)
    cierre = saldo_inicial.cerrar(control, g.obra)
    assert sorted((c.partida.pk, c.paso) for c in cierre.capturas) == sorted(
        [(g.cimentacion(1).pk, 50), (g.muros(1).pk, 50)]
    )
    assert not saldo_inicial.abierto(g.obra)


# % libre de 0 a 100 (#22, spec #20): el saldo guarda cualquier % entero; la base, nada fuera.


def _paso_directo(g, control, paso):
    saldo = SaldoInicialDeAvance.objects.create(obra=g.obra, abierto_por=control)
    muros = g.muros(1)
    return PasoDelSaldoInicial.objects.create(
        saldo=saldo, partida=muros, lote=muros.lote, paso=paso
    )


@pytest.mark.parametrize("paso", [0, 100])
def test_la_base_guarda_un_paso_del_saldo_de_0_y_de_100(g, control, paso):
    _paso_directo(g, control, paso)

    assert list(PasoDelSaldoInicial.objects.values_list("paso", flat=True)) == [paso]


@pytest.mark.parametrize("paso", [101, -1])
def test_la_base_rechaza_un_paso_del_saldo_fuera_de_0_a_100(g, control, paso):
    with pytest.raises(IntegrityError), transaction.atomic():
        _paso_directo(g, control, paso)

    assert not PasoDelSaldoInicial.objects.exists()


def test_el_saldo_guarda_33_tal_cual_y_su_texto_dice_33_por_ciento(g, control):
    muros = g.muros(1)
    saldo_inicial.abrir(control, g.obra)

    saldo_inicial.guardar(g.presupuesto, muros.lote, {muros.pk: 33})

    (guardado,) = PasoDelSaldoInicial.objects.all()
    assert guardado.paso == 33
    assert str(guardado).endswith(": 33 %")


def test_el_saldo_rechaza_101_con_el_porque_del_porcentaje(g, control):
    muros = g.muros(1)
    saldo_inicial.abrir(control, g.obra)

    with pytest.raises(SaldoRechazado) as rechazo:
        saldo_inicial.guardar(g.presupuesto, muros.lote, {muros.pk: 101})

    assert str(rechazo.value) == "El avance es un % entero de 0 a 100."
    assert not PasoDelSaldoInicial.objects.exists()

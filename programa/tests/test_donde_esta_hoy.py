"""Lo que una versión sacó del lote dice dónde está hoy (#853): en la hoja del programa del lote
viejo, la partida movida dice su lote de hoy y la que quedó fuera de los lotes lo dice; «Retirada»
queda para la que ya no está en el presupuesto vigente. El rechazo de la de fuera dice que no se
programa, y «Cumplimiento del lote» dice lo mismo que la hoja. Caso base:
`programa.tests.utiles.barda_y_losa_programadas`. Hoy es el martes 20/10/2026 (`conftest`)."""

import datetime

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from avance import saldo_inicial
from avance.tests.utiles import el_maistro, publicar_la_version_de_barda_y_losa
from compras.tests.utiles import arboleda
from presupuesto.tests.utiles import muros_dentro_de_la_cimentacion, publicar_sintetico
from programa import semanas, suministros
from programa.tests.en_el_tiempo import el_dia
from programa.tests.utiles import (
    barda_y_losa_programadas,
    programado,
    programar,
    semana,
)
from tests.elementos import elemento, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

SE_CONSERVA = ": su programa se conserva, pero no se edita ni cuenta."


@pytest.fixture
def g():
    return barda_y_losa_programadas()


def _url(g) -> str:
    return reverse("programa:lote", args=[g.presupuesto.pk, g.e1.pk])


def _hoja(client, g) -> str:
    client.force_login(g.residente)
    return client.get(_url(g)).text


def _campo(partida) -> str:
    return f"paso-{partida.pk}-{semana(1).isoformat()}"


def _fila(html: str, partida) -> str:
    return elemento(html, f"#partida-{partida.pk}")


def _rotulo(html: str, partida) -> str:
    return texto(elemento(_fila(html, partida), "[data-por-que]"))


def test_la_fila_de_la_movida_dice_su_lote_de_hoy(client, g):
    publicar_la_version_de_barda_y_losa(g)

    html = _hoja(client, g)

    fila = _fila(html, g.muros_1)
    assert _rotulo(html, g.muros_1) == f"Ahora en Entrega de Edificio 2{SE_CONSERVA}"
    assert "Retirada" not in fila
    assert ">50 %<" in fila  # su programa, a la vista
    assert f'name="{_campo(g.muros_1)}"' not in fila


def test_la_fila_de_la_que_quedo_fuera_de_los_lotes_lo_dice(client, g):
    publicar_la_version_de_barda_y_losa(g)

    html = _hoja(client, g)

    fila = _fila(html, g.cimentacion_1)
    assert _rotulo(html, g.cimentacion_1) == f"Ahora fuera de los lotes{SE_CONSERVA}"
    assert "Retirada" not in fila
    assert ">25 %<" in fila
    assert f'name="{_campo(g.cimentacion_1)}"' not in fila


def test_retirada_queda_para_la_que_ya_no_esta_en_el_presupuesto_vigente(client, g):
    publicar_la_version_de_barda_y_losa(g)

    html = _hoja(client, g)

    assert _rotulo(html, g.barda) == f"Retirada{SE_CONSERVA}"
    assert ">75 %<" in _fila(html, g.barda)
    # Control: «Losa» sigue en la tabla del lote, con su campo y sin rótulo.
    losa = _fila(elemento(html, "#hoja-del-programa"), g.losa)
    assert f'name="{_campo(g.losa)}" value="50" checked' in losa
    assert "data-por-que" not in losa


def test_la_pendiente_para_control_de_obra_lo_sigue_diciendo(client):
    g = arboleda()
    muros, del_2 = g.muros(1), g.muros(2)
    for partida in (muros, del_2):
        programar(g.residente, g.obra, partida, 1, 50)
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())  # «Muros» del 1 queda pendiente
    client.force_login(g.residente)

    def hoja_de(partida) -> str:
        url = reverse("programa:lote", args=[g.presupuesto.pk, partida.lote_id])
        return client.get(url).text

    assert _rotulo(hoja_de(muros), muros) == f"Pendiente para control de obra{SE_CONSERVA}"
    # Control: «Muros» del Edificio 2, en su hoja, se programa y no lleva rótulo.
    fila = _fila(hoja_de(del_2), del_2)
    assert f'name="{_campo(del_2)}" value="50" checked' in fila
    assert "data-por-que" not in fila


def test_el_rechazo_de_la_que_quedo_fuera_dice_que_no_se_programa(client, g):
    _hoja(client, g)  # la hoja se abrió antes de la versión
    publicar_la_version_de_barda_y_losa(g)

    respuesta = client.post(_url(g), {_campo(g.cimentacion_1): "75", _campo(g.losa): "75"})

    assert texto(elemento(respuesta.text, "[data-rechazo]")) == (
        "«Cimentación» está fuera de los lotes: no se programa."
    )
    assert "ya es de otro lote" not in respuesta.text
    assert programado(g.losa) == {1: 50}
    assert programado(g.cimentacion_1, lote=g.e1) == {1: 25}
    # Control: el mismo envío, solo con «Losa», se guarda.
    assert client.post(_url(g), {_campo(g.losa): "75"}).status_code == 302
    assert programado(g.losa) == {1: 75}


def test_el_rechazo_de_la_movida_no_cambia(client, g):
    _hoja(client, g)
    publicar_la_version_de_barda_y_losa(g)

    respuesta = client.post(_url(g), {_campo(g.muros_1): "75"})

    assert texto(elemento(respuesta.text, "[data-rechazo]")) == (
        "«Muros · Entrega de Edificio 1» ya es de otro lote: se programa donde está hoy."
    )
    assert programado(g.muros_1, lote=g.e1) == {1: 50}


# «Cumplimiento del lote» de la semana programada (la del 26/10), ya congelada: hoy es el 27/10.


def _cumplimiento(client, g) -> str:
    url = reverse("programa:cumplimiento_del_lote", args=[g.presupuesto.pk, g.e1.pk])
    client.force_login(g.residente)
    return client.get(url, {"semana": semana(1).isoformat()}).text


def _renglon(html: str, partida) -> str:
    return elemento(elemento(html, "#contenido"), f"[data-partida={partida.pk}]")


def test_el_cumplimiento_del_lote_dice_donde_esta_hoy_lo_que_ya_no_es_del_lote(
    client, g, time_machine
):
    el_dia(time_machine, datetime.date(2026, 10, 27))
    publicar_la_version_de_barda_y_losa(g)

    html = _cumplimiento(client, g)

    no_cuenta = "No cuenta en el cumplimiento."
    for partida, etiqueta in (
        (g.muros_1, "Ahora en Entrega de Edificio 2"),
        (g.cimentacion_1, "Ahora fuera de los lotes"),
        (g.barda, "Retirada"),
    ):
        renglon = _renglon(html, partida)
        assert texto(elemento(renglon, "[data-marca]")) == etiqueta, partida
        assert no_cuenta in texto(renglon), partida
    # Control: «Losa» cuenta y no lleva esa etiqueta.
    losa = _renglon(html, g.losa)
    assert "data-marca" not in losa
    assert no_cuenta not in texto(losa)


def test_la_cifra_del_lote_no_cuenta_lo_que_ya_no_es_de_el_aunque_alcanzara_su_paso(
    client, g, time_machine, archivos_en_memoria
):
    """La cifra de siempre: solo «Losa» cuenta. «Muros», «Cimentación» y «Barda» alcanzaron su
    paso esperado antes de la versión y no cuentan como cumplidas ni como programadas; «Losa»,
    al 25 % de sus 50 %, no se cumplió (revisión de #853, P9)."""
    chuy = el_maistro(g.obra)
    for partida, paso in ((g.muros_1, 50), (g.cimentacion_1, 25), (g.barda, 75), (g.losa, 25)):
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [partida], paso, maistro=chuy)
    el_dia(time_machine, datetime.date(2026, 10, 27))
    publicar_la_version_de_barda_y_losa(g)

    html = _cumplimiento(client, g)

    resumen = texto(elemento(html, "[data-resumen-del-cumplimiento]"))
    assert "Cumplimiento 0 % cumplido 0 de 1 actividad cumplidas " in resumen
    # Control: «Muros» sí alcanzó su 50 %, y «Losa» se quedó en 25 %.
    assert "Esperado 50 % · alcanzado 50 %" in texto(_renglon(html, g.muros_1))
    assert "Esperado 50 % · alcanzado 25 % No cumplida" in texto(_renglon(html, g.losa))


def test_con_el_saldo_inicial_abierto_el_cumplimiento_del_lote_dice_lo_mismo(
    client, g, time_machine
):
    """Mientras control de obra captura el saldo inicial de avance, el cumplimiento no lee el paso
    alcanzado, pero la etiqueta de lo que ya no es del lote dice lo mismo que con el saldo
    cerrado (revisión de #853, V2 y P1)."""
    el_dia(time_machine, datetime.date(2026, 10, 27))
    publicar_la_version_de_barda_y_losa(g)
    saldo_inicial.abrir(get_user_model().objects.get(username="control"), g.obra)

    html = _cumplimiento(client, g)

    for partida, etiqueta in (
        (g.muros_1, "Ahora en Entrega de Edificio 2"),
        (g.cimentacion_1, "Ahora fuera de los lotes"),
        (g.barda, "Retirada"),
    ):
        assert texto(elemento(_renglon(html, partida), "[data-marca]")) == etiqueta, partida
    # Control: el saldo sí está abierto («Losa» espera, sin alcanzado ni estado) y no la etiqueta.
    losa = _renglon(html, g.losa)
    assert texto(losa) == "Losa Esperado 50 %"
    assert "data-marca" not in losa


# El programa de suministros de la semana programada, la del 26/10.


def _cargos_de_suministros(g) -> dict[tuple[int, str], object]:
    """{(pk de la partida, clave del insumo): cantidad} de lo que pide cada partida en la semana
    programada (`suministros.de_la_semana`)."""
    pedidas = suministros.de_la_semana(g.obra, semanas.de(g.obra, semana(1)))
    return {(c.partida.pk, s.insumo.clave): c.cantidad for s in pedidas for c in s.cargos}


def test_lo_que_ya_no_es_del_lote_no_pide_suministros(g):
    """El 50 % de «Muros» y el 25 % de «Cimentación» no cuentan en el programa de suministros;
    el 50 % de «Losa» sí, con lo mismo que antes de la versión (revisión de #853, P5)."""
    antes = _cargos_de_suministros(g)

    publicar_la_version_de_barda_y_losa(g)

    despues = _cargos_de_suministros(g)
    de_losa = {par: cantidad for par, cantidad in antes.items() if par[0] == g.losa.pk}
    assert despues == de_losa
    # Control: antes de la versión, las cuatro pedían.
    assert {pk for pk, _ in antes} == {p.pk for p in (g.muros_1, g.cimentacion_1, g.barda, g.losa)}

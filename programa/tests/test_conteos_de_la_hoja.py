"""Cuántas veces la hoja del programa de un lote arma el árbol del presupuesto y lee todas sus
partidas vigentes (`tests/consultas.py`), al abrir con algo sin cumplir la semana pasada y al
guardar: fijadas en el ticket #582 (2 árboles y 4 lecturas al abrir, 2 y 3 al guardar), ya sin
árbol con el #584 y con una sola lectura con el #586 (spec #581), y sin ninguna con el #606: la
hoja, la sugerencia y lo que se guarda preguntan cada una por sus partidas qué está pendiente,
sin leer las del resto del presupuesto (spec #599). Para que nadie las suba sin darse cuenta.
La hoja cuenta las partidas del presupuesto solo si el lote no tiene partidas ni actividades, para
saber a quién nombra el aviso (#800).

Hoy es el martes 20/10/2026 (`conftest`): la semana pasada es la del 12/10 y la siguiente, la
primera editable, la del 26/10 (`utiles.semana(1)`)."""

from unittest import mock

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_usuario
from presupuesto import partidas, vigente
from programa.tests.en_el_tiempo import DEL_12, programada_antes
from programa.tests.utiles import programado, semana
from tests.consultas import Conteo, anotar_consultas, contar
from tests.elementos import elemento, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _url_del_lote(partida) -> str:
    return reverse("programa:lote", args=[partida.presupuesto_id, partida.lote_id])


def _campo(partida, n: int) -> str:
    return f"paso-{partida.pk}-{semana(n).isoformat()}"


def _renglon(html: str, partida) -> str:
    return elemento(html, f"#partida-{partida.pk}")


def test_abrir_la_hoja_con_algo_sin_cumplir_no_arma_el_arbol_ni_lee_todas_las_partidas(
    client, time_machine, g
):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    programada_antes(time_machine, g.residente, g.obra, muros, DEL_12, 50)
    client.force_login(g.residente)

    with anotar_consultas() as consultas:
        respuesta = client.get(_url_del_lote(muros))

    assert respuesta.status_code == 200
    assert contar(consultas) == Conteo(arboles=0, lecturas=0)
    sugerida = texto(elemento(respuesta.text, "[data-sugerencia]"))
    assert "Muros Alcanzó 0 % al 18/10 50 %" in sugerida
    assert "Muros" in texto(_renglon(respuesta.text, muros))
    assert "Cimentación" in texto(_renglon(respuesta.text, cimentacion))
    # Control: la Cimentación del lote está en la hoja, pero no se le sugiere nada.
    assert f'name="{_campo(cimentacion, 1)}"' in _renglon(respuesta.text, cimentacion)
    assert "Cimentación" not in sugerida


def _conteos_de_partidas(consultas) -> int:
    """Cuántas consultas cuentan en la base las partidas de control del presupuesto en su versión
    vigente: `vigente.cuantas_partidas` y la que hace `vigente.pendientes` para saber si se le
    pregunta por todas, que es la misma."""
    return sum(
        c.sql.startswith('SELECT COUNT(*) AS "__count" FROM "presupuesto_partidadecontrol"')
        for c in consultas
    )


def test_la_hoja_de_un_lote_con_partidas_no_las_cuenta(client, g):
    muros = g.muros(1)
    client.force_login(g.residente)

    with (
        anotar_consultas() as consultas,
        mock.patch.object(vigente, "cuantas_partidas", wraps=vigente.cuantas_partidas) as cuenta,
    ):
        respuesta = client.get(_url_del_lote(muros))

    assert respuesta.status_code == 200
    assert contar(consultas) == Conteo(arboles=0, lecturas=0)
    assert _conteos_de_partidas(consultas) == 1  # la de `pendientes`, como hoy
    assert cuenta.call_count == 0  # sus partidas ya dicen que el presupuesto tiene
    assert "data-sin-partidas" not in respuesta.text
    assert "Muros" in texto(_renglon(respuesta.text, muros))  # control: la hoja trae sus partidas


def test_la_hoja_de_un_lote_sin_partidas_las_cuenta_una_vez(client, g):
    control = crear_usuario("control-del-lote")
    asignar(control, "control-de-obra", g.obra)
    lote = g.muros(3).lote
    for partida in (g.cimentacion(3), g.muros(3)):
        partidas.quitar(control, partida)
    client.force_login(g.residente)

    with (
        anotar_consultas() as consultas,
        mock.patch.object(vigente, "cuantas_partidas", wraps=vigente.cuantas_partidas) as cuenta,
    ):
        respuesta = client.get(reverse("programa:lote", args=[g.presupuesto.pk, lote.pk]))

    assert respuesta.status_code == 200
    assert contar(consultas) == Conteo(arboles=0, lecturas=0)
    assert _conteos_de_partidas(consultas) == 1  # la de `cuantas_partidas`, como hoy
    assert cuenta.call_count == 1
    assert "Entrega de Edificio 3 aún no tiene" in texto(
        elemento(respuesta.text, "[data-sin-partidas]")
    )


def test_guardar_la_hoja_no_arma_el_arbol_ni_lee_todas_las_partidas(client, g):
    """Solo la petición que guarda, sin la hoja a la que vuelve."""
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    client.force_login(g.residente)
    url = _url_del_lote(cimentacion)

    with anotar_consultas() as consultas:
        respuesta = client.post(url, {_campo(cimentacion, 1): "25"})

    assert respuesta.status_code == 302
    assert respuesta.url == url
    assert contar(consultas) == Conteo(arboles=0, lecturas=0)
    assert programado(cimentacion) == {1: 25}
    assert programado(muros) == {}


def test_lo_que_se_rechaza_al_guardar_no_lee_todas_las_partidas_y_se_dice_en_la_hoja(
    client, g, archivos_en_memoria
):
    """Un envío armado a mano: la hoja ya no ofrece el 50 % a «Muros», que va al 50 %."""
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 50, maistro=el_maistro(g.obra)
    )
    client.force_login(g.residente)

    with anotar_consultas() as consultas:
        respuesta = client.post(
            _url_del_lote(muros), {_campo(muros, 1): "50", _campo(cimentacion, 1): "25"}
        )

    assert respuesta.status_code == 200
    assert contar(consultas) == Conteo(arboles=0, lecturas=0)
    assert "debe superar su avance (50 %)." in texto(elemento(respuesta.text, "[data-rechazo]"))
    assert programado(muros) == {}
    assert programado(cimentacion) == {}  # todo o nada

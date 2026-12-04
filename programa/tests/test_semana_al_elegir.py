"""La «Semana» del cumplimiento sin JavaScript (spec #654, ticket #656): en las tres pantallas
(la obra, el presupuesto y el lote) su formulario llega marcado para
`static/js/recargar-al-elegir.js`, con «Ver» dentro y sin ocultar, y pedir otra semana da su
cumplimiento como hoy, con la manzana que se filtró. Con JavaScript, el selector se envía solo: lo
vigila `test_semana_al_elegir_en_navegador.py`.

Los datos (`dos_semanas`): Arboleda con sus lotes clasificados (`utiles.clasificar`: el Edificio
1 en la Manzana 2 y la Primera etapa, el 2 en la Manzana 10 y el 3 en la Manzana 2). La semana del
12/10, Muros y Cimentación de los Edificios 1 y 2 y Muros del 3 al 25, y solo las dos del 1
alcanzaron: 2 de 5, 40 % (en la Manzana 2, 2 de 3). La del 19/10, la en curso, Muros y Cimentación
del 1 al 50, Muros del 2 al 50 y Cimentación del 3 al 25, y solo Muros del 2 no alcanzó: 3 de 4,
75 % (en la Manzana 2, 3 de 3). Hoy es el martes 20/10/2026 (`conftest`)."""

import datetime

import pytest
from django.urls import reverse

from compras.tests.utiles import arboleda
from presupuesto import vigente
from presupuesto.models import Manzana
from programa.tests.en_el_tiempo import DEL_12, DEL_19, HOY, capturado_el, programada_antes
from programa.tests.utiles import clasificar
from tests.elementos import elemento, elementos, texto
from tests.recargar_al_elegir import MARCA, BotonDelSelector, botones_del_selector, carga_el_script

pytestmark = pytest.mark.django_db


@pytest.fixture
def dos_semanas(time_machine, archivos_en_memoria):
    g = arboleda()
    clasificar(g.obra, vigente.lotes(g.presupuesto))
    programadas = [
        (DEL_12, [(g.muros(1), 25), (g.cimentacion(1), 25), (g.muros(2), 25)]),
        (DEL_12, [(g.cimentacion(2), 25), (g.muros(3), 25)]),
        (DEL_19, [(g.muros(1), 50), (g.cimentacion(1), 50), (g.muros(2), 50)]),
        (DEL_19, [(g.cimentacion(3), 25)]),
    ]
    for inicio, partidas in programadas:
        for partida, paso in partidas:
            programada_antes(time_machine, g.residente, g.obra, partida, inicio, paso)
    capturas = [
        (datetime.date(2026, 10, 15), [g.muros(1), g.cimentacion(1)], 25),
        (HOY, [g.muros(1), g.cimentacion(1)], 50),
        (HOY, [g.cimentacion(3)], 25),
    ]
    for dia, cargos, paso in capturas:
        capturado_el(time_machine, archivos_en_memoria, dia, g.residente, g.obra, cargos, paso)
    g.manzana_2 = Manzana.objects.get(obra=g.obra, nombre="Manzana 2")
    return g


def pantallas(g) -> dict[str, str]:
    lote = g.muros(1).lote_id
    return {
        "obra": reverse("programa:cumplimiento", args=[g.obra.pk]),
        "presupuesto": reverse("programa:cumplimiento_del_presupuesto", args=[g.presupuesto.pk]),
        "lote": reverse("programa:cumplimiento_del_lote", args=[g.presupuesto.pk, lote]),
    }


@pytest.mark.parametrize("pantalla", ["obra", "presupuesto", "lote"])
def test_la_semana_trae_ver_dentro_de_su_formulario_sin_ocultar(client, dos_semanas, pantalla):
    g = dos_semanas
    client.force_login(g.residente)

    html = client.get(pantallas(g)[pantalla], {"semana": "2026-10-12"}).text

    # En la obra y el presupuesto, el filtro de lotes también va marcado (ticket #658).
    marcados = elementos(html, f"[{MARCA}]")
    de_la_semana = [f for f in marcados if 'name="semana" id="semana"' in f]
    assert len(de_la_semana) == 1
    assert botones_del_selector(de_la_semana[0]) == [BotonDelSelector("Ver", "submit", [])]
    assert botones_del_selector(html) == [BotonDelSelector("Ver", "submit", [])] * len(marcados)
    assert carga_el_script(html)


def _resumen(client, g, **consulta) -> str:
    client.force_login(g.residente)
    html = client.get(pantallas(g)["presupuesto"], consulta).text
    return texto(elemento(html, "[data-resumen-del-cumplimiento]"))


@pytest.mark.parametrize(
    ("semana", "cumplidas", "porcentaje"),
    [("2026-10-12", "2 de 5", "40 %"), ("2026-10-19", "3 de 4", "75 %")],
)
def test_sin_javascript_pedir_otra_semana_da_su_cumplimiento(
    client, dos_semanas, semana, cumplidas, porcentaje
):
    resumen = _resumen(client, dos_semanas, semana=semana)

    assert f"{porcentaje} cumplido" in resumen
    assert f"{cumplidas} actividades cumplidas" in resumen


@pytest.mark.parametrize(
    ("semana", "cumplidas", "porcentaje"),
    [("2026-10-12", "2 de 3", "66.7 %"), ("2026-10-19", "3 de 3", "100 %")],
)
def test_sin_javascript_otra_semana_con_la_manzana_2_da_la_de_la_manzana(
    client, dos_semanas, semana, cumplidas, porcentaje
):
    g = dos_semanas
    resumen = _resumen(client, g, semana=semana, manzana=g.manzana_2.pk)

    assert f"{porcentaje} cumplido" in resumen
    assert f"{cumplidas} actividades cumplidas" in resumen

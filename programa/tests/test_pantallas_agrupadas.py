"""Las pantallas del programa que listan lotes los agrupan según «Agrupar por» (#343, spec #329):
el programa de entregas del contrato, el programa semanal del presupuesto, la leyenda de entregas
(dentro de cada fecha), el cumplimiento del presupuesto (cada grupo con su cumplimiento, que suma
sus lotes) y los lotes de «Programar en varios lotes». Con «ninguno», planas. Cada lote dice su
manzana y su etapa fuera de las columnas que el celular oculta, salvo en «Programar en varios
lotes», donde cada lote dice solo su nombre (spec #620).

Los datos: Edificio 1 en la Manzana 2 y la Primera etapa, Edificio 2 en la Manzana 10 sin etapa
y Edificio 3 en la Manzana 2 sin etapa (la Manzana 2 no es consecutiva en el orden de los lotes,
y «Manzana 2» va antes que «Manzana 10» aunque el texto diga lo contrario); en las entregas, un
cuarto lote sin manzana ni etapa. Hoy es el martes 20/10/2026 (`conftest`)."""

import datetime
import re

import pytest
from django.urls import reverse

from cobro import contratos
from cobro.tests.utiles import contrato
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import con_edificios, publicar_sintetico
from programa import entregas
from programa.models import FechaComprometida
from programa.tests.en_el_tiempo import DEL_12, capturado_el, programada_antes
from programa.tests.utiles import clasificar, programado, programar, semana
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

DICIEMBRE = datetime.date(2026, 12, 15)
ENERO = datetime.date(2027, 1, 29)


def _html(respuesta) -> str:
    assert respuesta.status_code == 200
    return re.sub(r"\s+", " ", respuesta.content.decode())


def _grupos(html: str) -> list[str]:
    return re.findall(r'data-grupo="([^"]*)"', html)


def _lotes_del(html: str, selector: str) -> list[str]:
    return re.findall(r'data-lote="(\d+)"', elemento(html, selector))


def _pks(*lotes) -> list[str]:
    return [str(lote.pk) for lote in lotes]


# ───────────── El programa de entregas y su leyenda ─────────────


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def lotes(obra):
    presupuesto = publicar_sintetico(obra, con_edificios(4), nivel_de_lotificacion=2).presupuesto
    lotes = vigente.lotes(presupuesto)
    clasificar(obra, lotes)
    return vigente.lotes(presupuesto)


@pytest.fixture
def del_valle(obra, control, lotes):
    elegido = contrato(obra, quien=control)
    contratos.agregar_lotes(elegido, lotes)
    return elegido


def _entregas(contrato, **consulta):
    url = reverse("programa:entregas", args=[contrato.pk])
    return url + ("?" + "&".join(f"{k}={v}" for k, v in consulta.items()) if consulta else "")


def test_las_entregas_agrupan_por_etapa_si_la_obra_tiene_etapas_y_por_manzana_al_elegirla(
    client, control, lotes, del_valle
):
    client.force_login(control)

    por_omision = _html(client.get(_entregas(del_valle)))
    por_manzana = _html(client.get(_entregas(del_valle, agrupar="manzana")))

    assert _grupos(por_omision) == ["Primera etapa", "Sin etapa"]
    assert _lotes_del(por_omision, '[data-grupo="Primera etapa"]') == _pks(lotes[0])
    assert _lotes_del(por_omision, '[data-grupo="Sin etapa"]') == _pks(*lotes[1:])
    assert _grupos(por_manzana) == ["Manzana 2", "Manzana 10", "Sin manzana"]
    assert _lotes_del(por_manzana, '[data-grupo="Manzana 2"]') == _pks(lotes[0], lotes[2])
    banda = elemento(elemento(por_manzana, '[data-grupo="Manzana 2"]'), "[data-banda]")
    assert elemento(banda, "[data-cuenta]").endswith(">2</span>")


def test_con_ninguno_las_entregas_salen_planas_y_cada_lote_dice_su_manzana_y_su_etapa(
    client, control, lotes, del_valle
):
    client.force_login(control)

    plana = _html(client.get(_entregas(del_valle, agrupar="ninguno")))

    assert _grupos(plana) == []
    assert _lotes_del(plana, "[data-lotes]") == _pks(*lotes)
    celda = elemento(elemento(plana, f'[data-lote="{lotes[0].pk}"]'), "[data-clasificacion]")
    assert "Manzana 2 · Primera etapa" in celda and "celda--oculta" not in celda
    sin_ficha = elemento(elemento(plana, f'[data-lote="{lotes[3].pk}"]'), "[data-clasificacion]")
    assert "Sin manzana" in sin_ficha and "Sin etapa" in sin_ficha


def test_marcar_un_lote_agrupado_pone_la_fecha_solo_a_ese_y_vuelve_agrupada_igual(
    client, control, lotes, del_valle
):
    client.force_login(control)
    url = _entregas(del_valle, agrupar="manzana")

    formulario = _html(client.get(url))
    respuesta = client.post(url, {"lote": [lotes[2].pk], "fecha": "2026-12-15", "motivo": ""})

    casillas = re.findall(
        r'name="lote" value="(\d+)"', elemento(formulario, '[data-grupo="Manzana 2"]')
    )
    assert casillas == _pks(lotes[0], lotes[2])
    assert dict(FechaComprometida.objects.values_list("lote", "fecha")) == {lotes[2].pk: DICIEMBRE}
    assert respuesta.status_code == 302 and respuesta.url == url


def test_la_leyenda_agrupa_los_lotes_de_cada_fecha_por_manzana(client, control, lotes, del_valle):
    entregas.comprometer(control, del_valle, [lotes[0], lotes[1], lotes[2]], DICIEMBRE, "")
    entregas.comprometer(control, del_valle, [lotes[3]], ENERO, "")
    client.force_login(control)
    url = reverse("programa:leyenda", args=[del_valle.pk])

    por_manzana = _html(client.get(url, {"agrupar": "manzana"}))
    plana = _html(client.get(url, {"agrupar": "ninguno"}))

    diciembre = elemento(por_manzana, '[data-fecha="2026-12-15"]')
    assert _grupos(diciembre) == ["Manzana 2", "Manzana 10"]
    assert _lotes_del(diciembre, '[data-grupo="Manzana 2"]') == _pks(lotes[0], lotes[2])
    assert _lotes_del(diciembre, '[data-grupo="Manzana 10"]') == _pks(lotes[1])
    assert _grupos(elemento(por_manzana, '[data-fecha="2027-01-29"]')) == ["Sin manzana"]
    assert _grupos(plana) == []
    assert _lotes_del(plana, '[data-fecha="2026-12-15"]') == _pks(*lotes[:3])


# ───────────── El programa semanal, el cumplimiento y programar en varios lotes ─────────────


@pytest.fixture
def g():
    g = arboleda()
    clasificar(g.obra, vigente.lotes(g.presupuesto))
    return g


def _edificio(g, n):
    return vigente.lotes(g.presupuesto)[n - 1]


def test_el_programa_del_presupuesto_agrupa_sus_lotes_con_su_manzana_y_su_etapa(client, g):
    programar(g.residente, g.obra, g.muros(3), 1, 25)
    client.force_login(g.residente)
    url = reverse("programa:presupuesto", args=[g.presupuesto.pk])

    por_manzana = _html(client.get(url, {"agrupar": "manzana"}))
    plana = _html(client.get(url, {"agrupar": "ninguno"}))

    assert _grupos(por_manzana) == ["Manzana 2", "Manzana 10"]
    manzana_2 = elemento(por_manzana, '[data-grupo="Manzana 2"]')
    assert _lotes_del(por_manzana, '[data-grupo="Manzana 2"]') == _pks(
        _edificio(g, 1), _edificio(g, 3)
    )
    assert "1 actividad<" in elemento(manzana_2, f'[data-lote="{_edificio(g, 3).pk}"]')
    celda = elemento(elemento(plana, f'[data-lote="{_edificio(g, 1).pk}"]'), "[data-clasificacion]")
    assert "Manzana 2 · Primera etapa" in celda
    assert _grupos(plana) == []


@pytest.fixture
def con_cumplimiento(g, time_machine, archivos_en_memoria):
    """La semana del 12/10: en el Edificio 1, Muros al 50 (cumplida) y Cimentación al 75 (no);
    en el Edificio 2, Muros al 50 (no); en el Edificio 3, Cimentación al 25 (no). La Manzana 2
    (Edificios 1 y 3) cumple 1 de 3: 33.3 % (el promedio de sus lotes daría 25 %)."""
    for partida, paso in [
        (g.muros(1), 50),
        (g.cimentacion(1), 75),
        (g.muros(2), 50),
        (g.cimentacion(3), 25),
    ]:
        programada_antes(time_machine, g.residente, g.obra, partida, DEL_12, paso)
    capturado_el(
        time_machine,
        archivos_en_memoria,
        datetime.date(2026, 10, 16),
        g.residente,
        g.obra,
        [g.muros(1)],
        50,
    )
    return g


def test_el_cumplimiento_del_presupuesto_agrupa_sus_lotes_y_suma_el_de_cada_grupo(
    client, con_cumplimiento
):
    g = con_cumplimiento
    client.force_login(g.residente)
    url = reverse("programa:cumplimiento_del_presupuesto", args=[g.presupuesto.pk])

    por_manzana = _html(client.get(url, {"semana": "2026-10-12", "agrupar": "manzana"}))
    plana = _html(client.get(url, {"semana": "2026-10-12", "agrupar": "ninguno"}))

    assert _grupos(por_manzana) == ["Manzana 2", "Manzana 10"]
    manzana_2 = elemento(por_manzana, '[data-grupo="Manzana 2"]')
    assert _lotes_del(por_manzana, '[data-grupo="Manzana 2"]') == _pks(
        _edificio(g, 1), _edificio(g, 3)
    )
    assert "1 de 3 · 33.3 %" in elemento(manzana_2, "[data-cumplimiento-del-grupo]")
    manzana_10 = elemento(por_manzana, '[data-grupo="Manzana 10"]')
    assert "0 de 1 · 0 %" in elemento(manzana_10, "[data-cumplimiento-del-grupo]")
    celda = elemento(elemento(plana, f'[data-lote="{_edificio(g, 1).pk}"]'), "[data-clasificacion]")
    assert "Manzana 2 · Primera etapa" in celda
    assert _grupos(plana) == [] and "data-cumplimiento-del-grupo" not in plana


def test_cada_formulario_del_cumplimiento_conserva_lo_que_elige_el_otro(client, con_cumplimiento):
    g = con_cumplimiento
    client.force_login(g.residente)
    url = reverse("programa:cumplimiento_del_presupuesto", args=[g.presupuesto.pk])

    html = _html(client.get(url, {"semana": "2026-10-12", "agrupar": "manzana"}))

    semana_y_filtros = re.findall(r"<form .*?</form>", html)
    de_la_semana = next(f for f in semana_y_filtros if 'name="semana" id="semana"' in f)
    de_los_lotes = next(f for f in semana_y_filtros if 'id="agrupar"' in f)
    assert '<input type="hidden" name="agrupar" value="manzana">' in de_la_semana
    assert '<input type="hidden" name="semana" value="2026-10-12">' in de_los_lotes
    liga = elemento(html, f'[data-lote="{_edificio(g, 3).pk}"]')
    assert "semana=2026-10-12&amp;agrupar=manzana" in liga


def _en_varios_lotes(g, **consulta):
    url = reverse("programa:en_masa", args=[g.presupuesto.pk])
    return url + ("?" + "&".join(f"{k}={v}" for k, v in consulta.items()) if consulta else "")


def _casillas(html: str) -> list[str]:
    """El lote que manda cada casilla, en su orden."""
    return re.findall(r'name="lote" value="(\d+)"', html)


def test_en_varios_lotes_los_lotes_van_por_manzana_y_marcar_uno_programa_solo_ese(client, g):
    muros = vigente.posicion(g.muros(1))
    client.force_login(g.residente)
    url = _en_varios_lotes(g, agrupar="manzana")

    html = _html(client.get(url))
    respuesta = client.post(
        url,
        {
            "lote": [_edificio(g, 3).pk],
            "semana": semana(1).isoformat(),
            f"paso-{muros.clave}": "25",
        },
    )

    lotes = elemento(html, "[data-lotes]")
    assert _grupos(lotes) == ["Manzana 2", "Manzana 10"]
    assert _casillas(elemento(lotes, '[data-grupo="Manzana 2"]')) == _pks(
        _edificio(g, 1), _edificio(g, 3)
    )
    assert _casillas(elemento(lotes, '[data-grupo="Manzana 10"]')) == _pks(_edificio(g, 2))
    assert programado(g.muros(3)) == {1: 25}
    assert programado(g.muros(1)) == {} and programado(g.muros(2)) == {}
    # Vuelve con el «Agrupar por», el lote marcado y la semana (#629).
    assert respuesta.status_code == 302
    assert respuesta.url == f"{url}&lote={_edificio(g, 3).pk}&semana={semana(1).isoformat()}"


def test_en_varios_lotes_con_ninguno_la_lista_es_plana_en_el_orden_de_los_lotes(client, g):
    client.force_login(g.residente)

    html = _html(client.get(_en_varios_lotes(g, agrupar="ninguno")))

    lotes = elemento(html, "[data-lotes]")
    assert _grupos(lotes) == []
    assert _casillas(lotes) == _pks(*(_edificio(g, n) for n in (1, 2, 3)))

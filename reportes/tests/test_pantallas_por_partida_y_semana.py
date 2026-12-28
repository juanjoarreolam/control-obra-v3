"""Pantallas del reporte de costo por partida de control y por semana de la obra (#241): hermanas
de la vista de la obra, con la fecha del acumulado compartida en sus pestañas. Por partida: filtros
de presupuesto y lote (uno de otra obra no existe), las retiradas marcadas y el aviso de los
renglones pendientes al pie. Por semana: «Antes de la app» primero y los acumulados. ADR 0004:
sin «ver reportes» o sin «ver costos» no se entra."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import salidas
from avance.tests.utiles import el_maistro
from compras.tests.utiles import arboleda
from cuentas.tests.montos import muestra_monto
from nomina import previa
from obras.tests.utiles import crear_usuario
from presupuesto import partidas
from presupuesto.tests.utiles import (
    modificado_en_opus,
    muros_del_edificio_1_al_2,
    publicar_sintetico,
    renglon_de_opus,
)
from reportes.tests import accesos
from reportes.tests import test_costo as base
from reportes.tests.test_costo import _control, _recibir_cemento
from tests.elementos import elemento, elementos, texto_corrido
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

_hoy, g = base._hoy, base.g
almacenista, cemex, robledo, foto, cabo = (
    base.almacenista,
    base.cemex,
    base.robledo,
    base.foto,
    base.cabo,
)

VISTAS = ["reportes:partidas", "reportes:semanas"]
MENOS = "\N{MINUS SIGN}"


def _url(vista, obra, **parametros):
    url = reverse(vista, args=[obra.pk])
    if parametros:
        url += "?" + "&".join(f"{k}={v}" for k, v in parametros.items())
    return url


@pytest.fixture
def con_avance(g, archivos_en_memoria):
    """Muros del Edificio 1 al 50 %: 2,220 ganados (1,600 de mano de obra)."""
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=el_maistro(g.obra)
    )
    return g


def test_por_partida_muestra_cada_partida_con_su_ganado_y_el_total(client, con_avance):
    client.force_login(con_avance.direccion)

    html = client.get(_url("reportes:partidas", con_avance.obra)).text

    assert "Muros · Entrega de Edificio 1" in html
    assert "Cimentación · Entrega de Edificio 3" in html
    assert muestra_monto(html, D("2220"))  # el ganado de Muros 1 y el total
    assert muestra_monto(html, D("1600"))  # la memo de mano de obra
    assert muestra_monto(html, D("53317.33"))  # el presupuesto de las seis partidas
    assert "Mano de obra ganada" in html
    assert 'aria-current="page">Por partida' in html


@pytest.mark.parametrize("vista", ["reportes:obra", *VISTAS])
def test_la_columna_de_la_diferencia_dice_que_se_resta(client, con_avance, vista):
    """En el reporte de costo el negativo es lo gastado de menos, y en Pagado contra ganado lo
    pagado de más: cada columna dice su resta, en la tabla y en la tarjeta del celular."""
    client.force_login(con_avance.direccion)

    html = client.get(_url(vista, con_avance.obra)).text

    encabezados = re.findall(r"<th[^>]*>([^<]*)</th>", html)
    assert encabezados[encabezados.index("Real") + 1] == "Real menos ganado"
    assert "Diferencia" not in encabezados
    etiquetas = re.findall(r'data-etiqueta="([^"]*)"', html)
    assert etiquetas.count("Real menos ganado") == etiquetas.count("Real") > 0
    assert "Diferencia" not in etiquetas
    # Lo ganado sin gasto va en negativo: 0 - 2,220.
    assert f'data-etiqueta="Real menos ganado">{MENOS}$2,220.00<' in html


def test_filtrar_por_lote_deja_sus_partidas(client, con_avance):
    client.force_login(con_avance.direccion)
    edificio_2 = con_avance.muros(2).lote

    html = client.get(_url("reportes:partidas", con_avance.obra, lote=edificio_2.pk)).text

    assert "Muros · Entrega de Edificio 2" in html
    assert "Muros · Entrega de Edificio 1" not in html
    assert f'<option value="{edificio_2.pk}" selected>' in html


def test_por_partida_dice_bajo_el_titulo_el_total_de_lo_que_se_ve(client, con_avance):
    """El de toda la obra o el del filtro, el mismo del pie de la tabla. Muros 1 al 50 %: 2,220 de
    los 53,317.3332 de las seis partidas y de los 17,772.4444 de las dos de su lote."""
    client.force_login(con_avance.direccion)
    edificio_1, edificio_2 = con_avance.muros(1).lote, con_avance.muros(2).lote

    def renglon(**filtro) -> str:
        html = client.get(_url("reportes:partidas", con_avance.obra, **filtro)).text
        return texto_corrido(elemento(html, "[data-en-un-renglon]"))

    de_mas = f"Real $0.00 contra ganado $2,220.00: {MENOS}$2,220.00 ({MENOS}100.0 %)"
    assert renglon() == f"{de_mas} Avance físico 4.2 %"
    assert renglon(lote=edificio_1.pk) == f"{de_mas} Avance físico 12.5 %"
    # Sin nada ganado no hay desviación que decir.
    assert (
        renglon(lote=edificio_2.pk) == "Real $0.00 contra ganado $0.00: $0.00 Avance físico 0.0 %"
    )


def test_un_lote_o_un_presupuesto_de_otra_obra_no_existe(client, g):
    otra = arboleda(obra="Alameda", sufijo="-alameda")
    client.force_login(g.direccion)

    assert (
        client.get(_url("reportes:partidas", g.obra, lote=otra.muros(1).lote.pk)).status_code == 404
    )
    assert (
        client.get(_url("reportes:partidas", g.obra, presupuesto=otra.presupuesto.pk)).status_code
        == 404
    )


def test_en_urbanizacion_las_partidas_van_sin_lote_ni_selector_de_lote(client):
    g = arboleda(nivel_de_lotificacion=None)
    client.force_login(g.direccion)

    html = client.get(_url("reportes:partidas", g.obra, presupuesto=g.presupuesto.pk)).text

    assert 'name="lote"' not in html
    assert "Entrega de Edificio 1" in html


def test_una_retirada_con_salidas_sale_marcada(client, g, almacenista, cemex, robledo, foto, cabo):
    _recibir_cemento(g, almacenista, cemex, robledo, foto)
    salidas.registrar(almacenista, g.insumo("MAT-CEM"), g.muros(3), D("2"), recibe=cabo)
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»
    client.force_login(g.direccion)

    html = client.get(_url("reportes:partidas", g.obra)).text

    assert "Retirada: ya no está en la versión vigente" in html
    assert muestra_monto(html, D("400"))


def test_lo_cargado_al_lote_anterior_de_una_partida_vigente_no_se_dice_retirado(
    client, g, almacenista, cemex, robledo, foto, cabo
):
    _recibir_cemento(g, almacenista, cemex, robledo, foto)
    salidas.registrar(almacenista, g.insumo("MAT-CEM"), g.muros(1), D("2"), recibe=cabo)
    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())  # «Muros» del 1 pasa al Edificio 2
    client.force_login(g.direccion)

    html = client.get(_url("reportes:partidas", g.obra)).text

    assert "Retirada" not in html
    assert "Lote anterior: en la versión vigente la partida va en Entrega de Edificio 2" in html


def test_el_pie_avisa_los_renglones_pendientes_de_asignar(client):
    g = arboleda(con_partidas=False)
    partidas.elegir(_control(g), g.presupuesto, [renglon_de_opus(g.presupuesto, 21)])  # Muros
    client.force_login(g.direccion)

    html = client.get(_url("reportes:partidas", g.obra)).text

    assert "3 renglones del presupuesto vigente sin partida de control" in html


def test_por_semana_lleva_antes_de_la_app_primero_y_los_acumulados(client, con_avance):
    previa.guardar(
        crear_usuario("recursos-humanos"), con_avance.obra, datetime.date(2026, 9, 30), D("3000")
    )
    client.force_login(con_avance.direccion)

    html = client.get(_url("reportes:semanas", con_avance.obra)).text

    assert html.index("Antes de la app") < html.index("Del 19/10/2026 al 25/10/2026")
    assert muestra_monto(html, D("3000"))  # la nómina previa, en antes de la app
    assert muestra_monto(html, D("2220"))  # el ganado de la semana
    assert ">4.2 %<" in elementos(html, "[data-fisico]")[-1]  # 2,220 de 53,317.33, sin la bolsa
    assert 'aria-current="page">Por semana' in html


def test_sin_datos_por_semana_dice_cuando_aparecen(client, g):
    client.force_login(g.direccion)

    html = client.get(_url("reportes:semanas", g.obra)).text

    assert "no tiene semanas con costo ni avance al" in elemento(html, "[data-sin-semanas]")


@pytest.mark.parametrize("vista", VISTAS)
def test_las_pestanas_conservan_la_fecha_del_acumulado(client, g, vista):
    client.force_login(g.direccion)

    html = client.get(_url(vista, g.obra, al="2026-10-13")).text

    assert "al 13/10/2026" in html
    for hermana in ("reportes:obra", *VISTAS):
        assert f'href="{_url(hermana, g.obra, al="2026-10-13")}"' in html


@pytest.mark.parametrize("vista", VISTAS)
def test_una_fecha_del_acumulado_que_no_es_fecha_no_existe(client, g, vista):
    client.force_login(g.direccion)

    assert client.get(_url(vista, g.obra, al="ayer")).status_code == 404


# ADR 0004: sin «ver reportes» no se entra; sin «ver costos», tampoco.


def test_entra_quien_ve_los_reportes_y_los_costos(client, g):
    """Una sola obra para toda la matriz rol × pantalla: los 200 y los 403 son control uno del
    otro."""
    con_reportes = ["direccion", "control-de-obra", "contabilidad"]
    sin_reportes = ["residente", "compras", "almacenista", "recursos-humanos", None]
    quienes = {
        **{c: (accesos.con_el_rol(c, g.obra), 200) for c in con_reportes},
        **{c or "sin rol": (accesos.con_el_rol(c, g.obra), 403) for c in sin_reportes},
        "solo-reportes": (accesos.con_ver_reportes_y_sin_ver_costos(g.obra), 403),
    }

    pantallas = {vista: _url(vista, g.obra) for vista in VISTAS}
    fallas = accesos.fallas(client, quienes, pantallas)
    assert not fallas, "\n".join(fallas)

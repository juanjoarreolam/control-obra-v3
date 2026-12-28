"""Los filtros `?obra=` y `?empresa=` de las pantallas de Pagos y del Excel del reporte buscan solo
entre lo que sus selectores ofrecen a quien mira, y lo que está en otra obra se contesta igual que
un número que no existe, sin decir su nombre. Con una obra que no ve, 404. Con una empresa que el
selector no ofrece, la pantalla se abre sin ese filtro y dice por qué; el Excel del reporte no se
baja con un filtro distinto del pedido: lleva a la pantalla, con el mismo mensaje.

Los datos están en `pagos.tests.casos`: «repartido» abre Pagos solo en Arboleda; contabilidad, en
Arboleda y en Cumbres. El pedido de Desarrollos Norte es de Cumbres; Robledo tiene en Arboleda.
"""

import io

import pytest
from django.http import QueryDict
from django.urls import reverse
from openpyxl import load_workbook

from compras import pedidos
from pagos import filtro
from pagos.tests.casos import Casos
from tests.elementos import elemento, elementos, etiqueta, mensajes, texto
from tests.enviados import IDS, NO_SE_LEEN

pytestmark = pytest.mark.django_db

EXCEL = "pagos:reporte_excel"
CON_EMPRESA = ("pagos:lo_por_pagar", "pagos:lo_retenido", "pagos:reporte")
PANTALLAS = (*CON_EMPRESA, "pagos:gastos_indirectos")
NO_EXISTE = 999999
SIN_NADA = "Esa empresa no tiene nada por pagar, pagado ni retenido en tus obras."


@pytest.fixture
def c(archivos_en_memoria):
    return Casos(archivos_en_memoria)


def _abrir(client, quien, url: str, **filtros):
    client.force_login(quien)
    return client.get(reverse(url), filtros)


def _del_excel(respuesta) -> dict:
    """Los datos del reporte al pie de su hoja: lo que dice cada uno («Empresa», «Obra»…)."""
    assert respuesta.status_code == 200
    (hoja,) = load_workbook(io.BytesIO(respuesta.content)).worksheets
    filas = [fila[:2] for fila in hoja.iter_rows(values_only=True)]
    return dict(filas[next(n for n, fila in enumerate(filas) if fila[0] == "Reporte de pagos") :])


def _opciones(html: str, cual: str) -> list[str]:
    return [texto(o) for o in elementos(elemento(html, cual), "[data-opcion]")]


@pytest.mark.parametrize("url", [*PANTALLAS, EXCEL])
def test_una_obra_donde_no_abre_pagos_responde_404_como_la_que_no_existe(client, c, url):
    ajena = _abrir(client, c.repartido, url, obra=c.cumbres.pk)
    no_existe = _abrir(client, c.repartido, url, obra=NO_EXISTE)

    assert ajena.status_code == no_existe.status_code == 404
    assert "Cumbres" not in ajena.text
    # Control: la suya sí abre, y la otra, a quien abre Pagos en ella.
    assert _abrir(client, c.repartido, url, obra=c.arboleda.pk).status_code == 200
    assert _abrir(client, c.contabilidad, url, obra=c.cumbres.pk).status_code == 200


def _elegidas(html: str, cual: str) -> list[str]:
    """La opción elegida de un filtro; ninguna si pide todas."""
    opciones = elementos(elemento(html, cual), "[data-opcion]")
    return [texto(o) for o in opciones if " selected" in o.split(">", 1)[0]]


def _sin_el_filtro(client, quien, url: str, **filtros) -> str:
    """Pide la pantalla (o el Excel) con una empresa que el selector no ofrece: lleva, con los
    demás filtros, a la pantalla (la del reporte, si era el Excel), que se abre con todas las
    empresas. Devuelve su html."""
    client.force_login(quien)
    respuesta = client.get(reverse(url), filtros, follow=True)
    assert respuesta.status_code == 200
    ((adonde, _),) = respuesta.redirect_chain
    demas = {nombre: str(valor) for nombre, valor in filtros.items() if nombre != "empresa"}
    camino, _, pedidos_ahi = adonde.partition("?")
    assert camino == reverse("pagos:reporte" if url == EXCEL else url)
    assert QueryDict(pedidos_ahi).dict() == demas
    assert _elegidas(respuesta.text, "[data-filtro-de-empresa]") == []  # todas
    return respuesta.text


@pytest.mark.parametrize("url", [*CON_EMPRESA, EXCEL])
def test_con_una_empresa_que_el_selector_no_le_ofrece_se_abre_sin_ese_filtro_y_lo_dice(
    client, c, url
):
    for empresa in (c.norte.pk, NO_EXISTE, "abc"):
        html = _sin_el_filtro(client, c.repartido, url, empresa=empresa, obra=c.arboleda.pk)
        assert mensajes(html) == [SIN_NADA]
        assert "Desarrollos Norte" not in html
        assert _elegidas(html, "[data-filtro-de-obra]") == ["Arboleda"]
    # Control: una de las que tienen algo en su obra sí abre, y la otra, a quien la ve.
    assert _abrir(client, c.repartido, url, empresa=c.robledo.pk).status_code == 200
    assert _abrir(client, c.contabilidad, url, empresa=c.norte.pk).status_code == 200


@pytest.mark.parametrize("malo", NO_SE_LEEN, ids=IDS)
def test_una_empresa_que_no_se_lee_es_como_la_que_no_existe(client, c, malo):
    assert mensajes(_sin_el_filtro(client, c.contabilidad, EXCEL, empresa=malo)) == [SIN_NADA]


@pytest.mark.parametrize("url", [*CON_EMPRESA, EXCEL])
def test_la_empresa_que_se_quedo_sin_nada_ya_no_se_ofrece_y_su_direccion_guardada_lo_dice(
    client, c, url
):
    """Contabilidad guardó la dirección con Desarrollos Norte, que solo tenía un pedido por pagar;
    compras lo canceló."""
    assert _abrir(client, c.contabilidad, url, empresa=c.norte.pk).status_code == 200
    pedidos.cancelar(c.gc.compras, c.cn1, "Ya no")

    html = _sin_el_filtro(client, c.contabilidad, url, empresa=c.norte.pk)

    assert mensajes(html) == [SIN_NADA]
    assert "Desarrollos Norte" not in _opciones(html, "[data-filtro-de-empresa]")


def test_el_periodo_del_reporte_se_queda_al_quitar_la_empresa(client, c):
    periodo = {"periodo": "quincena", "dia": "2026-10-20"}

    for url in ("pagos:reporte", EXCEL):
        html = _sin_el_filtro(client, c.repartido, url, empresa=c.norte.pk, **periodo)
        # El Excel envía los filtros, que ya no llevan la empresa que se quitó: baja lo que se ve.
        assert 'form="filtros-de-pagos"' in etiqueta(html, "[data-descargar-excel]")
        assert _elegidas(html, "[data-filtro-de-periodo]") == ["Quincena"]
        assert 'value="2026-10-20"' in etiqueta(html, "[data-filtro-del-dia]")
        assert _elegidas(html, "[data-filtro-de-empresa]") in ([], ["Todas"])


@pytest.mark.parametrize("url", [*CON_EMPRESA, EXCEL])
def test_con_una_obra_que_no_ve_responde_404_aunque_la_empresa_tampoco_se_ofrezca(client, c, url):
    ajenas = _abrir(client, c.repartido, url, obra=c.cumbres.pk, empresa=c.norte.pk)

    assert ajenas.status_code == 404
    assert "Cumbres" not in ajenas.text and "Desarrollos Norte" not in ajenas.text
    # Control: contabilidad ve las dos.
    ve = _abrir(client, c.contabilidad, url, obra=c.cumbres.pk, empresa=c.norte.pk)
    assert ve.status_code == 200


def test_el_excel_nombra_la_obra_y_la_empresa_a_quien_las_ve(client, c):
    de_contabilidad = _abrir(client, c.contabilidad, EXCEL, obra=c.cumbres.pk, empresa=c.norte.pk)
    del_repartido = _abrir(client, c.repartido, EXCEL, obra=c.arboleda.pk, empresa=c.robledo.pk)
    sin_empresa = _abrir(client, c.repartido, EXCEL, empresa=filtro.SIN_EMPRESA.pk)

    assert _del_excel(de_contabilidad)["Obra"] == "Cumbres"
    assert _del_excel(de_contabilidad)["Empresa"] == "Desarrollos Norte"
    assert _del_excel(del_repartido)["Obra"] == "Arboleda"
    assert _del_excel(del_repartido)["Empresa"] == "Constructora Robledo"
    # «Sin empresa» no es de ninguna obra: se puede pedir aunque no se ofrezca.
    assert _del_excel(sin_empresa)["Obra"] == "Todas"
    assert _del_excel(sin_empresa)["Empresa"] == "Sin empresa"


def test_los_selectores_ofrecen_a_cada_quien_lo_que_puede_pedir(client, c):
    html = _abrir(client, c.repartido, "pagos:lo_por_pagar").text
    assert _opciones(html, "[data-filtro-de-obra]") == ["Todas", "Arboleda"]
    assert "Desarrollos Norte" not in _opciones(html, "[data-filtro-de-empresa]")
    assert "Constructora Robledo" in _opciones(html, "[data-filtro-de-empresa]")

    html = _abrir(client, c.contabilidad, "pagos:lo_por_pagar").text
    assert _opciones(html, "[data-filtro-de-obra]") == ["Todas", "Arboleda", "Cumbres"]
    assert "Desarrollos Norte" in _opciones(html, "[data-filtro-de-empresa]")

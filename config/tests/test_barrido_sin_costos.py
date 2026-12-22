"""El barrido de permisos sin costos (`config.tests.barrido`): quien tiene el rol «Todo» en
Arboleda pero no ve costos (`barrido.SIN_COSTOS`) no recibe ningún importe en ninguna pantalla,
Excel ni PDF, con GET ni con POST vacío (`barrido.importes_en`): ni las cifras del pedido de
Arboleda (`barrido.CIFRAS`), ni ninguna otra con su signo de pesos, ni sin él (el valor de un campo,
un JSON) ninguna de las que el recorrido vio con él (`Barrido.del_mundo`); en un Excel, al centavo.
Control: en las mismas direcciones, quien tiene el rol
«Todo» sí los recibe. Las pantallas que muestran montos sin ver costos por regla del negocio van en
`MONTOS_A_PROPOSITO`.
"""

import io
from decimal import Decimal as D

import openpyxl
import pytest
from django.urls import reverse

from config.tests.barrido import (
    MONTOS_A_PROPOSITO,
    PROBADAS_POR_RUTA,
    Respuesta,
    importes_en,
    pedir,
    rutas,
)

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("ruta", [r for r in rutas() if r not in MONTOS_A_PROPOSITO])
def test_sin_costos_ninguna_ruta_trae_un_importe(barrido, ruta):
    sin_costos = barrido.cliente(barrido.sin_costos)
    fallas = [
        f"{metodo} {url}: {respuesta.estado} trae {importes}"
        for metodo, url in barrido.peticiones(ruta)
        if (importes := importes_en(respuesta := pedir(sin_costos, metodo, url), barrido.del_mundo))
    ]

    assert not fallas, fallas


# Rutas de cada módulo donde quien ve costos recibe importes: en ellas el barrido de arriba
# pregunta algo que sí estaría ahí.
CON_IMPORTES = (
    "inicio",
    "almacen:existencias",
    "avance:obra",
    "compras:cotizaciones",
    "compras:pedido",
    "compras:previas",
    "nomina:comparacion",
    "presupuesto:explosion",
    "presupuesto:explosion_excel",
    "reportes:obra",
    "subcontratos:contrato",
)


def test_quien_ve_costos_recibe_importes_en_lo_que_el_barrido_pide(barrido):
    """Control de `importes_en`: en las direcciones que el barrido le pide a quien no ve costos,
    quien tiene el rol «Todo» sí recibió importes al recorrerlas, en pantallas de cada módulo y en
    el Excel de la explosión."""
    con_importes = {
        ruta
        for ruta, urls in barrido.paginas.items()
        for url in urls[:PROBADAS_POR_RUTA]
        if importes_en(barrido.de_quien_todo[url], barrido.del_mundo)
    }

    assert len(con_importes) > 50
    assert set(CON_IMPORTES) <= con_importes


def _url(barrido, ruta: str, de: str | None) -> str:
    """La dirección de `ruta`, del pedido de Arboleda, de Arboleda o de General (`de` None)."""
    args = {"pedido": [barrido.pedido.pk], "obra": [barrido.b.pk], None: []}[de]
    return reverse(ruta, args=args)


@pytest.mark.parametrize(
    "ruta, de, estado",
    [
        ("compras:pedido", "pedido", 200),  # abre, sin los montos
        ("compras:bolsa", "obra", 200),  # abre, sin los montos
        ("pagos:reporte", None, 403),  # el reporte de pagos es de quien ve costos
    ],
)
def test_sin_costos_el_pedido_la_bolsa_y_el_reporte_de_pagos_no_traen_el_monto(
    barrido, ruta, de, estado
):
    url = _url(barrido, ruta, de)

    sin_costos = pedir(barrido.cliente(barrido.sin_costos), "GET", url)
    con_todo = pedir(barrido.cliente(barrido.con_todo), "GET", url)

    assert sin_costos.estado == estado
    assert "1,800.00" not in sin_costos.texto
    assert not importes_en(sin_costos, barrido.del_mundo)
    # Control: con el rol «Todo», la misma pantalla sí trae las cifras del pedido (el reporte de
    # pagos, su total con IVA).
    assert importes_en(con_todo, barrido.del_mundo)
    if ruta != "pagos:reporte":
        assert "1,800.00" in con_todo.texto


_VISTAS = frozenset({D("1904.55"), D("17.50")})  # las que el recorrido vio con su signo
_EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _respuesta(tipo: str, cuerpo: bytes) -> Respuesta:
    return Respuesta(200, "", tipo, cuerpo, "", {}, 0)


@pytest.mark.parametrize(
    "pantalla",
    [
        '<input name="monto" value="1904.55">',
        "<td>1,904.55</td>",
        '{"monto": "1904.55"}',
    ],
    ids=["el-valor-de-un-campo", "con-la-coma-de-miles", "un-json"],
)
def test_una_cifra_que_el_recorrido_vio_cuenta_tambien_sin_su_signo(pantalla):
    """Sin el signo de pesos, una cifra que el recorrido vio con él sigue siendo un importe."""
    respuesta = _respuesta("text/html; charset=utf-8", pantalla.encode())

    assert importes_en(respuesta, _VISTAS) == ["1904.55"]


def test_sin_su_signo_no_cuenta_una_cifra_que_no_vio_ni_una_que_la_contiene():
    """Control: 11,904.55, 1904.555 y 12.50 no son las que vio; 17.50, sí."""
    pantalla = "<td>11,904.55</td><td>1904.555</td><td>12.50 m3</td><td>17.50 m3</td>"

    respuesta = _respuesta("text/html; charset=utf-8", pantalla.encode())

    assert importes_en(respuesta, _VISTAS) == ["17.50"]


def test_en_un_excel_una_cifra_sin_redondear_cuenta_al_centavo():
    """Una celda con una cuenta sin redondear (1,641.85 más 16 % de IVA: 1904.546) es la cifra de
    1,904.55. Control: 12.5 no es ninguna de las que vio."""
    libro = openpyxl.Workbook()
    libro.active.append([D("1641.85") * D("1.16"), 12.5])
    salida = io.BytesIO()
    libro.save(salida)

    assert importes_en(_respuesta(_EXCEL, salida.getvalue()), _VISTAS) == ["1904.55"]


@pytest.mark.parametrize(
    "ruta, de", [("pagos:reporte_excel", None), ("compras:pdf_del_pedido", "pedido")]
)
def test_las_cifras_se_leen_tambien_en_el_excel_y_en_el_pdf(barrido, ruta, de):
    """Control de `importes_en`: con el rol «Todo», el Excel y el PDF sí traen el monto."""
    respuesta = pedir(barrido.cliente(barrido.con_todo), "GET", _url(barrido, ruta, de))

    assert not respuesta.es_html
    assert importes_en(respuesta, barrido.del_mundo)

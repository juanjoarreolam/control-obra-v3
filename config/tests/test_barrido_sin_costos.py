"""El barrido de permisos sin costos (`config.tests.barrido`): quien tiene el rol «Todo» en
Arboleda pero no ve costos (`barrido.SIN_COSTOS`) no recibe las cifras del pedido de Arboleda
(`barrido.CIFRAS`) en ninguna pantalla, Excel ni PDF, con GET ni con POST vacío. Las pantallas
que muestran montos sin ver costos por regla del negocio van en `MONTOS_A_PROPOSITO`.
"""

import pytest
from django.urls import reverse

from config.tests.barrido import MONTOS_A_PROPOSITO, cifras_en, pedir, rutas

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("ruta", [r for r in rutas() if r not in MONTOS_A_PROPOSITO])
def test_sin_costos_ninguna_ruta_trae_las_cifras(barrido, ruta):
    sin_costos = barrido.cliente(barrido.sin_costos)
    fallas = [
        f"{metodo} {url}: {respuesta.estado} trae {cifras}"
        for metodo, url in barrido.peticiones(ruta)
        if (cifras := cifras_en(respuesta := pedir(sin_costos, metodo, url)))
    ]

    assert not fallas, fallas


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
    assert not cifras_en(sin_costos)
    # Control: con el rol «Todo», la misma pantalla sí trae las cifras del pedido (el reporte de
    # pagos, su total con IVA).
    assert cifras_en(con_todo)
    if ruta != "pagos:reporte":
        assert "1,800.00" in con_todo.texto


@pytest.mark.parametrize(
    "ruta, de", [("pagos:reporte_excel", None), ("compras:pdf_del_pedido", "pedido")]
)
def test_las_cifras_se_leen_tambien_en_el_excel_y_en_el_pdf(barrido, ruta, de):
    """Control de `cifras_en`: con el rol «Todo», el Excel y el PDF sí traen el monto."""
    respuesta = pedir(barrido.cliente(barrido.con_todo), "GET", _url(barrido, ruta, de))

    assert not respuesta.es_html
    assert cifras_en(respuesta)

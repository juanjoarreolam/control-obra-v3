"""El filtro `pesos` escribe lo mismo en todas las plantillas (spec #774): el de la biblioteca común
(`de_la_pantalla`), el de subcontratos (`del_subcontrato`) y el de reportes (`reporte`, que pide
la raya sin monto) son el formateador de `cuentas.pesos`."""

import re
from decimal import Decimal as D
from pathlib import Path

import pytest
from django.template import Context, Template

RAIZ = Path(__file__).resolve().parent.parent
MENOS = "\N{MINUS SIGN}"
RAYA = "\N{EM DASH}"


def _escrito(carga: str, monto) -> str:
    return Template(f"{carga}{{{{ monto|pesos }}}}").render(Context({"monto": monto}))


@pytest.mark.parametrize(
    "carga",
    ["{% load de_la_pantalla %}", "{% load del_subcontrato %}", "{% load reporte %}"],
)
def test_un_negativo_se_escribe_igual_con_las_tres_bibliotecas(carga):
    assert _escrito(carga, D("-10000")) == f"{MENOS}$10,000.00"


@pytest.mark.parametrize(
    ("carga", "sin_monto"),
    [
        ("{% load de_la_pantalla %}", ""),
        ("{% load del_subcontrato %}", ""),
        # El ganado de la bolsa, en el reporte: la raya, como hoy.
        ("{% load reporte %}", RAYA),
    ],
)
def test_sin_monto_la_comun_y_la_de_subcontratos_no_escriben_nada_y_la_de_reportes_la_raya(
    carga, sin_monto
):
    assert _escrito(carga, None) == sin_monto
    # Una variable que no existe llega vacía.
    assert _escrito(carga, "") == sin_monto
    # Control: con monto, las tres lo escriben.
    assert _escrito(carga, D("0")) == "$0.00"


def test_la_comun_escribe_la_raya_que_se_le_pida():
    plantilla = Template('{% load de_la_pantalla %}{{ monto|pesos:"—" }}')

    assert plantilla.render(Context({"monto": None})) == RAYA
    assert plantilla.render(Context({"monto": D("-0.125")})) == f"{MENOS}$0.13"


def test_el_contrato_con_contratista_carga_las_dos_bibliotecas_y_escribe_el_negativo_igual():
    contrato = (RAIZ / "subcontratos/templates/subcontratos/contrato.html").read_text(
        encoding="utf-8"
    )
    (carga,) = re.findall(r"{% load [^%]*%}", contrato)
    assert "de_la_pantalla" in carga and "del_subcontrato" in carga

    assert _escrito(carga, D("-250")) == f"{MENOS}$250.00"

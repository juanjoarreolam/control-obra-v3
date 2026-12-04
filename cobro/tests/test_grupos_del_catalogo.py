"""El catálogo del contrato, el borrador, la vista previa y el PDF de la estimación al cliente,
agrupados por el grupo de cada concepto con su subtotal (#346, spec #329). Los grupos salen en el
orden en que se capturaron (ni alfabético ni natural) y un grupo con conceptos no consecutivos
sale una sola vez. Un PDF ya emitido no se regenera."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from cobro import borradores, catalogo, pdf
from cobro.tests.imagenes import paginas
from cobro.tests.utiles import emitir
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

OBRA_CIVIL = "4.2 Obra civil"
INSTALACIONES = "10.1 Instalaciones"
PRELIMINARES = "2 Preliminares"
# El orden de captura: ni el alfabético («10.1», «2», «4.2») ni el natural («2», «4.2», «10.1»).
EN_ORDEN_DE_CAPTURA = [OBRA_CIVIL, INSTALACIONES, PRELIMINARES]


def _concepto(elegido, quien, clave, grupo, cantidad, precio):
    return catalogo.agregar(
        quien,
        elegido,
        clave=clave,
        grupo=grupo,
        descripcion="Trabajo del catálogo",
        unidad="M2",
        cantidad=D(cantidad),
        precio_alzado=D(precio),
    )


@pytest.fixture
def conceptos(control, del_valle):
    """Cuatro conceptos a mano; el segundo de obra civil, después de uno de instalaciones."""
    return [
        _concepto(del_valle, control, "4.2.1", OBRA_CIVIL, "10", "1111.11"),  # 11,111.10
        _concepto(del_valle, control, "10.1.1", INSTALACIONES, "20", "2345.67"),  # 46,913.40
        _concepto(del_valle, control, "4.2.2", OBRA_CIVIL, "3", "5000.25"),  # 15,000.75
        _concepto(del_valle, control, "2.1", PRELIMINARES, "7", "300"),  # 2,100.00
    ]


@pytest.fixture
def borrador(control, del_valle, conceptos):
    elegido = borradores.crear(control, del_valle)
    for concepto, volumen in zip(conceptos, ["2", "1", "3", "1"], strict=True):
        borradores.a_mano(elegido, concepto, volumen=D(volumen), renglones=[("Calle", D(volumen))])
    return elegido


def _grupos(html) -> list[str]:
    return re.findall(r'data-grupo="([^"]*)"', html)


def _claves(html) -> list[str]:
    return re.findall(r"\b(4\.2\.1|4\.2\.2|10\.1\.1|2\.1)\b", html)


def _subtotal(html) -> str:
    return " ".join(elemento(html, "[data-subtotal-de-grupo]").split())


# El catálogo.


def test_el_catalogo_agrupa_en_orden_de_captura_con_subtotal_y_total(
    client, control, del_valle, conceptos
):
    client.force_login(control)

    html = client.get(reverse("cobro:catalogo", args=[del_valle.pk])).content.decode()

    tabla = elemento(html, "[data-catalogo]")
    assert _grupos(tabla) == EN_ORDEN_DE_CAPTURA
    obra_civil = elemento(tabla, f'[data-grupo="{OBRA_CIVIL}"]')
    assert _claves(obra_civil) == ["4.2.1", "4.2.2"]
    assert "$26,111.85" in _subtotal(obra_civil)
    assert "$46,913.40" in _subtotal(elemento(tabla, f'[data-grupo="{INSTALACIONES}"]'))
    assert "$2,100.00" in _subtotal(elemento(tabla, f'[data-grupo="{PRELIMINARES}"]'))
    assert "$75,125.25" in elemento(tabla, "[data-total-del-catalogo]")


# El borrador y la vista previa.


@pytest.mark.parametrize("pantalla", ["cobro:borrador", "cobro:estimacion"])
def test_el_borrador_y_la_vista_previa_agrupan_igual_con_subtotal(
    client, control, borrador, pantalla
):
    client.force_login(control)

    html = client.get(reverse(pantalla, args=[borrador.pk])).content.decode()

    tabla = elemento(html, "[data-conceptos-de-la-estimacion]")
    assert _grupos(tabla) == EN_ORDEN_DE_CAPTURA
    obra_civil = elemento(tabla, f'[data-grupo="{OBRA_CIVIL}"]')
    assert len(elementos(tabla, "[data-banda]")) == 3
    assert _claves(obra_civil) == ["4.2.1", "4.2.2"]
    # 2 × 1,111.11 + 3 × 5,000.25.
    assert "$17,222.97" in _subtotal(obra_civil)
    assert "$2,345.67" in _subtotal(elemento(tabla, f'[data-grupo="{INSTALACIONES}"]'))
    assert "$300.00" in _subtotal(elemento(tabla, f'[data-grupo="{PRELIMINARES}"]'))


# El PDF.


def test_el_pdf_junta_cada_grupo_bajo_un_encabezado_con_su_subtotal(borrador):
    (hoja,) = [h for h in paginas(pdf.de_la_estimacion(borrador)) if "Estimación" in h.splitlines()]
    lineas = hoja.splitlines()

    encabezados = [linea for linea in lineas if linea in EN_ORDEN_DE_CAPTURA]
    assert encabezados == EN_ORDEN_DE_CAPTURA
    claves = [linea.split(" ")[0] for linea in lineas if linea.startswith("4.2.")]
    inicio = lineas.index(OBRA_CIVIL)
    assert claves == ["4.2.1", "4.2.2"]
    assert lineas.index(INSTALACIONES) > inicio + 2  # las dos de obra civil, juntas
    assert f"Subtotal de {OBRA_CIVIL} $17,222.97" in lineas
    assert f"Subtotal de {INSTALACIONES} $2,345.67" in lineas
    assert f"Subtotal de {PRELIMINARES} $300.00" in lineas
    assert "Total de la estimación $19,868.64" in lineas
    # Los subtotales no cuentan dos veces en el total de la hoja.
    assert "Total de esta hoja $19,868.64 · Acumulado $19,868.64" in lineas


def test_el_pdf_de_una_emitida_antes_del_cambio_no_se_regenera(
    client, control, borrador, archivos_en_memoria, monkeypatch
):
    emitida = emitir(borrador)
    # El PDF que se guardó con la presentación anterior (sin grupos ni subtotales).
    anterior = b"%PDF-1.4 estimacion emitida con la presentacion anterior"
    archivos_en_memoria.objetos[emitida.pdf] = anterior
    monkeypatch.setattr(pdf, "de_la_estimacion", _no_se_regenera)
    client.force_login(control)

    respuesta = client.get(reverse("cobro:pdf", args=[emitida.pk]))

    assert respuesta.status_code == 200
    assert respuesta.content == anterior
    # Control: la vista previa de la misma emitida sí sale agrupada.
    html = client.get(reverse("cobro:estimacion", args=[emitida.pk])).content.decode()
    assert _grupos(elemento(html, "[data-conceptos-de-la-estimacion]")) == EN_ORDEN_DE_CAPTURA


def _no_se_regenera(*args, **kwargs):
    raise AssertionError("El PDF de una emitida no se vuelve a generar.")

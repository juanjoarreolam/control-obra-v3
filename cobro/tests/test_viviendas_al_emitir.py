"""Las viviendas a construir en el periodo de una emitida son las que llevó su PDF (#475): sin
capturarlas, emitir guarda las que proponía, y agregar viviendas al prototipo después no las
cambia ni en su vista previa ni al reemitirla. Todo con datos inventados."""

import re

import pytest
from django.urls import reverse

from cobro import borradores, emision
from cobro.tests.imagenes import paginas
from cobro.tests.utiles import capturar, emitir, ligado
from presupuesto import viviendas
from tests.elementos import elemento

pytestmark = pytest.mark.django_db


@pytest.fixture
def borrador(obra, control, presupuesto, del_valle, lotes, muros, archivos_en_memoria):
    """«4.2.1 Muros» cuenta por nivel, con la PB terminada en los Edificios 1 y 2; la PB tiene
    dos viviendas: el borrador propone 4."""
    viviendas.guardar_prototipo(control, presupuesto, {"PB": ["Norte", "Sur"]})
    ligado(del_valle, control, "nivel", [muros["Muro PB"]])
    for lote in lotes[:2]:
        capturar(archivos_en_memoria, obra, control, lote, [muros["Muro PB"]])
    return borradores.crear(control, del_valle)


def _con_tres_por_nivel(control, presupuesto):
    """La PB pasa a tres viviendas: hoy se propondrían 6."""
    viviendas.guardar_prototipo(control, presupuesto, {"PB": ["Norte", "Sur", "Oriente"]})


def _en_la_vista_previa(client, estimacion) -> int:
    html = client.get(reverse("cobro:estimacion", args=[estimacion.pk])).text
    (cuantas,) = re.findall(r"(\d+) viviendas? a construir", elemento(html, "[data-viviendas]"))
    return int(cuantas)


def _en_el_pdf(archivos_en_memoria, estimacion) -> int:
    estimacion.refresh_from_db()
    texto = " ".join(paginas(archivos_en_memoria.objetos[estimacion.pdf]))
    # Sale en el encabezado de cada hoja: todas dicen la misma.
    (cuantas,) = set(re.findall(r"Viviendas a construir en el periodo:\s*(\d+)", texto))
    return int(cuantas)


def test_sin_capturarlas_la_emitida_sigue_con_las_de_su_pdf_y_la_reemitida_tambien(
    client, control, presupuesto, borrador, archivos_en_memoria
):
    emitida = emitir(borrador)
    assert _en_el_pdf(archivos_en_memoria, emitida) == 4

    _con_tres_por_nivel(control, presupuesto)
    client.force_login(control)

    assert _en_la_vista_previa(client, emitida) == 4
    reemitida = emitir(emision.cancelar(control, emitida, "Revisar el periodo"))
    assert _en_la_vista_previa(client, reemitida) == 4
    assert _en_el_pdf(archivos_en_memoria, reemitida) == 4


def test_la_que_las_capturo_sigue_con_las_suyas(
    client, control, presupuesto, borrador, archivos_en_memoria
):
    borradores.cambiar(borrador, inicio=borrador.inicio, fin=borrador.fin, viviendas=12)
    emitida = emitir(borrador)

    _con_tres_por_nivel(control, presupuesto)
    client.force_login(control)

    assert _en_el_pdf(archivos_en_memoria, emitida) == 12
    assert _en_la_vista_previa(client, emitida) == 12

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
from tests.elementos import elemento, elementos, texto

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


def _propuesta_y_aviso(client, borrador) -> tuple[int, list[str]]:
    """Cuántas viviendas dice el borrador que propone, y si avisa que las guardadas son otras."""
    html = client.get(reverse("cobro:borrador", args=[borrador.pk])).text
    propuestas = texto(elemento(html, "[data-viviendas-propuestas]"))
    (cuantas,) = re.findall(r"Viviendas propuestas: (\d+)", propuestas)
    return int(cuantas), [texto(a) for a in elementos(html, "[data-viviendas-distintas]")]


def test_el_borrador_avisa_si_las_guardadas_no_son_las_que_propone(
    client, control, del_valle, lotes, borrador
):
    """El que nace de cancelar trae las 4 de la emitida; al excluir el Edificio 2 propone 2."""
    client.force_login(control)
    assert _propuesta_y_aviso(client, borrador) == (4, [])  # sin capturar: siguen la propuesta
    nuevo = emision.cancelar(control, emitir(borrador), "El Edificio 2 no iba")
    assert _propuesta_y_aviso(client, nuevo) == (4, [])

    concepto = del_valle.conceptos.get()
    borradores.elegir_unidades(nuevo, concepto, excluidas=[(lotes[1], "PB", "")])

    aviso = (
        "Este borrador tiene guardadas 4 viviendas, no las 2 de la propuesta. Si no es a "
        "propósito, corrige el número o déjalo vacío para usar la propuesta."
    )
    assert _propuesta_y_aviso(client, nuevo) == (2, [aviso])
    # Vacío, vuelve a la propuesta y ya no avisa.
    datos = {"inicio": nuevo.inicio.isoformat(), "fin": nuevo.fin.isoformat(), "viviendas": ""}
    client.post(reverse("cobro:borrador", args=[nuevo.pk]), datos)
    nuevo.refresh_from_db()
    assert nuevo.viviendas is None
    assert _propuesta_y_aviso(client, nuevo) == (2, [])


@pytest.mark.parametrize(
    ("guardadas", "aviso"),
    [
        (3, "Este borrador tiene guardadas 3 viviendas, no las 4 de la propuesta."),
        (1, "Este borrador tiene guardada 1 vivienda, no las 4 de la propuesta."),
        (4, None),  # control: las mismas que propone
    ],
)
def test_el_borrador_avisa_tambien_si_guardo_menos_de_las_que_propone(
    client, control, borrador, guardadas, aviso
):
    borradores.cambiar(borrador, inicio=borrador.inicio, fin=borrador.fin, viviendas=guardadas)
    client.force_login(control)

    propuesta, avisos = _propuesta_y_aviso(client, borrador)

    assert propuesta == 4
    que_hacer = "Si no es a propósito, corrige el número o déjalo vacío para usar la propuesta."
    assert avisos == ([] if aviso is None else [f"{aviso} {que_hacer}"])

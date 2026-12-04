"""El rótulo «De toda la obra: vivienda y urbanización» bajo el título de las tres vistas del
reporte de costo y en los datos de su Excel, solo cuando la obra trae los dos tipos entre sus
presupuestos vigentes (spec #525, puntos 3 y 4). El reporte sigue con una sola cifra; una obra
de un solo tipo se ve como antes. La vista por partida filtrada a un tipo, un presupuesto o un
lote ya no es de toda la obra: ni ella ni su Excel lo llevan."""

import re

import pytest
from django.urls import reverse

from compras.tests.utiles import arboleda
from presupuesto import vigente
from presupuesto.models import Presupuesto
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico
from reportes.tests.test_excel import _filas, _libro
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

ROTULO = "De toda la obra: vivienda y urbanización"
VISTAS = ["reportes:obra", "reportes:partidas", "reportes:semanas"]
EXCELES = [
    ("reportes:obra_excel", "Obra"),
    ("reportes:partidas_excel", "Por partida"),
    ("reportes:semanas_excel", "Por semana"),
]


@pytest.fixture
def con_los_dos():
    g = arboleda()  # vivienda
    publicar_sintetico(g.obra, de_otro_archivo("Urbanización sintética"))
    return g


@pytest.fixture(params=[2, None], ids=["vivienda", "urbanizacion"])
def de_un_solo_tipo(request):
    g = arboleda(nivel_de_lotificacion=request.param)
    # Otro presupuesto del mismo tipo: dos presupuestos no son dos tipos.
    publicar_sintetico(
        g.obra, de_otro_archivo("Otro sintético"), nivel_de_lotificacion=request.param
    )
    return g


def _pantalla(client, g, ruta) -> str:
    client.force_login(g.direccion)
    respuesta = client.get(reverse(ruta, args=[g.obra.pk]))
    assert respuesta.status_code == 200
    return respuesta.text


def _excel(client, g, ruta) -> list[tuple]:
    client.force_login(g.direccion)
    return _filas(_libro(client.get(reverse(ruta, args=[g.obra.pk]))))


def _datos(filas) -> list[tuple]:
    """Las filas desde la de «Reporte de costo», la primera de los datos del reporte."""
    inicio = next(i for i, fila in enumerate(filas) if fila[0] == "Reporte de costo")
    return filas[inicio:]


@pytest.mark.parametrize("ruta", VISTAS)
def test_con_los_dos_tipos_cada_vista_lleva_el_rotulo_bajo_el_titulo(client, con_los_dos, ruta):
    html = _pantalla(client, con_los_dos, ruta)

    assert texto(elemento(html, "[data-de-toda-la-obra]")) == ROTULO
    assert re.search(r"<h1>Reporte de costo</h1>\s*<p [^>]*data-de-toda-la-obra", html)


@pytest.mark.parametrize("ruta", VISTAS)
def test_una_obra_de_un_solo_tipo_no_lo_lleva(client, de_un_solo_tipo, ruta):
    html = _pantalla(client, de_un_solo_tipo, ruta)

    assert "<h1>Reporte de costo</h1>" in html  # la pantalla salió, con su título
    assert "data-de-toda-la-obra" not in html
    assert ROTULO not in html


@pytest.mark.parametrize(("ruta", "vista"), EXCELES)
def test_con_los_dos_tipos_el_excel_lo_dice_bajo_su_titulo(client, con_los_dos, ruta, vista):
    titulo, rotulo, obra, de_la_vista = _datos(_excel(client, con_los_dos, ruta))[:4]

    assert titulo[0] == "Reporte de costo"
    assert rotulo[0] == ROTULO
    assert all(celda is None for celda in rotulo[1:])
    assert obra[:2] == ("Obra", con_los_dos.obra.nombre)
    assert de_la_vista[:2] == ("Vista", vista)


def _filtros(g) -> dict[str, dict]:
    """Cada filtro de la vista por partida, solo."""
    lote = vigente.lotes(g.presupuesto)[0]
    return {
        "tipo": {"tipo": "urbanizacion"},
        "presupuesto": {"presupuesto": g.presupuesto.pk},
        "lote": {"lote": lote.pk},
    }


@pytest.mark.parametrize("filtro", ["tipo", "presupuesto", "lote"])
def test_la_vista_por_partida_filtrada_no_lo_lleva_ni_en_su_excel(client, con_los_dos, filtro):
    g = con_los_dos
    client.force_login(g.direccion)
    parametros = _filtros(g)[filtro]

    pantalla = client.get(reverse("reportes:partidas", args=[g.obra.pk]), parametros)
    excel = _filas(
        _libro(client.get(reverse("reportes:partidas_excel", args=[g.obra.pk]), parametros))
    )
    sin_filtro = _pantalla(client, g, "reportes:partidas")

    assert pantalla.status_code == 200
    assert "<h1>Reporte de costo</h1>" in pantalla.text  # la pantalla salió, con su título
    assert "data-de-toda-la-obra" not in pantalla.text
    assert ROTULO not in pantalla.text
    datos = _datos(excel)
    assert datos[1][:2] == ("Obra", g.obra.nombre)  # la obra, justo bajo el título
    assert datos[2][:2] == ("Vista", "Por partida")
    assert not [celda for fila in excel for celda in fila if ROTULO in str(celda)]
    # Control: sin filtro, la misma vista de la misma obra sí lo lleva.
    assert texto(elemento(sin_filtro, "[data-de-toda-la-obra]")) == ROTULO


@pytest.mark.parametrize(("ruta", "vista"), EXCELES[:1])
def test_un_presupuesto_sin_version_vigente_no_cuenta_en_el_excel(client, ruta, vista):
    g = arboleda()  # vivienda
    Presupuesto.objects.create(
        obra=g.obra, nombre="Urbanización sin publicar", archivo_de_opus="x", familia_de_opus="y"
    )

    filas = _excel(client, g, ruta)

    datos = _datos(filas)
    assert datos[1][:2] == ("Obra", g.obra.nombre)
    assert datos[2][:2] == ("Vista", vista)
    assert not [celda for fila in filas for celda in fila if ROTULO in str(celda)]


@pytest.mark.parametrize(("ruta", "vista"), EXCELES)
def test_con_un_solo_tipo_el_excel_no_lo_dice(client, de_un_solo_tipo, ruta, vista):
    filas = _excel(client, de_un_solo_tipo, ruta)

    # Control: sus datos salen, con la obra justo bajo el título, como antes.
    datos = _datos(filas)
    assert datos[1][:2] == ("Obra", de_un_solo_tipo.obra.nombre)
    assert datos[2][:2] == ("Vista", vista)
    assert not [celda for fila in filas for celda in fila if ROTULO in str(celda)]

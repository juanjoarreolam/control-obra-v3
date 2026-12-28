"""Pagos, su reporte y Lo retenido se leen enteros en su ancho, en Chromium (fixture `navegador`):
en el celular cada dato va con su rótulo, también el pie, nada se sale de lado y los filtros van de
dos en dos, cada etiqueta sobre su campo; en el escritorio más angosto (1024 px) el folio de la
factura y «Mover fechas» no se parten. Que ninguna tabla esconda columnas a 1280 px lo vigila
`tests/test_las_tablas_caben_en_navegador.py`.

Los datos están en `pagos.tests.casos_de_las_fechas`; el reloj, quieto el miércoles 4 nov."""

import pytest
from django.urls import reverse

from pagos.tests.casos_de_las_fechas import HOY, Fechas
from tests.a_la_hora import a_las
from tests.navegador import CELULAR, ESCRITORIO_CHICO, abrir, ancho_de_la_pagina

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

ROTULOS = """fila => [...fila.children]
  .filter(celda => celda.offsetWidth)
  .map(celda => getComputedStyle(celda, '::before').content)
  .map(rotulo => rotulo === 'none' ? '' : rotulo.replaceAll('"', ''))
"""


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    casos = Fechas(archivos_en_memoria)
    a_las(time_machine, HOY)
    return casos


def test_en_el_celular_cada_dato_de_lo_por_pagar_va_con_su_rotulo(navegador, c):
    pagina = abrir(navegador, c.contabilidad, reverse("pagos:lo_por_pagar"), CELULAR)

    renglon = pagina.locator("[data-renglon]").first
    # El documento abre el renglón, sin rótulo; «Mover fechas» lo cierra.
    assert renglon.evaluate(ROTULOS) == [
        "",
        "Contrato",
        "Contratista",
        "Obra",
        "Vence",
        "Programada",
        "Proximidad",
        "Saldo con IVA",
        "",
    ]
    assert ancho_de_la_pagina(pagina) == CELULAR


def test_en_el_celular_el_reporte_rotula_tambien_su_pie(navegador, c):
    reporte = abrir(navegador, c.contabilidad, reverse("pagos:reporte"), CELULAR)
    del_reporte = [
        "Pagado",
        "Programado",
        "Vencido al 8 Nov",
        "Por vencer al 8 Nov",
        "Retenido por devolver",
    ]
    tabla = reporte.locator(".tabla").first
    assert tabla.locator("tbody tr").first.evaluate(ROTULOS) == ["Obra", "Empresa", *del_reporte]
    assert tabla.locator("tfoot tr").first.evaluate(ROTULOS) == ["", *del_reporte]
    assert ancho_de_la_pagina(reporte) == CELULAR


def test_en_el_celular_los_filtros_van_de_dos_en_dos_cada_etiqueta_sobre_su_campo(navegador, c):
    pagina = abrir(navegador, c.contabilidad, reverse("pagos:reporte"), CELULAR)

    campos = pagina.locator("form.filtros label").evaluate_all(
        """etiquetas => etiquetas.map(etiqueta => {
          const suya = etiqueta.getBoundingClientRect();
          const campo = etiqueta.control.getBoundingClientRect();
          return {x: Math.round(campo.x), y: Math.round(campo.y),
                  encima: suya.bottom <= campo.top + 1 && Math.abs(suya.x - campo.x) <= 1};
        })"""
    )
    assert len(campos) == 4 and all(campo["encima"] for campo in campos)
    primero, segundo, tercero, cuarto = campos
    assert primero["y"] == segundo["y"] < tercero["y"] == cuarto["y"]
    assert primero["x"] == tercero["x"] < segundo["x"] == cuarto["x"]


def test_en_el_escritorio_mas_angosto_el_folio_y_mover_fechas_no_se_parten(navegador, c):
    pagina = abrir(navegador, c.contabilidad, reverse("pagos:lo_por_pagar"), ESCRITORIO_CHICO)

    renglones = "e => e.getClientRects().length"
    folios = pagina.locator("[data-documento] a > span:first-child:not(.tenue)")
    ligas = pagina.locator("[data-mover-fechas] a")
    assert folios.count() > 1 and ligas.count() > 1
    assert {folios.nth(i).evaluate(renglones) for i in range(folios.count())} == {1}
    assert {ligas.nth(i).evaluate(renglones) for i in range(ligas.count())} == {1}

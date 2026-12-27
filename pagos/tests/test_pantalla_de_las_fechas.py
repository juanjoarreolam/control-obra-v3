"""La pantalla de Pagos con las fechas y los colores (#44): lo que la consulta no ve. Cada
renglón muestra su vencimiento, su programada y su proximidad, y el renglón lleva su color; lo
por facturar, sin fechas; lo a favor, sin color.

Los datos están en `pagos.tests.casos_de_las_fechas`; el reloj, quieto el miércoles 4 nov.
"""

import pytest
from django.urls import reverse

from pagos.tests.casos_de_las_fechas import HOY, Fechas
from tests.a_la_hora import a_las
from tests.elementos import columnas, elemento, elementos, etiqueta, texto

pytestmark = pytest.mark.django_db

URL = reverse("pagos:lo_por_pagar")


@pytest.fixture
def html(client, archivos_en_memoria, time_machine):
    c = Fechas(archivos_en_memoria)
    a_las(time_machine, HOY)
    client.force_login(c.contabilidad)
    respuesta = client.get(URL)
    assert respuesta.status_code == 200
    return respuesta.text


def _renglon(html: str, documento: str) -> str:
    """El único renglón de lo por pagar cuyo documento empieza con `documento`."""
    (hallado,) = [
        r
        for r in elementos(html, "[data-renglon]")
        if texto(elemento(r, "[data-documento]")).startswith(documento)
    ]
    return hallado


def _fechas(renglon: str) -> tuple[str, str, str]:
    return tuple(
        texto(elemento(renglon, celda))
        for celda in ("[data-vence]", "[data-programada]", "[data-proximidad]")
    )


def test_la_tabla_dice_vence_programada_y_proximidad(html):
    tabla = elemento(html, "[data-por-pagar]")

    assert columnas(tabla)[4:7] == ["Vence", "Programada", "Proximidad"]


def _sumas(html: str) -> list[str]:
    """Lo que dice el recuadro del total: cada proximidad con su suma, de la más urgente a la
    menos."""
    recuadro = elemento(html, "[data-por-proximidad]")
    return [texto(s) for s in elementos(recuadro, "[data-suma]")]


def test_el_recuadro_dice_cuanto_hay_en_cada_proximidad_y_el_total(html):
    # Vencido: Fa 1,160, Ga 580, la estimación 2 por 4,060 y A1 por 11,600. Esta semana: Fb 580,
    # Gb 1,160, He 116, la estimación 1 por 8,120 y K1 1,160. La próxima: Fc 348, Hf 174, Hg 290,
    # A2 por 5,800 y K2 580. Después: Fd 232, Hh 406 y lo por facturar de CA-1 (8,294) y CI-1 (580).
    assert _sumas(html) == [
        "Vencido $17,400.00",
        "Esta semana $11,136.00",
        "La próxima $7,192.00",
        "Después $9,512.00",
    ]
    assert texto(elemento(html, "[data-total]")) == "Total por pagar $45,240.00"


def test_con_un_filtro_las_sumas_son_de_lo_que_sale_y_la_que_no_tiene_nada_va_en_cero(
    client, archivos_en_memoria, time_machine
):
    c = Fechas(archivos_en_memoria)
    a_las(time_machine, HOY)
    client.force_login(c.contabilidad)

    html = client.get(URL, {"obra": c.cumbres.pk}).text

    assert _sumas(html) == [
        "Vencido $0.00",
        "Esta semana $1,160.00",
        "La próxima $580.00",
        "Después $580.00",
    ]
    assert texto(elemento(html, "[data-total]")) == "Total por pagar $2,320.00"


def test_bajo_el_titulo_va_una_linea_y_como_se_calcula_viene_plegado(html):
    linea = texto(elemento(html, "[data-que-lleva]"))
    assert linea == "Lo que se debe en tus obras, con IVA, por fecha programada."

    calculo = elemento(html, "[data-como-se-calcula]")
    assert calculo.startswith("<details") and " open" not in etiqueta(
        html, "[data-como-se-calcula]"
    )
    assert "de la más antigua a la más nueva" in texto(calculo)
    # Los colores no se explican: cada renglón dice su proximidad con palabras.
    assert "en rojo" not in texto(elemento(html, "#contenido"))


def test_cada_renglon_muestra_su_vencimiento_su_programada_y_su_proximidad(html):
    assert _fechas(_renglon(html, "Factura F1")) == ("31 Oct 2026", "31 Oct 2026", "Vencido")
    assert _fechas(_renglon(html, "Factura F2")) == ("4 Nov 2026", "4 Nov 2026", "Esta semana")
    assert _fechas(_renglon(html, "Factura F3")) == ("11 Nov 2026", "11 Nov 2026", "La próxima")
    assert _fechas(_renglon(html, "Factura F4")) == ("19 Nov 2026", "19 Nov 2026", "Después")
    assert _fechas(_renglon(html, "Estimación de subcontrato 2")) == (
        "1 Oct 2026",
        "1 Oct 2026",
        "Vencido",
    )


def test_lo_por_facturar_de_ca1_sale_sin_fechas_y_despues(html):
    (por_facturar,) = [
        r
        for r in elementos(html, "[data-renglon]")
        if texto(elemento(r, "[data-documento]")) == "Por facturar"
        and texto(elemento(r, "[data-pedido-o-contrato]")) == "CA-1"
    ]

    assert _fechas(por_facturar) == ("—", "—", "Después")


def test_cada_renglon_lleva_su_color(html):
    assert 'data-color="vencido"' in etiqueta(_renglon(html, "Factura F1"), "[data-renglon]")
    assert 'data-color="esta-semana"' in etiqueta(_renglon(html, "Factura F2"), "[data-renglon]")
    assert 'data-color="la-proxima"' in etiqueta(_renglon(html, "Factura F3"), "[data-renglon]")
    assert 'data-color="despues"' in etiqueta(_renglon(html, "Factura F4"), "[data-renglon]")


def test_lo_a_favor_de_ca5_no_lleva_color(html):
    (ca5,) = elementos(elemento(html, "[data-a-favor]"), "[data-renglon-a-favor]")

    assert texto(ca5).startswith("CA-5")
    assert "data-color" not in ca5
    assert "proximidad" not in ca5
    # Control: los renglones por pagar sí lo llevan.
    assert all(
        "data-color=" in etiqueta(r, "[data-renglon]") for r in elementos(html, "[data-renglon]")
    )


def test_la_lista_va_por_fecha_programada_con_lo_por_facturar_al_final(html):
    programadas = [
        texto(elemento(r, "[data-programada]")) for r in elementos(html, "[data-renglon]")
    ]

    assert programadas[:3] == ["1 Sep 2026", "1 Oct 2026", "31 Oct 2026"]
    assert programadas[-2:] == ["—", "—"]

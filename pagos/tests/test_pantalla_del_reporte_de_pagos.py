"""La pantalla del reporte de pagos (#49) y su Excel: lo que la función del reporte no ve. Quién
la abre, el periodo y los filtros que manda la dirección, y el Excel, que lleva lo mismo que la
pantalla, renglón por renglón. Los ayudantes que leen el Excel son copia de los de
`reportes/tests/test_excel.py`: Pagos va debajo de Reportes.

Los datos están en `pagos.tests.casos_del_reporte`; el reporte se consulta el 20 nov.
"""

import datetime
import io
from decimal import Decimal as D

import pytest
from django.urls import reverse
from openpyxl import load_workbook

from pagos.excel import IMPORTES
from pagos.tests.casos_del_reporte import Reporte
from tests.elementos import columnas, elemento, elementos, etiqueta, texto

pytestmark = pytest.mark.django_db

URL = reverse("pagos:reporte")
EXCEL = reverse("pagos:reporte_excel")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
QUINCENA_DEL_1 = {"periodo": "quincena", "dia": "2026-11-01"}
SEMANA_DEL_2 = {"periodo": "semana", "dia": "2026-11-02"}

# La quincena del 1 al 15 nov, como la pide el ticket: grupo, pagado, programado, vencido, por
# vencer y retenido.
LA_QUINCENA = [
    ("Arboleda", "Constructora Robledo", "10590.00", "9587.50", "12240.00", "7230.00", "406.00"),
    ("Arboleda", "Grupo CIMA", "0.00", "1160.00", "1160.00", "0.00", "0.00"),
    ("Cumbres", "Grupo CIMA", "500.00", "0.00", "0.00", "1820.00", "0.00"),
]
# Y su detalle de lo programado: G1, la estimación 1, J1 y H1, con su programada y su saldo al
# cierre.
ROBLEDO, BOSQUE = ("Arboleda", "Constructora Robledo"), "Materiales del Bosque"
LO_PROGRAMADO = [
    (*ROBLEDO, "Factura G1", "CA-2", BOSQUE, datetime.date(2026, 11, 8), "2320.00"),
    (
        *ROBLEDO,
        "Estimación de subcontrato 1",
        "C-1",
        "Eléctricos Sur",
        datetime.date(2026, 11, 14),
        "6120.00",
    ),
    (*ROBLEDO, "Factura J1", "CA-3", BOSQUE, datetime.date(2026, 11, 15), "1147.50"),
    ("Arboleda", "Grupo CIMA", "Factura H1", "CI-2", BOSQUE, datetime.date(2026, 11, 2), "1160.00"),
]


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    return Reporte(archivos_en_memoria, time_machine)


def _abrir(client, usuario, url=URL, **parametros):
    client.force_login(usuario)
    return client.get(url, parametros)


def _pesos(monto) -> str:
    return f"${D(monto):,.2f}"


def _fecha(dia: datetime.date) -> str:
    """Como la pinta la pantalla: «8 Nov 2026»."""
    return f"{dia.day} {dia.strftime('%b')} {dia.year}"


def _renglones(html: str, marca: str) -> list[str]:
    return [texto(r) for r in elementos(html, marca)]


def _leidos(*celdas) -> str:
    """Un renglón de la pantalla como se lee: sus celdas, una tras otra."""
    return " ".join(str(c) for c in celdas)


# El Excel, con los ayudantes de `reportes/tests/test_excel.py`.


def _libro(respuesta):
    assert respuesta.status_code == 200
    assert respuesta["Content-Type"] == XLSX
    (hoja,) = load_workbook(io.BytesIO(respuesta.content)).worksheets
    return hoja


def _filas(hoja) -> list[tuple]:
    return [tuple(fila) for fila in hoja.iter_rows(values_only=True)]


def _bloque(filas, *encabezado: str) -> list[tuple]:
    """Las filas bajo la que empieza con `encabezado`, hasta la siguiente vacía."""
    inicio = next(i for i, fila in enumerate(filas) if fila[: len(encabezado)] == encabezado)
    bloque = []
    for fila in filas[inicio + 1 :]:
        if all(celda is None for celda in fila):
            break
        bloque.append(fila)
    return bloque


def _numero(celda):
    """Lo que trae una celda numérica, como Decimal; None si está vacía."""
    if celda is None:
        return None
    assert isinstance(celda, int | float), celda
    return D(str(celda)).quantize(D("0.01"))


# La pantalla.


def test_contabilidad_ve_la_quincena_del_1_al_15_nov_por_empresa_y_obra(client, c):
    respuesta = _abrir(client, c.contabilidad, **QUINCENA_DEL_1)

    assert respuesta.status_code == 200
    html = respuesta.text
    assert texto(elemento(html, "[data-periodo]")) == "Quincena del 01/11/2026 al 15/11/2026"
    assert _renglones(html, "[data-grupo]") == [
        _leidos(obra, empresa, *map(_pesos, montos)) for obra, empresa, *montos in LA_QUINCENA
    ]
    assert _renglones(html, "[data-renglon-programado]") == [
        _leidos(*datos, _fecha(programada), _pesos(saldo))
        for *datos, programada, saldo in LO_PROGRAMADO
    ]
    # El periodo y el día elegidos se quedan en el formulario.
    filtros = elemento(html, "[data-filtros]")
    assert "selected" in elemento(filtros, "[data-opcion=quincena]")
    assert 'value="2026-11-01"' in filtros


def test_un_anticipo_programado_se_nombra_por_su_fecha(client, c):
    html = _abrir(client, c.contabilidad, periodo="quincena", dia="2026-11-16").text

    # A2, programado el 16 nov: lo único programado en la quincena del 16 al 30 nov.
    assert _renglones(html, "[data-renglon-programado]") == [
        _leidos(
            *ROBLEDO,
            "Anticipo al contratista del 16/11/2026",
            "C-1",
            "Eléctricos Sur",
            "16 Nov 2026",
            "$1,160.00",
        )
    ]


def test_sin_periodo_ni_dia_es_la_semana_de_hoy(client, c):
    html = _abrir(client, c.contabilidad).text

    assert texto(elemento(html, "[data-periodo]")) == "Semana del 16/11/2026 al 22/11/2026"
    # Control: pedir la semana del 2 nov trae la del 2 al 8.
    html = _abrir(client, c.contabilidad, **SEMANA_DEL_2).text
    assert texto(elemento(html, "[data-periodo]")) == "Semana del 02/11/2026 al 08/11/2026"


@pytest.mark.parametrize(
    "pedido", [{"periodo": "mes"}, {"dia": "2026-11-31"}, {"dia": "ayer"}, {"obra": "999999"}]
)
def test_un_periodo_un_dia_o_una_obra_que_no_existe_responde_404(client, c, pedido):
    """La empresa que el filtro no ofrece: `test_filtros_de_lo_que_no_ve.py`."""
    assert _abrir(client, c.contabilidad, **pedido).status_code == 404
    assert _abrir(client, c.contabilidad, EXCEL, **pedido).status_code == 404
    assert _abrir(client, c.contabilidad, periodo="", dia="").status_code == 200  # control


def test_quien_ve_costos_solo_en_arboleda_no_ve_cumbres(client, c):
    html = _abrir(client, c.repartido, **SEMANA_DEL_2).text

    assert "Cumbres" not in html
    # Control: sí ve Arboleda-Robledo, con $5,590.00 pagados en la semana del 2 al 8 nov.
    assert _renglones(html, "[data-grupo]")[0].startswith(
        "Arboleda Constructora Robledo $5,590.00 "
    )


def test_direccion_la_abre_y_quien_ve_pedidos_sin_pagos_recibe_403(client, c):
    for url in (URL, EXCEL):
        assert _abrir(client, c.ve_pedidos, url).status_code == 403
        assert _abrir(client, c.direccion, url).status_code == 200  # control


def test_enviarle_algo_responde_403(client, c):
    client.force_login(c.contabilidad)

    assert client.post(URL).status_code == 403
    assert client.post(EXCEL).status_code == 403
    assert client.get(URL).status_code == 200  # control


def test_pagos_liga_al_reporte_y_su_excel_envia_los_filtros(client, c):
    pagos = _abrir(client, c.contabilidad, reverse("pagos:lo_por_pagar")).text
    assert f'href="{URL}"' in elemento(pagos, "[data-pantallas-de-pagos]")

    html = _abrir(client, c.contabilidad, empresa=c.cima.pk, **SEMANA_DEL_2).text
    filtros = elemento(html, "#filtros-de-pagos")
    boton = etiqueta(html, "[data-descargar-excel]")
    assert 'type="submit"' in boton and 'form="filtros-de-pagos"' in boton
    assert f'formaction="{EXCEL}"' in boton
    # Lo que envía es lo que dicen los campos, con lo elegido.
    assert 'method="get"' in filtros and 'value="2026-11-02"' in filtros
    for elegida in ("semana", c.cima.pk):
        assert f'data-opcion="{elegida}" selected' in filtros, elegida


def test_vencido_y_por_vencer_dicen_contra_que_dia_en_la_pantalla_y_en_el_excel(client, c):
    """La semana del 2 al 8 de noviembre y la quincena del 1 al 15: el cierre, no el día de hoy."""
    for pedido, al_cierre in ((SEMANA_DEL_2, "al 8 Nov"), (QUINCENA_DEL_1, "al 15 Nov")):
        html = _abrir(client, c.contabilidad, **pedido).text
        encabezados = columnas(elemento(html, "[data-por-grupo]"))
        en_el_excel = _filas(_libro(_abrir(client, c.contabilidad, EXCEL, **pedido)))[0]

        assert encabezados[4:6] == [f"Vencido {al_cierre}", f"Por vencer {al_cierre}"]
        assert list(en_el_excel[:7]) == encabezados


# El Excel lleva lo mismo que la pantalla, renglón por renglón.


def test_el_excel_de_la_quincena_lleva_los_grupos_y_el_detalle_de_lo_programado(client, c):
    respuesta = _abrir(client, c.contabilidad, EXCEL, **QUINCENA_DEL_1)

    hoja = _libro(respuesta)
    assert (
        'filename="reporte-de-pagos-quincena-2026-11-01.xlsx"' in (respuesta["Content-Disposition"])
    )
    filas = _filas(hoja)
    assert filas[0] == (
        "Obra",
        "Empresa",
        "Pagado",
        "Programado",
        "Vencido al 15 Nov",
        "Por vencer al 15 Nov",
        "Retenido por devolver",
    )
    grupos = _bloque(filas, "Obra", "Empresa", "Pagado")
    assert [(o, e, *map(_numero, montos)) for o, e, *montos in grupos] == [
        *((o, e, *map(D, montos)) for o, e, *montos in LA_QUINCENA),
        ("Total", None, D("11090.00"), D("10747.50"), D("13400.00"), D("9050.00"), D("406.00")),
    ]
    programado = _bloque(filas, "Obra", "Empresa", "Documento")
    assert [
        (*datos, programada.date(), _numero(saldo)) for *datos, programada, saldo in programado
    ] == [(*datos, programada, D(saldo)) for *datos, programada, saldo in LO_PROGRAMADO]
    inicio = next(i for i, fila in enumerate(filas) if fila[0] == "Reporte de pagos")
    assert [fila[:2] for fila in filas[inicio : inicio + 6]] == [
        ("Reporte de pagos", "Quincena del 01/11/2026 al 15/11/2026"),
        ("Del", datetime.datetime(2026, 11, 1)),
        ("Al", datetime.datetime(2026, 11, 15)),
        ("Empresa", "Todas"),
        ("Obra", "Todas"),
        ("Importes", IMPORTES),
    ]


def test_el_excel_y_la_pantalla_llevan_los_mismos_renglones_con_los_filtros(client, c):
    filtros = {"empresa": c.cima.pk, **SEMANA_DEL_2}
    html = _abrir(client, c.contabilidad, **filtros).text
    filas = _filas(_libro(_abrir(client, c.contabilidad, EXCEL, **filtros)))

    en_la_pantalla = _renglones(html, "[data-grupo]")
    en_el_excel = [
        _leidos(o, e, *(_pesos(_numero(m)) for m in montos))
        for o, e, *montos in _bloque(filas, "Obra", "Empresa", "Pagado")[:-1]
    ]
    assert en_el_excel == en_la_pantalla
    # Con CIMA elegida: Arboleda-CIMA con $1,160.00 programado y vencido, y Cumbres-CIMA con
    # $500.00 pagados y $1,820.00 por vencer; nada de Robledo.
    assert en_la_pantalla == [
        "Arboleda Grupo CIMA $0.00 $1,160.00 $1,160.00 $0.00 $0.00",
        "Cumbres Grupo CIMA $500.00 $0.00 $0.00 $1,820.00 $0.00",
    ]
    assert ("Empresa", "Grupo CIMA") in [f[:2] for f in filas]
    # Lo programado, igual: H1 en los dos.
    assert _renglones(html, "[data-renglon-programado]") == [
        _leidos(o, e, doc, folio, quien, _fecha(programada.date()), _pesos(_numero(saldo)))
        for o, e, doc, folio, quien, programada, saldo in _bloque(
            filas, "Obra", "Empresa", "Documento"
        )
    ]

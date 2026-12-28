"""El Excel de las tres vistas del reporte de costo (#242): un libro de una hoja por vista con las
mismas columnas, filas, totales y filtros que la pantalla, armado desde `reportes.costo`. Los
importes son números a centavos y la fecha «Acumulado al», una fecha. ADR 0004: las descargas exigen
«ver reportes» y «ver costos»."""

import datetime
import html
import io
import re
from decimal import ROUND_HALF_UP
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import load_workbook

from almacen import salidas
from compras.tests.utiles import arboleda
from nomina import previa
from obras.tests.utiles import crear_maistro, crear_usuario
from presupuesto import partidas
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    modificado_en_opus,
    muros_del_edificio_1_al_2,
    publicar_sintetico,
    renglon_de_opus,
)
from reportes import costo
from reportes.tests import accesos
from reportes.tests import test_costo as base
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

_hoy, armada = base._hoy, base.armada
almacenista, cemex, robledo, foto, cabo, rh, contabilidad = (
    base.almacenista,
    base.cemex,
    base.robledo,
    base.foto,
    base.cabo,
    base.rh,
    base.contabilidad,
)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
AL = datetime.date(2026, 10, 13)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def con_nomina_previa(g):
    previa.guardar(crear_usuario("recursos-humanos"), g.obra, datetime.date(2026, 9, 30), D("3000"))
    return g


def _url(vista, obra, **parametros):
    url = reverse(vista, args=[obra.pk])
    if parametros:
        url += "?" + "&".join(f"{k}={v}" for k, v in parametros.items())
    return url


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


def _a_centavos(monto):
    return None if monto is None else monto.quantize(D("0.01"), ROUND_HALF_UP)


def _al_decimo(porcentaje):
    return None if porcentaje is None else porcentaje.quantize(D("0.1"), ROUND_HALF_UP)


def _numero(celda):
    """Lo que trae una celda numérica, como Decimal; None si está vacía."""
    if celda is None:
        return None
    assert isinstance(celda, int | float), celda
    return D(str(celda))


def _renglon(r: costo.RenglonDelCosto) -> tuple:
    return (
        r.nombre,
        _a_centavos(r.presupuesto),
        _a_centavos(r.ganado),
        _a_centavos(r.real),
        _a_centavos(r.diferencia),
        _al_decimo(r.desviacion),
    )


def _leido(fila, numericas=range(1, 6)) -> tuple:
    return tuple(_numero(c) if i in numericas else c for i, c in enumerate(fila))


def test_el_excel_de_la_obra_trae_los_renglones_por_tipo_de_costo(client, con_nomina_previa):
    g = con_nomina_previa
    client.force_login(g.direccion)

    respuesta = client.get(_url("reportes:obra_excel", g.obra, al=AL.isoformat()))

    hoja = _libro(respuesta)
    assert hoja.title == "Obra"
    assert (
        'filename="costo-bosques-arboleda-obra-2026-10-13.xlsx"' in respuesta["Content-Disposition"]
    )
    filas = _filas(hoja)
    assert filas[0][:6] == (
        "Tipo de insumo",
        "Presupuesto",
        "Ganado",
        "Real",
        "Real menos ganado",
        "Desviación %",
    )
    reporte = costo.de_la_obra(g.obra, AL, con_bolsa=True)
    esperado = [
        _renglon(r) for r in (*reporte.por_tipo, reporte.bolsa, reporte.sin_partida, reporte.total)
    ]
    assert [_leido(f[:6]) for f in _bloque(filas, "Tipo de insumo")] == esperado
    assert esperado[1][3] == D("3000")  # la nómina previa, en mano de obra


def test_el_excel_de_la_obra_trae_el_cuadre_la_bolsa_los_contratistas_y_la_nomina(client, armada):
    client.force_login(armada.direccion)

    filas = _filas(_libro(client.get(_url("reportes:obra_excel", armada.obra, al="2026-10-20"))))

    reporte = costo.de_la_obra(armada.obra, base.HOY, con_bolsa=True)  # el destajo se autorizó hoy
    cuadre = reporte.cuadre
    del_cuadre = _bloque(filas, "Cuadre del almacén")
    assert [_leido(f[:2], [1]) for f in del_cuadre] == [
        ("Comprado, sin IVA", _a_centavos(cuadre.comprado)),
        ("Más compras previas", _a_centavos(cuadre.compras_previas)),
        ("Más traspasos netos (recibidos menos enviados)", _a_centavos(cuadre.traspasos)),
        ("Más ajustes netos", _a_centavos(cuadre.ajustes)),
        ("Menos lo que queda en almacén", _a_centavos(cuadre.en_almacen)),
        ("Consumido", _a_centavos(cuadre.consumido)),
        ("Pagado de pedidos, con IVA", _a_centavos(cuadre.pagado)),
    ]
    assert del_cuadre[-1][2] == "Es información: no se resta del costo."  # como en la pantalla
    assert cuadre.compras_previas == D("2705")  # las dos, anteriores a esa fecha
    assert [_leido(f[:2], [1]) for f in _bloque(filas, "Bolsa de la obra", "Importe")] == [
        ("Total de la bolsa", _a_centavos(reporte.bolsa.presupuesto)),
        ("Recibido de ella, sin IVA", _a_centavos(reporte.bolsa.real)),
    ]
    (contrato,) = reporte.devengados
    assert [_leido(f[:6], [3, 4, 5]) for f in _bloque(filas, "Contrato")] == [
        (
            contrato.contrato.folio,
            "Block y Acabados del Norte",
            contrato.contrato.get_tipo_display(),
            _a_centavos(contrato.devengado),
            _a_centavos(contrato.estimado),
            _a_centavos(contrato.pagado),
        )
    ]
    nomina = _bloque(filas, "Nómina")
    assert [_leido(f[:2], [1]) for f in nomina[:4]] == [
        ("Nómina previa", D("3000")),
        ("Semanales", D("7000")),  # la del 12/10 y la del 19/10
        ("Cuotas de mano de obra", 0),
        ("Total", D("10000")),
    ]
    assert nomina[4][:2] == ("Hasta la semana del", datetime.datetime(2026, 10, 19))


def test_al_pie_van_la_obra_la_fecha_del_acumulado_como_fecha_y_las_notas(client, g):
    client.force_login(g.direccion)

    filas = _filas(_libro(client.get(_url("reportes:obra_excel", g.obra, al="2026-10-13"))))

    datos = {fila[0]: fila[1] for fila in _bloque(filas, "Reporte de costo")}
    assert datos["Obra"] == "Bosques Arboleda"
    assert datos["Vista"] == "Obra"
    assert datos["Acumulado al"] == datetime.datetime(2026, 10, 13)
    assert "Fecha de corte" not in datos  # es la de la obra en curso, no la de la consulta
    (mano_de_obra,) = (f for f in _bloque(filas, "Tipo de insumo") if f[0] == "Mano de obra")
    assert mano_de_obra[6] == (
        "El importe de Opus trae factor de salario real; el real es la nómina más las cuotas de "
        "mano de obra, sin las prestaciones."
    )
    (sin_contratos,) = _bloque(filas, "Contrato")
    assert sin_contratos[0] == (
        "La obra no tiene contratos autorizados con contratistas: su devengado aparece aquí al "
        "autorizarlos."
    )


def test_el_excel_por_partida_trae_las_filas_y_el_total_del_lote_filtrado(client, armada):
    edificio_2 = armada.muros(2).lote
    client.force_login(armada.direccion)

    respuesta = client.get(
        _url("reportes:partidas_excel", armada.obra, al="2026-10-20", lote=edificio_2.pk)
    )

    hoja = _libro(respuesta)
    assert hoja.title == "Por partida"
    assert (
        'filename="costo-bosques-arboleda-por-partida-2026-10-20.xlsx"'
        in respuesta["Content-Disposition"]
    )
    filas = _filas(hoja)
    assert filas[0] == (
        "Partida de control",
        "Del presupuesto",
        "Presupuesto",
        "Avance %",
        "Ganado",
        "Real",
        "Real menos ganado",
        "Desviación %",
        "Mano de obra ganada",
        "Nota",
        "Lote",
        "Etiqueta de ubicación",
        "Manzana",
        "Etapa",
    )
    reporte = costo.por_partida(
        armada.obra, base.HOY, lote=edificio_2, presupuesto=armada.presupuesto, con_bolsa=True
    )
    total = reporte.total
    esperado = [
        (
            f.nombre,
            armada.presupuesto.nombre,
            *_renglon(f)[1:2],
            D(f.paso),
            *_renglon(f)[2:],
            _a_centavos(f.mano_de_obra),
            None,
            edificio_2.nombre,
            "Todo el edificio",
            None,
            None,
        )
        for f in reporte.partidas
    ] + [
        (
            "Total",
            None,
            *_renglon(total)[1:2],
            None,
            *_renglon(total)[2:],
            _a_centavos(reporte.mano_de_obra),
            None,
            None,
            None,
            None,
            None,
        )
    ]
    leidas = [_leido(f, range(2, 9)) for f in _bloque(filas, "Partida de control")]
    assert leidas == esperado
    assert [f[0] for f in leidas] == [
        "Cimentación · Entrega de Edificio 2",  # en el orden del árbol
        "Muros · Entrega de Edificio 2",
        "Total",
    ]
    assert leidas[1][8] is None  # Muros 2 es del destajo: sin memo de mano de obra
    datos = {fila[0]: fila[1] for fila in _bloque(filas, "Reporte de costo")}
    assert datos["Vista"] == "Por partida"
    assert datos["Presupuesto"] == armada.presupuesto.nombre
    assert datos["Lote"] == edificio_2.nombre


def test_por_partida_la_retirada_lleva_su_nota(client, g, almacenista, cemex, robledo, foto, cabo):
    base._recibir_cemento(g, almacenista, cemex, robledo, foto)
    salidas.registrar(almacenista, g.insumo("MAT-CEM"), g.muros(3), D("2"), recibe=cabo)
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»
    client.force_login(g.direccion)

    filas = _filas(_libro(client.get(_url("reportes:partidas_excel", g.obra))))

    (retirada,) = (f for f in _bloque(filas, "Partida de control") if f[9])
    assert retirada[9] == "Retirada: ya no está en la versión vigente"
    assert (_numero(retirada[5]), retirada[3], retirada[8]) == (D("400"), None, None)


def test_por_partida_lo_cargado_al_lote_anterior_lleva_la_suya(
    client, g, almacenista, cemex, robledo, foto, cabo
):
    base._recibir_cemento(g, almacenista, cemex, robledo, foto)
    salidas.registrar(almacenista, g.insumo("MAT-CEM"), g.muros(1), D("2"), recibe=cabo)
    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())  # «Muros» del 1 pasa al Edificio 2
    client.force_login(g.direccion)

    filas = _filas(_libro(client.get(_url("reportes:partidas_excel", g.obra))))

    (anterior,) = (f for f in _bloque(filas, "Partida de control") if f[9])
    assert anterior[0] == "Muros · Entrega de Edificio 1"
    assert anterior[9] == (
        "Lote anterior: en la versión vigente la partida va en Entrega de Edificio 2"
    )
    assert (_numero(anterior[5]), anterior[3]) == (D("400"), None)


def test_el_excel_por_partida_no_consulta_por_cada_partida(client, g):
    """Arboleda real tiene 1,504 partidas: el libro no puede pedir a cada una su presupuesto."""
    con_una = arboleda(obra="Alameda", sufijo="-alameda", con_partidas=False)
    elegida = renglon_de_opus(con_una.presupuesto, 21)  # Muros del Edificio 1
    partidas.elegir(base._control(con_una), con_una.presupuesto, [elegida])

    def consultas(de) -> int:
        client.force_login(de.direccion)
        with CaptureQueriesContext(connection) as hechas:
            _libro(client.get(_url("reportes:partidas_excel", de.obra)))
        return len(hechas)

    assert consultas(g) == consultas(con_una)  # seis partidas y una


def test_por_partida_los_renglones_pendientes_van_en_una_nota(client):
    g = arboleda(con_partidas=False)
    partidas.elegir(base._control(g), g.presupuesto, [renglon_de_opus(g.presupuesto, 21)])
    client.force_login(g.direccion)

    filas = _filas(_libro(client.get(_url("reportes:partidas_excel", g.obra))))

    notas = [fila[1] for fila in _bloque(filas, "Reporte de costo") if fila[0] == "Nota"]
    assert notas[0] == (
        "3 renglones del presupuesto vigente sin partida de control: su importe no está en esta "
        "vista. Control de obra los asigna en las partidas de control."
    )


def _fecha(dia):
    return datetime.datetime.combine(dia, datetime.time())


def test_el_excel_por_semana_trae_antes_de_la_app_y_cada_semana_con_sus_acumulados(client, armada):
    client.force_login(armada.direccion)

    respuesta = client.get(_url("reportes:semanas_excel", armada.obra, al="2026-10-13"))

    hoja = _libro(respuesta)
    assert hoja.title == "Por semana"
    assert (
        'filename="costo-bosques-arboleda-por-semana-2026-10-13.xlsx"'
        in respuesta["Content-Disposition"]
    )
    filas = _filas(hoja)
    assert filas[0] == (
        "Semana del",
        "Al",
        "Ganado",
        "Real",
        "Real menos ganado",
        "Ganado acumulado",
        "Real acumulado",
        "% físico de la obra",
        "% de costo",
    )
    reporte = costo.por_semana(armada.obra, AL, con_bolsa=True)
    esperadas = [
        (
            _fecha(f.semana.inicio) if f.semana else "Antes de la app",
            _fecha(f.semana.fin) if f.semana else None,
            _a_centavos(f.ganado),
            _a_centavos(f.real),
            _a_centavos(f.diferencia),
            _a_centavos(f.ganado_acumulado),
            _a_centavos(f.real_acumulado),
            _al_decimo(f.fisico),
            _al_decimo(f.de_costo),
        )
        for f in reporte.filas
    ]
    leidas = [_leido(f, range(2, 9)) for f in _bloque(filas, "Semana del")]
    assert leidas == esperadas
    # Antes: compras previas 2,705 y nómina previa 3,000; el destajo, autorizado el 20, aún no
    # cuenta ni lo que ya traía estimado.
    assert leidas[0][3] == D("5705")
    assert leidas[-1][:2] == (_fecha(datetime.date(2026, 10, 12)), _fecha(AL.replace(day=18)))
    antes = reporte.antes_de_la_app
    assert [_leido(f[:2], [1]) for f in _bloque(filas, "Antes de la app", "Importe")] == [
        ("Ganado del saldo inicial de avance", _a_centavos(antes.ganado)),
        ("Compras previas", _a_centavos(antes.compras_previas)),
        (
            "Menos lo que seguía en el almacén al hacer el inventario inicial",
            _a_centavos(antes.descontado),
        ),
        ("Nómina previa", _a_centavos(antes.nomina_previa)),
        ("Cuotas de mano de obra", _a_centavos(antes.cuotas)),
        ("Consumo previo del inventario inicial", _a_centavos(antes.inventario_inicial)),
        ("Lo que los contratos ya traían estimado", _a_centavos(antes.ya_estimado)),
        ("Gastos indirectos", _a_centavos(antes.gastos_indirectos)),
    ]
    datos = {fila[0]: fila[1] for fila in _bloque(filas, "Reporte de costo")}
    assert datos["Vista"] == "Por semana"
    assert _numero(datos["Presupuesto total"]) == _a_centavos(reporte.presupuesto)


@pytest.mark.parametrize(
    ("vista", "excel"),
    [
        ("reportes:obra", "reportes:obra_excel"),
        ("reportes:partidas", "reportes:partidas_excel"),
        ("reportes:semanas", "reportes:semanas_excel"),
    ],
)
def test_las_notas_del_excel_son_las_de_la_pantalla(client, armada, vista, excel):
    client.force_login(armada.direccion)

    pantalla = html.unescape(client.get(_url(vista, armada.obra)).text)
    filas = _filas(_libro(client.get(_url(excel, armada.obra))))

    del_pie = [fila[1] for fila in _bloque(filas, "Reporte de costo") if fila[0] == "Nota"]
    de_las_filas = [f[-1] for f in _bloque(filas, filas[0][0]) if isinstance(f[-1], str)]
    assert del_pie
    assert [nota for nota in del_pie + de_las_filas if nota not in pantalla] == []


@pytest.mark.parametrize(
    ("vista", "excel"),
    [
        ("reportes:obra", "reportes:obra_excel"),
        ("reportes:semanas", "reportes:semanas_excel"),
    ],
)
def test_cada_vista_liga_su_excel_con_su_fecha(client, g, vista, excel):
    client.force_login(g.direccion)

    html = client.get(_url(vista, g.obra, al="2026-10-13")).text

    assert _liga_al_excel(html, _url(excel, g.obra, al="2026-10-13"))


def test_por_partida_liga_su_excel_con_su_fecha_y_el_filtro(client, g):
    lote = g.muros(2).lote
    client.force_login(g.direccion)

    html = client.get(_url("reportes:partidas", g.obra, al="2026-10-13", lote=lote.pk)).text

    liga = _url(
        "reportes:partidas_excel",
        g.obra,
        al="2026-10-13",
        presupuesto=g.presupuesto.pk,
        lote=lote.pk,
    )
    assert _liga_al_excel(html, liga)


def _liga_al_excel(pagina: str, url: str) -> bool:
    """La pantalla liga `url` con el rótulo «Descargar Excel» (el ícono puede ir antes)."""
    href = re.escape(url.replace("&", "&amp;"))
    return (
        re.search(rf'href="{href}">\s*(?:<svg[^>]*>.*?</svg>\s*)?Descargar Excel</a>', pagina)
        is not None
    )


# ADR 0004: las tres descargas exigen «ver reportes» y «ver costos».

DESCARGAS = ["reportes:obra_excel", "reportes:partidas_excel", "reportes:semanas_excel"]
CON_REPORTES = ["direccion", "control-de-obra", "contabilidad"]
SIN_REPORTES = ["residente", "compras", "almacenista", "recursos-humanos", None]


def test_descarga_quien_ve_los_reportes_y_los_costos(client, g):
    """Una sola obra para toda la matriz rol × descarga: los 200 y los 403 son control uno del
    otro."""
    quienes = {
        **{c: (accesos.con_el_rol(c, g.obra), 200) for c in CON_REPORTES},
        **{c or "sin rol": (accesos.con_el_rol(c, g.obra), 403) for c in SIN_REPORTES},
        "solo-reportes": (accesos.con_ver_reportes_y_sin_ver_costos(g.obra), 403),
    }

    pantallas = {vista: _url(vista, g.obra) for vista in DESCARGAS}
    fallas = accesos.fallas(client, quienes, pantallas)
    assert not fallas, "\n".join(fallas)


def test_un_lote_de_otra_obra_no_se_descarga(client, g):
    otra = arboleda(obra="Alameda", sufijo="-alameda")
    client.force_login(g.direccion)

    url = _url("reportes:partidas_excel", g.obra, lote=otra.muros(1).lote.pk)
    assert client.get(url).status_code == 404


def _muros_del_edificio_1_de_2345_60() -> bytes:
    """El sintético con «Muros» del Edificio 1 (renglón 21, con su concepto 22, 40 m2) de $2,345.60
    de presupuesto en el reporte, el del #22 de la spec #20: su muro (703) lleva por m2 26 de
    mortero, 0.0375 jornada de la cuadrilla (30), 2.64 de revolvedora y 0.90 de herramienta en
    `(%)mo`, que el reporte no cuenta: 58.64 × 40. Su precio unitario, 59.54, baja el total de
    Opus en 40 × (113.40 - 59.54)."""
    menos = D("40") * (D("113.40") - D("59.54"))
    renglones = []
    for renglon in opus_sintetico.renglones():
        rid = renglon["RenglonDePresupuestoId"]
        if rid == 22:
            renglon.update(RecursoConceptoId=703, PrecioUnitario=D("59.54"), Total=D("2381.60"))
        elif rid == 21:
            renglon["Total"] = D("2381.60")
        elif rid in (1, 2, 3, 20):
            renglon["Total"] -= menos
        renglones.append(renglon)
    proyecto = opus_sintetico.tablas().proyecto
    return archivo_sintetico(
        recursos=[
            *opus_sintetico.recursos(),
            opus_sintetico.recurso(703, "C-MURO-B", "Muro de block", "m2", 7, "59.54", 2),
        ],
        componentes=[
            *opus_sintetico.componentes(),
            opus_sintetico.linea(703, 601, "0.02", "26"),
            opus_sintetico.linea(703, 210, "0.0375", "30"),
            opus_sintetico.linea(703, 301, "0.03", "0.90"),
            opus_sintetico.linea(703, 501, "0.0264", "2.64"),
        ],
        renglones=renglones,
        proyecto={**proyecto, "ImporteTotal": proyecto["ImporteTotal"] - menos},
    )


def test_el_excel_por_partida_lleva_el_avance_libre_en_su_columna_avance(
    client, archivos_en_memoria
):
    """Muros del Edificio 1, de $2,345.60, capturada al 40 % (#22): su «Avance %» dice 40 y su
    ganado es $938.24, el 40 % de su presupuesto, no el 25 ni el 50. La columna ya no se llama
    «Paso %»."""
    g = arboleda(contenido=_muros_del_edificio_1_de_2345_60())
    capturar_con_foto(
        archivos_en_memoria,
        g.residente,
        g.obra,
        [g.muros(1)],
        40,
        maistro=crear_maistro(g.obra, nombre="Chuy Ibarra"),
    )
    client.force_login(g.direccion)

    filas = _filas(_libro(client.get(_url("reportes:partidas_excel", g.obra))))

    encabezado = filas[0]
    assert encabezado[3:5] == ("Avance %", "Ganado")
    assert "Paso %" not in encabezado
    (fila,) = [f for f in filas if f[0] == "Muros · Entrega de Edificio 1"]
    presupuesto, avance, ganado = (_numero(c) for c in fila[2:5])
    assert avance == 40
    assert presupuesto == D("2345.60")
    assert ganado == D("938.24")  # el 25 % daría 586.40 y el 50, 1,172.80

"""El reporte de costo por partida agrupado por presupuesto › lote (#349, spec #329): en la
pantalla, un bloque por lote bajo la banda de su presupuesto, con el subtotal de cada lote y de
cada presupuesto; un presupuesto sin lotes es un grupo propio, sin bandas de lote. En el Excel,
lote, etiqueta de ubicación, manzana y etapa en columnas propias, después de las que ya tenía."""

import io
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import load_workbook

from almacen import salidas
from avance.tests.utiles import el_maistro
from compras.tests.utiles import arboleda
from cuentas.tests.montos import muestra_monto
from presupuesto import partidas, vigente
from presupuesto.models import Etapa, Manzana, PartidaDeControl
from presupuesto.tests.utiles import (
    FUERA_DE_LOS_LOTES,
    de_otro_archivo,
    muros_del_3_en_el_edificio_4,
    muros_del_edificio_1_al_2,
    publicar_sintetico,
    renglon_de_opus,
)
from reportes.tests import test_costo as base
from tests.elementos import elemento, elementos
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

_hoy = base._hoy
almacenista, cemex, robledo, foto, cabo = (
    base.almacenista,
    base.cemex,
    base.robledo,
    base.foto,
    base.cabo,
)
URBANIZACION = "Urbanización sintética"
COLUMNAS_NUEVAS = ("Lote", "Etiqueta de ubicación", "Manzana", "Etapa")


def _url(vista, obra, **parametros):
    url = reverse(vista, args=[obra.pk])
    if parametros:
        url += "?" + "&".join(f"{k}={v}" for k, v in parametros.items())
    return url


def _con_urbanizacion(g):
    """Un segundo presupuesto en la obra, sin lotes, con los Edificios 1 y 2 como partidas."""
    urbanizacion = publicar_sintetico(
        g.obra, de_otro_archivo(URBANIZACION), nivel_de_lotificacion=None
    ).presupuesto
    control = get_user_model().objects.get(username="control")
    partidas.elegir(
        control, urbanizacion, [renglon_de_opus(urbanizacion, opus) for opus in (20, 10)]
    )
    return urbanizacion


@pytest.fixture
def g(archivos_en_memoria):
    """Arboleda con Muros 1 al 50 % (2,220 ganados) y un presupuesto de urbanización."""
    g = arboleda()
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=el_maistro(g.obra)
    )
    g.urbanizacion = _con_urbanizacion(g)
    return g


def _nombres(bloque) -> list[str]:
    return [
        elemento(fila, "[data-nombre-de-la-partida]").split(">", 1)[1].split("<")[0]
        for fila in elementos(bloque, "[data-fila-de-partida]")
    ]


def test_cada_lote_es_un_bloque_bajo_su_presupuesto_con_su_subtotal(client, g):
    client.force_login(g.direccion)

    html = client.get(_url("reportes:partidas", g.obra)).text

    del_presupuesto = elementos(html, f'[data-presupuesto="{g.presupuesto.nombre}"]')
    lotes = [b.split('data-grupo="')[1].split('"')[0] for b in del_presupuesto]
    assert lotes == [
        "Entrega de Edificio 1",
        "Entrega de Edificio 2",
        "Entrega de Edificio 3",
    ]
    assert "data-banda" in del_presupuesto[0]  # la banda del presupuesto, en su primer bloque
    assert "data-banda" not in del_presupuesto[1]
    assert g.presupuesto.nombre in elemento(del_presupuesto[0], "[data-banda]")
    edificio_1 = del_presupuesto[0]
    assert sorted(_nombres(edificio_1)) == [
        "Cimentación · Entrega de Edificio 1",
        "Muros · Entrega de Edificio 1",
    ]
    subtotal = elemento(edificio_1, "[data-subtotal-de-grupo]")
    assert "Subtotal de Entrega de Edificio 1" in subtotal
    assert muestra_monto(subtotal, D("17772.44"))  # Cimentación y Muros, sin la bolsa
    assert muestra_monto(subtotal, D("2220"))  # lo ganado de Muros 1
    edificio_2 = elemento(del_presupuesto[1], "[data-subtotal-de-grupo]")
    assert muestra_monto(edificio_2, D("17772.44"))
    assert not muestra_monto(edificio_2, D("2220"))  # nada ganado en el Edificio 2
    # El del presupuesto, en su último bloque: las seis partidas y lo ganado del Edificio 1.
    del_todo = elemento(del_presupuesto[2], "[data-subtotal-del-presupuesto]")
    assert muestra_monto(del_todo, D("53317.33"))
    assert muestra_monto(del_todo, D("2220"))
    assert "data-subtotal-del-presupuesto" not in del_presupuesto[0]


def test_un_presupuesto_sin_lotes_es_un_grupo_propio_sin_bandas_de_lote(client, g):
    client.force_login(g.direccion)

    html = client.get(_url("reportes:partidas", g.obra)).text

    (urbanizacion,) = elementos(html, f'[data-presupuesto="{URBANIZACION}"]')
    assert URBANIZACION in elemento(urbanizacion, "[data-banda]")
    assert "data-sub-banda" not in urbanizacion
    assert sorted(_nombres(urbanizacion)) == ["Entrega de Edificio 1", "Entrega de Edificio 2"]
    assert muestra_monto(
        elemento(urbanizacion, "[data-subtotal-del-presupuesto]"), D("35544.89")
    )  # dos edificios de 17,772.44
    # Las partidas de Arboleda no están en el grupo de urbanización.
    assert "Muros · Entrega de Edificio 1" not in urbanizacion
    assert "Muros · Entrega de Edificio 1" in html


def test_lo_cargado_al_lote_anterior_va_en_el_bloque_de_ese_lote(
    client, g, almacenista, cemex, robledo, foto, cabo
):
    base._recibir_cemento(g, almacenista, cemex, robledo, foto)
    salidas.registrar(almacenista, g.insumo("MAT-CEM"), g.muros(1), D("2"), recibe=cabo)
    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())  # «Muros» del 1 pasa al Edificio 2
    client.force_login(g.direccion)

    html = client.get(_url("reportes:partidas", g.obra)).text

    (edificio_1,) = elementos(html, '[data-grupo="Entrega de Edificio 1"]')
    assert sorted(_nombres(edificio_1)) == [
        "Cimentación · Entrega de Edificio 1",
        "Muros · Entrega de Edificio 1",  # la de antes, con lo que ya se le cargó
    ]
    assert muestra_monto(elemento(edificio_1, "[data-subtotal-de-grupo]"), D("400"))
    (edificio_2,) = elementos(html, '[data-grupo="Entrega de Edificio 2"]')
    assert "Muros · Entrega de Edificio 2" in edificio_2
    assert not muestra_monto(elemento(edificio_2, "[data-subtotal-de-grupo]"), D("400"))


def test_el_lote_retirado_y_lo_fuera_de_los_lotes_van_al_final_y_rotulados(
    client, g, almacenista, cemex, robledo, foto, cabo
):
    """Lo cargado al Edificio 3 antes de que su lote se retirara sale en «Entrega de Edificio 3
    · retirado», después de los vigentes; una partida fuera de los lotes (un concepto arriba del
    nivel de lotificación), en «Fuera de los lotes», después de todo."""
    base._recibir_cemento(g, almacenista, cemex, robledo, foto)
    salidas.registrar(almacenista, g.insumo("MAT-CEM"), g.muros(3), D("2"), recibe=cabo)
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4(fuera_de_los_lotes=True))
    control = get_user_model().objects.get(username="control")
    partidas.elegir(control, g.presupuesto, [renglon_de_opus(g.presupuesto, FUERA_DE_LOS_LOTES)])
    client.force_login(g.direccion)

    html = client.get(_url("reportes:partidas", g.obra)).text

    bloques = elementos(html, f'[data-presupuesto="{g.presupuesto.nombre}"]')
    assert [b.split('data-grupo="')[1].split('"')[0] for b in bloques] == [
        "Entrega de Edificio 1",
        "Entrega de Edificio 2",
        "Entrega de Edificio 4",
        "Entrega de Edificio 3 · retirado",
        "Fuera de los lotes",
    ]
    retirado = bloques[3]
    assert muestra_monto(elemento(retirado, "[data-subtotal-de-grupo]"), D("400"))
    assert _nombres(bloques[4]) == ["Presupuesto › Firme de concreto"]


def test_los_filtros_dejan_solo_su_grupo(client, g):
    client.force_login(g.direccion)
    edificio_2 = g.muros(2).lote

    por_lote = client.get(_url("reportes:partidas", g.obra, lote=edificio_2.pk)).text
    por_presupuesto = client.get(
        _url("reportes:partidas", g.obra, presupuesto=g.urbanizacion.pk)
    ).text

    (bloque,) = elementos(por_lote, "[data-presupuesto]")
    assert 'data-grupo="Entrega de Edificio 2"' in bloque
    assert sorted(_nombres(bloque)) == [
        "Cimentación · Entrega de Edificio 2",
        "Muros · Entrega de Edificio 2",
    ]
    (bloque,) = elementos(por_presupuesto, "[data-presupuesto]")
    assert f'data-presupuesto="{URBANIZACION}"' in bloque
    assert sorted(_nombres(bloque)) == ["Entrega de Edificio 1", "Entrega de Edificio 2"]


def _filas_del_excel(client, g, **filtros):
    client.force_login(g.direccion)
    respuesta = client.get(_url("reportes:partidas_excel", g.obra, **filtros))
    assert respuesta.status_code == 200
    (hoja,) = load_workbook(io.BytesIO(respuesta.content)).worksheets
    return [tuple(fila) for fila in hoja.iter_rows(values_only=True)]


def _ficha(g):
    """Manzanas «2» y «10» y etapas distintas en los lotes; Muros 2 en N1 y la urbanización del
    Edificio 1 en el área «Vialidad»."""
    manzana_2 = Manzana.objects.create(obra=g.obra, nombre="2")
    manzana_10 = Manzana.objects.create(obra=g.obra, nombre="10")
    primera = Etapa.objects.create(obra=g.obra, nombre="Primera")
    segunda = Etapa.objects.create(obra=g.obra, nombre="Segunda")
    for edificio, manzana, etapa in ((1, manzana_10, primera), (2, manzana_2, segunda)):
        lote = g.muros(edificio).lote
        lote.manzana, lote.etapa = manzana, etapa
        lote.save()
    PartidaDeControl.objects.filter(pk=g.muros(2).pk).update(etiqueta="N1")
    if hasattr(g, "urbanizacion"):
        edificio_1 = vigente.partidas(g.urbanizacion)[0]
        PartidaDeControl.objects.filter(pk=edificio_1.pk).update(etiqueta="Vialidad")


def test_el_excel_trae_lote_etiqueta_manzana_y_etapa_tras_sus_columnas(client, g):
    _ficha(g)

    filas = _filas_del_excel(client, g)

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
        *COLUMNAS_NUEVAS,
    )
    por_nombre = {(f[0], f[1]): f[10:] for f in filas[1:] if f[0] and f[1]}
    arboleda_ = g.presupuesto.nombre
    assert por_nombre[("Muros · Entrega de Edificio 1", arboleda_)] == (
        "Entrega de Edificio 1",
        "Todo el edificio",
        "10",
        "Primera",
    )
    assert por_nombre[("Muros · Entrega de Edificio 2", arboleda_)] == (
        "Entrega de Edificio 2",
        "N1",
        "2",
        "Segunda",
    )
    assert por_nombre[("Cimentación · Entrega de Edificio 3", arboleda_)] == (
        "Entrega de Edificio 3",
        "Todo el edificio",
        None,
        None,
    )
    # Sin lotes: su área, sin lote, ni manzana, ni etapa, aunque la obra tenga etapas (ADR 0024).
    assert por_nombre[("Entrega de Edificio 1", URBANIZACION)] == (
        None,
        "Vialidad",
        None,
        None,
    )
    assert por_nombre[("Entrega de Edificio 2", URBANIZACION)] == (
        None,
        "Vivienda vertical",
        None,
        None,
    )
    # Las columnas de antes siguen en su lugar: la de Muros 1 conserva su ganado y su real.
    muros_1 = next(f for f in filas if f[0] == "Muros · Entrega de Edificio 1")
    assert (muros_1[4], muros_1[5]) == (2220, 0)


def test_el_excel_con_manzanas_y_etapas_no_consulta_por_cada_partida(client):
    """Con la ficha de cada lote: las columnas nuevas no piden a cada partida su manzana."""
    g = arboleda()
    con_una = arboleda(obra="Alameda", sufijo="-alameda", con_partidas=False)
    partidas.elegir(
        base._control(con_una), con_una.presupuesto, [renglon_de_opus(con_una.presupuesto, 21)]
    )
    _ficha(g)
    lote = con_una.muros(1).lote
    lote.manzana = Manzana.objects.create(obra=con_una.obra, nombre="2")
    lote.etapa = Etapa.objects.create(obra=con_una.obra, nombre="Primera")
    lote.save()

    def consultas(de) -> int:
        client.force_login(de.direccion)
        with CaptureQueriesContext(connection) as hechas:
            client.get(_url("reportes:partidas_excel", de.obra))
        return len(hechas)

    assert consultas(g) == consultas(con_una)  # seis partidas en tres lotes y una

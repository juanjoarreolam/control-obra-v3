"""El costo por partida de una partida que una versión de Opus dejó vigente y sin lote, con
consumo en su lote de antes: la pantalla y el Excel abren sin filtro, filtrados por ese presupuesto
y filtrados por ese lote, con la fila del consumo rotulada «Fuera de los lotes» y en los totales."""

import io
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from openpyxl import load_workbook

from almacen import salidas
from compras.tests.utiles import arboleda
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    arriba_de_los_lotes,
    con_el_firme_en_su_edificio,
    partida_de_opus,
    publicar_sintetico,
    renglon_de_opus,
)
from reportes.tests import test_costo as base
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

_hoy = base._hoy
almacenista, cemex, robledo, foto, cabo = (
    base.almacenista,
    base.cemex,
    base.robledo,
    base.foto,
    base.cabo,
)
CONSUMO = "Muros · Entrega de Edificio 1"


@pytest.fixture
def g(request):
    """Arboleda; con `indirect`, con esas opciones de `arboleda`."""
    return arboleda(**getattr(request, "param", {}))


@pytest.fixture
def muros_fuera(g, almacenista, cemex, robledo, foto, cabo):
    """Dos bultos de cemento (400) a Muros del Edificio 1 y uno (200) a Muros del 2; una versión
    sube Muros del 1 arriba del nivel de lotificación. `g.de_antes`, su lote de antes; `g.otro`,
    el Edificio 2."""
    base._recibir_cemento(g, almacenista, cemex, robledo, foto)
    cemento = g.insumo("MAT-CEM")
    muros, replica = g.muros(1), g.muros(2)
    salidas.registrar(almacenista, cemento, muros, D("2"), recibe=cabo)
    salidas.registrar(almacenista, cemento, replica, D("1"), recibe=cabo)
    g.de_antes, g.otro = muros.lote, replica.lote
    publicar_sintetico(g.obra, arriba_de_los_lotes(21))
    assert PartidaDeControl.objects.get(pk=muros.pk).lote is None
    return g


def _filtros(g, cual: str) -> dict:
    return {
        "sin filtro": {},
        "por presupuesto": {"presupuesto": g.presupuesto.pk},
        "por el lote de antes": {"lote": g.de_antes.pk},
    }[cual]


# Lo que suma cada filtro: el del lote de antes deja fuera los 200 del Edificio 2.
FILTROS = [
    ("sin filtro", D("600")),
    ("por presupuesto", D("600")),
    ("por el lote de antes", D("400")),
]


def _pantalla(client, g, **filtros) -> str:
    client.force_login(g.direccion)
    respuesta = client.get(reverse("reportes:partidas", args=[g.obra.pk]), filtros)
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _excel(client, g, **filtros) -> list[tuple]:
    client.force_login(g.direccion)
    respuesta = client.get(reverse("reportes:partidas_excel", args=[g.obra.pk]), filtros)
    assert respuesta.status_code == 200
    (hoja,) = load_workbook(io.BytesIO(respuesta.content)).worksheets
    return [tuple(fila) for fila in hoja.iter_rows(values_only=True)]


def _fila(html: str, nombre: str) -> str:
    (fila,) = [
        f
        for f in elementos(html, "[data-fila-de-partida]")
        if nombre in elemento(f, "[data-nombre-de-la-partida]")
    ]
    return fila


@pytest.mark.parametrize(("filtro", "total"), FILTROS, ids=[f for f, _ in FILTROS])
def test_la_pantalla_rotula_la_fila_del_consumo_y_el_total_la_incluye(
    client, muros_fuera, filtro, total
):
    g = muros_fuera

    html = _pantalla(client, g, **_filtros(g, filtro))

    fila = _fila(html, CONSUMO)
    assert "Fuera de los lotes" in elemento(fila, "[data-nombre-de-la-partida]")
    assert muestra_monto(elemento(fila, "[data-etiqueta=Real]"), D("400"))
    assert muestra_monto(elemento(elemento(html, "[data-total]"), "[data-etiqueta=Real]"), total)


def test_la_fila_del_consumo_va_en_el_bloque_de_su_lote_de_antes(client, muros_fuera):
    html = _pantalla(client, muros_fuera)

    edificio_1 = elemento(html, '[data-grupo="Entrega de Edificio 1"]')
    assert CONSUMO in edificio_1
    assert muestra_monto(elemento(edificio_1, "[data-subtotal-de-grupo]"), D("400"))
    # Control: la réplica del Edificio 2, con lote, no lleva el rótulo y conserva sus 200.
    fila = _fila(html, "Muros · Entrega de Edificio 2")
    assert "Fuera de los lotes" not in fila
    assert muestra_monto(elemento(fila, "[data-etiqueta=Real]"), D("200"))


@pytest.mark.parametrize(("filtro", "total"), FILTROS, ids=[f for f, _ in FILTROS])
def test_el_excel_rotula_la_fila_del_consumo_y_el_total_la_incluye(
    client, muros_fuera, filtro, total
):
    g = muros_fuera

    filas = _excel(client, g, **_filtros(g, filtro))

    (consumo,) = [f for f in filas if f[0] == CONSUMO]
    assert consumo[9].startswith("Fuera de los lotes")
    assert D(str(consumo[5])) == D("400")
    assert consumo[10] == "Entrega de Edificio 1"  # el lote en que se consumió
    (del_total,) = [f for f in filas if f[0] == "Total"]
    assert D(str(del_total[5])) == total


def test_el_excel_rotula_la_vigente_fuera_de_los_lotes_como_su_banda_en_la_pantalla(
    client, muros_fuera
):
    g = muros_fuera

    html = _pantalla(client, g)
    filas = _excel(client, g)

    # En la pantalla, la vigente (sin lote, «Muros» a secas) va bajo la banda «Fuera de los lotes».
    assert _fila(elemento(html, '[data-grupo="Fuera de los lotes"]'), "Muros")
    (muros,) = [f for f in filas if f[0] == "Muros"]
    assert muros[10] == "Fuera de los lotes"
    # Control: su vecina con lote sigue con el nombre de su lote.
    (vecina,) = [f for f in filas if f[0] == "Muros · Entrega de Edificio 2"]
    assert vecina[10] == "Entrega de Edificio 2"


ETIQUETA = 11  # la columna «Etiqueta de ubicación»


def test_el_excel_deja_vacia_la_etiqueta_de_la_que_quedo_fuera_sin_etiqueta(client, muros_fuera):
    """La que quedó fuera de los lotes no es de urbanización: sin etiqueta no dice «Sin área» ni
    «Todo el edificio», ni en su fila vigente ni en la de su consumo en el lote de antes."""
    filas = _excel(client, muros_fuera)

    (muros,) = [f for f in filas if f[0] == "Muros"]
    (consumo,) = [f for f in filas if f[0] == CONSUMO]
    assert muros[ETIQUETA] is None
    assert consumo[ETIQUETA] is None
    # Control: su vecina con lote y sin etiqueta sigue con el rótulo de lo sin etiqueta.
    (vecina,) = [f for f in filas if f[0] == "Muros · Entrega de Edificio 2"]
    assert vecina[ETIQUETA] == "Todo el edificio"


def test_sin_etiqueta_la_de_urbanizacion_sigue_diciendo_sin_area(client):
    """Control de la anterior: en un presupuesto sin lotes la partida sin etiqueta dice «Sin
    área», y la que la tiene, la suya."""
    obra = crear_obra("Urbanización del Valle")
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=None).presupuesto
    control = crear_usuario(f"control-{obra.pk}")
    asignar(control, "control-de-obra", obra)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (10, 20)])
    norte, sin = (p.partidas[0] for p in vigente.posiciones(presupuesto))
    partidas.etiquetar(control, presupuesto, {norte: "Norte", sin: ""})
    direccion = crear_usuario(f"direccion-{obra.pk}")
    asignar(direccion, "direccion", obra)
    client.force_login(direccion)

    respuesta = client.get(reverse("reportes:partidas_excel", args=[obra.pk]))

    assert respuesta.status_code == 200
    (hoja,) = load_workbook(io.BytesIO(respuesta.content)).worksheets
    filas = {f[0]: f for f in hoja.iter_rows(values_only=True)}
    assert filas[sin.nombre][ETIQUETA] == "Sin área"
    assert filas[norte.nombre][ETIQUETA] == "Norte"
    assert filas[sin.nombre][10] is None  # sin lotes, la columna «Lote» va vacía


def test_filtrar_por_otro_lote_no_trae_la_fila_del_consumo(client, muros_fuera):
    html = _pantalla(client, muros_fuera, lote=muros_fuera.otro.pk)

    assert CONSUMO not in html
    # Control: la pantalla no salió vacía; trae lo de ese lote.
    assert muestra_monto(
        elemento(_fila(html, "Muros · Entrega de Edificio 2"), "[data-etiqueta=Real]"), D("200")
    )


@pytest.fixture
def edificio_arriba(g, almacenista, cemex, robledo, foto, cabo):
    """Dos bultos de cemento (400) al Firme del Edificio 3, que cuelga directo de él, y una versión
    que sube el edificio arriba del nivel de lotificación: su lote se retira (`g.de_antes`) y el
    Firme sigue vigente y sin lote."""
    control = get_user_model().objects.get(username="control")
    firme = renglon_de_opus(g.presupuesto, 34)
    partidas.elegir(
        control,
        g.presupuesto,
        [renglon_de_opus(g.presupuesto, 21), firme],
        etiquetas={firme: "PB"},
    )
    base._recibir_cemento(g, almacenista, cemex, robledo, foto)
    antes = partida_de_opus(34)
    salidas.registrar(almacenista, g.insumo("MAT-CEM"), antes, D("2"), recibe=cabo)
    g.de_antes = antes.lote
    publicar_sintetico(g.obra, con_el_firme_en_su_edificio(edificio_3_arriba=True))
    assert partida_de_opus(34).lote is None
    return g


@pytest.mark.parametrize(
    "g",
    [{"contenido": con_el_firme_en_su_edificio(), "con_partidas": False}],
    indirect=True,
    ids=["firme en su edificio"],
)
@pytest.mark.parametrize("filtro", ["sin filtro", "por el lote de antes"])
def test_con_el_lote_de_antes_retirado_tambien_abre_y_rotula_la_fila(
    client, edificio_arriba, filtro
):
    g = edificio_arriba

    html = _pantalla(client, g, **_filtros(g, filtro))
    filas = _excel(client, g, **_filtros(g, filtro))

    bloque = elemento(html, '[data-grupo="Entrega de Edificio 3 · retirado"]')
    fila = _fila(bloque, "Entrega de Edificio 3")
    assert "Fuera de los lotes" in elemento(fila, "[data-nombre-de-la-partida]")
    assert muestra_monto(elemento(fila, "[data-etiqueta=Real]"), D("400"))
    (consumo,) = [f for f in filas if f[9] and f[9].startswith("Fuera de los lotes")]
    assert D(str(consumo[5])) == D("400")


@pytest.mark.parametrize(
    "g",
    [{"contenido": con_el_firme_en_su_edificio(), "con_partidas": False}],
    indirect=True,
    ids=["firme en su edificio"],
)
def test_el_excel_trae_la_etiqueta_de_la_que_quedo_fuera(client, edificio_arriba):
    """El Firme, etiquetado «PB», quedó fuera de los lotes: su fila vigente y la de su consumo en
    el lote de antes llevan «PB», no un rótulo."""
    filas = _excel(client, edificio_arriba)

    (vigente_fuera,) = [f for f in filas if f[10] == "Fuera de los lotes"]
    (consumo,) = [f for f in filas if f[9] and f[9].startswith("Fuera de los lotes")]
    assert vigente_fuera[ETIQUETA] == "PB"
    assert consumo[ETIQUETA] == "PB"


# El caso base de la spec #808 (ticket #817): la «Cimentación» del Edificio 1, con consumo en él,
# sube arriba del nivel de lotificación. El Excel la ubica como hoy, con la regla única de la
# etiqueta o rótulo de la partida (`etiqueta_o_rotulo`).
LOTE = 10  # la columna «Lote»
CONSUMO_DE_LA_CIMENTACION = "Cimentación · Entrega de Edificio 1"


@pytest.mark.parametrize(("etiqueta", "celda"), [("", None), ("PB", "PB")])
def test_el_excel_ubica_la_cimentacion_que_quedo_fuera_con_su_etiqueta_o_sin_rotulo(
    client, g, almacenista, cemex, robledo, foto, cabo, etiqueta, celda
):
    cimentacion = g.cimentacion(1)
    if etiqueta:
        partidas.etiquetar(base._control(g), g.presupuesto, {cimentacion: etiqueta})
    base._recibir_cemento(g, almacenista, cemex, robledo, foto)
    salidas.registrar(almacenista, g.insumo("MAT-CEM"), cimentacion, D("2"), recibe=cabo)
    publicar_sintetico(g.obra, arriba_de_los_lotes(23))
    assert partida_de_opus(23).lote is None

    filas = _excel(client, g)

    (vigente_fuera,) = [f for f in filas if f[0] == "Cimentación"]
    (consumo,) = [f for f in filas if f[0] == CONSUMO_DE_LA_CIMENTACION]
    assert (vigente_fuera[ETIQUETA], consumo[ETIQUETA]) == (celda, celda)
    assert vigente_fuera[LOTE] == "Fuera de los lotes"
    assert consumo[LOTE] == "Entrega de Edificio 1"
    # Control: «Muros» del Edificio 1, en su lote y sin etiqueta.
    (muros,) = [f for f in filas if f[0] == "Muros · Entrega de Edificio 1"]
    assert muros[ETIQUETA] == "Todo el edificio"

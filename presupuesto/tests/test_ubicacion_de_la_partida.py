"""Una sola regla dice dónde está la partida de control (spec #808, ticket #816): su etiqueta o
rótulo (`PartidaDeControl.etiqueta_o_rotulo`) y su ubicación (`_ubicacion_de_la_partida.html`). La
de vivienda que una versión dejó fuera de los lotes se ubica «Fuera de los lotes», no «Sin área»,
que es el rótulo de lo sin etiqueta en urbanización.

El caso base: Arboleda sintético, con «Cimentación» y «Muros» elegidas en el Edificio 1 y
replicadas en el 2 y el 3, sin etiquetas; una versión sube la «Cimentación» del Edificio 1
(renglón 23) arriba del nivel de lotificación, y queda vigente y sin lote."""

from decimal import Decimal as D

import pytest
from django.db import connection
from django.template.loader import render_to_string
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    arboleda,
    archivo_sintetico,
    arriba_de_los_lotes,
    con_etiqueta,
    con_muros_de_conceptos,
    muro_en_la_cimentacion_que_sube,
    muros_dentro_de_la_cimentacion,
    pantalla_de_partidas,
    partida_de_opus,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

CIMENTACION_DEL_1, CIMENTACION_DEL_2, MUROS_DEL_1, MUROS_DEL_2 = 23, 13, 21, 11
MURO_DEL_1 = 22  # el concepto de «Muros» del Edificio 1
PRESUPUESTO, RAIZ = 2, 1  # «Presupuesto», de donde cuelga la que subió, y la raíz


@pytest.fixture
def g():
    """Arboleda con la «Cimentación» del Edificio 1 fuera de los lotes."""
    g = arboleda()
    publicar_sintetico(g.obra, arriba_de_los_lotes(CIMENTACION_DEL_1))
    assert partida_de_opus(CIMENTACION_DEL_1).lote is None
    return g


def _leida(partida: PartidaDeControl) -> PartidaDeControl:
    """La partida como la leen las pantallas: con lo de nombrarla (`vigente.partidas`)."""
    (leida,) = vigente.partidas(partida.presupuesto, solo=[partida.pk])
    return leida


def _ubicacion(partida: PartidaDeControl) -> str:
    return render_to_string(
        "presupuesto/_ubicacion_de_la_partida.html", {"partida": partida}
    ).strip()


def test_con_lote_la_ubicacion_es_el_lote_y_su_etiqueta_o_el_rotulo(g):
    muros = _leida(partida_de_opus(MUROS_DEL_2))

    sin_etiqueta = _ubicacion(muros)
    con_pb = _ubicacion(con_etiqueta(muros, "PB"))

    assert sin_etiqueta == "Entrega de Edificio 2 · Todo el edificio"
    assert con_pb == "Entrega de Edificio 2 · PB"


def test_fuera_de_los_lotes_la_ubicacion_es_el_rotulo_y_su_etiqueta_si_la_trae(g):
    fuera = _leida(partida_de_opus(CIMENTACION_DEL_1))
    con_pb = con_etiqueta(fuera, "PB")

    assert _ubicacion(fuera) == "Fuera de los lotes"
    assert _ubicacion(con_pb) == "Fuera de los lotes · PB"
    assert fuera.etiqueta_o_rotulo == ""
    assert con_pb.etiqueta_o_rotulo == "PB"


def test_en_un_presupuesto_sin_lotes_la_ubicacion_es_su_etiqueta_o_sin_area():
    g = arboleda(nivel_de_lotificacion=None)
    edificio_1 = next(p for p in vigente.partidas(g.presupuesto) if p.renglon.opus_id == 20)

    # Al elegirla, sin lotes, le propone de etiqueta su agrupador: se le borra.
    sin_etiqueta = _ubicacion(con_etiqueta(edificio_1, ""))
    con_area = _ubicacion(con_etiqueta(edificio_1, "Área 1"))

    assert sin_etiqueta == "Sin área"
    assert con_area == "Área 1"


def _pagina(client, g, ruta: str, opus_id: int, consulta: str = "") -> str:
    client.force_login(g.control)
    url = reverse(
        f"presupuesto:{ruta}", args=[g.presupuesto.pk, renglon_de_opus(g.presupuesto, opus_id).pk]
    )
    respuesta = client.get(url + consulta)
    assert respuesta.status_code == 200
    return respuesta.text


def _titulo_del_visor(client, g, opus_id: int) -> str:
    return texto(elemento(_pagina(client, g, "renglon", opus_id), "[data-partida-del-titulo]"))


def _titulo_de_la_explosion(client, g, opus_id: int) -> str:
    html = _pagina(client, g, "explosion", opus_id)
    return texto(elemento(html, "[data-partida-de-la-explosion]"))


def test_el_visor_ubica_fuera_de_los_lotes_la_partida_que_quedo_fuera(client, g):
    de_presupuesto = _pagina(client, g, "renglon", PRESUPUESTO)
    suya = _pagina(client, g, "renglon", CIMENTACION_DEL_1)

    fila = elemento(
        de_presupuesto, f"[data-fila={renglon_de_opus(g.presupuesto, CIMENTACION_DEL_1).pk}]"
    )
    assert texto(elemento(fila, "[data-es-partida]")) == "partida Fuera de los lotes"
    assert texto(elemento(suya, "[data-partida-del-titulo]")) == (
        "Es la partida de control Cimentación · Fuera de los lotes"
    )
    for pagina in (de_presupuesto, suya):
        assert "Sin área" not in pagina


def _fuera_en_la_division(html: str) -> str:
    """El grupo «Fuera de los lotes» de la explosión dividida por partida de control."""
    (fuera,) = [
        lote
        for lote in elementos(elemento(html, "[data-por-partida]"), "[data-lote]")
        if texto(lote).startswith("Fuera de los lotes ")
    ]
    return fuera


def test_la_explosion_ubica_fuera_de_los_lotes_la_partida_que_quedo_fuera(client, g):
    fuera = partida_de_opus(CIMENTACION_DEL_1)
    suya = _pagina(client, g, "explosion", CIMENTACION_DEL_1)
    dividida = _pagina(client, g, "explosion", RAIZ, "?division=partida-de-control")
    impresa = _pagina(client, g, "explosion_impresa", RAIZ, "?division=partida-de-control")

    assert texto(elemento(suya, "[data-partida-de-la-explosion]")) == (
        "Es la partida de control Cimentación · Fuera de los lotes"
    )
    for pagina in (dividida, impresa):
        banda = elemento(
            elemento(_fuera_en_la_division(pagina), f"[data-partida={fuera.pk}]"), "[data-banda]"
        )
        assert "Cimentación" in banda
        assert texto(elemento(banda, "[data-ubicacion-de-la-partida]")) == "Fuera de los lotes"
    for pagina in (suya, dividida, impresa):
        assert "Sin área" not in pagina


def test_con_etiqueta_el_titulo_la_lleva_tras_fuera_de_los_lotes(client, g):
    con_etiqueta(partida_de_opus(CIMENTACION_DEL_1), "PB")

    assert _titulo_del_visor(client, g, CIMENTACION_DEL_1) == (
        "Es la partida de control Cimentación · Fuera de los lotes · PB"
    )
    assert _titulo_de_la_explosion(client, g, CIMENTACION_DEL_1) == (
        "Es la partida de control Cimentación · Fuera de los lotes · PB"
    )


def test_la_que_sigue_en_su_lote_se_ubica_en_el_como_hoy(client, g):
    """Control: la «Cimentación» del Edificio 2, en su lote."""
    assert _titulo_del_visor(client, g, CIMENTACION_DEL_2) == (
        "Es la partida de control Cimentación · Entrega de Edificio 2 · Todo el edificio"
    )
    assert _titulo_de_la_explosion(client, g, CIMENTACION_DEL_2) == (
        "Es la partida de control Cimentación · Entrega de Edificio 2 · Todo el edificio"
    )


def _por_revisar(client, g) -> str:
    client.force_login(g.control)
    respuesta = client.get(pantalla_de_partidas(g.presupuesto))
    assert respuesta.status_code == 200
    return respuesta.text


def _ubicacion_en(html: str, seccion: str, partida: PartidaDeControl) -> str:
    fila = elemento(elemento(html, seccion), f"[data-partida={partida.pk}]")
    return texto(elemento(fila, "[data-ubicacion]"))


def test_por_revisar_ubica_fuera_de_los_lotes_la_que_quedo_dentro_de_otra(client):
    """«Muros» del Edificio 1 es aquí la partida de su muro (el concepto 22): ver
    `muro_en_la_cimentacion_que_sube`."""
    g = arboleda(con_partidas=False)
    elegidos = [renglon_de_opus(g.presupuesto, i) for i in (MURO_DEL_1, CIMENTACION_DEL_1)]
    partidas.elegir(g.control, g.presupuesto, elegidos)
    publicar_sintetico(g.obra, muro_en_la_cimentacion_que_sube())
    muros = partida_de_opus(MURO_DEL_1)
    assert muros.lote is None

    html = _por_revisar(client, g)

    assert _ubicacion_en(html, "[data-anidadas]", muros) == "Fuera de los lotes"
    assert "Sin área" not in html


def test_por_revisar_ubica_fuera_de_los_lotes_la_retirada_que_habia_quedado_fuera(client, g):
    sin_la_cimentacion = [
        r
        for r in opus_sintetico.renglones()
        if r["RenglonDePresupuestoId"] not in (CIMENTACION_DEL_1, CIMENTACION_DEL_1 + 1)
    ]
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": D("40329.60")}
    publicar_sintetico(g.obra, archivo_sintetico(renglones=sin_la_cimentacion, proyecto=proyecto))

    html = _por_revisar(client, g)

    retirada = partida_de_opus(CIMENTACION_DEL_1)
    assert _ubicacion_en(html, "[data-retiradas]", retirada) == "Fuera de los lotes"
    assert "Sin área" not in html


def test_por_revisar_ubica_en_su_lote_la_que_quedo_dentro_de_otra_en_el(client):
    """Control: «Muros» del Edificio 1 dentro de su «Cimentación», las dos en su lote."""
    g = arboleda()
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())

    html = _por_revisar(client, g)

    muros = partida_de_opus(MUROS_DEL_1)
    assert (
        _ubicacion_en(html, "[data-anidadas]", muros) == "Entrega de Edificio 1 · Todo el edificio"
    )


# Ubicarla no lee el presupuesto por cada partida: en urbanización, todas van sin lote, y saber si
# alguna quedó fuera de los lotes le pregunta a su presupuesto. El prototipo de muros sin lotes,
# de cinco edificios («Entrega de Edificio n», renglón 1000·n, hijos de «Vivienda vertical»).
VIVIENDA_VERTICAL = 3


def _visor_de_urbanizacion(client, edificios: int) -> tuple[str, int]:
    """El visor de «Vivienda vertical» con los primeros `edificios` edificios elegidos como
    partidas, sin etiqueta: su HTML y cuántas consultas hizo. Una obra nueva cada vez."""
    obra = crear_obra(f"Urbanización con {edificios}")
    presupuesto = publicar_sintetico(obra, con_muros_de_conceptos(5)).presupuesto
    assert presupuesto.nivel_de_lotificacion is None
    control = crear_usuario(f"control-{edificios}")
    asignar(control, "control-de-obra", obra)
    elegidos = [renglon_de_opus(presupuesto, 1000 * n) for n in range(1, edificios + 1)]
    partidas.elegir(control, presupuesto, elegidos)
    PartidaDeControl.objects.filter(presupuesto=presupuesto).update(etiqueta="")
    client.force_login(control)
    url = reverse(
        "presupuesto:renglon",
        args=[presupuesto.pk, renglon_de_opus(presupuesto, VIVIENDA_VERTICAL).pk],
    )
    with CaptureQueriesContext(connection) as consultas:
        respuesta = client.get(url)
    assert respuesta.status_code == 200
    marcas = [
        texto(elemento(elemento(respuesta.text, f"[data-fila={r.pk}]"), "[data-es-partida]"))
        for r in elegidos
    ]
    assert marcas == ["partida Sin área"] * edificios
    return respuesta.text, len(consultas)


def test_ubicarla_no_lee_el_presupuesto_por_cada_partida(client):
    _, con_2 = _visor_de_urbanizacion(client, 2)
    _, con_5 = _visor_de_urbanizacion(client, 5)

    assert con_5 == con_2

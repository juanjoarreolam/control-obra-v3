"""Cuántas veces las pantallas del % físico, fuera de la hoja de un lote, arman el árbol y leen
todas las partidas vigentes de un presupuesto (`tests/consultas.py`) para sus pesos (spec #599,
ticket #603). Cada una pide los pesos de lo que pondera: «la partida en todos los lotes», los de
su posición y una sola vez; Avance de la obra, del presupuesto y Posiciones, que ponderan todo,
leen las partidas una vez para sus pesos, también para quien ve la bolsa; Avance de la obra con
un filtro, nada de los presupuestos sin lotes,
que el resultado no lleva; la hoja de un presupuesto sin lotes, de todo el presupuesto, lee sus
partidas para pintarse y los pesos no las vuelven a leer."""

import pytest
from django.urls import reverse

from avance.tests.rejilla import se_captura
from avance.tests.utiles import con_importes_redondos, el_maistro
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, partidas, vigente
from presupuesto.models import RenglonDeVersion
from presupuesto.tests.utiles import edificio, obra_de_dos_presupuestos, renglon_de_opus
from tests.consultas import Conteo, anotar_consultas, contar, partidas_leidas, renglones_leidos
from tests.elementos import elegida, elemento, elementos, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


def _de_sus_tramos(partidas_) -> int:
    """Cuántos renglones de la versión vigente cuelgan de esas partidas, ellas incluidas: los de
    su tramo del preorden (`vigente.partidas` trae su `orden` y su `fin`)."""
    presupuesto = partidas_[0].presupuesto
    return sum(
        RenglonDeVersion.objects.filter(
            version=presupuesto.vigente_id, orden__range=(p.orden, p.fin)
        ).count()
        for p in vigente.partidas(presupuesto, solo=partidas_)
    )


def test_la_partida_en_todos_los_lotes_arma_sus_pesos_una_vez_sin_el_arbol_ni_todas(
    client, archivos_en_memoria
):
    """Con `con_importes_redondos`: los Muros valen 100 en el Edificio 1 y 4,440 en cada uno de
    los otros dos, sin la bolsa de la obra."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    presupuesto = con_importes_redondos(obra, control)
    muros = [p for p in vigente.partidas(presupuesto) if p.nombre == "Muros"]
    maistro = el_maistro(obra)
    capturar_con_foto(archivos_en_memoria, control, obra, muros[:1], 25, maistro=maistro)
    capturar_con_foto(archivos_en_memoria, control, obra, muros[1:2], 100, maistro=maistro)
    client.force_login(control)

    with anotar_consultas() as consultas:
        respuesta = client.get(reverse("avance:posicion", args=[muros[0].pk]))

    assert respuesta.status_code == 200
    assert contar(consultas) == Conteo(arboles=0, lecturas=0)
    # Los pesos, una vez (antes de #603, dos veces el árbol entero): los renglones de los tramos de
    # las tres partidas de la posición, los conceptos de esos tramos, para quitarles la bolsa, y
    # el lugar en el árbol de sus tres lotes.
    assert renglones_leidos(consultas) == _de_sus_tramos(muros) + 3 + 3
    # Dice lo mismo, con sus pesos: (100 × 25 + 4,440 × 100 + 4,440 × 0) / 8,980; sin ellos, 41.7.
    assert texto(elemento(respuesta.text, "[data-avance-de-la-posicion]")) == "49.7 %"


@pytest.fixture
def g(archivos_en_memoria):
    """La obra sintética con los Muros del Edificio 1 al 50 y la Cimentación del Edificio 2 al
    100: pesos distintos en lotes distintos."""
    g = arboleda()
    maistro = el_maistro(g.obra)
    for partida, paso in ((g.muros(1), 50), (g.cimentacion(2), 100)):
        capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [partida], paso, maistro=maistro
        )
    return g


def _avance_de_la_obra(g) -> str:
    return reverse("avance:obra", args=[g.obra.pk])


def _avance_del_presupuesto(g) -> str:
    return reverse("avance:presupuesto", args=[g.presupuesto.pk])


@pytest.mark.parametrize(
    ("quien", "pantalla", "arboles", "cifra"),
    [
        # El residente ve costos y no la bolsa de la obra: sus importes van sin ella.
        ("residente", _avance_de_la_obra, 1, "29.2 % de $53,317.33"),
        ("residente", _avance_del_presupuesto, 1, "29.2 % de $53,317.33"),
        # Dirección ve la bolsa: sus importes la traen, y para ellos se arma el árbol otra vez.
        ("direccion", _avance_de_la_obra, 2, "29.2 % de $53,690.40"),
        ("direccion", _avance_del_presupuesto, 2, "29.2 % de $53,690.40"),
    ],
)
def test_avance_de_la_obra_y_del_presupuesto_leen_las_partidas_una_vez_para_sus_pesos(
    client, g, quien, pantalla, arboles, cifra
):
    client.force_login(getattr(g, quien))

    with anotar_consultas() as consultas:
        respuesta = client.get(pantalla(g))

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "[data-avance-fisico]")) == cifra
    # Antes de #603, dos lecturas (y tres para quien ve la bolsa): los pesos y sus importes
    # volvían a leer las partidas que ya se habían leído.
    assert contar(consultas) == Conteo(arboles=arboles, lecturas=1)


def test_posiciones_lee_las_partidas_una_vez_para_sus_pesos_y_sus_posiciones(client, g):
    client.force_login(g.residente)

    with anotar_consultas() as consultas:
        respuesta = client.get(reverse("avance:posiciones", args=[g.presupuesto.pk]))

    assert respuesta.status_code == 200
    muros, cimentacion = (
        next(p for p in vigente.posiciones(g.presupuesto) if p.nombre == nombre)
        for nombre in ("Muros", "Cimentación")
    )
    assert ">16.7 %<" in elemento(respuesta.text, f"[data-posicion={muros.partidas[0].pk}]")
    de_cimentacion = elemento(respuesta.text, f"[data-posicion={cimentacion.partidas[0].pk}]")
    assert ">33.3 %<" in de_cimentacion
    # Una, para los pesos y para armar las posiciones (antes de #603, tres: dos para los pesos y
    # la de `vigente.posiciones`).
    assert contar(consultas) == Conteo(arboles=1, lecturas=1)


@pytest.fixture
def dos_presupuestos(archivos_en_memoria):
    """La vivienda de `obra_de_dos_presupuestos` con Cimentación y Muros de cada edificio (la
    Cimentación del Edificio 1 al 100 y el Edificio 1 en la «Primera etapa»), y la urbanización,
    sin lotes, con la «Entrega de Edificio 2» entera al 100 y los Muros del Edificio 1 en 0: pesos
    distintos."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    vivienda, urbanizacion = obra_de_dos_presupuestos(obra)
    uno = edificio(1)
    partidas.elegir(control, vivienda, [renglon_de_opus(vivienda, uno + i) for i in (100, 200)])
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, i) for i in (10, 21)])
    lote = next(lote for lote in vigente.lotes(vivienda) if lote.renglon.opus_id == uno)
    etapa = ficha_del_lote.nueva_etapa(obra, "Primera etapa")
    ficha_del_lote.cambiar(lote, manzana=None, etapa=etapa)
    cimentacion = next(
        p for p in vigente.partidas(vivienda) if p.nombre == "Cimentación" and p.lote == lote
    )
    edificio_2 = next(p for p in vigente.partidas(urbanizacion) if p.renglon.opus_id == 10)
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        [cimentacion, edificio_2],
        100,
        maistro=el_maistro(obra),
    )
    return control, vivienda, urbanizacion, etapa


def test_con_un_filtro_avance_de_la_obra_no_lee_las_partidas_del_presupuesto_sin_lotes(
    client, dos_presupuestos
):
    control, vivienda, urbanizacion, etapa = dos_presupuestos
    client.force_login(control)
    url = reverse("avance:obra", args=[vivienda.obra_id])

    with anotar_consultas() as filtrada:
        respuesta = client.get(url, {"etapa": etapa.pk})

    assert respuesta.status_code == 200
    assert partidas_leidas(filtrada, de=urbanizacion) == 0
    # La misma cifra de vivienda: la Cimentación del Edificio 1 al 100, de su lote.
    assert texto(elemento(respuesta.text, "[data-avance-fisico]")) == "68.8 % de $17,771.00"
    # Control: la vivienda sí se lee, y sin filtro el presupuesto sin lotes se lee y sale con su %.
    assert partidas_leidas(filtrada, de=vivienda) > 0
    with anotar_consultas() as sin_filtro:
        respuesta = client.get(url)
    assert partidas_leidas(sin_filtro, de=urbanizacion) > 0
    de_urbanizacion = elemento(respuesta.text, "[data-cifra-de=urbanizacion]")
    assert texto(elemento(de_urbanizacion, "[data-avance-fisico]")) == "80.0 % de $22,212.44"


def test_la_hoja_de_un_presupuesto_sin_lotes_no_vuelve_a_leer_sus_partidas_para_los_pesos(
    client, dos_presupuestos
):
    control, _, urbanizacion, _ = dos_presupuestos
    client.force_login(control)

    with anotar_consultas() as consultas:
        respuesta = client.get(reverse("avance:presupuesto", args=[urbanizacion.pk]))

    assert respuesta.status_code == 200
    # Sin lotes, la hoja es de todo el presupuesto: lo que lee para pintarse trae todas. Son tres
    # lecturas y ninguna es de los pesos, que ya no las vuelven a leer ni arman el árbol (antes de
    # #602 eran siete y un árbol; antes de la revisión de #599, cinco): las vigentes de la hoja
    # (`avance.hoja.de`, que ya no pide aparte la lista de las partidas sin lote), si se les puede
    # cargar (`vigente.admite_cargos`) y cuáles están pendientes (`vigente.pendientes`, preguntado
    # por todas). El último maistro de la hoja (`capturas.ultimo_maistro`) ya no las lee: deja
    # fuera las capturas de las retiradas en una subconsulta.
    assert contar(consultas) == Conteo(arboles=0, lecturas=3)
    # El mismo %: el Edificio 2 al 100 y los Muros del Edificio 1 en 0.
    assert texto(elemento(respuesta.text, "[data-avance-fisico]")) == "80.0 % avance físico"
    # Lo mismo de cada partida, en el orden del árbol: su paso y que se captura (su «Hoy»).
    filas = [
        (texto(elemento(r, "[data-nombre]")), texto(elemento(r, "[data-paso]")), se_captura(r))
        for r in elementos(respuesta.text, "[data-renglon]")
    ]
    assert filas == [("Muros", "0 %", True), ("Entrega de Edificio 2", "100 %", True)]
    # Y propone el maistro de la última captura.
    assert elegida(elemento(respuesta.text, "#maistro")) == str(el_maistro(urbanizacion.obra).pk)

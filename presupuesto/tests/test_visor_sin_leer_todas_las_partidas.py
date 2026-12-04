"""Ver presupuesto marca cada renglón y sus hijos sin leer todas las partidas de control vigentes
(spec #581, ticket #588): le bastan las que ocupan lo que cuelga del renglón y las que ocupan sus
ancestros. Lo mismo la explosión dividida por partida de control. Lo que dice la página no cambia
(`test_pantallas_del_renglon.py` y `test_explosion_por_partida.py` lo afirman).

Se cuenta con `tests/consultas.py`, por lo que cada consulta trae: `arboles`, todos los renglones
de una versión, y `lecturas`, todas las partidas vigentes de un presupuesto, por el camino que
sea.

El prototipo de muros de tres edificios: en el Edificio 1 (rama modelo, replicada al 2 y al 3)
son partida el agrupador «MURO N1» y la malla del «MURO N2» (nombre corto «Fierro»). La versión 2
le agrega a los muros del Edificio 1 un curado: el del «MURO N1» cuelga de esa partida y el del
«MURO N2» está sin partida."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, versiones
from presupuesto.models import PartidaDeControl
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    CIMBRA,
    CONCRETO,
    CONTRALIGAS,
    CURADO,
    EXCAVACION,
    MALLA,
    cimentacion,
    con_muros_de_conceptos,
    concepto_de_la_cimentacion,
    concepto_del_muro,
    muro,
    prototipo_de_cimentacion_y_losas,
    prototipo_de_muros,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.consultas import Conteo, anotar_consultas, contar, partidas_leidas, renglones_leidos
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

EDIFICIO_1 = "Entrega de Edificio 1"


def malla(edificio):
    return concepto_del_muro(edificio, 2, MALLA)


@pytest.fixture
def control():
    return crear_usuario("control")


@pytest.fixture
def muros(client, control):
    obra = crear_obra()
    presupuesto = prototipo_de_muros(obra, edificios=3)
    asignar(control, "control-de-obra", obra)
    partidas.elegir(
        control,
        presupuesto,
        [renglon_de_opus(presupuesto, muro(1, 1)), renglon_de_opus(presupuesto, malla(1))],
    )
    fierro = PartidaDeControl.objects.get(renglon__opus_id=malla(1))
    partidas.nombrar(control, presupuesto, {fierro: "Fierro"})
    publicar_sintetico(obra, con_muros_de_conceptos(3, con_curado_en=(1,)))
    client.force_login(control)
    return presupuesto


def _contada(client, url) -> tuple[str, Conteo]:
    with anotar_consultas() as consultas:
        respuesta = client.get(url)
    assert respuesta.status_code == 200
    return respuesta.text, contar(consultas)


def _url(presupuesto, opus_id, ruta="renglon") -> str:
    return reverse(f"presupuesto:{ruta}", args=[presupuesto.pk, _pk(presupuesto, opus_id)])


def _pk(presupuesto, opus_id) -> int:
    return renglon_de_opus(presupuesto, opus_id).pk


def _fila(html, presupuesto, opus_id) -> str:
    return elemento(html, f"[data-fila={_pk(presupuesto, opus_id)}]")


def test_abrir_un_edificio_no_lee_todas_las_partidas_y_arma_el_arbol_una_vez(client, muros):
    pantalla, conteo = _contada(client, _url(muros, 2000))

    assert conteo == Conteo(arboles=1, lecturas=0)
    # La réplica de «MURO N1» en el Edificio 2 es partida; «MURO N2» solo contiene una.
    n1 = elemento(_fila(pantalla, muros, muro(2, 1)), "[data-es-partida]")
    assert texto(n1).startswith("partida")
    assert "Entrega de Edificio 2" in n1
    n2 = _fila(pantalla, muros, muro(2, 2))
    assert "MURO N2" in n2
    assert "data-es-partida" not in n2
    assert "data-sin-partida" not in n2
    assert "data-en-partida" not in n2


def test_un_muro_marca_cada_concepto_con_la_partida_de_su_ancestro_o_sin_partida(client, muros):
    pantalla, conteo = _contada(client, _url(muros, muro(1, 2)))
    dentro, _ = _contada(client, _url(muros, muro(1, 1)))

    assert conteo.lecturas == 0
    assert "partida" in texto(elemento(_fila(pantalla, muros, malla(1)), "[data-es-partida]"))
    cimbra = _fila(pantalla, muros, concepto_del_muro(1, 2, CIMBRA))
    assert "sin partida" in elemento(cimbra, "[data-sin-partida]")
    curado = _fila(dentro, muros, concepto_del_muro(1, 1, CURADO))
    assert "en MURO N1" in elemento(curado, "[data-en-partida]")
    assert "En la partida de control MURO N1" in texto(
        elemento(
            _pantalla_de(client, muros, concepto_del_muro(1, 1, CONCRETO)),
            "[data-partida-del-titulo]",
        )
    )


def _pantalla_de(client, presupuesto, opus_id) -> str:
    return _contada(client, _url(presupuesto, opus_id))[0]


def test_con_el_lote_entero_como_partida_un_muro_de_adentro_dice_que_esta_en_el_lote(
    client, control
):
    obra = crear_obra()
    presupuesto = prototipo_de_muros(obra, edificios=3)
    asignar(control, "control-de-obra", obra)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 1000)])
    client.force_login(control)

    pantalla, conteo = _contada(client, _url(presupuesto, muro(1, 1)))

    assert conteo == Conteo(arboles=1, lecturas=0)
    titulo = texto(elemento(pantalla, "[data-partida-del-titulo]"))
    assert titulo.startswith(f"En la partida de control {EDIFICIO_1}")
    for cual in (CIMBRA, MALLA, CONCRETO):
        concepto = _fila(pantalla, presupuesto, concepto_del_muro(1, 1, cual))
        assert texto(elemento(concepto, "[data-en-partida]")) == f"en {EDIFICIO_1}"
    # Un concepto del muro: su partida es el lote, un ancestro que no es su padre.
    de_la_cimbra, conteo = _contada(client, _url(presupuesto, concepto_del_muro(1, 1, CIMBRA)))
    assert conteo.lecturas == 0
    titulo = texto(elemento(de_la_cimbra, "[data-partida-del-titulo]"))
    assert titulo.startswith(f"En la partida de control {EDIFICIO_1}")
    # El muro del Edificio 2 está en la réplica del lote, la suya, y no en la del Edificio 1.
    otro = _pantalla_de(client, presupuesto, muro(2, 1))
    del_2 = texto(elemento(otro, "[data-partida-del-titulo]"))
    assert del_2.startswith("En la partida de control Entrega de Edificio 2")
    assert EDIFICIO_1 not in del_2
    cimbra = _fila(otro, presupuesto, concepto_del_muro(2, 1, CIMBRA))
    assert texto(elemento(cimbra, "[data-en-partida]")) == "en Entrega de Edificio 2"


def test_una_partida_de_varios_conceptos_marca_los_suyos_sin_leer_todas(client, control):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    asignar(control, "control-de-obra", obra)
    contraligas = [
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, cual)) for cual in CONTRALIGAS
    ]
    partidas.juntar(control, presupuesto, contraligas, "Contraligas")
    client.force_login(control)

    pantalla, conteo = _contada(client, _url(presupuesto, cimentacion(1)))

    assert conteo == Conteo(arboles=1, lecturas=0)
    for cual in CONTRALIGAS:
        fila = _fila(pantalla, presupuesto, concepto_de_la_cimentacion(1, cual))
        assert "en " in texto(elemento(fila, "[data-en-partida]"))
        assert "Contraligas" in elemento(fila, "[data-en-partida]")
    excavacion = _fila(pantalla, presupuesto, concepto_de_la_cimentacion(1, EXCAVACION))
    assert "sin partida" in elemento(excavacion, "[data-sin-partida]")
    # El agrupador que solo contiene la partida, desde su lote, va sin marca.
    edificio, _ = _contada(client, _url(presupuesto, 1000))
    agrupador = _fila(edificio, presupuesto, cimentacion(1))
    assert "CIMENTACION" in agrupador
    assert "data-es-partida" not in agrupador
    assert "data-en-partida" not in agrupador
    assert "data-sin-partida" not in agrupador


def test_la_explosion_dividida_de_un_edificio_no_lee_todas_las_partidas(client, muros):
    url = _url(muros, 2000, "explosion") + "?division=partida-de-control"
    with anotar_consultas() as consultas:
        html = client.get(url).text
    conteo = contar(consultas)
    dentro, de_una = _contada(
        client,
        _url(muros, concepto_del_muro(2, 1, CIMBRA), "explosion") + "?division=partida-de-control",
    )

    assert conteo.lecturas == 0
    # Sus dos partidas («MURO N1» y «Fierro»), una vez cada una: antes, 6 (por su pk y en el
    # tramo entre la primera y la última, otra vez).
    assert partidas_leidas(consultas) == 2
    assert de_una.lecturas == 0
    muro_n1 = PartidaDeControl.objects.get(renglon__opus_id=muro(2, 1))
    assert "MURO N1" in elemento(elemento(html, f"[data-partida={muro_n1.pk}]"), "[data-banda]")
    en = elemento(dentro, "[data-partida-de-la-explosion]")
    assert "En la partida de control MURO N1" in texto(en)
    assert "Entrega de Edificio 2" in en


def _de_la_raiz(presupuesto, ruta="renglon") -> str:
    raiz = versiones.arbol_de(versiones.vigente_de(presupuesto)).raiz.renglon_id
    return reverse(f"presupuesto:{ruta}", args=[presupuesto.pk, raiz])


# En la raíz, lo que cuelga del renglón es todo el presupuesto: las cifras de abajo son las del
# contador de #599, que ve esas lecturas por el camino que sea; qué hacer con ellas no es de #599.


def test_abrir_la_raiz_arma_el_arbol_y_lee_todas_las_partidas_una_vez(client, muros):
    pantalla, conteo = _contada(client, _de_la_raiz(muros))

    # Las partidas que ocupan lo que cuelga de la raíz (`vigente.partidas_alrededor`): todas.
    assert conteo == Conteo(arboles=1, lecturas=1)
    assert elementos(pantalla, "[data-fila]")  # control: pintó lo que cuelga de la raíz


def test_la_explosion_dividida_de_la_raiz_lee_todas_las_partidas_una_vez(client, muros):
    url = _de_la_raiz(muros, "explosion") + "?division=partida-de-control"
    with anotar_consultas() as consultas:
        html = client.get(url).text

    # Las que ocupan lo que cuelga de la raíz (`vigente.partidas_alrededor`): con ellas y el
    # árbol se explotan (`vigente.explosion_de_las_leidas`), sin releerlas por su pk ni releer
    # el tramo entre la primera y la última (spec #725; antes, 3 lecturas).
    assert contar(consultas) == Conteo(arboles=1, lecturas=1)
    # Antes, 64: 27 más, los del tramo del árbol que se releía, de «MURO N1» del Edificio 1 a la
    # malla de «MURO N2» del 3.
    assert renglones_leidos(consultas) == 37
    muro_n1 = PartidaDeControl.objects.get(renglon__opus_id=muro(1, 1))
    assert "MURO N1" in elemento(elemento(html, f"[data-partida={muro_n1.pk}]"), "[data-banda]")


def test_la_explosion_dividida_del_agrupador_de_los_edificios_lee_las_partidas_una_vez(
    client, muros
):
    _, _, vertical, *_ = opus_sintetico.renglones()
    url = _url(muros, vertical["RenglonDePresupuestoId"], "explosion")

    html, conteo = _contada(client, url + "?division=partida-de-control")

    # «Vivienda vertical» contiene los tres edificios: antes, 3 lecturas.
    assert conteo == Conteo(arboles=1, lecturas=1)
    muro_n1 = PartidaDeControl.objects.get(renglon__opus_id=muro(3, 1))
    assert "MURO N1" in elemento(elemento(html, f"[data-partida={muro_n1.pk}]"), "[data-banda]")


@pytest.mark.parametrize("division", ["", "?division=concepto", "?division=partida-de-opus"])
def test_la_explosion_con_otra_division_dice_de_que_partida_es_sin_leer_todas(
    client, muros, division
):
    url = _url(muros, concepto_del_muro(2, 1, CIMBRA), "explosion") + division

    html, conteo = _contada(client, url)

    assert conteo.lecturas == 0
    # Control: sí preguntó de qué partida es el renglón.
    en = elemento(html, "[data-partida-de-la-explosion]")
    assert "En la partida de control MURO N1" in texto(en)
    assert "Entrega de Edificio 2" in en


def test_una_version_que_no_es_la_vigente_no_lee_ninguna_partida(client, muros):
    with CaptureQueriesContext(connection) as consultas:
        anterior = client.get(f"{_url(muros, 1000)}?version=1").text
    vigente = _pantalla_de(client, muros, 1000)

    de_partidas = [c["sql"] for c in consultas if '"presupuesto_partidadecontrol"' in c["sql"]]
    assert de_partidas == []
    assert "MURO N1" in _fila(anterior, muros, muro(1, 1))
    assert "data-es-partida" not in anterior
    assert "data-en-partida" not in anterior
    assert "data-sin-partida" not in anterior
    # Control: en la vigente, la misma página sí rotula.
    assert "data-es-partida" in elemento(vigente, f"[data-fila={_pk(muros, muro(1, 1))}]")

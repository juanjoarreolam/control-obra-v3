"""Una partida de varios conceptos (ADR 0020, spec #375) se programa como cualquier otra partida
de control: una actividad por lote, también en masa por posición, y el programa de suministros
pide el material de sus conceptos.

Los datos (`c`) son la cimentación de `con_cimentacion_y_losas` en tres edificios, con las cuatro
contraligas de «CIMENTACION EDIFICIO» juntas en «Contraligas» y replicadas en cada edificio. Su
concreto viene de las cuatro: 35.3518 m3 juntas, y su varilla, 3,535.18 kg. La losa plana, que va
entre la primera y las otras tres, trae 61.00575 m3 y 3,660.345 kg más y es su propia partida. El
Edificio 3 no trae la CT-2: su réplica junta las otras tres, 34.7854 m3 y 3,478.54 kg. Hoy es el
martes 20/10/2026 (`conftest`): la semana 0 es la en curso y de la 1 a la 4, las editables."""

import re
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import Insumo, PartidaDeControl
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    CT2_25X35,
    LOSA_PLANA,
    concepto_de_la_cimentacion,
    prototipo_de_cimentacion_y_losas,
    renglon_de_opus,
)
from programa import semanas, suministros
from programa.tests.utiles import programado, programar, semana
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

CONTRALIGAS_DE_LA_CIMENTACION = "CIMENTACION EDIFICIO › Contraligas"


@dataclass
class Cimentacion:
    obra: object
    presupuesto: object
    control: object
    residente: object
    contraligas: list[PartidaDeControl]  # la del Edificio 1 y sus réplicas en el 2 y el 3
    losas_planas: list[PartidaDeControl]  # partidas de concepto, una por edificio


def _de_la_cimentacion(presupuesto, *cuales) -> list:
    """Esos conceptos de la «CIMENTACION EDIFICIO» del Edificio 1."""
    return [renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, cual)) for cual in cuales]


@pytest.fixture
def c() -> Cimentacion:
    return cimentacion()


def cimentacion() -> Cimentacion:
    """Los datos de `c`, para las pruebas de otros archivos."""
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(
        obra, edificios=3, sin_conceptos=[concepto_de_la_cimentacion(3, CT2_25X35)]
    )
    control, residente = crear_usuario("control"), crear_usuario("residente")
    asignar(control, "control-de-obra", obra)
    asignar(residente, "residente", obra)
    contraligas = _de_la_cimentacion(presupuesto, *CONTRALIGAS)
    juntas = partidas.juntar(control, presupuesto, contraligas, "Contraligas").creadas
    losa_plana = _de_la_cimentacion(presupuesto, LOSA_PLANA)
    losas_planas = partidas.elegir(control, presupuesto, losa_plana).creadas
    return Cimentacion(obra, presupuesto, control, residente, juntas, losas_planas)


def _texto(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _url_del_lote(partida) -> str:
    return reverse("programa:lote", args=[partida.presupuesto.pk, partida.lote_id])


def _campo(partida, n: int) -> str:
    return f"paso-{partida.pk}-{semana(n).isoformat()}"


def test_la_hoja_del_lote_la_programa_como_una_actividad_en_un_solo_renglon(client, c):
    _, _, edificio_3 = c.contraligas
    losa_plana_3 = c.losas_planas[2]
    client.force_login(c.residente)

    respuesta = client.post(
        _url_del_lote(edificio_3),
        {_campo(edificio_3, 1): "50", _campo(edificio_3, 2): "100"},
    )

    assert respuesta.status_code == 302
    # Una actividad por semana en el Edificio 3; en los demás lotes, nada.
    assert [programado(p) for p in c.contraligas] == [{}, {}, {1: 50, 2: 100}]
    html = client.get(_url_del_lote(edificio_3)).text
    renglon = elemento(html, f"#partida-{edificio_3.pk}")
    assert CONTRALIGAS_DE_LA_CIMENTACION in renglon
    assert f'name="{_campo(edificio_3, 1)}" value="50" checked' in renglon
    assert f'name="{_campo(edificio_3, 2)}" value="100" checked' in renglon
    # Sus tres contraligas no son renglones de la hoja; la losa plana, que es su partida, sí.
    hoja = elemento(html, "#hoja-del-programa")
    assert "Contraliga perimetral" not in hoja
    assert "Losa plana de cimentación" in elemento(hoja, f"#partida-{losa_plana_3.pk}")


def test_en_masa_sale_bajo_su_agrupador_y_su_posicion_se_programa_en_los_tres_lotes(client, c):
    posicion = vigente.posicion(c.contraligas[0])
    client.force_login(c.control)
    url = reverse("programa:en_masa", args=[c.presupuesto.pk])

    lista = elemento(client.get(url).text, "[data-partidas]")
    respuesta = client.post(
        url,
        {
            "lote": [p.lote_id for p in c.contraligas],
            "semana": semana(1).isoformat(),
            f"paso-{posicion.clave}": "25",
        },
        follow=True,
    )

    # Su posición junta la partida del Edificio 1 con sus dos réplicas, también la del 3, que
    # lleva tres contraligas; la losa plana, que va entre ellas, comparte su agrupador.
    (bloque,) = elementos(lista, "[data-bloque]")
    assert texto(elemento(bloque, "[data-agrupador]")) == "CIMENTACION EDIFICIO"
    assert [texto(n) for n in elementos(bloque, "[data-nombre]")] == [
        "Contraligas · 3 lotes",
        "Losa plana de cimentación · 3 lotes",
    ]
    assert [programado(p) for p in c.contraligas] == [{1: 25}] * 3
    # Las tres actividades son de una sola partida de la lista (#629).
    assert [str(m) for m in respuesta.context["messages"]] == [
        "Programa guardado para la semana del 26/10/2026: 3 actividades de 1 partida."
    ]
    # Control: la losa plana, que va entre sus contraligas, es otra posición y no se programó.
    assert [programado(p) for p in c.losas_planas] == [{}] * 3


def test_el_programa_de_suministros_pide_el_material_de_sus_conceptos_en_su_semana(c):
    edificio_1, _, edificio_3 = c.contraligas
    losa_plana_2 = c.losas_planas[1]
    programar(c.residente, c.obra, edificio_1, 1, 50)
    programar(c.residente, c.obra, edificio_3, 1, 100)
    programar(c.residente, c.obra, losa_plana_2, 1, 100)
    programar(c.residente, c.obra, edificio_1, 2, 75)

    def pide(n: int) -> dict[str, list]:
        """{clave del insumo: [(partida, lote, cantidad)]} en la semana `n`."""
        return {
            s.insumo.clave: [(cargo.partida, cargo.lote, cargo.cantidad) for cargo in s.cargos]
            for s in suministros.de_la_semana(c.obra, semanas.visibles(c.obra)[n])
        }

    # La mitad de las cuatro contraligas del Edificio 1 y las tres del 3 completas; la losa plana
    # del 2, que es su partida, con lo suyo.
    assert pide(1) == {
        "MAT-CONCRETO": [
            (edificio_1, edificio_1.lote, D("17.6759")),
            (losa_plana_2, losa_plana_2.lote, D("61.00575")),
            (edificio_3, edificio_3.lote, D("34.7854")),
        ],
        "MAT-VARILLA": [
            (edificio_1, edificio_1.lote, D("1767.59")),
            (losa_plana_2, losa_plana_2.lote, D("3660.345")),
            (edificio_3, edificio_3.lote, D("3478.54")),
        ],
    }
    # Del 50 al 75 % en el Edificio 1: la cuarta parte de sus cuatro contraligas.
    assert pide(2) == {
        "MAT-CONCRETO": [(edificio_1, edificio_1.lote, D("8.83795"))],
        "MAT-VARILLA": [(edificio_1, edificio_1.lote, D("883.795"))],
    }


def test_la_pantalla_de_suministros_la_nombra_con_su_agrupador_y_junta_sus_lotes(client, c):
    edificio_1, _, edificio_3 = c.contraligas
    programar(c.residente, c.obra, edificio_1, 1, 50)
    programar(c.residente, c.obra, edificio_3, 1, 100)
    concreto = Insumo.objects.get(obra=c.obra, clave="MAT-CONCRETO")
    client.force_login(c.residente)

    html = client.get(reverse("programa:suministros", args=[c.obra.pk])).text

    fila = elemento(html, f"[data-insumo={concreto.pk}]")
    assert _texto(elemento(fila, "[data-necesidad]")) == "52.4613 m3"
    # Un solo encabezado: su posición junta el Edificio 1 y el 3, cada uno con lo que pide.
    (contraligas,) = elementos(fila, "[data-partida]")
    encabezado = _texto(elemento(contraligas, "[data-encabezado-de-partida]"))
    assert encabezado.startswith(CONTRALIGAS_DE_LA_CIMENTACION)
    assert encabezado.endswith("52.4613 m3 en 2 lotes")
    assert [_texto(lote) for lote in elementos(contraligas, "[data-lote]")] == [
        "Entrega de Edificio 1 17.6759 m3",
        "Entrega de Edificio 3 34.7854 m3",
    ]
    assert "Contraliga perimetral" not in html

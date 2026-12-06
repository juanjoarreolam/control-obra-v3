"""Una partida de varios conceptos (ADR 0020, spec #375) sale en el reporte de costo por partida
como cualquier otra partida de control: un renglón por lote, en el orden del árbol, con el
presupuesto y el ganado de sus conceptos, en la pantalla y en el Excel.

Los datos (`c`) son la cimentación de `con_cimentacion_y_losas` en tres edificios, con las cuatro
contraligas de «CIMENTACION EDIFICIO» juntas en «Contraligas»: $176,759 en cada edificio salvo en
el 3, que no trae la CT-2 y cuya réplica junta las otras tres, $173,927. La excavación ($38,000),
que va antes de la primera contraliga, y la losa plana ($244,023), que va entre la primera y las
otras tres, son partidas de concepto: sumar de la primera contraliga a la última metería la losa
plana. Se eligen en otro orden que el del árbol (la losa plana, la excavación y al final las
contraligas). Avance de hoy: las contraligas del Edificio 1 al 50 % y las del 3 al 25 %, y la losa
plana del 1 al 75 %."""

import re
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    CT2_25X35,
    EXCAVACION,
    LOSA_PLANA,
    concepto_de_la_cimentacion,
    prototipo_de_cimentacion_y_losas,
    renglon_de_opus,
)
from reportes.tests.test_excel import _bloque, _filas, _libro, _numero
from tests.elementos import elemento, elementos
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

CONTRALIGAS_JUNTAS = "CIMENTACION EDIFICIO › Contraligas"
EXCAVACION_SOLA = "CIMENTACION EDIFICIO › Excavación de cimentación"
LOSA_PLANA_SOLA = "CIMENTACION EDIFICIO › Losa plana de cimentación"

# Un renglón por partida y lote, en el orden del árbol; ninguno por contraliga.
EN_ORDEN = [
    f"{nombre} · Entrega de Edificio {n}"
    for n in (1, 2, 3)
    for nombre in (EXCAVACION_SOLA, CONTRALIGAS_JUNTAS, LOSA_PLANA_SOLA)
]


@dataclass
class Cimentacion:
    obra: object
    direccion: object


@pytest.fixture
def c(archivos_en_memoria) -> Cimentacion:
    obra = crear_obra()
    usuarios = {}
    for rol, clave in (
        ("control", "control-de-obra"),
        ("residente", "residente"),
        ("direccion", "direccion"),
    ):
        usuarios[rol] = crear_usuario(rol)
        asignar(usuarios[rol], clave, obra)
    control = usuarios["control"]
    presupuesto = prototipo_de_cimentacion_y_losas(
        obra, edificios=3, sin_conceptos=[concepto_de_la_cimentacion(3, CT2_25X35)]
    )

    def del_edificio_1(*cuales):
        return [
            renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, cual)) for cual in cuales
        ]

    (losa_plana, *_) = partidas.elegir(control, presupuesto, del_edificio_1(LOSA_PLANA)).creadas
    partidas.elegir(control, presupuesto, del_edificio_1(EXCAVACION))
    juntas = partidas.juntar(control, presupuesto, del_edificio_1(*CONTRALIGAS), "Contraligas")
    edificio_1, _, edificio_3 = juntas.creadas
    residente, maistro = usuarios["residente"], el_maistro(obra)
    for cargo, paso in ((edificio_1, 50), (edificio_3, 25), (losa_plana, 75)):
        capturar_con_foto(archivos_en_memoria, residente, obra, [cargo], paso, maistro=maistro)
    return Cimentacion(obra, usuarios["direccion"])


def _texto(html: str) -> str:
    return re.sub(r"<[^>]*>", "", html).strip()


def test_la_pantalla_la_muestra_en_un_renglon_por_lote_con_el_ganado_de_sus_conceptos(client, c):
    client.force_login(c.direccion)

    html = client.get(reverse("reportes:partidas", args=[c.obra.pk])).text

    filas = {
        _texto(elemento(fila, "[data-nombre-de-la-partida]")): fila
        for fila in elementos(html, "[data-fila-de-partida]")
    }
    assert list(filas) == EN_ORDEN

    def cifras(nombre: str) -> tuple[str, str, str]:
        fila = filas[nombre]
        return tuple(
            _texto(elemento(fila, f"[data-etiqueta={columna}]"))
            for columna in ("Presupuesto", "Avance", "Ganado")
        )

    # Lo de sus cuatro conceptos, sin la losa plana que va entre ellos, por su paso; en el
    # Edificio 3, lo de sus tres.
    assert cifras(f"{CONTRALIGAS_JUNTAS} · Entrega de Edificio 1") == (
        "$176,759.00",
        "50 %",
        "$88,379.50",
    )
    assert cifras(f"{CONTRALIGAS_JUNTAS} · Entrega de Edificio 3") == (
        "$173,927.00",
        "25 %",
        "$43,481.75",
    )
    # Control: la losa plana, en su propio renglón.
    assert cifras(f"{LOSA_PLANA_SOLA} · Entrega de Edificio 1") == (
        "$244,023.00",
        "75 %",
        "$183,017.25",
    )


def test_el_excel_la_trae_en_un_renglon_por_lote_con_el_ganado_de_sus_conceptos(client, c):
    client.force_login(c.direccion)

    hoja = _libro(client.get(reverse("reportes:partidas_excel", args=[c.obra.pk])))

    # Nombre, presupuesto, paso y ganado.
    filas = {
        fila[0]: (_numero(fila[2]), _numero(fila[3]), _numero(fila[4]))
        for fila in _bloque(_filas(hoja), "Partida de control")
    }
    assert list(filas) == [*EN_ORDEN, "Total"]
    assert filas[f"{CONTRALIGAS_JUNTAS} · Entrega de Edificio 1"] == (
        D("176759"),
        D("50"),
        D("88379.50"),
    )
    assert filas[f"{CONTRALIGAS_JUNTAS} · Entrega de Edificio 3"] == (
        D("173927"),
        D("25"),
        D("43481.75"),
    )
    # Control: la losa plana, en su propio renglón.
    assert filas[f"{LOSA_PLANA_SOLA} · Entrega de Edificio 1"] == (
        D("244023"),
        D("75"),
        D("183017.25"),
    )

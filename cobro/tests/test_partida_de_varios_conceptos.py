"""Un concepto del contrato se liga a la posición de una partida de varios conceptos (ADR 0020,
spec #375) como a cualquier otra, y su unidad de conteo cuenta cuando la partida llega al 100 %
en el lote.

Los datos (`c`) son la cimentación de `con_cimentacion_y_losas` en tres edificios, con las cuatro
contraligas de «CIMENTACION EDIFICIO» juntas en «Contraligas» y replicadas en cada edificio; el
Edificio 3 no trae la CT-2 y su réplica junta las otras tres. La losa plana, que va entre ellas,
es su propia partida. El contrato cubre los tres edificios."""

from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.urls import reverse

from cobro import catalogo, contratos, unidades
from cobro.tests.utiles import capturar, contrato, ligado
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    CT2_25X35,
    LOSA_PLANA,
    concepto_de_la_cimentacion,
    prototipo_de_cimentacion_y_losas,
    renglon_de_opus,
)
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

CONTRALIGAS_DE_LA_CIMENTACION = "CIMENTACION EDIFICIO › Contraligas"


@dataclass
class Cimentacion:
    obra: object
    control: object
    contrato: object
    lotes: list
    contraligas: vigente.Posicion  # la partida del Edificio 1 y sus réplicas en el 2 y el 3
    losa_plana: vigente.Posicion  # una partida de concepto por edificio


def _de_la_cimentacion(presupuesto, *cuales) -> list:
    """Esos conceptos de la «CIMENTACION EDIFICIO» del Edificio 1."""
    return [renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, cual)) for cual in cuales]


@pytest.fixture
def c() -> Cimentacion:
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(
        obra, edificios=3, sin_conceptos=[concepto_de_la_cimentacion(3, CT2_25X35)]
    )
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    contraligas = _de_la_cimentacion(presupuesto, *CONTRALIGAS)
    (contraligas, *_) = partidas.juntar(control, presupuesto, contraligas, "Contraligas").creadas
    losa_plana = _de_la_cimentacion(presupuesto, LOSA_PLANA)
    (losa_plana, *_) = partidas.elegir(control, presupuesto, losa_plana).creadas
    lotes = vigente.lotes(presupuesto)
    del_valle = contrato(obra, quien=control)
    contratos.agregar_lotes(del_valle, lotes)
    return Cimentacion(
        obra,
        control,
        del_valle,
        lotes,
        vigente.posicion(contraligas),
        vigente.posicion(losa_plana),
    )


def test_un_concepto_del_contrato_se_liga_a_su_posicion_desde_la_pantalla(client, c):
    concepto = catalogo.agregar(
        c.control,
        c.contrato,
        clave="2.1",
        grupo="2 Cimentación",
        descripcion="Contraligas de cimentación",
        unidad="EDIFICIO",
        cantidad=D("3"),
        precio_alzado=D("176759"),
        unidad_de_conteo="edificio",
    )
    client.force_login(c.control)
    url = reverse("cobro:concepto", args=[concepto.pk])

    antes = client.get(url).text
    client.post(
        reverse("cobro:posiciones", args=[concepto.pk]), {"posicion": [c.contraligas.clave]}
    )
    despues = client.get(url).text

    casilla = elemento(antes, f"[data-posicion={c.contraligas.clave}]")
    assert CONTRALIGAS_DE_LA_CIMENTACION in casilla and " checked" not in casilla
    # Liga la posición: la identifica la partida del Edificio 1, con sus réplicas.
    assert catalogo.ligadas(concepto) == [c.contraligas.partidas[0]]
    assert " checked" in elemento(despues, f"[data-posicion={c.contraligas.clave}]")
    # Control: la losa plana, que va entre sus contraligas, es otra posición y sigue libre.
    losa_plana = elemento(despues, f"[data-posicion={c.losa_plana.clave}]")
    assert "Losa plana de cimentación" in losa_plana and " checked" not in losa_plana


def test_su_unidad_de_conteo_cuenta_cuando_la_partida_llega_al_100_en_el_lote(
    client, c, archivos_en_memoria
):
    edificio_1, edificio_2, edificio_3 = c.lotes
    concepto = ligado(
        c.contrato,
        c.control,
        "edificio",
        [c.contraligas],
        clave="2.1",
        descripcion="Contraligas de cimentación",
    )
    capturar(archivos_en_memoria, c.obra, c.control, edificio_1, [c.contraligas])
    capturar(archivos_en_memoria, c.obra, c.control, edificio_2, [c.contraligas], 75)
    # La réplica del Edificio 3 lleva tres contraligas: al 100 % cuenta igual.
    capturar(archivos_en_memoria, c.obra, c.control, edificio_3, [c.contraligas])
    # Control: la losa plana del 2 al 100 % no está ligada y no lo completa.
    capturar(archivos_en_memoria, c.obra, c.control, edificio_2, [c.losa_plana])

    (contraligas,) = unidades.terminadas(c.contrato)

    assert [(lote, len(suyas)) for lote, suyas in contraligas.por_lote] == [
        (edificio_1, 1),
        (edificio_3, 1),
    ]
    client.force_login(c.control)
    html = client.get(reverse("cobro:unidades", args=[c.contrato.pk])).text
    seccion = elemento(html, f"[data-seccion-del-concepto={concepto.pk}]")
    ligadas = elemento(seccion, "[data-partidas-del-concepto]")
    assert elemento(ligadas, "[data-nombre-de-la-partida]") == (
        f"<span data-nombre-de-la-partida>{CONTRALIGAS_DE_LA_CIMENTACION}</span>"
    )
    assert "Entrega de Edificio 3" in elemento(seccion, f"[data-lote={edificio_3.pk}]")
    assert f'data-lote="{edificio_2.pk}"' not in seccion

    capturar(archivos_en_memoria, c.obra, c.control, edificio_2, [c.contraligas])

    (contraligas,) = unidades.terminadas(c.contrato)
    assert [lote for lote, _ in contraligas.por_lote] == [edificio_1, edificio_2, edificio_3]

"""Una partida de varios conceptos (ADR 0020, spec #375) llega a los contratos con contratistas
como cualquier otra partida de control: un destajo la toma en cada lote a un solo precio, nadie
más la toma en ese lote, y la estimación del destajista sale de su avance.

Los datos (`c`) son la cimentación de `con_cimentacion_y_losas` en tres edificios, con las cuatro
contraligas de «CIMENTACION EDIFICIO» juntas en «Contraligas»: $176,759 en cada edificio salvo en
el 3, que no trae la CT-2 y cuya réplica junta las otras tres, $173,927. La excavación, que va
antes de la primera contraliga, y la losa plana, que va entre la primera y las otras tres, son
partidas de concepto. Se eligen en otro orden que el del árbol (la losa plana, la excavación y al
final las contraligas), para que ordenar por cuándo se eligieron dé otro orden."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    CT2_25X35,
    EXCAVACION,
    LOSA_PLANA,
    concepto_de_la_cimentacion,
    prototipo_de_cimentacion_y_losas,
    renglon_de_opus,
)
from subcontratos import contratos, devengado, estimaciones
from subcontratos.tests.utiles import (
    BLOCK,
    HERRERIA,
    autorizado,
    con_alcance,
    contrato,
    en_lotes,
)
from tests.elementos import elemento, elementos
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

CONTRALIGAS_JUNTAS = "CIMENTACION EDIFICIO › Contraligas"
EXCAVACION_SOLA = "CIMENTACION EDIFICIO › Excavación de cimentación"
LOSA_PLANA_SOLA = "CIMENTACION EDIFICIO › Losa plana de cimentación"


@pytest.fixture
def c(obra, control) -> dict[str, vigente.Posicion]:
    """Las posiciones de la cimentación, por nombre."""
    presupuesto = prototipo_de_cimentacion_y_losas(
        obra, edificios=3, sin_conceptos=[concepto_de_la_cimentacion(3, CT2_25X35)]
    )

    def del_edificio_1(*cuales):
        return [
            renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, cual)) for cual in cuales
        ]

    partidas.elegir(control, presupuesto, del_edificio_1(LOSA_PLANA))
    partidas.elegir(control, presupuesto, del_edificio_1(EXCAVACION))
    partidas.juntar(control, presupuesto, del_edificio_1(*CONTRALIGAS), "Contraligas")
    return {p.nombre: p for p in vigente.posiciones(presupuesto)}


def _lotes(renglon) -> list[str]:
    return [f.lote.nombre for f in renglon.partidas]


def test_un_destajo_toma_las_contraligas_de_cada_edificio_a_un_solo_precio(obra, control, c):
    destajo = contrato(obra, control, tipo="destajo")

    con_alcance(destajo, c[CONTRALIGAS_JUNTAS], D("9500"), 1, 2, 3)

    # Un renglón al mismo precio en los tres edificios, también en el 3, que trae tres
    # contraligas; ninguno por contraliga.
    (renglon,) = contratos.alcance(destajo)
    assert (renglon.nombre, renglon.precio, _lotes(renglon), renglon.monto) == (
        CONTRALIGAS_JUNTAS,
        D("9500"),
        ["Entrega de Edificio 1", "Entrega de Edificio 2", "Entrega de Edificio 3"],
        D("28500"),
    )
    # Su importe de Opus, a la vista para compararlo: en un subcontrato con el mismo alcance, lo
    # de sus conceptos en cada edificio, sin la losa plana que va entre ellos, 176,759 + 176,759
    # + 173,927; en el destajo, solo su mano de obra (spec #824), y las contraligas no traen.
    subcontrato = con_alcance(
        contrato(obra, control, HERRERIA), c[CONTRALIGAS_JUNTAS], D("1"), 1, 2, 3
    )
    (del_subcontrato,) = contratos.alcance(subcontrato)
    assert contratos.importes_de_opus(subcontrato, sin_porcentaje=False) == {
        del_subcontrato.renglon.pk: D("527445")
    }
    assert contratos.importes_de_opus(destajo, sin_porcentaje=False) == {renglon.renglon.pk: D("0")}


# El salario de cada categoría de la cimentación, la cuadrilla de colado incluida: base × FSR =
# su costo. Con todos, la obra se lee a salario base.
_SALARIOS_DE_LA_CIMENTACION = [
    {"RecursoId": 231, "SalarioBase": D("250"), "FactorDeSalarioReal": D("2")},
    {"RecursoId": 232, "SalarioBase": D("500"), "FactorDeSalarioReal": D("2")},
    {"RecursoId": 233, "SalarioBase": D("500"), "FactorDeSalarioReal": D("2")},
]


def test_el_opus_de_un_destajo_suma_la_mano_de_obra_de_todos_los_conceptos_de_la_partida(
    obra, control
):
    presupuesto = prototipo_de_cimentacion_y_losas(
        obra,
        edificios=3,
        sin_conceptos=[concepto_de_la_cimentacion(3, CT2_25X35)],
        mano_de_obra_en_los_colados=True,
        mano_de_obra=_SALARIOS_DE_LA_CIMENTACION,
    )
    contraligas = [
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, cual)) for cual in CONTRALIGAS
    ]
    partidas.juntar(control, presupuesto, contraligas, "Contraligas")
    (juntas,) = [p for p in vigente.posiciones(presupuesto) if p.nombre == CONTRALIGAS_JUNTAS]
    destajo = con_alcance(contrato(obra, control, tipo="destajo"), juntas, D("9500"), 1, 2, 3)

    (renglon,) = contratos.alcance(destajo)
    # La cuadrilla de colado de las cuatro contraligas a salario base: 39,283.25 + 497.60 +
    # 283.20 + 2,954.50 = 43,018.55 en el Edificio 1 y en el 2, y 42,735.35 en el 3, sin la CT-2.
    # Solo la primera de cada edificio serían 117,849.75; a salario real, 257,544.90.
    assert contratos.importes_de_opus(destajo, sin_porcentaje=False) == {
        renglon.renglon.pk: D("128772.45")
    }


def test_otro_contratista_no_toma_las_contraligas_de_un_edificio_que_ya_tienen_destajista(
    obra, control, direccion, c
):
    contraligas = c[CONTRALIGAS_JUNTAS]
    destajo = con_alcance(contrato(obra, control, tipo="destajo"), contraligas, D("9500"), 1, 2)
    autorizado(destajo, control, direccion)
    otro = contrato(obra, control, HERRERIA, tipo="destajo")

    with pytest.raises(contratos.ContratoRechazado) as rechazo:
        con_alcance(otro, contraligas, D("9000"), 2)

    assert str(rechazo.value) == (
        f"«{CONTRALIGAS_JUNTAS} · Entrega de Edificio 2» ya está en el alcance del contrato "
        f"C-1 de {BLOCK}: una partida × lote es de un solo contrato vigente."
    )
    # Control: las mismas contraligas en el Edificio 3, y la losa plana del 2, sí entran.
    con_alcance(otro, contraligas, D("9000"), 3)
    con_alcance(otro, c[LOSA_PLANA_SOLA], D("12000"), 2)
    assert [(r.nombre, _lotes(r)) for r in contratos.alcance(otro)] == [
        (CONTRALIGAS_JUNTAS, ["Entrega de Edificio 3"]),
        (LOSA_PLANA_SOLA, ["Entrega de Edificio 2"]),
    ]


# La estimación del destajista.


def _hoy(time_machine, dia: int):
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


def _dia(dia: int) -> datetime.date:
    return datetime.date(2026, 10, dia)


@pytest.fixture
def con_avance(obra, control, residente, direccion, c, time_machine, archivos_en_memoria):
    """Un destajo sin IVA ni retención, autorizado el día 5, con la losa plana a 12,000, las
    contraligas a 9,500 y la excavación a 3,000 en los Edificios 1 y 3 (en ese orden, que no es
    el del árbol), y su avance del día 8: en el 1, las contraligas al 50, la losa plana al 75 y la
    excavación al 100; en el 3, las contraligas al 25. Su borrador va del 5 al 9."""
    _hoy(time_machine, 5)
    destajo = contrato(obra, control, tipo="destajo", iva=D("0"), retencion=D("0"))
    for nombre, precio in (
        (LOSA_PLANA_SOLA, "12000"),
        (CONTRALIGAS_JUNTAS, "9500"),
        (EXCAVACION_SOLA, "3000"),
    ):
        con_alcance(destajo, c[nombre], D(precio), 1, 3)
    destajo = autorizado(destajo, control, direccion)
    _hoy(time_machine, 8)
    for nombre, edificio, paso in (
        (CONTRALIGAS_JUNTAS, 1, 50),
        (LOSA_PLANA_SOLA, 1, 75),
        (EXCAVACION_SOLA, 1, 100),
        (CONTRALIGAS_JUNTAS, 3, 25),
    ):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(c[nombre], edificio),
            paso,
            maistro=el_maistro(obra),
        )
    _hoy(time_machine, 9)
    estimaciones.cambiar_periodo(destajo.creado_por, destajo, inicio=_dia(5), fin=_dia(9))
    return destajo


def _renglones(contenido) -> list[tuple]:
    return [
        (r.partida.nombre, r.lote.nombre, r.anterior, r.paso, r.importe)
        for r in contenido.renglones
    ]


def test_la_estimacion_del_destajista_sale_del_avance_de_las_contraligas_en_el_orden_del_arbol(
    obra, control, c, con_avance
):
    borrador = estimaciones.borrador(con_avance)

    # Por edificio y, en cada uno, en el orden del árbol: las contraligas en el lugar de la
    # primera, después de la excavación y antes de la losa plana. Cada renglón, de su avance:
    # las contraligas del 1 al 50 % de 9,500 y las del 3 al 25 %.
    en_orden = [
        (EXCAVACION_SOLA, "Entrega de Edificio 1", 0, 100, D("3000.00")),
        (CONTRALIGAS_JUNTAS, "Entrega de Edificio 1", 0, 50, D("4750.00")),
        (LOSA_PLANA_SOLA, "Entrega de Edificio 1", 0, 75, D("9000.00")),
        (CONTRALIGAS_JUNTAS, "Entrega de Edificio 3", 0, 25, D("2375.00")),
    ]
    assert _renglones(borrador) == en_orden
    assert borrador.importe == D("19125.00")
    # Enviada, se congela en el mismo orden.
    enviada = estimaciones.enviar(control, con_avance)
    assert _renglones(estimaciones.de(enviada)) == en_orden
    # El devengado al mismo corte, igual: lo de las contraligas, de su avance.
    (del_destajo,) = devengado.de_la_obra(obra, _dia(9))
    juntas_1, _, juntas_3 = c[CONTRALIGAS_JUNTAS].partidas
    assert [del_destajo.por_partida[(p.pk, p.lote_id)] for p in (juntas_1, juntas_3)] == [
        D("4750.00"),
        D("2375.00"),
    ]


def test_el_borrador_muestra_las_contraligas_en_un_renglon_de_cada_edificio(
    client, control, con_avance
):
    client.force_login(control)

    html = client.get(reverse("subcontratos:borrador", args=[con_avance.pk])).text

    def del_grupo(lote: str) -> list[str]:
        grupo = elemento(html, f'[data-grupo="{lote}"]')
        return [
            _texto(elemento(renglon, "[data-nombre-de-la-partida]"))
            for renglon in elementos(grupo, "[data-renglon]")
        ]

    assert del_grupo("Entrega de Edificio 1") == [
        EXCAVACION_SOLA,
        CONTRALIGAS_JUNTAS,
        LOSA_PLANA_SOLA,
    ]
    assert del_grupo("Entrega de Edificio 3") == [CONTRALIGAS_JUNTAS]


def _texto(html: str) -> str:
    return re.sub(r"<[^>]*>", "", html).strip()

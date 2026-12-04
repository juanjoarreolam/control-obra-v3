"""Los importes del % físico de unas partidas (spec #599, ticket #602): los de la respuesta de
todo el presupuesto (`vigente.importes_del_fisico(presupuesto)`) recortada a esas partidas, los de
las que cuentan y los de las que quedaron fuera de los lotes, leyendo solo lo que cuelga de ellas.

Los datos: los estados de `test_estado_de_las_partidas.py` (una partida dentro de otra, unas fuera
de los lotes, una de varios conceptos que abraza a otra; el sintético trae la herramienta menor en
porcentaje) y uno con los muros y los firmes de cada edificio de importes distintos entre sí. En el
sintético, Edificio 1 = 20 (Muros 21, Cimentación 23), Edificio 2 = 10 (11, 13), Edificio 3 = 30
(31, 33); el Muro (22, 12, 32) es de $111.00 el m2 sin la bolsa y el Firme (24, 14, 34), de
$111.10."""

import re
from decimal import Decimal as D

import pytest

from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests import opus_sintetico
from presupuesto.tests.test_estado_de_las_partidas import _ESCENARIOS
from presupuesto.tests.utiles import (
    archivo_sintetico,
    partida_de_opus,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.consultas import Conteo, anotar_consultas, contar

pytestmark = pytest.mark.django_db


@pytest.fixture
def control():
    return crear_usuario("control")


# Las cantidades del muro y del firme de cada edificio, por el ID de Opus de su concepto.
_CANTIDADES = {22: D("40"), 12: D("30"), 32: D("50"), 24: D("120.004"), 14: D("90"), 34: D("100")}


def _distintas_una_dentro_y_otra_fuera(obra, control):
    """«Muros» y «Cimentación» elegidas en el Edificio 1, con sus réplicas; luego Opus cambia los
    muros y los firmes de cada edificio, mete «Muros» del 1 en su «Cimentación» (como
    `muros_dentro_de_la_cimentacion`) y sube la «Cimentación» del 2 arriba de los lotes (como
    `arriba_de_los_lotes`)."""
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 23)])
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        rid = renglon["RenglonDePresupuestoId"]
        if rid in _CANTIDADES:
            renglon.update(
                Cantidad=_CANTIDADES[rid], Total=_CANTIDADES[rid] * renglon["PrecioUnitario"]
            )
        if rid == 21:
            renglon.update(RenglonPadreId=23, Indice=2, Nivel=4)
        if rid == 22:
            renglon.update(Nivel=5)
        if rid == 13:
            renglon.update(RenglonPadreId=2, Indice=0, Nivel=1)
        if rid == 14:
            renglon.update(Nivel=2)
    total = sum(r["Total"] for r in renglones if r["RenglonDePresupuestoId"] in _CANTIDADES)
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": total}
    publicar_sintetico(obra, archivo_sintetico(renglones=renglones, proyecto=proyecto))
    return presupuesto


def test_los_de_cada_partida_sin_la_bolsa_y_sin_lo_de_la_que_contiene(control):
    presupuesto = _distintas_una_dentro_y_otra_fuera(crear_obra(), control)
    pks = {opus: partida_de_opus(opus).pk for opus in (21, 23, 11, 13, 31, 33)}
    leidas = vigente.partidas(presupuesto, solo=pks.values())  # con su lugar en el árbol

    del_fisico = vigente.importes_del_fisico(presupuesto, solo=leidas)

    assert del_fisico.entran == {
        pks[21]: D("4440.00"),  # 40 m2 × 111.00, dentro de la Cimentación del 1
        pks[23]: D("13332.4444"),  # 120.004 m2 × 111.10: solo el Firme
        pks[11]: D("3330.00"),
        pks[31]: D("5550.00"),
        pks[33]: D("11110.00"),
    }
    assert del_fisico.fuera_de_los_lotes == {pks[13]: D("9999.00")}  # 90 m2 × 111.10
    # Lo que ninguna partida cubre solo se sabe de todo el presupuesto: de unas, preguntarlo truena.
    for no_se_sabe in ("no_cubierto", "no_entra"):
        with pytest.raises(ValueError, match="de todo el presupuesto"):
            getattr(del_fisico, no_se_sabe)
    assert vigente.importes_del_fisico(presupuesto).no_cubierto == 0


_CON_DISTINTAS = {
    **{nombre: escenario for nombre, (escenario, _, _) in _ESCENARIOS.items()},
    "importes distintos, una dentro de otra y otra fuera": _distintas_una_dentro_y_otra_fuera,
}


def _recortada(completa, pks) -> tuple[dict, dict]:
    pks = set(pks)
    return (
        {pk: importe for pk, importe in completa.entran.items() if pk in pks},
        {pk: importe for pk, importe in completa.fuera_de_los_lotes.items() if pk in pks},
    )


@pytest.mark.parametrize("escenario", _CON_DISTINTAS.values(), ids=_CON_DISTINTAS)
def test_los_de_unas_partidas_son_los_de_todo_el_presupuesto_recortados(control, escenario):
    presupuesto = escenario(crear_obra(), control)
    vigentes = vigente.partidas(presupuesto)
    completa = vigente.importes_del_fisico(presupuesto)
    por_lote: dict[int | None, list] = {}
    for partida in vigentes:
        por_lote.setdefault(partida.lote_id, []).append(partida)
    # Control: hay más de un grupo, y entre todos están todas.
    assert len(por_lote) > 1
    assert set(completa.entran) | set(completa.fuera_de_los_lotes) == {p.pk for p in vigentes}

    grupos = [
        *por_lote.values(),
        *(posicion.partidas for posicion in vigente.posiciones(presupuesto)),
        *([p] for p in vigentes),
    ]
    for grupo in grupos:
        pks = [vigente.pk_de(p) for p in grupo]
        parcial = vigente.importes_del_fisico(presupuesto, solo=grupo)
        assert (parcial.entran, parcial.fuera_de_los_lotes) == _recortada(completa, pks), pks


def _lo_que_lee_la_posicion(control, edificios: int) -> tuple[int, int]:
    """Lo que lee pedir los importes de «Muro PB» en el primer y en el último edificio: cuántas
    consultas y cuántas filas trajeron."""
    obra = crear_obra(f"Con {edificios} edificios")
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=edificios)
    muros_pb = next(iter(vigente.posiciones(presupuesto))).partidas
    primera, ultima = muros_pb[0], muros_pb[-1]
    assert (primera.lote.nombre, ultima.lote.nombre) == (
        "Entrega de Edificio 1",
        f"Entrega de Edificio {edificios}",
    )

    with anotar_consultas() as consultas:
        del_fisico = vigente.importes_del_fisico(presupuesto, solo=[primera, ultima])

    assert contar(consultas) == Conteo(arboles=0, lecturas=0)
    # Control: respondió por las dos, con el importe de su m2 de muro sin la bolsa.
    assert del_fisico.entran == {primera.pk: D("111.00"), ultima.pk: D("111.00")}
    return len(consultas), sum(c.filas for c in consultas)


def test_unas_partidas_y_todas_las_vigentes_no_se_piden_juntas(control):
    """`vigentes` es la lectura de todas, para la respuesta de todo el presupuesto: con `solo`
    no tiene a qué responder, y no se ignora en silencio."""
    presupuesto = _distintas_una_dentro_y_otra_fuera(crear_obra(), control)
    vigentes = vigente.partidas(presupuesto)
    muros = [p for p in vigentes if p.pk == partida_de_opus(21).pk]

    with pytest.raises(TypeError, match="solo"):
        vigente.importes_del_fisico(presupuesto, solo=muros, vigentes=vigentes)
    # Control: cada uno por su lado sí responde.
    assert vigente.importes_del_fisico(presupuesto, solo=muros).entran == {muros[0].pk: D("4440")}
    assert len(vigente.importes_del_fisico(presupuesto, vigentes=vigentes).entran) == 5


def test_las_demas_que_ocupan_sus_tramos_se_buscan_con_una_subconsulta(control):
    """Las demás partidas que ocupan lo que cuelga de las pedidas se buscan por una subconsulta
    de los renglones de sus tramos, no con el id de cada renglón: en un presupuesto sin lotes
    serían casi todos los de la versión, uno por uno en el SQL."""
    presupuesto = _distintas_una_dentro_y_otra_fuera(crear_obra(), control)
    lote = partida_de_opus(21).lote_id
    del_lote = [p for p in vigente.partidas(presupuesto) if p.lote_id == lote]

    with anotar_consultas() as consultas:
        del_fisico = vigente.importes_del_fisico(presupuesto, solo=del_lote)

    de_partidas = [c.sql for c in consultas if 'FROM "presupuesto_partidadecontrol"' in c.sql]
    assert de_partidas  # control: sí buscó las demás
    assert [sql for sql in de_partidas if re.search(r'"renglon_id" IN \(\d', sql)] == []
    assert set(del_fisico.entran) == {p.pk for p in del_lote}  # control: respondió de las dos


def test_los_de_una_posicion_en_el_primer_y_el_ultimo_lote_no_leen_lo_de_en_medio(control):
    con_tres = _lo_que_lee_la_posicion(control, 3)
    con_seis = _lo_que_lee_la_posicion(control, 6)

    assert con_seis == con_tres

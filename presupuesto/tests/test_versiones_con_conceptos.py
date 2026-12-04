"""Versiones nuevas de un presupuesto con conceptos que son partida de control (ADR 0018, spec
#320): publicar sigue las reglas de siempre (ADR 0005)."""

import pytest

from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.publicacion import revisar, subir
from presupuesto.tests.utiles import (
    CIMBRA,
    CONCRETO,
    CURADO,
    MALLA,
    con_muros_de_conceptos,
    concepto_del_muro,
    muro,
    prototipo_de_muros,
    publicar_sintetico,
    renglon_de_opus,
)

pytestmark = pytest.mark.django_db

EDIFICIO = {n: f"Entrega de Edificio {n}" for n in (1, 2, 3)}


@pytest.fixture
def control():
    return crear_usuario("control")


def _elegir(control, presupuesto, *opus_ids):
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in opus_ids])


def _conceptos_del_n1(edificio=1):
    return [concepto_del_muro(edificio, 1, cual) for cual in (CIMBRA, MALLA, CONCRETO)]


def _pendientes(presupuesto):
    return [
        (c.lote.nombre if c.lote else None, c.nodo.opus_id)
        for c in partidas.pendientes(presupuesto).conceptos
    ]


def test_un_concepto_nuevo_bajo_un_muro_partido_queda_pendiente_y_bajo_un_muro_que_es_partida_no(
    control,
):
    # El «MURO N1» se parte en sus tres conceptos y el «MURO N2» es partida entera, en los tres
    # edificios. La versión nueva le agrega a los dos muros del Edificio 2 un cuarto concepto.
    obra = crear_obra()
    presupuesto = prototipo_de_muros(obra)
    _elegir(control, presupuesto, *_conceptos_del_n1(), muro(1, 2))
    assert _pendientes(presupuesto) == []
    nueva = con_muros_de_conceptos(con_curado_en=(2,))

    revision = revisar(subir(control, obra, "muros.presupuesto.json.gz", nueva), presupuesto)
    publicar_sintetico(obra, nueva)

    assert (revision.nuevos, revision.retirados) == (2, 0)
    # Solo el del muro partido queda sin partida; el del «MURO N2» entra a esa partida.
    assert _pendientes(presupuesto) == [(EDIFICIO[2], concepto_del_muro(2, 1, CURADO))]
    assert not partidas.pendientes(presupuesto).retiradas


def test_un_lote_nuevo_recibe_las_replicas_de_los_conceptos_de_la_rama_modelo_con_su_etiqueta(
    control,
):
    obra = crear_obra()
    presupuesto = prototipo_de_muros(obra, edificios=2)
    _elegir(control, presupuesto, *_conceptos_del_n1(), concepto_del_muro(1, 2, CONCRETO))
    cimbra = PartidaDeControl.objects.get(renglon__opus_id=concepto_del_muro(1, 1, CIMBRA))
    partidas.etiquetar(control, presupuesto, {cimbra: "N3"})  # no la propuesta

    publicar_sintetico(obra, con_muros_de_conceptos(3))  # gana el Edificio 3

    del_3 = [p for p in vigente.partidas(presupuesto) if p.lote.nombre == EDIFICIO[3]]
    assert [(p.renglon.opus_id, p.nombre, p.etiqueta, p.modelo.renglon.opus_id) for p in del_3] == [
        (
            concepto_del_muro(3, 1, CIMBRA),
            "MURO N1 › Cimbra de muro",
            "N3",
            concepto_del_muro(1, 1, CIMBRA),
        ),
        (
            concepto_del_muro(3, 1, MALLA),
            "MURO N1 › Malla electrosoldada en muro",
            "N1",
            concepto_del_muro(1, 1, MALLA),
        ),
        (
            concepto_del_muro(3, 1, CONCRETO),
            "MURO N1 › Concreto en muro",
            "N1",
            concepto_del_muro(1, 1, CONCRETO),
        ),
        (
            concepto_del_muro(3, 2, CONCRETO),
            "MURO N2 › Concreto en muro",
            "N2",
            concepto_del_muro(1, 2, CONCRETO),
        ),
    ]
    # Lo que la rama modelo no eligió queda sin partida en el lote nuevo, como en los demás.
    assert (EDIFICIO[3], concepto_del_muro(3, 2, CIMBRA)) in _pendientes(presupuesto)

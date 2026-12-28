"""El lote que vuelve (enmienda del 2026-11-04 al ADR 0011): una versión retira el lote de la rama
modelo, la rama pasa al sucesor y otra versión lo trae de vuelta con los mismos ID. La rama no
regresa: las partidas de ese lote, claves de su posición, quedan como réplicas, sin pendientes.

El escenario es `el_1_volvio`: tres edificios con «Muro PB» a «Muro N3», elegidos en el 1. Se
retira el 1 y lo sucede el 2, el primero del árbol entre los que empatan; luego vuelve el 1. El
control de cada negativa es `_clave_movida`, una clave que sí se movió."""

import re
from decimal import Decimal as D
from html import unescape

import pytest

from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from presupuesto import lotificacion, partidas, vigente
from presupuesto.models import ConceptoDeLaPartida, PartidaDeControl
from presupuesto.publicacion import revisar, subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.test_replica_fuera_de_los_lotes import _revisar_y_publicar
from presupuesto.tests.test_revision_de_la_rama_modelo import _en_una_obra, _pendientes_de
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    CT0_25X35,
    CT0_25X40,
    CT2_25X35,
    CT3_25X40,
    NIVELES_DE_CUATRO,
    administrador_que_publica,
    archivo_sintetico,
    cimentacion,
    con_cimentacion_y_losas,
    con_control_de_obra,
    con_edificios,
    concepto_de_la_cimentacion,
    de_cada_posicion,
    el_1_se_fue,
    el_1_volvio,
    etiqueta_y_nombre_corto,
    pantalla_de_partidas,
    partida_de_opus,
    prototipo_de_cimentacion_y_losas,
    prototipo_de_cuatro_niveles,
    publicacion_sintetica,
    publicar_sintetico,
    renglon_de_opus,
    usos_dobles,
)
from tests.elementos import elegida, elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def control():
    return crear_usuario("control")


def _ids(de_partidas) -> list[int]:
    return [p.renglon.opus_id for p in de_partidas]


def _partidas_pendientes(presupuesto) -> list[PartidaDeControl]:
    """Las partidas que «Por revisar» lista como pendientes, por cualquier causa: las que salieron
    de la rama modelo, las de ella que quedaron fuera de los lotes (#729), las demás que quedaron
    fuera, las que comparten lote con otra de su posición y las que llegaron con su lote a otro
    (#708)."""
    pendientes = partidas.pendientes(presupuesto)
    en_su_lote = (*pendientes.comparten_lote, *pendientes.llegaron_con_su_lote)
    return [
        *pendientes.fuera_de_la_rama_modelo,
        *pendientes.de_la_rama_sin_lote,
        *pendientes.fuera_de_los_lotes,
        *(f.partida for f in en_su_lote),
    ]


def _clave_movida(obra, control, quitadas=()):
    """Otro prototipo, de cuatro edificios: «Muro N1» (1020), clave y de la rama modelo, pasa al
    Edificio 3, sin las réplicas `quitadas`. Devuelve el presupuesto."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=4)
    for opus_id in quitadas:
        partidas.quitar(
            control, PartidaDeControl.objects.get(presupuesto=presupuesto, renglon__opus_id=opus_id)
        )
    publicar_sintetico(obra, con_edificios(4, movidos={1020: 3000}))
    return presupuesto


def test_tras_volver_sus_partidas_no_quedan_pendientes_y_una_clave_movida_si(control):
    presupuesto = el_1_volvio(crear_obra(), control)
    movida = _clave_movida(crear_obra("Otro prototipo"), control)

    pendientes = partidas.pendientes(presupuesto)

    assert pendientes.fuera_de_la_rama_modelo == []
    assert not pendientes
    assert vigente.pendientes(vigente.partidas(presupuesto)) == set()
    # Control: con la misma regla, la clave que sí se movió sale.
    assert _ids(partidas.pendientes(movida).fuera_de_la_rama_modelo) == [1020]


def test_la_rama_modelo_se_queda_en_el_sucesor_y_la_clave_que_volvio_es_una_replica(control):
    presupuesto = el_1_volvio(crear_obra(), control)

    la_rama = vigente.rama_modelo(presupuesto)

    assert la_rama.lote.renglon.opus_id == 2000
    assert _ids(la_rama.de_la_rama) == [2010, 2020, 2030, 2040]
    assert la_rama.es_replica(partida_de_opus(1020))
    assert la_rama.en_otro_lote == []
    # La posición es la misma: junta la clave que volvió y sus réplicas, y manda la del sucesor.
    posicion = vigente.posicion(partida_de_opus(1020))
    assert _ids(posicion.partidas) == [1020, 2020, 3020]
    assert posicion.clave == partida_de_opus(1020).pk
    assert posicion.manda == partida_de_opus(2020)


def test_lo_editado_en_el_sucesor_ya_esta_en_la_clave_al_publicar_la_version_que_la_trae(control):
    obra = crear_obra()
    presupuesto = el_1_se_fue(obra, control)
    partidas.etiquetar(control, presupuesto, {partida_de_opus(2020): "N7"})
    partidas.nombrar(control, presupuesto, {partida_de_opus(2020): "Muro siete"})
    # Retirada, conserva lo que tenía.
    assert etiqueta_y_nombre_corto(1020) == [("N1", "")]

    publicar_sintetico(obra, con_edificios(3))

    assert etiqueta_y_nombre_corto(1020, 2020, 3020) == [("N7", "Muro siete")] * 3
    # Control: la de otra posición, que nadie editó, sigue como estaba.
    assert etiqueta_y_nombre_corto(1030, 2030, 3030) == [("N2", "")] * 3


def test_lo_que_se_edita_despues_en_el_sucesor_le_llega_a_la_clave_que_volvio(control):
    presupuesto = el_1_volvio(crear_obra(), control)

    etiquetadas = partidas.etiquetar(control, presupuesto, {partida_de_opus(2030): "N8"})
    nombradas = partidas.nombrar(control, presupuesto, {partida_de_opus(2030): "Muro ocho"})

    assert etiqueta_y_nombre_corto(1030, 2030, 3030) == [("N8", "Muro ocho")] * 3
    assert sorted(_ids(etiquetadas)) == sorted(_ids(nombradas)) == [1030, 2030, 3030]
    # Control: otra posición no cambia.
    assert etiqueta_y_nombre_corto(1040, 2040) == [("N3", ""), ("N3", "")]


def test_editar_la_clave_que_volvio_se_rechaza_como_cualquier_replica(control):
    presupuesto = el_1_volvio(crear_obra(), control)
    volvio = partida_de_opus(1020)

    with pytest.raises(partidas.EtiquetaRechazada, match="se cambia en la rama modelo"):
        partidas.etiquetar(control, presupuesto, {volvio: "N9"})
    with pytest.raises(partidas.NombreRechazado, match="se cambia en la rama modelo"):
        partidas.nombrar(control, presupuesto, {volvio: "Muro nueve"})

    assert etiqueta_y_nombre_corto(1020) == [("N1", "")]
    # Control: donde manda, sí se edita.
    assert partidas.etiquetar(control, presupuesto, {partida_de_opus(2020): "N9"})


def test_quitar_la_clave_que_volvio_quita_solo_esa_y_la_clave_pasa_a_la_que_manda(control):
    presupuesto = el_1_volvio(crear_obra(), control)

    quitadas = partidas.quitar(control, partida_de_opus(1020))

    assert _ids(quitadas) == [1020]
    assert _ids(vigente.posicion(partida_de_opus(2020)).partidas) == [2020, 3020]
    assert vigente.posicion(partida_de_opus(3020)).clave == partida_de_opus(2020).pk
    # Lo que se edita donde manda le sigue llegando a la otra: la posición no se partió.
    partidas.etiquetar(control, presupuesto, {partida_de_opus(2020): "N7"})
    assert etiqueta_y_nombre_corto(3020) == [("N7", "")]


def test_quitar_la_que_manda_se_lleva_la_clave_que_volvio_como_una_replica_mas(control):
    presupuesto = el_1_volvio(crear_obra(), control)

    quitadas = partidas.quitar(control, partida_de_opus(2020))

    assert _ids(quitadas) == [1020, 2020, 3020]
    # El Edificio 1 no se queda con una posición suelta; las demás posiciones siguen enteras.
    assert "Muro N1" not in de_cada_posicion(presupuesto)
    assert de_cada_posicion(presupuesto)["Muro N2"] == [1030, 2030, 3030]


def test_quitar_la_que_manda_se_rechaza_si_la_clave_que_volvio_tiene_algo_cargado(control):
    presupuesto = el_1_volvio(crear_obra(), control)

    with usos_dobles("partidas", "avance") as cargadas:
        cargadas["avance"].add(partida_de_opus(1020).pk)
        with pytest.raises(partidas.QuitarRechazado, match="tiene avance"):
            partidas.quitar(control, partida_de_opus(2020))
        # Control: otra posición, sin nada cargado, sí se quita.
        partidas.quitar(control, partida_de_opus(2030))

    assert de_cada_posicion(presupuesto)["Muro N1"] == [1020, 2020, 3020]
    assert "Muro N2" not in de_cada_posicion(presupuesto)


def _de_varios_conceptos(edificio: int) -> PartidaDeControl:
    return PartidaDeControl.objects.get(agrupador__opus_id=cimentacion(edificio))


def _sus_conceptos(partida: PartidaDeControl) -> list[int]:
    return sorted(
        ConceptoDeLaPartida.objects.filter(partida=partida).values_list(
            "renglon__opus_id", flat=True
        )
    )


def _conceptos_en(presupuesto, edificio: int, *cuales: int) -> list:
    return [
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(edificio, cual)) for cual in cuales
    ]


def _contraligas_del_1_que_se_fue(obra, control):
    """Tres edificios con las contraligas de la cimentación del 1 juntas en la rama modelo y
    replicadas; una versión retira el 1 y lo sucede el 2. Devuelve el presupuesto."""
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=3)
    partidas.juntar(
        control, presupuesto, _conceptos_en(presupuesto, 1, *CONTRALIGAS), "Contraligas"
    )
    publicar_sintetico(obra, con_cimentacion_y_losas(3, sin_edificios=(1,)))
    return presupuesto


def test_cambiar_los_conceptos_donde_manda_los_lleva_a_la_clave_que_volvio_sin_crear_otra(control):
    obra = crear_obra()
    presupuesto = _contraligas_del_1_que_se_fue(obra, control)
    partidas.cambiar_conceptos(
        control, _de_varios_conceptos(2), _conceptos_en(presupuesto, 2, CT0_25X40, CT3_25X40)
    )

    publicar_sintetico(obra, con_cimentacion_y_losas(3))

    # Límite aceptado: la que vuelve conserva sus conceptos de antes hasta que se cambien.
    assert _sus_conceptos(_de_varios_conceptos(1)) == [
        concepto_de_la_cimentacion(1, c) for c in sorted(CONTRALIGAS)
    ]
    assert _partidas_pendientes(presupuesto) == []

    cambio = partidas.cambiar_conceptos(
        control, _de_varios_conceptos(2), _conceptos_en(presupuesto, 2, CT0_25X35, CT2_25X35)
    )

    # Una sola partida en el Edificio 1, con los que casan; `get` falla si hay otra.
    assert _sus_conceptos(_de_varios_conceptos(1)) == [
        concepto_de_la_cimentacion(1, c) for c in sorted((CT0_25X35, CT2_25X35))
    ]
    assert cambio.ya_ocupados == []
    assert _partidas_pendientes(presupuesto) == []
    # Control: la otra réplica también cambió.
    assert _sus_conceptos(_de_varios_conceptos(3)) == [
        concepto_de_la_cimentacion(3, c) for c in sorted((CT0_25X35, CT2_25X35))
    ]


def test_cambiar_a_conceptos_que_no_casan_en_el_lote_que_volvio_lo_quita_sin_partir_la_posicion(
    control,
):
    """El Edificio 1 vuelve sin la CT-2 ni la CT-3. El 4 no traía las CT-0, así que no tenía
    réplica y ahora casa: la suya nace con la clave nueva, no con la que se quitó."""
    obra = crear_obra()
    sin_ct0_en_el_4 = [concepto_de_la_cimentacion(4, c) for c in (CT0_25X40, CT0_25X35)]
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=4, sin_conceptos=sin_ct0_en_el_4)
    partidas.juntar(
        control, presupuesto, _conceptos_en(presupuesto, 1, CT0_25X40, CT0_25X35), "Contraligas"
    )
    publicar_sintetico(
        obra, con_cimentacion_y_losas(4, sin_edificios=(1,), sin_conceptos=sin_ct0_en_el_4)
    )
    publicar_sintetico(
        obra,
        con_cimentacion_y_losas(
            4,
            sin_conceptos=[
                *sin_ct0_en_el_4,
                *(concepto_de_la_cimentacion(1, c) for c in (CT2_25X35, CT3_25X40)),
            ],
        ),
    )
    del_2 = _de_varios_conceptos(2)

    cambio = partidas.cambiar_conceptos(
        control, del_2, _conceptos_en(presupuesto, 2, CT2_25X35, CT3_25X40)
    )

    assert [(lote.renglon.opus_id, p.pk) for lote, p in cambio.sin_casar] == [(1000, del_2.pk)]
    assert not PartidaDeControl.objects.filter(agrupador__opus_id=cimentacion(1)).exists()
    # La clave pasó a la que manda y las demás la llevan, también la nueva del 4: sigue una sola.
    posicion = vigente.posicion(_de_varios_conceptos(2))
    assert posicion.clave == del_2.pk
    assert [p.lote.renglon.opus_id for p in posicion.partidas] == [2000, 3000, 4000]
    assert _sus_conceptos(_de_varios_conceptos(4)) == [
        concepto_de_la_cimentacion(4, c) for c in sorted((CT2_25X35, CT3_25X40))
    ]


@pytest.mark.parametrize(
    "quitadas", [(), (3020,)], ids=["a un lote con su réplica", "a un lote sin su réplica"]
)
def test_una_clave_movida_de_verdad_sigue_pendiente(control, quitadas):
    presupuesto = _clave_movida(crear_obra(), control, quitadas)
    movida = partida_de_opus(1020)
    la_rama = vigente.rama_modelo(presupuesto)

    assert la_rama.lote.renglon.opus_id == 1000
    assert la_rama.manda(movida)
    assert partidas.pendientes(presupuesto).fuera_de_la_rama_modelo == [movida]
    assert vigente.pendientes(vigente.partidas(presupuesto)) == {movida.pk}


def test_la_clave_que_vuelve_al_lote_de_otra_de_su_posicion_sigue_pendiente_y_no_toma_lo_editado(
    control,
):
    """Vuelve el 1 sin «Muro N1», que pasa al 3, que ya tiene el suyo: no manda, porque manda el 2,
    pero comparte lote. Ahí se movió de verdad. Control: las demás del 1 sí quedan de réplica."""
    obra = crear_obra()
    presupuesto = el_1_se_fue(obra, control)
    for opus_id, etiqueta in ((2010, "N6"), (2020, "N7")):
        partidas.etiquetar(control, presupuesto, {partida_de_opus(opus_id): etiqueta})

    publicar_sintetico(obra, con_edificios(3, movidos={1020: 3000}))

    la_rama = vigente.rama_modelo(presupuesto)
    assert not la_rama.manda(partida_de_opus(1020))
    assert partidas.pendientes(presupuesto).fuera_de_la_rama_modelo == [partida_de_opus(1020)]
    assert etiqueta_y_nombre_corto(1020, 1010) == [("N1", ""), ("N6", "")]


def _la_clave_entro_al_sucesor(obra, control):
    """`el_1_se_fue` con «Muro N1» editado en el 2, el sucesor (N7, «Muro siete»), tras una versión
    que trae de vuelta el 1 sin su «Muro N1» (1020), la clave, que pasa al final del 2: al lote de
    la rama modelo, que ya tiene el suyo. Devuelve el presupuesto."""
    presupuesto = el_1_se_fue(obra, control)
    partidas.etiquetar(control, presupuesto, {partida_de_opus(2020): "N7"})
    partidas.nombrar(control, presupuesto, {partida_de_opus(2020): "Muro siete"})
    publicar_sintetico(obra, con_edificios(3, movidos={1020: 2000}))
    return presupuesto


def test_la_clave_que_vuelve_al_lote_de_la_rama_modelo_queda_pendiente_y_manda_la_del_sucesor(
    control,
):
    """La gemela de la de arriba, con el 2, la rama modelo, en lugar del 3: la clave comparte lote
    con la del sucesor, así que se movió de verdad. Control: las demás del 1 quedan de réplica."""
    presupuesto = _la_clave_entro_al_sucesor(crear_obra(), control)
    entro = partida_de_opus(1020)

    la_rama = vigente.rama_modelo(presupuesto)

    assert la_rama.lote.renglon.opus_id == 2000
    assert entro.lote == la_rama.lote
    assert not la_rama.manda(entro)
    assert la_rama.manda(partida_de_opus(2020))
    # Comparte el lote de la rama modelo con la del sucesor (#708).
    pendientes = partidas.pendientes(presupuesto)
    assert [f.partida for f in pendientes.comparten_lote] == [entro]
    assert pendientes.fuera_de_la_rama_modelo == []
    assert vigente.pendientes(vigente.partidas(presupuesto)) == {entro.pk}
    # La posición se nombra por la que manda; la clave se queda con lo que tenía.
    assert vigente.posicion(entro).nombre == "Muro siete"
    assert etiqueta_y_nombre_corto(1020, 2020, 3020) == [("N1", "")] + [("N7", "Muro siete")] * 2
    # Control: una posición sin clave movida sigue sin pendiente, y se edita en el sucesor.
    assert la_rama.manda(partida_de_opus(2030))
    assert not la_rama.manda(partida_de_opus(1030))


def test_la_clave_que_entra_a_la_rama_modelo_antes_que_la_del_sucesor_tampoco_manda(control):
    """`_la_clave_entro_al_sucesor`, pero «Muro N1» (1020) llega al 2 antes que el suyo: el 1 lo
    trae primero y los dos pasan al final del 2. Manda la del sucesor aunque la clave vaya antes en
    el árbol. Control: la clave sí va antes."""
    obra = crear_obra()
    presupuesto = el_1_se_fue(obra, control)
    publicar_sintetico(
        obra,
        con_edificios(3, formas={1: ("N1", "PB", "N2", "N3")}, movidos={1020: 2000, 2020: 2000}),
    )
    entro = partida_de_opus(1020)

    la_rama = vigente.rama_modelo(presupuesto)

    assert la_rama.lote.renglon.opus_id == 2000
    del_lote = [p for p in la_rama.vigentes if p.lote_id == la_rama.lote.pk]
    assert _ids(del_lote).index(1020) < _ids(del_lote).index(2020)
    assert la_rama.manda(partida_de_opus(2020))
    assert not la_rama.manda(entro)
    assert vigente.pendientes(vigente.partidas(presupuesto)) == {entro.pk}


def test_la_clave_que_no_se_movio_queda_pendiente_si_una_version_mete_una_replica_a_su_lote(
    control,
):
    """Decisión del 10 nov 2026: la versión pasa «Muro N1» del 2 (2020) al 1, la rama modelo, que
    tiene la clave (1020), que no se movió. Comparten lote y ningún dato dice cuál se movió: la
    clave queda pendiente y manda la otra; control de obra resuelve. Control: la clave va antes en
    el árbol, y las demás posiciones siguen sin pendiente."""
    obra = crear_obra()
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)

    publicar_sintetico(obra, con_edificios(3, movidos={2020: 1000}))

    la_rama = vigente.rama_modelo(presupuesto)
    assert la_rama.lote.renglon.opus_id == 1000
    del_lote = [p for p in la_rama.vigentes if p.lote_id == la_rama.lote.pk]
    assert _ids(del_lote).index(1020) < _ids(del_lote).index(2020)
    assert la_rama.manda(partida_de_opus(2020))
    assert vigente.pendientes(vigente.partidas(presupuesto)) == {partida_de_opus(1020).pk}
    assert la_rama.manda(partida_de_opus(1030))


def test_quitar_la_clave_que_entro_a_la_rama_modelo_quita_solo_esa_como_otra_clave_movida(control):
    presupuesto = _la_clave_entro_al_sucesor(crear_obra(), control)

    quitadas = partidas.quitar(control, partida_de_opus(1020))

    assert _ids(quitadas) == [1020]
    assert _partidas_pendientes(presupuesto) == []
    assert _ids(vigente.posicion(partida_de_opus(2020)).partidas) == [2020, 3020]
    assert vigente.posicion(partida_de_opus(3020)).clave == partida_de_opus(2020).pk
    assert etiqueta_y_nombre_corto(2020, 3020) == [("N7", "Muro siete")] * 2


def test_la_clave_que_queda_fuera_de_los_lotes_no_es_una_replica_y_sigue_pendiente(control):
    """El Edificio 3, la rama modelo, se retira y su «Muros» sube a «Presupuesto», fuera de los
    lotes: tampoco manda ni comparte lote, pero no está en ninguno. Control: lo sucede el 1."""
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (31, 33)])
    renglones = [
        r for r in opus_sintetico.renglones() if r["RenglonDePresupuestoId"] not in (30, 33, 34)
    ]
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] == 31:
            renglon.update(RenglonPadreId=2, Indice=0, Nivel=1)
        if renglon["RenglonDePresupuestoId"] == 32:
            renglon.update(Nivel=2)
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": D("40329.60")}

    publicar_sintetico(obra, archivo_sintetico(renglones=renglones, proyecto=proyecto))

    la_rama = vigente.rama_modelo(presupuesto)
    assert la_rama.lote.renglon.opus_id == 20
    assert partida_de_opus(31).lote is None
    assert not la_rama.manda(partida_de_opus(31))
    # No manda: queda entre las que quedaron fuera de los lotes, que se quitan solas (#729).
    pendientes = partidas.pendientes(presupuesto)
    assert pendientes.fuera_de_los_lotes == [partida_de_opus(31)]
    assert pendientes.fuera_de_la_rama_modelo == pendientes.de_la_rama_sin_lote == []


def test_limite_aceptado_la_posicion_sin_partida_en_el_sucesor_sigue_pendiente_si_su_clave_vuelve(
    control,
):
    """Al 2, el sucesor, le falta «Muro N3», y al 3, «Muro PB»: empatan a tres y lo sucede el 2. En
    esa posición, ninguna manda en la rama modelo: la clave que vuelve manda, como una que se movió,
    y ningún dato las distingue. Queda pendiente (enmienda del 2026-11-04 al ADR 0011). Control: las
    que tienen partida en el sucesor quedan de réplica."""
    obra = crear_obra()
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    for opus_id in (2040, 3010):
        partidas.quitar(control, partida_de_opus(opus_id))
    publicar_sintetico(obra, con_edificios(3, sin=(1,)))
    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 2000
    assert vigente.rama_modelo(presupuesto).manda(partida_de_opus(3040))

    publicar_sintetico(obra, con_edificios(3))

    la_rama = vigente.rama_modelo(presupuesto)
    assert la_rama.lote.renglon.opus_id == 2000
    assert la_rama.manda(partida_de_opus(1040))
    assert partidas.pendientes(presupuesto).fuera_de_la_rama_modelo == [partida_de_opus(1040)]
    assert vigente.pendientes(vigente.partidas(presupuesto)) == {partida_de_opus(1040).pk}


@pytest.mark.parametrize(
    "quitadas",
    [(2040, 3010), (1020, 1030, 1040)],
    ids=["contando de menos nombraría otro sucesor", "contando de menos no nombraría ninguno"],
)
def test_la_revision_y_la_publicacion_nombran_al_mismo_sucesor_si_un_agrupador_sube_a_lote(
    control, quitadas
):
    """El Edificio 1 se retira y su «Muro PB» (1010), de la rama modelo, sube al nivel de los lotes.
    Con su lote ya creado, en la versión que se va cuenta como un lote retirado y su posición deja
    de contar para elegir: el 2 y el 3 ya no empatarían a tres (ganaría el 3), o ninguno tendría
    réplicas de la rama, que solo tiene esa posición."""
    obra = crear_obra()
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    for opus_id in quitadas:
        partidas.quitar(control, partida_de_opus(opus_id))
    contenido = con_edificios(3, sin=(1,), suben=(1010,))
    archivo = subir(crear_administrador(), obra, "sube-a-lote.json.gz", contenido)

    revision = revisar(archivo, presupuesto)
    publicada = publicacion_sintetica(obra, contenido)

    assert revision.sucesion.pasa_a.renglon.opus_id == 2000
    assert publicada.replica.sucesion.pasa_a.renglon.opus_id == 2000
    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 2000
    # El agrupador sí se hizo lote.
    assert [lote.renglon.opus_id for lote in vigente.lotes(presupuesto)] == [2000, 3000, 1010]


def test_en_la_pantalla_el_lote_que_volvio_no_sale_pendiente_y_sus_filas_son_de_replica(client):
    presupuesto, lotes = con_control_de_obra(client, el_1_volvio)
    volvio = partida_de_opus(1020)

    rama_modelo = client.get(pantalla_de_partidas(presupuesto)).text
    del_lote_1 = client.get(pantalla_de_partidas(presupuesto, lotes[1000])).text

    for lista in (
        "[data-fuera-de-la-rama-modelo]",
        "[data-de-la-rama-sin-lote]",
        "[data-fuera-de-los-lotes]",
        "[data-comparten-lote]",
        "[data-llegaron-con-su-lote]",
    ):
        assert elementos(rama_modelo, lista) == []
    assert "Rama modelo: Entrega de Edificio 2" in elemento(rama_modelo, "[data-rama]")
    renglon = elemento(del_lote_1, f"[data-opcion={renglon_de_opus(presupuesto, 1020).pk}]")
    assert f'name="etiqueta-partida-{volvio.pk}"' not in renglon
    assert f'name="nombre-partida-{volvio.pk}"' not in renglon
    assert "se cambia en la rama modelo" in renglon
    # Control: donde manda, la misma posición lleva sus campos.
    manda = partida_de_opus(2020)
    renglon = elemento(rama_modelo, f"[data-opcion={renglon_de_opus(presupuesto, 2020).pk}]")
    assert f'name="etiqueta-partida-{manda.pk}"' in renglon
    assert f'name="nombre-partida-{manda.pk}"' in renglon


def test_en_la_pantalla_la_clave_movida_de_verdad_si_sale_pendiente(client):
    """El control de pantalla de la de arriba: la misma sección, con la clave que se movió."""
    presupuesto, _ = con_control_de_obra(client, _clave_movida)

    html = client.get(pantalla_de_partidas(presupuesto)).text

    (fila,) = elementos(elemento(html, "[data-fuera-de-la-rama-modelo]"), "[data-partida]")
    assert f'data-partida="{partida_de_opus(1020).pk}"' in fila
    assert "Muro N1" in fila


def _lo_que_envia_sin_tocar(formulario: str) -> dict[str, str]:
    """Lo que el navegador manda al guardar el formulario sin tocar nada: cada `<select>` con su
    opción elegida y cada campo de texto con su valor; las casillas, sin marcar, no van."""
    datos = {
        nombre: elegida(select)
        for nombre, select in re.findall(
            r'<select name="([^"]+)"[^>]*>(.*?)</select>', formulario, re.S
        )
    }
    campos = re.findall(r'<input type="text" name="([^"]+)" value="([^"]*)"', formulario)
    datos |= {nombre: unescape(valor) for nombre, valor in campos}
    return datos


def test_en_la_pantalla_la_clave_que_entro_a_la_rama_modelo_sale_pendiente_y_guardar_no_la_copia(
    client,
):
    presupuesto, _ = con_control_de_obra(client, _la_clave_entro_al_sucesor)
    entro, manda = partida_de_opus(1020), partida_de_opus(2020)
    url = pantalla_de_partidas(presupuesto)

    html = client.get(url).text

    (fila,) = elementos(elemento(html, "[data-comparten-lote]"), "[data-partida]")
    assert f'data-partida="{entro.pk}"' in fila
    assert "Rama modelo: Entrega de Edificio 2" in elemento(html, "[data-rama]")
    # En la rama modelo, la posición se edita una vez: en la del sucesor.
    formulario = elemento(html, "[data-formulario-de-la-rama]")
    datos = _lo_que_envia_sin_tocar(formulario)
    de_la_posicion = {
        nombre for nombre in datos for p in (entro, manda) if nombre.endswith(f"-partida-{p.pk}")
    }
    assert de_la_posicion == {f"etiqueta-partida-{manda.pk}", f"nombre-partida-{manda.pk}"}
    assert (datos[f"etiqueta-partida-{manda.pk}"], datos[f"nombre-partida-{manda.pk}"]) == (
        "N7",
        "Muro siete",
    )

    respuesta = client.post(url, datos, follow=True)

    assert etiqueta_y_nombre_corto(2020, 3020) == [("N7", "Muro siete")] * 2
    assert mensajes(respuesta.text) == [
        "Marca al menos un agrupador o un concepto, o cambia una etiqueta o un nombre corto."
    ]


# Lo que se elige en la rama modelo mientras un lote está retirado le llega cuando vuelve.

CON_ESCALERA = (*NIVELES_DE_CUATRO, "Escalera")


def _la_escalera_elegida_sin_el_5(obra, control):
    """Cinco edificios, cada uno con su «Escalera» (el renglón 1000·n + 50), y los cuatro muros del
    1, la rama modelo, con sus réplicas. La versión 2 retira el 5 y control de obra elige entonces
    la «Escalera», con su nombre corto. Devuelve el presupuesto."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=5, niveles=CON_ESCALERA)
    publicar_sintetico(obra, con_edificios(5, sin=(5,), niveles=CON_ESCALERA))
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 1050)])
    partidas.nombrar(control, presupuesto, {partida_de_opus(1050): "Escalera de servicio"})
    return presupuesto


def test_el_lote_que_vuelve_recibe_la_partida_elegida_mientras_no_estaba(control):
    obra = crear_obra()
    presupuesto = _la_escalera_elegida_sin_el_5(obra, control)
    los_muros = [partida_de_opus(5000 + 10 * i).pk for i in (1, 2, 3, 4)]

    publicada = publicacion_sintetica(obra, con_edificios(5, niveles=CON_ESCALERA))

    posicion = vigente.posicion(partida_de_opus(1050))
    assert _ids(posicion.partidas) == [1050, 2050, 3050, 4050, 5050]
    assert posicion.manda == partida_de_opus(1050)
    assert etiqueta_y_nombre_corto(5050) == [("", "Escalera de servicio")]
    assert not partidas.pendientes(presupuesto)
    # Los muros, que ya tenía, son los mismos, y no se avisa de ellos como si no cupieran.
    assert [partida_de_opus(5000 + 10 * i).pk for i in (1, 2, 3, 4)] == los_muros
    assert _ids(publicada.replica.creadas) == [5050]
    assert (publicada.replica.sin_casar, publicada.replica.ya_ocupados) == ([], [])


def test_en_el_lote_que_vuelve_no_nace_la_de_una_posicion_que_no_casa_y_se_avisa(control):
    """Vuelve sin su «Escalera»: nada que ocupar ahí, como en un lote nuevo que no la trae."""
    obra = crear_obra()
    _la_escalera_elegida_sin_el_5(obra, control)

    publicada = publicacion_sintetica(
        obra, con_edificios(5, niveles=CON_ESCALERA, formas={5: NIVELES_DE_CUATRO})
    )

    assert publicada.replica.creadas == []
    assert [(lote.nombre, p.renglon.opus_id) for lote, p in publicada.replica.sin_casar] == [
        ("Entrega de Edificio 5", 1050)
    ]


def test_la_revision_cuenta_la_replica_que_nacera_en_el_lote_que_vuelve(control):
    """Con dos edificios, la «Escalera» se elige cuando el 2 no está: es la única de su posición.
    El archivo que trae el 2 de vuelta le da otra, y la revisión ya la cuenta."""
    obra = crear_obra()
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=2, niveles=CON_ESCALERA)
    publicar_sintetico(obra, con_edificios(2, sin=(2,), niveles=CON_ESCALERA))
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 1050)])

    def con_otra(contenido) -> bool:
        archivo = subir(administrador_que_publica(), obra, "version.json.gz", contenido)
        arbol = revisar(archivo, presupuesto, con_avisos=False).arbol_para_los_avisos
        vuelven = lotificacion.que_vuelven(presupuesto, arbol)
        al_publicar = partidas.pendientes_al_publicar(presupuesto, arbol, None, vuelven)
        return al_publicar.con_otra_de_su_posicion(partida_de_opus(1050))

    assert con_otra(con_edificios(2, niveles=CON_ESCALERA))
    # Control: si el archivo no lo trae de vuelta, sigue siendo la única.
    assert not con_otra(con_edificios(2, sin=(2,), niveles=CON_ESCALERA))


def _muro_n3_en_su_propio_lote(obra, control):
    """Los Edificios 1, la rama modelo, y 2, sin «Muro N3»; el 3, con el suyo, y otro «Muro N3»
    (4040) que es un lote él solo. La versión 2 retira el 3 y control de obra elige entonces el
    4040, la única partida de su posición. Devuelve el presupuesto."""
    presupuesto = publicar_sintetico(
        obra, _con_el_muro_n3_suelto(sin=(4,)), nivel_de_lotificacion=2
    ).presupuesto
    de_la_rama = [renglon_de_opus(presupuesto, i) for i in (1010, 1020, 1030)]
    partidas.elegir(control, presupuesto, de_la_rama)
    publicar_sintetico(obra, _con_el_muro_n3_suelto(sin=(3, 4)))
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 4040)])
    return presupuesto


def _con_el_muro_n3_suelto(*, sin: tuple[int, ...], **opciones) -> bytes:
    sin_n3 = ("PB", "N1", "N2")
    return con_edificios(4, sin=sin, formas={1: sin_n3, 2: sin_n3}, suben=(4040,), **opciones)


@pytest.mark.parametrize("vuelve", [True, False], ids=["vuelve el 3", "control: el 3 no vuelve"])
def test_la_pantalla_de_la_revision_cuenta_la_replica_que_nacera_en_el_lote_que_vuelve(
    client, vuelve
):
    """El archivo mete el 4040 con su lote en el Edificio 1. Si además trae de vuelta el 3, ahí nace
    una réplica suya: su posición tiene otra partida, así que el que llegó con su lote queda
    pendiente, y la revisión lo anuncia antes de publicar. Si el 3 no vuelve, sigue siendo el único
    y no queda pendiente."""
    presupuesto = _en_una_obra(_muro_n3_en_su_propio_lote)
    llega = partida_de_opus(4040)

    revision = _revisar_y_publicar(
        client,
        presupuesto,
        _con_el_muro_n3_suelto(sin=(4,) if vuelve else (3, 4), movidos={4040: 1000}),
    )

    al_llegar = elementos(revision, "[data-pendientes-al-llegar-con-su-lote]")
    anunciados = [texto(p) for s in al_llegar for p in elementos(s, "[data-partida]")]
    assert anunciados == (["Muro N3 · de Muro N3 a Entrega de Edificio 1"] if vuelve else [])
    # Lo anunciado es lo que «Por revisar» lista después de publicar.
    assert _pendientes_de(client, presupuesto) == ({llega.pk} if vuelve else set())
    assert _ids(vigente.posicion(llega).partidas) == ([4040, 3040] if vuelve else [4040])
    assert "La versión nueva queda vigente al publicarla." in texto(revision)


def test_el_lote_que_vuelve_puede_suceder_a_la_rama_modelo(control):
    """No es un lote nuevo: la versión que lo trae retira el 1, y el 3 es el de más réplicas."""
    obra = crear_obra()
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    partidas.quitar(control, partida_de_opus(2010))
    publicar_sintetico(obra, con_edificios(3, sin=(3,)))

    publicar_sintetico(obra, con_edificios(3, sin=(1,)))

    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 3000

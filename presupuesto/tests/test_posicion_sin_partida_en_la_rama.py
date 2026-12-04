"""Ninguna posición se queda sin dónde editarse (enmienda del 2026-11-03 al ADR 0011, #395): sin
partida en la rama modelo, se edita en su réplica del primer lote del árbol que la tenga. Las
partidas que una versión mueve con su lote quedan pendientes, y quitar una quita solo esa.

El escenario principal es `sucesor_sin_muro_n3`: cinco edificios, el 1 rehecho y el 3 de sucesor,
sin «Muro N3». Ese muro está en el 2, el primero que lo tiene y el de menos réplicas, y en el 4 y
el 5, que tienen más."""

from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from presupuesto import partidas, vigente, viviendas
from presupuesto.models import PartidaDeControl
from presupuesto.publicacion import revisar, subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    CT0_25X40,
    CT3_25X40,
    EXCAVACION,
    archivo_sintetico,
    cimentacion,
    con_cimentacion_y_losas,
    con_control_de_obra,
    con_edificios,
    con_el_firme_en_su_edificio,
    concepto_de_la_cimentacion,
    de_cada_posicion,
    edificio_1_rehecho,
    edificio_3_dentro_del_1,
    etiqueta_y_nombre_corto,
    losa,
    modificado_en_opus,
    muros_del_edificio_1_al_2,
    pantalla_de_partidas,
    partida_de_opus,
    prototipo_con_menos_replicas_en_el_2,
    prototipo_con_replicas_salteadas,
    prototipo_de_cimentacion_y_losas,
    prototipo_de_cuatro_niveles,
    publicacion_sintetica,
    publicar_sintetico,
    rama_modelo_dentro_del_1,
    rama_modelo_rehecha,
    renglon_de_opus,
    sucesor_sin_muro_n3,
    usos_dobles,
)
from tests.elementos import elemento, elementos, mensajes

pytestmark = pytest.mark.django_db


@pytest.fixture
def control():
    return crear_usuario("control")


def _ids(de_partidas) -> list[int]:
    return [p.renglon.opus_id for p in de_partidas]


def _de_cada_lista(presupuesto) -> dict[str, list[int]]:
    """Las partidas que «Por revisar» lista como pendientes, por ID de Opus, en cada lista que trae
    alguna: las que salieron de la rama modelo, las que quedaron fuera de los lotes, las que
    comparten lote con otra de su posición y las que llegaron con su lote a otro (#708)."""
    pendientes = partidas.pendientes(presupuesto)
    listas = {
        "salieron": pendientes.fuera_de_la_rama_modelo,
        "de la rama, sin lote": pendientes.de_la_rama_sin_lote,
        "fuera": pendientes.fuera_de_los_lotes,
        "comparten": [f.partida for f in pendientes.comparten_lote],
        "llegaron": [f.partida for f in pendientes.llegaron_con_su_lote],
    }
    return {lista: _ids(suyas) for lista, suyas in listas.items() if suyas}


def test_sin_partida_en_el_sucesor_se_edita_en_el_primer_lote_que_la_tiene_y_va_a_sus_replicas(
    control,
):
    presupuesto = sucesor_sin_muro_n3(crear_obra(), control)
    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 3000

    cambiadas = partidas.etiquetar(control, presupuesto, {partida_de_opus(2040): "N5"})
    nombradas = partidas.nombrar(control, presupuesto, {partida_de_opus(2040): "Muro tres"})

    assert etiqueta_y_nombre_corto(2040, 4040, 5040) == [("N5", "Muro tres")] * 3
    assert len(cambiadas) == len(nombradas) == 3
    # Otra posición no cambia, ni la clave retirada, que conserva lo que tenía.
    assert etiqueta_y_nombre_corto(3030, 1040) == [("N2", ""), ("N3", "")]


@pytest.mark.parametrize("renglon", [4040, 5040], ids=["en el 4", "en el 5"])
def test_en_los_demas_lotes_esa_posicion_es_replica_aunque_tengan_mas_replicas(control, renglon):
    presupuesto = sucesor_sin_muro_n3(crear_obra(), control)

    with pytest.raises(partidas.EtiquetaRechazada, match="se cambia en «Entrega de Edificio 2»"):
        partidas.etiquetar(control, presupuesto, {partida_de_opus(renglon): "N5"})
    with pytest.raises(partidas.NombreRechazado, match="se cambia en «Entrega de Edificio 2»"):
        partidas.nombrar(control, presupuesto, {partida_de_opus(renglon): "Muro tres"})

    assert etiqueta_y_nombre_corto(2040, renglon) == [("N3", ""), ("N3", "")]


def test_esa_partida_no_se_replica_en_el_lote_nuevo_y_sus_renglones_quedan_sin_partida(control):
    presupuesto = sucesor_sin_muro_n3(crear_obra(), control)

    assert de_cada_posicion(presupuesto)["Muro N3"] == [2040, 4040, 5040]
    # Control: lo que el sucesor sí tiene llegó al lote nuevo.
    assert de_cada_posicion(presupuesto)["Muro N2"] == [51030, 2030, 3030, 4030, 5030]
    sin_partida = sorted(c.nodo.opus_id for c in partidas.pendientes(presupuesto).conceptos)
    # El de «Muro N3» del lote nuevo y los de las réplicas que se quitaron.
    assert sin_partida == [2011, 2021, 3041, 4011, 5021, 51041]


def test_pendientes_senala_la_posicion_con_la_liga_a_la_rama_del_lote_donde_se_edita(control):
    presupuesto = sucesor_sin_muro_n3(crear_obra(), control)
    del_2 = partida_de_opus(2040)

    pendientes = partidas.pendientes(presupuesto)

    (senalada,) = pendientes.sin_partida_en_la_rama
    assert senalada.partida == del_2
    renglon = renglon_de_opus(presupuesto, 2040)
    assert senalada.enlace == (
        reverse("presupuesto:partidas", args=[presupuesto.pk])
        + f"?lote={del_2.lote_id}#rama-agrupador-{renglon.pk}"
    )
    # No es que haya salido de la rama modelo: esa detiene la captura de su avance.
    assert pendientes.fuera_de_la_rama_modelo == []
    assert vigente.pendientes(vigente.partidas(presupuesto)) == set()


def test_la_rama_de_siempre_que_pierde_una_partida_la_edita_en_el_primer_lote_que_la_tiene(control):
    """El Edificio 3 es la rama modelo y una versión le quita «Muros»: se edita en el Edificio 1,
    el primero del árbol. Antes, sus réplicas quedaban congeladas."""
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (31, 33)])

    publicar_sintetico(obra, modificado_en_opus())

    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 30
    partidas.etiquetar(control, presupuesto, {partida_de_opus(21): "N5"})
    assert etiqueta_y_nombre_corto(21, 11) == [("N5", ""), ("N5", "")]
    with pytest.raises(partidas.EtiquetaRechazada, match="se cambia en «Entrega de Edificio 1»"):
        partidas.etiquetar(control, presupuesto, {partida_de_opus(11): "N6"})
    pendientes = partidas.pendientes(presupuesto)
    assert [s.partida.renglon.opus_id for s in pendientes.sin_partida_en_la_rama] == [21]
    assert [p.renglon.opus_id for p in pendientes.retiradas] == [31]
    # Control: lo que la rama modelo conserva se sigue editando en ella.
    assert vigente.rama_modelo(presupuesto).manda(partida_de_opus(33))
    assert not vigente.rama_modelo(presupuesto).manda(partida_de_opus(23))


def test_el_primer_lote_que_la_tiene_no_es_una_replica_que_quedo_fuera_de_los_lotes(control):
    """La rama modelo (el 3) pierde «Muros» y la del Edificio 1 sube a «Presupuesto», fuera de los
    lotes y antes de todos: ninguna rama la muestra, así que se edita en la del 2."""
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 31)])
    renglones = [
        r for r in opus_sintetico.renglones() if r["RenglonDePresupuestoId"] not in (31, 32)
    ]
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] == 21:
            renglon.update(RenglonPadreId=2, Indice=0, Nivel=1)
        if renglon["RenglonDePresupuestoId"] == 22:
            renglon.update(Nivel=2)
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": D("49154.40")}

    publicar_sintetico(obra, archivo_sintetico(renglones=renglones, proyecto=proyecto))

    assert partida_de_opus(21).lote is None
    la_rama = vigente.rama_modelo(presupuesto)
    assert la_rama.manda(partida_de_opus(11))
    assert not la_rama.manda(partida_de_opus(21))
    # La posición sale por lotes, aunque la primera del árbol ya no tenga lote.
    posicion = vigente.posicion(partida_de_opus(11))
    assert _ids(posicion.partidas) == [21, 11]
    assert posicion.con_lotes
    assert _ids(s.partida for s in partidas.pendientes(presupuesto).sin_partida_en_la_rama) == [11]


def test_una_version_que_saca_sola_una_partida_de_la_rama_modelo_sigue_como_antes(control):
    """«Muros» del Edificio 1 pasa sola al 2: se sigue editando ella, sale en «salió de la rama
    modelo» y quitarla quita su posición. No es una posición sin partida en la rama modelo."""
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 21)])

    publicar_sintetico(obra, muros_del_edificio_1_al_2())

    assert vigente.rama_modelo(presupuesto).manda(partida_de_opus(21))
    pendientes = partidas.pendientes(presupuesto)
    assert pendientes.fuera_de_la_rama_modelo == [partida_de_opus(21)]
    assert pendientes.sin_partida_en_la_rama == []
    quitadas = partidas.quitar(control, partida_de_opus(21))
    assert sorted(p.renglon.opus_id for p in quitadas) == [11, 21, 31]


def test_los_niveles_cuentan_la_posicion_que_se_edita_en_otro_lote_en_su_orden_dentro_del_lote(
    control,
):
    """«Muro N3» se edita en el Edificio 2, antes del sucesor: en el orden del árbol completo
    saldría primero."""
    presupuesto = sucesor_sin_muro_n3(crear_obra(), control)

    assert vigente.etiquetas(presupuesto) == ["PB", "N1", "N2", "N3"]


def test_los_niveles_no_mandan_al_final_la_posicion_que_se_edita_en_otro_lote(control):
    """Sin «Muro PB» en el sucesor (el 3), se edita en el 2: poner al final las que se editan en
    otro lote daría N1, N2, N3, PB. El 4 también la tiene, y empata con el 3."""
    obra = crear_obra()
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=4)
    for opus_id in (2020, 2030, 3010, 4020):
        partidas.quitar(control, partida_de_opus(opus_id))

    publicar_sintetico(obra, edificio_1_rehecho())

    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 3000
    assert vigente.rama_modelo(presupuesto).manda(partida_de_opus(2010))
    assert vigente.etiquetas(presupuesto) == ["PB", "N1", "N2", "N3"]


@pytest.mark.parametrize(
    ("formas", "quitadas", "se_edita"),
    [
        ({3: ("PB", "Escalera", "N1", "N2", "N3")}, (2010, 2020, 3040, 4010, 5020), 2040),
        ({2: ("Escalera", "Cubo", "PB", "N1", "N2", "N3")}, (2020, 2040, 3010, 4020, 5030), 2010),
    ],
    ids=["falta Muro N3, el sucesor con otra forma", "falta Muro PB, su lote con otra forma"],
)
def test_los_niveles_salen_en_el_orden_del_prototipo_aunque_los_lotes_no_tengan_la_misma_forma(
    control, formas, quitadas, se_edita
):
    """Con un agrupador de más en un lote, el lugar dentro del lote ya no se compara entre lotes."""
    obra = crear_obra()
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=5, formas=formas)
    for opus_id in quitadas:
        partidas.quitar(control, partida_de_opus(opus_id))

    publicar_sintetico(obra, con_edificios(5, rehechos=(1,), formas=formas))

    la_rama = vigente.rama_modelo(presupuesto)
    assert la_rama.lote.renglon.opus_id == 3000
    assert _ids(la_rama.en_otro_lote) == [se_edita]
    assert vigente.etiquetas(presupuesto) == ["PB", "N1", "N2", "N3"]


def test_las_viviendas_del_nivel_que_se_edita_en_otro_lote_siguen_contando_en_cada_lote(control):
    """PB 2, N1 3, N2 1 y N3 4: sin el nivel N3, cada lote contaría 6 y no 10."""
    obra = crear_obra()
    presupuesto = prototipo_con_replicas_salteadas(obra, control)
    viviendas.guardar_prototipo(
        control,
        presupuesto,
        {
            "PB": ["Norte", "Sur"],
            "N1": ["Norte", "Sur", "Oriente"],
            "N2": ["Norte"],
            "N3": ["Norte", "Sur", "Oriente", "Poniente"],
        },
    )

    publicar_sintetico(obra, edificio_1_rehecho(5))

    lotes = vigente.lotes(presupuesto)
    assert [vigente.cuantas_viviendas([lote]) for lote in lotes] == [10] * 5
    # En su orden, también en el sucesor, donde N3 no tiene partida.
    del_sucesor = vigente.viviendas([lotes[2]])[lotes[2].pk]
    assert [v.etiqueta for v in del_sucesor][-4:] == ["N3"] * 4


def test_si_el_sucesor_es_el_lote_que_las_recibe_se_edita_la_replica_que_ya_tenia(control):
    presupuesto = rama_modelo_dentro_del_1(crear_obra(), control)
    la_rama = vigente.rama_modelo(presupuesto)
    assert la_rama.lote.renglon.opus_id == 20

    assert _ids(la_rama.de_la_rama) == [23, 21]
    # Las dos comparten lote con la réplica que ya tenía (#708).
    assert _de_cada_lista(presupuesto) == {"comparten": [33, 31]}
    assert partidas.pendientes(presupuesto).sin_partida_en_la_rama == []
    # Se edita la réplica: va a las demás, y la que llegó con el lote no se edita.
    partidas.etiquetar(control, presupuesto, {partida_de_opus(21): "N5"})
    assert etiqueta_y_nombre_corto(21, 11) == [("N5", ""), ("N5", "")]
    with pytest.raises(partidas.EtiquetaRechazada, match="se cambia en la rama modelo"):
        partidas.etiquetar(control, presupuesto, {partida_de_opus(31): "N6"})


def test_se_replica_en_los_lotes_nuevos_la_replica_que_ya_tenia_el_sucesor_no_la_que_llego(control):
    """La que llegó cuelga de otro agrupador dentro del lote («Entrega de Edificio 3»): no casaría
    en ningún lote nuevo."""
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, con_edificios(3), nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (3020, 3030)])
    publicar_sintetico(obra, con_edificios(3, movidos={3000: 1000}))
    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 1000

    publicada = publicacion_sintetica(obra, con_edificios(4, movidos={3000: 1000}))

    assert _ids(publicada.replica.creadas) == [4020, 4030]
    assert publicada.replica.sin_casar == []
    # La posición sigue siendo la misma: la clave es la partida que llegó con el lote.
    assert {p.modelo_id for p in publicada.replica.creadas} == {
        partida_de_opus(3020).pk,
        partida_de_opus(3030).pk,
    }


def test_si_el_sucesor_es_otro_lote_las_que_llegan_quedan_pendientes_en_el_lote_que_las_recibe(
    control,
):
    """Al 1 le falta la réplica de «Cimentación»: lo sucede el 2, y el 1 recibe las dos partidas."""
    presupuesto = rama_modelo_dentro_del_1(crear_obra(), control, sin=(23,))
    la_rama = vigente.rama_modelo(presupuesto)
    assert la_rama.lote.renglon.opus_id == 10

    assert _ids(la_rama.de_la_rama) == [13, 11]
    assert _ids(partidas.pendientes(presupuesto).fuera_de_la_rama_modelo) == [33, 31]
    assert {p.lote.renglon.opus_id for p in map(partida_de_opus, (31, 33))} == {20}


def test_si_la_rama_modelo_queda_fuera_de_los_lotes_sus_partidas_quedan_sin_lote_y_pendientes(
    control,
):
    """El Firme del Edificio 3 (la rama modelo) es un concepto que cuelga directo de él: al subir el
    edificio, queda sin lote. Lo sucede el 1, que tiene su réplica."""
    obra = crear_obra()
    presupuesto = publicar_sintetico(
        obra, con_el_firme_en_su_edificio(), nivel_de_lotificacion=2
    ).presupuesto
    firme = renglon_de_opus(presupuesto, 34)
    partidas.elegir(control, presupuesto, [firme], etiquetas={firme: "PB"})

    publicar_sintetico(obra, con_el_firme_en_su_edificio(edificio_3_arriba=True))

    la_rama = vigente.rama_modelo(presupuesto)
    assert la_rama.lote.renglon.opus_id == 20
    assert _ids(la_rama.de_la_rama) == [24]
    assert partida_de_opus(34).lote is None
    # Llegó con su lote y no manda (manda la del 1): queda entre las que quedaron fuera de los
    # lotes, y quitarla quita solo esa (#729).
    assert _ids(partidas.pendientes(presupuesto).fuera_de_los_lotes) == [34]
    assert partidas.pendientes(presupuesto).fuera_de_la_rama_modelo == []
    # El nivel es el de la que se edita: la que quedó sin lote se queda con el que tenía.
    partidas.etiquetar(control, presupuesto, {partida_de_opus(24): "N5"})
    assert etiqueta_y_nombre_corto(24, 14, 34) == [("N5", ""), ("N5", ""), ("PB", "")]
    assert vigente.etiquetas(presupuesto) == ["N5"]


def test_la_revision_avisa_las_que_llegan_con_su_lote_tambien_si_el_sucesor_las_recibe(control):
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (31, 33)])
    archivo = subir(crear_administrador(), obra, "dentro.json.gz", edificio_3_dentro_del_1())

    revision = revisar(archivo, presupuesto)

    assert revision.sucesion.pasa_a.renglon.opus_id == 20
    assert sorted(_ids(revision.fuera_de_la_rama_modelo)) == [31, 33]


def test_sin_replica_en_el_sucesor_que_las_recibe_se_edita_en_el_primer_lote_que_tenga_otra(
    control,
):
    """Al 2 y al 1 les falta una réplica, y empatan: lo sucede el 1, sin «Cimentación». La que
    llegó con el lote queda pendiente, y la posición se edita en la réplica del 2."""
    presupuesto = rama_modelo_dentro_del_1(crear_obra(), control, sin=(23, 11))
    la_rama = vigente.rama_modelo(presupuesto)
    assert la_rama.lote.renglon.opus_id == 20

    assert la_rama.manda(partida_de_opus(13))
    pendientes = partidas.pendientes(presupuesto)
    assert _ids(s.partida for s in pendientes.sin_partida_en_la_rama) == [13]
    # «Muros» comparte lote con la réplica del 1; «Cimentación» no tiene ahí otra (#708).
    assert _de_cada_lista(presupuesto) == {"comparten": [31], "llegaron": [33]}


@pytest.mark.parametrize(
    ("sin", "se_edita", "la_otra", "queda"),
    [
        ((), 21, 11, {"comparten": [33]}),
        # Su lote ya no es el de la rama modelo: salió de ella.
        ((23,), 11, 21, {"salieron": [33]}),
    ],
    ids=["el sucesor las recibe", "el sucesor es otro lote"],
)
def test_quitar_la_que_llego_con_su_lote_quita_solo_esa_y_la_clave_pasa_a_la_que_se_edita(
    control, sin, se_edita, la_otra, queda
):
    presupuesto = rama_modelo_dentro_del_1(crear_obra(), control, sin=sin)

    quitadas = partidas.quitar(control, partida_de_opus(31))

    assert _ids(quitadas) == [31]
    assert _ids(vigente.posicion(partida_de_opus(11)).partidas) == [21, 11]
    assert partida_de_opus(se_edita).modelo_id is None
    assert partida_de_opus(la_otra).modelo_id == partida_de_opus(se_edita).pk
    assert vigente.posicion(partida_de_opus(11)).clave == partida_de_opus(se_edita).pk
    # La posición no se partió: lo que se cambia en la que se edita va a la otra.
    partidas.etiquetar(control, presupuesto, {partida_de_opus(se_edita): "N5"})
    assert etiqueta_y_nombre_corto(la_otra) == [("N5", "")]
    # Control: la otra que llegó sigue pendiente, con su clave.
    assert _de_cada_lista(presupuesto) == queda
    assert vigente.posicion(partida_de_opus(13)).clave == partida_de_opus(33).pk


@pytest.mark.parametrize(
    ("fuente", "motivo"),
    [("requisiciones", "tiene requisiciones"), ("avance", "tiene avance")],
)
def test_la_que_llego_con_su_lote_no_se_quita_si_tiene_algo_cargado(control, fuente, motivo):
    presupuesto = rama_modelo_dentro_del_1(crear_obra(), control)
    clave = partida_de_opus(31).pk

    with usos_dobles("partidas", fuente) as cargadas:
        cargadas[fuente].add(clave)
        with pytest.raises(partidas.QuitarRechazado, match=motivo):
            partidas.quitar(control, partida_de_opus(31))
        # Control: la otra que llegó, sin nada cargado, sí se quita.
        partidas.quitar(control, partida_de_opus(33))

    assert _de_cada_lista(presupuesto) == {"comparten": [31]}
    assert vigente.posicion(partida_de_opus(11)).clave == clave


def test_quitar_una_replica_del_lote_que_las_recibe_no_se_lleva_a_la_que_llego(control):
    rama_modelo_dentro_del_1(crear_obra(), control, sin=(23,))

    quitadas = partidas.quitar(control, partida_de_opus(21))

    assert _ids(quitadas) == [21]
    assert _ids(vigente.posicion(partida_de_opus(11)).partidas) == [31, 11]
    assert vigente.posicion(partida_de_opus(11)).clave == partida_de_opus(31).pk


def test_quitar_una_clave_retirada_se_lleva_su_posicion_a_diferencia_de_la_que_llego(control):
    """La clave de «Muro N3» se retiró con el Edificio 1 rehecho; sigue la regla de siempre."""
    sucesor_sin_muro_n3(crear_obra(), control)

    quitadas = partidas.quitar(control, partida_de_opus(1040))

    assert sorted(_ids(quitadas)) == [1040, 2040, 4040, 5040]
    # Control: otra posición no cambia.
    assert PartidaDeControl.objects.filter(renglon__opus_id__in=[1030, 2030, 3030]).count() == 3


def test_la_posicion_se_nombra_y_se_agrupa_por_la_que_manda_no_por_la_clave_que_llego(control):
    """Al 1 le falta «Cimentación»: la del 3, la clave, llega con su lote y sale primera en el
    árbol, antes que la del 2, donde se edita. Lo que se cambia ahí no llega a la clave, que se
    queda con lo que tenía."""
    presupuesto = rama_modelo_dentro_del_1(crear_obra(), control, sin=(23,))
    se_edita = partida_de_opus(13)

    partidas.etiquetar(control, presupuesto, {se_edita: "N5"})
    partidas.nombrar(control, presupuesto, {se_edita: "Losa de cimentación"})

    assert etiqueta_y_nombre_corto(33) == [("", "")]
    de_todas = next(p for p in vigente.posiciones(presupuesto) if p.clave == partida_de_opus(33).pk)
    una_sola = vigente.posicion(se_edita)
    for posicion in (de_todas, una_sola):
        assert _ids(posicion.partidas) == [33, 13]
        assert posicion.nombre == "Losa de cimentación"
        assert posicion.etiqueta == posicion.etiqueta_o_rotulo == "N5"
    (del_tipo,) = vigente.posiciones_por_etiqueta(presupuesto.obra)
    ((_, _, grupos),) = del_tipo.filas
    # Control: otra posición sin etiqueta no se junta con ella.
    assert {g.clave: [p.nombre for p in g.filas] for g in grupos} == {
        "N5": ["Losa de cimentación"],
        "": ["Muros"],
    }


def test_la_posicion_lee_la_clave_de_la_base_no_de_la_instancia_que_recibe(control):
    """Quitar la clave que llegó con su lote se la pasa a la que manda: una instancia de otra
    partida de esa posición, leída antes, trae el modelo de antes."""
    rama_modelo_dentro_del_1(crear_obra(), control)
    leida_antes = partida_de_opus(11)

    partidas.quitar(control, partida_de_opus(31))

    assert leida_antes.modelo_id != partida_de_opus(11).modelo_id
    assert _ids(vigente.posicion(leida_antes).partidas) == [21, 11]


def test_quitar_la_que_se_edita_quita_su_posicion_menos_la_que_llego(control):
    """La que llegó no lleva la clave como modelo: se queda sola, como una elegida en ese lote."""
    presupuesto = rama_modelo_dentro_del_1(crear_obra(), control)

    quitadas = partidas.quitar(control, partida_de_opus(21))

    assert sorted(_ids(quitadas)) == [11, 21]
    assert _ids(vigente.posicion(partida_de_opus(31)).partidas) == [31]
    assert _de_cada_lista(presupuesto) == {"comparten": [33]}


def test_juntar_las_que_llegaron_con_su_lote_las_sustituye_y_la_clave_pasa_a_la_que_se_edita(
    control,
):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=3)
    pares = (EXCAVACION, CT0_25X40)
    partidas.elegir(
        control,
        presupuesto,
        [renglon_de_opus(presupuesto, concepto_de_la_cimentacion(3, c)) for c in pares],
    )
    publicar_sintetico(obra, con_cimentacion_y_losas(3, movidos={3000: 1000}))
    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 1000

    partidas.juntar(
        control,
        presupuesto,
        [renglon_de_opus(presupuesto, concepto_de_la_cimentacion(3, c)) for c in pares],
        "Excavar y colar",
    )

    del_1, del_2 = (partida_de_opus(concepto_de_la_cimentacion(n, EXCAVACION)) for n in (1, 2))
    assert not PartidaDeControl.objects.filter(
        renglon__opus_id=concepto_de_la_cimentacion(3, EXCAVACION)
    ).exists()
    assert del_1.modelo_id is None
    assert del_2.modelo_id == del_1.pk


# Las que llegaron con su lote se buscan en dos pasos (#495): primero los lotes retirados y, solo
# si hay alguno, sus filas en la versión. Juntas en una subconsulta, con estadísticas que dicen 0
# filas, Postgres las cruzaba sin índice: de segundos a minutos por llamada.


def test_sin_lotes_retirados_las_que_llegaron_con_su_lote_cuestan_solo_la_consulta_de_los_lotes(
    control,
):
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (31, 33)])
    la_rama = vigente.rama_modelo(presupuesto)
    assert sorted(_ids(la_rama.vigentes)) == [11, 13, 21, 23, 31, 33]

    with CaptureQueriesContext(connection) as consultas:
        llegaron = la_rama._llegaron_con_su_lote

    assert llegaron == set()
    (consulta,) = [c["sql"] for c in consultas.captured_queries]
    assert consulta.startswith('SELECT "presupuesto_lote"."renglon_id"')


def test_con_un_lote_retirado_en_la_version_llegan_las_suyas_y_no_las_de_los_lotes_vigentes(
    control,
):
    presupuesto = rama_modelo_dentro_del_1(crear_obra(), control)
    la_rama = vigente.rama_modelo(presupuesto)
    assert sorted(_ids(la_rama.vigentes)) == [11, 13, 21, 23, 31, 33]

    llegaron = la_rama._llegaron_con_su_lote

    assert sorted(p.renglon.opus_id for p in la_rama.vigentes if p.pk in llegaron) == [31, 33]


def test_la_partida_que_es_todo_su_lote_tambien_llega_con_el(control):
    """El agrupador del Edificio 3 es la partida de la rama modelo: lo que llega es ella misma, no
    algo que cuelgue de ella."""
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 30)])

    publicar_sintetico(obra, edificio_3_dentro_del_1())

    la_rama = vigente.rama_modelo(presupuesto)
    assert la_rama.lote.renglon.opus_id == 20
    assert _ids(la_rama.de_la_rama) == [20]
    assert not la_rama.manda(partida_de_opus(30))


def test_las_que_llegaron_con_el_lote_no_cuentan_al_elegir_el_siguiente_sucesor(control):
    """El Edificio 1 entra al 2 y lo sucede el 3. Cuando se retira el 3, el 2 tiene tres réplicas y
    las cuatro que le llegaron con el 1; el 4 tiene cuatro réplicas: lo sucede el 4."""
    obra = crear_obra()
    presupuesto = prototipo_con_menos_replicas_en_el_2(obra, control)
    publicar_sintetico(obra, con_edificios(4, movidos={1000: 2000}))
    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 3000
    contenido = con_edificios(4, sin=(3,), movidos={1000: 2000})
    archivo = subir(crear_administrador(), obra, "sin-el-3.json.gz", contenido)

    revision = revisar(archivo, presupuesto)
    publicar_sintetico(obra, contenido)

    assert revision.sucesion.pasa_a.renglon.opus_id == 4000
    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 4000


def test_un_sucesor_que_entra_con_su_lote_a_otro_lote_deja_pendientes_las_que_llegaron(control):
    """El Edificio 3 sucedió a la rama modelo y una versión lo mete en el 4: lo sucede el 1 rehecho.
    Sus partidas llevan la clave como modelo, no son claves, y aun así quedan pendientes."""
    obra = crear_obra()
    presupuesto = rama_modelo_rehecha(obra, control)
    movido = con_edificios(4, rehechos=(1,), movidos={3000: 4000})
    archivo = subir(crear_administrador(), obra, "dentro.json.gz", movido)

    revision = revisar(archivo, presupuesto)
    publicar_sintetico(obra, movido)

    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 51000
    llegaron = [3010, 3020, 3030, 3040]
    assert _ids(revision.fuera_de_la_rama_modelo) == llegaron
    # Cada una comparte lote con la réplica del 4 (#708); la del 4 sigue de réplica, sin detener
    # su avance.
    assert _de_cada_lista(presupuesto) == {"comparten": llegaron}
    assert vigente.pendientes(vigente.partidas(presupuesto)) == {
        partida_de_opus(i).pk for i in llegaron
    }
    assert vigente.rama_modelo(presupuesto).manda(partida_de_opus(51020))
    # Quitar una quita solo esa, y deja de estar pendiente.
    assert _ids(partidas.quitar(control, partida_de_opus(3020))) == [3020]
    assert _ids(vigente.posicion(partida_de_opus(4020)).partidas) == [51020, 2020, 4020]
    assert _de_cada_lista(presupuesto) == {"comparten": [3010, 3030, 3040]}


def test_una_partida_del_sucesor_que_sale_sola_a_otro_lote_deja_pendientes_las_dos_de_ese_lote(
    control,
):
    """«Muro N1» del Edificio 3 (el sucesor) pasa al 4, que ya tiene la suya: las dos llevan la
    misma clave y el mismo lote, y ningún dato dice cuál llegó. Quedan pendientes las dos, y lo que
    dijo la revisión sale en «Por revisar». La posición, sin partida en la rama modelo, se edita en
    el primer lote."""
    obra = crear_obra()
    presupuesto = rama_modelo_rehecha(obra, control)
    movido = con_edificios(4, rehechos=(1,), movidos={3020: 4000})
    archivo = subir(crear_administrador(), obra, "movido.json.gz", movido)

    revision = revisar(archivo, presupuesto)
    publicar_sintetico(obra, movido)

    la_rama = vigente.rama_modelo(presupuesto)
    assert la_rama.lote.renglon.opus_id == 3000
    assert la_rama.manda(partida_de_opus(51020))
    pendientes = partidas.pendientes(presupuesto)
    assert _ids(s.partida for s in pendientes.sin_partida_en_la_rama) == [51020]
    assert _ids(revision.fuera_de_la_rama_modelo) == [3020]
    assert _de_cada_lista(presupuesto) == {"comparten": [4020, 3020]}
    assert vigente.pendientes(vigente.partidas(presupuesto)) == {
        partida_de_opus(4020).pk,
        partida_de_opus(3020).pk,
    }
    # Control: las demás posiciones se siguen editando en el sucesor.
    assert la_rama.manda(partida_de_opus(3030))
    assert vigente.etiquetas(presupuesto) == ["PB", "N1", "N2", "N3"]


@pytest.mark.parametrize(
    ("movidos", "quitada", "queda"),
    [
        ({3020: 4000}, 3020, 4020),
        ({3020: 4000}, 4020, 3020),
        ({3020: 51000}, 51020, 3020),
    ],
    ids=["la que se movió", "la que ya estaba", "la que manda en la posición"],
)
def test_quitar_una_de_las_dos_que_su_posicion_tiene_en_un_lote_quita_solo_esa(
    control, movidos, quitada, queda
):
    obra = crear_obra()
    presupuesto = rama_modelo_rehecha(obra, control)
    publicar_sintetico(obra, con_edificios(4, rehechos=(1,), movidos=movidos))
    assert quitada in _de_cada_lista(presupuesto)["comparten"]

    quitadas = partidas.quitar(control, partida_de_opus(quitada))

    assert _ids(quitadas) == [quitada]
    assert _de_cada_lista(presupuesto) == {}
    # La posición sigue, con su clave, y la otra ya no es repetida.
    assert queda in _ids(vigente.posicion(partida_de_opus(2020)).partidas)
    assert quitada not in _ids(vigente.posicion(partida_de_opus(2020)).partidas)
    assert vigente.posicion(partida_de_opus(2020)).clave == partida_de_opus(1020).pk


def test_en_la_pantalla_pendientes_lista_la_posicion_con_la_liga_a_la_rama_de_su_lote(client):
    presupuesto, lotes = con_control_de_obra(client, sucesor_sin_muro_n3)
    del_2 = partida_de_opus(2040)

    pendientes = elemento(client.get(pantalla_de_partidas(presupuesto)).text, "[data-pendientes]")

    seccion = elemento(pendientes, "[data-sin-partida-en-la-rama]")
    (renglon,) = elementos(seccion, "[data-partida]")
    assert f'data-partida="{del_2.pk}"' in renglon
    assert "Muro N3" in renglon
    agrupador = renglon_de_opus(presupuesto, 2040)
    enlace = f"{pantalla_de_partidas(presupuesto, lotes[2000])}#rama-agrupador-{agrupador.pk}"
    assert f'href="{enlace}"' in renglon
    assert "Entrega de Edificio 2" in renglon
    # Solo avisa: no sale entre las partidas pendientes, que detienen la captura.
    for lista in (
        "[data-fuera-de-la-rama-modelo]",
        "[data-de-la-rama-sin-lote]",
        "[data-fuera-de-los-lotes]",
        "[data-comparten-lote]",
        "[data-llegaron-con-su-lote]",
    ):
        assert elementos(pendientes, lista) == []


def _sucesor_sin_dos_posiciones(obra, control):
    """Cinco edificios, el 1 rehecho y el 3 de sucesor, sin «Muro PB» ni «Muro N3»: el primero se
    edita en el 4 y el otro en el 2. Devuelve el presupuesto."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=5)
    for opus_id in (2010, 2020, 2030, 3010, 3040, 4020, 4030, 5020, 5030):
        partidas.quitar(control, partida_de_opus(opus_id))
    publicar_sintetico(obra, edificio_1_rehecho(5))
    return presupuesto


@pytest.mark.parametrize(
    ("escenario", "dice"),
    [
        (
            sucesor_sin_muro_n3,
            "1 posición sin partida en la rama modelo: se edita en su lote, el primero del árbol "
            "que la tiene, y no se replica en los lotes nuevos.",
        ),
        (
            _sucesor_sin_dos_posiciones,
            "2 posiciones sin partida en la rama modelo: se editan en su lote, el primero del "
            "árbol que las tiene, y no se replican en los lotes nuevos.",
        ),
    ],
    ids=["una", "dos"],
)
def test_en_la_pantalla_pendientes_cuenta_esas_posiciones(client, escenario, dice):
    presupuesto, _ = con_control_de_obra(client, escenario)

    pendientes = elemento(client.get(pantalla_de_partidas(presupuesto)).text, "[data-pendientes]")

    assert dice in elemento(pendientes, "[data-cuantas-sin-partida-en-la-rama]")


def test_sin_esas_posiciones_pendientes_no_las_menciona(client):
    """Control: la misma pantalla con el sucesor que tiene todas sus partidas sí muestra otros
    pendientes (las claves retiradas)."""
    presupuesto, _ = con_control_de_obra(client, rama_modelo_rehecha)

    html = client.get(pantalla_de_partidas(presupuesto)).text

    assert elementos(html, "[data-sin-partida-en-la-rama]") == []
    assert elemento(html, "[data-retiradas]")


def test_en_la_pantalla_se_edita_en_el_primer_lote_y_en_los_demas_sale_como_replica(client):
    presupuesto, lotes = con_control_de_obra(client, sucesor_sin_muro_n3)
    del_2, del_4 = partida_de_opus(2040), partida_de_opus(4040)

    del_lote_2 = client.get(pantalla_de_partidas(presupuesto, lotes[2000])).text
    del_lote_4 = client.get(pantalla_de_partidas(presupuesto, lotes[4000])).text

    renglon = elemento(del_lote_2, f"[data-opcion={renglon_de_opus(presupuesto, 2040).pk}]")
    assert f'name="nombre-partida-{del_2.pk}"' in renglon
    assert f'name="etiqueta-partida-{del_2.pk}"' in renglon
    assert "se cambia en la rama modelo" not in renglon
    renglon = elemento(del_lote_4, f"[data-opcion={renglon_de_opus(presupuesto, 4040).pk}]")
    assert f'name="nombre-partida-{del_4.pk}"' not in renglon
    assert f'name="etiqueta-partida-{del_4.pk}"' not in renglon
    # Dice dónde se edita, con la liga a esa fila, no la rama modelo, que no la tiene.
    agrupador = renglon_de_opus(presupuesto, 2040)
    enlace = f"{pantalla_de_partidas(presupuesto, lotes[2000])}#rama-agrupador-{agrupador.pk}"
    assert (
        f'se cambia en «<a href="{enlace}" data-se-cambia-en>Entrega de Edificio 2</a>»' in renglon
    )
    assert "la rama modelo" not in renglon
    # Control: en el Edificio 2, otra posición, que se edita en el sucesor, sale como réplica.
    otra = elemento(del_lote_2, f"[data-opcion={renglon_de_opus(presupuesto, 2030).pk}]")
    assert "se cambia en la rama modelo" in otra
    assert elementos(otra, "[data-se-cambia-en]") == []


def _contraligas_en_otro_lote(obra, control):
    """El Edificio 1 (la rama modelo) tiene «Contraligas» y dos losas. Se retira, y lo sucede el 3,
    que no tiene las contraligas: se editan en el 2, y el 4 tiene su réplica. Devuelve el
    presupuesto."""
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=4)
    partidas.juntar(
        control,
        presupuesto,
        [renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, c)) for c in CONTRALIGAS],
        "Contraligas",
    )
    partidas.elegir(
        control, presupuesto, [renglon_de_opus(presupuesto, losa(1, nivel)) for nivel in (1, 2)]
    )
    for opus_id in (losa(2, 1), losa(2, 2), losa(4, 2)):
        partidas.quitar(control, partida_de_opus(opus_id))
    partidas.quitar(control, _contraligas_del(3))
    publicar_sintetico(obra, con_cimentacion_y_losas(4, sin_edificios=(1,)))
    return presupuesto


def _contraligas_del(edificio: int) -> PartidaDeControl:
    return PartidaDeControl.objects.get(agrupador__opus_id=cimentacion(edificio))


def test_en_la_pantalla_la_replica_de_varios_conceptos_dice_el_lote_donde_se_edita(client):
    presupuesto, lotes = con_control_de_obra(client, _contraligas_en_otro_lote)
    assert vigente.rama_modelo(presupuesto).lote == lotes[3000]
    del_2, del_4 = _contraligas_del(2), _contraligas_del(4)

    html = client.get(pantalla_de_partidas(presupuesto, lotes[4000])).text

    renglon = elemento(html, f"[data-partida-de-varios-conceptos={del_4.pk}]")
    agrupador = renglon_de_opus(presupuesto, cimentacion(2))
    enlace = f"{pantalla_de_partidas(presupuesto, lotes[2000])}#rama-agrupador-{agrupador.pk}"
    assert (
        f'se cambia en «<a href="{enlace}" data-se-cambia-en>Entrega de Edificio 2</a>»' in renglon
    )
    assert "la rama modelo" not in renglon
    # Control: su fila en el 2 lleva sus campos, y la losa del 4, que se edita en el sucesor, no lo
    # nombra.
    donde_se_edita = client.get(pantalla_de_partidas(presupuesto, lotes[2000])).text
    assert f'name="nombre-partida-{del_2.pk}"' in elemento(
        donde_se_edita, f"[data-partida-de-varios-conceptos={del_2.pk}]"
    )
    otra = elemento(html, f"[data-opcion={renglon_de_opus(presupuesto, losa(4, 1)).pk}]")
    assert "se cambia en la rama modelo" in otra
    assert elementos(otra, "[data-se-cambia-en]") == []


def test_el_rechazo_de_una_clave_retirada_nombra_donde_se_edita_su_posicion(control):
    presupuesto = sucesor_sin_muro_n3(crear_obra(), control)

    with pytest.raises(partidas.EtiquetaRechazada, match="se cambia en «Entrega de Edificio 2»"):
        partidas.etiquetar(control, presupuesto, {partida_de_opus(1040): "N5"})
    with pytest.raises(partidas.NombreRechazado, match="se cambia en «Entrega de Edificio 2»"):
        partidas.nombrar(control, presupuesto, {partida_de_opus(1040): "Muro tres"})
    # Si se edita en el sucesor, también lo nombra, porque esa clave ya no es de la rama modelo.
    with pytest.raises(
        partidas.EtiquetaRechazada, match="se cambia en la rama modelo, «Entrega de Edificio 3»"
    ):
        partidas.etiquetar(control, presupuesto, {partida_de_opus(1030): "N5"})
    # Control: se cambia donde dice.
    assert partidas.etiquetar(control, presupuesto, {partida_de_opus(2040): "N5"})


def test_cambiar_los_conceptos_de_una_replica_dice_el_lote_donde_se_edita(control):
    presupuesto = _contraligas_en_otro_lote(crear_obra(), control)
    conceptos = [
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(4, c))
        for c in (CT0_25X40, CT3_25X40)
    ]

    with pytest.raises(partidas.EleccionRechazada, match="se cambian en «Entrega de Edificio 2»"):
        partidas.cambiar_conceptos(control, _contraligas_del(4), conceptos)


def test_en_la_pantalla_los_niveles_del_prototipo_cuentan_el_de_la_posicion_en_otro_lote(client):
    presupuesto, _ = con_control_de_obra(client, sucesor_sin_muro_n3)

    rama = elemento(client.get(pantalla_de_partidas(presupuesto)).text, "[data-rama]")

    assert "Niveles del prototipo: PB, N1, N2, N3" in rama


def test_en_la_pantalla_la_que_llego_con_su_lote_sale_pendiente_y_quitarla_quita_solo_esa(client):
    presupuesto, _ = con_control_de_obra(client, rama_modelo_dentro_del_1)
    llego, ya_tenia = partida_de_opus(31), partida_de_opus(21)

    html = client.get(pantalla_de_partidas(presupuesto)).text

    pendientes = elemento(html, "[data-comparten-lote]")
    assert f'data-partida="{llego.pk}"' in pendientes
    assert f'data-partida="{ya_tenia.pk}"' not in pendientes
    assert elementos(html, "[data-fuera-de-la-rama-modelo]") == []
    rama = elemento(html, "[data-rama]")
    assert 'id="la-rama">Rama modelo: Entrega de Edificio 1</h2>' in rama
    renglon = elemento(rama, f"[data-opcion={renglon_de_opus(presupuesto, 21).pk}]")
    assert f'name="etiqueta-partida-{ya_tenia.pk}"' in renglon
    renglon = elemento(rama, f"[data-opcion={renglon_de_opus(presupuesto, 31).pk}]")
    assert f'name="etiqueta-partida-{llego.pk}"' not in renglon
    assert f'name="quitar" value="{llego.pk}"' in renglon

    respuesta = client.post(pantalla_de_partidas(presupuesto), {"quitar": llego.pk}, follow=True)

    assert mensajes(respuesta.text) == ["1 partida de control quitada."]
    assert _ids(vigente.posicion(partida_de_opus(11)).partidas) == [21, 11]
    pendientes = elemento(respuesta.text, "[data-comparten-lote]")
    assert f'data-partida="{llego.pk}"' not in respuesta.text
    assert f'data-partida="{partida_de_opus(33).pk}"' in pendientes

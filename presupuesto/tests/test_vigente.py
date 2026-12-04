"""Lo que las demás apps preguntan al presupuesto vigente: árbol, explosión e identidad."""

from contextlib import contextmanager
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.db import connection

from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto import lotificacion, partidas, versiones, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    EXCAVACION,
    archivo_de_los_cuatro,
    arriba_de_los_lotes,
    con_cimentacion_y_losas,
    concepto_de_la_cimentacion,
    de_los_cuatro_presupuestos,
    de_otro_archivo,
    edificio_4_en_lugar_del_3,
    losa,
    modificado_en_opus,
    muros_del_3_en_el_edificio_4,
    muros_del_edificio_1_al_2,
    muros_dentro_de_la_cimentacion,
    prototipo_de_cimentacion_y_losas,
    publicar_sintetico,
    renglon_de_opus,
    renglones_con_el_4_en_lugar_del_3,
)
from presupuesto.vigente import Cargo

pytestmark = pytest.mark.django_db


def _por_clave(insumos):
    return {i.insumo.clave: (i.cantidad, i.importe) for i in insumos}


def _explosion(renglon):
    """La explosión de un renglón suelto en la versión vigente: la de la versión
    (`versiones.explosion_en`); fuera de `presupuesto` se pregunta por partida."""
    return versiones.explosion_en(versiones.vigente_de(renglon.presupuesto_id), renglon)


def test_la_explosion_de_un_agrupador_va_en_unidad_de_opus():
    # Edificio 1 = Firme × 120.004 + Muro × 40 (cuentas en test_importador_opus.py).
    presupuesto = publicar_sintetico(crear_obra()).presupuesto

    explosion = _explosion(renglon_de_opus(presupuesto, 20))

    assert _por_clave(explosion) == {
        "MAT-CEM": (D("65.20204"), D("13040.408")),
        "MAT-ARE": (D("1.040008"), D("312.0024")),
        "MO-ALB": (D("5.20004"), D("2600.02")),
        "MO-PEON": (D("5.20004"), D("1560.012")),
        "HE-MEN": (None, D("124.80096")),
        "EQ-REV": (D("2.60002"), D("260.002")),
    }
    cemento = next(i.insumo for i in explosion if i.insumo.clave == "MAT-CEM")
    assert (cemento.unidad, cemento.descripcion, cemento.tipo) == ("bulto", "Cemento gris", 1)


def test_la_explosion_de_un_concepto_y_la_de_todo_el_presupuesto():
    presupuesto = publicar_sintetico(crear_obra()).presupuesto

    muro = _por_clave(_explosion(renglon_de_opus(presupuesto, 22)))
    todo = vigente.explosion_del_presupuesto(presupuesto)

    assert muro["MAT-CEM"] == (D("4"), D("800"))  # 40 m2 × 0.02 m3 × 5 bultos
    assert sum(i.importe for i in todo) == D("53691.73608")


def test_la_explosion_sigue_a_la_version_vigente_y_lo_retirado_no_explota():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra).presupuesto
    muros_del_3 = renglon_de_opus(presupuesto, 31)
    edificio_1 = renglon_de_opus(presupuesto, 20)

    publicar_sintetico(obra, modificado_en_opus())  # Edificio 1 gana 10 m2 de muro

    en_la_vigente = versiones.arbol_de(versiones.vigente_de(presupuesto))
    assert muros_del_3 not in en_la_vigente
    assert edificio_1 in en_la_vigente
    assert _explosion(muros_del_3) == []
    cemento = _por_clave(_explosion(edificio_1))["MAT-CEM"]
    assert cemento == (D("66.20204"), D("13240.408"))  # + 10 × 0.02 × 5 bultos


# La explosión de cada partida de control: solo lo que es suyo.


def test_la_explosion_de_una_partida_no_cuenta_lo_de_la_partida_que_contiene():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21, 23)  # Muros y Cimentación, con sus réplicas

    publicar_sintetico(obra, muros_dentro_de_la_cimentacion())  # la del Edificio 1, en Cimentación
    cimentacion, muros = _partida(23), _partida(21)

    explosiones = vigente.explosion_por_partida([cimentacion, muros])

    # Edificio 1 = Firme × 120.004 (cemento 61.20204) + Muro × 40 (4): lo de Muros, en Muros.
    assert _por_clave(explosiones[cimentacion])["MAT-CEM"] == (D("61.20204"), D("12240.408"))
    assert _por_clave(explosiones[muros])["MAT-CEM"] == (D("4"), D("800"))
    assert _por_clave(vigente.explosion_por_partida([cimentacion])[cimentacion]) == _por_clave(
        explosiones[cimentacion]
    )


def test_la_explosion_por_partida_junta_varios_presupuestos_y_deja_fuera_las_retiradas():
    obra = crear_obra()
    vivienda = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    urbanizacion = publicar_sintetico(obra, de_otro_archivo()).presupuesto  # sin lotes
    _elegidas(vivienda, 21)
    _elegidas(urbanizacion, 23)
    muros_1, muros_3 = _partida(21, vivienda), _partida(31, vivienda)
    cimentacion = _partida(23, urbanizacion)

    publicar_sintetico(obra, modificado_en_opus())  # Edificio 1 gana 10 m2; el 3 pierde «Muros»

    explosiones = vigente.explosion_por_partida([cimentacion, muros_3, muros_1])

    assert list(explosiones) == [cimentacion, muros_1]
    assert _por_clave(explosiones[cimentacion])["MAT-CEM"] == (D("61.20204"), D("12240.408"))
    assert _por_clave(explosiones[muros_1])["MAT-CEM"] == (D("5"), D("1000"))


def test_la_explosion_del_presupuesto_da_lo_que_va_en_porcentaje_de_todo_el_presupuesto():
    # Herramienta menor: 3 edificios × 124.80096 (lo que necesita la bolsa de la obra).
    presupuesto = publicar_sintetico(crear_obra()).presupuesto

    explosion = vigente.explosion_del_presupuesto(presupuesto)

    en_porcentaje = [i for i in explosion if i.insumo.es_porcentaje]
    assert [(i.insumo.clave, i.cantidad, i.importe) for i in en_porcentaje] == [
        ("HE-MEN", None, D("374.40288"))
    ]
    assert sum(i.importe for i in explosion) == D("53691.73608")


# Importes de Opus de las partidas de control: con ellos se pondera el % físico (#196).


def test_el_importe_de_una_partida_es_el_de_opus_y_lo_que_no_tiene_partida_no_esta_cubierto():
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)  # Muros, con sus réplicas en los tres edificios

    importes = vigente.importes(presupuesto)

    assert importes.partidas == {_partida(m).pk: D("4536.00") for m in (11, 21, 31)}
    assert importes.no_cubierto == 3 * D("13360.80")  # la Cimentación de cada edificio


def test_el_importe_de_una_partida_no_cuenta_lo_de_la_partida_que_contiene():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21, 23)

    publicar_sintetico(obra, muros_dentro_de_la_cimentacion())  # la del Edificio 1, en Cimentación
    importes = vigente.importes(presupuesto)

    assert importes.partidas[_partida(23).pk] == D("13360.80")  # solo el Firme
    assert importes.partidas[_partida(21).pk] == D("4536.00")
    assert importes.no_cubierto == 0


def test_sin_porcentaje_el_importe_no_lleva_lo_que_va_en_porcentaje():
    # Muro: 113.40 el m2, 2.40 de herramienta menor en (%)mo. Firme: 111.34 el m2, 0.24 de ella.
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)

    importes = vigente.importes(presupuesto, sin_porcentaje=True)

    assert importes.partidas[_partida(21).pk] == D("4440.00")  # 40 m2 × 111.00
    assert importes.no_cubierto == 3 * D("13332.4444")  # 120.004 m2 × 111.10, en cada edificio


# Los importes del % físico (#412): sin la bolsa, y sin las partidas fuera de los lotes.


def test_del_fisico_entran_las_partidas_sin_la_bolsa_y_no_entra_lo_que_ninguna_cubre():
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)  # Muros, con sus réplicas en los tres edificios

    del_fisico = vigente.importes_del_fisico(presupuesto)

    assert del_fisico.entran == {_partida(m).pk: D("4440.00") for m in (11, 21, 31)}
    assert del_fisico.fuera_de_los_lotes == {}
    assert del_fisico.no_entra == 3 * D("13332.4444")  # sin los 28.80096 de bolsa de cada una


def test_del_fisico_la_que_una_version_dejo_fuera_de_los_lotes_no_entra():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21, 23)
    partidas.quitar(get_user_model().objects.get(username="control"), _partida(33))

    publicar_sintetico(obra, arriba_de_los_lotes(21))
    del_fisico = vigente.importes_del_fisico(presupuesto)

    assert del_fisico.fuera_de_los_lotes == {_partida(21).pk: D("4440.00")}
    assert _partida(21).pk not in del_fisico.entran
    # Control: sus réplicas, en sus lotes, sí entran.
    assert del_fisico.entran[_partida(11).pk] == D("4440.00")
    assert del_fisico.entran[_partida(23).pk] == D("13332.4444")
    # Los dos: la Cimentación del Edificio 3, sin partida, y Muros del 1.
    assert del_fisico.no_entra == D("13332.4444") + D("4440.00")


def test_del_fisico_sin_lotes_una_partida_sin_lote_si_entra():
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=None).presupuesto
    _elegidas(presupuesto, 20)  # «Entrega de Edificio 1»: 4,440 + 13,332.4444

    del_fisico = vigente.importes_del_fisico(presupuesto)

    assert del_fisico.entran == {_partida(20).pk: D("17772.4444")}
    assert del_fisico.fuera_de_los_lotes == {}
    assert del_fisico.no_entra == 2 * D("17772.4444")


# Posiciones. En el sintético con lotes en el nivel 2, cada «Entrega de Edificio n» es un lote con
# «Muros» y «Cimentación»: Edificio 1 = 20 (Muros 21, Cimentación 23), Edificio 2 = 10 (11, 13),
# Edificio 3 = 30 (31, 33). El Edificio 1 queda de rama modelo al elegir en él.
EDIFICIO_1, EDIFICIO_2, EDIFICIO_3 = (f"Entrega de Edificio {n}" for n in (1, 2, 3))


def _elegidas(presupuesto, *opus_ids):
    control = get_user_model().objects.filter(username="control").first()
    partidas.elegir(
        control or crear_usuario("control"),
        presupuesto,
        [renglon_de_opus(presupuesto, i) for i in opus_ids],
    )


def _partida(opus_id, presupuesto=None):
    consulta = PartidaDeControl.objects.filter(renglon__opus_id=opus_id)
    if presupuesto is not None:
        consulta = consulta.filter(renglon__presupuesto=presupuesto)
    return consulta.get()


def _vistas(posiciones):
    """(nombre, con lotes, [(lote, opus_id)]) de cada posición."""
    return [
        (
            p.nombre,
            p.con_lotes,
            [(q.lote.nombre if q.lote else None, q.renglon.opus_id) for q in p.partidas],
        )
        for p in posiciones
    ]


def test_con_lotes_una_posicion_junta_la_partida_de_la_rama_modelo_con_sus_replicas():
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 23, 21)

    posiciones = vigente.posiciones(presupuesto)

    # En el orden del árbol: en cada edificio, la Cimentación va antes que los Muros.
    assert _vistas(posiciones) == [
        ("Cimentación", True, [(EDIFICIO_1, 23), (EDIFICIO_2, 13), (EDIFICIO_3, 33)]),
        ("Muros", True, [(EDIFICIO_1, 21), (EDIFICIO_2, 11), (EDIFICIO_3, 31)]),
    ]
    assert {p.presupuesto for p in posiciones} == {presupuesto}
    assert vigente.posicion(_partida(11)) == posiciones[1]


def test_sin_lotes_cada_partida_es_su_propia_posicion():
    presupuesto = publicar_sintetico(crear_obra()).presupuesto
    _elegidas(presupuesto, 21, 11)

    posiciones = vigente.posiciones(presupuesto)

    # El Edificio 2 (10) va después del 1 (20) en el árbol.
    assert _vistas(posiciones) == [("Muros", False, [(None, 21)]), ("Muros", False, [(None, 11)])]
    assert vigente.posicion(_partida(11)) == posiciones[1]


def _en_lote_y_fuera(posicion):
    """(nombre, con lotes, opus_id de las en lote, de las fuera, de todas) de una posición."""
    return (
        posicion.nombre,
        posicion.con_lotes,
        [p.renglon.opus_id for p in posicion.en_sus_lotes],
        [p.renglon.opus_id for p in posicion.fuera_de_los_lotes],
        [p.renglon.opus_id for p in posicion.partidas],
    )


def _con_lotes_y_arriba(*agrupadores, sin_replicas_de_la_cimentacion=False):
    """El sintético con lotes en el nivel 2, Muros y Cimentación elegidas en el Edificio 1, y
    publicado después con esos agrupadores arriba de los lotes."""
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 23, 21)
    if sin_replicas_de_la_cimentacion:
        control = get_user_model().objects.get(username="control")
        for replica in PartidaDeControl.objects.filter(renglon__opus_id__in=[13, 33]):
            partidas.quitar(control, replica)
    publicar_sintetico(obra, arriba_de_los_lotes(*agrupadores))
    return presupuesto


def test_la_posicion_cuya_partida_de_la_rama_modelo_quedo_fuera_sigue_con_sus_lotes():
    presupuesto = _con_lotes_y_arriba(23)

    posiciones = vigente.posiciones(presupuesto)

    # La que quedó fuera va primera en el árbol (subió al nivel 1) y manda; la posición sigue
    # con sus lotes (antes `con_lotes` respondía por ella: falso).
    assert [_en_lote_y_fuera(p) for p in posiciones] == [
        ("Cimentación", True, [13, 33], [23], [23, 13, 33]),
        # Control: la posición sin nada fuera, con sus tres en lote.
        ("Muros", True, [21, 11, 31], [], [21, 11, 31]),
    ]
    assert _en_lote_y_fuera(vigente.posicion(_partida(13))) == _en_lote_y_fuera(posiciones[0])
    assert _en_lote_y_fuera(vigente.posicion(_partida(23))) == _en_lote_y_fuera(posiciones[0])
    assert [p.solo_fuera_de_los_lotes for p in posiciones] == [False, False]


def test_la_posicion_con_una_replica_fuera_de_los_lotes_la_separa():
    presupuesto = _con_lotes_y_arriba(13)

    posiciones = vigente.posiciones(presupuesto)
    cimentacion = next(p for p in posiciones if p.nombre == "Cimentación")

    assert _en_lote_y_fuera(cimentacion) == ("Cimentación", True, [23, 33], [13], [13, 23, 33])
    assert _en_lote_y_fuera(vigente.posicion(_partida(13))) == _en_lote_y_fuera(cimentacion)


def test_la_posicion_cuya_unica_partida_quedo_fuera_no_tiene_lotes():
    presupuesto = _con_lotes_y_arriba(23, sin_replicas_de_la_cimentacion=True)

    posiciones = vigente.posiciones(presupuesto)

    assert [_en_lote_y_fuera(p) for p in posiciones] == [
        ("Cimentación", False, [], [23], [23]),
        # Control: la que sigue en sus lotes.
        ("Muros", True, [21, 11, 31], [], [21, 11, 31]),
    ]
    assert _en_lote_y_fuera(vigente.posicion(_partida(23))) == _en_lote_y_fuera(posiciones[0])
    assert [p.solo_fuera_de_los_lotes for p in posiciones] == [True, False]


def test_sin_lotes_ninguna_partida_esta_en_un_lote_ni_fuera_de_ellos():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra).presupuesto
    _elegidas(presupuesto, 23, 21)
    # El mismo archivo que en un presupuesto con lotes deja fuera la Cimentación del Edificio 1.
    publicar_sintetico(obra, arriba_de_los_lotes(23))

    posiciones = vigente.posiciones(presupuesto)

    assert [_en_lote_y_fuera(p) for p in posiciones] == [
        ("Cimentación", False, [], [], [23]),
        ("Muros", False, [], [], [21]),
    ]
    assert _en_lote_y_fuera(vigente.posicion(_partida(21))) == _en_lote_y_fuera(posiciones[1])
    # Sin lotes tampoco hay ninguna en un lote, y no por eso quedaron fuera de ellos.
    assert [p.solo_fuera_de_los_lotes for p in posiciones] == [False, False]


def test_una_partida_elegida_a_mano_en_otro_lote_es_su_propia_posicion():
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)  # rama modelo: Edificio 1
    _elegidas(presupuesto, 33)  # solo en el Edificio 3: no se replica

    posiciones = vigente.posiciones(presupuesto)

    assert _vistas(posiciones) == [
        ("Muros", True, [(EDIFICIO_1, 21), (EDIFICIO_2, 11), (EDIFICIO_3, 31)]),
        ("Cimentación", True, [(EDIFICIO_3, 33)]),
    ]
    assert vigente.posicion(_partida(33)) == posiciones[1]


def test_una_partida_retirada_no_tiene_posicion():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)

    publicar_sintetico(obra, modificado_en_opus())  # el Edificio 3 pierde «Muros» (31)

    assert vigente.posicion(_partida(31)) is None
    assert _vistas(vigente.posiciones(presupuesto)) == [
        ("Muros", True, [(EDIFICIO_1, 21), (EDIFICIO_2, 11)])
    ]


def test_la_partida_de_la_rama_modelo_que_cambio_de_lote_conserva_su_posicion():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)

    publicar_sintetico(obra, muros_del_edificio_1_al_2())  # «Muros» (21) pasa al Edificio 2

    # Como hoy: la posición junta dos partidas del Edificio 2 (pendiente para control de obra).
    assert _vistas(vigente.posiciones(presupuesto)) == [
        ("Muros", True, [(EDIFICIO_2, 11), (EDIFICIO_2, 21), (EDIFICIO_3, 31)])
    ]
    # La identifica la partida de la rama modelo, aunque no sea la primera.
    assert vigente.posiciones(presupuesto)[0].clave == _partida(21).pk


def test_la_clave_de_una_posicion_es_la_partida_de_la_rama_modelo_o_la_suelta():
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)  # rama modelo: Edificio 1
    _elegidas(presupuesto, 33)  # solo en el Edificio 3

    muros, cimentacion = vigente.posiciones(presupuesto)

    assert (muros.clave, cimentacion.clave) == (_partida(21).pk, _partida(33).pk)


# La posición de una partida: las mismas partidas que en `posiciones`, leyendo solo las suyas.


def _en_la_posicion(partida):
    """(lote, opus_id) de cada partida de la posición de `partida`, en su orden."""
    return [(q.lote.nombre, q.renglon.opus_id) for q in vigente.posicion(partida).partidas]


def test_la_posicion_de_una_partida_de_concepto_junta_sus_replicas_y_no_las_de_otra():
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 22, 23)  # el concepto de «Muros» y el agrupador «Cimentación»

    assert _en_la_posicion(_partida(12)) == [
        (EDIFICIO_1, 22),
        (EDIFICIO_2, 12),
        (EDIFICIO_3, 32),
    ]
    assert _en_la_posicion(_partida(33)) == [
        (EDIFICIO_1, 23),
        (EDIFICIO_2, 13),
        (EDIFICIO_3, 33),
    ]


def test_la_posicion_de_una_partida_de_varios_conceptos_junta_las_de_los_demas_lotes():
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=3)
    control = crear_usuario("control")
    excavacion = [concepto_de_la_cimentacion(n, EXCAVACION) for n in (1, 2, 3)]
    _elegidas(presupuesto, excavacion[0])  # otra posición, para que no salgan todas
    contraligas = [
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, cual)) for cual in CONTRALIGAS
    ]

    modelo, en_el_2, en_el_3 = partidas.juntar(
        control, presupuesto, contraligas, "Contraligas"
    ).creadas

    for de_cualquier_lote in (modelo, en_el_2, en_el_3):
        posicion = vigente.posicion(de_cualquier_lote)
        assert [str(q) for q in posicion.partidas] == [
            f"CIMENTACION EDIFICIO › Contraligas · {edificio}"
            for edificio in (EDIFICIO_1, EDIFICIO_2, EDIFICIO_3)
        ]
        assert posicion.clave == modelo.pk
    assert [q.renglon.opus_id for q in vigente.posicion(_partida(excavacion[1])).partidas] == (
        excavacion
    )


def test_la_posicion_no_trae_su_replica_retirada():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)

    publicar_sintetico(obra, modificado_en_opus())  # el Edificio 3 pierde «Muros» (31)

    assert _en_la_posicion(_partida(11)) == [(EDIFICIO_1, 21), (EDIFICIO_2, 11)]
    assert _en_la_posicion(_partida(21)) == [(EDIFICIO_1, 21), (EDIFICIO_2, 11)]
    assert vigente.posicion(_partida(31)) is None


def test_la_posicion_cuya_partida_de_la_rama_modelo_se_retiro_sigue_con_sus_replicas_y_su_clave():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 31)  # rama modelo: el Edificio 3, el último del árbol

    publicar_sintetico(obra, modificado_en_opus())  # el Edificio 3 pierde «Muros» (31)

    assert _en_la_posicion(_partida(11)) == [(EDIFICIO_1, 21), (EDIFICIO_2, 11)]
    assert vigente.posicion(_partida(11)).clave == _partida(31).pk
    assert vigente.posicion(_partida(31)) is None


def test_la_posicion_va_en_el_orden_del_arbol_y_no_en_el_de_las_partidas():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)

    publicar_sintetico(obra, muros_del_edificio_1_al_2())  # «Muros» (21) pasa al Edificio 2

    assert _partida(21).pk < _partida(11).pk  # la de la rama modelo se creó antes que sus réplicas
    en_el_arbol = [(EDIFICIO_2, 11), (EDIFICIO_2, 21), (EDIFICIO_3, 31)]
    assert _en_la_posicion(_partida(11)) == en_el_arbol
    assert _en_la_posicion(_partida(21)) == en_el_arbol
    assert _en_la_posicion(_partida(31)) == en_el_arbol


@contextmanager
def _filas_de_cada_consulta():
    """Las filas que trae cada consulta de adentro. Contar consultas no delataría una que lee
    todo el presupuesto: también es una sola."""
    filas = []

    def anotar(execute, sql, params, many, context):
        resultado = execute(sql, params, many, context)
        filas.append(context["cursor"].rowcount)
        return resultado

    with connection.execute_wrapper(anotar):
        yield filas


def test_la_posicion_no_lee_mas_filas_que_las_partidas_de_su_posicion():
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 23, 21)  # seis partidas, tres por posición
    muros = _partida(11)

    with _filas_de_cada_consulta() as filas:
        posicion = vigente.posicion(muros)

    assert [q.renglon.opus_id for q in posicion.partidas] == [21, 11, 31]
    assert max(filas) <= 3
    # El control: la misma medición sí ve las seis cuando se leen todas las posiciones.
    with _filas_de_cada_consulta() as filas_de_todas:
        vigente.posiciones(presupuesto)
    assert max(filas_de_todas) == 6


def test_con_una_retirada_la_posicion_no_lee_mas_filas_que_las_de_su_posicion():
    """El Edificio 3 pierde «Muros»: su partida se retira y la consulta aún la trae, porque lee las
    de su posición, vigentes o retiradas, y de ahí saca las vigentes."""
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 31, 33)  # seis partidas, tres por posición
    publicar_sintetico(obra, modificado_en_opus())
    muros = _partida(11)

    with _filas_de_cada_consulta() as filas:
        posicion = vigente.posicion(muros)

    # Dos vigentes de las tres que trae: la retirada no sale.
    assert [q.renglon.opus_id for q in posicion.partidas] == [21, 11]
    assert max(filas) <= 3
    # El control: la misma medición sí ve las cinco vigentes en todas las posiciones.
    with _filas_de_cada_consulta() as filas_de_todas:
        vigente.posiciones(presupuesto)
    assert max(filas_de_todas) == 5


# Si admite cargos: una sola pregunta para partidas de cualquier presupuesto de la obra.


def _cargos(obra, *opus_ids):
    cargos = vigente.admite_cargos(obra, [_partida(i) for i in opus_ids])
    return {p.renglon.opus_id: cargo for p, cargo in cargos.items()}


def test_una_partida_vigente_admite_cargos_y_una_retirada_no():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)

    publicar_sintetico(obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»; su lote, no

    assert _cargos(obra, 21, 11, 31) == {
        21: Cargo.ADMITE,
        11: Cargo.ADMITE,
        31: Cargo.PARTIDA_RETIRADA,
    }


def test_si_se_retira_el_lote_de_la_partida_el_motivo_es_el_lote():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)

    publicar_sintetico(obra, edificio_4_en_lugar_del_3())  # el Edificio 3 sale con su «Muros»

    assert _cargos(obra, 21, 31) == {21: Cargo.ADMITE, 31: Cargo.LOTE_RETIRADO}


def test_un_cargo_a_un_lote_retirado_no_se_admite_aunque_la_partida_siga_vigente():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)
    lote_del_3 = _partida(31).lote

    publicar_sintetico(obra, muros_del_3_en_el_edificio_4())  # el lote del 3 sale; Muros, no
    muros_del_3 = _partida(31)
    de_hoy = muros_del_3.lote

    # Un cargo nuevo va al lote de hoy; uno ya hecho (la requisición) guarda el suyo.
    cargos = vigente.admite_cargos(
        obra, [muros_del_3, (muros_del_3, lote_del_3), (muros_del_3, de_hoy.pk)]
    )

    assert de_hoy.nombre == "Entrega de Edificio 4"
    assert list(cargos.values()) == [Cargo.ADMITE, Cargo.LOTE_RETIRADO, Cargo.ADMITE]


def test_un_cargo_guardado_a_un_lote_vigente_admite_aunque_sea_el_de_hoy_de_otra_partida(
    django_assert_num_queries,
):
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)
    lote_del_1 = _partida(21).lote

    publicar_sintetico(obra, muros_del_edificio_1_al_2())  # «Muros» (21) pasa al Edificio 2
    _elegidas(presupuesto, 23)  # «Cimentación» del Edificio 1
    muros, cimentacion = _partida(21), _partida(23)
    guardado = (muros, lote_del_1)  # el renglón de requisición guardado antes del cambio

    solo = vigente.admite_cargos(obra, [guardado])
    with django_assert_num_queries(1):  # su lote es el de hoy de Cimentación: no se consulta
        juntos = vigente.admite_cargos(obra, [guardado, cimentacion])
    al_reves = vigente.admite_cargos(obra, [cimentacion, guardado])

    assert cimentacion.lote == lote_del_1
    assert solo == {guardado: Cargo.ADMITE}
    assert juntos == al_reves == {guardado: Cargo.ADMITE, cimentacion: Cargo.ADMITE}


def test_un_cargo_guardado_a_un_lote_retirado_no_admite_aunque_sea_el_de_hoy_de_otra_partida():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)
    lote_del_3 = _partida(31).lote

    publicar_sintetico(obra, edificio_4_en_lugar_del_3())  # el Edificio 3 sale con su «Muros»
    muros_del_1, muros_del_3 = _partida(21), _partida(31)
    guardado = (muros_del_1, lote_del_3)

    cargos = vigente.admite_cargos(obra, [guardado, muros_del_3])

    assert muros_del_3.lote == lote_del_3  # su lote de hoy, retirado como ella
    assert cargos == {guardado: Cargo.LOTE_RETIRADO, muros_del_3: Cargo.LOTE_RETIRADO}


def test_un_cargo_guardado_al_lote_vigente_de_una_partida_retirada_admite():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)
    lote_del_3 = _partida(31).lote

    publicar_sintetico(obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»; su lote, no
    muros_del_1, muros_del_3 = _partida(21), _partida(31)
    guardado = (muros_del_1, lote_del_3)

    solo = vigente.admite_cargos(obra, [guardado])
    juntos = vigente.admite_cargos(obra, [guardado, muros_del_3])

    assert muros_del_3.lote == lote_del_3
    assert solo == {guardado: Cargo.ADMITE}
    assert juntos == {guardado: Cargo.ADMITE, muros_del_3: Cargo.PARTIDA_RETIRADA}


def test_sin_lotes_solo_cuenta_la_partida():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra).presupuesto
    _elegidas(presupuesto, 21, 31)

    publicar_sintetico(obra, modificado_en_opus())

    assert _cargos(obra, 21, 31) == {21: Cargo.ADMITE, 31: Cargo.PARTIDA_RETIRADA}


def test_una_sola_consulta_para_partidas_de_varios_presupuestos_y_de_otra_obra(
    django_assert_num_queries,
):
    obra, otra = crear_obra(), crear_obra("Otra obra")
    vivienda = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    urbanizacion = publicar_sintetico(obra, de_otro_archivo()).presupuesto  # sin lotes
    ajeno = publicar_sintetico(otra).presupuesto
    _elegidas(vivienda, 21)
    _elegidas(urbanizacion, 23)
    _elegidas(ajeno, 13)
    elegidas = [_partida(31, vivienda), _partida(23, urbanizacion), _partida(13, ajeno)]

    with django_assert_num_queries(1):
        cargos = vigente.admite_cargos(obra, elegidas)

    assert [cargos[p] for p in elegidas] == [Cargo.ADMITE, Cargo.ADMITE, Cargo.DE_OTRA_OBRA]


# La ruta de cada partida dentro de su lote.


def _rutas(presupuesto):
    """(lote, [descripción de cada nodo de la ruta]) de cada partida vigente."""
    return [
        (p.lote.nombre if p.lote else None, [n.descripcion for n in ruta])
        for p, ruta in vigente.rutas_en_el_lote(presupuesto).items()
    ]


def test_la_ruta_en_el_lote_va_de_debajo_del_lote_a_la_partida():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)  # Muros, y sus réplicas

    publicar_sintetico(obra, muros_dentro_de_la_cimentacion())  # la del Edificio 1, en Cimentación

    assert _rutas(presupuesto) == [
        (EDIFICIO_1, ["Cimentación", "Muros"]),
        (EDIFICIO_2, ["Muros"]),
        (EDIFICIO_3, ["Muros"]),
    ]


def test_la_partida_que_es_el_agrupador_de_su_lote_es_toda_su_ruta():
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 20)  # el Edificio 1 mismo, y sus réplicas

    assert _rutas(presupuesto) == [(e, [e]) for e in (EDIFICIO_1, EDIFICIO_2, EDIFICIO_3)]


def test_sin_lotes_la_ruta_va_de_debajo_del_catalogo_a_la_partida():
    presupuesto = publicar_sintetico(crear_obra()).presupuesto
    _elegidas(presupuesto, 10, 21)

    assert _rutas(presupuesto) == [
        (None, ["Vivienda vertical", EDIFICIO_1, "Muros"]),
        (None, ["Vivienda vertical", EDIFICIO_2]),
    ]


# Lo que otra app necesita para nombrar una partida y su lote.


def test_las_vigentes_y_las_retiradas_salen_en_una_consulta_como_cada_una(
    django_assert_num_queries,
):
    """Las vigentes como las da `partidas` (en el orden del árbol, con su lugar) y las retiradas
    como `partidas_retiradas`: también las de varios conceptos, vigente la que conserva alguno."""
    obra = crear_obra()
    control = crear_usuario("control")
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=3)
    contraligas = [concepto_de_la_cimentacion(1, c) for c in CONTRALIGAS]
    partidas.juntar(
        control, presupuesto, [renglon_de_opus(presupuesto, i) for i in contraligas], "Contraligas"
    )
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, losa(1, 1))])
    # Se va el Edificio 3, y al 2 le quedan dos de sus cuatro contraligas.
    sin_dos = [concepto_de_la_cimentacion(2, c) for c in CONTRALIGAS[:2]]
    publicar_sintetico(obra, con_cimentacion_y_losas(3, sin_edificios=(3,), sin_conceptos=sin_dos))

    with django_assert_num_queries(2):  # la versión vigente y las partidas
        vigentes, retiradas = vigente.partidas_y_retiradas(presupuesto)
        nombres = [str(p) for p in [*vigentes, *retiradas]]

    assert [(p, p.orden, p.fin) for p in vigentes] == [
        (p, p.orden, p.fin) for p in vigente.partidas(presupuesto)
    ]
    assert sorted(retiradas, key=lambda p: p.pk) == sorted(
        vigente.partidas_retiradas(presupuesto), key=lambda p: p.pk
    )
    assert all(p.orden is None and p.fin is None for p in retiradas)
    # Control: las del Edificio 3 se retiraron, la de varios conceptos del 2 sigue con dos.
    assert (len(vigentes), len(retiradas)) == (4, 2)
    assert sum(" · Entrega de Edificio 3" in n for n in nombres) == 2


def test_las_partidas_de_la_obra_se_nombran_sin_mas_consultas(django_assert_num_queries):
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _elegidas(presupuesto, 21)
    publicar_sintetico(obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»

    with django_assert_num_queries(1):
        nombres = sorted((str(p), p.presupuesto.nombre) for p in vigente.partidas_de_la_obra(obra))

    # Con la retirada, que se busca por la URL para decir que ya no admite cargos.
    assert nombres == [
        (f"Muros · {e}", presupuesto.nombre) for e in (EDIFICIO_1, EDIFICIO_2, EDIFICIO_3)
    ]


def test_si_hay_partidas_vigentes_en_la_obra_se_sabe_en_una_consulta(django_assert_num_queries):
    obra = crear_obra()
    assert not vigente.hay_partidas(obra)  # sin presupuesto
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    assert not vigente.hay_partidas(obra)  # sin partidas de control
    _elegidas(presupuesto, 21)

    with django_assert_num_queries(1):
        assert vigente.hay_partidas(obra)
    assert not vigente.hay_partidas(crear_obra("Otra"))

    # Una obra cuya única partida («Muros» del Edificio 3, sin lotes) quedó retirada.
    con_la_retirada = crear_obra("Con la partida retirada")
    _elegidas(publicar_sintetico(con_la_retirada).presupuesto, 31)
    assert vigente.hay_partidas(con_la_retirada)
    publicar_sintetico(con_la_retirada, modificado_en_opus())
    assert not vigente.hay_partidas(con_la_retirada)


# La versión vigente tiene una sola verdad: el FK del presupuesto, leído fresco de la base.


def test_una_instancia_vieja_del_presupuesto_lee_la_vigente_de_la_base():
    obra = crear_obra()
    vieja = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    assert vieja.vigente.numero == 1

    publicar_sintetico(obra, edificio_4_en_lugar_del_3())

    assert [lote.nombre for lote in vigente.lotes(vieja)] == [
        EDIFICIO_1,
        EDIFICIO_2,
        "Entrega de Edificio 4",
    ]
    assert [lote.nombre for lote in vigente.lotes_retirados(vieja)] == [EDIFICIO_3]
    assert [p.vigente.numero for p in vigente.presupuestos(obra)] == [2]


def test_los_lugares_de_lotes_de_varios_presupuestos_siguen_el_orden_comun_en_una_consulta(
    django_assert_num_queries,
):
    # «Prototipo 2» se da de alta después que «Prototipo 10»: el orden de alta (y el número
    # interno) pondría primero al 10; el común, al 2.
    obra = crear_obra()
    presupuestos = de_los_cuatro_presupuestos(obra, "Prototipo 10", "Prototipo 2")
    diez, dos = presupuestos["Prototipo 10"], presupuestos["Prototipo 2"]
    # «Prototipo 10» cambia su Edificio 3 por el 4: el 3 se retira.
    renglones = renglones_con_el_4_en_lugar_del_3()
    publicar_sintetico(obra, archivo_de_los_cuatro("Prototipo 10", renglones=renglones))
    del_diez = vigente.lotes(diez)
    primero, segundo, tercero = vigente.lotes(dos)
    (retirado,) = vigente.lotes_retirados(diez)
    assert diez.pk < dos.pk

    with django_assert_num_queries(1) as consultas:
        lugares = vigente.lugares_de_los_lotes([*del_diez, tercero, retirado, primero.pk])

    # Presupuesto por presupuesto en el orden común, cada uno en el orden del árbol; ni el
    # retirado ni el que no se pidió.
    assert sorted(lugares, key=lugares.get) == [primero.pk, tercero.pk, *(x.pk for x in del_diez)]
    assert len(del_diez) == 3 and segundo.pk not in lugares  # el segundo, vigente: no se pidió
    # Trae solo lo que usa: ni la descripción del renglón ni el origen y las resoluciones de la
    # versión (dos JSON), que con los lotes de varios contratos son muchas filas.
    (consulta,) = consultas.captured_queries
    assert '"nivel_de_lotificacion"' in consulta["sql"] and '"nombre"' in consulta["sql"]
    for de_mas in ('"descripcion"', '"origen"', '"resoluciones"'):
        assert de_mas not in consulta["sql"]
    with django_assert_num_queries(0):
        assert vigente.lugares_de_los_lotes([]) == {}


def test_mientras_se_publica_una_version_todo_responde_sobre_la_misma_vigente(monkeypatch):
    # La publicación ya escribió la versión nueva pero todavía no la hace vigente (al lotificar):
    # quien pregunte en ese momento ve la anterior completa, no una mezcla de las dos.
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    visto = []
    lotificar = lotificacion.lotificar

    def lotificar_y_ver(*args, **kwargs):
        visto.append(
            (
                [p.vigente.numero for p in vigente.presupuestos(obra)],
                [lote.nombre for lote in vigente.lotes(presupuesto)],
                [lote.nombre for lote in vigente.lotes_retirados(presupuesto)],
            )
        )
        return lotificar(*args, **kwargs)

    monkeypatch.setattr(lotificacion, "lotificar", lotificar_y_ver)

    publicar_sintetico(obra, edificio_4_en_lugar_del_3())

    assert visto == [([1], [EDIFICIO_1, EDIFICIO_2, EDIFICIO_3], [])]

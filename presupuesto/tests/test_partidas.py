"""Partidas de control: rama modelo, réplica por posición, sin anidar y pendientes (#35)."""

import importlib
from decimal import Decimal as D

import pytest
from django.apps import apps

from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from presupuesto import lotificacion, partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.publicacion import revisar, subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    con_nombres,
    de_otro_archivo,
    edificio_3_dentro_del_1,
    edificio_4_en_lugar_del_3,
    modificado_en_opus,
    muros_del_edificio_1_al_2,
    muros_dentro_de_la_cimentacion,
    publicar_sintetico,
    renglon_de_opus,
    usos_dobles,
)

pytestmark = pytest.mark.django_db

# En el sintético, cada «Entrega de Edificio n» (nivel 2) tiene «Cimentación» y «Muros» (nivel 3).
# Edificio 1 = 20 (Muros 21, Cimentación 23), Edificio 2 = 10 (11, 13), Edificio 3 = 30 (31, 33).
EDIFICIO_1, EDIFICIO_2, EDIFICIO_3 = (
    "Entrega de Edificio 1",
    "Entrega de Edificio 2",
    "Entrega de Edificio 3",
)


@pytest.fixture
def control():
    return crear_usuario("control")


def _con_lotes():
    return publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto


def _renglones(presupuesto, *opus_ids):
    return [renglon_de_opus(presupuesto, opus_id) for opus_id in opus_ids]


def _vistas(presupuesto):
    """(lote, opus_id) de cada partida vigente, en el orden del árbol."""
    return [
        (p.lote.nombre if p.lote else None, p.renglon.opus_id)
        for p in vigente.partidas(presupuesto)
    ]


def test_elegir_en_la_rama_modelo_replica_la_partida_en_cada_lote_por_su_posicion(control):
    # Cada edificio tiene dos «Muros» hermanos: el de la cimentación (23, Indice 1) y el 21
    # (Indice 2). La réplica del segundo cae en el segundo de cada lote, no en el primero que se
    # llama igual.
    presupuesto = publicar_sintetico(
        crear_obra(), con_nombres(cimentacion="Muros"), nivel_de_lotificacion=2
    ).presupuesto

    partidas.elegir(control, presupuesto, _renglones(presupuesto, 21))

    assert _vistas(presupuesto) == [(EDIFICIO_1, 21), (EDIFICIO_2, 11), (EDIFICIO_3, 31)]


def test_elegir_un_agrupador_dentro_de_una_partida_ya_elegida_se_rechaza(control):
    presupuesto = publicar_sintetico(crear_obra()).presupuesto  # sin lotes: el árbol completo
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 20))

    with pytest.raises(partidas.EleccionRechazada, match="«Muros» está dentro de la partida"):
        partidas.elegir(control, presupuesto, _renglones(presupuesto, 21))
    with pytest.raises(partidas.EleccionRechazada, match="contiene la partida"):
        partidas.elegir(control, presupuesto, _renglones(presupuesto, 3))

    assert _vistas(presupuesto) == [(None, 20)]


def test_tampoco_se_anidan_dos_agrupadores_elegidos_juntos(control):
    presupuesto = publicar_sintetico(crear_obra()).presupuesto

    with pytest.raises(partidas.EleccionRechazada, match="dentro de la partida"):
        partidas.elegir(control, presupuesto, _renglones(presupuesto, 10, 11))

    assert _vistas(presupuesto) == []


def _muros_de_carga_en_el_edificio_3() -> bytes:
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] == 31:
            renglon["Descripcion"] = "Muros de carga"
    return archivo_sintetico(renglones=renglones)


def _pendientes(presupuesto):
    """(lote, opus_id) de cada concepto sin partida."""
    return [
        (c.lote.nombre if c.lote else None, c.nodo.opus_id)
        for c in partidas.pendientes(presupuesto).conceptos
    ]


def test_lo_que_no_casa_en_un_lote_queda_pendiente_solo_en_ese_lote(control):
    presupuesto = publicar_sintetico(
        crear_obra(), _muros_de_carga_en_el_edificio_3(), nivel_de_lotificacion=2
    ).presupuesto

    eleccion = partidas.elegir(control, presupuesto, _renglones(presupuesto, 23, 21))

    assert [(lote.nombre, p.renglon.opus_id) for lote, p in eleccion.sin_casar] == [
        (EDIFICIO_3, 21)
    ]
    assert len(eleccion.creadas) == 5
    assert _pendientes(presupuesto) == [(EDIFICIO_3, 32)]


def test_las_partidas_se_heredan_por_id_y_los_conceptos_nuevos_bajo_una_partida_son_suyos(control):
    presupuesto = _con_lotes()
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 23, 21))
    assert not partidas.pendientes(presupuesto)

    # Edificio 3 pierde «Muros» (31 y su concepto 32); Edificio 1 gana el muro 40 bajo «Muros».
    publicar_sintetico(presupuesto.obra, modificado_en_opus())

    assert _vistas(presupuesto) == [
        (EDIFICIO_1, 23),
        (EDIFICIO_1, 21),
        (EDIFICIO_2, 13),
        (EDIFICIO_2, 11),
        (EDIFICIO_3, 33),
    ]
    pendientes = partidas.pendientes(presupuesto)
    assert pendientes.conceptos == []
    assert [(p.lote.nombre, p.renglon.opus_id) for p in pendientes.retiradas] == [(EDIFICIO_3, 31)]


def test_compras_lee_cada_partida_con_su_lote_y_la_explosion_de_insumos(control):
    presupuesto = _con_lotes()
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 23, 21))

    explosiones = vigente.explosion_por_partida(vigente.partidas(presupuesto))

    assert [(p.lote.nombre, p.renglon.opus_id) for p in explosiones] == _vistas(presupuesto)
    muros_del_2 = next(p for p in explosiones if p.renglon.opus_id == 11)
    # 40 m2 de muro: mortero 0.02 m3 (cemento 5, arena 1), cuadrilla 0.1, revolvedora 0.05.
    assert [(i.insumo.clave, i.cantidad, i.importe) for i in explosiones[muros_del_2]] == [
        ("EQ-REV", D("2"), D("200")),
        ("HE-MEN", None, D("96")),
        ("MAT-ARE", D("0.8"), D("240")),
        ("MAT-CEM", D("4"), D("800")),
        ("MO-ALB", D("4"), D("2000")),
        ("MO-PEON", D("4"), D("1200")),
    ]
    # Las partidas cubren todo el presupuesto: suman lo mismo que la explosión de la raíz.
    total = sum(i.importe for insumos in explosiones.values() for i in insumos)
    assert total == sum(i.importe for i in vigente.explosion_del_presupuesto(presupuesto))


@pytest.fixture
def requisiciones():
    """Doble de las requisiciones de #36: los pk de las partidas con algo requisitado."""
    with usos_dobles("partidas", "requisiciones") as cargadas:
        yield cargadas["requisiciones"]


def test_quitar_una_partida_de_la_rama_modelo_quita_sus_replicas(control, requisiciones):
    presupuesto = _con_lotes()
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 23, 21))
    muros = PartidaDeControl.objects.get(renglon__opus_id=21)

    partidas.quitar(control, muros)

    assert _vistas(presupuesto) == [(EDIFICIO_1, 23), (EDIFICIO_2, 13), (EDIFICIO_3, 33)]
    assert _pendientes(presupuesto) == [(EDIFICIO_1, 22), (EDIFICIO_2, 12), (EDIFICIO_3, 32)]


def test_quitar_una_partida_de_otro_lote_solo_la_quita_ahi(control, requisiciones):
    presupuesto = _con_lotes()
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 21))

    partidas.quitar(control, PartidaDeControl.objects.get(renglon__opus_id=31))

    assert _vistas(presupuesto) == [(EDIFICIO_1, 21), (EDIFICIO_2, 11)]


def test_no_se_quita_una_partida_con_requisiciones_ni_la_de_la_rama_modelo_si_una_replica_tiene(
    control, requisiciones
):
    presupuesto = _con_lotes()
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 21))
    requisiciones.add(PartidaDeControl.objects.get(renglon__opus_id=31).pk)

    with pytest.raises(
        partidas.QuitarRechazado, match="«Muros · Entrega de Edificio 3» tiene requisiciones"
    ):
        partidas.quitar(control, PartidaDeControl.objects.get(renglon__opus_id=21))
    with pytest.raises(partidas.QuitarRechazado, match="tiene requisiciones"):
        partidas.quitar(control, PartidaDeControl.objects.get(renglon__opus_id=31))

    assert len(vigente.partidas(presupuesto)) == 3
    assert list(partidas.usos(presupuesto).values()) == [["requisiciones"]]


def test_con_partidas_de_control_no_se_cambia_el_nivel_de_lotificacion(control):
    presupuesto = _con_lotes()
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 21))
    administrador = crear_administrador()

    with pytest.raises(lotificacion.CambioDeNivelRechazado, match="3 partidas de control"):
        lotificacion.cambiar_nivel(administrador, presupuesto, 3)
    assert len(vigente.lotes(presupuesto)) == 3

    partidas.quitar(control, PartidaDeControl.objects.get(renglon__opus_id=21))
    lotificacion.cambiar_nivel(administrador, presupuesto, 3)

    assert len(vigente.lotes(presupuesto)) == 6


def test_un_lote_nuevo_en_una_version_recibe_las_partidas_de_la_rama_modelo(control):
    presupuesto = _con_lotes()
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 23, 21))

    publicar_sintetico(presupuesto.obra, edificio_4_en_lugar_del_3())

    assert _vistas(presupuesto)[-2:] == [
        ("Entrega de Edificio 4", 53),
        ("Entrega de Edificio 4", 51),
    ]
    pendientes = partidas.pendientes(presupuesto)
    assert pendientes.conceptos == []
    assert [p.renglon.opus_id for p in pendientes.retiradas] == [31, 33]


def test_con_lotes_una_partida_no_agrupa_varios_lotes(control):
    presupuesto = _con_lotes()

    with pytest.raises(partidas.EleccionRechazada, match="«Vivienda vertical» agrupa varios lotes"):
        partidas.elegir(control, presupuesto, _renglones(presupuesto, 3))

    assert _vistas(presupuesto) == []
    # Control: un agrupador dentro de un lote sí se elige.
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 21))
    assert _vistas(presupuesto)[0] == (EDIFICIO_1, 21)


def test_compras_ve_las_partidas_retiradas_aparte(control):
    presupuesto = _con_lotes()
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 21))

    publicar_sintetico(presupuesto.obra, modificado_en_opus())

    assert [
        (p.lote.nombre, p.renglon.opus_id) for p in vigente.partidas_retiradas(presupuesto)
    ] == [(EDIFICIO_3, 31)]
    todas = [*vigente.partidas(presupuesto), *vigente.partidas_retiradas(presupuesto)]
    assert [p.renglon.opus_id for p in vigente.explosion_por_partida(todas)] == [21, 11]


def test_una_partida_de_la_rama_modelo_que_cambia_de_lote_no_impide_publicar(control):
    presupuesto = _con_lotes()
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 21))

    # «Muros» del Edificio 1 (la rama modelo) pasa al Edificio 2: la versión y las siguientes se
    # publican, y la partida queda en su lote nuevo.
    publicar_sintetico(presupuesto.obra, muros_del_edificio_1_al_2())
    tercera = publicar_sintetico(presupuesto.obra, muros_del_edificio_1_al_2())

    assert presupuesto.versiones.get(numero=3) == tercera
    assert _vistas(presupuesto) == [(EDIFICIO_2, 11), (EDIFICIO_2, 21), (EDIFICIO_3, 31)]


def test_la_partida_que_sale_de_la_rama_modelo_queda_pendiente(control):
    presupuesto = _con_lotes()
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 23, 21))
    assert not partidas.pendientes(presupuesto)

    publicar_sintetico(presupuesto.obra, muros_del_edificio_1_al_2())

    pendientes = partidas.pendientes(presupuesto)
    assert [(p.lote.nombre, p.renglon.opus_id) for p in pendientes.fuera_de_la_rama_modelo] == [
        (EDIFICIO_2, 21)
    ]
    assert pendientes.conceptos == [] and pendientes.retiradas == []


def test_la_revision_avisa_toda_partida_que_sale_de_la_rama_modelo_y_quedan_las_con_replicas(
    control, requisiciones
):
    """Sin réplicas se avisa pero no queda pendiente: lo pendiente es parte de lo avisado."""
    presupuesto = _con_lotes()
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 23, 21))
    for replica in PartidaDeControl.objects.filter(renglon__opus_id__in=[13, 33]):
        partidas.quitar(control, replica)  # «Cimentación» se queda sin réplicas
    administrador = crear_administrador()
    renglones = opus_sintetico.renglones()
    for renglon in renglones:  # «Muros» y «Cimentación» del Edificio 1 pasan al 2
        if renglon["RenglonDePresupuestoId"] in (21, 23):
            renglon.update(RenglonPadreId=10, Indice=renglon["Indice"] + 2)
    movido = archivo_sintetico(renglones=renglones)
    # Un archivo que no mueve nada no avisa, con las dos partidas aún en la rama modelo.
    igual = subir(administrador, presupuesto.obra, "igual.json.gz", archivo_sintetico())
    assert revisar(igual, presupuesto).fuera_de_la_rama_modelo == []

    revision = revisar(
        subir(administrador, presupuesto.obra, "movido.json.gz", movido), presupuesto
    )
    publicar_sintetico(presupuesto.obra, movido)

    assert [str(p) for p in revision.fuera_de_la_rama_modelo] == [
        "Muros · Entrega de Edificio 1",
        "Cimentación · Entrega de Edificio 1",
    ]
    pendientes = partidas.pendientes(presupuesto).fuera_de_la_rama_modelo
    assert [(p.lote.nombre, p.renglon.opus_id) for p in pendientes] == [(EDIFICIO_2, 21)]


def test_un_lote_nuevo_ya_no_recibe_la_partida_que_salio_de_la_rama_modelo(control):
    presupuesto = _con_lotes()
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 23, 21))
    publicar_sintetico(presupuesto.obra, muros_del_edificio_1_al_2())

    # Edificio 4 en lugar del 3, con «Muros» todavía en el Edificio 2.
    renglones = []
    for renglon in opus_sintetico.renglones():
        rid = renglon["RenglonDePresupuestoId"]
        if rid == 21:
            renglon.update(RenglonPadreId=10, Indice=3)
        if 30 <= rid <= 34:
            renglon = {**renglon, "RenglonDePresupuestoId": rid + 20}
            if renglon["RenglonPadreId"] != 3:
                renglon["RenglonPadreId"] += 20
            if rid == 30:
                renglon["Descripcion"] = "Entrega de Edificio 4"
        renglones.append(renglon)
    publicar_sintetico(presupuesto.obra, archivo_sintetico(renglones=renglones))

    assert _vistas(presupuesto)[-1:] == [("Entrega de Edificio 4", 53)]


def _anidadas(anidadas):
    return [(str(a.partida), str(a.contenedora)) for a in anidadas]


def test_la_revision_avisa_de_anidadas_lo_mismo_que_despues_no_cuenta_en_la_explosion(control):
    presupuesto = _con_lotes()
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 23, 21))
    cimentacion = PartidaDeControl.objects.get(renglon__opus_id=23)
    antes = vigente.explosion_por_partida([cimentacion])[cimentacion]
    administrador = crear_administrador()

    archivo = subir(
        administrador, presupuesto.obra, "anidada.json.gz", muros_dentro_de_la_cimentacion()
    )
    revision = revisar(archivo, presupuesto)
    publicar_sintetico(presupuesto.obra, muros_dentro_de_la_cimentacion())

    assert _anidadas(revision.anidadas) == [
        ("Muros · Entrega de Edificio 1", "Cimentación · Entrega de Edificio 1")
    ]
    assert revision.errores == []  # No impide publicar: queda pendiente.
    assert [
        (a.partida.renglon.opus_id, a.contenedora.renglon.opus_id)
        for a in partidas.pendientes(presupuesto).anidadas
    ] == [(21, 23)]
    # Lo de «Muros» no cuenta en la «Cimentación» que ahora lo contiene.
    assert vigente.explosion_por_partida([cimentacion])[cimentacion] == antes
    igual = subir(administrador, presupuesto.obra, "igual.json.gz", archivo_sintetico())
    assert revisar(igual, presupuesto).anidadas == []


def test_la_partida_que_queda_dentro_de_otra_al_publicar_queda_pendiente(control):
    presupuesto = _con_lotes()
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 23, 21))

    publicar_sintetico(presupuesto.obra, muros_dentro_de_la_cimentacion())

    pendientes = partidas.pendientes(presupuesto)
    assert _anidadas(pendientes.anidadas) == [
        ("Muros · Entrega de Edificio 1", "Cimentación · Entrega de Edificio 1")
    ]
    assert pendientes
    assert pendientes.conceptos == [] and pendientes.retiradas == []

    # Quitar la de adentro lo resuelve.
    partidas.quitar(control, PartidaDeControl.objects.get(renglon__opus_id=21))
    assert partidas.pendientes(presupuesto).anidadas == []


def test_un_lote_que_sale_del_nivel_de_lotificacion_queda_retirado_y_lo_suyo_pasa_al_del_nivel(
    control,
):
    """Los lotes vigentes nunca se anidan: el Edificio 3 dentro del 1 deja de ser lote."""
    presupuesto = _con_lotes()
    partidas.elegir(control, presupuesto, _renglones(presupuesto, 21))
    muros_del_3 = PartidaDeControl.objects.get(renglon__opus_id=31)
    lote_del_3 = muros_del_3.lote

    publicar_sintetico(presupuesto.obra, edificio_3_dentro_del_1())

    assert [lote.nombre for lote in vigente.lotes(presupuesto)] == [EDIFICIO_1, EDIFICIO_2]
    assert [lote.nombre for lote in vigente.lotes_retirados(presupuesto)] == [EDIFICIO_3]
    assert _vistas(presupuesto) == [(EDIFICIO_1, 21), (EDIFICIO_1, 31), (EDIFICIO_2, 11)]
    assert _pendientes(presupuesto) == [(EDIFICIO_1, 24), (EDIFICIO_1, 34), (EDIFICIO_2, 14)]
    # Lo cargado al Edificio 3 lo conserva; no admite cargos nuevos.
    assert vigente.admite_cargos(presupuesto.obra, [muros_del_3, (muros_del_3, lote_del_3)]) == {
        muros_del_3: vigente.Cargo.ADMITE,
        (muros_del_3, lote_del_3): vigente.Cargo.LOTE_RETIRADO,
    }
    agrupadores = [o for o in partidas.rama(presupuesto).opciones if not o.es_concepto]
    assert [o.nodo.opus_id for o in agrupadores][:3] == [20, 23, 21]


def test_la_raiz_no_se_elige_como_partida_y_el_catalogo_si(control):
    # Sin lotes ni partidas, la raíz sería una partida con todo el presupuesto.
    presupuesto = publicar_sintetico(crear_obra()).presupuesto

    with pytest.raises(partidas.EleccionRechazada) as rechazo:
        partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 1)])
    assert str(rechazo.value) == "«Arboleda sintético» no es un agrupador ni un concepto."
    assert vigente.partidas(presupuesto) == []

    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 2)])
    assert [p.renglon.opus_id for p in vigente.partidas(presupuesto)] == [2]


def test_un_concepto_retirado_no_se_elige_y_el_mensaje_lo_nombra_con_su_agrupador(control):
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    publicar_sintetico(obra, modificado_en_opus())  # el Edificio 3 pierde «Muros» (31 y 32)

    with pytest.raises(partidas.EleccionRechazada) as rechazo:
        partidas.elegir(
            control,
            presupuesto,
            [renglon_de_opus(presupuesto, 32), renglon_de_opus(presupuesto, 31)],
        )

    # El concepto, con su agrupador; el agrupador, como siempre.
    assert str(rechazo.value) == (
        "«Muros › Muro de block» no está en la versión vigente; "
        f"«{renglon_de_opus(presupuesto, 31)}» no está en la versión vigente."
    )
    assert vigente.partidas(presupuesto) == []


def _con_un_concepto_despues_de_un_subagrupador() -> bytes:
    """El sintético con «Muros» del Edificio 1 (21, con su concepto 22) dentro de su
    «Cimentación» (23) y antes del Firme (24): «Cimentación» tiene un subagrupador y, después,
    un concepto propio."""
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] == 21:
            renglon.update(RenglonPadreId=23, Indice=1, Nivel=4)
        if renglon["RenglonDePresupuestoId"] == 22:
            renglon.update(Nivel=5)
        if renglon["RenglonDePresupuestoId"] == 24:
            renglon.update(Indice=2)
    return archivo_sintetico(renglones=renglones)


def test_la_rama_pliega_cada_concepto_con_su_agrupador_aunque_venga_despues_de_un_subagrupador():
    presupuesto = publicar_sintetico(
        crear_obra(), _con_un_concepto_despues_de_un_subagrupador(), nivel_de_lotificacion=2
    ).presupuesto

    rama = partidas.rama(presupuesto)

    assert [o.nodo.opus_id for o in rama.opciones] == [20, 23, 21, 22, 24]
    assert [
        (a.opcion.nodo.opus_id, [c.nodo.opus_id for c in a.conceptos]) for a in rama.agrupadores
    ] == [(20, []), (23, [24]), (21, [22])]


def _dos_presupuestos(control):
    """Una obra con el sintético con lotes («Muros» elegido en la rama modelo, el Edificio 1, y
    replicado en el 2 y el 3) y una urbanización de otro archivo, sin lotes, con dos partidas.
    Devuelve la obra, los dos presupuestos y el de cada partida creada ({pk: presupuesto})."""
    obra = crear_obra()
    prototipo = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    urbanizacion = publicar_sintetico(obra, de_otro_archivo()).presupuesto
    del_prototipo = partidas.elegir(control, prototipo, _renglones(prototipo, 21)).creadas
    de_la_urbanizacion = partidas.elegir(
        control, urbanizacion, _renglones(urbanizacion, 10, 20)
    ).creadas
    esperados = {p.pk: prototipo for p in del_prototipo}
    esperados |= {p.pk: urbanizacion for p in de_la_urbanizacion}
    return obra, prototipo, urbanizacion, esperados


def test_cada_partida_guarda_su_presupuesto_al_elegirla_replicarla_y_publicar(control):
    obra, prototipo, urbanizacion, _ = _dos_presupuestos(control)

    publicar_sintetico(obra, edificio_4_en_lugar_del_3())  # el Edificio 4 recibe su réplica

    assert {
        (p.presupuesto, p.lote.nombre if p.lote else None, p.renglon.opus_id)
        for p in vigente.partidas_de_la_obra(obra)
    } == {
        (prototipo, EDIFICIO_1, 21),
        (prototipo, EDIFICIO_2, 11),
        (prototipo, EDIFICIO_3, 31),  # retirada: conserva el suyo
        (prototipo, "Entrega de Edificio 4", 51),
        (urbanizacion, None, 10),
        (urbanizacion, None, 20),
    }


def test_la_migracion_llena_el_presupuesto_de_las_partidas_que_ya_habia(control):
    obra, _, urbanizacion, esperados = _dos_presupuestos(control)
    # Una base de antes: ninguna lo tiene bien; las del prototipo dicen la urbanización.
    PartidaDeControl.objects.update(presupuesto=urbanizacion)
    migracion = importlib.import_module("presupuesto.migrations.0010_presupuesto_de_la_partida")

    migracion.llenar_presupuestos(apps, None)

    assert {p.pk: p.presupuesto for p in vigente.partidas_de_la_obra(obra)} == esperados

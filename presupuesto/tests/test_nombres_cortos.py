"""El nombre corto de una partida de control (spec #320, ADR 0018): control de obra lo pone en la
rama modelo («MURO N1 › Fierro», «Escaleras») y se replica por posición; sin él, la partida lleva
el nombre de Opus. Solo nombra: se cambia o se borra cuando sea, sin historial."""

import pytest

from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    CIMBRA,
    CONCRETO,
    MALLA,
    archivo_sintetico,
    concepto_del_muro,
    edificio_4_en_lugar_del_3,
    muro,
    prototipo_de_muros,
    publicar_sintetico,
    recursos_con,
    renglon_de_opus,
    usos_dobles,
)

pytestmark = pytest.mark.django_db

EDIFICIO = {n: f"Entrega de Edificio {n}" for n in (1, 2, 3)}


@pytest.fixture
def control():
    return crear_usuario("control")


def _partida(opus_id):
    return PartidaDeControl.objects.get(renglon__opus_id=opus_id)


def _nombres(presupuesto):
    """{opus_id: nombre} de cada partida vigente."""
    return {p.renglon.opus_id: p.nombre for p in vigente.partidas(presupuesto)}


def _el_muro_n1_en_conceptos_y_el_n2_entero(control, presupuesto, **opciones):
    """Elige en el Edificio 1 (la rama modelo) los tres conceptos de su «MURO N1» y el «MURO N2»
    entero (un agrupador); se replican en los demás edificios."""
    elegidos = [concepto_del_muro(1, 1, cual) for cual in (CIMBRA, MALLA, CONCRETO)]
    elegidos.append(muro(1, 2))
    partidas.elegir(
        control, presupuesto, [renglon_de_opus(presupuesto, i) for i in elegidos], **opciones
    )


def test_con_nombre_corto_un_agrupador_se_nombra_con_el_y_un_concepto_despues_de_su_agrupador(
    control,
):
    presupuesto = prototipo_de_muros(crear_obra(), edificios=2)
    _el_muro_n1_en_conceptos_y_el_n2_entero(control, presupuesto)

    partidas.nombrar(
        control,
        presupuesto,
        {
            _partida(concepto_del_muro(1, 1, MALLA)): "  Fierro \n",
            _partida(muro(1, 2)).pk: "Muro  del  segundo",
        },
    )

    nombres = _nombres(presupuesto)
    assert nombres[concepto_del_muro(1, 1, MALLA)] == "MURO N1 › Fierro"
    assert nombres[muro(1, 2)] == "Muro del segundo"
    # Sin nombre corto, el de Opus: el concepto con su agrupador.
    assert nombres[concepto_del_muro(1, 1, CIMBRA)] == "MURO N1 › Cimbra de muro"
    assert str(_partida(concepto_del_muro(1, 1, MALLA))) == f"MURO N1 › Fierro · {EDIFICIO[1]}"


def test_al_borrar_el_nombre_corto_vuelve_el_de_opus_y_un_texto_en_blanco_cuenta_como_vacio(
    control,
):
    presupuesto = prototipo_de_muros(crear_obra(), edificios=2)
    _el_muro_n1_en_conceptos_y_el_n2_entero(control, presupuesto)
    malla, muro_n2 = _partida(concepto_del_muro(1, 1, MALLA)), _partida(muro(1, 2))
    partidas.nombrar(control, presupuesto, {malla: "Fierro", muro_n2: "Muro del segundo"})

    partidas.nombrar(control, presupuesto, {malla: "", muro_n2: "  \n "})

    assert _partida(muro(1, 2)).nombre_corto == ""
    nombres = _nombres(presupuesto)
    assert nombres[concepto_del_muro(1, 1, MALLA)] == "MURO N1 › Malla electrosoldada en muro"
    assert nombres[muro(1, 2)] == "MURO N2"


@pytest.fixture
def cargadas():
    """Dobles de las requisiciones y el avance: {fuente: pk de las partidas con algo cargado}."""
    with usos_dobles("partidas", "requisiciones", "avance") as con_uso:
        yield con_uso


def _cortos(presupuesto, edificio):
    """{opus_id: nombre corto} de las partidas vigentes de ese edificio."""
    return {
        p.renglon.opus_id: p.nombre_corto
        for p in vigente.partidas(presupuesto)
        if p.renglon.opus_id // 1000 == edificio
    }


def test_nombrar_en_la_rama_modelo_cambia_tambien_las_replicas(control):
    presupuesto = prototipo_de_muros(crear_obra(), edificios=3)
    _el_muro_n1_en_conceptos_y_el_n2_entero(control, presupuesto)

    cambiadas = partidas.nombrar(
        control,
        presupuesto,
        {_partida(concepto_del_muro(1, 1, MALLA)): "Fierro", _partida(muro(1, 2)): "Escaleras"},
    )

    assert len(cambiadas) == 6  # las dos de la rama modelo y sus réplicas en los otros dos
    for e in (1, 2, 3):
        cortos = _cortos(presupuesto, e)
        assert (
            cortos[concepto_del_muro(e, 1, MALLA)],
            cortos[muro(e, 2)],
            cortos[concepto_del_muro(e, 1, CIMBRA)],
        ) == ("Fierro", "Escaleras", "")
    assert _nombres(presupuesto)[concepto_del_muro(3, 1, MALLA)] == "MURO N1 › Fierro"


def test_el_nombre_corto_de_una_replica_se_cambia_en_la_rama_modelo(control):
    presupuesto = prototipo_de_muros(crear_obra(), edificios=2)
    _el_muro_n1_en_conceptos_y_el_n2_entero(control, presupuesto)
    replica = _partida(concepto_del_muro(2, 1, MALLA))
    modelo = _partida(concepto_del_muro(1, 1, CIMBRA))

    with pytest.raises(partidas.NombreRechazado, match="se cambia en la rama modelo"):
        partidas.nombrar(control, presupuesto, {replica: "Fierro", modelo: "Molde"})

    # Todo o nada: tampoco cambió la de la rama modelo que venía junto.
    assert set(_cortos(presupuesto, 1).values()) | set(_cortos(presupuesto, 2).values()) == {""}
    partidas.nombrar(control, presupuesto, {modelo: "Molde"})  # control: la de la rama modelo sí
    assert _partida(concepto_del_muro(2, 1, CIMBRA)).nombre_corto == "Molde"


def test_una_partida_de_otro_presupuesto_no_se_nombra(control):
    presupuesto = prototipo_de_muros(crear_obra(), edificios=2)
    otro = prototipo_de_muros(crear_obra(nombre="Otra obra"), edificios=2)
    partidas.elegir(control, otro, [renglon_de_opus(otro, muro(1, 2))])
    _el_muro_n1_en_conceptos_y_el_n2_entero(control, presupuesto)
    ajena = PartidaDeControl.objects.get(renglon__presupuesto=otro, renglon__opus_id=muro(1, 2))
    propia = PartidaDeControl.objects.get(
        renglon__presupuesto=presupuesto, renglon__opus_id=muro(1, 2)
    )

    with pytest.raises(partidas.NombreRechazado, match=f"no es de {presupuesto}"):
        partidas.nombrar(control, presupuesto, {ajena: "Escaleras"})

    assert PartidaDeControl.objects.get(pk=ajena.pk).nombre_corto == ""
    partidas.nombrar(control, presupuesto, {propia: "Escaleras"})  # control: la propia sí
    assert PartidaDeControl.objects.get(pk=propia.pk).nombre_corto == "Escaleras"


def test_se_nombra_aunque_la_partida_tenga_requisiciones_o_avance(control, cargadas):
    presupuesto = prototipo_de_muros(crear_obra(), edificios=2)
    _el_muro_n1_en_conceptos_y_el_n2_entero(control, presupuesto)
    malla, muro_n2 = _partida(concepto_del_muro(1, 1, MALLA)), _partida(muro(1, 2))
    cargadas["requisiciones"].add(malla.pk)
    cargadas["avance"].add(_partida(muro(2, 2)).pk)  # el avance, en una réplica
    # Control: con esos usos, no se pueden quitar.
    with pytest.raises(partidas.QuitarRechazado, match="requisiciones"):
        partidas.quitar(control, malla)
    with pytest.raises(partidas.QuitarRechazado, match="avance"):
        partidas.quitar(control, muro_n2)

    partidas.nombrar(control, presupuesto, {malla: "Fierro", muro_n2: "Escaleras"})

    nombres = _nombres(presupuesto)
    assert nombres[concepto_del_muro(1, 1, MALLA)] == "MURO N1 › Fierro"
    assert nombres[muro(2, 2)] == "Escaleras"


# El sintético: Edificio 1 = 20 (Muros 21 con su muro de block 22, Cimentación 23), Edificio 2 =
# 10 (11, 12, 13), Edificio 3 = 30 (31, 32, 33).


def _block_y_cimientos(control):
    """Elige en el Edificio 1 el muro de block (un concepto) y la Cimentación (un agrupador), con
    nombre corto, y se replican en los Edificios 2 y 3. Devuelve el presupuesto."""
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    block, cimentacion = renglon_de_opus(presupuesto, 22), renglon_de_opus(presupuesto, 23)
    partidas.elegir(
        control,
        presupuesto,
        [block, cimentacion],
        nombres={block: " Block ", cimentacion.pk: "Cimientos"},
    )
    return presupuesto


def test_el_nombre_corto_puesto_al_elegir_llega_a_las_replicas(control):
    presupuesto = _block_y_cimientos(control)

    assert sorted(str(p) for p in vigente.partidas(presupuesto)) == [
        "Cimientos · Entrega de Edificio 1",
        "Cimientos · Entrega de Edificio 2",
        "Cimientos · Entrega de Edificio 3",
        "Muros › Block · Entrega de Edificio 1",
        "Muros › Block · Entrega de Edificio 2",
        "Muros › Block · Entrega de Edificio 3",
    ]


def test_las_replicas_de_un_lote_nuevo_copian_el_nombre_corto_al_publicar(control):
    presupuesto = _block_y_cimientos(control)

    publicar_sintetico(presupuesto.obra, edificio_4_en_lugar_del_3())

    del_4 = {
        p.renglon.opus_id: p
        for p in vigente.partidas(presupuesto)
        if p.lote.nombre == "Entrega de Edificio 4"
    }
    assert {opus_id: p.nombre for opus_id, p in del_4.items()} == {
        52: "Muros › Block",
        53: "Cimientos",
    }
    assert {p.modelo.renglon.opus_id for p in del_4.values()} == {22, 23}  # son réplicas


def test_el_nombre_corto_se_conserva_aunque_opus_renombre_el_renglon(control):
    presupuesto = _block_y_cimientos(control)

    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] in (13, 23, 33):
            renglon["Descripcion"] = "Cimentación corrida"
    publicar_sintetico(
        presupuesto.obra,
        archivo_sintetico(
            renglones=renglones, recursos=recursos_con("C-MURO", Descripcion="Muro de tabique")
        ),
    )

    assert _nombres_del_edificio_1(presupuesto) == {22: "Muros › Block", 23: "Cimientos"}
    # Control: Opus sí los renombró; sin nombre corto, se ven los nombres nuevos.
    modelos = [p for p in vigente.partidas(presupuesto) if p.modelo_id is None]
    partidas.nombrar(control, presupuesto, {p: "" for p in modelos})
    assert _nombres_del_edificio_1(presupuesto) == {
        22: "Muros › Muro de tabique",
        23: "Cimentación corrida",
    }


def _nombres_del_edificio_1(presupuesto):
    return {
        p.renglon.opus_id: p.nombre
        for p in vigente.partidas(presupuesto)
        if p.renglon.opus_id in (22, 23)
    }

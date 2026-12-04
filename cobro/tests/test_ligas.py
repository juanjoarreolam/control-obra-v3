"""La liga de los conceptos del contrato a posiciones y a planos de conjunto (#202).

El prototipo sintético (`prototipo_de_cuatro_niveles`) tiene un «Muro PB» a «Muro N3» por
edificio: cuatro posiciones con su etiqueta, replicadas en cada lote."""

from decimal import Decimal as D

import pytest

from cobro import catalogo, contratos
from cobro.models import PlanoDeConjunto
from cobro.tests.utiles import contrato
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    con_edificios,
    edificio_1_rehecho,
    prototipo_con_menos_replicas_en_el_2,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def presupuesto(obra, control):
    return prototipo_de_cuatro_niveles(obra, control, edificios=3)


@pytest.fixture
def muros(presupuesto):
    """Las posiciones por nombre: «Muro PB» … «Muro N3»."""
    return {p.nombre: p for p in vigente.posiciones(presupuesto)}


@pytest.fixture
def del_valle(obra, control, presupuesto):
    elegido = contrato(obra, quien=control)
    contratos.agregar_lotes(elegido, vigente.lotes(presupuesto)[:2])
    return elegido


def concepto(elegido, quien, clave="4.2.1", unidad_de_conteo="nivel", **datos):
    datos = {
        "grupo": "4.2 Obra civil",
        "descripcion": f"Concepto {clave}",
        "unidad": "NIVEL",
        "cantidad": D("8"),
        "precio_alzado": D("1000"),
        **datos,
    }
    return catalogo.agregar(quien, elegido, clave=clave, unidad_de_conteo=unidad_de_conteo, **datos)


def test_la_partida_que_llego_con_su_lote_no_se_quita_si_su_posicion_esta_ligada(obra, control):
    """El Edificio 1, la rama modelo, entra al 2: la liga guarda su partida, la clave de la
    posición. Sin la liga, se quitaría sola y la clave pasaría a la que se edita."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    posiciones = {p.nombre: p for p in vigente.posiciones(presupuesto)}
    del_valle = contrato(obra, quien=control)
    contratos.agregar_lotes(del_valle, vigente.lotes(presupuesto)[:2])
    catalogo.ligar(concepto(del_valle, control), [posiciones["Muro N1"].clave])

    publicar_sintetico(obra, con_edificios(3, movidos={1000: 2000}))

    llego = PartidaDeControl.objects.get(renglon__opus_id=1020)
    with pytest.raises(partidas.QuitarRechazado, match="un concepto del contrato"):
        partidas.quitar(control, llego)
    assert vigente.posicion(llego).clave == llego.pk
    # Control: la de otra posición, sin liga, sí se quita.
    assert partidas.quitar(control, PartidaDeControl.objects.get(renglon__opus_id=1030))


def test_la_posicion_ligada_se_lee_en_la_que_manda_no_en_la_clave_que_llego_con_su_lote(
    obra, control
):
    """El Edificio 1, la rama modelo, entra al 2, que no tiene «Muro N1»: la clave llega con su lote
    y sale primera en el árbol, y la posición se edita en el 3, el sucesor. Lo que se cambia ahí no
    llega a la clave."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    partidas.quitar(control, PartidaDeControl.objects.get(renglon__opus_id=2020))
    del_valle = contrato(obra, quien=control)
    contratos.agregar_lotes(del_valle, vigente.lotes(presupuesto)[1:])
    clave = next(p.clave for p in vigente.posiciones(presupuesto) if p.nombre == "Muro N1")
    ligado = concepto(del_valle, control)
    catalogo.ligar(ligado, [clave])
    publicar_sintetico(obra, con_edificios(3, movidos={1000: 2000}))
    se_edita = PartidaDeControl.objects.get(renglon__opus_id=3020)

    partidas.etiquetar(control, presupuesto, {se_edita: "N5"})
    partidas.nombrar(control, presupuesto, {se_edita: "Muro uno"})

    assert vigente.posicion(se_edita).partidas[0].pk == clave
    candidata = next(c for c in catalogo.candidatas(del_valle) if c.clave == clave)
    assert (candidata.nombre, candidata.etiqueta) == ("Muro uno", "N5")
    (del_prototipo,) = catalogo.partidas_ligadas(del_valle)[ligado.pk]
    (del_nivel,) = del_prototipo.subgrupos
    assert del_nivel.clave == "N5"
    assert [ligada.nombre for ligada in del_nivel.filas] == ["Muro uno"]


def test_ligar_una_posicion_ya_ligada_a_otro_concepto_del_contrato_dice_cual_la_tiene(
    del_valle, control, muros
):
    planta_baja = concepto(del_valle, control, descripcion="Muros de planta baja")
    otro = concepto(del_valle, control, clave="4.2.2")
    catalogo.ligar(planta_baja, [muros["Muro PB"].clave])

    with pytest.raises(catalogo.CatalogoRechazado, match=r"«4.2.1 Muros de planta baja»"):
        catalogo.ligar(otro, [muros["Muro N1"].clave, muros["Muro PB"].clave])

    # Todo o nada: el Muro N1 tampoco quedó ligado.
    assert [c.concepto for c in catalogo.candidatas(del_valle)] == [planta_baja, None, None, None]


def test_las_candidatas_son_las_posiciones_de_los_prototipos_del_contrato_con_su_concepto(
    del_valle, control, muros
):
    planta_baja = concepto(del_valle, control)
    catalogo.ligar(planta_baja, [muros["Muro PB"].clave, muros["Muro N1"].clave])
    catalogo.ligar(planta_baja, [muros["Muro PB"].clave])  # ya era suya: no cambia nada

    candidatas = catalogo.candidatas(del_valle)

    assert [(c.nombre, c.etiqueta, c.concepto) for c in candidatas] == [
        ("Muro PB", "PB", planta_baja),
        ("Muro N1", "N1", planta_baja),
        ("Muro N2", "N2", None),
        ("Muro N3", "N3", None),
    ]
    assert [c.nombre for c in catalogo.ligadas(planta_baja)] == ["Muro PB", "Muro N1"]

    catalogo.desligar(planta_baja, muros["Muro N1"].clave)

    assert [c.nombre for c in catalogo.ligadas(planta_baja)] == ["Muro PB"]


def test_otro_contrato_liga_la_misma_posicion_a_un_concepto_suyo(
    obra, del_valle, control, presupuesto, muros
):
    otro_contrato = contrato(obra, "INF-0002", quien=control)
    contratos.agregar_lotes(otro_contrato, vigente.lotes(presupuesto)[2:])
    catalogo.ligar(concepto(del_valle, control), [muros["Muro PB"].clave])

    suyo = concepto(otro_contrato, control)
    catalogo.ligar(suyo, [muros["Muro PB"].clave])

    assert [c.nombre for c in catalogo.ligadas(suyo)] == ["Muro PB"]


def test_solo_se_ligan_posiciones_de_los_prototipos_del_contrato_y_con_unidad_de_conteo(
    obra, control, del_valle, muros
):
    sin_lotes = contrato(obra, "INF-0002", quien=control)
    a_mano = concepto(del_valle, control, clave="9.1", unidad_de_conteo="")

    with pytest.raises(catalogo.CatalogoRechazado, match="no es de los prototipos"):
        catalogo.ligar(concepto(sin_lotes, control), [muros["Muro PB"].clave])
    with pytest.raises(catalogo.CatalogoRechazado, match="unidad de conteo"):
        catalogo.ligar(a_mano, [muros["Muro PB"].clave])
    catalogo.ligar(concepto(del_valle, control), [muros["Muro PB"].clave])
    with pytest.raises(catalogo.CatalogoRechazado, match="a mano"):
        catalogo.cambiar(control, catalogo.de(del_valle)[1], unidad_de_conteo="")


def test_la_partida_de_una_posicion_ligada_ya_no_se_quita(del_valle, control, muros):
    catalogo.ligar(concepto(del_valle, control), [muros["Muro PB"].clave])
    rama_modelo = next(p for p in muros["Muro PB"].partidas if p.pk == muros["Muro PB"].clave)

    with pytest.raises(partidas.QuitarRechazado, match="concepto del contrato"):
        partidas.quitar(control, rama_modelo)


def test_cuando_sucede_otro_lote_a_la_rama_modelo_la_liga_sigue_y_su_partida_no_se_quita(
    obra, control
):
    presupuesto = prototipo_con_menos_replicas_en_el_2(obra, control)
    muros = {p.nombre: p for p in vigente.posiciones(presupuesto)}
    del_valle = contrato(obra, quien=control)
    contratos.agregar_lotes(del_valle, vigente.lotes(presupuesto)[:2])
    ligado = concepto(del_valle, control)
    catalogo.ligar(ligado, [muros["Muro N1"].clave])

    publicar_sintetico(obra, edificio_1_rehecho())

    assert [c.nombre for c in catalogo.ligadas(ligado)] == ["Muro N1"]
    del_3 = PartidaDeControl.objects.get(renglon__opus_id=3020)
    with pytest.raises(
        partidas.QuitarRechazado, match="su posición está ligada a un concepto del contrato"
    ):
        partidas.quitar(control, del_3)
    # Control: la de una posición sin ligar sí se quita.
    assert partidas.quitar(control, PartidaDeControl.objects.get(renglon__opus_id=3030))


def _plano(elegido, quien, nombre):
    return PlanoDeConjunto.objects.create(
        contrato=elegido,
        nombre=nombre,
        archivo=f"planos/{elegido.pk}/{nombre}.pdf",
        subido_por=quien,
        subido_en="2026-10-19T12:00Z",
    )


def test_un_plano_de_conjunto_se_asigna_a_varios_conceptos_del_mismo_contrato(
    obra, del_valle, control
):
    conjunto = _plano(del_valle, control, "Conjunto")
    muros = concepto(del_valle, control)
    losas = concepto(del_valle, control, clave="4.2.2")
    otro = contrato(obra, "INF-0002", quien=control)
    ajeno = _plano(otro, control, "Ajeno")

    catalogo.asignar_planos(muros, [conjunto])
    catalogo.asignar_planos(losas, [conjunto])

    assert list(conjunto.conceptos.all()) == [muros, losas]
    with pytest.raises(catalogo.CatalogoRechazado, match="no es de este contrato"):
        catalogo.asignar_planos(muros, [ajeno])
    catalogo.asignar_planos(muros, [])
    assert list(conjunto.conceptos.all()) == [losas]

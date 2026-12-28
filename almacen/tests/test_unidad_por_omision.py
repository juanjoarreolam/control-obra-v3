"""Unidad por omisión (#361): cada captura anota, por obra, insumo y tipo de documento, la unidad
con que capturó; la siguiente captura de ese tipo arranca en ella. La del almacén es la última
con que se movió el insumo en el almacén: recepción, salida, devoluciones, traspaso, ajuste o
conteo."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal as D

import pytest

from almacen import ajustes, conteos, libro, salidas, traspasos, unidades
from almacen.models import MotivoDeAjuste, TipoDeDocumento
from almacen.tests.test_ajustes import _con_existencia
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas import obra_con_almacen
from almacen.unidades import Cantidad
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto.models import Insumo

pytestmark = pytest.mark.django_db

REQUISICION = TipoDeDocumento.REQUISICION
SALIDA = TipoDeDocumento.SALIDA
CONTEO = TipoDeDocumento.CONTEO
ENVIO = TipoDeDocumento.ENVIO_DE_TRASPASO
RECEPCION_DE_TRASPASO = TipoDeDocumento.RECEPCION_DE_TRASPASO


@dataclass
class _Dos:
    """Arboleda y Fresnos comparten el cemento MAT-CEM en bulto (y sus unidades de compra); la
    arena de Arboleda es de otra clave."""

    compras: object
    cemento: object  # de Arboleda
    cemento_fresnos: object
    arena: object  # de Arboleda
    saco: object
    costal: object
    lata: object


@pytest.fixture
def o():
    arboleda, fresnos = crear_obra("Arboleda"), crear_obra("Fresnos")
    compras = crear_usuario("compras")
    cemento = _insumo(arboleda, "MAT-CEM", "bulto")
    arena = _insumo(arboleda, "MAT-ARE", "m3")
    return _Dos(
        compras,
        cemento,
        _insumo(fresnos, "MAT-CEM", "bulto"),
        arena,
        unidades.definir(compras, cemento, "saco", D("0.0672")),
        unidades.definir(compras, cemento, "costal", D("0.5")),
        unidades.definir(compras, arena, "lata", D("0.019")),
    )


def test_cada_captura_anota_su_unidad_por_obra_insumo_y_tipo(o):
    insumos = [o.cemento, o.cemento_fresnos, o.arena]

    unidades.anotar(o.cemento, REQUISICION, o.saco)
    unidades.anotar(o.arena, REQUISICION, o.lata)
    unidades.anotar(o.cemento_fresnos, SALIDA, o.costal)

    # Fresnos comparte la clave y la unidad, pero no requisitó en ella: arranca en la de Opus.
    assert unidades.por_omision(insumos, REQUISICION) == {o.cemento.pk: o.saco, o.arena.pk: o.lata}
    assert unidades.por_omision(insumos, SALIDA) == {o.cemento_fresnos.pk: o.costal}

    # La última captura manda; en la de Opus (None), vuelve a arrancar en la de Opus.
    unidades.anotar(o.cemento, REQUISICION, o.costal)
    unidades.anotar(o.arena, REQUISICION, None)
    assert unidades.por_omision(insumos, REQUISICION) == {o.cemento.pk: o.costal}


def test_dar_de_alta_una_unidad_no_cambia_la_unidad_por_omision(o):
    # Sin anotar, arranca en la de Opus aunque el insumo ya tenga unidades de compra.
    assert unidades.por_omision([o.cemento, o.arena], REQUISICION) == {}
    unidades.anotar(o.cemento, REQUISICION, o.saco)

    bolsa = unidades.definir(o.compras, o.cemento, "bolsa", D("0.025"))
    unidades.definir(o.compras, o.cemento_fresnos, "tonel", D("4"))

    assert unidades.por_omision([o.cemento, o.arena], REQUISICION) == {o.cemento.pk: o.saco}
    # Control: la unidad nueva sí es del cemento.
    assert bolsa in unidades.de(o.cemento)


def test_la_del_almacen_es_la_ultima_con_que_se_movio_entre_los_tipos_del_almacen(o, time_machine):
    def a_las(hora, insumo, tipo, unidad):
        time_machine.move_to(datetime(2026, 10, 20, hora, tzinfo=UTC), tick=False)
        unidades.anotar(insumo, tipo, unidad)

    a_las(8, o.cemento, SALIDA, o.saco)
    a_las(9, o.cemento, TipoDeDocumento.AJUSTE, o.costal)
    a_las(10, o.cemento, REQUISICION, o.saco)  # no es del almacén
    a_las(11, o.cemento, TipoDeDocumento.COMPRA_PREVIA, o.saco)  # tampoco
    a_las(12, o.cemento_fresnos, TipoDeDocumento.CONTEO, o.saco)  # otra obra
    assert unidades.por_omision_del_almacen([o.cemento, o.arena]) == {o.cemento.pk: o.costal}

    # La salida vuelve a ser la última: manda aunque su anotación sea la más vieja.
    a_las(13, o.cemento, SALIDA, o.saco)
    assert unidades.por_omision_del_almacen([o.cemento]) == {o.cemento.pk: o.saco}
    # Y si lo último fue en la de Opus, en la de Opus, aunque antes fuera en otra.
    a_las(14, o.cemento, TipoDeDocumento.RECEPCION_DE_TRASPASO, None)
    assert unidades.por_omision_del_almacen([o.cemento]) == {}

    for hora, tipo in enumerate(
        (
            TipoDeDocumento.RECEPCION,
            TipoDeDocumento.DEVOLUCION_A_PROVEEDOR,
            TipoDeDocumento.DEVOLUCION_AL_ALMACEN,
            TipoDeDocumento.ENVIO_DE_TRASPASO,
            TipoDeDocumento.RECEPCION_DE_TRASPASO,
            TipoDeDocumento.CONTEO,
        ),
        start=15,
    ):
        a_las(hora, o.arena, tipo, o.lata)
        assert unidades.por_omision_del_almacen([o.arena]) == {o.arena.pk: o.lata}, tipo
        a_las(hora, o.arena, tipo, None)


def test_la_unidad_que_ya_no_le_aplica_arranca_en_la_de_opus(o):
    unidades.anotar(o.cemento, REQUISICION, o.saco)
    unidades.anotar(o.cemento, SALIDA, o.saco)
    unidades.anotar(o.cemento_fresnos, REQUISICION, o.saco)

    # Una versión nueva del presupuesto de Arboleda trae el cemento en kg: el saco (contra
    # bulto) ya no le aplica.
    Insumo.objects.filter(pk=o.cemento.pk).update(unidad="kg")
    cemento = Insumo.objects.get(pk=o.cemento.pk)

    assert unidades.por_omision([cemento, o.cemento_fresnos], REQUISICION) == {
        o.cemento_fresnos.pk: o.saco
    }
    assert unidades.por_omision_del_almacen([cemento]) == {}


def test_la_salida_y_la_devolucion_al_almacen_anotan_su_unidad():
    g = obra_con_almacen()
    cuadrilla = crear_usuario("cabo")
    cemento = g.entra("MAT-CEM", "10")
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    unidades.definir(g.almacenista, cemento, "saco", D("0.5"))
    en_kilos = salidas.registrar(
        g.almacenista, cemento, g.muros(2), D("200"), unidad=kilo, recibe=cuadrilla
    )
    assert unidades.por_omision([cemento], SALIDA) == {cemento.pk: kilo}

    salidas.registrar(g.almacenista, cemento, g.muros(1), D("1"), recibe=cuadrilla)  # en Opus
    assert unidades.por_omision([cemento], SALIDA) == {}
    assert unidades.por_omision([cemento], TipoDeDocumento.DEVOLUCION_AL_ALMACEN) == {}

    salidas.devolver(g.almacenista, en_kilos, D("50"), nota="Sobró")

    # Regresa en la unidad de su salida, aunque la última salida fue en la de Opus.
    assert unidades.por_omision([cemento], TipoDeDocumento.DEVOLUCION_AL_ALMACEN) == {
        cemento.pk: kilo
    }


def test_el_envio_a_varias_partidas_anota_su_unidad():
    g = obra_con_almacen()
    cuadrilla = crear_usuario("cabo")
    cemento = g.entra("MAT-CEM", "10")
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    unidades.definir(g.almacenista, cemento, "saco", D("0.5"))
    assert unidades.por_omision([cemento], SALIDA) == {}  # aún no sale en ninguna

    salidas.registrar_envio(
        g.almacenista,
        cemento,
        {g.muros(1): D("100"), g.muros(2): D("50")},
        unidad=kilo,
        recibe=cuadrilla,
    )
    assert unidades.por_omision([cemento], SALIDA) == {cemento.pk: kilo}

    # El siguiente, en la de Opus: la salida vuelve a arrancar en ella.
    salidas.registrar_envio(
        g.almacenista, cemento, {g.muros(1): D("1"), g.muros(3): D("2")}, recibe=cuadrilla
    )
    assert unidades.por_omision([cemento], SALIDA) == {}


def test_el_traspaso_anota_al_enviar_en_el_origen_y_al_recibir_en_el_destino():
    almacenista = crear_usuario("almacenista")
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento, arena = _insumo(arboleda, "MAT-CEM", "bulto"), _insumo(arboleda, "MAT-ARE", "m3")
    cemento_alameda = _insumo(alameda, "MAT-CEM", "bulto")
    for insumo in (cemento, arena):
        libro.registrar_entrada(
            insumo, Cantidad(D("3")), costo_unitario=D("400"), origen=arboleda, quien=almacenista
        )
    saco = unidades.definir(almacenista, cemento, "saco", D("0.05"))
    lata = unidades.definir(almacenista, arena, "lata", D("0.019"))

    traspaso = traspasos.enviar(
        almacenista,
        arboleda,
        alameda,
        [traspasos.PorEnviar(cemento, D("40"), saco), traspasos.PorEnviar(arena, D("1"))],
    )

    assert unidades.por_omision([cemento, arena], ENVIO) == {cemento.pk: saco}
    renglones = {r.insumo_id: r for r in traspasos.renglones(traspaso)}
    arena_alameda = renglones[arena.pk].insumo_destino  # el envío la dio de alta en Alameda
    unidades.anotar(arena_alameda, RECEPCION_DE_TRASPASO, lata)
    en_alameda = [cemento_alameda, arena_alameda]
    assert unidades.por_omision(en_alameda, RECEPCION_DE_TRASPASO) == {arena_alameda.pk: lata}

    traspasos.recibir(
        almacenista,
        traspaso,
        {renglones[cemento.pk]: D("38"), renglones[arena.pk]: D("1")},
        nota="Se rompieron 2 sacos",
    )

    # El cemento llegó en sacos; la arena, en la de Opus.
    assert unidades.por_omision(en_alameda, RECEPCION_DE_TRASPASO) == {cemento_alameda.pk: saco}
    assert unidades.por_omision([cemento, arena], RECEPCION_DE_TRASPASO) == {}
    assert unidades.por_omision(en_alameda, ENVIO) == {}


def test_el_ajuste_anota_su_unidad_al_solicitarlo():
    arboleda = crear_obra()
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", arboleda)
    cemento = _con_existencia(arboleda, almacenista, "10")
    saco = unidades.definir(almacenista, cemento, "saco", D("0.05"))

    ajustes.solicitar(
        almacenista, cemento, D("4"), en_mas=False, motivo=MotivoDeAjuste.MERMA, unidad=saco
    )

    assert unidades.por_omision([cemento], TipoDeDocumento.AJUSTE) == {cemento.pk: saco}
    assert unidades.por_omision([cemento], SALIDA) == {}


def test_el_conteo_fisico_y_el_inventario_inicial_anotan_su_unidad_como_conteo():
    arboleda, fresnos = crear_obra(), crear_obra("Fresnos")
    almacenista = crear_usuario("almacenista")
    for obra in (arboleda, fresnos):
        asignar(almacenista, "almacenista", obra)
    cemento = _con_existencia(arboleda, almacenista, "10")
    costal = unidades.definir(almacenista, cemento, "costal", D("0.05"))
    arena = _insumo(fresnos, "MAT-ARE", "m3")
    lata = unidades.definir(almacenista, arena, "lata", D("0.019"))

    inicial = conteos.crear_inventario_inicial(almacenista, arboleda)
    conteos.contar(
        inicial.creado_por, inicial.renglones.get(insumo=cemento), D("180"), unidad=costal
    )
    fisico = conteos.crear(almacenista, fresnos)
    conteos.contar(
        fisico.creado_por, conteos.agregar(fisico.creado_por, fisico, arena), D("3"), unidad=lata
    )

    assert unidades.por_omision([cemento, arena], CONTEO) == {cemento.pk: costal, arena.pk: lata}
    assert unidades.por_omision([cemento, arena], TipoDeDocumento.AJUSTE) == {}

"""La existencia y el costo promedio son de una clave en un almacén (spec #210, ticket #211): la
misma clave en dos almacenes son dos existencias, y dos obras de un mismo almacén comparten una,
aunque el consumo siga siendo de cada obra."""

import datetime
from decimal import Decimal as D

import pytest
from django.db.models import F

from almacen import ajustes, almacenes, conteos, libro, salidas, traspasos
from almacen.models import Ajuste, Almacen, MotivoDeAjuste, Movimiento, Traspaso
from almacen.tests.inventario_inicial import direccion_de, hacer_inventario_inicial
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas import obra_con_almacen
from almacen.unidades import Cantidad
from obras.tests.utiles import crear_obra, crear_usuario
from tests.almacen_compartido import comparten

pytestmark = pytest.mark.django_db

EN_UN_ANO = datetime.date(2100, 1, 1)


@pytest.fixture
def cabo():
    return crear_usuario("cabo")


def _consumido(obra) -> D:
    return sum(libro.consumo(obra).values(), D(0))


# --- Dos almacenes ----------------------------------------------------------------------------


@pytest.fixture
def dos_almacenes(cabo):
    """Torre Arce con 70 bultos a $205.00 y Los Fresnos con 15 a $190.00."""
    torre_arce, los_fresnos = obra_con_almacen("Torre Arce"), obra_con_almacen("Los Fresnos")
    cemento = torre_arce.entra("MAT-CEM", "100", costo="200")
    torre_arce.entra("MAT-CEM", "20", costo="230")
    salidas.registrar(torre_arce.almacenista, cemento, torre_arce.muros(1), D("50"), recibe=cabo)
    los_fresnos.entra("MAT-CEM", "15", costo="190")
    return torre_arce, los_fresnos


def test_lo_que_sale_de_un_almacen_no_toca_la_misma_clave_en_otro(dos_almacenes, cabo):
    torre_arce, los_fresnos = dos_almacenes
    aqui, alla = torre_arce.insumo("MAT-CEM"), los_fresnos.insumo("MAT-CEM")

    salidas.registrar(torre_arce.almacenista, aqui, torre_arce.muros(1), D("5"), recibe=cabo)

    assert libro.existencia(aqui) == 65
    assert (libro.existencia(alla), libro.costo_promedio(alla)) == (15, 190)
    assert libro.existencias(torre_arce.obra) == {aqui.pk: 65}
    assert libro.existencias(los_fresnos.obra) == {alla.pk: 15}


def test_no_sale_mas_de_lo_que_hay_en_su_almacen_aunque_otro_tenga(dos_almacenes, cabo):
    _, los_fresnos = dos_almacenes
    cemento = los_fresnos.insumo("MAT-CEM")

    with pytest.raises(libro.MovimientoRechazado, match="hay 15 bulto"):
        salidas.registrar(
            los_fresnos.almacenista, cemento, los_fresnos.muros(1), D("16"), recibe=cabo
        )

    assert libro.existencia(cemento) == 15


def test_las_claves_se_comparan_exactas():
    """«MAT-CEM», «mat-cem» y «MAT-CEM » son tres insumos y tres existencias (ADR 0039)."""
    obra, quien = crear_obra("Torre Arce"), crear_usuario("almacenista")
    fichas = [_insumo(obra, clave) for clave in ("MAT-CEM", "mat-cem", "MAT-CEM ")]
    hay, costos = [10, 3, 4], [200, 210, 190]

    with libro.unidad_de_trabajo(fichas) as trabajo:
        for ficha, cuanto, costo in zip(fichas, hay, costos, strict=True):
            trabajo.entrada(
                ficha, Cantidad(D(cuanto)), costo_unitario=D(costo), origen=obra, quien=quien
            )
        assert [trabajo.existencia(ficha) for ficha in fichas] == hay

    pks = [ficha.pk for ficha in fichas]
    assert [libro.existencia(ficha) for ficha in fichas] == hay
    assert libro.existencias(obra) == dict(zip(pks, hay, strict=True))
    por_ficha = dict(zip(pks, costos, strict=True))
    assert libro.costos_promedio(obra) == libro.costos_promedio_de(fichas) == por_ficha
    assert [almacenes.representa(obra, ficha) for ficha in fichas] == fichas


# --- Dos obras de un almacén -------------------------------------------------------------------


@pytest.fixture
def cumbres():
    """Cumbres Etapa 1 y Etapa 2, surtidas por el mismo almacén."""
    etapas = obra_con_almacen("Cumbres Etapa 1"), obra_con_almacen("Cumbres Etapa 2")
    comparten(etapas[1].obra, con=etapas[0].obra)
    return etapas


def test_lo_que_entra_por_dos_obras_del_almacen_es_una_sola_existencia(cumbres):
    uno, dos = cumbres
    del_uno = uno.entra("MAT-CEM", "100", costo="200")
    del_dos = dos.entra("MAT-CEM", "20", costo="230")

    for ficha in (del_uno, del_dos):
        assert (libro.existencia(ficha), libro.costo_promedio(ficha)) == (120, 205)
    assert libro.costos_promedio_de([del_uno, del_dos]) == {del_uno.pk: 205, del_dos.pk: 205}
    for etapa, ficha in ((uno, del_uno), (dos, del_dos)):  # cada una, con la suya
        assert libro.existencias(etapa.obra) == {ficha.pk: 120}
        assert libro.costos_promedio(etapa.obra) == {ficha.pk: 205}


def test_lo_que_solo_tiene_ficha_en_una_obra_sale_en_la_otra_con_la_ajena(cumbres):
    uno, dos = cumbres
    # La de otro almacén, de pk menor, no representa a la clave en este.
    de_otro_almacen = _insumo(crear_obra("Torre Arce"), "MAT-TAB", "pza")
    tabique = _insumo(uno.obra, "MAT-TAB", "pza")
    assert de_otro_almacen.pk < tabique.pk
    libro.registrar_entrada(
        tabique, Cantidad(D("500")), costo_unitario=D("7"), origen=uno.obra, quien=uno.almacenista
    )

    assert libro.existencias(dos.obra) == {tabique.pk: 500}
    assert libro.costos_promedio(dos.obra) == {tabique.pk: 7}
    assert almacenes.representa(dos.obra, tabique) == tabique

    propia = _insumo(dos.obra, "MAT-TAB", "pza")  # desde que la tiene, la suya

    assert libro.existencias(dos.obra) == {propia.pk: 500}
    assert libro.existencias(uno.obra) == {tabique.pk: 500}


def test_el_consumo_queda_en_la_obra_que_saco_y_el_cuadre_es_del_almacen(cumbres, cabo):
    uno, dos = cumbres
    uno.entra("MAT-CEM", "100", costo="200")
    del_dos = dos.entra("MAT-CEM", "20", costo="230")
    a_muros = salidas.registrar(dos.almacenista, del_dos, dos.muros(1), D("30"), recibe=cabo)
    salidas.devolver(dos.almacenista, a_muros, D("4"))  # quedan 26 a 205
    salidas.registrar(uno.almacenista, uno.insumo("MAT-CEM"), uno.muros(2), D("3"), recibe=cabo)

    assert (_consumido(uno.obra), _consumido(dos.obra)) == (615, 5330)
    por_dia = [libro.consumo_por_dia(g.obra, al=EN_UN_ANO).con_partida for g in cumbres]
    assert [list(dias.values()) for dias in por_dia] == [[615], [5330]]
    del_uno, del_dos = (libro.cuadre(g.obra, EN_UN_ANO) for g in cumbres)
    assert del_uno == del_dos
    assert (del_uno.comprado, del_uno.en_almacen) == (24600, 18655)  # 91 a 205
    assert del_uno.comprado - del_uno.en_almacen == _consumido(uno.obra) + _consumido(dos.obra)


def test_una_obra_no_saca_mas_de_lo_que_dejo_la_otra(cumbres, cabo):
    uno, dos = cumbres
    del_uno = uno.entra("MAT-CEM", "10")
    salidas.registrar(uno.almacenista, del_uno, uno.muros(1), D("6"), recibe=cabo)

    with pytest.raises(libro.MovimientoRechazado, match="hay 4 bulto"):
        salidas.registrar(dos.almacenista, dos.insumo("MAT-CEM"), dos.muros(1), D("6"), recibe=cabo)

    salidas.registrar(dos.almacenista, dos.insumo("MAT-CEM"), dos.muros(1), D("4"), recibe=cabo)
    assert libro.existencias(uno.obra) == libro.existencias(dos.obra) == {}


# --- De qué obra es cada movimiento -------------------------------------------------------------


def test_cada_movimiento_dice_su_existencia_y_de_que_obra_es(cumbres, cabo):
    """Tras una serie de operaciones: la existencia de cada movimiento es la de la clave y el
    almacén de su insumo; el de un traspaso o un ajuste (también de conteo) no es de ninguna obra y
    los demás son de la de su insumo."""
    uno, dos = cumbres
    torre_arce = obra_con_almacen("Torre Arce")
    cemento, arena = uno.entra("MAT-CEM", "50"), dos.entra("MAT-ARE", "20")
    conteo = conteos.crear_inventario_inicial(torre_arce.almacenista, torre_arce.obra)
    conteos.agregar(torre_arce.almacenista, conteo, torre_arce.insumo("MAT-CEM"))
    conteos.contar(torre_arce.almacenista, conteo.renglones.get(), D("3"))
    hacer_inventario_inicial(torre_arce.almacenista, conteo)
    salida = salidas.registrar(uno.almacenista, cemento, uno.muros(1), D("5"), recibe=cabo)
    salidas.devolver(uno.almacenista, salida, D("2"))
    merma = ajustes.solicitar(
        dos.almacenista, arena, D("1"), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )
    ajustes.autorizar(direccion_de(dos.obra), merma)
    muros = dos.muros(2)
    libro.registrar_entrega_directa(
        dos.insumo("MAT-CEM"),
        Cantidad(D("4")),
        costo_unitario=D("210"),
        partida=muros,
        lote=muros.lote,
        origen=dos.obra,
        quien=dos.almacenista,
    )
    traspaso = traspasos.enviar(
        dos.almacenista, dos.obra, torre_arce.obra, [traspasos.PorEnviar(arena, D("6"))]
    )
    (renglon,) = traspaso.renglones.all()
    traspasos.recibir(torre_arce.almacenista, traspaso, {renglon: D("6")})

    movimientos = Movimiento.objects.select_related("insumo", "existencia", "obra")
    assert movimientos.count() == 10
    assert not movimientos.exclude(
        existencia__clave=F("insumo__clave"),
        existencia__almacen=F("insumo__obra__en_su_almacen__almacen"),
    ).exists()
    del_almacen = [m for m in movimientos if isinstance(m.origen, Traspaso | Ajuste)]
    assert len(del_almacen) == 4  # el sobrante, la merma, el envío y la recepción
    assert all(m.obra is None for m in del_almacen)
    de_una_obra = [m for m in movimientos if m not in del_almacen]
    assert all(m.obra == m.insumo.obra for m in de_una_obra)
    assert {m.obra for m in de_una_obra} == {uno.obra, dos.obra}


def test_la_entrega_directa_de_varios_insumos_mueve_la_existencia_de_cada_uno():
    g = obra_con_almacen("Torre Arce")
    cemento, arena = g.entra("MAT-CEM", "10", costo="200"), g.entra("MAT-ARE", "8", costo="90")
    muros = g.muros(1)

    with libro.unidad_de_trabajo([cemento, arena]) as trabajo:
        for insumo, costo in ((cemento, "210"), (arena, "95")):
            entrada, salida = trabajo.entrega_directa(
                insumo,
                Cantidad(D("3")),
                costo_unitario=D(costo),
                partida=muros,
                lote=muros.lote,
                origen=g.obra,
                quien=g.almacenista,
            )
            assert entrada.existencia.clave == salida.existencia.clave == insumo.clave

    assert libro.existencias(g.obra) == {cemento.pk: 10, arena.pk: 8}
    assert libro.costos_promedio(g.obra) == {cemento.pk: 200, arena.pk: 90}


def test_una_existencia_sin_movimientos_no_sale_en_ninguna_lectura(cumbres):
    uno, _ = cumbres
    arena = uno.insumo("MAT-ARE")
    cemento = uno.entra("MAT-CEM", "10")

    with libro.unidad_de_trabajo([arena]) as trabajo:  # se tomó y no se movió nada
        assert (trabajo.existencia(arena), trabajo.costo_promedio(arena)) == (0, None)

    assert almacenes.de(uno.obra).existencias.filter(clave="MAT-ARE").exists()
    assert libro.existencias(uno.obra) == {cemento.pk: 10}
    assert libro.costos_promedio(uno.obra) == {cemento.pk: 200}
    assert libro.costos_promedio_de([arena, cemento]) == {cemento.pk: 200}
    assert libro.costo_promedio(arena) is None
    assert Almacen.objects.count() == 1

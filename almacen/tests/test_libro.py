"""Libro de movimientos del almacén: entradas y existencias por insumo y obra, en unidad de Opus.

`almacen` no conoce a compras: el origen de una entrada es cualquier registro (aquí, para no
depender de nadie, la obra o un usuario hacen de recepción). Lo que sí es del almacén (el
inventario inicial, un traspaso, un ajuste) se arma por su propio dominio cuando el consumo
necesita distinguirlo.
"""

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from almacen import ajustes, conteos, libro, traspasos
from almacen.models import MotivoDeAjuste
from almacen.tests.inventario_inicial import hacer_inventario_inicial
from almacen.unidades import Cantidad, Unidad, lo_mas_que_sale
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import lotificacion, partidas, vigente
from presupuesto.models import Insumo
from presupuesto.tests.utiles import publicar_sintetico, renglon_de_opus

pytestmark = pytest.mark.django_db


def _insumo(obra, clave="MAT-CEM", unidad="ton", descripcion=""):
    return Insumo.objects.create(
        obra=obra,
        clave=clave,
        descripcion=descripcion or f"Insumo {clave}",
        unidad=unidad,
        tipo=1,
        naturaleza="Material",
        costo=D("4000"),
    )


@pytest.fixture
def almacenista():
    return crear_usuario("almacenista")


def _obra_con_muros(quien):
    """Una obra con el sintético lotificado y «Muros» como partida de control: la obra, su
    presupuesto, «Muros» del Edificio 1 (con su lote) y el cemento."""
    arboleda = crear_obra()
    presupuesto = publicar_sintetico(arboleda, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(quien, presupuesto, [renglon_de_opus(presupuesto, 21)])
    muros = vigente.partidas(presupuesto)[0]
    return arboleda, presupuesto, muros, Insumo.objects.get(obra=arboleda, clave="MAT-CEM")


def _otro_lote(presupuesto, partida):
    """Un lote del presupuesto distinto del de hoy de la partida."""
    return next(lote for lote in vigente.lotes(presupuesto) if lote != partida.lote)


def test_dos_entradas_suman_la_existencia_en_unidad_de_opus(almacenista):
    arboleda = crear_obra()
    cemento = _insumo(arboleda)

    libro.registrar_entrada(
        cemento, Cantidad(D("1.5")), costo_unitario=D("3900"), origen=arboleda, quien=almacenista
    )
    libro.registrar_entrada(
        cemento, Cantidad(D("2")), costo_unitario=D("4100"), origen=arboleda, quien=almacenista
    )

    assert libro.existencia(cemento) == D("3.5")
    assert libro.existencias(arboleda) == {cemento.pk: D("3.5")}


def test_cada_obra_tiene_su_almacen(almacenista):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento_de_arboleda, cemento_de_alameda = _insumo(arboleda), _insumo(alameda)

    libro.registrar_entrada(
        cemento_de_alameda,
        Cantidad(D("4")),
        costo_unitario=D("4000"),
        origen=alameda,
        quien=almacenista,
    )

    assert libro.existencias(arboleda) == {}
    assert libro.existencia(cemento_de_arboleda) == 0
    assert libro.existencias(alameda) == {cemento_de_alameda.pk: D("4")}


def test_la_entrada_guarda_su_origen_y_su_costo(almacenista):
    arboleda = crear_obra()
    cemento, arena = _insumo(arboleda), _insumo(arboleda, "MAT-ARE", "m3")
    recepcion, otra = crear_usuario("hace-de-recepcion"), crear_usuario("otra-recepcion")

    libro.registrar_entrada(
        cemento, Cantidad(D("2")), costo_unitario=D("3900"), origen=recepcion, quien=almacenista
    )
    libro.registrar_entrada(
        arena, Cantidad(D("6")), costo_unitario=D("350"), origen=otra, quien=almacenista
    )

    (entrada,) = libro.del_origen(recepcion)
    assert (entrada.insumo, entrada.cantidad, entrada.costo_unitario) == (cemento, 2, 3900)
    assert (entrada.origen, entrada.registrado_por) == (recepcion, almacenista)


@pytest.mark.parametrize("cantidad", ["0", "-1"])
def test_no_entra_una_cantidad_que_no_sea_positiva(almacenista, cantidad):
    arboleda = crear_obra()

    with pytest.raises(libro.MovimientoRechazado):
        libro.registrar_entrada(
            _insumo(arboleda),
            Cantidad(D(cantidad)),
            costo_unitario=D("1"),
            origen=arboleda,
            quien=almacenista,
        )


def test_dos_entradas_a_precios_distintos_dan_el_costo_promedio_ponderado(almacenista):
    arboleda = crear_obra()
    cemento = _insumo(arboleda)

    libro.registrar_entrada(
        cemento, Cantidad(D("2")), costo_unitario=D("3900"), origen=arboleda, quien=almacenista
    )
    libro.registrar_entrada(
        cemento, Cantidad(D("3")), costo_unitario=D("4100"), origen=arboleda, quien=almacenista
    )

    # (2 × 3900 + 3 × 4100) / 5
    assert libro.costo_promedio(cemento) == D("4020")


def test_la_salida_sale_al_costo_promedio_y_la_siguiente_entrada_lo_recalcula(almacenista):
    arboleda = crear_obra()
    cemento = _insumo(arboleda)
    for cantidad, costo in (("2", "3900"), ("3", "4100")):
        libro.registrar_entrada(
            cemento,
            Cantidad(D(cantidad)),
            costo_unitario=D(costo),
            origen=arboleda,
            quien=almacenista,
        )

    salida = libro.registrar_salida(cemento, Cantidad(D("4")), origen=arboleda, quien=almacenista)
    libro.registrar_entrada(
        cemento, Cantidad(D("1")), costo_unitario=D("4200"), origen=arboleda, quien=almacenista
    )

    assert (salida.cantidad, salida.costo_unitario) == (D("4"), D("4020"))
    assert libro.existencia(cemento) == D("2")
    # Queda 1 a 4020 y entra 1 a 4200.
    assert libro.costo_promedio(cemento) == D("4110")


def test_una_salida_mayor_que_la_existencia_se_rechaza(almacenista):
    arboleda = crear_obra()
    cemento = _insumo(arboleda)
    libro.registrar_entrada(
        cemento, Cantidad(D("2")), costo_unitario=D("3900"), origen=arboleda, quien=almacenista
    )

    with pytest.raises(libro.MovimientoRechazado, match="existencia"):
        libro.registrar_salida(cemento, Cantidad(D("2.5")), origen=arboleda, quien=almacenista)
    with pytest.raises(libro.MovimientoRechazado, match="mayor que cero"):
        libro.registrar_salida(cemento, Cantidad(D("0")), origen=arboleda, quien=almacenista)
    assert libro.existencia(cemento) == D("2")


def _movimientos(cemento, cantidad, origen, quien, partida):
    """Los movimientos del libro con `cantidad`: entrada, salida y entrega directa (dos)."""
    entrada = libro.registrar_entrada(
        cemento, cantidad, costo_unitario=D("200"), origen=origen, quien=quien
    )
    salida = libro.registrar_salida(
        cemento, cantidad, partida=partida, lote=partida.lote, origen=origen, quien=quien
    )
    directa = libro.registrar_entrega_directa(
        cemento,
        cantidad,
        costo_unitario=D("210"),
        partida=partida,
        lote=partida.lote,
        origen=origen,
        quien=quien,
    )
    return [entrada, salida, *directa]


def test_un_movimiento_con_la_cantidad_en_su_unidad_guarda_lo_mismo_que_ya_convertida(
    almacenista,
):
    """2.5 bolsitas de 0.3333333333 bulto = 0.83333333325: el libro convierte HALF_UP."""
    arboleda = crear_obra()
    presupuesto = publicar_sintetico(arboleda, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(almacenista, presupuesto, [renglon_de_opus(presupuesto, 21)])
    muros = vigente.partidas(presupuesto)[0]
    cemento = Insumo.objects.get(obra=arboleda, clave="MAT-CEM")
    bolsita = Unidad("bolsita", D("0.3333333333"))
    con_valor, convertida = crear_usuario("con-valor"), crear_usuario("convertida")

    en_su_unidad = _movimientos(cemento, Cantidad(D("2.5"), bolsita), con_valor, almacenista, muros)
    ya_en_opus = _movimientos(cemento, Cantidad(D("0.8333333333")), convertida, almacenista, muros)

    def guardado(m):
        return (m.sentido, m.cantidad, m.costo_unitario, m.partida, m.lote, m.saldo, m.promedio)

    assert [m.cantidad for m in en_su_unidad] == [D("0.8333333333")] * 4
    assert [guardado(m) for m in en_su_unidad] == [guardado(m) for m in ya_en_opus]
    assert libro.existencia(cemento) == 0


def test_la_cantidad_en_unidad_de_opus_tambien_es_un_valor(almacenista):
    arboleda = crear_obra()
    cemento = _insumo(arboleda)

    entrada = libro.registrar_entrada(
        cemento,
        Cantidad(D("1.23456789015")),
        costo_unitario=D("1"),
        origen=arboleda,
        quien=almacenista,
    )

    assert entrada.cantidad == D("1.2345678902")
    with pytest.raises(libro.MovimientoRechazado, match="mayor que cero"):
        libro.registrar_salida(cemento, Cantidad(D("0")), origen=arboleda, quien=almacenista)


def test_la_salida_y_la_devolucion_al_almacen_llevan_su_imputacion(almacenista):
    arboleda, _, muros, cemento = _obra_con_muros(almacenista)
    salida, devolucion = crear_usuario("hace-de-salida"), crear_usuario("hace-de-devolucion")
    libro.registrar_entrada(
        cemento, Cantidad(D("10")), costo_unitario=D("200"), origen=arboleda, quien=almacenista
    )

    libro.registrar_salida(
        cemento, Cantidad(D("4")), partida=muros, lote=muros.lote, origen=salida, quien=almacenista
    )
    libro.registrar_entrada(
        cemento,
        Cantidad(D("1")),
        costo_unitario=D("200"),
        partida=muros,
        lote=muros.lote,
        origen=devolucion,
        quien=almacenista,
    )

    assert [m.partida for m in libro.del_origen(salida)] == [muros]
    assert [m.partida for m in libro.del_origen(devolucion)] == [muros]
    assert [m.partida for m in libro.del_origen(arboleda)] == [None]
    assert muros.lote is not None
    assert libro.existencia(cemento) == D("7")


def test_cada_movimiento_guarda_el_lote_de_su_origen_y_el_consumo_agrupa_por_partida_y_lote(
    almacenista,
):
    """La entrega directa va al lote que guardó su requisición, aunque no sea el de hoy de la
    partida: aquí, otro lote del mismo presupuesto."""
    arboleda, presupuesto, muros, cemento = _obra_con_muros(almacenista)
    edificio_2 = _otro_lote(presupuesto, muros)
    salida, devolucion, remision = (
        crear_usuario(nombre)
        for nombre in ("hace-de-salida", "hace-de-devolucion", "hace-de-recepcion")
    )
    libro.registrar_entrada(
        cemento, Cantidad(D("10")), costo_unitario=D("200"), origen=arboleda, quien=almacenista
    )

    libro.registrar_salida(
        cemento, Cantidad(D("4")), partida=muros, lote=muros.lote, origen=salida, quien=almacenista
    )
    libro.registrar_entrada(
        cemento,
        Cantidad(D("1")),
        costo_unitario=D("200"),
        partida=muros,
        lote=muros.lote,
        origen=devolucion,
        quien=almacenista,
    )
    libro.registrar_entrega_directa(
        cemento,
        Cantidad(D("5")),
        costo_unitario=D("230"),
        partida=muros,
        lote=edificio_2,
        origen=remision,
        quien=almacenista,
    )

    assert [(m.partida, m.lote) for m in libro.del_origen(salida)] == [(muros, muros.lote)]
    assert [(m.partida, m.lote) for m in libro.del_origen(devolucion)] == [(muros, muros.lote)]
    assert [(m.partida, m.lote) for m in libro.del_origen(remision)] == [
        (None, None),
        (muros, edificio_2),
    ]
    # Salida 4 × 200 menos devolución 1 × 200; la entrega directa, 5 × 230, en su lote.
    assert libro.consumo(arboleda) == {
        (muros.pk, muros.lote_id): D("600"),
        (muros.pk, edificio_2.pk): D("1150"),
    }


def test_el_traspaso_enviado_y_el_ajuste_en_menos_no_son_consumo_y_el_faltante_inicial_si(
    almacenista,
):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    direccion = crear_usuario("direccion")
    asignar(direccion, "direccion", arboleda)
    cemento = _insumo(arboleda)
    libro.registrar_entrada(
        cemento, Cantidad(D("50")), costo_unitario=D("100"), origen=arboleda, quien=almacenista
    )
    inicial = conteos.crear_inventario_inicial(almacenista, arboleda)
    conteos.contar(inicial.creado_por, inicial.renglones.get(), D("40"))
    hacer_inventario_inicial(almacenista, inicial)

    traspasos.enviar(almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D("5"))])
    merma = ajustes.solicitar(
        almacenista, cemento, D("2"), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )
    ajustes.autorizar(direccion, merma)

    assert libro.existencia(cemento) == D("33")
    # Solo el faltante del inventario inicial: 10 × 100, sin partida.
    assert libro.consumo(arboleda) == {(None, None): D("1000")}


def test_el_consumo_corta_por_fecha_local_inclusiva(almacenista, time_machine):
    # 23:30 del 15 de octubre en la Ciudad de México: en UTC ya es el 16.
    time_machine.move_to(datetime(2026, 10, 16, 5, 30, tzinfo=UTC), tick=False)
    arboleda, _, muros, cemento = _obra_con_muros(almacenista)
    libro.registrar_entrada(
        cemento, Cantidad(D("10")), costo_unitario=D("200"), origen=arboleda, quien=almacenista
    )
    # Una salida el 15 (hora local), otra el 16 y otra el 17.
    for dia, hora, cantidad in ((16, 5, "1"), (16, 18, "2"), (17, 18, "4")):
        time_machine.move_to(datetime(2026, 10, dia, hora, 30, tzinfo=UTC), tick=False)
        libro.registrar_salida(
            cemento,
            Cantidad(D(cantidad)),
            partida=muros,
            lote=muros.lote,
            origen=arboleda,
            quien=almacenista,
        )
    imputacion = (muros.pk, muros.lote_id)

    assert libro.consumo(arboleda, al=date(2026, 10, 15)) == {imputacion: D("200")}
    assert libro.consumo(arboleda, al=date(2026, 10, 16)) == {imputacion: D("600")}
    assert libro.consumo(arboleda) == {imputacion: D("1400")}


def test_el_consumo_por_dia_va_por_fecha_local_y_aparta_el_faltante_inicial(
    almacenista, time_machine
):
    # 23:30 del 15 de octubre en la Ciudad de México: en UTC ya es el 16.
    time_machine.move_to(datetime(2026, 10, 16, 5, 30, tzinfo=UTC), tick=False)
    arboleda, _, muros, cemento = _obra_con_muros(almacenista)
    libro.registrar_entrada(
        cemento, Cantidad(D("10")), costo_unitario=D("200"), origen=arboleda, quien=almacenista
    )
    inicial = conteos.crear_inventario_inicial(almacenista, arboleda)
    conteos.contar(inicial.creado_por, inicial.renglones.get(insumo=cemento), D("9"))
    hacer_inventario_inicial(almacenista, inicial)  # falta 1 × 200, sin partida
    # Una salida el 15 (hora local), otra el 16 y otra el 17; el 17 vuelve toda: suma cero.
    for dia, hora, cantidad in ((16, 5, "1"), (16, 18, "2"), (17, 18, "4")):
        time_machine.move_to(datetime(2026, 10, dia, hora, 30, tzinfo=UTC), tick=False)
        libro.registrar_salida(
            cemento,
            Cantidad(D(cantidad)),
            partida=muros,
            lote=muros.lote,
            origen=arboleda,
            quien=almacenista,
        )
    libro.registrar_entrada(
        cemento,
        Cantidad(D("4")),
        costo_unitario=D("200"),
        partida=muros,
        lote=muros.lote,
        origen=arboleda,
        quien=almacenista,
    )

    assert libro.consumo_por_dia(arboleda, al=date(2026, 10, 17)) == libro.ConsumoPorDia(
        con_partida={
            date(2026, 10, 15): D("200"),
            date(2026, 10, 16): D("400"),
            date(2026, 10, 17): D("0"),
        },
        faltante_inicial=D("200"),
    )
    assert libro.consumo_por_dia(arboleda, al=date(2026, 10, 15)) == libro.ConsumoPorDia(
        con_partida={date(2026, 10, 15): D("200")}, faltante_inicial=D("200")
    )


def test_un_movimiento_con_partida_exige_el_lote_y_uno_sin_partida_no_lo_lleva(almacenista):
    arboleda, _, muros, cemento = _obra_con_muros(almacenista)
    libro.registrar_entrada(
        cemento, Cantidad(D("10")), costo_unitario=D("200"), origen=arboleda, quien=almacenista
    )

    with pytest.raises(RuntimeError, match="lote="):
        libro.registrar_salida(
            cemento, Cantidad(D("1")), partida=muros, origen=arboleda, quien=almacenista
        )
    with pytest.raises(RuntimeError, match="lote="):
        libro.registrar_entrada(
            cemento,
            Cantidad(D("1")),
            costo_unitario=D("200"),
            partida=muros,
            origen=arboleda,
            quien=almacenista,
        )
    with pytest.raises(RuntimeError, match="lote="):
        libro.registrar_entrega_directa(
            cemento,
            Cantidad(D("1")),
            costo_unitario=D("200"),
            partida=muros,
            origen=arboleda,
            quien=almacenista,
        )
    with pytest.raises(RuntimeError, match="sin partida"):
        libro.registrar_salida(
            cemento, Cantidad(D("1")), lote=muros.lote, origen=arboleda, quien=almacenista
        )
    urbanizacion = libro.registrar_salida(
        cemento, Cantidad(D("1")), partida=muros, lote=None, origen=arboleda, quien=almacenista
    )

    assert (urbanizacion.partida, urbanizacion.lote) == (muros, None)
    assert libro.existencia(cemento) == D("9")


def test_un_lote_con_una_devolucion_sin_salida_propia_tiene_usos_del_almacen(almacenista):
    _, presupuesto, muros, cemento = _obra_con_muros(almacenista)
    edificio_2 = _otro_lote(presupuesto, muros)

    libro.registrar_entrada(
        cemento,
        Cantidad(D("1")),
        costo_unitario=D("200"),
        partida=muros,
        lote=edificio_2,
        origen=crear_usuario("hace-de-devolucion"),
        quien=almacenista,
    )

    assert lotificacion.usos(presupuesto) == {edificio_2: ["almacén"]}


def test_los_costos_promedio_de_la_obra_son_por_insumo(almacenista):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento, arena = _insumo(arboleda), _insumo(arboleda, "MAT-ARE", "m3")
    for insumo, cantidad, costo in (
        (cemento, "1", "3900"),
        (cemento, "1", "4100"),
        (arena, "6", "350"),
    ):
        libro.registrar_entrada(
            insumo,
            Cantidad(D(cantidad)),
            costo_unitario=D(costo),
            origen=arboleda,
            quien=almacenista,
        )
    libro.registrar_entrada(
        _insumo(alameda), Cantidad(D("1")), costo_unitario=D("1"), origen=alameda, quien=almacenista
    )

    assert libro.costos_promedio(arboleda) == {cemento.pk: D("4000"), arena.pk: D("350")}
    assert libro.costo_promedio(_insumo(arboleda, "MAT-VAR")) is None


def test_cada_movimiento_guarda_la_existencia_el_valor_y_el_costo_promedio_tras_el(almacenista):
    """Así la salida y el costo promedio no recorren toda la historia del insumo. La entrega
    directa entra y sale a su costo: el promedio de lo que hay queda como estaba."""
    from almacen.models import Movimiento

    arboleda, _, muros, cemento = _obra_con_muros(almacenista)
    origen = arboleda  # cualquier registro hace de origen

    libro.registrar_entrada(
        cemento, Cantidad(D("10")), costo_unitario=D("4000"), origen=origen, quien=almacenista
    )
    libro.registrar_entrada(
        cemento, Cantidad(D("10")), costo_unitario=D("4200"), origen=origen, quien=almacenista
    )
    libro.registrar_entrega_directa(
        cemento,
        Cantidad(D("3")),
        costo_unitario=D("5000"),
        partida=muros,
        lote=muros.lote,
        origen=origen,
        quien=almacenista,
    )
    libro.registrar_salida(cemento, Cantidad(D("5")), origen=origen, quien=almacenista)
    libro.registrar_entrada(
        cemento, Cantidad(D("2")), costo_unitario=D("5000"), origen=origen, quien=almacenista
    )
    libro.registrar_salida(cemento, Cantidad(D("17")), origen=origen, quien=almacenista)
    libro.registrar_entrada(
        cemento, Cantidad(D("1")), costo_unitario=D("3000"), origen=origen, quien=almacenista
    )

    assert [
        (m.saldo, m.valor, m.promedio)
        for m in Movimiento.objects.filter(insumo=cemento).order_by("pk")
    ] == [
        (D("10"), D("40000"), D("4000")),
        (D("20"), D("82000"), D("4100")),
        (D("23"), D("97000"), D("4217.3913043478")),  # la entrega directa entra a 5000
        (D("20"), D("82000"), D("4100")),  # y sale a 5000: queda como estaba
        (D("15"), D("61500"), D("4100")),
        (D("17"), D("71500"), D("4205.8823529412")),
        (D("0"), D("0"), D("4205.8823529412")),  # sin existencia, el promedio es el último
        (D("1"), D("3000"), D("3000")),
    ]
    assert libro.costo_promedio(cemento) == D("3000")
    assert libro.costos_promedio(arboleda) == {cemento.pk: D("3000")}


def _tres_entradas_de_mil(insumo, obra, quien):
    """1000 a 1, 1000 a 2 y 1000 a 2: 3000 que valen 5000, a 1.6666666667 (redondeado)."""
    for costo in ("1", "2", "2"):
        libro.registrar_entrada(
            insumo, Cantidad(D("1000")), costo_unitario=D(costo), origen=obra, quien=quien
        )


def _ultimo(insumo):
    from almacen.models import Movimiento

    return Movimiento.objects.filter(insumo=insumo).latest("pk")


def test_una_salida_que_deja_un_residuo_de_redondeo_conserva_el_promedio(almacenista):
    """Salir al promedio redondeado deja un valor que no cuadra con lo que queda; con una
    existencia mínima, valor entre cantidad daba un promedio negativo."""
    arboleda = crear_obra()
    cemento = _insumo(arboleda)
    _tres_entradas_de_mil(cemento, arboleda, almacenista)

    libro.registrar_salida(
        cemento, Cantidad(D("2999.9999999999")), origen=arboleda, quien=almacenista
    )

    ultimo = _ultimo(cemento)
    assert libro.existencia(cemento) == 0  # el resto no es existencia; el libro lo guarda
    assert libro.costo_promedio(cemento) == D("1.6666666667")
    # La existencia mínima es residuo de redondeo: vale cero.
    assert (ultimo.saldo, ultimo.valor, ultimo.promedio) == (
        D("0.0000000001"),
        D("0"),
        D("1.6666666667"),
    )


def test_la_salida_siguiente_al_residuo_sale_al_ultimo_promedio(almacenista):
    arboleda = crear_obra()
    cemento = _insumo(arboleda)
    _tres_entradas_de_mil(cemento, arboleda, almacenista)
    libro.registrar_salida(
        cemento, Cantidad(D("2999.9999999999")), origen=arboleda, quien=almacenista
    )

    salida = libro.registrar_salida(
        cemento, Cantidad(D("0.0000000001")), origen=arboleda, quien=almacenista
    )

    assert salida.costo_unitario == D("1.6666666667")
    assert libro.existencia(cemento) == 0
    assert libro.costo_promedio(cemento) == D("1.6666666667")


def test_con_existencia_el_valor_que_queda_es_cantidad_por_promedio(almacenista):
    """El residuo de salir al promedio redondeado no se acumula en el valor ni mueve el
    promedio de lo que queda."""
    arboleda = crear_obra()
    cemento = _insumo(arboleda)
    _tres_entradas_de_mil(cemento, arboleda, almacenista)

    libro.registrar_salida(cemento, Cantidad(D("2999")), origen=arboleda, quien=almacenista)

    ultimo = _ultimo(cemento)
    assert (ultimo.saldo, ultimo.valor, ultimo.promedio) == (
        D("1"),
        D("1.6666666667"),
        D("1.6666666667"),
    )
    entrada = libro.registrar_entrada(
        cemento, Cantidad(D("1")), costo_unitario=D("2"), origen=arboleda, quien=almacenista
    )
    # (1 × 1.6666666667 + 1 × 2) / 2
    assert entrada.promedio == D("1.8333333334")


def test_una_entrada_tras_un_residuo_entra_a_su_costo(almacenista):
    """Lo que había era residuo de redondeo: la entrada fija el nuevo promedio, como si no
    hubiera nada."""
    arboleda = crear_obra()
    cemento = _insumo(arboleda)
    _tres_entradas_de_mil(cemento, arboleda, almacenista)
    libro.registrar_salida(
        cemento, Cantidad(D("2999.9999999999")), origen=arboleda, quien=almacenista
    )

    entrada = libro.registrar_entrada(
        cemento, Cantidad(D("1")), costo_unitario=D("5"), origen=arboleda, quien=almacenista
    )

    assert (entrada.saldo, entrada.promedio) == (D("1.0000000001"), D("5"))
    assert entrada.valor == entrada.saldo * entrada.promedio


@pytest.mark.parametrize("valor", ["-5", "100"], ids=["negativo", "fuera-de-rango"])
def test_un_valor_incoherente_que_ya_estaba_no_saca_el_promedio_de_rango(almacenista, valor):
    """Un movimiento anterior a esta regla pudo dejar un valor que no cuadra con su promedio:
    la siguiente entrada no da un promedio negativo ((-5 + 4) / 2) ni fuera de los costos que
    entraron ((100 + 4) / 2 = 52, por encima de 3 y de 4)."""
    arboleda = crear_obra()
    cemento = _insumo(arboleda)
    libro.registrar_entrada(
        cemento, Cantidad(D("1")), costo_unitario=D("3"), origen=arboleda, quien=almacenista
    )
    _ultimo(cemento).__class__.objects.filter(insumo=cemento).update(valor=D(valor))

    entrada = libro.registrar_entrada(
        cemento, Cantidad(D("1")), costo_unitario=D("4"), origen=arboleda, quien=almacenista
    )

    assert entrada.promedio == D("3")
    assert entrada.valor == D("6")


def test_la_migracion_llena_los_saldos_de_los_movimientos_que_ya_habia(almacenista):
    import importlib

    from django.apps import apps

    from almacen.models import Movimiento

    llenar = importlib.import_module("almacen.migrations.0008_saldo_en_cada_movimiento").llenar
    arboleda = crear_obra()
    cemento, varilla = _insumo(arboleda), _insumo(arboleda, "MAT-VAR")
    for insumo, costo in [(cemento, "4000"), (varilla, "20"), (cemento, "4300")]:
        libro.registrar_entrada(
            insumo, Cantidad(D("3")), costo_unitario=D(costo), origen=arboleda, quien=almacenista
        )
    libro.registrar_salida(cemento, Cantidad(D("6")), origen=arboleda, quien=almacenista)
    libro.registrar_entrada(
        cemento, Cantidad(D("1")), costo_unitario=D("10"), origen=arboleda, quien=almacenista
    )
    libro.registrar_salida(varilla, Cantidad(D("1")), origen=arboleda, quien=almacenista)
    campos = ("pk", "saldo", "valor", "promedio")
    escritos = list(Movimiento.objects.order_by("pk").values_list(*campos))
    Movimiento.objects.update(saldo=0, valor=0, promedio=0)

    llenar(apps, None)

    assert list(Movimiento.objects.order_by("pk").values_list(*campos)) == escritos


# ───── La salida en otra unidad que cubre la existencia salvo el resto (#781, D5) ─────


def _piso(obra, quien, existencia="10"):
    """El piso cerámico en M2 con `existencia` M2, entrados en M2, y la unidad «1 PZA =
    0.1666666667 M2» (6 piezas por M2): 60 PZA son 10.000000002 M2."""
    piso = _insumo(obra, "MAT-PIS", "M2")
    libro.registrar_entrada(
        piso, Cantidad(D(existencia)), costo_unitario=D("300"), origen=obra, quien=quien
    )
    return piso, Unidad("PZA", D("0.1666666667"))


def test_desde_el_libro_la_salida_en_piezas_que_cubre_la_existencia_se_la_lleva_toda(
    almacenista,
):
    arboleda = crear_obra()
    piso, pza = _piso(arboleda, almacenista)

    with pytest.raises(libro.MovimientoRechazado, match="hay 10 M2"):
        libro.registrar_salida(piso, Cantidad(D("61"), pza), origen=arboleda, quien=almacenista)
    salida = libro.registrar_salida(
        piso, Cantidad(D("60"), pza), origen=arboleda, quien=almacenista
    )

    assert (salida.cantidad, salida.saldo) == (D("10"), D("0"))


def test_lo_que_sale_dice_lo_que_movera_la_salida_sin_revisar_que_alcance(almacenista):
    arboleda = crear_obra()
    piso, pza = _piso(arboleda, almacenista)

    with libro.unidad_de_trabajo([piso]) as trabajo:
        saldrian = [
            trabajo.lo_que_sale(piso, Cantidad(D(piezas), pza)) for piezas in ("60", "30", "61")
        ]
        en_opus = trabajo.lo_que_sale(piso, Cantidad(D("10.0001")))

    assert saldrian == [D("10"), D("5.000000001"), D("10.1666666687")]
    assert en_opus == D("10.0001")
    assert libro.existencia(piso) == D("10")


@pytest.mark.parametrize(
    ("unidad", "existencia", "cabe"),
    [
        (Unidad("PZA", D("0.1666666667")), "10", ("60", "60.0001")),
        (Unidad("caja", D("7")), "15", ("2.1428571428", "2.1429")),
        (Unidad("kilo", D("0.02")), "15", ("750", "750.0001")),
    ],
    ids=["pza", "caja", "kilo"],
)
def test_lo_mas_que_sale_es_lo_mas_que_el_libro_acepta_en_la_unidad(
    almacenista, unidad, existencia, cabe
):
    """Lo más que sale en la unidad (`unidades.lo_mas_que_sale`, el tope del aviso), a los 10
    decimales del campo: con ello el libro no saca más de la existencia, y con una
    diezmilmillonésima más, sí. Los dos de `cabe`: el primero no pasa de ella; el segundo, sí."""
    arboleda = crear_obra()
    piso, _ = _piso(arboleda, almacenista, existencia=existencia)
    paso = D("0.0000000001")

    tope = lo_mas_que_sale(unidad, D(existencia), decimales=10)

    with libro.unidad_de_trabajo([piso]) as trabajo:
        sale = trabajo.lo_que_sale(piso, Cantidad(tope, unidad))
        de_mas = trabajo.lo_que_sale(piso, Cantidad(tope + paso, unidad))
    assert sale == D(existencia) < de_mas
    assert D(cabe[0]) <= tope < D(cabe[1])


@pytest.mark.parametrize(
    "unidad", [Unidad(), Unidad("saco", D("1"))], ids=["de-opus", "saco-de-factor-1"]
)
def test_en_la_unidad_de_opus_y_con_factor_1_no_hay_nada_que_convertir(almacenista, unidad):
    """2,999.9999999999 de 3,000 bulto dejan 0.0000000001 en el libro, como hoy: con factor 1
    el resto no es de convertir (con la regla del mismo factor se habría llevado todo)."""
    arboleda = crear_obra()
    cemento = _insumo(arboleda, unidad="bulto")
    _tres_entradas_de_mil(cemento, arboleda, almacenista)

    salida = libro.registrar_salida(
        cemento, Cantidad(D("2999.9999999999"), unidad), origen=arboleda, quien=almacenista
    )

    assert (salida.cantidad, salida.saldo) == (D("2999.9999999999"), D("0.0000000001"))


def test_con_la_existencia_en_cero_un_resto_de_convertir_no_sale(almacenista):
    """0.000000001 PZA son 2E-10 M2: frente a una existencia de 0 es un resto, pero no hay nada
    que llevarse."""
    arboleda = crear_obra()
    piso, pza = _piso(arboleda, almacenista)
    libro.registrar_salida(piso, Cantidad(D("10")), origen=arboleda, quien=almacenista)

    with pytest.raises(libro.MovimientoRechazado, match="hay 0 M2"):
        libro.registrar_salida(
            piso, Cantidad(D("0.000000001"), pza), origen=arboleda, quien=almacenista
        )


# Un residuo de redondeo no es existencia: se lee como 0 y el libro lo guarda.


def _cemento_con_saldo(obra, quien, saldo: str, clave: str = "MAT-CEM"):
    """El cemento gris, en bulto: entran 3,000 a $250 y salen, en la de Opus, 3,000 menos
    `saldo` (2,999.9999999999 dejan 0.0000000001)."""
    cemento = _insumo(obra, clave=clave, unidad="bulto")
    libro.registrar_entrada(
        cemento, Cantidad(D("3000")), costo_unitario=D("250"), origen=obra, quien=quien
    )
    libro.registrar_salida(cemento, Cantidad(D("3000") - D(saldo)), origen=obra, quien=quien)
    return cemento


def test_un_resto_de_redondeo_se_lee_como_existencia_cero_y_el_libro_lo_guarda(almacenista):
    arboleda = crear_obra()
    cemento = _cemento_con_saldo(arboleda, almacenista, "0.0000000001")

    with libro.unidad_de_trabajo([cemento]) as trabajo:
        en_el_trabajo = trabajo.existencia(cemento)

    assert libro.existencia(cemento) == 0
    assert en_el_trabajo == 0
    ultimo = _ultimo(cemento)
    assert (ultimo.saldo, ultimo.valor) == (D("0.0000000001"), D("0"))


@pytest.mark.parametrize(
    "saldo, existencia",
    [("0.0000000009", "0"), ("0.000000001", "0.000000001")],
    ids=["residuo", "una-milmillonesima-si-es-existencia"],
)
def test_el_resto_es_lo_de_menos_de_una_milmillonesima(almacenista, saldo, existencia):
    arboleda = crear_obra()
    cemento = _cemento_con_saldo(arboleda, almacenista, saldo)

    with libro.unidad_de_trabajo([cemento]) as trabajo:
        en_el_trabajo = trabajo.existencia(cemento)

    assert libro.existencia(cemento) == D(existencia)
    assert en_el_trabajo == D(existencia)
    assert _ultimo(cemento).saldo == D(saldo)


@pytest.mark.parametrize(
    "saldo, hay",
    [("0.0000000001", "0"), ("0.000000001", "0.000000001")],
    ids=["residuo", "control-una-milmillonesima-si-es-existencia"],
)
def test_el_rechazo_de_la_salida_dice_la_existencia_como_se_lee(almacenista, saldo, hay):
    arboleda = crear_obra()
    cemento = _cemento_con_saldo(arboleda, almacenista, saldo)

    with pytest.raises(libro.MovimientoRechazado) as rechazo:
        libro.registrar_salida(cemento, Cantidad(D("1")), origen=arboleda, quien=almacenista)

    assert str(rechazo.value).endswith(f": Sale más de la existencia: hay {hay} bulto.")
    assert _ultimo(cemento).saldo == D(saldo)  # no salió nada


def test_la_salida_de_justo_el_residuo_deja_el_saldo_en_cero_y_una_mayor_se_rechaza(almacenista):
    """Con un saldo de 0.0000000001 bulto la existencia se lee 0: el tope del resto de convertir no
    cambia el residuo de la existencia. 0.0000000002 bulto se rechazan con «hay 0»; justo el
    residuo se acepta y deja el saldo en cero exacto."""
    arboleda = crear_obra()
    cemento = _cemento_con_saldo(arboleda, almacenista, "0.0000000001")
    assert libro.existencia(cemento) == 0

    with pytest.raises(libro.MovimientoRechazado) as rechazo:
        libro.registrar_salida(
            cemento, Cantidad(D("0.0000000002")), origen=arboleda, quien=almacenista
        )
    assert str(rechazo.value).endswith(": Sale más de la existencia: hay 0 bulto.")
    assert _ultimo(cemento).saldo == D("0.0000000001")
    libro.registrar_salida(cemento, Cantidad(D("0.0000000001")), origen=arboleda, quien=almacenista)

    assert _ultimo(cemento).saldo == D("0")


def test_en_una_unidad_de_compra_tambien_sale_solo_justo_el_residuo(almacenista):
    """Con un saldo de 0.0000000001 bulto y «1 kilo = 0.02 bulto»: 0.00004 kilo son 0.0000008
    bulto, 8,000 veces el residuo, y aunque no llegan a 0.00005 kilo se rechazan con «hay 0». El
    tope del resto de convertir es de la salida que cubre una existencia, y aquí no la hay.
    0.000000005 kilo, justo el residuo, se aceptan y dejan el saldo en cero exacto."""
    arboleda = crear_obra()
    cemento = _cemento_con_saldo(arboleda, almacenista, "0.0000000001")
    kilo = Unidad("kilo", D("0.02"))
    assert libro.existencia(cemento) == 0

    with pytest.raises(libro.MovimientoRechazado) as rechazo:
        libro.registrar_salida(
            cemento, Cantidad(D("0.00004"), kilo), origen=arboleda, quien=almacenista
        )
    assert str(rechazo.value).endswith(": Sale más de la existencia: hay 0 bulto.")
    assert _ultimo(cemento).saldo == D("0.0000000001")
    justa = libro.registrar_salida(
        cemento, Cantidad(D("0.000000005"), kilo), origen=arboleda, quien=almacenista
    )

    assert (justa.cantidad, justa.saldo) == (D("0.0000000001"), D("0"))


def test_la_lista_de_existencias_deja_fuera_el_resto_y_trae_lo_que_hay(almacenista):
    arboleda = crear_obra()
    cemento = _cemento_con_saldo(arboleda, almacenista, "0.0000000001")
    arena = _insumo(arboleda, clave="MAT-ARE", unidad="m3")
    libro.registrar_entrada(
        arena, Cantidad(D("1")), costo_unitario=D("300"), origen=arboleda, quien=almacenista
    )
    mortero = _cemento_con_saldo(arboleda, almacenista, "0.000000001", clave="MAT-MOR")

    existencias = libro.existencias(arboleda)

    assert cemento.pk not in existencias
    assert existencias == {arena.pk: D("1"), mortero.pk: D("0.000000001")}


def test_la_entrada_tras_el_resto_parte_de_su_saldo(almacenista):
    arboleda = crear_obra()
    cemento = _cemento_con_saldo(arboleda, almacenista, "0.0000000001")

    libro.registrar_entrada(
        cemento, Cantidad(D("1")), costo_unitario=D("5"), origen=arboleda, quien=almacenista
    )

    assert libro.existencia(cemento) == D("1.0000000001")
    assert libro.costo_promedio(cemento) == D("5")

"""Entregas directas al frente: en la recepción, el almacenista marca lo que llegó directo a la
obra; entra y sale a la vez, cargado a la partida de control y el lote de su requisición.

Mismo pedido que en `test_recepciones`: cemento requisitado para «Muros» del Edificio 1 y
pedido en kilos («1 kilo = 0.02 bulto»).
"""

from decimal import Decimal as D

import pytest
from django.utils import timezone

from almacen import conteos, libro, unidades
from almacen.models import EstadoDeConteo
from almacen.tests.inventario_inicial import hacer_inventario_inicial
from compras import (
    bolsa,
    cotizaciones,
    devoluciones,
    pedidos,
    proveedores,
    recepciones,
    requisiciones,
)
from compras.cotizaciones import Precio
from compras.tests import test_recepciones as base
from compras.tests.utiles import tres_presupuestos
from obras.tests.utiles import asignar, crear_usuario
from presupuesto import lotificacion
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    modificado_en_opus,
    muros_del_3_en_el_edificio_4,
    muros_del_edificio_1_al_2,
    publicar_sintetico,
)

pytestmark = pytest.mark.django_db

# Las fixtures de `test_recepciones`: la obra, el almacenista, Cemex, la empresa y la foto.
g, almacenista, cemex, robledo, foto = (
    base.g,
    base.almacenista,
    base.cemex,
    base.robledo,
    base.foto,
)
_pedido_de_cemento_en_kilos = base.pedido_de_cemento_en_kilos


def test_una_entrega_directa_no_cambia_las_existencias_y_aparece_en_el_reporte(
    g, almacenista, cemex, robledo, foto
):
    pedido = _pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4.10")
    (kilos,) = pedido.renglones.all()

    recepcion = recepciones.recibir(
        almacenista,
        pedido,
        {kilos: D("300")},
        ficha_de_la_foto=foto(pedido),
        directo_al_frente={kilos},
    )

    cemento = g.insumo("MAT-CEM")
    assert libro.existencia(cemento) == 0
    assert libro.cargado([g.muros(1)]) == {(g.muros(1).pk, cemento.pk): D("6")}
    (entregada,) = recepcion.renglones.all()
    assert entregada.directo_al_frente
    ((partida, lote, renglones),) = recepciones.entregas_directas(g.obra)
    assert (partida, lote, renglones) == (g.muros(1), g.muros(1).lote, [entregada])


def test_lo_que_llega_al_almacen_y_lo_directo_se_registran_por_separado(
    g, almacenista, cemex, robledo, foto
):
    pedido = _pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4")  # 200 el bulto
    (kilos,) = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {kilos: D("100")}, ficha_de_la_foto=foto(pedido))
    # Lo directo, de otro pedido más caro: 4.60 por kilo, 230 el bulto.
    cemento = g.insumo("MAT-CEM")
    (kilo,) = unidades.de(cemento)
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("1"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(cemento, D("4.60"), kilo)])
    caro = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    (kilos_caros,) = caro.renglones.all()

    recepciones.recibir(
        almacenista,
        caro,
        {kilos_caros: D("50")},
        ficha_de_la_foto=foto(caro),
        directo_al_frente={kilos_caros},
    )

    assert libro.existencia(cemento) == D("2")  # solo los 100 kilos que llegaron al almacén
    assert libro.costo_promedio(cemento) == D("200")  # lo directo, a 230, no se mezcla
    assert recepciones.recibido(pedido) == {kilos.pk: D("100")}
    assert recepciones.recibido(caro) == {kilos_caros.pk: D("50")}
    ((_, _, renglones),) = recepciones.entregas_directas(g.obra)
    assert [r.cantidad for r in renglones] == [D("50")]


def test_lo_de_la_bolsa_no_se_marca_directo_al_frente(g, almacenista, cemex, robledo, foto):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("10"))])
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    (pares,) = pedido.renglones.all()

    with pytest.raises(recepciones.RecepcionRechazada, match="bolsa"):
        recepciones.recibir(
            almacenista,
            pedido,
            {pares: D("12")},
            ficha_de_la_foto=foto(pedido),
            directo_al_frente={pares},
        )
    assert not pedido.recepciones.exists()


def test_lo_que_llego_directo_al_frente_no_se_devuelve_al_proveedor_y_no_queda_nada(
    g, almacenista, cemex, robledo, foto
):
    pedido = _pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4")
    (kilos,) = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {kilos: D("100")}, ficha_de_la_foto=foto(pedido))
    directa = recepciones.recibir(
        almacenista,
        pedido,
        {kilos: D("50")},
        ficha_de_la_foto=foto(pedido),
        directo_al_frente={kilos},
    )
    (directos,) = directa.renglones.all()
    cemento = g.insumo("MAT-CEM")

    # Aunque haya existencia (los 100 kilos del almacén), lo directo no sale de ahí.
    with pytest.raises(devoluciones.DevolucionRechazada, match="directo al frente"):
        devoluciones.devolver(almacenista, directa, {directos: D("10")}, motivo="Rotos")

    assert not directa.devoluciones.exists()
    assert libro.existencia(cemento) == D("2")
    assert recepciones.recibido(pedido) == {kilos.pk: D("150")}
    assert libro.cargado([g.muros(1)]) == {(g.muros(1).pk, cemento.pk): D("1")}


def test_una_entrega_directa_no_aparece_como_diferencia_en_un_conteo(
    g, almacenista, cemex, robledo, foto
):
    pedido = _pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4")
    (kilos,) = pedido.renglones.all()
    recepciones.recibir(
        almacenista,
        pedido,
        {kilos: D("100")},
        ficha_de_la_foto=foto(pedido),
        directo_al_frente={kilos},
    )
    cemento = g.insumo("MAT-CEM")

    # Lo que llegó directo no está en el almacén: el conteo de todo no lo lista y contarlo en 0
    # no da diferencia.
    solo_directo = conteos.crear(almacenista, g.obra, todos=True)
    assert not solo_directo.renglones.exists()
    conteos.contar(
        solo_directo.creado_por,
        conteos.agregar(solo_directo.creado_por, solo_directo, cemento),
        D("0"),
    )
    conteos.terminar(almacenista, solo_directo)
    assert solo_directo.estado == EstadoDeConteo.CERRADO

    # Con existencia en el almacén, lo contado solo es lo del almacén: lo directo que llega antes
    # de la captura no cuenta como registrado, ni lo que llega entre la captura y el envío.
    recepciones.recibir(almacenista, pedido, {kilos: D("100")}, ficha_de_la_foto=foto(pedido))
    recepciones.recibir(
        almacenista,
        pedido,
        {kilos: D("50")},
        ficha_de_la_foto=foto(pedido),
        directo_al_frente={kilos},
    )
    conteo = conteos.crear(almacenista, g.obra, todos=True)
    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("2"))
    recepciones.recibir(
        almacenista,
        pedido,
        {kilos: D("50")},
        ficha_de_la_foto=foto(pedido),
        directo_al_frente={kilos},
    )
    conteos.terminar(almacenista, conteo)

    assert conteo.estado == EstadoDeConteo.CERRADO
    assert not conteo.ajustes.exists()
    assert libro.existencia(cemento) == D("2")


def test_una_entrega_directa_no_aparece_como_diferencia_en_el_inventario_inicial(
    g, almacenista, cemex, robledo, foto
):
    pedido = _pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4")
    (kilos,) = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {kilos: D("100")}, ficha_de_la_foto=foto(pedido))
    recepciones.recibir(
        almacenista,
        pedido,
        {kilos: D("50")},
        ficha_de_la_foto=foto(pedido),
        directo_al_frente={kilos},
    )
    cemento = g.insumo("MAT-CEM")
    inicial = conteos.crear_inventario_inicial(almacenista, g.obra)
    conteos.contar(inicial.creado_por, inicial.renglones.get(), D("2"))

    hacer_inventario_inicial(almacenista, inicial)

    # Lo directo al frente no estuvo en el almacén: ni consumo previo ni sobrante.
    assert not inicial.ajustes.exists()
    assert libro.existencia(cemento) == D("2")


def test_lo_entregado_directo_conserva_el_lote_de_su_requisicion_si_la_partida_cambia_de_lote(
    g, almacenista, cemex, robledo, foto
):
    antes = _pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4")
    (kilos_antes,) = antes.renglones.all()
    muros = g.muros(1)
    # «Muros» del Edificio 1 pasa al Edificio 2 en una versión nueva.
    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())
    muros = PartidaDeControl.objects.get(pk=muros.pk)
    requisicion = requisiciones.crear(g.residente, g.obra)
    (nuevo,) = requisiciones.agregar(requisicion, [muros], g.insumo("MAT-CEM"), D("4"), motivo="P")
    requisiciones.enviar(g.residente, requisicion)
    despues = pedidos.crear(
        g.compras, g.obra, cemex, robledo, [pedidos.Renglon(nuevo, D("4"), D("200"))]
    )
    (bultos_despues,) = despues.renglones.all()

    for pedido, renglon in ((antes, kilos_antes), (despues, bultos_despues)):
        recepciones.recibir(
            almacenista,
            pedido,
            {renglon: D("100") if renglon is kilos_antes else D("4")},
            ficha_de_la_foto=foto(pedido),
            directo_al_frente={renglon},
        )

    grupos = recepciones.entregas_directas(g.obra)
    assert [(p, lote.nombre, len(r)) for p, lote, r in grupos] == [
        (muros, "Entrega de Edificio 1", 1),
        (muros, "Entrega de Edificio 2", 1),
    ]
    # Y en el consumo del almacén (el reporte de costo), cada una en el lote de su requisición.
    lotes = {lote.nombre: lote.pk for _, lote, _ in grupos}
    assert libro.consumo(g.obra, al=timezone.localdate()) == {
        (muros.pk, lotes["Entrega de Edificio 1"]): D("400"),  # 100 kilos a 4
        (muros.pk, lotes["Entrega de Edificio 2"]): D("800"),  # 4 bultos a 200
    }


def test_la_entrega_directa_deja_movimientos_con_el_lote_de_su_requisicion_y_es_consumo(
    g, almacenista, cemex, robledo, foto
):
    pedido = _pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4")
    (kilos,) = pedido.renglones.all()
    muros, edificio_1 = g.muros(1), g.muros(1).lote
    # «Muros» del Edificio 1 pasa al Edificio 2: la entrega va al lote que guardó la requisición.
    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())

    recepcion = recepciones.recibir(
        almacenista,
        pedido,
        {kilos: D("100")},
        ficha_de_la_foto=foto(pedido),
        directo_al_frente={kilos},
    )

    (entregada,) = recepcion.renglones.all()
    entrada, salida = libro.del_origen(entregada)
    assert (entrada.partida, entrada.lote) == (None, None)
    assert (salida.partida, salida.lote) == (muros, edificio_1)
    # 100 kilos = 2 bultos a 200 (4 por kilo), en el lote de la requisición.
    assert libro.consumo(g.obra) == {(muros.pk, edificio_1.pk): D("400")}


def test_un_lote_con_solo_una_entrega_directa_tiene_usos_del_almacen(
    g, almacenista, cemex, robledo, foto
):
    pedido = _pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4")
    (kilos,) = pedido.renglones.all()

    recepciones.recibir(
        almacenista,
        pedido,
        {kilos: D("100")},
        ficha_de_la_foto=foto(pedido),
        directo_al_frente={kilos},
    )

    assert lotificacion.usos(g.presupuesto)[g.muros(1).lote] == ["almacén", "requisiciones"]


def test_una_entrega_directa_a_una_partida_retirada_se_rechaza(
    g, almacenista, cemex, robledo, foto
):
    muros_del_3 = g.muros(3)
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(requisicion, [muros_del_3], g.insumo("MAT-CEM"), D("4"))
    requisiciones.enviar(g.residente, requisicion)
    pedido = pedidos.crear(
        g.compras, g.obra, cemex, robledo, [pedidos.Renglon(renglon, D("4"), D("200"))]
    )
    (bultos,) = pedido.renglones.all()
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»

    with pytest.raises(recepciones.RecepcionRechazada) as rechazo:
        recepciones.recibir(
            almacenista,
            pedido,
            {bultos: D("4")},
            ficha_de_la_foto=foto(pedido),
            directo_al_frente={bultos},
        )

    assert str(rechazo.value) == (
        f"«{muros_del_3}» ya no está en el presupuesto vigente: recibe «{bultos.descripcion}» en "
        "el almacén y dale salida a otra partida."
    )
    assert not pedido.recepciones.exists()


def test_una_entrega_directa_al_lote_retirado_de_su_requisicion_se_rechaza(
    g, almacenista, cemex, robledo, foto
):
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(requisicion, [g.muros(3)], g.insumo("MAT-CEM"), D("4"))
    requisiciones.enviar(g.residente, requisicion)
    pedido = pedidos.crear(
        g.compras, g.obra, cemex, robledo, [pedidos.Renglon(renglon, D("4"), D("200"))]
    )
    (bultos,) = pedido.renglones.all()
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())  # Muros sigue, en el Edificio 4

    with pytest.raises(recepciones.RecepcionRechazada) as rechazo:
        recepciones.recibir(
            almacenista,
            pedido,
            {bultos: D("4")},
            ficha_de_la_foto=foto(pedido),
            directo_al_frente={bultos},
        )

    # Se cargaría al lote que guardó la requisición, no al de hoy de la partida.
    assert str(rechazo.value) == (
        "«Muros · Entrega de Edificio 3» ya no está en el presupuesto vigente: recibe "
        f"«{bultos.descripcion}» en el almacén y dale salida a otra partida."
    )
    assert not pedido.recepciones.exists()


def test_las_entregas_directas_van_en_el_orden_comun_de_los_presupuestos(robledo, foto):
    """Recibidas en el orden Prototipo 10 (Muros), Accesos, Prototipo 2 y otra vez Prototipo 10
    (Cimentación): los grupos salen Prototipo 2, Prototipo 10, Accesos (spec #572), no por nombre
    del presupuesto ni por el orden de alta; en Prototipo 10, en el orden del árbol."""
    t = tres_presupuestos()
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", t.obra)
    cemex = proveedores.obtener_o_dar_de_alta(t.compras, "Cemex")
    cemento = t.insumo("MAT-CEM")
    edificio_1 = "Entrega de Edificio 1"
    muros_del_10 = t.partida("Prototipo 10", "Muros", edificio_1)
    accesos = t.partida("Accesos", "Entrega de Edificio 2")
    muros_del_2 = t.partida("Prototipo 2", "Muros", edificio_1)
    cimentacion_del_10 = t.partida("Prototipo 10", "Cimentación", edificio_1)
    for partida in (muros_del_10, accesos, muros_del_2, cimentacion_del_10):
        requisicion = requisiciones.crear(t.residente, t.obra)
        requisiciones.agregar(requisicion, [partida], cemento, D("1"), motivo="Prueba")
        requisiciones.enviar(t.residente, requisicion)
        cotizaciones.capturar(t.compras, t.obra, cemex, [Precio(cemento, D("200"))])
        pedido = pedidos.crear(t.compras, t.obra, cemex, robledo, pedidos.propuesta(t.obra, cemex))
        (renglon,) = pedido.renglones.all()
        recepciones.recibir(
            almacenista,
            pedido,
            {renglon: D("1")},
            ficha_de_la_foto=foto(pedido),
            directo_al_frente={renglon},
        )

    grupos = recepciones.entregas_directas(t.obra)

    assert [partida for partida, _, _ in grupos] == [
        muros_del_2,
        cimentacion_del_10,
        muros_del_10,
        accesos,
    ]
    assert [partida.presupuesto.nombre for partida, _, _ in grupos] == [
        "Prototipo 2",
        "Prototipo 10",
        "Prototipo 10",
        "Accesos",
    ]

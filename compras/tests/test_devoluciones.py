"""Devolución a proveedor: material ya recibido de un pedido regresa al proveedor; sale de las
existencias al costo promedio, vuelve a quedar por pedir y deja de contar en el pedido (baja su
importe y su saldo por pagar), como en el cierre con faltante.

En el sintético el cemento gris (MAT-CEM) va en bulto; 100 bultos a 200 sin IVA son 20,000 +
3,200 de IVA = 23,200.
"""

import datetime
from dataclasses import replace
from decimal import Decimal as D

import pytest

import archivos
from almacen import ajustes, conteos, libro, salidas, unidades
from almacen.models import EstadoDeAjuste, EstadoDeConteo, MotivoDeAjuste, Movimiento
from almacen.unidades import Cantidad
from compras import (
    bolsa,
    cotizaciones,
    devoluciones,
    empresas,
    pagos,
    pdf,
    pedidos,
    proveedores,
    recepciones,
    requisiciones,
)
from compras.cotizaciones import Precio
from compras.models import DevolucionAProveedor, EstadoDePedido, EstadoDeRequisicion
from compras.tests.test_pedidos import _texto_del_pdf
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from presupuesto.models import Insumo

pytestmark = pytest.mark.django_db

HOY = datetime.date(2026, 10, 15)
FOTO = b"\xff\xd8\xff remision 77"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def contabilidad(g):
    usuario = crear_usuario("contabilidad")
    asignar(usuario, "contabilidad", g.obra)
    return usuario


@pytest.fixture
def foto(archivos_en_memoria):
    """Sube una foto de la remisión del pedido como lo haría el navegador y devuelve su ficha."""

    def subir(pedido):
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
        archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
        return subida.ficha

    return subir


@pytest.fixture
def pedir(g):
    """Requisita `bultos` de cemento y se los pide a Cemex a `precio` (sin IVA) por bulto, o por
    `unidad` (de compra) si se da."""
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")

    def pedido(bultos="100", precio="200", unidad=None):
        cemento = g.insumo("MAT-CEM")
        requisicion = requisiciones.crear(g.residente, g.obra)
        requisiciones.agregar(requisicion, [g.muros(1)], cemento, D(bultos), motivo="Prueba")
        requisiciones.enviar(g.residente, requisicion)
        cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(cemento, D(precio), unidad)])
        return pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))

    return pedido


def _por_pedir(renglon_de_pedido) -> D:
    origen = renglon_de_pedido.renglon_de_requisicion
    origen.refresh_from_db()
    return origen.por_pedir


def test_devolver_10_de_100_bultos_recibidos_deja_10_por_pedir_y_baja_el_saldo_por_pagar(
    g, almacenista, contabilidad, foto, pedir
):
    pedido = pedir(bultos="100", precio="200")
    (bultos,) = pedido.renglones.all()
    recepcion = recepciones.recibir(
        almacenista, pedido, {bultos: D("100")}, ficha_de_la_foto=foto(pedido)
    )
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("10000"), referencia="Anticipo")
    (recibidos,) = recepcion.renglones.all()

    devoluciones.devolver(almacenista, recepcion, {recibidos: D("10")}, motivo="Llegaron rotos")

    assert _por_pedir(bultos) == D("10")
    # Siguen pedidos 90 bultos: 18,000 + 2,880 de IVA = 20,880, menos el anticipo.
    assert pagos.saldo_por_pagar(pedido) == D("10880.00")
    assert libro.existencia(g.insumo("MAT-CEM")) == D("90")


def test_en_un_pedido_emitido_lo_devuelto_deja_de_contar_como_recibido(g, almacenista, foto, pedir):
    pedido = pedir(bultos="100")
    (bultos,) = pedido.renglones.all()
    recepcion = recepciones.recibir(
        almacenista, pedido, {bultos: D("50")}, ficha_de_la_foto=foto(pedido)
    )

    devoluciones.devolver(
        almacenista, recepcion, {recepcion.renglones.get(): D("10")}, motivo="Llegaron rotos"
    )

    assert recepciones.recibido(pedido) == {bultos.pk: D("40")}
    # Siguen pedidos 90: faltan por llegar 50. Al llegar, el pedido se cierra solo.
    recepciones.recibir(almacenista, pedido, {bultos: D("50")}, ficha_de_la_foto=foto(pedido))
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO
    assert _por_pedir(bultos) == D("10")
    assert libro.existencia(g.insumo("MAT-CEM")) == D("90")


def test_devolver_lo_que_llego_de_mas_no_lo_regresa_a_por_pedir(g, almacenista, foto, pedir):
    pedido = pedir(bultos="100")
    (bultos,) = pedido.renglones.all()
    recepcion = recepciones.recibir(
        almacenista, pedido, {bultos: D("110")}, ficha_de_la_foto=foto(pedido)
    )
    (recibidos,) = recepcion.renglones.all()

    devoluciones.devolver(almacenista, recepcion, {recibidos: D("10")}, motivo="Sobraron")

    assert _por_pedir(bultos) == D("0")
    assert pedido.total == D("23200.00")

    devoluciones.devolver(almacenista, recepcion, {recibidos: D("5")}, motivo="Rotos")

    assert _por_pedir(bultos) == D("5")
    assert pedido.total == D("22040.00")  # 95 × 200 + IVA
    assert libro.existencia(g.insumo("MAT-CEM")) == D("95")


def test_no_se_devuelve_mas_de_lo_que_queda_de_esa_recepcion(g, almacenista, foto, pedir):
    pedido = pedir(bultos="100")
    (bultos,) = pedido.renglones.all()
    primera = recepciones.recibir(
        almacenista, pedido, {bultos: D("30")}, ficha_de_la_foto=foto(pedido)
    )
    recepciones.recibir(almacenista, pedido, {bultos: D("30")}, ficha_de_la_foto=foto(pedido))
    (recibidos,) = primera.renglones.all()
    devoluciones.devolver(almacenista, primera, {recibidos: D("20")}, motivo="Rotos")

    with pytest.raises(devoluciones.DevolucionRechazada, match="quedan 10"):
        devoluciones.devolver(almacenista, primera, {recibidos: D("11")}, motivo="Rotos")

    assert _por_pedir(bultos) == D("20")
    assert libro.existencia(g.insumo("MAT-CEM")) == D("40")


@pytest.fixture
def bolsitas(g):
    """Una unidad de compra con factor no exacto: 1 bolsita = 0.3333333333 bulto."""
    return unidades.definir(g.compras, g.insumo("MAT-CEM"), "bolsita", D("0.3333333333"))


def test_lo_recibido_con_factor_no_exacto_se_devuelve_completo_en_tres_partes(
    g, almacenista, foto, pedir, bolsitas
):
    pedido = pedir(bultos="3", precio="70", unidad=bolsitas)
    (renglon,) = pedido.renglones.all()
    # 4.5 bolsitas son 1.499999999985 bultos: el almacén guarda 1.4999999999.
    recepcion = recepciones.recibir(
        almacenista, pedido, {renglon: D("4.5")}, ficha_de_la_foto=foto(pedido)
    )
    (recibidas,) = recepcion.renglones.all()
    cemento = g.insumo("MAT-CEM")
    assert libro.existencia(cemento) == D("1.4999999999")

    # Cada parte de 1.5 bolsitas por separado serían 0.5 bultos; las tres juntas, 1.5.
    for _ in range(3):
        devoluciones.devolver(almacenista, recepcion, {recibidas: D("1.5")}, motivo="Rotas")

    assert devoluciones.devuelto(recepcion) == {recibidas.pk: D("4.5")}
    assert libro.existencia(cemento) == D("0")
    assert recepciones.recibido(pedido) == {}


def test_con_factor_no_exacto_no_se_devuelve_mas_de_lo_que_queda(
    g, almacenista, foto, pedir, bolsitas
):
    pedido = pedir(bultos="3", precio="70", unidad=bolsitas)
    (renglon,) = pedido.renglones.all()
    recepcion = recepciones.recibir(
        almacenista, pedido, {renglon: D("4.5")}, ficha_de_la_foto=foto(pedido)
    )
    (recibidas,) = recepcion.renglones.all()
    for _ in range(2):
        devoluciones.devolver(almacenista, recepcion, {recibidas: D("1.5")}, motivo="Rotas")

    with pytest.raises(devoluciones.DevolucionRechazada, match=r"quedan 1.5 bolsita por devolver"):
        devoluciones.devolver(
            almacenista, recepcion, {recibidas: D("1.5000000001")}, motivo="Rotas"
        )

    assert devoluciones.devuelto(recepcion) == {recibidas.pk: D("3")}
    assert libro.existencia(g.insumo("MAT-CEM")) == D("0.5")


def test_la_devolucion_lleva_motivo_y_renglones_de_su_recepcion(g, almacenista, foto, pedir):
    pedido = pedir(bultos="100")
    (bultos,) = pedido.renglones.all()
    primera = recepciones.recibir(
        almacenista, pedido, {bultos: D("30")}, ficha_de_la_foto=foto(pedido)
    )
    segunda = recepciones.recibir(
        almacenista, pedido, {bultos: D("30")}, ficha_de_la_foto=foto(pedido)
    )
    (de_la_primera,) = primera.renglones.all()

    with pytest.raises(devoluciones.DevolucionRechazada, match="motivo"):
        devoluciones.devolver(almacenista, primera, {de_la_primera: D("1")}, motivo="  ")
    with pytest.raises(devoluciones.DevolucionRechazada, match="no es de esta recepción"):
        devoluciones.devolver(almacenista, segunda, {de_la_primera: D("1")}, motivo="Rotos")
    with pytest.raises(devoluciones.DevolucionRechazada, match="al menos un insumo"):
        devoluciones.devolver(almacenista, primera, {de_la_primera: D("0")}, motivo="Rotos")

    assert _por_pedir(bultos) == D("0")
    assert libro.existencia(g.insumo("MAT-CEM")) == D("60")


def test_lo_que_ya_salio_del_almacen_no_se_devuelve(g, almacenista, foto, pedir):
    pedido = pedir(bultos="100")
    (bultos,) = pedido.renglones.all()
    recepcion = recepciones.recibir(
        almacenista, pedido, {bultos: D("100")}, ficha_de_la_foto=foto(pedido)
    )
    cemento = g.insumo("MAT-CEM")
    libro.registrar_salida(cemento, unidades.Cantidad(D("95")), origen=recepcion, quien=almacenista)

    with pytest.raises(libro.MovimientoRechazado, match="hay 5 bulto"):
        devoluciones.devolver(
            almacenista, recepcion, {recepcion.renglones.get(): D("10")}, motivo="Rotos"
        )

    assert _por_pedir(bultos) == D("0")
    assert libro.existencia(cemento) == D("5")
    assert not recepcion.devoluciones.exists()


def test_lo_de_la_bolsa_se_devuelve_sin_pasar_por_el_almacen(g, almacenista, contabilidad, foto):
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("10"))])
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    (pares,) = pedido.renglones.all()
    recepcion = recepciones.recibir(
        almacenista, pedido, {pares: D("12")}, ficha_de_la_foto=foto(pedido)
    )

    devoluciones.devolver(
        almacenista, recepcion, {recepcion.renglones.get(): D("2")}, motivo="Talla equivocada"
    )

    guantes.refresh_from_db()
    assert guantes.por_pedir == D("2")
    assert pagos.saldo_por_pagar(pedido) == D("116.00")  # 10 pares a 10 + IVA
    assert libro.existencias(g.obra) == {}


def test_lo_devuelto_vuelve_a_quedar_por_pedir_en_la_unidad_de_su_origen(
    g, almacenista, contabilidad, foto
):
    """Una sola devolución de un pedido mixto: el cemento se pidió en kilos y su requisición va
    en bultos; los guantes, en pares, como su artículo de la bolsa."""
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("10"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    cotizaciones.capturar(
        g.compras, g.obra, cemex, [Precio(cemento, D("4"), kilo), Precio(guantes, D("10"))]
    )
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    kilos = pedido.renglones.get(renglon_de_requisicion__isnull=False)
    pares = pedido.renglones.get(articulo__isnull=False)
    recepcion = recepciones.recibir(
        almacenista, pedido, {kilos: D("500"), pares: D("12")}, ficha_de_la_foto=foto(pedido)
    )

    devoluciones.devolver(
        almacenista,
        recepcion,
        {
            recepcion.renglones.get(renglon=kilos): D("150"),
            recepcion.renglones.get(renglon=pares): D("2"),
        },
        motivo="Llegaron rotos",
    )

    assert _por_pedir(kilos) == D("3")  # 150 kilos, en bultos
    guantes.refresh_from_db()
    assert guantes.por_pedir == D("2")
    requisicion.refresh_from_db()
    assert requisicion.estado == EstadoDeRequisicion.PARCIALMENTE_PEDIDA
    # Siguen pedidos 350 kilos a 4 y 10 pares a 10: 1,500 + 240 de IVA.
    assert pagos.saldo_por_pagar(pedido) == D("1740.00")
    assert libro.existencia(cemento) == D("7")


def test_lo_devuelto_sale_del_almacen_al_costo_promedio(g, almacenista, foto, pedir):
    a_200 = pedir(bultos="10", precio="200")
    recepciones.recibir(
        almacenista, a_200, {a_200.renglones.get(): D("10")}, ficha_de_la_foto=foto(a_200)
    )
    a_220 = pedir(bultos="10", precio="220")
    recepcion = recepciones.recibir(
        almacenista, a_220, {a_220.renglones.get(): D("10")}, ficha_de_la_foto=foto(a_220)
    )

    devolucion = devoluciones.devolver(
        almacenista, recepcion, {recepcion.renglones.get(): D("5")}, motivo="Rotos"
    )

    (salida,) = libro.del_origen(devolucion.renglones.get())
    assert (salida.cantidad, salida.costo_unitario, salida.partida) == (5, D("210"), None)
    cemento = g.insumo("MAT-CEM")
    assert (libro.existencia(cemento), libro.costo_promedio(cemento)) == (D("15"), D("210"))


def test_si_el_pedido_cerrado_ya_estaba_pagado_lo_devuelto_queda_a_favor(
    g, almacenista, contabilidad, foto, pedir
):
    pedido = pedir(bultos="100", precio="200")
    (bultos,) = pedido.renglones.all()
    recepcion = recepciones.recibir(
        almacenista, pedido, {bultos: D("100")}, ficha_de_la_foto=foto(pedido)
    )
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("23200"), referencia="Finiquito")

    devoluciones.devolver(
        almacenista, recepcion, {recepcion.renglones.get(): D("10")}, motivo="Rotos"
    )

    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO
    assert pagos.saldo_por_pagar(pedido) == D("-2320.00")  # 10 × 200 + IVA, a favor
    with pytest.raises(pagos.PagoRechazado):
        pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("1"), referencia="Otro")


def test_un_ajuste_en_menos_que_ya_no_alcanza_por_una_devolucion_se_rechaza_al_autorizar(
    g, almacenista, foto, pedir
):
    pedido = pedir(bultos="100")
    (bultos,) = pedido.renglones.all()
    recepcion = recepciones.recibir(
        almacenista, pedido, {bultos: D("100")}, ficha_de_la_foto=foto(pedido)
    )
    cemento = g.insumo("MAT-CEM")
    ajuste = ajustes.solicitar(
        almacenista, cemento, D("20"), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )

    devoluciones.devolver(
        almacenista, recepcion, {recepcion.renglones.get(): D("90")}, motivo="Llegaron rotos"
    )

    with pytest.raises(libro.MovimientoRechazado, match="hay 10 bulto"):
        ajustes.autorizar(g.direccion, ajuste)
    ajuste.refresh_from_db()
    assert ajuste.estado == EstadoDeAjuste.POR_AUTORIZAR
    assert libro.existencia(cemento) == D("10")


def test_un_conteo_que_ya_no_alcanza_por_una_devolucion_se_rechaza_al_autorizar(
    g, almacenista, foto, pedir
):
    pedido = pedir(bultos="100")
    (bultos,) = pedido.renglones.all()
    recepcion = recepciones.recibir(
        almacenista, pedido, {bultos: D("100")}, ficha_de_la_foto=foto(pedido)
    )
    cemento = g.insumo("MAT-CEM")
    conteo = conteos.crear(almacenista, g.obra, todos=True)
    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("95"))
    conteos.terminar(almacenista, conteo)

    devoluciones.devolver(
        almacenista, recepcion, {recepcion.renglones.get(): D("98")}, motivo="Llegaron rotos"
    )

    with pytest.raises(libro.MovimientoRechazado, match="hay 2 bulto"):
        conteos.autorizar(g.direccion, conteo)
    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    assert libro.existencia(cemento) == D("2")


def test_lo_hecho_antes_de_la_medianoche_lleva_la_fecha_local_en_su_nombre(
    g, almacenista, contabilidad, foto, pedir, time_machine
):
    # 23:30 del 15 de octubre en la Ciudad de México: en UTC ya es el 16.
    time_machine.move_to(datetime.datetime(2026, 10, 16, 5, 30, tzinfo=datetime.UTC), tick=False)
    pedido = pedir(bultos="100")
    (bultos,) = pedido.renglones.all()

    recepcion = recepciones.recibir(
        almacenista, pedido, {bultos: D("100")}, ficha_de_la_foto=foto(pedido)
    )
    pago = pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("100"), referencia="Anticipo")
    devolucion = devoluciones.devolver(
        almacenista, recepcion, {recepcion.renglones.get(): D("10")}, motivo="Llegaron rotos"
    )

    assert "Fecha: 15/10/2026" in _texto_del_pdf(pdf.del_pedido(pedido))
    assert str(recepcion) == f"recepción del {pedido} (15/10/2026)"
    assert str(pago) == f"pago de {pedido} · 15/10/2026"
    assert str(devolucion) == f"devolución del {pedido} (15/10/2026)"


# ───── La devolución a proveedor sale por la regla del libro (#781, D5) ─────


def _piso_con_60_piezas_recibidas(g, almacenista, foto):
    """El piso cerámico en M2 («1 PZA = 0.1666666667 M2»: 6 piezas por M2) con sus 10 M2 entrados
    en M2, que recibe además un pedido de 60 PZA (entran 10.000000002 M2), y del que salen 60
    PZA a Muros del Edificio 1: quedan 10 M2. Devuelve el piso y el renglón recibido."""
    cemento = g.insumo("MAT-CEM")
    piso = Insumo.objects.create(
        obra=g.obra,
        clave="MAT-PIS",
        descripcion="Piso cerámico",
        unidad="M2",
        tipo=cemento.tipo,
        naturaleza=cemento.naturaleza,
        costo=D("300"),
    )
    pza = unidades.definir(g.compras, piso, "PZA", D("0.1666666667"))
    libro.registrar_entrada(
        piso, Cantidad(D("10")), costo_unitario=D("300"), origen=g.obra, quien=almacenista
    )
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], piso, D("10"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )
    interceramic = proveedores.obtener_o_dar_de_alta(g.compras, "Interceramic")
    cotizaciones.capturar(g.compras, g.obra, interceramic, [Precio(piso, D("50"), pza)])
    (renglon,) = pedidos.propuesta(g.obra, interceramic)
    pedido = pedidos.crear(
        g.compras, g.obra, interceramic, robledo, [replace(renglon, cantidad=D("60"))]
    )
    recepcion = recepciones.recibir(
        almacenista, pedido, {pedido.renglones.get(): D("60")}, ficha_de_la_foto=foto(pedido)
    )
    salidas.registrar(almacenista, piso, g.muros(1), D("60"), unidad=pza, recibe="Cuadrilla")
    assert libro.existencia(piso) == D("10")
    return piso, recepcion.renglones.get()


def test_devolver_al_proveedor_las_60_piezas_se_lleva_los_10_m2_que_quedan(g, almacenista, foto):
    piso, recibido = _piso_con_60_piezas_recibidas(g, almacenista, foto)

    devoluciones.devolver(almacenista, recibido.recepcion, {recibido: D("60")}, motivo="Rotas")

    assert Movimiento.objects.filter(insumo=piso).latest("pk").saldo == D("0")
    assert DevolucionAProveedor.objects.count() == 1


def test_devolver_al_proveedor_lo_que_de_verdad_rebasa_la_existencia_no_se_registra(
    g, almacenista, foto
):
    """Control: con 0.0001 M2 más salidos antes, en la de Opus, las 60 PZA ya no son un resto."""
    piso, recibido = _piso_con_60_piezas_recibidas(g, almacenista, foto)
    salidas.registrar(almacenista, piso, g.muros(1), D("0.0001"), recibe="Cuadrilla")

    with pytest.raises(libro.MovimientoRechazado) as rechazo:
        devoluciones.devolver(almacenista, recibido.recepcion, {recibido: D("60")}, motivo="Rotas")

    assert str(rechazo.value) == "Piso cerámico: Sale más de la existencia: hay 9.9999 M2."
    assert not DevolucionAProveedor.objects.exists()
    assert libro.existencia(piso) == D("9.9999")

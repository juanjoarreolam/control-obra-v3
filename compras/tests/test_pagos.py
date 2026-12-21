"""Pagos de pedidos: contabilidad registra lo que pagó y el saldo por pagar baja.

En el sintético, 3 bultos de cemento a 195 sin IVA son 585 + 93.60 de IVA = 678.60.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.utils import timezone

import archivos
from compras import (
    comprometido,
    cotizaciones,
    empresas,
    pagos,
    pedidos,
    proveedores,
    recepciones,
    requisiciones,
)
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido, Pedido
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, arboleda
from cuentas.acciones import Accion
from cuentas.models import Rol
from obras.asignaciones import asignar_rol
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario
from tests.pagos_por_factura import transferencia

pytestmark = pytest.mark.django_db

HOY = datetime.date(2026, 10, 15)
# Mañana, calculado al correr la prueba: al recolectarla, la suite podría cruzar la medianoche
# antes de llegar al caso y la fecha «futura» ya sería hoy.
MANANA_AL_CORRER = object()
FOTO = b"\xff\xd8\xff remision 1"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def contabilidad(g):
    usuario = crear_usuario("contabilidad")
    asignar(usuario, "contabilidad", g.obra)
    return usuario


@pytest.fixture
def pedido(g):
    """Emitido: 3 bultos de cemento a 195 + IVA = 678.60."""
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("3"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    return pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))


def test_contabilidad_paga_en_parcialidades_antes_de_recibir_y_baja_el_saldo_por_pagar(
    contabilidad, pedido
):
    assert pagos.saldo_por_pagar(pedido) == D("678.60")

    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("300"), referencia="SPEI 123")
    pagos.registrar(
        contabilidad,
        pedido,
        fecha=HOY,
        monto=D("78.60"),
        referencia="SPEI 124",
        folio_de_factura="A-998",
    )

    assert pagos.pagado(pedido) == D("378.60")
    assert pagos.saldo_por_pagar(pedido) == D("300.00")
    assert [
        (
            p.transferencia.fecha,
            p.monto,
            p.transferencia.referencia,
            p.folio_de_factura,
            p.transferencia.registrado_por,
        )
        for p in pagos.de(pedido)
    ] == [
        (HOY, D("300"), "SPEI 123", "", contabilidad),
        (HOY, D("78.60"), "SPEI 124", "A-998", contabilidad),
    ]


def test_cerrar_con_faltante_ajusta_el_saldo_por_pagar_y_el_pedido_cerrado_admite_pagos(
    g, contabilidad, pedido, archivos_en_memoria
):
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("200"), referencia="Anticipo")
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    recepciones.recibir(
        almacenista, pedido, {pedido.renglones.get(): D("1")}, ficha_de_la_foto=subida.ficha
    )

    recepciones.cerrar_con_faltante(g.compras, pedido, "El proveedor ya no tiene")

    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO
    # Llegó 1 de 3 bultos: 195 + 31.20 de IVA = 226.20, menos el anticipo de 200.
    assert pagos.saldo_por_pagar(pedido) == D("26.20")
    assert pagos.admite_pagos(pedido)
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("26.20"), referencia="Finiquito")
    assert pagos.saldo_por_pagar(pedido) == D("0")


def test_solo_quien_tiene_el_permiso_registra_pagos(g, contabilidad, pedido):
    for usuario in (g.compras, g.direccion, g.residente):
        with pytest.raises(pagos.PagoRechazado):
            pagos.registrar(usuario, pedido, fecha=HOY, monto=D("100"), referencia="SPEI 1")

    assert pagos.saldo_por_pagar(pedido) == D("678.60")


def test_otro_rol_con_el_permiso_tambien_registra_pagos(g, pedido):
    tesoreria = Rol.objects.create(
        nombre="Tesorería", permisos=[Accion.VER_PAGOS, Accion.REGISTRAR_PAGOS]
    )
    tesorera = crear_usuario("tesorera")
    asignar_rol(crear_administrador("admin2"), tesorera, tesoreria, g.obra)

    pagos.registrar(tesorera, pedido, fecha=HOY, monto=D("78.60"), referencia="SPEI 9")

    assert pagos.saldo_por_pagar(pedido) == D("600.00")


def test_solo_se_pagan_pedidos_emitidos(g, contabilidad, pedido):
    pedidos.cancelar(g.compras, pedido, "Se consiguió más barato")
    g.obra.umbral_de_autorizacion = D("500")
    g.obra.save()
    # Lo cancelado volvió a quedar por pedir: se vuelve a pedir, ahora sobre el umbral.
    por_autorizar = pedidos.crear(
        g.compras,
        g.obra,
        pedido.proveedor,
        pedido.empresa,
        pedidos.propuesta(g.obra, pedido.proveedor),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )

    for sin_pagar in (pedido, por_autorizar):
        with pytest.raises(pagos.PagoRechazado, match="no se puede pagar"):
            pagos.registrar(contabilidad, sin_pagar, fecha=HOY, monto=D("100"), referencia="SPEI 1")


def test_no_se_paga_mas_que_el_saldo_por_pagar(contabilidad, pedido):
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("600"), referencia="SPEI 1")

    with pytest.raises(pagos.PagoRechazado) as rechazo:
        pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("78.61"), referencia="SPEI 2")
    assert str(rechazo.value) == "El pago rebasa el saldo por pagar del pedido CA-1: $78.60."

    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("78.60"), referencia="SPEI 2")
    assert pagos.saldo_por_pagar(pedido) == 0

    # Con saldo cero, el texto de siempre: sin «a favor».
    with pytest.raises(pagos.PagoRechazado) as rechazo:
        pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("1"), referencia="SPEI 3")
    assert str(rechazo.value) == "El pago rebasa el saldo por pagar del pedido CA-1: $0.00."


@pytest.mark.parametrize(
    ("cambio", "mensaje"),
    [
        ({"monto": D("0")}, "mayor que cero"),
        ({"monto": D("-5")}, "mayor que cero"),
        ({"monto": D("10.001")}, "centavos"),
        ({"referencia": "  "}, "referencia"),
        ({"fecha": MANANA_AL_CORRER}, "futura"),
    ],
)
def test_un_pago_lleva_monto_referencia_y_una_fecha_que_ya_paso(
    contabilidad, pedido, cambio, mensaje
):
    datos = {"fecha": HOY, "monto": D("100"), "referencia": "SPEI 1"} | cambio
    if datos["fecha"] is MANANA_AL_CORRER:
        datos["fecha"] = timezone.localdate() + datetime.timedelta(days=1)

    with pytest.raises(pagos.PagoRechazado, match=mensaje):
        pagos.registrar(contabilidad, pedido, **datos)

    assert pagos.de(pedido) == []


def test_la_cuenta_de_la_obra_trae_lo_pagado_y_el_saldo_de_cada_pedido_emitido(
    g, contabilidad, pedido
):
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("150"), referencia="Anticipo")
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("50"), referencia="Otro")
    comprometido.regresar([(pedido.renglones.get(), D("2"))])
    g.obra.umbral_de_autorizacion = D("100")
    g.obra.save()
    # Por autorizar (sin folio): todavía no se paga ni sale en la cuenta.
    pedidos.crear(
        g.compras,
        g.obra,
        pedido.proveedor,
        pedido.empresa,
        pedidos.propuesta(g.obra, pedido.proveedor),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )

    assert [(c.pedido, c.total, c.pagado, c.saldo) for c in pagos.cuenta(g.obra)] == [
        (pedido, D("226.20"), D("200"), D("26.20"))
    ]


def test_la_cuenta_de_la_obra_va_del_pedido_mas_reciente_al_mas_antiguo(g, contabilidad, pedido):
    # Del primer pedido (3 bultos) se regresa uno por pedir dos veces y se piden por separado.
    emitidos = [pedido]
    for _ in range(2):
        comprometido.regresar([(emitidos[0].renglones.get(), D("1"))])
        emitidos.append(
            pedidos.crear(
                g.compras,
                g.obra,
                pedido.proveedor,
                pedido.empresa,
                pedidos.propuesta(g.obra, pedido.proveedor),
            )
        )
    for emitido in emitidos:
        pagos.registrar(contabilidad, emitido, fecha=HOY, monto=D("10"), referencia="Anticipo")
    # Se crearon en otro orden que el de sus fechas: el segundo es el más antiguo.
    ahora = timezone.now()
    primero, segundo, tercero = emitidos
    for emitido, dias in ((primero, 0), (segundo, 2), (tercero, 1)):
        Pedido.objects.filter(pk=emitido.pk).update(creado_en=ahora - datetime.timedelta(days=dias))

    assert [c.pedido for c in pagos.cuenta(g.obra)] == [primero, tercero, segundo]


def test_si_ya_se_pago_mas_de_lo_que_quedo_pedido_el_saldo_queda_a_favor(contabilidad, pedido):
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("678.60"), referencia="SPEI 1")

    comprometido.regresar([(pedido.renglones.get(), D("1"))])

    assert pagos.saldo_por_pagar(pedido) == D("-226.20")
    with pytest.raises(pagos.PagoRechazado) as rechazo:
        pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("1"), referencia="SPEI 2")
    # El saldo a favor, con palabras y sin signo, como la cuenta de al lado («Saldo a favor»).
    assert str(rechazo.value) == (
        "El pedido CA-1 ya no tiene saldo por pagar: tiene $226.20 a favor."
    )
    assert [p.monto for p in pagos.de(pedido)] == [D("678.60")]


def test_un_centavo_a_favor_tambien_se_dice_con_palabras(contabilidad, pedido):
    # Se pagó un centavo de más por fuera del servicio, que no lo deja.
    transferencia(contabilidad, (pedido, "678.61"), fecha=HOY, referencia="SPEI 1")
    assert pagos.saldo_por_pagar(pedido) == D("-0.01")

    with pytest.raises(pagos.PagoRechazado) as rechazo:
        pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("1"), referencia="SPEI 2")

    assert str(rechazo.value) == "El pedido CA-1 ya no tiene saldo por pagar: tiene $0.01 a favor."


def test_el_rechazo_nombra_lo_que_se_paga_con_su_articulo():
    """`rebasa_el_saldo`, que usan también los pagos de subcontratos: lo que se paga va sin
    artículo, y en femenino una estimación. A ella no se llega con saldo a favor (su líquido se
    congela al enviarla), pero su frase es la de la spec: «La Estimación 2 del C-1 …»."""
    estimacion = "Estimación 2 del C-1"
    assert pagos.rebasa_el_saldo(estimacion, D("-116"), femenino=True, ve_costos=True) == (
        "La Estimación 2 del C-1 ya no tiene saldo por pagar: tiene $116.00 a favor."
    )
    assert pagos.rebasa_el_saldo(estimacion, D("78.60"), femenino=True, ve_costos=True) == (
        "El pago rebasa el saldo por pagar de la Estimación 2 del C-1: $78.60."
    )
    # Control: en masculino, «El» y «del».
    assert pagos.rebasa_el_saldo("anticipo del C-1", D("-116"), ve_costos=True) == (
        "El anticipo del C-1 ya no tiene saldo por pagar: tiene $116.00 a favor."
    )
    assert pagos.rebasa_el_saldo("anticipo del C-1", D("78.60"), ve_costos=False) == (
        "El pago rebasa el saldo por pagar del anticipo del C-1."
    )


def test_quien_no_ve_costos_lee_el_rechazo_sin_el_monto(g, contabilidad, pedido):
    # Registra pagos sin ver costos (ningún rol de serie es así).
    cajero = con_rol(
        crear_administrador("admin2"), crear_usuario("cajero"), g.obra, Accion.REGISTRAR_PAGOS
    )
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("600"), referencia="SPEI 1")

    with pytest.raises(pagos.PagoRechazado) as rechazo:
        pagos.registrar(cajero, pedido, fecha=HOY, monto=D("78.61"), referencia="SPEI 2")
    assert str(rechazo.value) == "El pago rebasa el saldo por pagar del pedido CA-1."

    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("78.60"), referencia="SPEI 2")
    comprometido.regresar([(pedido.renglones.get(), D("1"))])
    assert pagos.saldo_por_pagar(pedido) == D("-226.20")
    with pytest.raises(pagos.PagoRechazado) as rechazo:
        pagos.registrar(cajero, pedido, fecha=HOY, monto=D("1"), referencia="SPEI 3")
    assert str(rechazo.value) == "El pedido CA-1 ya no tiene saldo por pagar."

    # Control: contabilidad sí lee el monto.
    with pytest.raises(pagos.PagoRechazado) as rechazo:
        pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("1"), referencia="SPEI 3")
    assert str(rechazo.value) == (
        "El pedido CA-1 ya no tiene saldo por pagar: tiene $226.20 a favor."
    )


def test_un_pedido_cancelado_deja_de_deberse_y_su_anticipo_queda_a_favor(g, contabilidad, pedido):
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("200"), referencia="Anticipo")

    pedidos.cancelar(g.compras, pedido, "El proveedor no surte")

    pedido.refresh_from_db()
    assert pedido.total == 0
    assert pagos.saldo_por_pagar(pedido) == D("-200")
    assert [(c.pedido, c.total, c.pagado, c.saldo) for c in pagos.cuenta(g.obra)] == [
        (pedido, D(0), D("200"), D("-200"))
    ]

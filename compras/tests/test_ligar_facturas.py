"""Ligar una factura a su pedido: en el detalle de una por ligar, compras ve los pedidos de ese
proveedor y esa empresa, del más parecido al menos, y la liga a uno.

Los XML son los inventados de `compras.tests.cfdis`: el ingreso de María Rosales trae un importe
con IVA de 9,955.24 y un total de 9,847.18 tras retenciones; lo que falta facturar se compara con
el importe con IVA. Cada pedido es de un artículo de la bolsa con IVA de 16 %.
"""

import datetime
import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse
from django.utils import timezone

from cfdi.memoria import CANCELADO
from compras import cuadre, empresas, facturas
from compras.models import (
    ArticuloDeLaBolsa,
    Comprobante,
    EstadoDePedido,
    Pedido,
    Proveedor,
    RenglonDePedido,
    SituacionDeLaFactura,
)
from compras.tests.cfdis import (
    EMISOR,
    OTRO_EMISOR,
    RECEPTOR,
    factura_por,
    uuid_de_la_factura,
    xml,
)
from compras.tests.test_bandeja_de_facturas import _liga_del_menu
from cuentas.acciones import Accion
from cuentas.models import Cambio
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

OTRA_EMPRESA = "CAA010101AB1"


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def obra():
    return crear_obra("Real de Minas")


@pytest.fixture
def compras(admin, obra):
    """Edita pedidos y ve costos en Real de Minas: ahí liga."""
    return con_rol(admin, crear_usuario("compras"), obra, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)


@pytest.fixture
def demo(admin):
    return empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(admin, "Constructora Robledo", clave="CA", rfc=OTRA_EMPRESA)


@pytest.fixture
def rosales(admin, demo, obra):
    """La emisora de los XML de prueba: proveedor validado, con un pedido emitido de la Obra
    Demo."""
    return proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin, obra=obra)


@pytest.fixture
def aceros(admin, demo, obra):
    """La emisora de la sustitución: proveedor validado, con un pedido emitido de la Obra Demo."""
    return proveedor_validado(demo, OTRO_EMISOR, "Aceros del Arboleda", quien=admin, obra=obra)


def _subir(quien, *contenidos: bytes) -> list:
    resultados = facturas.subir(quien, [(f"{i}.xml", c) for i, c in enumerate(contenidos)])
    assert {r.que_paso for r in resultados} == {facturas.QuePaso.NUEVA}, resultados
    return [r.comprobante for r in resultados]


def _pedido(
    quien,
    obra,
    proveedor: Proveedor,
    empresa,
    numero: int | None,
    precio: str,
    estado=EstadoDePedido.EMITIDO,
) -> Pedido:
    """Un pedido de un artículo de la bolsa: una pieza a `precio` sin IVA, más 16 % de IVA. Con
    folio se emitió: lleva su fecha de emisión; sin folio, nunca se emitió."""
    articulo = ArticuloDeLaBolsa.objects.create(
        obra=obra,
        numero=ArticuloDeLaBolsa.objects.filter(obra=obra).count() + 1,
        pedido_por=quien,
        descripcion="Andamio tubular",
        unidad="pieza",
        cantidad=D(1),
    )
    pedido = Pedido.objects.create(
        obra=obra,
        proveedor=proveedor,
        empresa=empresa,
        numero=numero,
        estado=estado,
        emitido_en=None if numero is None else timezone.now(),
        creado_por=quien,
    )
    RenglonDePedido.objects.create(
        pedido=pedido,
        articulo=articulo,
        descripcion=articulo.descripcion,
        unidad=articulo.unidad,
        cantidad=D(1),
        precio=D(precio),
    )
    return pedido


def _propuestos(quien, factura) -> list[tuple]:
    return [
        (p.pedido, p.total, p.ya_facturado, p.falta_facturar)
        for p in facturas.propuestos(quien, factura).pedidos
    ]


# Servicio: los pedidos propuestos.


def test_propone_por_folio_los_emitidos_o_cerrados_del_proveedor_y_la_empresa(
    admin, obra, compras, demo, robledo, rosales, aceros, archivos_en_memoria
):
    (factura,) = _subir(admin, xml("ingreso"))
    # Creados en otro orden que el del folio, que tampoco es el de lo cerca que les queda la
    # factura ni el de los totales.
    igual = _pedido(admin, obra, rosales, demo, 12, "8582.59")  # 9,955.80
    rebasa = _pedido(admin, obra, rosales, demo, 9, "6896.55", EstadoDePedido.CERRADO)  # 8,000.00
    parcial = _pedido(admin, obra, rosales, demo, 3, "9051.72")  # 10,500.00
    # No se proponen: ni otro estado, ni otro proveedor, ni otra empresa.
    _pedido(admin, obra, rosales, demo, 4, "8582.59", EstadoDePedido.CANCELADO)
    _pedido(admin, obra, rosales, demo, None, "8582.59", EstadoDePedido.POR_AUTORIZAR)
    _pedido(admin, obra, rosales, demo, None, "8582.59", EstadoDePedido.RECHAZADO)
    _pedido(admin, obra, aceros, demo, 5, "8582.59")
    _pedido(admin, obra, rosales, robledo, 1, "8582.59")

    assert _propuestos(compras, factura) == [
        (parcial, D("10500.00"), D(0), D("10500.00")),
        (rebasa, D("8000.00"), D(0), D("8000.00")),
        (igual, D("9955.80"), D(0), D("9955.80")),
    ]


def test_solo_propone_los_de_las_obras_donde_edita_pedidos_y_ve_costos_y_cuenta_los_demas(
    admin, obra, compras, demo, rosales, archivos_en_memoria
):
    sin_costos = crear_obra("Los Arcos")  # ahí edita pedidos, pero no ve costos
    con_rol(admin, compras, sin_costos, Accion.EDITAR_PEDIDOS)
    (factura,) = _subir(admin, xml("ingreso"))
    en_la_suya = _pedido(admin, obra, rosales, demo, 1, "9051.72")
    _pedido(admin, sin_costos, rosales, demo, 2, "8582.59")  # el más parecido

    propuestos = facturas.propuestos(compras, factura)
    assert [p.pedido for p in propuestos.pedidos] == [en_la_suya]
    assert propuestos.otros == 1


def test_una_factura_en_otra_moneda_no_se_acerca_a_ningun_pedido(
    admin, obra, compras, demo, rosales, archivos_en_memoria
):
    """La cercanía ordena las facturas por ligar de un pedido (`facturas.en_el_orden_del_pedido`):
    la de otra moneda no se compara."""
    en_dolares, en_pesos = _subir(
        admin,
        xml("ingreso", cambios={'Moneda="MXN"': 'Moneda="USD" TipoCambio="18.25"'}),
        xml("ingreso", uuid=SEGUNDA),
    )
    pedido = _pedido(admin, obra, rosales, demo, 1, "8582.59")  # 9,955.80

    # Control: la de pesos ($9,955.24) le dejaría $0.56 por facturar.
    assert facturas.cercanias(pedido, [en_dolares, en_pesos]) == {en_pesos.pk: D("0.56")}


@pytest.mark.parametrize(
    ("subtotal", "iva", "cercania"),
    [
        ("999.14", "159.86", D("1.00")),  # 1,159.00: faltaría un peso
        ("1000.86", "160.14", D("1.00")),  # 1,161.00: sobraría un peso
        ("999.13", "159.86", D("1.01")),  # 1,158.99
        ("1000.87", "160.14", D("1.01")),  # 1,161.01
    ],
)
def test_la_cercania_es_lo_que_le_faltaria_o_sobraria_al_pedido_sin_signo(
    subtotal, iva, cercania, admin, obra, compras, demo, rosales, archivos_en_memoria
):
    (factura,) = _subir(admin, factura_por(1, subtotal, iva))
    pedido = _pedido(admin, obra, rosales, demo, 1, "1000.00")  # 1,160.00

    assert facturas.cercanias(pedido, [factura]) == {factura.pk: cercania}


SEGUNDA = "5f3c9a1e-7b2d-4c8e-9a41-000000000002"


# Servicio: ligar.


def test_ligar_deja_la_factura_ligada_con_quien_y_cuando_y_sube_lo_ya_facturado_del_pedido(
    admin, obra, compras, demo, rosales, archivos_en_memoria
):
    primera, segunda = _subir(admin, xml("ingreso"), xml("ingreso", uuid=SEGUNDA))
    pedido = _pedido(admin, obra, rosales, demo, 7, "17164.69")  # 19,911.04
    otro = _pedido(admin, obra, rosales, demo, 8, "9051.72")  # 10,500.00
    antes, cambios = timezone.now(), Cambio.objects.count()

    facturas.ligar(compras, primera, pedido)

    primera.refresh_from_db()
    assert (primera.situacion, primera.pedido, primera.decidida_por) == (
        SituacionDeLaFactura.LIGADA,
        pedido,
        compras,
    )
    assert antes <= primera.decidida_en <= timezone.now()
    assert Cambio.objects.count() == cambios + 1
    renglon = Cambio.objects.latest("pk")
    assert renglon.quien == compras
    assert renglon.descripcion == (
        "Ligó la factura A1532 de María Rosales Gómez al pedido COD-7 de Real de Minas."
    )

    # Lo ya facturado del pedido subió con la primera: a la segunda le queda igual.
    assert _propuestos(compras, segunda) == [
        (pedido, D("19911.04"), D("9955.24"), D("9955.80")),
        (otro, D("10500.00"), D(0), D("10500.00")),
    ]
    facturas.ligar(compras, segunda, pedido)
    assert set(pedido.facturas.all()) == {primera, segunda}


def _sin_ligar(comprobante, situacion=SituacionDeLaFactura.POR_LIGAR) -> bool:
    comprobante.refresh_from_db()
    return (
        comprobante.situacion,
        comprobante.pedido,
        comprobante.decidida_por,
        comprobante.decidida_en,
    ) == (situacion, None, None, None)


# Por qué se rechaza ligar la factura de María Rosales a Constructora Obra Demo a cada pedido.
RECHAZOS = {
    "otra_empresa": (
        "El pedido CA-1 es de Constructora Robledo y la factura, de Constructora Obra Demo."
    ),
    "otro_proveedor": (
        "El pedido COD-1 es a Aceros del Arboleda y la factura la emitió otro RFC (ROGM750312K45)."
    ),
    "por_autorizar": (
        "El pedido a María Rosales Gómez está por autorizar: solo se ligan pedidos emitidos o "
        "cerrados."
    ),
    "cancelado": "El pedido COD-1 está cancelado: solo se ligan pedidos emitidos o cerrados.",
    "obra_donde_no_liga": "No puedes ligar facturas a los pedidos de Los Arcos.",
}


@pytest.mark.parametrize("cual", RECHAZOS)
def test_ligar_a_un_pedido_que_no_le_toca_se_rechaza_sin_cambiar_nada(
    cual, admin, obra, compras, demo, robledo, rosales, aceros, archivos_en_memoria
):
    sin_costos = crear_obra("Los Arcos")  # ahí edita pedidos, pero no ve costos
    con_rol(admin, compras, sin_costos, Accion.EDITAR_PEDIDOS)
    (factura,) = _subir(admin, xml("ingreso"))
    malo = {
        "otra_empresa": lambda: _pedido(admin, obra, rosales, robledo, 1, "8582.59"),
        "otro_proveedor": lambda: _pedido(admin, obra, aceros, demo, 1, "8582.59"),
        "por_autorizar": lambda: _pedido(
            admin, obra, rosales, demo, None, "8582.59", EstadoDePedido.POR_AUTORIZAR
        ),
        "cancelado": lambda: _pedido(
            admin, obra, rosales, demo, 1, "8582.59", EstadoDePedido.CANCELADO
        ),
        "obra_donde_no_liga": lambda: _pedido(admin, sin_costos, rosales, demo, 1, "8582.59"),
    }[cual]()
    bueno = _pedido(admin, obra, rosales, demo, 9, "9051.72", EstadoDePedido.CERRADO)
    cambios = Cambio.objects.count()

    with pytest.raises(facturas.FacturaRechazada) as rechazo:
        facturas.ligar(compras, factura, malo)
    assert str(rechazo.value) == RECHAZOS[cual]
    assert _sin_ligar(factura)
    assert Cambio.objects.count() == cambios

    facturas.ligar(compras, factura, bueno)  # control: la misma factura sí se liga
    factura.refresh_from_db()
    assert factura.pedido == bueno


def test_un_egreso_o_un_complemento_de_pago_no_se_ligan(
    admin, obra, compras, demo, rosales, archivos_en_memoria
):
    factura, egreso, pago = _subir(admin, xml("ingreso"), xml("egreso"), xml("pago"))
    pedido = _pedido(admin, obra, rosales, demo, 1, "8582.59")
    cambios = Cambio.objects.count()

    for comprobante, motivo in (
        (egreso, "Un egreso no se liga a un pedido: sigue a las facturas que relaciona."),
        (pago, "Un complemento de pago no se liga a un pedido: sigue a las facturas que paga."),
    ):
        with pytest.raises(facturas.FacturaRechazada) as rechazo:
            facturas.ligar(compras, comprobante, pedido)
        assert str(rechazo.value) == motivo
        assert _sin_ligar(comprobante, situacion="")
    assert Cambio.objects.count() == cambios

    facturas.ligar(compras, factura, pedido)  # control: la factura del mismo proveedor sí
    factura.refresh_from_db()
    assert factura.pedido == pedido


def test_una_factura_ya_ligada_no_se_vuelve_a_ligar(
    admin, obra, compras, demo, rosales, archivos_en_memoria
):
    (factura,) = _subir(admin, xml("ingreso"))
    primero = _pedido(admin, obra, rosales, demo, 1, "8582.59")
    segundo = _pedido(admin, obra, rosales, demo, 2, "9051.72")
    facturas.ligar(compras, factura, primero)

    with pytest.raises(facturas.FacturaRechazada) as rechazo:
        facturas.ligar(compras, factura, segundo)
    assert str(rechazo.value) == "La factura A1532 ya está ligada al pedido COD-1."
    factura.refresh_from_db()
    assert factura.pedido == primero


def test_a_quien_no_abre_los_pedidos_de_esa_obra_el_rechazo_no_le_nombra_el_pedido(
    client, admin, obra, compras, demo, rosales, archivos_en_memoria
):
    """Nora liga en Los Arcos y en Real de Minas solo ve pagos y costos: abre el COD-1 en «Pedidos
    por facturar», pero no los pedidos de esa obra. El rechazo dice lo que «Ligadas»."""
    los_arcos = crear_obra("Los Arcos")
    nora = con_rol(
        admin, crear_usuario("nora"), los_arcos, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS
    )
    con_rol(admin, nora, obra, Accion.VER_PAGOS, Accion.VER_COSTOS)
    (factura,) = _subir(admin, xml("ingreso"))
    cod_1 = _pedido(admin, obra, rosales, demo, 1, "8582.59")
    en_los_arcos = _pedido(admin, los_arcos, rosales, demo, 2, "9051.72")
    facturas.ligar(compras, factura, cod_1)
    client.force_login(nora)
    bandeja = reverse("compras:facturas")
    ligadas = {"empresa": demo.pk, "pestana": "ligadas", "factura": factura.pk}

    with pytest.raises(facturas.FacturaRechazada) as rechazo:
        facturas.ligar(nora, factura, en_los_arcos)

    assert str(rechazo.value) == "La factura A1532 ya está ligada a un pedido de otra obra."
    en_ligadas = elemento(client.get(bandeja, ligadas).text, "[data-ligada]")
    assert "Ligada a un pedido de otra obra" in en_ligadas
    # Control: sí lo abre en «Pedidos por facturar».
    elegido = {"empresa": demo.pk, "pestana": "pedidos_por_facturar", "pedido": cod_1.pk}
    assert "COD-1" in elemento(client.get(bandeja, elegido).text, "#detalle")


# Con dos motivos a la vez, ligar una sola dice el de siempre (#137: «los mismos motivos de
# hoy»): primero el del tipo de comprobante, luego el permiso, luego el de la factura y al final
# el del pedido. Cada caso: el motivo que dice y, sin el primero, el segundo, que también estaba.
EGRESO = "Un egreso no se liga a un pedido: sigue a las facturas que relaciona."
PAGO = "Un complemento de pago no se liga a un pedido: sigue a las facturas que paga."
SIN_PERMISO = "No puedes ligar facturas a los pedidos de Los Arcos."
LIGADA_AL_COD_1 = "La factura A1532 ya está ligada al pedido COD-1."
COD_2_CANCELADO = "El pedido COD-2 está cancelado: solo se ligan pedidos emitidos o cerrados."
DOS_MOTIVOS = {
    "egreso_en_una_obra_donde_no_liga": (EGRESO, SIN_PERMISO),
    "complemento_a_un_pedido_cancelado": (PAGO, COD_2_CANCELADO),
    "ligada_a_un_pedido_cancelado": (LIGADA_AL_COD_1, COD_2_CANCELADO),
    "no_es_de_pedido_a_un_pedido_por_autorizar": (
        "La factura A1532 está marcada como «no es de pedido»: regrésala a por ligar para ligarla.",
        "El pedido a María Rosales Gómez está por autorizar: solo se ligan pedidos emitidos o "
        "cerrados.",
    ),
    "cancelada_en_el_sat_a_un_pedido_cancelado": (
        "La factura A1532 está cancelada en el SAT: ya no se liga.",
        COD_2_CANCELADO,
    ),
    "a_un_pedido_cancelado_de_otra_empresa": (
        "El pedido CA-1 es de Constructora Robledo y la factura, de Constructora Obra Demo.",
        COD_2_CANCELADO,
    ),
    # El permiso, antes que la factura y que el pedido.
    "ligada_en_una_obra_donde_no_liga": (SIN_PERMISO, LIGADA_AL_COD_1),
    "a_un_pedido_cancelado_en_una_obra_donde_no_liga": (SIN_PERMISO, COD_2_CANCELADO),
}


@pytest.mark.parametrize("cual", DOS_MOTIVOS)
def test_con_dos_motivos_ligar_una_sola_dice_el_de_siempre(
    cual, admin, obra, compras, demo, robledo, rosales, archivos_en_memoria, sat_en_memoria
):
    sin_costos = crear_obra("Los Arcos")  # ahí edita pedidos, pero no ve costos: no liga
    con_rol(admin, compras, sin_costos, Accion.EDITAR_PEDIDOS)
    factura, otra, egreso, pago = _subir(
        admin, xml("ingreso"), xml("ingreso", uuid=SEGUNDA), xml("egreso"), xml("pago")
    )
    cod_1 = _pedido(admin, obra, rosales, demo, 1, "8582.59")
    cancelado = _pedido(admin, obra, rosales, demo, 2, "8582.59", EstadoDePedido.CANCELADO)
    por_autorizar = _pedido(
        admin, obra, rosales, demo, None, "8582.59", EstadoDePedido.POR_AUTORIZAR
    )
    en_los_arcos = _pedido(admin, sin_costos, rosales, demo, 3, "8582.59")
    cancelado_en_los_arcos = _pedido(
        admin, sin_costos, rosales, demo, 4, "8582.59", EstadoDePedido.CANCELADO
    )
    de_robledo = _pedido(admin, obra, rosales, robledo, 1, "8582.59", EstadoDePedido.CANCELADO)
    if cual.startswith("ligada"):
        facturas.ligar(compras, factura, cod_1)
    if cual.startswith("no_es_de_pedido"):
        facturas.marcar(compras, factura)
    if cual.startswith("cancelada"):
        sat_en_memoria.responder(factura.uuid, CANCELADO)
        facturas.revisar_estatus([factura])
    con_los_dos, sin_el_primero = {
        "egreso_en_una_obra_donde_no_liga": ((egreso, en_los_arcos), (otra, en_los_arcos)),
        "complemento_a_un_pedido_cancelado": ((pago, cancelado), (otra, cancelado)),
        "ligada_a_un_pedido_cancelado": ((factura, cancelado), (otra, cancelado)),
        "no_es_de_pedido_a_un_pedido_por_autorizar": (
            (factura, por_autorizar),
            (otra, por_autorizar),
        ),
        "cancelada_en_el_sat_a_un_pedido_cancelado": ((factura, cancelado), (otra, cancelado)),
        "a_un_pedido_cancelado_de_otra_empresa": ((factura, de_robledo), (otra, cancelado)),
        "ligada_en_una_obra_donde_no_liga": ((factura, en_los_arcos), (factura, cod_1)),
        "a_un_pedido_cancelado_en_una_obra_donde_no_liga": (
            (otra, cancelado_en_los_arcos),
            (otra, cancelado),
        ),
    }[cual]
    cambios = Cambio.objects.count()

    for (comprobante, pedido), motivo in zip(
        (con_los_dos, sin_el_primero), DOS_MOTIVOS[cual], strict=True
    ):
        with pytest.raises(facturas.FacturaRechazada) as rechazo:
            facturas.ligar(compras, comprobante, pedido)
        assert str(rechazo.value) == motivo
    assert Cambio.objects.count() == cambios


# Servicio: la que sustituye (04) a una ligada se liga sola al subirla (#457).


def test_la_que_sustituye_a_una_ligada_se_liga_sola_al_mismo_pedido_y_lo_dice(
    admin, obra, compras, demo, rosales, archivos_en_memoria
):
    pedido = _pedido(admin, obra, rosales, demo, 7, "1800.00")  # 2,088.00
    # Al que más se parece la nueva, por lo que le falta facturar, es al otro.
    _pedido(admin, obra, rosales, demo, 8, "1724.14")  # 2,000.00
    (vieja,) = _subir(admin, factura_por(1, "1800.00", "288.00", fecha="2026-10-20T10:00:00"))
    facturas.ligar(compras, vieja, pedido)
    antes, cambios = timezone.now(), Cambio.objects.count()

    (resultado,) = facturas.subir(
        admin,
        [("A2.xml", factura_por(2, "1724.14", "275.86", relaciona=(("04", vieja.uuid),)))],
    )

    assert (resultado.que_paso, resultado.motivo) == (
        facturas.QuePaso.NUEVA,
        "Se ligó sola al pedido COD-7: sustituye a A1.",
    )
    nueva = resultado.comprobante
    nueva.refresh_from_db()
    assert (nueva.situacion, nueva.pedido, nueva.decidida_por) == (
        SituacionDeLaFactura.LIGADA,
        pedido,
        admin,
    )
    assert antes <= nueva.decidida_en <= timezone.now()
    # Un renglón del historial por la subida y otro por la factura que se ligó sola.
    assert Cambio.objects.count() == cambios + 2
    assert Cambio.objects.filter(detalle__factura=nueva.pk).get().descripcion == (
        "La factura A2 de María Rosales Gómez se ligó sola al pedido COD-7 de Real de Minas: "
        "sustituye a A1."
    )
    # En el cuadre, la sustituida deja de contar.
    del_pedido = cuadre.de(pedido)
    assert [(f, f.sustituida) for f in del_pedido.facturas] == [(vieja, True), (nueva, False)]
    assert del_pedido.facturado == D("2000.00")


def test_la_que_sustituye_a_una_por_ligar_o_relaciona_una_ligada_sin_sustituirla_entra_por_ligar(
    admin, obra, compras, demo, rosales, archivos_en_memoria
):
    pedido = _pedido(admin, obra, rosales, demo, 7, "1800.00")
    por_ligar, ligada = _subir(
        admin, factura_por(1, "1800.00", "288.00"), factura_por(2, "1800.00", "288.00")
    )
    facturas.ligar(compras, ligada, pedido)

    resultados = facturas.subir(
        admin,
        [
            ("A3.xml", factura_por(3, "900.00", "144.00", relaciona=(("04", por_ligar.uuid),))),
            ("A4.xml", factura_por(4, "900.00", "144.00", relaciona=(("07", ligada.uuid),))),
        ],
    )

    assert [(r.que_paso, r.motivo) for r in resultados] == [(facturas.QuePaso.NUEVA, "")] * 2
    assert all(_sin_ligar(r.comprobante) for r in resultados)

    # Control: la que sustituye a la ligada sí se liga sola.
    (resultado,) = facturas.subir(
        admin, [("A5.xml", factura_por(5, "900.00", "144.00", relaciona=(("04", ligada.uuid),)))]
    )
    assert resultado.motivo == "Se ligó sola al pedido COD-7: sustituye a A2."


def test_la_que_sustituye_a_una_ligada_y_vuelve_a_llegar_por_ligar_se_liga_sola_como_una_nueva(
    admin, obra, compras, demo, rosales, archivos_en_memoria
):
    """La subida se cortó antes de ligarla; al volver a llegar (el script la reintenta, alguien la
    vuelve a subir) es repetida."""
    pedido = _pedido(admin, obra, rosales, demo, 7, "1800.00")  # 2,088.00
    _pedido(admin, obra, rosales, demo, 8, "1724.14")  # 2,000.00: al que más se parece
    (vieja,) = _subir(admin, factura_por(1, "1800.00", "288.00", fecha="2026-10-20T10:00:00"))
    sustituta = factura_por(2, "1724.14", "275.86", relaciona=(("04", vieja.uuid),))
    (primera,) = facturas.subir(admin, [("A2.xml", sustituta)])
    assert primera.motivo == ""  # la vieja aún estaba por ligar
    # La subida cortada: la vieja ya estaba ligada. (Con la nueva guardada, ya no se liga: #481.)
    _ligada_por_debajo(vieja, pedido)
    antes, cambios = timezone.now(), Cambio.objects.count()

    (resultado,) = facturas.subir(admin, [("copia de A2.xml", sustituta)])

    assert (resultado.que_paso, resultado.motivo) == (
        facturas.QuePaso.REPETIDA,
        "Se ligó sola al pedido COD-7: sustituye a A1.",
    )
    nueva = Comprobante.objects.get(pk=primera.comprobante.pk)
    assert (nueva.situacion, nueva.pedido, nueva.decidida_por) == (
        SituacionDeLaFactura.LIGADA,
        pedido,
        admin,
    )
    assert antes <= nueva.decidida_en <= timezone.now()
    assert Cambio.objects.count() == cambios + 2
    assert Cambio.objects.filter(detalle__factura=nueva.pk).get().descripcion == (
        "La factura A2 de María Rosales Gómez se ligó sola al pedido COD-7 de Real de Minas: "
        "sustituye a A1."
    )
    # En el cuadre, la sustituida deja de contar.
    assert cuadre.de(pedido).facturado == D("2000.00")


def _ligada_por_debajo(factura, pedido) -> None:
    """La deja ligada sin `facturas.ligar`, que ya no liga una sustituida."""
    Comprobante.objects.filter(pk=factura.pk).update(
        situacion=SituacionDeLaFactura.LIGADA, pedido=pedido
    )


@pytest.mark.parametrize("cual", ["ligada", "cancelada"])
def test_la_repetida_ya_ligada_o_cancelada_en_el_sat_no_cambia_aunque_sustituya_a_una_ligada(
    cual, admin, obra, compras, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = _pedido(admin, obra, rosales, demo, 7, "1800.00")
    otro = _pedido(admin, obra, rosales, demo, 8, "1800.00")
    (vieja,) = _subir(admin, factura_por(1, "1800.00", "288.00"))
    sustitutas = [
        (f"A{n}.xml", factura_por(n, "900.00", "144.00", relaciona=(("04", vieja.uuid),)))
        for n in (2, 3)
    ]
    if cual == "cancelada":
        sat_en_memoria.responder(uuid_de_la_factura(2), CANCELADO)
    a2, _ = (r.comprobante for r in facturas.subir(admin, sustitutas))  # la vieja, por ligar
    if cual == "ligada":
        facturas.ligar(compras, a2, otro)
    _ligada_por_debajo(vieja, pedido)  # como en una subida cortada

    repetida, control = facturas.subir(admin, sustitutas)

    assert (repetida.que_paso, repetida.motivo) == (facturas.QuePaso.REPETIDA, "")
    a2.refresh_from_db()
    assert (a2.situacion, a2.pedido) == {
        "ligada": (SituacionDeLaFactura.LIGADA, otro),
        "cancelada": (SituacionDeLaFactura.POR_LIGAR, None),
    }[cual]
    # La otra repetida del mismo envío, por ligar y vigente, se liga sola si a A1 no la sustituye
    # ya otra ligada (A2, ligada al COD-8): así no contarían las dos (ADR 0035).
    assert (control.que_paso, control.motivo) == (
        facturas.QuePaso.REPETIDA,
        {
            "ligada": "Lo que sustituye ya lo sustituye otra factura ligada.",
            "cancelada": "Se ligó sola al pedido COD-7: sustituye a A1.",
        }[cual],
    )


def _con(contenido: bytes, antes: str, despues: str) -> bytes:
    assert antes.encode() in contenido, antes
    return contenido.replace(antes.encode(), despues.encode())


OTRO_EMISOR_U_OTRA_EMPRESA = (
    "Dice sustituir un comprobante de otro emisor o de otra empresa: se liga a mano."
)


@pytest.mark.parametrize(
    ("cual", "por_que"),
    [
        ("cancelado", "El pedido ya no está emitido ni cerrado."),
        ("otra_empresa", OTRO_EMISOR_U_OTRA_EMPRESA),
        ("otro_emisor", OTRO_EMISOR_U_OTRA_EMPRESA),
        ("dos_pedidos", "Sustituye facturas de pedidos distintos."),
    ],
)
def test_la_sustituta_no_se_liga_sola_a_un_pedido_al_que_no_se_ligaria_a_mano(
    cual, por_que, admin, obra, compras, demo, robledo, rosales, aceros, archivos_en_memoria
):
    pedido = _pedido(admin, obra, rosales, demo, 7, "1800.00")
    otro = _pedido(admin, obra, rosales, demo, 8, "1800.00")
    vieja, de_otro = _subir(
        admin, factura_por(1, "1800.00", "288.00"), factura_por(2, "1800.00", "288.00")
    )
    facturas.ligar(compras, vieja, pedido)
    facturas.ligar(compras, de_otro, otro)
    sustituta = factura_por(3, "1800.00", "288.00", relaciona=(("04", vieja.uuid),))
    match cual:
        case "cancelado":  # el pedido se canceló con la vieja ligada
            Pedido.objects.filter(pk=pedido.pk).update(estado=EstadoDePedido.CANCELADO)
        case "otra_empresa":  # la nueva es para otra empresa del grupo
            proveedor_validado(robledo, EMISOR, quien=admin, obra=obra)
            sustituta = _con(sustituta, f'Rfc="{RECEPTOR}"', f'Rfc="{OTRA_EMPRESA}"')
        case "otro_emisor":  # y la emitió otro proveedor
            sustituta = _con(sustituta, f'Rfc="{EMISOR}"', f'Rfc="{OTRO_EMISOR}"')
        case "dos_pedidos":  # sustituye a dos, cada una en su pedido
            sustituta = factura_por(
                3, "3600.00", "576.00", relaciona=(("04", vieja.uuid), ("04", de_otro.uuid))
            )

    (resultado,) = facturas.subir(admin, [("A3.xml", sustituta)])

    # A mano, la subida dice por qué no se ligó sola (ADR 0035).
    assert (resultado.que_paso, resultado.motivo) == (facturas.QuePaso.NUEVA, por_que)
    assert _sin_ligar(resultado.comprobante)
    # Control: en el mismo pedido de la otra, la que la sustituye sí se liga sola.
    (control,) = facturas.subir(
        admin, [("A4.xml", factura_por(4, "1800.00", "288.00", relaciona=(("04", de_otro.uuid),)))]
    )
    assert control.motivo == "Se ligó sola al pedido COD-8: sustituye a A2."


def test_la_que_llega_ya_sustituida_no_se_liga_sola_aunque_sustituya_a_una_ligada(
    admin, obra, compras, demo, rosales, archivos_en_memoria
):
    """Una cadena de tres que llega en desorden: A1 ligada, luego A3 (sustituye a A2, aún sin
    subir) y al final A2 (sustituye a A1). A2 llega ya sustituida por A3: como a mano, no se liga
    (#481)."""
    pedido = _pedido(admin, obra, rosales, demo, 7, "2500.00")
    (a1,) = _subir(admin, factura_por(1, "2500.00", "400.00", fecha="2026-10-20T10:00:00"))
    facturas.ligar(compras, a1, pedido)
    (a3,) = facturas.subir(
        admin,
        [
            (
                "A3.xml",
                factura_por(
                    3,
                    "1000.00",
                    "160.00",
                    fecha="2026-10-27T10:00:00",
                    relaciona=(("04", uuid_de_la_factura(2)),),
                ),
            )
        ],
    )
    assert a3.motivo == ""  # A2 aún no está: A3 no sustituye a ninguna ligada

    (a2,) = facturas.subir(
        admin,
        [
            (
                "A2.xml",
                factura_por(
                    2,
                    "2000.00",
                    "320.00",
                    fecha="2026-10-25T10:00:00",
                    relaciona=(("04", a1.uuid),),
                ),
            )
        ],
    )

    assert (a2.que_paso, a2.motivo) == (facturas.QuePaso.NUEVA, "")
    assert _sin_ligar(a2.comprobante)
    # Control: la que sustituye a A1 sin que otra la sustituya sí se liga sola.
    (control,) = facturas.subir(
        admin, [("A4.xml", factura_por(4, "1500.00", "240.00", relaciona=(("04", a1.uuid),)))]
    )
    assert control.motivo == "Se ligó sola al pedido COD-7: sustituye a A1."


# Pantalla: la bandeja de facturas.

URL = "compras:facturas"


def _texto(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _bandeja(client, empresa, **pedido) -> str:
    """La bandeja de `empresa`, en «Por ligar» si no pide otra pestaña."""
    return client.get(reverse(URL), {"empresa": empresa.pk, "pestana": "por_ligar", **pedido}).text


def test_el_detalle_propone_los_pedidos_por_folio_y_cada_uno_enlaza_a_la_pestana(
    client, admin, obra, compras, demo, rosales, archivos_en_memoria
):
    sin_costos = crear_obra("Los Arcos")  # ahí edita pedidos, pero no ve costos
    con_rol(admin, compras, sin_costos, Accion.EDITAR_PEDIDOS)
    _, ya = _subir(admin, xml("ingreso"), xml("ingreso", uuid=SEGUNDA))  # la primera, por ligar
    rebasa = _pedido(admin, obra, rosales, demo, 1, "6896.55", EstadoDePedido.CERRADO)  # 8,000.00
    igual = _pedido(admin, obra, rosales, demo, 2, "17164.69")  # 19,911.04
    _pedido(admin, obra, rosales, demo, 3, "9051.72")  # 10,500.00
    _pedido(admin, sin_costos, rosales, demo, 4, "8582.59")
    facturas.ligar(compras, ya, igual)  # al igual ya le facturaron 9,955.24
    client.force_login(compras)

    detalle = elemento(_bandeja(client, demo), "[data-detalle]")
    renglones = elementos(detalle, "[data-propuesto]")
    assert [_texto(r) for r in renglones] == [
        "COD-1 Real de Minas Cerrado $8,000.00 $0.00 $8,000.00",
        "COD-2 Real de Minas Emitido $19,911.04 $9,955.24 $9,955.80",
        "COD-3 Real de Minas Emitido $10,500.00 $0.00 $10,500.00",
    ]
    assert f"pedido={rebasa.pk}&amp;" in elemento(renglones[0], "[data-a-ligar]")
    assert f'href="{reverse(URL)}?' in elemento(renglones[0], "[data-a-ligar]")
    assert _texto(elemento(detalle, "[data-otros-pedidos]")) == (
        "Hay 1 pedido más de este proveedor en obras que no ves."
    )
    assert len(elementos(detalle, "[data-a-ligar]")) == 3

    # El administrador abre la bandeja, pero no liga en ninguna obra: ve cuántos hay, no cuáles.
    client.force_login(admin)
    detalle = elemento(_bandeja(client, demo), "[data-detalle]")
    assert _texto(elemento(detalle, "[data-otros-pedidos]")) == (
        "Hay 4 pedidos más de este proveedor en obras que no ves."
    )
    assert not elementos(detalle, "[data-propuesto]")
    assert not elementos(detalle, "[data-a-ligar]")


@pytest.mark.parametrize(
    ("iva_de_cod3", "falta_en_cod3"),
    [("1448.28", "$0.00"), ("1448.29", "\N{MINUS SIGN}$0.01")],  # 10,500.00 y 10,500.01
)
def test_falta_facturar_negativo_lleva_el_signo_antes_del_peso(
    iva_de_cod3, falta_en_cod3, client, admin, obra, compras, demo, rosales, archivos_en_memoria
):
    (a1532,) = _subir(admin, xml("ingreso"))
    cod1 = _pedido(admin, obra, rosales, demo, 1, "6896.55")  # 8,000.00
    _pedido(admin, obra, rosales, demo, 2, "8582.59")  # 9,955.80, sin facturas: el control
    cod3 = _pedido(admin, obra, rosales, demo, 3, "9051.72")  # 10,500.00
    a10, a11 = _subir(
        admin, factura_por(10, "8582.59", "1373.21"), factura_por(11, "9051.72", iva_de_cod3)
    )
    facturas.ligar(compras, a10, cod1)  # 9,955.80 facturados a un pedido de 8,000.00
    facturas.ligar(compras, a11, cod3)
    client.force_login(compras)

    html = _bandeja(client, demo, factura=a1532.pk)

    falta = {
        _texto(r).split()[0]: _texto(elemento(r, "[data-falta-facturar]"))
        for r in elementos(elemento(html, "[data-detalle]"), "[data-propuesto]")
    }
    assert falta == {
        "COD-1": "\N{MINUS SIGN}$1,955.80",
        "COD-2": "$9,955.80",
        "COD-3": falta_en_cod3,
    }
    assert "$-" not in html


def test_la_ligada_dice_su_pedido_quien_y_cuando(
    client, admin, obra, compras, demo, rosales, archivos_en_memoria
):
    (a1600,) = _subir(admin, xml("ingreso", uuid=SEGUNDA, cambios={'Folio="1532"': 'Folio="1600"'}))
    pedido = _pedido(admin, obra, rosales, demo, 7, "17164.69")
    facturas.ligar(compras, a1600, pedido)
    client.force_login(compras)

    # En «ligadas», con su pedido, quién y cuándo (ya de noche: en UTC es el día siguiente).
    Comprobante.objects.filter(pk=a1600.pk).update(
        decidida_en=datetime.datetime(2026, 11, 8, 5, 30, tzinfo=datetime.UTC)
    )
    detalle = elemento(
        _bandeja(client, demo, pestana="ligadas", factura=a1600.pk), "[data-detalle]"
    )
    assert _texto(elemento(detalle, "[data-ligada]")) == (
        "Ligada al pedido COD-7 · Real de Minas · compras · 7 Nov 2026, 23:30"
    )


# La sustituida por ligar (#481): como la cancelada, sigue en la lista, marcada, pero no cuenta ni
# se liga.


def _sustituida_por_ligar(admin, obra, rosales, demo):
    """El pedido COD-7 por 2,900.00 (2,500.00 + 400.00); A1 por 2,900.00 (20 oct) y A2 por
    2,320.00 (25 oct), que sustituye a A1: las dos por ligar."""
    pedido = _pedido(admin, obra, rosales, demo, 7, "2500.00")
    a1, a2 = _subir(
        admin,
        factura_por(1, "2500.00", "400.00", fecha="2026-10-20T10:00:00"),
        factura_por(
            2,
            "2000.00",
            "320.00",
            fecha="2026-10-25T10:00:00",
            relaciona=(("04", uuid_de_la_factura(1)),),
        ),
    )
    return pedido, a1, a2


SUSTITUIDA = "La factura A1 está sustituida por A2: ya no se liga. Liga A2 en su lugar."


def test_la_sustituida_por_ligar_sigue_en_la_lista_marcada_sin_contar_ni_proponerle_pedidos(
    client, admin, obra, compras, demo, rosales, archivos_en_memoria
):
    _, a1, a2 = _sustituida_por_ligar(admin, obra, rosales, demo)
    client.force_login(compras)

    html = _bandeja(client, demo, factura=a1.pk)

    assert _liga_del_menu(html, reverse(URL)) == "Facturas 1"
    assert _texto(elemento(html, "[data-empresa=COD]")) == "Constructora Obra Demo 1"
    de_a1, de_a2 = elementos(elemento(html, "[data-lista]"), "[data-factura]")
    assert _texto(elemento(de_a1, "[data-sustituida]")) == "Sustituida por A2"
    assert not elementos(de_a2, "[data-sustituida]")  # control
    detalle = elemento(html, "[data-detalle]")
    assert _texto(elemento(detalle, "#factura-elegida")) == "A1 · María Rosales Gómez"
    assert _texto(elemento(detalle, "[data-sustituida]")) == (
        "Sustituida por A2: ya no se liga a un pedido. Liga A2 en su lugar."
    )
    assert not elementos(detalle, "[data-propuesto]")
    assert not elementos(detalle, "[data-a-ligar]")

    # Control: a la que la sustituye se le propone el pedido.
    detalle = elemento(_bandeja(client, demo, factura=a2.pk), "[data-detalle]")
    assert [_texto(r) for r in elementos(detalle, "[data-propuesto]")] == [
        "COD-7 Real de Minas Emitido $2,900.00 $0.00 $2,900.00"
    ]
    assert not elementos(detalle, "[data-sustituida]")


def test_ligar_la_sustituida_se_rechaza_y_nombra_a_la_que_la_sustituye(
    client, admin, obra, compras, demo, rosales, archivos_en_memoria
):
    pedido, a1, a2 = _sustituida_por_ligar(admin, obra, rosales, demo)

    with pytest.raises(facturas.FacturaRechazada) as rechazo:
        facturas.ligar(compras, a1, pedido)

    assert str(rechazo.value) == SUSTITUIDA
    assert _sin_ligar(a1)
    client.force_login(compras)

    # Control: la que la sustituye sí se liga, y es la que cuenta.
    facturas.ligar(compras, a2, pedido)
    cuadre_del_pedido = elemento(
        client.get(reverse("compras:pedido", args=[pedido.pk])).text, "[data-cuadre]"
    )
    assert _texto(elemento(cuadre_del_pedido, "[data-cifra=facturado]")) == "$2,320.00"


def test_si_dos_la_sustituyen_la_marca_y_el_rechazo_nombran_a_la_mas_reciente(
    client, admin, obra, compras, demo, rosales, archivos_en_memoria
):
    """A3 (27 oct) se sube antes que A2 (25 oct): la más reciente es la de emisión posterior, no
    la última que llegó."""
    pedido = _pedido(admin, obra, rosales, demo, 7, "2500.00")
    a1, _, _ = _subir(
        admin,
        factura_por(1, "2500.00", "400.00", fecha="2026-10-20T10:00:00"),
        factura_por(
            3,
            "2100.00",
            "336.00",
            fecha="2026-10-27T10:00:00",
            relaciona=(("04", uuid_de_la_factura(1)),),
        ),
        factura_por(
            2,
            "2000.00",
            "320.00",
            fecha="2026-10-25T10:00:00",
            relaciona=(("04", uuid_de_la_factura(1)),),
        ),
    )

    with pytest.raises(facturas.FacturaRechazada) as rechazo:
        facturas.ligar(compras, a1, pedido)

    assert str(rechazo.value) == (
        "La factura A1 está sustituida por A3: ya no se liga. Liga A3 en su lugar."
    )
    client.force_login(compras)
    lista = elemento(_bandeja(client, demo, factura=a1.pk), "[data-lista]")
    (marca,) = elementos(lista, "[data-sustituida]")
    assert _texto(marca) == "Sustituida por A3"


def test_si_el_sat_cancela_la_que_la_sustituye_la_sustituida_vuelve_a_contar_y_se_liga(
    client, admin, obra, compras, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido, a1, a2 = _sustituida_por_ligar(admin, obra, rosales, demo)
    facturas.ligar(compras, a2, pedido)
    client.force_login(compras)
    # Ya no espera ninguna: A2 está ligada y A1, sustituida. Sin cuenta, el menú no la escribe.
    assert _liga_del_menu(_bandeja(client, demo), reverse(URL)) == "Facturas"

    sat_en_memoria.responder(a2.uuid, CANCELADO)
    facturas.revisar_estatus([a2])

    html = _bandeja(client, demo, factura=a1.pk)
    assert _liga_del_menu(html, reverse(URL)) == "Facturas 1"
    assert _texto(elemento(html, "[data-empresa=COD]")) == "Constructora Obra Demo 1"
    assert not elementos(elemento(html, "[data-lista]"), "[data-sustituida]")
    detalle = elemento(html, "[data-detalle]")
    assert [_texto(r).split()[0] for r in elementos(detalle, "[data-propuesto]")] == ["COD-7"]
    facturas.ligar(compras, a1, pedido)
    a1.refresh_from_db()
    assert (a1.situacion, a1.pedido) == (SituacionDeLaFactura.LIGADA, pedido)

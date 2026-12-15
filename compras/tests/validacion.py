"""El escenario de la validación de los proveedores (ADR 0033, spec #110): el administrador,
compras, un residente y dirección; dos obras, dos empresas y tres proveedores. Lo usan las pruebas
de la ficha del proveedor y de «Proveedores por validar» al pie de la bandeja de facturas.

    escenario() -> SimpleNamespace
    pedido(g, proveedor, empresa, estado, *, emitido) -> Pedido
    validado(proveedor, quien, cuando) -> Proveedor
    factura(folio, emisor, receptor), egreso(…), pago(…) -> bytes  # sus XML
    subir(g, *contenidos) -> list[Comprobante]                   # todos nuevos
    con_comprobantes(g) -> SimpleNamespace                       # los de quitar la validación
"""

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from django.utils import timezone

from compras import empresas, facturas, proveedores
from compras.models import Comprobante, EstadoDePedido, Pedido, Proveedor
from compras.tests.cfdis import EMISOR, RECEPTOR, egreso_por, factura_por, uuid_de_la_factura, xml
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario, nombrar

CENTRO = ZoneInfo("America/Mexico_City")

# El mediodía del 15 de diciembre de 2026, en la hora de la app.
EL_15 = datetime(2026, 12, 15, 12, 0, tzinfo=CENTRO)

CEMENTOS = "CDV190315AB1"
ACEROS = "ANO200610CD2"
MADERAS = "MRO160404LM6"
ALFA, BETA = "CAL150311QX2", "IBE160412AB3"


def escenario() -> SimpleNamespace:
    """Ana Ruiz, la administradora; Luis Mora, de compras en «Torre Norte» (edita pedidos, no es
    administrador); Marta Gil, residente en «Torre Norte» (ve pedidos, no los edita); Elena Vega,
    de dirección en «Torre Norte» y «Casa Pino» (ve y autoriza pedidos, no los edita). Las
    empresas «Constructora Alfa» e «Inmobiliaria Beta». Los proveedores «Cementos del Valle» y
    «Aceros del Norte», con RFC, y «Papelería Centro», sin RFC; los tres sin validar ni pedidos."""
    g = SimpleNamespace()
    g.ana = nombrar(crear_administrador("ana"), "Ana", "Ruiz")
    g.torre = crear_obra("Torre Norte")
    g.casa = crear_obra("Casa Pino")
    g.luis = nombrar(crear_usuario("luis"), "Luis", "Mora")
    asignar(g.luis, "compras", g.torre)
    g.marta = nombrar(crear_usuario("marta"), "Marta", "Gil")
    asignar(g.marta, "residente", g.torre)
    g.elena = nombrar(crear_usuario("elena"), "Elena", "Vega")
    asignar(g.elena, "direccion", g.torre)
    asignar(g.elena, "direccion", g.casa)
    g.alfa = empresas.dar_de_alta(g.ana, "Constructora Alfa", clave="CA", rfc=ALFA)
    g.beta = empresas.dar_de_alta(g.ana, "Inmobiliaria Beta", clave="IB", rfc=BETA)
    g.cementos = proveedores.dar_de_alta(g.luis, "Cementos del Valle", rfc=CEMENTOS)
    g.aceros = proveedores.dar_de_alta(g.luis, "Aceros del Norte", rfc=ACEROS)
    g.papeleria = proveedores.dar_de_alta(g.luis, "Papelería Centro")
    return g


def pedido(g, proveedor, empresa, estado: EstadoDePedido, *, emitido: bool) -> Pedido:
    """Un pedido de `empresa` a `proveedor` en «Torre Norte», en `estado`; con fecha de emisión
    si `emitido` (el emitido, el cerrado y el cancelado después de emitirse), sin ella si no (el
    por autorizar, el rechazado y el cancelado estando por autorizar)."""
    return Pedido.objects.create(
        obra=g.torre,
        proveedor=proveedor,
        empresa=empresa,
        estado=estado,
        emitido_en=timezone.now() if emitido else None,
        creado_por=g.ana,
    )


def validado(proveedor: Proveedor, quien, cuando: datetime) -> Proveedor:
    """`proveedor`, validado en la base por `quien` (None: la migración del despliegue) en
    `cuando`, sin renglón en el historial."""
    Proveedor.objects.filter(pk=proveedor.pk).update(validado_en=cuando, validado_por=quien)
    proveedor.refresh_from_db()
    return proveedor


def _de(contenido: bytes, emisor: str, receptor: str) -> bytes:
    """`contenido` (de `compras.tests.cfdis`, de EMISOR a RECEPTOR), de `emisor` a `receptor`."""
    for antes, despues in ((EMISOR, emisor), (RECEPTOR, receptor)):
        assert f'Rfc="{antes}"'.encode() in contenido
        contenido = contenido.replace(f'Rfc="{antes}"'.encode(), f'Rfc="{despues}"'.encode())
    return contenido


def factura(folio: int, emisor: str, receptor: str) -> bytes:
    """La factura A`folio` de `emisor` a `receptor`, con su UUID (`uuid_de_la_factura`)."""
    return _de(factura_por(folio, "1000.00", "160.00"), emisor, receptor)


def egreso(folio: int, emisor: str, receptor: str, *de_las_facturas: int) -> bytes:
    """El egreso `folio` de `emisor` a `receptor`, que relaciona (como nota de crédito) las
    facturas de esos folios, por su UUID."""
    relaciona = tuple(("01", uuid_de_la_factura(f)) for f in de_las_facturas)
    return _de(egreso_por(folio, "100.00", "16.00", relaciona), emisor, receptor)


def pago(folio: int, emisor: str, receptor: str) -> bytes:
    """El complemento de pago P`folio` de `emisor` a `receptor`, con un UUID propio."""
    return xml(
        "pago",
        uuid=f"f6c1a8e3-5d2b-4c9f-b7e0-{folio:012d}",
        emisor=emisor,
        receptor=receptor,
        cambios={'Folio="41"': f'Folio="{folio}"'},
    )


def subir(g, *contenidos: bytes) -> list[Comprobante]:
    """Los sube Ana Ruiz a mano y los devuelve, en su orden: todos nuevos."""
    resultados = facturas.subir(g.ana, [(f"{i}.xml", c) for i, c in enumerate(contenidos)])
    assert {r.que_paso for r in resultados} == {facturas.QuePaso.NUEVA}, resultados
    return [r.comprobante for r in resultados]


def con_comprobantes(g) -> SimpleNamespace:
    """Los comprobantes de quitar la validación (ticket #121), sobre `escenario()`, con el bucket
    en memoria. «Cementos del Valle», validado por Ana Ruiz, con pedidos emitidos de las dos
    empresas en «Torre Norte» y 4 comprobantes: a Constructora Alfa, la factura A1 por ligar, la
    A2 marcada «no es de pedido» y el egreso 10 (de la A1); a Inmobiliaria Beta, el complemento de
    pago P11. «Aceros del Norte», validado, con un pedido emitido de Alfa y sus facturas A21 y A22.
    «Maderas Roble», validado, sin ningún pedido emitido ni comprobantes."""
    validado(g.cementos, g.ana, EL_15)
    validado(g.aceros, g.ana, EL_15)
    g.maderas = validado(
        proveedores.dar_de_alta(g.luis, "Maderas Roble", rfc=MADERAS), g.ana, EL_15
    )
    c = SimpleNamespace()
    c.pedido_de_alfa = pedido(g, g.cementos, g.alfa, EstadoDePedido.EMITIDO, emitido=True)
    c.pedido_de_beta = pedido(g, g.cementos, g.beta, EstadoDePedido.EMITIDO, emitido=True)
    c.pedido_de_aceros = pedido(g, g.aceros, g.alfa, EstadoDePedido.EMITIDO, emitido=True)
    c.a1, c.a2, c.e10, c.p11, c.a21, c.a22 = subir(
        g,
        factura(1, CEMENTOS, ALFA),
        factura(2, CEMENTOS, ALFA),
        egreso(10, CEMENTOS, ALFA, 1),
        pago(11, CEMENTOS, BETA),
        factura(21, ACEROS, ALFA),
        factura(22, ACEROS, ALFA),
    )
    facturas.marcar(g.luis, c.a2)
    c.de_cementos = [c.a1, c.a2, c.e10, c.p11]
    c.de_aceros = [c.a21, c.a22]
    return c

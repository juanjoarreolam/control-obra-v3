"""El escenario de la validación de los proveedores (ADR 0033, spec #110): el administrador,
compras, un residente y dirección; dos obras, dos empresas y tres proveedores. Lo usan las pruebas
de la ficha del proveedor y de «Proveedores por validar» al pie de la bandeja de facturas.

    escenario() -> SimpleNamespace
    pedido(g, proveedor, empresa, estado, *, emitido) -> Pedido
    validado(proveedor, quien, cuando) -> Proveedor
"""

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from django.utils import timezone

from compras import empresas, proveedores
from compras.models import EstadoDePedido, Pedido, Proveedor
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario, nombrar

CENTRO = ZoneInfo("America/Mexico_City")

# El mediodía del 15 de diciembre de 2026, en la hora de la app.
EL_15 = datetime(2026, 12, 15, 12, 0, tzinfo=CENTRO)

CEMENTOS = "CDV190315AB1"
ACEROS = "ANO200610CD2"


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
    g.alfa = empresas.dar_de_alta(g.ana, "Constructora Alfa", clave="CA", rfc="CAL150311QX2")
    g.beta = empresas.dar_de_alta(g.ana, "Inmobiliaria Beta", clave="IB", rfc="IBE160412AB3")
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

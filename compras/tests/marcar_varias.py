"""Los datos del ticket #136 (marcar varias facturas; desde el ticket #161 de la spec #150, en el
pedido elegido de «Pedidos por facturar»), para las pruebas de la suma de lo marcado y del texto del
botón.

    encinal() -> Encinal     # la empresa, la obra, el proveedor, los tres pedidos y sus candidatas

Constructora Encinal (PE) le pidió a Materiales del Bajío, en Torre Arce:

- PE-412, total con IVA $20,000.00, sin ligadas. Se recibieron $16,240.00 y se devolvieron
  $1,160.00: recibido neto $15,080.00. Lo devuelto deja de contar en el pedido, así que se emitió de
  más lo que se devolvió: 15 tubos a $1,000.00 (se recibieron 14 y se devolvió 1) y un codo de
  $3,241.38 sin recibir.
- PE-413, total con IVA $10,000.00, sin ninguna recepción.
- PE-414, total con IVA $5,800.00: se recibieron 10 de 20 codos ($5,800.00) y se devolvieron los 10,
  así que su recibido neto es $0.00.

Todas las facturas por ligar de Materiales del Bajío a Encinal son candidatas de los tres pedidos;
cada caso marca las suyas. El egreso NC-9 (de $1,160.00) acredita a BV-1310 y a BV-1311; NC-14
(de $232.00), solo a BV-1330. El UUID de cada comprobante termina en los cuatro dígitos de su folio.

Tomás liga en Torre Arce (edita pedidos y ve costos); Inés es administradora, sin rol en ninguna
obra.
"""

from dataclasses import dataclass
from decimal import Decimal as D

from compras import devoluciones, empresas
from compras.models import (
    Comprobante,
    Pedido,
    Recepcion,
    RenglonDeRecepcion,
    TipoDeComprobante,
)
from compras.tests.ligar_al_pedido import Escenario, _validado, dia
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario

ENCINAL = "CEN100101AA1"
BAJIO = "MBA120303AB1"

# Las candidatas de cada pedido, con su importe con IVA y el día de diciembre en que se emitieron.
DEL_412 = (
    ("BV-1310", "11600.00", 2),
    ("BV-1311", "8400.00", 3),
    ("BV-1315", "3481.00", 5),
    ("BV-1316", "3481.01", 6),
    ("BV-1317", "3479.00", 7),
    ("BV-1318", "3478.99", 8),
    ("BV-1319", "3479.50", 9),
    ("BV-1325", "3480.50", 10),
)
DEL_413 = (
    ("BV-1320", "7000.00", 11),
    ("BV-1321", "5320.00", 12),
    ("BV-1322", "3001.00", 13),
    ("BV-1323", "3001.01", 14),
    ("BV-1326", "3000.50", 15),
    ("BV-1327", "2999.50", 16),
    ("BV-1328", "2999.00", 17),
    ("BV-1329", "2998.99", 18),
    ("BV-1331", "9999.50", 19),
)


@dataclass
class Encinal:
    e: Escenario
    tomas: object  # liga en Torre Arce
    ines: object  # administradora, sin rol en ninguna obra

    @property
    def pe412(self) -> Pedido:
        return self.e.pedidos["PE-412"]

    @property
    def pe413(self) -> Pedido:
        return self.e.pedidos["PE-413"]

    @property
    def pe414(self) -> Pedido:
        return self.e.pedidos["PE-414"]

    def f(self, *folios: str) -> list[Comprobante]:
        """Las facturas (o egresos) de estos folios, en ese orden."""
        return [self.e.facturas[folio] for folio in folios]

    def factura(self, folio: str, importe_con_iva: str, del_mes: int, **datos) -> Comprobante:
        """Una factura por ligar de Materiales del Bajío a Encinal, emitida ese día de diciembre,
        con el UUID que termina en los cuatro dígitos de su folio."""
        factura = self.e.factura(folio, importe_con_iva, dia(12, del_mes), emisor=BAJIO, **datos)
        uuid = f"00000000-0000-4000-8000-{folio.rpartition('-')[2].zfill(12)}"
        Comprobante.objects.filter(pk=factura.pk).update(uuid=uuid)
        factura.uuid = uuid
        return factura

    def egreso(self, folio: str, importe_con_iva: str, del_mes: int, acredita) -> Comprobante:
        return self.factura(
            folio, importe_con_iva, del_mes, tipo=TipoDeComprobante.EGRESO, acredita=acredita
        )


def _recibir(e: Escenario, pedido: Pedido, cantidad: str) -> RenglonDeRecepcion:
    """Una recepción de `cantidad` del primer renglón del pedido."""
    recepcion = Recepcion.objects.create(
        pedido=pedido, foto="remisiones/prueba.jpg", recibida_por=e.admin
    )
    return RenglonDeRecepcion.objects.create(
        recepcion=recepcion, renglon=pedido.renglones.order_by("pk").first(), cantidad=D(cantidad)
    )


def _devolver(e: Escenario, recibido: RenglonDeRecepcion, cantidad: str) -> None:
    devoluciones.devolver(
        e.admin, recibido.recepcion, {recibido: D(cantidad)}, motivo="Llegó dañado."
    )


def encinal() -> Encinal:
    admin = crear_administrador("admin-de-encinal")
    constructora = empresas.dar_de_alta(admin, "Constructora Encinal", clave="PE", rfc=ENCINAL)
    torre = crear_obra("Torre Arce")
    bajio = _validado(admin, "Materiales del Bajío", BAJIO)
    e = Escenario(admin, constructora, None, torre, None, None, bajio, None)
    c = Encinal(e, tomas=None, ines=None)

    pe412 = e.pedido(
        "PE-412",
        torre,
        (("Tubo PVC sanitario 4 pulg", "15", "1000.00"), ("Codo PVC 4 pulg x 90°", "1", "3241.38")),
    )
    _devolver(e, _recibir(e, pe412, "14"), "1")
    e.pedido("PE-413", torre, (("Tubo PVC 2 pulg", "1", "8620.69"),))
    pe414 = e.pedido("PE-414", torre, (("Codo PVC 2 pulg", "20", "500.00"),))
    _devolver(e, _recibir(e, pe414, "10"), "10")

    c.factura("BV-1310", "11600.00", 2, retenido="125.00")
    for folio, importe, del_mes in DEL_412[1:]:
        c.factura(folio, importe, del_mes)
    c.factura("BV-1314", "500.00", 4, moneda="USD")
    c.egreso("NC-9", "1160.00", 11, acredita=("BV-1310", "BV-1311"))
    for folio, importe, del_mes in DEL_413:
        c.factura(folio, importe, del_mes)
    c.factura("BV-1324", "250.00", 20, moneda="USD")
    c.factura("BV-1330", "2320.00", 21)
    c.egreso("NC-14", "232.00", 22, acredita=("BV-1330",))

    c.tomas = con_rol(
        admin, crear_usuario("tomas"), torre, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS
    )
    c.ines = crear_administrador("ines")
    return c

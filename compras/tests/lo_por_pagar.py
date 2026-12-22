"""Los datos de los casos de lo por pagar de un pedido (#40): todo es de la obra Arboleda.

| Pedido CA-1 | emitido: 50 bultos de cemento a $200.00, $10,000.00 más IVA de 16 % → $11,600.00 |
| Factura F1  | 5 oct 2026: $4,000.00 + IVA $640.00 = $4,640.00; retiene ISR $50.00 → $4,590.00 |
| Factura F2  | 20 oct 2026: $3,000.00 + IVA $480.00 = $3,480.00; retiene ISR $37.50 → $3,442.50 |
| Pago        | $6,000.00 |

Con estos datos, F1 queda en $0.00, F2 en $2,032.50 y lo por facturar en $3,480.00: el por pagar
del pedido es $5,512.50 (con la fórmula de antes, lo pedido con IVA menos lo pagado, $5,600.00).

Los pedidos son de la Constructora Robledo (clave CA, con el RFC receptor de los XML de
`compras.tests.cfdis`) a Materiales CIMA (con su RFC emisor), en bultos de cemento a $200.00 más
IVA de 16 %, y se emiten al crearse (bajo el umbral de la obra). Cada uno lleva el folio que se le
pide: los de en medio se crean y se cancelan, así que no deben nada.
"""

import datetime
from decimal import Decimal as D

from django.db.models import Max
from django.utils import timezone

import archivos
from cfdi.estatus import CANCELADO
from compras import empresas, facturas, pagos, pedidos, proveedores, recepciones, requisiciones
from compras.models import Comprobante, EstadoDePedido, Pedido, SituacionDeLaFactura
from compras.tests.cfdis import EMISOR, RECEPTOR, egreso_por, factura_por
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.proveedores_validados import proveedor_validado

# El día de los pagos: ya pasó, y es después de las facturas.
DIA_DE_PAGO = datetime.date(2026, 10, 30)
# Las fechas de F1 y F2.
DE_F1 = "2026-10-05T12:00:00"
DE_F2 = "2026-10-20T12:00:00"
_PRECIO = D("200")
_CON_IVA = D("1.16")
_FOTO = b"\xff\xd8\xff remision"


def _bultos(con_iva: str) -> D:
    """Cuántos bultos a $200.00 más IVA de 16 % son `con_iva`."""
    return D(int(D(con_iva) / _CON_IVA / _PRECIO))


class Arboleda:
    """La obra, con su contabilidad (ve costos y registra pagos) y su almacenista, y la
    Constructora Robledo y Materiales CIMA. `otra` arma otra obra con la misma empresa, el mismo
    proveedor y la misma contabilidad. Los XML y las fotos van al bucket en memoria
    (`archivos_en_memoria`)."""

    def __init__(self, archivos_en_memoria, nombre: str = "Arboleda", sufijo: str = "", *, de=None):
        self.archivos = archivos_en_memoria
        self.g = arboleda(obra=nombre, sufijo=sufijo)
        self.obra = self.g.obra
        if de is None:
            self.admin = crear_administrador()
            self.robledo = empresas.dar_de_alta(
                self.admin, "Constructora Robledo", clave="CA", rfc=RECEPTOR
            )
            self.cima = proveedores.dar_de_alta(self.admin, "Materiales CIMA", rfc=EMISOR)
            self.contabilidad = crear_usuario("contabilidad")
        else:
            self.admin, self.robledo, self.cima = de.admin, de.robledo, de.cima
            self.contabilidad = de.contabilidad
        asignar(self.contabilidad, "contabilidad", self.obra)
        self.almacenista = crear_usuario(f"almacenista{sufijo}")
        asignar(self.almacenista, "almacenista", self.obra)

    def otra(self, nombre: str, sufijo: str) -> "Arboleda":
        return Arboleda(self.archivos, nombre, sufijo, de=self)

    def pedido(self, folio: int, con_iva: str) -> Pedido:
        """El pedido CA-`folio` de `con_iva` (lo pedido con IVA), emitido."""
        while (ultimo := self._ultimo_folio()) < folio - 1:
            de_en_medio = self._emitido(ultimo + 1, D("1"))
            pedidos.cancelar(self.g.compras, de_en_medio, "Folio de en medio")
        return self._emitido(folio, _bultos(con_iva))

    def factura(
        self,
        pedido: Pedido | None,
        folio: int,
        con_iva: str,
        *,
        retenido: str = "0.00",
        fecha: str = DE_F1,
        moneda: str = "MXN",
        relaciona: tuple[tuple[str, str], ...] = (),
        locales: tuple[str, str] | None = None,
    ) -> Comprobante:
        """Sube la factura A`folio` de `con_iva` (su importe con IVA de 16 %), con lo retenido,
        y la liga a `pedido` (si no se ligó sola: la que sustituye a una ligada). Con `locales`,
        con ese total de traslados y ese de retenciones de impuestos locales."""
        subtotal = D(con_iva) / _CON_IVA
        xml = factura_por(
            folio,
            f"{subtotal:.2f}",
            f"{D(con_iva) - subtotal:.2f}",
            retenido=retenido,
            fecha=fecha,
            moneda=moneda,
            relaciona=relaciona,
            locales=locales,
        )
        factura = self._subir(f"F{folio}.xml", xml)
        factura.refresh_from_db()
        if pedido is not None and factura.situacion != SituacionDeLaFactura.LIGADA:
            facturas.ligar(self.g.compras, factura, pedido)
            factura.refresh_from_db()
        return factura

    def egreso(
        self,
        folio: int,
        subtotal: str,
        *acredita: Comprobante,
        iva: str = "0.00",
        retenido: str = "0.00",
    ) -> Comprobante:
        """Sube el egreso que acredita esas facturas: sin `iva` ni `retenido`, su `subtotal` es su
        total."""
        relaciona = tuple(("01", f.uuid) for f in acredita)
        xml = egreso_por(folio, subtotal, iva, relaciona, retenido=retenido)
        return self._subir(f"E{folio}.xml", xml)

    def pagar(self, pedido: Pedido, monto: str, *, quien=None):
        return pagos.registrar(
            quien or self.contabilidad,
            pedido,
            fecha=DIA_DE_PAGO,
            monto=D(monto),
            referencia="SPEI",
        )

    def ficha_de_la_foto(self, pedido: Pedido) -> str:
        """Sube al bucket la foto de la remisión de una recepción de `pedido` y da su ficha, la
        que pide `recepciones.recibir`."""
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(_FOTO))
        self.archivos.subir(subida.url, _FOTO, subida.cabeceras)
        return subida.ficha

    def cerrar_con_faltante(self, pedido: Pedido, faltante: str) -> None:
        """Recibe todo menos `faltante` (con IVA) y cierra el pedido con ese faltante."""
        (renglon,) = pedido.renglones.all()
        recepciones.recibir(
            self.almacenista,
            pedido,
            {renglon: renglon.cantidad - _bultos(faltante)},
            ficha_de_la_foto=self.ficha_de_la_foto(pedido),
        )
        recepciones.cerrar_con_faltante(self.g.compras, pedido, "El proveedor ya no tiene")
        pedido.refresh_from_db()

    def _subir(self, nombre: str, xml: bytes) -> Comprobante:
        # Materiales CIMA, validado y con un pedido emitido de Robledo: su XML llega a la app.
        proveedor_validado(self.robledo, EMISOR, quien=self.admin, obra=self.obra)
        (subida,) = facturas.subir(self.admin, [(nombre, xml)])
        assert subida.que_paso == facturas.QuePaso.NUEVA, subida
        return subida.comprobante

    def _ultimo_folio(self) -> int:
        return Pedido.objects.filter(empresa=self.robledo).aggregate(m=Max("numero"))["m"] or 0

    def _emitido(self, folio: int, bultos: D) -> Pedido:
        requisicion = requisiciones.crear(self.g.residente, self.obra)
        cemento = self.g.insumo("MAT-CEM")
        requisiciones.agregar(requisicion, [self.g.muros(1)], cemento, bultos, motivo="Prueba")
        requisiciones.enviar(self.g.residente, requisicion)
        pedido = pedidos.crear(
            self.g.compras,
            self.obra,
            self.cima,
            self.robledo,
            [pedidos.Renglon(requisicion.renglones.get(), bultos, _PRECIO)],
        )
        assert (pedido.estado, pedido.folio) == (EstadoDePedido.EMITIDO, f"CA-{folio}")
        return pedido


def en_el_sat(comprobante: Comprobante, estado: str = CANCELADO) -> None:
    """El SAT reporta así al comprobante, ya consultado."""
    Comprobante.objects.filter(pk=comprobante.pk).update(
        estado=estado, consultado_en=timezone.now()
    )

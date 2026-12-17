"""Pedidos con las líneas que se quieran y facturas con sus propios conceptos, para las pruebas
de la comparación por línea (spec #129) y de las pantallas que la pintan.

- `Escenario`: la obra «Los Olmos», la empresa «Edificadora Cumbre» (clave PE) y el proveedor
  «Tubos y Conexiones Vértice», con quien compra, el residente y el almacenista.
- `Escenario.pedido(*lineas)`: un pedido emitido con una `Linea` por artículo de la bolsa de la
  obra, en ese orden: cada artículo de la bolsa es su propia línea del pedido, y las líneas van por
  su folio (`compras.insumo_del_pedido`). Así cada línea lleva su descripción, su unidad (texto
  libre), su precio, su SKU y su tasa de IVA, sin presupuesto.
- `Escenario.factura(folio, *conceptos)`: una factura por ligar de ese proveedor a esa empresa,
  directo en la base, con un `Concepto` por concepto, cada uno con su traslado de IVA. Su
  subtotal, descuento, IVA y total son la suma de sus conceptos. No hay XML: no se sube.
- `Escenario.ligar(factura, pedido, el=...)`: la deja ligada con esa hora de ligar, directo en la
  base (la hora la fija la prueba). `cancelar_en_el_sat`, `sustituir` y `egreso` para lo demás.

Cada concepto trae un número de identificación propio («<folio>-<n>»), que no es el SKU de nadie,
salvo que se le dé otro (o "" para que no traiga).
"""

import datetime
import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone

import archivos
from cfdi.estatus import CANCELADO
from compras import bolsa, devoluciones, empresas, pedidos, proveedores, recepciones
from compras.models import (
    CfdiRelacionado,
    Comprobante,
    ConceptoDelComprobante,
    ImpuestoDelConcepto,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario

RFC_DEL_PROVEEDOR = "TCV120303BB2"
PROVEEDOR = "Tubos y Conexiones Vértice"
EXENTO = "exento"
SUSTITUCION = "04"

_CENTAVO = Decimal("0.01")
_SEIS = Decimal("0.000001")
_FOTO = b"\xff\xd8\xff remision de los olmos"


def en_la_app(dia: int, hora: int = 10, minuto: int = 0) -> datetime.datetime:
    """El `dia` de diciembre de 2026 a esa hora, en la zona de la app."""
    return timezone.make_aware(datetime.datetime(2026, 12, dia, hora, minuto))


@dataclass(frozen=True)
class Linea:
    """Una línea del pedido: un artículo de la bolsa, pedido completo."""

    descripcion: str
    cantidad: str
    unidad: str
    precio: str
    sku: str = ""
    iva: int = 16


@dataclass(frozen=True)
class Concepto:
    """Un concepto de la factura: `cantidad` de `unidad` (el texto del emisor; vacío si no trae)
    con su `clave_unidad` del SAT, a `precio` (el valor unitario, sin IVA), menos `descuento`.
    `iva`: «16», «8», «0» o `EXENTO`; `iva_importe`, el que escribió el proveedor si no es el
    del centavo. `numero`: el de identificación; None, uno propio."""

    descripcion: str
    cantidad: str
    precio: str
    unidad: str = ""
    clave_unidad: str = "H87"
    numero: str | None = None
    clave: str = "40171500"
    descuento: str = "0"
    iva: str = "16"
    iva_importe: str | None = None

    @property
    def importe(self) -> Decimal:
        """Cantidad × valor unitario: sin IVA ni descuento, como en el CFDI."""
        return (Decimal(self.cantidad) * Decimal(self.precio)).quantize(_SEIS, ROUND_HALF_UP)

    @property
    def base(self) -> Decimal:
        return self.importe - Decimal(self.descuento)

    @property
    def iva_trasladado(self) -> Decimal:
        if self.iva == EXENTO:
            return Decimal(0)
        if self.iva_importe is not None:
            return Decimal(self.iva_importe)
        return (self.base * Decimal(self.iva) / 100).quantize(_CENTAVO, ROUND_HALF_UP)


class Escenario:
    def __init__(self, archivos_en_memoria=None):
        self.archivos = archivos_en_memoria
        self.admin = crear_administrador()
        self.obra = crear_obra("Los Olmos", umbral_de_autorizacion=Decimal("100000000"))
        self.compras = crear_usuario("marta")
        self.residente = crear_usuario("residente-de-los-olmos")
        self.almacenista = crear_usuario("almacenista-de-los-olmos")
        asignar(self.compras, "compras", self.obra)
        asignar(self.residente, "residente", self.obra)
        asignar(self.almacenista, "almacenista", self.obra)
        self.empresa = empresas.dar_de_alta(
            self.admin, "Edificadora Cumbre", clave="PE", rfc="ECU100101AA1"
        )
        self.proveedor = proveedores.obtener_o_dar_de_alta(self.compras, PROVEEDOR)

    def pedido(self, *lineas: Linea):
        """Emitido, con cada línea en su orden."""
        renglones = [
            pedidos.Renglon(
                bolsa.pedir(
                    self.residente,
                    self.obra,
                    linea.descripcion,
                    linea.unidad,
                    Decimal(linea.cantidad),
                ),
                Decimal(linea.cantidad),
                Decimal(linea.precio),
                tasa_de_iva=linea.iva,
                sku=linea.sku,
            )
            for linea in lineas
        ]
        return pedidos.crear(self.compras, self.obra, self.proveedor, self.empresa, renglones)

    def factura(
        self,
        folio: str,
        *conceptos: Concepto,
        emitida: datetime.datetime | None = None,
        subida: datetime.datetime | None = None,
        moneda: str = "MXN",
    ) -> Comprobante:
        """Por ligar; `emitida` el 3 de diciembre si no se dice; `subida`, la fecha de subida."""
        emitida = emitida or en_la_app(3)
        subtotal = sum((c.importe for c in conceptos), Decimal(0))
        descuento = sum((Decimal(c.descuento) for c in conceptos), Decimal(0))
        trasladados = sum((c.iva_trasladado for c in conceptos), Decimal(0))
        factura = Comprobante.objects.create(
            uuid=str(uuid.uuid4()).upper(),
            tipo=TipoDeComprobante.FACTURA,
            empresa=self.empresa,
            rfc_emisor=RFC_DEL_PROVEEDOR,
            nombre_emisor=PROVEEDOR,
            folio=folio,
            fecha_emision=emitida,
            fecha_timbrado=emitida,
            moneda=moneda,
            tipo_cambio=None if moneda == "MXN" else Decimal("17.50"),
            subtotal=subtotal,
            descuento=descuento,
            total=subtotal - descuento + trasladados,
            trasladados=trasladados,
            retenidos=Decimal(0),
            sello="ABCD1234",
            xml=f"pruebas/{folio}.xml",
            subido_por=self.compras,
            situacion=SituacionDeLaFactura.POR_LIGAR,
        )
        if subida is not None:
            Comprobante.objects.filter(pk=factura.pk).update(subido_en=subida)
        for n, concepto in enumerate(conceptos, start=1):
            self._concepto(factura, concepto, f"{folio}-{n}")
        factura.refresh_from_db()
        return factura

    def _concepto(self, factura: Comprobante, concepto: Concepto, propio: str) -> None:
        guardado = ConceptoDelComprobante.objects.create(
            comprobante=factura,
            clave_prod_serv=concepto.clave,
            no_identificacion=propio if concepto.numero is None else concepto.numero,
            cantidad=Decimal(concepto.cantidad),
            clave_unidad=concepto.clave_unidad,
            unidad=concepto.unidad,
            descripcion=concepto.descripcion,
            valor_unitario=Decimal(concepto.precio),
            importe=concepto.importe,
            descuento=Decimal(concepto.descuento),
            objeto_imp="02",
        )
        exento = concepto.iva == EXENTO
        ImpuestoDelConcepto.objects.create(
            concepto=guardado,
            es_retencion=False,
            base=concepto.base,
            impuesto="002",
            tipo_factor="Exento" if exento else "Tasa",
            tasa_o_cuota=None if exento else Decimal(concepto.iva) / 100,
            importe=None if exento else concepto.iva_trasladado,
        )

    def ligar(self, factura: Comprobante, pedido, el: datetime.datetime) -> Comprobante:
        """Ligada a `pedido` con esa hora de ligar."""
        Comprobante.objects.filter(pk=factura.pk).update(
            situacion=SituacionDeLaFactura.LIGADA,
            pedido=pedido,
            decidida_por=self.compras,
            decidida_en=el,
        )
        factura.refresh_from_db()
        return factura

    def egreso(self, folio: str, importe: str, *acredita: Comprobante) -> Comprobante:
        """Un egreso de `importe` sin IVA (más 16 %) que acredita a esas facturas (relación 01)."""
        concepto = Concepto("Descuento por pronto pago", "1", importe, "", "ACT", clave="84111506")
        egreso = self.factura(folio, concepto)
        Comprobante.objects.filter(pk=egreso.pk).update(tipo=TipoDeComprobante.EGRESO, situacion="")
        for factura in acredita:
            CfdiRelacionado.objects.create(
                comprobante=egreso, tipo_relacion="01", uuid=factura.uuid
            )
        egreso.refresh_from_db()
        return egreso

    def cancelar_en_el_sat(self, factura: Comprobante) -> None:
        Comprobante.objects.filter(pk=factura.pk).update(
            estado=CANCELADO, consultado_en=timezone.now()
        )

    def sustituir(self, factura: Comprobante) -> Comprobante:
        """Otra factura, por ligar, que la sustituye (relación 04)."""
        sustituta = self.factura(f"S-{factura.folio}", Concepto("Sustituye", "1", "1.00"))
        CfdiRelacionado.objects.create(
            comprobante=sustituta, tipo_relacion=SUSTITUCION, uuid=factura.uuid
        )
        return sustituta

    def recibir(self, pedido, cantidades: dict, *, remision: str = ""):
        """Una recepción de `cantidades` ({renglón del pedido: cantidad}), con su foto en el
        bucket en memoria (pide `archivos_en_memoria`)."""
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(_FOTO))
        self.archivos.subir(subida.url, _FOTO, subida.cabeceras)
        return recepciones.recibir(
            self.almacenista,
            pedido,
            {renglon: Decimal(cantidad) for renglon, cantidad in cantidades.items()},
            ficha_de_la_foto=subida.ficha,
            remision=remision,
        )

    def devolver(self, recepcion, cantidades: dict) -> None:
        """Devuelve al proveedor `cantidades` ({renglón del pedido: cantidad}) de `recepcion`."""
        devoluciones.devolver(
            self.almacenista,
            recepcion,
            {recepcion.renglones.get(renglon=r): Decimal(c) for r, c in cantidades.items()},
            motivo="Llegó rota",
        )

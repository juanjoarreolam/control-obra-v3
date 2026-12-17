"""Los datos comunes del ticket #134 (spec #129): las líneas del pedido en la pantalla «Ligar
facturas al pedido», con lo que sigue pedido, lo emitido, lo recibido neto y el pie, y las
facturas del proveedor ligadas a otros pedidos.

    caso() -> Caso    # empresas, obras, proveedores, pedidos, facturas y usuarios del ticket

Promotora Estrella (PE) le pidió el PE-412 a Tubos y Conexiones del Bajío en Residencial Encinos:

- L1 «Tubo PVC sanitario 4 pulg» (TUB-PVC-4), de dos renglones de dos requisiciones (10 y 6 pza) a
  $392.00; de las 16 se cancelaron 4 y se recibieron 9.
- L2 «Codo PVC 4 pulg x 90°», sin SKU, 80 pza a $54.00, recibidas las 80.
- L3 «Pegamento PVC 500 ml» (PEG-500), 10 pza a $135.00, recibidas y devueltas las 10.
- L4, el artículo de la bolsa «Cinta teflón 3/4 pulg», 20 rollo a $18.50, recibidos 5.

L2 y L3 también son artículos de la bolsa: así L1 va primero y las demás por su folio. Lo que
sigue pedido da $9,394.00 + $1,503.04 = $10,897.04; lo emitido, $14,281.92, y lo recibido,
$9,210.98. Tiene ligada BV-1301 ($5,800.00). Las facturas de Tubos ligadas a otros pedidos:
BV-1316 y BV-1319 al PE-415 (Torre Mirador), BV-1320 al PE-420 (Bodega Sur, cerrado) y BV-1330 al
DL-208 (Desarrollos Laguna). Los de Ferretera Delta (PE-425, PE-431, PE-432 y PE-433) y el PE-418
de Materiales Ríos van sin facturas: cada prueba liga las suyas.

Residencial Encinos es la obra sintética (`arboleda`): L1 sale de dos requisiciones de su arena,
con la descripción, la unidad y el precio del tubo. Lo recibido, lo devuelto y lo cancelado se
guardan directo en la base, como los guardan recibir, devolver y cancelar.
"""

from dataclasses import dataclass, field
from decimal import Decimal as D

from django.utils import timezone

from compras import empresas, proveedores
from compras.models import (
    ArticuloDeLaBolsa,
    DevolucionAProveedor,
    EstadoDePedido,
    Pedido,
    Proveedor,
    Recepcion,
    RenglonDeDevolucion,
    RenglonDePedido,
    RenglonDeRecepcion,
)
from compras.tests.ligar_al_pedido import LAGUNA, LIGADA, PROMOTORA, RIOS, TUBOS, Concepto, dia
from compras.tests.ligar_al_pedido import Escenario as Facturas
from compras.tests.utiles import arboleda, requisitar
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario

DELTA = "FDE190505IJ5"

TUBO = "Tubo PVC sanitario 4 pulg"
CODO = "Codo PVC 4 pulg x 90°"
PEGAMENTO = "Pegamento PVC 500 ml"
CINTA = "Cinta teflón 3/4 pulg"


@dataclass
class Caso:
    facturas: Facturas  # guarda las facturas (`Facturas.factura`) y las busca por folio
    g: object  # Residencial Encinos, la obra sintética
    delta: Proveedor
    pedidos: dict[str, Pedido] = field(default_factory=dict)
    renglones: dict[str, list[RenglonDePedido]] = field(default_factory=dict)  # por línea
    renata: object = None  # liga en Residencial Encinos y en Torre Mirador
    paula: object = None  # administradora, sin rol en ninguna obra

    @property
    def admin(self):
        return self.facturas.admin

    @property
    def encinos(self):
        return self.g.obra

    @property
    def pe412(self) -> Pedido:
        return self.pedidos["PE-412"]

    def factura(self, folio: str, importe_con_iva: str, pedido: Pedido, **opciones):
        """Una factura ligada a `pedido`, del proveedor del pedido a su empresa."""
        return self.facturas.factura(
            folio,
            importe_con_iva,
            dia(11, 2),
            empresa=pedido.empresa,
            emisor=pedido.proveedor.rfc,
            pedido=pedido,
            situacion=LIGADA,
            **opciones,
        )

    def pedido(
        self,
        folio: str,
        obra,
        proveedor: Proveedor,
        *,
        empresa=None,
        estado: str = EstadoDePedido.EMITIDO,
        ajuste_de_iva: str = "0.00",
    ) -> Pedido:
        empresa = empresa or self.facturas.promotora
        pedido = Pedido.objects.create(
            obra=obra,
            proveedor=proveedor,
            empresa=empresa,
            numero=int(folio.rpartition("-")[2]),
            estado=estado,
            emitido_en=timezone.now(),
            creado_por=self.admin,
            ajuste_de_iva=D(ajuste_de_iva),
        )
        self.pedidos[folio] = pedido
        return pedido

    def de_la_bolsa(
        self, pedido: Pedido, descripcion: str, cantidad: str, unidad: str, precio: str, sku=""
    ) -> RenglonDePedido:
        """Un artículo de la bolsa de la obra del pedido, pedido entero, con IVA de 16 %."""
        articulo = ArticuloDeLaBolsa.objects.create(
            obra=pedido.obra,
            numero=ArticuloDeLaBolsa.objects.filter(obra=pedido.obra).count() + 1,
            pedido_por=self.admin,
            descripcion=descripcion,
            unidad=unidad,
            cantidad=D(cantidad),
        )
        renglon = RenglonDePedido.objects.create(
            pedido=pedido,
            articulo=articulo,
            descripcion=descripcion,
            unidad=unidad,
            cantidad=D(cantidad),
            precio=D(precio),
            sku=sku,
        )
        self.renglones.setdefault(descripcion, []).append(renglon)
        return renglon

    def de_requisicion(
        self,
        pedido: Pedido,
        fila,
        descripcion: str,
        cantidad: str,
        unidad: str,
        precio: str,
        sku="",
    ) -> RenglonDePedido:
        """El renglón del pedido de un renglón de requisición (`fila`), en `unidad` con factor 1."""
        renglon = RenglonDePedido.objects.create(
            pedido=pedido,
            renglon_de_requisicion=fila,
            descripcion=descripcion,
            unidad=unidad,
            factor=D(1),
            cantidad=D(cantidad),
            precio=D(precio),
            sku=sku,
        )
        self.renglones.setdefault(descripcion, []).append(renglon)
        return renglon

    def recibir(self, pedido: Pedido, cantidades: dict) -> Recepcion:
        """Una recepción de `pedido` con esas cantidades, por renglón del pedido."""
        recepcion = Recepcion.objects.create(
            pedido=pedido, foto="remisiones/prueba.jpg", recibida_por=self.admin
        )
        for renglon, cantidad in cantidades.items():
            RenglonDeRecepcion.objects.create(
                recepcion=recepcion, renglon=renglon, cantidad=D(cantidad)
            )
        return recepcion

    def devolver(self, recepcion: Recepcion, cantidades: dict) -> None:
        """Devuelve al proveedor esas cantidades de `recepcion`, por renglón del pedido: dejan
        de contar en el pedido."""
        devolucion = DevolucionAProveedor.objects.create(
            recepcion=recepcion, motivo="Llegó dañado", devuelta_por=self.admin
        )
        for renglon, cantidad in cantidades.items():
            RenglonDeDevolucion.objects.create(
                devolucion=devolucion,
                renglon=recepcion.renglones.get(renglon=renglon),
                cantidad=D(cantidad),
            )
            self.dejar_de_contar(renglon, cantidad)

    @staticmethod
    def dejar_de_contar(renglon: RenglonDePedido, cantidad: str) -> None:
        """Lo que deja de contar en el pedido (una cancelación o una devolución)."""
        renglon.refresh_from_db()
        RenglonDePedido.objects.filter(pk=renglon.pk).update(
            regresada=renglon.regresada + D(cantidad)
        )


def _validado(admin, nombre: str, rfc: str) -> Proveedor:
    proveedor = proveedores.dar_de_alta(admin, nombre, rfc=rfc)
    Proveedor.objects.filter(pk=proveedor.pk).update(validado_en=timezone.now(), validado_por=admin)
    proveedor.refresh_from_db()
    return proveedor


def caso() -> Caso:
    admin = crear_administrador("admin-de-la-spec")
    promotora = empresas.dar_de_alta(admin, "Promotora Estrella", clave="PE", rfc=PROMOTORA)
    laguna = empresas.dar_de_alta(admin, "Desarrollos Laguna", clave="DL", rfc=LAGUNA)
    g = arboleda(obra="Residencial Encinos", sufijo="-encinos")
    mirador, bodega = (crear_obra(n) for n in ("Torre Mirador", "Bodega Sur"))
    tubos, rios, delta = (
        _validado(admin, nombre, rfc)
        for nombre, rfc in (
            ("Tubos y Conexiones del Bajío", TUBOS),
            ("Materiales Ríos", RIOS),
            ("Ferretera Delta", DELTA),
        )
    )
    c = Caso(Facturas(admin, promotora, laguna, g.obra, mirador, bodega, tubos, rios), g, delta)

    pe412 = c.pedido("PE-412", g.obra, tubos)
    primera = requisitar(g, (g.muros(1), "MAT-ARE", "10"))
    segunda = requisitar(g, (g.muros(2), "MAT-ARE", "6"))
    de_10, de_6 = (
        c.de_requisicion(pe412, r.renglones.get(), TUBO, n, "pza", "392.00", sku="TUB-PVC-4")
        for r, n in ((primera, "10"), (segunda, "6"))
    )
    codo = c.de_la_bolsa(pe412, CODO, "80", "pza", "54.00")
    pegamento = c.de_la_bolsa(pe412, PEGAMENTO, "10", "pza", "135.00", sku="PEG-500")
    cinta = c.de_la_bolsa(pe412, CINTA, "20", "rollo", "18.50")
    c.dejar_de_contar(de_6, "4")  # se cancelaron 4 de las 16
    recepcion = c.recibir(pe412, {de_10: "9", codo: "80", pegamento: "10", cinta: "5"})
    c.devolver(recepcion, {pegamento: "10"})
    c.factura(
        "BV-1301",
        "5800.00",
        pe412,
        conceptos=(Concepto("", "MATERIAL PVC VARIOS", "1", "pza", "5000.00"),),
    )

    pe415 = c.pedido("PE-415", mirador, tubos)
    pe420 = c.pedido("PE-420", bodega, tubos, estado=EstadoDePedido.CERRADO)
    dl208 = c.pedido("DL-208", g.obra, tubos, empresa=laguna)
    c.factura("BV-1316", "3480.00", pe415)
    c.factura("BV-1319", "1160.00", pe415)
    c.factura("BV-1320", "2320.00", pe420)
    c.factura("BV-1330", "4640.00", dl208)

    pe418 = c.pedido("PE-418", g.obra, rios)
    c.de_la_bolsa(pe418, "Cemento gris", "10", "bulto", "240.00")

    pe425 = c.pedido("PE-425", g.obra, delta, ajuste_de_iva="-0.40")
    c.de_la_bolsa(pe425, "Broca 1/2 pulg", "10", "pza", "125.00")
    c.de_la_bolsa(pe425, "Taquete 1/4 pulg", "4", "caja", "312.50")
    pe431 = c.pedido("PE-431", g.obra, delta)
    c.recibir(pe431, {c.de_la_bolsa(pe431, "Codo PVC 2 pulg", "200", "pza", "50.00"): "160"})
    pe432 = c.pedido("PE-432", g.obra, delta)
    c.de_la_bolsa(pe432, "Disco de corte 4 1/2 pulg", "30", "pza", "95.00")
    pe433 = c.pedido("PE-433", g.obra, delta)
    valvula = c.de_la_bolsa(pe433, "Válvula check 2 pulg", "10", "pza", "500.00")
    c.devolver(c.recibir(pe433, {valvula: "10"}), {valvula: "10"})

    c.renata = crear_usuario("renata")
    for obra in (g.obra, mirador):
        con_rol(admin, c.renata, obra, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)
    c.paula = crear_administrador("paula")
    return c

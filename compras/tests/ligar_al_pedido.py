"""Los datos comunes de la spec #129 (ligar facturas al pedido), para las pruebas de ligar a un
pedido (tickets #132 a #146; desde el ticket #161 de la spec #150, en el pedido elegido de «Pedidos
por facturar»).

    escenario() -> Escenario    # empresas, obras, proveedores, pedidos, facturas y usuarios

Promotora Estrella (PE) le pidió el PE-412 a Tubos y Conexiones del Bajío en Residencial
Encinos: 40 pza de tubo a $392.00 y 80 pza de codo a $54.00, con IVA de 16 % ($23,200.00), y
recibió 30 y 75 ($18,339.60). Tiene ligadas BV-1301 ($8,120.00, con ISR retenido), BV-1302
($5,800.00), BV-1290 (cancelada) y BV-1298 (en USD); NC-12 resta de él y NC-15 no, porque también
acredita a BV-1311, por ligar. Lo facturado es $12,760.00 y la falta por facturar, $10,440.00.

Las facturas se guardan directo en la base, con sus conceptos de la factura y su estatus en el
SAT, sin XML: la pantalla no los lee. Cada una se busca por su folio (`Escenario.facturas`).
Los pedidos de Desarrollos Laguna y de Materiales Ríos en Residencial Encinos existen para que
quien liga ahí vea sus facturas en la bandeja: así, que no sean candidatas del PE-412 lo decide la
empresa o el proveedor y no lo que ve.
"""

import datetime
import itertools
from dataclasses import dataclass, field
from decimal import Decimal as D

from django.utils import timezone

from cfdi import estatus
from compras import empresas, proveedores
from compras.models import (
    ArticuloDeLaBolsa,
    CfdiRelacionado,
    Comprobante,
    ConceptoDelComprobante,
    EstadoDePedido,
    Pedido,
    Proveedor,
    Recepcion,
    RenglonDePedido,
    RenglonDeRecepcion,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario

PROMOTORA = "PES150101AB1"
LAGUNA = "DLA160202CD2"
TUBOS = "TCB170303EF3"
RIOS = "MRI180404GH4"

# Lo que respondió el SAT de una vigente sin novedad (con el emisor fuera de la lista del 69-B).
VIGENTE = {
    "estado": estatus.VIGENTE,
    "codigo_estatus": "S - Comprobante obtenido",
    "validacion_efos": "200",
}
EN_PROCESO = VIGENTE | {"estatus_cancelacion": "En proceso"}
EN_EL_69B = VIGENTE | {"validacion_efos": "100"}
CANCELADA = VIGENTE | {"estado": estatus.CANCELADO}
SIN_CONSULTAR = None
LIGADA = SituacionDeLaFactura.LIGADA

_UUIDS = itertools.count(1)


@dataclass(frozen=True)
class Concepto:
    """Un concepto de la factura: su número de identificación, su descripción, su cantidad, su
    unidad y su valor unitario; su importe sin IVA es cantidad × valor unitario."""

    no_identificacion: str
    descripcion: str
    cantidad: str
    unidad: str
    valor_unitario: str


@dataclass
class Escenario:
    admin: object
    promotora: object
    laguna: object
    encinos: object
    mirador: object
    bodega: object
    tubos: Proveedor
    rios: Proveedor
    pedidos: dict[str, Pedido] = field(default_factory=dict)  # por folio; los sin folio, por estado
    facturas: dict[str, Comprobante] = field(default_factory=dict)  # por folio, egresos incluidos
    renata: object = None  # liga en Residencial Encinos
    hugo: object = None  # liga en Torre Mirador, sin rol en Residencial Encinos
    tomas: object = None  # Dirección en Residencial Encinos: ve y autoriza pedidos, ve costos
    marta: object = None  # contabilidad en Residencial Encinos: registra pagos y ve costos
    sergio: object = None  # edita pedidos sin ver costos en Residencial Encinos
    paula: object = None  # administradora, sin rol en ninguna obra

    @property
    def pe412(self) -> Pedido:
        return self.pedidos["PE-412"]

    @property
    def cod7(self) -> Pedido:
        """El COD-7 de los escenarios que arman el suyo (el de la spec no lo trae)."""
        return self.pedidos["COD-7"]

    def factura(
        self,
        folio: str,
        importe_con_iva: str,
        emitida: datetime.date,
        *,
        empresa=None,
        emisor: str = TUBOS,
        subida: datetime.date | None = None,
        sat: dict | None = VIGENTE,
        moneda: str = "MXN",
        retenido: str = "0.00",
        conceptos: tuple[Concepto, ...] = (),
        descuento: str = "0.00",
        situacion: str = SituacionDeLaFactura.POR_LIGAR,
        pedido: Pedido | None = None,
        sustituye: tuple[str, ...] = (),
        tipo: str = TipoDeComprobante.FACTURA,
        acredita: tuple[str, ...] = (),
    ) -> Comprobante:
        """Guarda una factura (o, con `tipo`, un egreso que `acredita` esas facturas) con este
        importe con IVA: con conceptos, su subtotal es la suma de sus importes y su IVA, lo que
        falta; sin ellos, el IVA es el 16 % del subtotal. `sustituye`: los folios de las que
        sustituye (04). El folio se parte en serie («BV-») y folio («1311»)."""
        importe = D(importe_con_iva)
        if conceptos:
            subtotal = sum((D(c.cantidad) * D(c.valor_unitario) for c in conceptos), D(0))
        else:
            subtotal = (importe / D("1.16")).quantize(D("0.01"))
        trasladados = importe - subtotal + D(descuento)
        serie, _, numero = folio.rpartition("-")
        consulta = (
            {"consultado_en": timezone.now(), **sat} if sat is not None else {"consultado_en": None}
        )
        comprobante = Comprobante.objects.create(
            uuid=f"7A1C3E5B-2D4F-4A6C-8E0B-{next(_UUIDS):012d}",
            tipo=tipo,
            empresa=empresa or self.promotora,
            rfc_emisor=emisor,
            nombre_emisor=Proveedor.objects.get(rfc=emisor).nombre.upper(),
            serie=f"{serie}-",
            folio=numero,
            fecha_emision=_a_las_diez(emitida),
            fecha_timbrado=_a_las_diez(emitida),
            moneda=moneda,
            tipo_cambio=None if moneda == "MXN" else D("18.25"),
            subtotal=subtotal,
            descuento=D(descuento),
            trasladados=trasladados,
            retenidos=D(retenido),
            total=importe - D(retenido),
            sello="ABCD1234",
            xml=f"facturas/{folio}.xml",
            subido_por=self.admin,
            situacion=situacion if tipo == TipoDeComprobante.FACTURA else "",
            pedido=pedido,
            decidida_por=self.admin if pedido else None,
            decidida_en=timezone.now() if pedido else None,
            **consulta,
        )
        if subida is not None:
            Comprobante.objects.filter(pk=comprobante.pk).update(subido_en=_a_las_diez(subida))
            comprobante.refresh_from_db()
        ConceptoDelComprobante.objects.bulk_create(
            ConceptoDelComprobante(
                comprobante=comprobante,
                clave_prod_serv="40142000",
                no_identificacion=c.no_identificacion,
                cantidad=D(c.cantidad),
                clave_unidad="H87",
                unidad=c.unidad,
                descripcion=c.descripcion,
                valor_unitario=D(c.valor_unitario),
                importe=D(c.cantidad) * D(c.valor_unitario),
                descuento=D(0),
                objeto_imp="02",
            )
            for c in conceptos
        )
        relaciones = [("04", f) for f in sustituye] + [("01", f) for f in acredita]
        CfdiRelacionado.objects.bulk_create(
            CfdiRelacionado(
                comprobante=comprobante, tipo_relacion=relacion, uuid=self.facturas[f].uuid
            )
            for relacion, f in relaciones
        )
        self.facturas[folio] = comprobante
        return comprobante

    def egreso(
        self, folio: str, importe_con_iva: str, emitido: datetime.date, acredita
    ) -> Comprobante:
        return self.factura(
            folio, importe_con_iva, emitido, tipo=TipoDeComprobante.EGRESO, acredita=acredita
        )

    def pedido(
        self,
        folio: str,
        obra,
        lineas: tuple[tuple[str, str, str], ...],
        *,
        estado: str = EstadoDePedido.EMITIDO,
        proveedor: Proveedor | None = None,
        empresa=None,
        emitido: bool = True,
    ) -> Pedido:
        """Un pedido de artículos de la bolsa de `obra`, cada línea (descripción, cantidad en pza,
        precio sin IVA) con IVA de 16 %. Con `emitido`, lleva el número de `folio` («PE-412»)
        y su fecha de emisión; sin él, ni folio ni fecha (`folio` solo lo nombra aquí)."""
        empresa = empresa or self.promotora
        pedido = Pedido.objects.create(
            obra=obra,
            proveedor=proveedor or self.tubos,
            empresa=empresa,
            numero=int(folio.rpartition("-")[2]) if emitido else None,
            estado=estado,
            emitido_en=timezone.now() if emitido else None,
            creado_por=self.admin,
        )
        for descripcion, cantidad, precio in lineas:
            articulo = ArticuloDeLaBolsa.objects.create(
                obra=obra,
                numero=ArticuloDeLaBolsa.objects.filter(obra=obra).count() + 1,
                pedido_por=self.admin,
                descripcion=descripcion,
                unidad="pza",
                cantidad=D(cantidad),
            )
            RenglonDePedido.objects.create(
                pedido=pedido,
                articulo=articulo,
                descripcion=descripcion,
                unidad="pza",
                cantidad=D(cantidad),
                precio=D(precio),
            )
        self.pedidos[folio] = pedido
        return pedido

    def recibir(self, pedido: Pedido, *cantidades: str) -> None:
        """Una recepción con estas cantidades, una por renglón del pedido, en su orden."""
        recepcion = Recepcion.objects.create(
            pedido=pedido, foto="remisiones/prueba.jpg", recibida_por=self.admin
        )
        for renglon, cantidad in zip(pedido.renglones.order_by("pk"), cantidades, strict=True):
            RenglonDeRecepcion.objects.create(
                recepcion=recepcion, renglon=renglon, cantidad=D(cantidad)
            )


def _a_las_diez(dia: datetime.date) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(dia, datetime.time(10)))


def dia(mes: int, del_mes: int) -> datetime.date:
    return datetime.date(2026, mes, del_mes)


BV_1311 = (
    Concepto("TUB-PVC-4", "TUBO PVC SANIT 4 PULG", "10", "pza", "392.00"),
    Concepto("CDO-90-4", "CODO PVC 4 X 90", "30", "pza", "54.00"),
    Concepto("PEG-500", "PEGAMENTO PVC 500 ML", "4", "pza", "135.00"),
)
BV_1310 = (Concepto("TUB-PVC-4", "TUBO PVC SANIT 4 PULG", "10", "pza", "400.00"),)


def escenario() -> Escenario:
    admin = crear_administrador("admin-de-la-spec")
    promotora = empresas.dar_de_alta(admin, "Promotora Estrella", clave="PE", rfc=PROMOTORA)
    laguna = empresas.dar_de_alta(admin, "Desarrollos Laguna", clave="DL", rfc=LAGUNA)
    encinos, mirador, bodega = (
        crear_obra(n) for n in ("Residencial Encinos", "Torre Mirador", "Bodega Sur")
    )
    tubos, rios = (
        validado(admin, nombre, rfc)
        for nombre, rfc in (("Tubos y Conexiones del Bajío", TUBOS), ("Materiales Ríos", RIOS))
    )
    e = Escenario(admin, promotora, laguna, encinos, mirador, bodega, tubos, rios)

    pe412 = e.pedido(
        "PE-412",
        encinos,
        (("Tubo PVC sanitario 4 pulg", "40", "392.00"), ("Codo PVC 4 pulg x 90°", "80", "54.00")),
    )
    e.recibir(pe412, "30", "75")
    pe415 = e.pedido("PE-415", mirador, (("Tubo PVC sanitario 4 pulg", "25", "400.00"),))
    pe420 = e.pedido(
        "PE-420", encinos, (("Tubo PVC 2 pulg", "100", "80.00"),), estado=EstadoDePedido.CERRADO
    )
    pe423 = e.pedido(
        "PE-423", encinos, (("Tubo PVC 3 pulg", "50", "100.00"),), estado=EstadoDePedido.CERRADO
    )
    e.pedido(
        "PE-409", encinos, (("Codo PVC 2 pulg", "10", "30.00"),), estado=EstadoDePedido.CANCELADO
    )
    e.pedido(
        "por autorizar",
        encinos,
        (("Tubo PVC 6 pulg", "300", "900.00"),),
        estado=EstadoDePedido.POR_AUTORIZAR,
        emitido=False,
    )
    e.pedido(
        "rechazado",
        encinos,
        (("Tubo PVC 6 pulg", "10", "900.00"),),
        estado=EstadoDePedido.RECHAZADO,
        emitido=False,
    )
    e.pedido("DL-30", encinos, (("Tubo PVC 4 pulg", "5", "400.00"),), empresa=laguna)
    e.pedido("PE-300", encinos, (("Cemento gris", "10", "240.00"),), proveedor=rios)

    # Las ligadas al PE-412 y sus egresos.
    e.factura("BV-1301", "8120.00", dia(10, 8), retenido="87.50", pedido=pe412, situacion=LIGADA)
    e.factura("BV-1302", "5800.00", dia(10, 15), pedido=pe412, situacion=LIGADA)
    e.factura("BV-1290", "2320.00", dia(10, 1), sat=CANCELADA, pedido=pe412, situacion=LIGADA)
    e.factura("BV-1298", "250.00", dia(10, 20), moneda="USD", pedido=pe412, situacion=LIGADA)
    # Las por ligar de Tubos a Promotora.
    e.factura(
        "BV-1311", "6960.00", dia(11, 2), subida=dia(11, 4), conceptos=BV_1311, descuento="80.00"
    )
    e.factura(
        "BV-1310", "4640.00", dia(11, 3), subida=dia(11, 3), sat=EN_PROCESO, conceptos=BV_1310
    )
    e.factura("BV-1312", "1740.00", dia(11, 4), sat=CANCELADA)
    e.factura("BV-1313", "2900.00", dia(11, 5))
    e.factura("BV-1314", "2900.00", dia(11, 6), sat=EN_EL_69B, sustituye=("BV-1313",))
    e.factura("BV-1318", "400.00", dia(11, 7), sat=SIN_CONSULTAR, moneda="USD")
    e.egreso("NC-12", "1160.00", dia(10, 25), acredita=("BV-1302",))
    e.egreso("NC-15", "580.00", dia(11, 8), acredita=("BV-1302", "BV-1311"))
    # Las que no son candidatas del PE-412 por otra razón.
    e.factura("BV-1315", "3016.00", dia(11, 1), situacion=SituacionDeLaFactura.NO_ES_DE_PEDIDO)
    e.factura("BV-1316", "3480.00", dia(10, 30), pedido=pe415, situacion=LIGADA)
    e.factura("BV-1317", "1392.00", dia(11, 3), empresa=laguna)
    e.factura("MR-220", "2784.00", dia(11, 2), emisor=RIOS)
    # Las ligadas a los cerrados.
    e.factura("BV-1280", "9280.00", dia(9, 20), pedido=pe420, situacion=LIGADA)
    e.factura("BV-1285", "6960.00", dia(9, 25), pedido=pe423, situacion=LIGADA)

    e.renata = con_rol(
        admin, crear_usuario("renata"), encinos, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS
    )
    e.hugo = con_rol(
        admin, crear_usuario("hugo"), mirador, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS
    )
    e.tomas = con_rol(
        admin,
        crear_usuario("tomas"),
        encinos,
        Accion.VER_PEDIDOS,
        Accion.AUTORIZAR_PEDIDOS,
        Accion.VER_COSTOS,
    )
    e.marta = con_rol(
        admin, crear_usuario("marta"), encinos, Accion.REGISTRAR_PAGOS, Accion.VER_COSTOS
    )
    e.sergio = con_rol(admin, crear_usuario("sergio"), encinos, Accion.EDITAR_PEDIDOS)
    e.paula = crear_administrador("paula")
    return e


def validado(admin, nombre: str, rfc: str) -> Proveedor:
    """Un proveedor dado de alta y ya validado, sin pedidos: el escenario de cada prueba le arma
    los suyos."""
    proveedor = proveedores.dar_de_alta(admin, nombre, rfc=rfc)
    Proveedor.objects.filter(pk=proveedor.pk).update(validado_en=timezone.now(), validado_por=admin)
    proveedor.refresh_from_db()
    return proveedor

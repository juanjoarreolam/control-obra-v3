"""Los datos comunes del ticket #145 (spec #129): «Tomar <número de identificación> como SKU»
(desde el ticket #161 de la spec #150, en la barra de «Pedidos por facturar»).

    caso() -> Caso    # la empresa, las obras, el proveedor, el PE-412, las candidatas, los usuarios

Edificadora Cumbre (PE) le pidió el PE-412 a Tubos y Conexiones Vértice en Los Olmos, emitido y sin
ligadas:

- L1 «Tubo PVC sanitario 4 pulg» (PVC-S4), sin SKU, 10 tramo a $180.00;
- L2 «Codo PVC 90° 4 pulg» (PVC-C90), sin SKU, 40 pz a $50.00;
- L3 «Cople PVC 4 pulg» (PVC-CP4), sin SKU, 24 pz a $35.00;
- L4 «Alambre recocido» (ALM-REC), con SKU «ALR-16», 50 kg a $36.00;
- L5 «Pegamento PVC 1 L», el artículo de la bolsa B-7, sin SKU, 12 pz a $100.00.

L1 a L4 son insumos de Opus de Los Olmos, de una requisición de sus muros; en la pantalla van por
su clave (ALM-REC, PVC-C90, PVC-CP4, PVC-S4) y la bolsa al final: los nombres L1…L5 son los del
ticket, no su lugar. Sur tiene su propio insumo PVC-S4 en tramo, para ver lo recordado para el
proveedor. Las candidatas (`CANDIDATAS`), por ligar y al 16 % de IVA, se guardan directo en la
base con sus conceptos y su IVA, sin XML.
"""

import datetime
from dataclasses import dataclass, field
from decimal import Decimal as D

from django.utils import timezone

from compras import empresas, proveedores
from compras.insumo_del_pedido import lineas_de_varios
from compras.models import (
    ArticuloDeLaBolsa,
    Comprobante,
    ConceptoDelComprobante,
    EstadoDePedido,
    ImpuestoDelConcepto,
    Pedido,
    Proveedor,
    RenglonDePedido,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from compras.tests.utiles import arboleda, requisitar
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto.models import Insumo, TipoRecurso

RFC_DEL_PROVEEDOR = "TCV120303BB2"
PROVEEDOR = "Tubos y Conexiones Vértice"

TUBO = "Tubo PVC sanitario 4 pulg"
CODO = "Codo PVC 90° 4 pulg"
COPLE = "Cople PVC 4 pulg"
ALAMBRE = "Alambre recocido"
PEGAMENTO = "Pegamento PVC 1 L"

# El número de 60 caracteres de BV-1325, el tope del SKU, y el de 61.
DE_SESENTA = "CDO" + "9" * 57
DE_SESENTA_Y_UNO = "CDO" + "9" * 58

_LINEAS = {
    # línea: (clave de Opus o None en la bolsa, descripción, cantidad, unidad, precio, SKU)
    "L1": ("PVC-S4", TUBO, "10", "tramo", "180.00", ""),
    "L2": ("PVC-C90", CODO, "40", "pz", "50.00", ""),
    "L3": ("PVC-CP4", COPLE, "24", "pz", "35.00", ""),
    "L4": ("ALM-REC", ALAMBRE, "50", "kg", "36.00", "ALR-16"),
    "L5": (None, PEGAMENTO, "12", "pz", "100.00", ""),
}


@dataclass(frozen=True)
class Concepto:
    descripcion: str
    numero: str
    cantidad: str
    unidad: str
    precio: str


# Las candidatas del ticket: (folio, día de diciembre de su emisión, conceptos).
CANDIDATAS = (
    ("BV-1321", 3, (
        Concepto('Tubo PVC 4"', "TUB-PVC-4", "10", "tramo", "180.00"),
        Concepto('Codo 90 4"', "CDO-90-4", "40", "pz", "50.00"),
    )),
    ("BV-1322", 5, (Concepto('Tubo PVC 4" sanitario', "TUB-PVC-4", "5", "tramo", "185.00"),)),
    ("BV-1323", 6, (Concepto("Cople PVC 4 pulg", "CPL-4", "20", "pz", "38.00"),)),
    ("BV-1324", 7, (Concepto("Alambre recocido", "ALAM-RC", "50", "kg", "36.00"),)),
    ("BV-1325", 8, (Concepto('Codo 90 4"', DE_SESENTA, "40", "pz", "50.00"),)),
    ("BV-1326", 9, (Concepto("Pegamento PVC 1 L", "PEG-1L", "12", "pz", "100.00"),)),
    ("BV-1327", 10, (Concepto("Material varios", "MAT-01", "1", "lote", "1800.00"),)),
    ("BV-1328", 11, (Concepto('Tubo PVC 4" s', "TUBO-4S", "5", "tramo", "180.00"),)),
    ("BV-1329", 12, (Concepto('Tubo PVC 4"', "TUB-PVC-4", "5", "tramo", "180.00"),)),
)  # fmt: skip


@dataclass
class Caso:
    g: object  # Los Olmos, la obra sintética
    admin: object
    empresa: object
    proveedor: Proveedor
    pedido: Pedido
    sur: object
    lineas: dict[str, str] = field(default_factory=dict)  # L1…L5: su clave en el pedido
    insumos: dict[str, Insumo] = field(default_factory=dict)  # L1…L4 y el PVC-S4 de Sur
    facturas: dict[str, Comprobante] = field(default_factory=dict)  # por folio
    marta: object = None  # liga en Los Olmos: edita pedidos y ve costos
    ruben: object = None  # contabilidad en Los Olmos: registra pagos y ve costos
    julian: object = None  # edita pedidos sin ver costos en Los Olmos
    tomas: object = None  # liga en Sur, sin rol en Los Olmos
    ines: object = None  # administradora, sin rol en ninguna obra

    @property
    def olmos(self):
        return self.g.obra

    def sku(self, linea: str) -> set[str]:
        """El SKU de los renglones de la línea (`L1`…), leído de la base."""
        return set(
            RenglonDePedido.objects.filter(
                pedido=self.pedido, descripcion=_LINEAS[linea][1]
            ).values_list("sku", flat=True)
        )

    def factura(self, folio: str, dia: int, *conceptos: Concepto, ligada_el=None) -> Comprobante:
        """Por ligar (o ligada al PE-412 con `ligada_el`, su hora de ligar), emitida ese día de
        diciembre, con cada concepto al 16 % de IVA."""
        emitida = timezone.make_aware(datetime.datetime(2026, 12, dia, 10))
        subtotal = sum((D(c.cantidad) * D(c.precio) for c in conceptos), D(0))
        iva = (subtotal * D("0.16")).quantize(D("0.01"))
        serie, _, numero = folio.rpartition("-")
        factura = Comprobante.objects.create(
            uuid=f"5E7A1C3B-2D4F-4A6C-8E0B-{len(self.facturas) + 1:012d}",
            tipo=TipoDeComprobante.FACTURA,
            empresa=self.empresa,
            rfc_emisor=RFC_DEL_PROVEEDOR,
            nombre_emisor=PROVEEDOR.upper(),
            serie=f"{serie}-",
            folio=numero,
            fecha_emision=emitida,
            fecha_timbrado=emitida,
            moneda="MXN",
            subtotal=subtotal,
            descuento=D(0),
            trasladados=iva,
            retenidos=D(0),
            total=subtotal + iva,
            sello="ABCD1234",
            xml=f"facturas/{folio}.xml",
            subido_por=self.admin,
            situacion=SituacionDeLaFactura.LIGADA if ligada_el else SituacionDeLaFactura.POR_LIGAR,
            pedido=self.pedido if ligada_el else None,
            decidida_por=self.admin if ligada_el else None,
            decidida_en=ligada_el,
        )
        for c in conceptos:
            importe = D(c.cantidad) * D(c.precio)
            guardado = ConceptoDelComprobante.objects.create(
                comprobante=factura,
                clave_prod_serv="40142000",
                no_identificacion=c.numero,
                cantidad=D(c.cantidad),
                clave_unidad="H87",
                unidad=c.unidad,
                descripcion=c.descripcion,
                valor_unitario=D(c.precio),
                importe=importe,
                descuento=D(0),
                objeto_imp="02",
            )
            ImpuestoDelConcepto.objects.create(
                concepto=guardado,
                es_retencion=False,
                base=importe,
                impuesto="002",
                tipo_factor="Tasa",
                tasa_o_cuota=D("0.16"),
                importe=(importe * D("0.16")).quantize(D("0.01")),
            )
        self.facturas[folio] = factura
        return factura

    def bv1290(self) -> Comprobante:
        """BV-1290, ligada al PE-412: «Tubo PVC 4" corto», TUB-PVC-4, 8 pz a $50.00 ($400.00).
        Hoy va con L2 por precio."""
        return self.factura(
            "BV-1290",
            1,
            Concepto('Tubo PVC 4" corto', "TUB-PVC-4", "8", "pz", "50.00"),
            ligada_el=timezone.make_aware(datetime.datetime(2026, 12, 2, 9)),
        )


def _insumo(obra, clave: str, descripcion: str, unidad: str) -> Insumo:
    return Insumo.objects.create(
        obra=obra,
        clave=clave,
        descripcion=descripcion,
        unidad=unidad,
        tipo=TipoRecurso.MATERIAL,
        naturaleza="Material",
        costo=D(0),
    )


def _validado(admin, nombre: str, rfc: str) -> Proveedor:
    proveedor = proveedores.dar_de_alta(admin, nombre, rfc=rfc)
    Proveedor.objects.filter(pk=proveedor.pk).update(validado_en=timezone.now(), validado_por=admin)
    proveedor.refresh_from_db()
    return proveedor


def caso() -> Caso:
    admin = crear_administrador("admin-del-sku")
    empresa = empresas.dar_de_alta(admin, "Edificadora Cumbre", clave="PE", rfc="ECU100101AA1")
    proveedor = _validado(admin, PROVEEDOR, RFC_DEL_PROVEEDOR)
    g = arboleda(obra="Los Olmos", sufijo="-olmos")
    sur = crear_obra("Sur")
    pedido = Pedido.objects.create(
        obra=g.obra,
        proveedor=proveedor,
        empresa=empresa,
        numero=412,
        estado=EstadoDePedido.EMITIDO,
        emitido_en=timezone.now(),
        creado_por=admin,
    )
    c = Caso(g, admin, empresa, proveedor, pedido, sur)
    de_opus = {n: d for n, d in _LINEAS.items() if d[0]}
    for n, (clave, descripcion, _, unidad, _, _) in de_opus.items():
        c.insumos[n] = _insumo(g.obra, clave, descripcion, unidad)
    requisicion = requisitar(g, *((g.muros(1), d[0], d[2]) for d in de_opus.values()))
    for clave, descripcion, cantidad, unidad, precio, sku in _LINEAS.values():
        if clave:
            origen = {"renglon_de_requisicion": requisicion.renglones.get(insumo__clave=clave)}
        else:
            articulo = ArticuloDeLaBolsa.objects.create(
                obra=g.obra,
                numero=7,
                pedido_por=admin,
                descripcion=descripcion,
                unidad=unidad,
                cantidad=D(cantidad),
            )
            origen = {"articulo": articulo}
        RenglonDePedido.objects.create(
            pedido=pedido,
            descripcion=descripcion,
            unidad=unidad,
            factor=D(1) if clave else None,
            cantidad=D(cantidad),
            precio=D(precio),
            sku=sku,
            **origen,
        )
    claves = {x.descripcion: x.clave for x in lineas_de_varios([pedido])[pedido.pk].lineas}
    c.lineas = {n: claves[d[1]] for n, d in _LINEAS.items()}
    c.insumos["Sur"] = _insumo(sur, "PVC-S4", TUBO, "tramo")
    for folio, dia, conceptos in CANDIDATAS:
        c.factura(folio, dia, *conceptos)
    c.marta = crear_usuario("marta")
    con_rol(admin, c.marta, g.obra, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)
    c.ruben = crear_usuario("ruben")
    con_rol(admin, c.ruben, g.obra, Accion.VER_PAGOS, Accion.REGISTRAR_PAGOS, Accion.VER_COSTOS)
    c.julian = crear_usuario("julian")
    con_rol(admin, c.julian, g.obra, Accion.VER_PEDIDOS, Accion.EDITAR_PEDIDOS)
    c.tomas = crear_usuario("tomas")
    con_rol(admin, c.tomas, sur, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)
    c.ines = crear_administrador("ines")
    return c

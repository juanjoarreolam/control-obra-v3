"""Los datos comunes del ticket #137 de la spec #129: ligar las marcadas de un golpe (desde el
ticket #161 de la spec #150, en el pedido elegido de «Pedidos por facturar»).

    escenario() -> Escenario    # Constructora Encinal, sus obras, proveedores, pedidos y facturas
    subir(e, folio, subtotal, iva, emitida, *, sustituye=()) -> Comprobante  # por `facturas.subir`

Constructora Encinal (PE) le pidió el PE-412 a Materiales del Bajío en Torre Arce: 20 pza a
$1,000.00 con IVA de 16 % ($23,200.00), y recibió 10 ($11,600.00). Tiene ligada BV-1300
($5,800.00) desde el 1 Dic 2026: ya facturado $5,800.00 y falta por facturar $17,400.00. PE-415
(Torre Arce, $11,600.00) y PE-416 (Casa Olmo, $9,280.00) son también a Materiales del Bajío, sin
ligadas; PE-430 es a Aceros de la Sierra en Casa Olmo, y PE-440, a Ferretería Olivo en Torre Arce
($4,640.00).

Las facturas se guardan directo en la base, con su estatus en el SAT y sin XML; las que llegan
entre pintar y ligar (BV-1302, BV-1319) se suben con `facturas.subir`, que liga sola la sustituta
de una ligada. El UUID de cada una es «00000000-0000-4000-8000-00000000» y los cuatro dígitos de
su folio. BV-1311 se guarda después de BV-1310: sus pk van al revés de su fecha de emisión.

Tomás liga en Torre Arce; Renata, en Torre Arce y en Casa Olmo; Ximena, solo en Casa Olmo. Paula
ve pagos y costos en Torre Arce, sin editar pedidos. Inés es la administradora, sin rol en ninguna
obra.
"""

import datetime
from dataclasses import dataclass, field
from decimal import Decimal as D

from django.utils import timezone

from cfdi import estatus
from compras import empresas, facturas, proveedores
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
from compras.tests.cfdis import xml
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario

ENCINAL = "CEN100101AA1"
BAJIO = "MBA120303AB1"
SIERRA = "ASI130404CD2"
OLIVO = "FOL140505EF3"

VIGENTE = {
    "estado": estatus.VIGENTE,
    "codigo_estatus": "S - Comprobante obtenido",
    "validacion_efos": "200",
}
SIN_CONSULTAR = None
LIGADA = SituacionDeLaFactura.LIGADA

# Quien liga en una obra: edita pedidos y ve costos (`acceso.LIGAN_FACTURAS`).
LIGA = (Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)


def uuid_de(folio: str) -> str:
    """El UUID del comprobante de `folio`: «00000000-0000-4000-8000-00000000» y sus cuatro
    dígitos."""
    return f"00000000-0000-4000-8000-00000000{folio[-4:]}"


def dia(del_mes: int, mes: int = 12) -> datetime.date:
    return datetime.date(2026, mes, del_mes)


def a_las_diez(un_dia: datetime.date) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(un_dia, datetime.time(10)))


@dataclass
class Escenario:
    ines: object  # la administradora, sin rol en ninguna obra
    encinal: object
    torre_arce: object
    casa_olmo: object
    bajio: Proveedor
    sierra: Proveedor
    olivo: Proveedor
    pedidos: dict[str, Pedido] = field(default_factory=dict)
    facturas: dict[str, Comprobante] = field(default_factory=dict)  # por folio
    tomas: object = None
    renata: object = None
    ximena: object = None
    paula: object = None

    @property
    def pe412(self) -> Pedido:
        return self.pedidos["PE-412"]

    def factura(
        self,
        folio: str,
        importe_con_iva: str,
        emitida: datetime.date,
        *,
        emisor: str = BAJIO,
        subida: datetime.date | None = None,
        sat: dict | None = VIGENTE,
        moneda: str = "MXN",
        retenido: str = "0.00",
        subtotal: str | None = None,
        conceptos: tuple[tuple[str, str], ...] = (),
        pedido: Pedido | None = None,
        decidida_en: datetime.date | None = None,
        tipo: str = TipoDeComprobante.FACTURA,
        acredita: tuple[str, ...] = (),
    ) -> Comprobante:
        """Guarda una factura (o, con `tipo`, un egreso que `acredita` esas facturas) con este
        importe con IVA: su IVA es el 16 % de su subtotal (o lo que falta para `subtotal`). Con
        `pedido`, ligada a él desde `decidida_en`. `conceptos`: (descripción, importe sin
        IVA) de cada uno, en pieza."""
        importe = D(importe_con_iva)
        base = D(subtotal) if subtotal else (importe / D("1.16")).quantize(D("0.01"))
        serie, _, numero = folio.rpartition("-")
        consulta = (
            {"consultado_en": timezone.now(), **sat} if sat is not None else {"consultado_en": None}
        )
        comprobante = Comprobante.objects.create(
            uuid=uuid_de(folio),
            tipo=tipo,
            empresa=self.encinal,
            rfc_emisor=emisor,
            nombre_emisor=Proveedor.objects.get(rfc=emisor).nombre.upper(),
            serie=f"{serie}-",
            folio=numero,
            fecha_emision=a_las_diez(emitida),
            fecha_timbrado=a_las_diez(emitida),
            moneda=moneda,
            tipo_cambio=None if moneda == "MXN" else D("18.25"),
            subtotal=base,
            descuento=D(0),
            trasladados=importe - base,
            retenidos=D(retenido),
            total=importe - D(retenido),
            sello="ABCD1234",
            xml=f"facturas/{folio}.xml",
            subido_por=self.ines,
            situacion=SituacionDeLaFactura.LIGADA
            if pedido
            else (SituacionDeLaFactura.POR_LIGAR if tipo == TipoDeComprobante.FACTURA else ""),
            pedido=pedido,
            decidida_por=self.ines if pedido else None,
            decidida_en=a_las_diez(decidida_en) if pedido else None,
            **consulta,
        )
        if subida is not None:
            Comprobante.objects.filter(pk=comprobante.pk).update(subido_en=a_las_diez(subida))
            comprobante.refresh_from_db()
        ConceptoDelComprobante.objects.bulk_create(
            ConceptoDelComprobante(
                comprobante=comprobante,
                clave_prod_serv="78101800",
                no_identificacion="",
                cantidad=D(1),
                clave_unidad="E48",
                unidad="servicio",
                descripcion=descripcion,
                valor_unitario=D(importe_sin_iva),
                importe=D(importe_sin_iva),
                descuento=D(0),
                objeto_imp="02",
            )
            for descripcion, importe_sin_iva in conceptos
        )
        CfdiRelacionado.objects.bulk_create(
            CfdiRelacionado(comprobante=comprobante, tipo_relacion="01", uuid=uuid_de(f))
            for f in acredita
        )
        self.facturas[folio] = comprobante
        return comprobante

    def egreso(self, folio: str, importe_con_iva: str, emitido, acredita) -> Comprobante:
        return self.factura(
            folio, importe_con_iva, emitido, tipo=TipoDeComprobante.EGRESO, acredita=acredita
        )

    def pedido(self, folio: str, obra, piezas: str, proveedor: Proveedor | None = None) -> Pedido:
        """Un pedido emitido de `piezas` pza de un artículo de la bolsa a $1,000.00 sin IVA, con IVA
        de 16 %, con el número de `folio` («PE-412»)."""
        pedido = Pedido.objects.create(
            obra=obra,
            proveedor=proveedor or self.bajio,
            empresa=self.encinal,
            numero=int(folio.rpartition("-")[2]),
            estado=EstadoDePedido.EMITIDO,
            emitido_en=timezone.now(),
            creado_por=self.ines,
        )
        articulo = ArticuloDeLaBolsa.objects.create(
            obra=obra,
            numero=ArticuloDeLaBolsa.objects.filter(obra=obra).count() + 1,
            pedido_por=self.ines,
            descripcion=f"Material del {folio}",
            unidad="pza",
            cantidad=D(piezas),
        )
        RenglonDePedido.objects.create(
            pedido=pedido,
            articulo=articulo,
            descripcion=f"Material del {folio}",
            unidad="pza",
            cantidad=D(piezas),
            precio=D("1000.00"),
        )
        self.pedidos[folio] = pedido
        return pedido

    def recibir(self, pedido: Pedido, piezas: str) -> None:
        """Una recepción de `piezas` pza de su único renglón."""
        recepcion = Recepcion.objects.create(
            pedido=pedido, foto="remisiones/prueba.jpg", recibida_por=self.ines
        )
        RenglonDeRecepcion.objects.create(
            recepcion=recepcion, renglon=pedido.renglones.get(), cantidad=D(piezas)
        )


def escenario() -> Escenario:
    ines = crear_administrador("ines")
    encinal = empresas.dar_de_alta(ines, "Constructora Encinal", clave="PE", rfc=ENCINAL)
    torre_arce, casa_olmo = crear_obra("Torre Arce"), crear_obra("Casa Olmo")
    bajio, sierra, olivo = (
        _validado(ines, nombre, rfc)
        for nombre, rfc in (
            ("Materiales del Bajío", BAJIO),
            ("Aceros de la Sierra", SIERRA),
            ("Ferretería Olivo", OLIVO),
        )
    )
    e = Escenario(ines, encinal, torre_arce, casa_olmo, bajio, sierra, olivo)

    pe412 = e.pedido("PE-412", torre_arce, "20")
    e.recibir(pe412, "10")
    e.pedido("PE-415", torre_arce, "10")
    e.pedido("PE-416", casa_olmo, "8")
    e.pedido("PE-430", casa_olmo, "1.5", proveedor=sierra)
    e.pedido("PE-440", torre_arce, "4", proveedor=olivo)

    e.factura("BV-1300", "5800.00", dia(28, 11), pedido=pe412, decidida_en=dia(1))
    # Las por ligar de Materiales del Bajío. BV-1311 se guarda después de BV-1310.
    e.factura("BV-1310", "6960.00", dia(3), subida=dia(5))
    e.factura("BV-1311", "4640.00", dia(2), subida=dia(5), sat=SIN_CONSULTAR)
    e.factura(
        "BV-1312",
        "3480.00",
        dia(4),
        subtotal="3000.00",
        retenido="30.00",
        conceptos=(("Flete local", "3000.00"),),
    )
    e.factura("BV-1313", "300.00", dia(5), moneda="USD")
    e.factura("BV-1316", "4640.00", dia(6))
    for folio, importe in (
        ("BV-1317", "2319.00"),
        ("BV-1318", "2318.99"),
        ("BV-1320", "2321.00"),
        ("BV-1321", "2321.01"),
        ("BV-1322", "2319.50"),
        ("BV-1323", "2320.50"),
        ("BV-1324", "2320.00"),
    ):
        e.factura(folio, importe, dia(7))
    e.factura("BV-1301", "5800.00", dia(1))
    e.factura("BV-1350", "1160.00", dia(8), subida=dia(9))
    e.factura("BV-1351", "580.00", dia(8), subida=dia(8))
    e.factura("BV-1325", "11599.50", dia(8))
    # De los otros proveedores.
    e.factura("AS-0090", "1740.00", dia(4), emisor=SIERRA)
    e.factura("FO-0201", "2320.00", dia(5), emisor=OLIVO)
    e.factura("FO-0202", "1160.00", dia(6), emisor=OLIVO)

    e.tomas = con_rol(ines, crear_usuario("tomas"), torre_arce, *LIGA)
    e.renata = con_rol(ines, crear_usuario("renata"), torre_arce, *LIGA)
    con_rol(ines, e.renata, casa_olmo, *LIGA)
    e.ximena = con_rol(ines, crear_usuario("ximena"), casa_olmo, *LIGA)
    e.paula = con_rol(ines, crear_usuario("paula"), torre_arce, Accion.VER_PAGOS, Accion.VER_COSTOS)
    return e


def subir(
    e: Escenario,
    folio: str,
    subtotal: str,
    iva: str,
    emitida: datetime.date,
    *,
    sustituye: tuple[str, ...] = (),
) -> Comprobante:
    """Sube con `facturas.subir`, a nombre de Inés, la factura `folio` de Materiales del Bajío a
    Encinal, sin descuento ni retención, que sustituye (04) a las de `sustituye`: si sustituye a
    una ligada, se liga sola. Pide el bucket en memoria (`archivos_en_memoria`)."""
    serie, _, numero = folio.rpartition("-")
    relacionados = "".join(
        f'<cfdi:CfdiRelacionados TipoRelacion="04"><cfdi:CfdiRelacionado UUID="{uuid_de(f)}"/>'
        "</cfdi:CfdiRelacionados>\n  "
        for f in sustituye
    )
    total = D(subtotal) + D(iva)
    contenido = xml(
        "ingreso",
        uuid=uuid_de(folio),
        emisor=BAJIO,
        receptor=ENCINAL,
        cambios={
            'Serie="A"': f'Serie="{serie}-"',
            'Folio="1532"': f'Folio="{numero}"',
            'Fecha="2026-10-31T23:47:05"': f'Fecha="{emitida.isoformat()}T10:00:00"',
            'SubTotal="9076.00"': f'SubTotal="{subtotal}"',
            'Descuento="431.00"': 'Descuento="0.00"',
            'Total="9847.18"': f'Total="{total}"',
            'TotalImpuestosRetenidos="108.06"': 'TotalImpuestosRetenidos="0.00"',
            'TotalImpuestosTrasladados="1310.24"': f'TotalImpuestosTrasladados="{iva}"',
            "<cfdi:Emisor ": f"{relacionados}<cfdi:Emisor ",
        },
    )
    (resultado,) = facturas.subir(e.ines, [(f"{folio}.xml", contenido)])
    assert resultado.que_paso == facturas.QuePaso.NUEVA, resultado.motivo
    e.facturas[folio] = resultado.comprobante
    return resultado.comprobante


def _validado(admin, nombre: str, rfc: str) -> Proveedor:
    proveedor = proveedores.dar_de_alta(admin, nombre, rfc=rfc)
    Proveedor.objects.filter(pk=proveedor.pk).update(validado_en=timezone.now(), validado_por=admin)
    proveedor.refresh_from_db()
    return proveedor

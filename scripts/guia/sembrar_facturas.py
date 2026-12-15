"""Las facturas de los proveedores en la demo (spec #446, ADR 0025) y el RFC de proveedores y
empresas (#447): CFDI 4.0 inventados que suben el administrador y el script, y que compras liga.

    uv run python scripts/guia/sembrar_cortes.py     # la llama `sembrar_cortes.sembrar()`

Nada sale al SAT: la consulta de estatus es el doble `cfdi.memoria.SatEnMemoria` mientras corre.
Las tomas de la guía no pulsan «Revisar estatus», «Subir» ni el token: el servidor de las capturas
sí consultaría al SAT de verdad.
"""

import base64
import datetime
import hashlib
import io
import sys
import uuid as uuid_
import zipfile
from dataclasses import dataclass
from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from pathlib import Path
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sembrar_demo as base

from cfdi import estatus
from cfdi.estatus import Estatus
from cfdi.memoria import CANCELADO, SatEnMemoria
from compras import bandeja, cuadre, facturas, proveedores, recepciones, token_del_script
from compras import pagos as pagos_de_compras
from compras.facturas import QuePaso
from compras.models import Comprobante, Empresa, Pedido, Proveedor

el_dia = base.el_dia

# --- armado de CFDI ---

CENTAVO = D("0.01")
IVA = D("0.16")
RESICO = D("0.0125")  # retención de ISR a una persona física del RESICO
# Los UUID de la demo salen de este espacio, del RFC del emisor y del folio: los mismos en cada
# siembra, para que los relacionados (04, 01) y el complemento de pago apunten bien.
_ESPACIO_DE_UUIDS = uuid_.UUID("6f1d3c2a-5b4e-4d8f-9a71-0c2e4b6d8f10")


def _centavos(monto: D) -> D:
    return monto.quantize(CENTAVO, ROUND_HALF_UP)


def _attr(texto: str) -> str:
    return escape(texto, {'"': "&quot;"})


@dataclass(frozen=True)
class Concepto:
    descripcion: str
    cantidad: D
    precio: D  # sin IVA, por unidad
    unidad: str = ""
    clave_unidad: str = "H87"
    clave: str = "01010101"  # ClaveProdServ
    iva: D = IVA
    retencion_isr: D = D(0)

    @property
    def importe(self) -> D:
        return _centavos(self.cantidad * self.precio)

    @property
    def trasladado(self) -> D:
        return _centavos(self.importe * self.iva)

    @property
    def retenido(self) -> D:
        return _centavos(self.importe * self.retencion_isr)


@dataclass(frozen=True)
class Abono:
    """Una factura que abona un complemento de pago."""

    factura: "Cfdi"
    saldo_anterior: D
    pagado: D
    parcialidad: int = 1


@dataclass(frozen=True)
class Cfdi:
    """Un CFDI 4.0 inventado, con la forma que lee `cfdi.lector` (no lleva XSD ni sello válido:
    el lector no los revisa; lo que el sello protege lo cubre la consulta de estatus, que aquí es
    el doble `SatEnMemoria`). `tipo`: I factura, E egreso, P complemento de pago."""

    tipo: str
    emisor: tuple  # (RFC, nombre como en el CFDI, régimen fiscal)
    serie: str
    folio: str
    fecha: datetime.datetime  # sin zona, como la escribe el emisor
    conceptos: tuple = ()
    relaciona: tuple = ()  # ((tipo de relación, Cfdi), …)
    abonos: tuple = ()  # solo en un complemento de pago
    fecha_de_pago: datetime.datetime | None = None
    metodo: str = "PPD"

    @property
    def uuid(self) -> str:
        """Como lo guarda la app: en mayúsculas."""
        return str(
            uuid_.uuid5(_ESPACIO_DE_UUIDS, f"{self.emisor[0]}/{self.serie}{self.folio}")
        ).upper()

    @property
    def archivo(self) -> str:
        return f"{self.serie}{self.folio}.xml"

    @property
    def total(self) -> D:
        """El del CFDI: ya resta lo retenido."""
        return sum((c.importe + c.trasladado - c.retenido for c in self.conceptos), D(0))

    def xml(self, receptor: tuple) -> bytes:
        """`receptor`: (RFC, razón social sin régimen societario), el de una empresa de la app."""
        rfc, nombre, regimen = self.emisor
        sello = base64.b64encode(hashlib.sha512(self.uuid.encode()).digest() * 2).decode()
        timbrado = self.fecha + datetime.timedelta(seconds=47)
        relacionados = "".join(
            f'<cfdi:CfdiRelacionados TipoRelacion="{tipo}">'
            f'<cfdi:CfdiRelacionado UUID="{cfdi.uuid}"/></cfdi:CfdiRelacionados>'
            for tipo, cfdi in self.relaciona
        )
        if self.tipo == "P":
            cifras, uso, metodo, impuestos = 'SubTotal="0" Moneda="XXX" Total="0"', "CP01", "", ""
            conceptos = (
                '<cfdi:Concepto ClaveProdServ="84111506" Cantidad="1" ClaveUnidad="ACT" '
                'Descripcion="Pago" ValorUnitario="0" Importe="0" ObjetoImp="01"/>'
            )
            pagos = self._pagos()
        else:
            subtotal = sum((c.importe for c in self.conceptos), D(0))
            trasladado = sum((c.trasladado for c in self.conceptos), D(0))
            retenido = sum((c.retenido for c in self.conceptos), D(0))
            cifras = (
                f'SubTotal="{subtotal:.2f}" Moneda="MXN" '
                f'Total="{subtotal + trasladado - retenido:.2f}"'
            )
            uso = "G02" if self.tipo == "E" else "G01"
            forma = "99" if self.metodo == "PPD" else "03"
            metodo = f'MetodoPago="{self.metodo}" FormaPago="{forma}" '
            conceptos = "".join(self._concepto(c) for c in self.conceptos)
            retenciones = (
                f'<cfdi:Retenciones><cfdi:Retencion Impuesto="001" Importe="{retenido:.2f}"/>'
                "</cfdi:Retenciones>"
                if retenido
                else ""
            )
            impuestos = (
                "<cfdi:Impuestos"
                + (f' TotalImpuestosRetenidos="{retenido:.2f}"' if retenido else "")
                + f' TotalImpuestosTrasladados="{trasladado:.2f}">{retenciones}'
                f'<cfdi:Traslados><cfdi:Traslado Base="{subtotal:.2f}" Impuesto="002" '
                f'TipoFactor="Tasa" TasaOCuota="0.160000" Importe="{trasladado:.2f}"/>'
                "</cfdi:Traslados></cfdi:Impuestos>"
            )
            pagos = ""
        serie = f'Serie="{_attr(self.serie)}" ' if self.serie else ""
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" '
            'xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" '
            'xmlns:pago20="http://www.sat.gob.mx/Pagos20" '
            f'Version="4.0" {serie}Folio="{self.folio}" Fecha="{self.fecha:%Y-%m-%dT%H:%M:%S}" '
            f'{metodo}NoCertificado="00001000000512345678" {cifras} '
            f'TipoDeComprobante="{self.tipo}" Exportacion="01" LugarExpedicion="34000" '
            f'Sello="{sello}">{relacionados}'
            f'<cfdi:Emisor Rfc="{rfc}" Nombre="{_attr(nombre)}" RegimenFiscal="{regimen}"/>'
            f'<cfdi:Receptor Rfc="{receptor[0]}" Nombre="{_attr(receptor[1])}" '
            f'DomicilioFiscalReceptor="34000" RegimenFiscalReceptor="601" UsoCFDI="{uso}"/>'
            f"<cfdi:Conceptos>{conceptos}</cfdi:Conceptos>{impuestos}"
            f"<cfdi:Complemento>{pagos}"
            f'<tfd:TimbreFiscalDigital Version="1.1" UUID="{self.uuid.lower()}" '
            f'FechaTimbrado="{timbrado:%Y-%m-%dT%H:%M:%S}" RfcProvCertif="SPR190613I52" '
            f'SelloCFD="{sello}" NoCertificadoSAT="00001000000509876543" '
            'SelloSAT="Zt8pQw2eRy5uIo1pAs4dFg7hJk0="/>'
            "</cfdi:Complemento></cfdi:Comprobante>"
        ).encode()

    @staticmethod
    def _concepto(c: Concepto) -> str:
        unidad = f'Unidad="{_attr(c.unidad)}" ' if c.unidad else ""
        retencion = (
            f'<cfdi:Retenciones><cfdi:Retencion Base="{c.importe:.2f}" Impuesto="001" '
            f'TipoFactor="Tasa" TasaOCuota="{c.retencion_isr:.6f}" Importe="{c.retenido:.2f}"/>'
            "</cfdi:Retenciones>"
            if c.retenido
            else ""
        )
        return (
            f'<cfdi:Concepto ClaveProdServ="{c.clave}" Cantidad="{c.cantidad.normalize():f}" '
            f'ClaveUnidad="{c.clave_unidad}" {unidad}Descripcion="{_attr(c.descripcion)}" '
            f'ValorUnitario="{c.precio:.2f}" Importe="{c.importe:.2f}" ObjetoImp="02">'
            f'<cfdi:Impuestos><cfdi:Traslados><cfdi:Traslado Base="{c.importe:.2f}" '
            f'Impuesto="002" TipoFactor="Tasa" TasaOCuota="{c.iva:.6f}" '
            f'Importe="{c.trasladado:.2f}"/></cfdi:Traslados>{retencion}</cfdi:Impuestos>'
            "</cfdi:Concepto>"
        )

    def _pagos(self) -> str:
        monto = sum((a.pagado for a in self.abonos), D(0))
        documentos = "".join(
            f'<pago20:DoctoRelacionado IdDocumento="{a.factura.uuid.lower()}" '
            f'Serie="{_attr(a.factura.serie)}" Folio="{a.factura.folio}" MonedaDR="MXN" '
            f'EquivalenciaDR="1" NumParcialidad="{a.parcialidad}" '
            f'ImpSaldoAnt="{a.saldo_anterior:.2f}" ImpPagado="{a.pagado:.2f}" '
            f'ImpSaldoInsoluto="{a.saldo_anterior - a.pagado:.2f}" ObjetoImpDR="01"/>'
            for a in self.abonos
        )
        return (
            f'<pago20:Pagos Version="2.0"><pago20:Totales MontoTotalPagos="{monto:.2f}"/>'
            f'<pago20:Pago FechaPago="{self.fecha_de_pago:%Y-%m-%dT%H:%M:%S}" FormaDePagoP="03" '
            f'MonedaP="MXN" TipoCambioP="1" Monto="{monto:.2f}">{documentos}</pago20:Pago>'
            "</pago20:Pagos>"
        )


def en_zip(cfdis, receptor) -> bytes:
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as zip_:
        for c in cfdis:
            zip_.writestr(c.archivo, c.xml(receptor))
    return salida.getvalue()


# --- fin del armado ---

# Los emisores: (RFC, nombre como en el CFDI 4.0 —sin régimen societario—, régimen fiscal). Los
# cuatro primeros son proveedores de la demo, que hasta ahora no tenían RFC (#447): compras se los
# pone. «Materiales y Agregados La Laguna» es el nombre comercial de una persona física del RESICO:
# en la bandeja sale con el nombre del proveedor y en sus facturas, con el del CFDI.
EMISORES = {
    "Aceros y Cementos del Norte": ("ACN0405128H3", "ACEROS Y CEMENTOS DEL NORTE", "601"),
    "Materiales y Agregados La Laguna": ("AESL7803154N8", "JOSE LUIS ARMENDARIZ SOTO", "626"),
    "Material Eléctrico del Centro": ("MEC1003154K2", "MATERIAL ELECTRICO DEL CENTRO", "601"),
    "Ferretería Industrial Durango": ("FID9507143B6", "FERRETERIA INDUSTRIAL DURANGO", "601"),
}
# Sin registrar: un gruero del RESICO que no es proveedor, y la blockera, que es proveedor sin RFC
# (su alta desde la bandeja le ofrece ponerle el RFC en vez de dar de alta otro).
IBARRA = ("IANR810522KR3", "ROBERTO CARLOS IBARRA NEVAREZ", "626")
BLOCKERA = ("BVG060814JR5", "BLOCKERA DEL VALLE DEL ARBOLEDA", "601")

# (ClaveUnidad, ClaveProdServ) de cada insumo de la demo en sus facturas.
CLAVES_DEL_SAT = {
    "MAT-CEM": ("XBG", "30111601"),
    "MAT-VAR": ("TNE", "30102304"),
    "MAT-ARE": ("MTQ", "11111501"),
    "MAT-GRA": ("MTQ", "11111600"),
    "MAT-CAB": ("XRO", "26121600"),
    "MAT-PVC": ("H87", "40142000"),
}

# El SAT, al revisar la ACN-8790 el 16 de octubre: vigente, con la cancelación pedida por el
# proveedor y sin aceptar todavía.
CANCELACION_EN_PROCESO = Estatus(
    codigo_estatus="S - Comprobante obtenido satisfactoriamente.",
    estado="Vigente",
    es_cancelable="Cancelable con aceptación",
    estatus_cancelacion="En proceso",
    validacion_efos="200",
)


def del_pedido(pedido, *, solo=None, precio=None, cantidades=None, retencion=D(0)):
    """Un concepto por insumo del pedido (sus renglones van por lote: se juntan), con lo que sigue
    pedido o con `cantidades` ({renglón: cantidad}), a su precio o a `precio`."""
    juntos: dict[tuple, D] = {}
    for r in pedido.renglones.select_related("renglon_de_requisicion__insumo").order_by("pk"):
        if solo and r.insumo.clave != solo:
            continue
        cantidad = r.comprometida if cantidades is None else cantidades.get(r.pk, D(0))
        llave = (r.insumo.clave, r.insumo.descripcion, r.unidad, precio or r.precio)
        juntos[llave] = juntos.get(llave, D(0)) + cantidad
    return tuple(
        Concepto(
            descripcion,
            cantidad,
            precio_,
            unidad,
            *CLAVES_DEL_SAT[clave],
            retencion_isr=retencion,
        )
        for (clave, descripcion, unidad, precio_), cantidad in juntos.items()
        if cantidad
    )


def sembrar_facturas(d):
    """Las facturas de proveedores de Inmobiliaria CIMA, de septiembre al 20 de octubre: compras
    pone los RFC; el administrador sube a mano un ZIP de septiembre, genera el token del script y
    el script sube lo demás de noche; compras liga, marca y revisa estatus. Queda una bandeja con
    tres por ligar (una con dos pedidos propuestos, una parcial y una cancelada y sustituida),
    cinco ligadas (una sustituida, con su sustituta ligada sola), una «no es de pedido», un egreso
    que resta de un pedido, un complemento de pago y dos emisores sin registrar. Tres pedidos
    marcan las tres diferencias del cuadre.

    Nada llega al SAT: la consulta de estatus es el doble `SatEnMemoria`. Los XML van al bucket
    por `facturas.subir`, que los guarda con `archivos.guardar` (firmado a la hora de verdad por
    el envoltorio de sembrar_demo)."""
    if Comprobante.objects.exists():
        return
    cima = Empresa.objects.get(clave="CIMA")
    receptor = (cima.rfc, "INMOBILIARIA CIMA")
    prov = {p.nombre: p for p in Proveedor.objects.all()}
    ACN, LAGUNA, MEC, FID = EMISORES.values()

    def pedido(nombre, con=None, sin=None):
        """Por su proveedor y lo que lleva: su folio depende del orden en que se emitió."""
        elegidos = Pedido.objects.filter(
            obra=d.fresnos, proveedor=prov[nombre], numero__isnull=False
        )
        if con:
            elegidos = elegidos.filter(renglones__renglon_de_requisicion__insumo__clave=con)
        if sin:
            elegidos = elegidos.exclude(renglones__renglon_de_requisicion__insumo__clave=sin)
        return elegidos.distinct().get()

    p_cem = pedido("Aceros y Cementos del Norte", con="MAT-VAR")  # CIMA-2: cerrado, pagado a medias
    p_cem2 = pedido("Aceros y Cementos del Norte", sin="MAT-VAR")  # CIMA-5: cerrado, sin pagar
    p_agr = pedido("Materiales y Agregados La Laguna", con="MAT-GRA")  # CIMA-1: cerrado, pagado
    p_are = pedido("Materiales y Agregados La Laguna", sin="MAT-GRA")  # CIMA-4: cerrado, pagado
    p_ele = pedido("Material Eléctrico del Centro")  # CIMA-3: emitido, llegó parte del cable
    dt = datetime.datetime

    # Los CFDI. Las cifras salen de los pedidos; donde el proveedor se equivocó, va el precio suyo.
    ll_20931 = Cfdi(  # 16,704.00 con IVA (= el pedido); retiene 180.01 de ISR: total 16,523.99
        "I", LAGUNA, "LL-", "20931", dt(2026, 9, 5, 12, 10), del_pedido(p_agr, retencion=RESICO)
    )
    nc_214 = Cfdi(  # egreso de 263.90 con IVA que resta de CIMA-1
        "E",
        LAGUNA,
        "NC-",
        "214",
        dt(2026, 9, 8, 9, 40),
        (
            Concepto(
                "Bonificación por grava fuera de granulometría (0.5 m3)",
                D("0.5"),
                D("455"),
                "m3",
                "ACT",
                "84111506",
                retencion_isr=RESICO,
            ),
        ),
        relaciona=(("01", ll_20931),),
        metodo="PUE",
    )
    acn_8812 = Cfdi(  # el cemento de CIMA-2, al precio del pedido: 51,903.04
        "I", ACN, "ACN-", "8812", dt(2026, 9, 5, 16, 40), del_pedido(p_cem, solo="MAT-CEM")
    )
    acn_8813 = Cfdi(  # la varilla a 24,100 la tonelada y no a 23,900: 61,503.20 (510.40 de más)
        "I",
        ACN,
        "ACN-",
        "8813",
        dt(2026, 9, 5, 16, 42),
        del_pedido(p_cem, solo="MAT-VAR", precio=D("24100")),
    )
    pago_cem = pagos_de_compras.de(p_cem)[0]  # el SPEI del 12 de septiembre: la mitad
    al_cemento = min(pago_cem.monto, acn_8812.total)
    cp_301 = Cfdi(  # complemento de ese pago: liquida la 8812 y abona a la 8813
        "P",
        ACN,
        "CP-",
        "301",
        dt(2026, 9, 14, 10, 5),
        abonos=(
            Abono(acn_8812, acn_8812.total, al_cemento),
            Abono(acn_8813, acn_8813.total, pago_cem.monto - al_cemento),
        ),
        fecha_de_pago=dt(2026, 9, 12, 12, 0),
    )
    ll_21377 = Cfdi(  # la arena de CIMA-4: 2,840.84, igual a ese pedido
        "I", LAGUNA, "LL-", "21377", dt(2026, 9, 26, 13, 30), del_pedido(p_are, retencion=RESICO)
    )
    mec_4398 = Cfdi(  # todo CIMA-3, aunque solo llegaron 6 de los 10 rollos: la cancelará
        "I", MEC, "MEC-", "4398", dt(2026, 9, 26, 11, 0), del_pedido(p_ele)
    )
    acn_8790 = Cfdi(  # el cemento de CIMA-5 al precio de otra cotización (251): la sustituirá
        "I", ACN, "ACN-", "8790", dt(2026, 9, 26, 15, 0), del_pedido(p_cem2, precio=D("251"))
    )
    fi_55210 = Cfdi(  # compra de mostrador, sin pedido
        "I",
        FID,
        "FI-",
        "55210",
        dt(2026, 10, 7, 17, 45),
        (
            Concepto(
                'Disco de corte para metal de 4 1/2"', D(20), D("38.50"), "pieza", "H87", "27112700"
            ),
            Concepto("Flexómetro de 8 m", D(6), D("145"), "pieza", "H87", "27111600"),
            Concepto("Cinta de aislar y teflón (kit)", D(10), D("54"), "kit", "KT", "31201500"),
        ),
        metodo="PUE",
    )
    grua = "Renta de grúa con operador para izaje de varilla"
    g_17 = Cfdi(
        "I",
        IBARRA,
        "G-",
        "17",
        dt(2026, 10, 9, 11, 0),
        (Concepto(grua, D(4), D(875), "hora", "HUR", "72141500", retencion_isr=RESICO),),
        metodo="PUE",
    )
    acn_8851 = Cfdi(  # sustituye (04) a la 8790, al precio del pedido: 9,938.88
        "I",
        ACN,
        "ACN-",
        "8851",
        dt(2026, 10, 14, 10, 30),
        del_pedido(p_cem2),
        relaciona=(("04", acn_8790),),
    )
    bv_1290 = Cfdi(  # anticipo del pedido de block, que dirección aún no autoriza
        "I",
        BLOCKERA,
        "BV-",
        "1290",
        dt(2026, 10, 15, 12, 0),
        (
            Concepto(
                "Anticipo del 30 % del pedido de block hueco 15x20x40 (7,200 piezas)",
                D(1),
                D("30024"),
                clave_unidad="ACT",
                clave="84111506",
            ),
        ),
        metodo="PUE",
    )
    mec_4410 = Cfdi(  # sustituye (04) a la 4398 con lo que sí llegó: 13,991.92
        "I",
        MEC,
        "MEC-",
        "4410",
        dt(2026, 10, 19, 10, 0),
        del_pedido(p_ele, cantidades=recepciones.recibido(p_ele)),
        relaciona=(("04", mec_4398),),
    )
    g_21 = Cfdi(
        "I",
        IBARRA,
        "G-",
        "21",
        dt(2026, 10, 17, 13, 0),
        (Concepto(grua, D(6), D(875), "hora", "HUR", "72141500", retencion_isr=RESICO),),
        metodo="PUE",
    )

    def guardado(cfdi):
        return Comprobante.objects.select_related("empresa").get(uuid=cfdi.uuid)

    def subir(cfdis, esperado, *, zip_="", por_el_script=False):
        """Como «Subir facturas» o la entrada del script, a nombre del administrador; revisa qué
        pasó con cada XML (un bucket caído, a mano, sale «rechazada» sin levantar nada)."""
        archivos = (
            [(zip_, en_zip(cfdis, receptor))]
            if zip_
            else [(c.archivo, c.xml(receptor)) for c in cfdis]
        )
        resultados = facturas.subir(d.administrador, archivos, por_el_script=por_el_script)
        assert [r.que_paso for r in resultados] == esperado, [
            (r.archivo, r.que_paso, r.motivo) for r in resultados
        ]
        return resultados

    sat = SatEnMemoria()  # responde «Vigente» a todo, salvo lo que se le pida
    anterior = estatus.usar(sat)
    try:
        # 1 oct, 16:00 · compras pone el RFC a los proveedores que facturan (#447).
        with el_dia(10, 1, 16):
            for nombre, (rfc, _, _) in EMISORES.items():
                p = prov[nombre]
                proveedores.cambiar(d.compras, p, p.nombre, correo=p.correo, rfc=rfc)

        # 2 oct, 10:00 · el administrador sube a mano el ZIP de septiembre.
        septiembre = [ll_20931, nc_214, acn_8812, acn_8813, cp_301, ll_21377, mec_4398, acn_8790]
        with el_dia(10, 2, 10):
            subir(septiembre, [QuePaso.NUEVA] * len(septiembre), zip_="septiembre.zip")

        # 5 oct, 11:00 · compras liga lo de septiembre a sus pedidos.
        with el_dia(10, 5, 11):
            for cfdi, a in (
                (ll_20931, p_agr),
                (acn_8812, p_cem),
                (acn_8813, p_cem),
                (acn_8790, p_cem2),
            ):
                facturas.ligar(d.compras, guardado(cfdi), a)

        # 8 oct, 9:00 · el administrador genera el token del script de descarga.
        with el_dia(10, 8, 9):
            token = token_del_script.generar(d.administrador)

        def por_el_script(cfdis, esperado):
            assert token_del_script.autenticar(token) is not None  # anota «usado por última vez»
            return subir(cfdis, esperado, por_el_script=True)

        # 9 oct, 23:30 · el script sube la de la ferretería y la primera del gruero, sin mostrar.
        with el_dia(10, 9, 23, 30):
            por_el_script([fi_55210, g_17], [QuePaso.NUEVA, QuePaso.SIN_MOSTRAR])

        # 12 oct, 10:15 · compras marca la de la ferretería: no es de pedido.
        with el_dia(10, 12, 10, 15):
            facturas.marcar(d.compras, guardado(fi_55210))

        # 15 oct, 23:30 · el script sube la sustituta de la 8790, que se liga sola a CIMA-5, y el
        # anticipo de la blockera, sin mostrar.
        with el_dia(10, 15, 23, 30):
            nueva, _ = por_el_script([acn_8851, bv_1290], [QuePaso.NUEVA, QuePaso.SIN_MOSTRAR])
            assert nueva.motivo.startswith("Se ligó sola"), nueva.motivo

        # 16 oct, 9:30 · compras pulsa «Revisar estatus en el SAT» en el cuadre de CIMA-5: la 8790
        # sigue vigente, con la cancelación en proceso.
        with el_dia(10, 16, 9, 30):
            sat.responder(acn_8790.uuid, CANCELACION_EN_PROCESO)
            assert facturas.revisar_estatus_del_pedido(p_cem2) == facturas.Revision(2, 2)

        # 19 oct, 23:30 · el script sube la sustituta de la 4398 y la segunda del gruero; el SAT
        # no responde: quedan «sin consultar».
        with el_dia(10, 19, 23, 30):
            sat.caido = True
            por_el_script([mec_4410, g_21], [QuePaso.NUEVA, QuePaso.SIN_MOSTRAR])
            sat.caido = False
            assert guardado(mec_4410).sin_consultar

        # 20 oct, 9:00 · compras pulsa «Revisar estatus» en la 4398, que su sustituta reemplaza:
        # se revisa con su cadena de sustituciones. La 4398 ya está cancelada y la 4410, vigente.
        with el_dia(10, 20, 9):
            sat.responder(mec_4398.uuid, CANCELADO)
            revision = facturas.revisar_estatus_con_su_cadena(guardado(mec_4398))
            assert revision == facturas.RevisionConSuCadena(2, 2, [guardado(mec_4410)]), revision
            assert guardado(mec_4398).cancelado
            assert not guardado(mec_4410).sin_consultar and not guardado(mec_4410).cancelado
    finally:
        estatus.usar(anterior)

    # Lo que las tomas esperan encontrar.
    T = cuadre.TipoDeDiferencia
    assert [x.tipo for x in cuadre.de(p_cem).diferencias] == [
        T.FACTURADO_SOBRE_PEDIDO,
        T.FACTURADO_SOBRE_RECIBIDO,
    ]
    assert [x.tipo for x in cuadre.de(p_agr).diferencias] == [T.PAGADO_SOBRE_FACTURADO]
    assert guardado(acn_8851).pedido == p_cem2 and not cuadre.de(p_cem2).diferencias
    # El administrador las ve todas: la LL-21377 y la MEC-4410; la 4398 ya no cuenta.
    assert bandeja.por_ligar(d.administrador) == 2
    assert [e.rfc for e in bandeja.sin_registrar()] == [IBARRA[0], BLOCKERA[0]]
    assert [p.pedido for p in facturas.propuestos(d.compras, guardado(ll_21377)).pedidos] == [
        p_are,
        p_agr,
    ]

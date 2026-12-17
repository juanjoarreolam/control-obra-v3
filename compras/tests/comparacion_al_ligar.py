"""Los datos del ticket #143 (la tabla de la comparación por línea en «Ligar facturas al pedido»),
sobre `compras.tests.facturas_con_conceptos`.

    caso() -> Caso     # el PE-412 con sus 12 líneas, su ligada BV-1288, sus candidatas y quién mira

Edificadora Cumbre (PE) le pidió a Tubos y Conexiones Vértice (validado), en Los Olmos, el PE-412:
12 líneas sin SKU, de L1 «Tubo PVC sanitario 4 pulg» (16 pza a $392.00) a L12 «Coladera 4"» (10 pz a
$170.00); subtotal $64,912.00. Ligada: BV-1288, 16 tramos (XTU) a $410.00, que no encuentra línea.
Candidatas: BV-1302 (F2, 3 Dic), BV-1303 (F3, 5 Dic), BV-1304 (F4, 6 Dic) y BV-1340 (4 Dic, en USD).
Lo que algunos casos agregan (otras candidatas y otras ligadas) lo arman los métodos de `Caso`.

Marta liga en Los Olmos (compras); Rubén es de contabilidad en Los Olmos (ve el cuadre y los costos,
no edita pedidos); Inés es administradora, sin rol en ninguna obra.
"""

from dataclasses import dataclass

from compras.models import Comprobante, Pedido, SituacionDeLaFactura
from compras.tests.facturas_con_conceptos import (
    PROVEEDOR,
    RFC_DEL_PROVEEDOR,
    Concepto,
    Escenario,
    Linea,
    en_la_app,
)
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.proveedores_validados import proveedor_validado

LINEAS = (
    Linea("Tubo PVC sanitario 4 pulg", "16", "pza", "392.00"),
    Linea("Codo PVC 90° 4 pulg", "40", "pz", "50.00"),
    Linea("Cemento gris 50 kg", "188", "bulto", "230.00"),
    Linea("Alambre recocido", "50", "kg", "36.00"),
    Linea("Pegamento PVC 1 L", "10", "pz", "180.00"),
    Linea('Abrazadera 4"', "10", "pz", "110.00"),
    Linea('Tapón registro 4"', "10", "pz", "120.00"),
    Linea('Reducción 4 a 2"', "10", "pz", "130.00"),
    Linea('Yee 4"', "10", "pz", "140.00"),
    Linea('Tee 4"', "10", "pz", "150.00"),
    Linea('Válvula check 4"', "10", "pz", "160.00"),
    Linea('Coladera 4"', "10", "pz", "170.00"),
)

CODOS_Y_COPLES = Concepto('Codos y coples 4"', "1", "2000.00", "lote")
MATERIAL_VARIOS = Concepto("Material varios", "1", "1800.00", "lote")


@dataclass
class Caso:
    e: Escenario
    pe412: Pedido
    bv1288: Comprobante  # ligada, sin línea
    f2: Comprobante  # BV-1302
    f3: Comprobante  # BV-1303
    f4: Comprobante  # BV-1304
    bv1340: Comprobante  # en USD
    marta: object
    ruben: object
    ines: object

    def bv1306(self) -> Comprobante:
        """Candidata, emitida el 7 Dic: su concepto empata entre L4 y L5."""
        return self.e.factura("BV-1306", MATERIAL_VARIOS, emitida=en_la_app(7))

    def bv1305(self) -> Comprobante:
        """Candidata, emitida el 8 Dic: 50 kg «Alambre recocido» a $36.00, el precio de L4."""
        alambre = Concepto("Alambre recocido", "50", "36.00", "kg", "KGM")
        return self.e.factura("BV-1305", alambre, emitida=en_la_app(8))

    def bv1287(self) -> Comprobante:
        """Ligada: su concepto empata entre L4 y L5 («no se sabe cuánto queda»)."""
        return self._ligada("BV-1287", MATERIAL_VARIOS, dia=2)

    def bv1289(self) -> Comprobante:
        """Ligada: 6 pz «Codo 45° 4"» a $47.00, sin línea."""
        return self._ligada("BV-1289", Concepto('Codo 45° 4"', "6", "47.00", "pz"), dia=2)

    def bv1286(self, codos: str = "39.98") -> Comprobante:
        """Ligada, con tres conceptos por precio: el pegamento de L5, 9 abrazaderas de L6 y
        `codos` codos de L2."""
        return self._ligada(
            "BV-1286",
            Concepto("Pegamento PVC 1 L", "10", "180.00", "pz"),
            Concepto('Abrazadera 4"', "9", "110.00", "pz"),
            Concepto('Codo PVC 90° 4"', codos, "50.00", "pz"),
            dia=2,
        )

    def desligar_la_bv1288(self) -> None:
        Comprobante.objects.filter(pk=self.bv1288.pk).update(
            situacion=SituacionDeLaFactura.POR_LIGAR, pedido=None, decidida_en=None
        )

    def _ligada(self, folio: str, *conceptos: Concepto, dia: int) -> Comprobante:
        factura = self.e.factura(folio, *conceptos, emitida=en_la_app(1))
        return self.e.ligar(factura, self.pe412, el=en_la_app(dia, 12))


def caso() -> Caso:
    e = Escenario()
    pe412 = e.pedido(*LINEAS)
    proveedor_validado(e.empresa, RFC_DEL_PROVEEDOR, PROVEEDOR)
    tramos = Concepto('Tubo PVC 4" tramo', "16", "410.00", "tramo", "XTU")
    bv1288 = e.ligar(e.factura("BV-1288", tramos, emitida=en_la_app(1)), pe412, el=en_la_app(1, 12))
    f2 = e.factura(
        "BV-1302",
        CODOS_Y_COPLES,
        Concepto('Tubo PVC 4"', "10", "392.00", "pza"),
        emitida=en_la_app(3),
    )
    f3 = e.factura(
        "BV-1303",
        CODOS_Y_COPLES,
        Concepto("Flete", "1", "350.00", "servicio", "E48"),
        emitida=en_la_app(5),
    )
    cemento = [
        Concepto("Cemento gris 50 kg", n, "230.00", "bulto") for n in ("50", "50", "50", "38")
    ]
    f4 = e.factura("BV-1304", *cemento, emitida=en_la_app(6))
    codos = Concepto('Codo 90 4"', "40", "3.00", "pz")
    bv1340 = e.factura("BV-1340", codos, emitida=en_la_app(4), moneda="USD")
    ruben = crear_usuario("ruben")
    asignar(ruben, "contabilidad", e.obra)
    return Caso(
        e,
        pe412,
        bv1288,
        f2,
        f3,
        f4,
        bv1340,
        marta=e.compras,
        ruben=ruben,
        ines=crear_administrador("ines"),
    )

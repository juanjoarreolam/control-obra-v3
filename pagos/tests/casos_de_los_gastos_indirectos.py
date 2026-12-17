"""Los datos de los casos de los gastos indirectos y de la bolsa de indirectos (spec #36, #53).

El reloj está en el miércoles 21 oct 2026 a las 10:00, hora de la app. Arboleda está al 6.03 %, con
el total de su bolsa en $3,215.04 (el sintético con lotes, como en
`pagos.tests.test_total_de_la_bolsa_de_indirectos`), y su fecha de corte es el 1 oct. Cumbres
está al 0 %.

| Usuario   | Arboleda                          | Cumbres                   |
|-----------|-----------------------------------|---------------------------|
| C1        | contabilidad                      | contabilidad              |
| C2        | contabilidad                      | control de obra           |
| Dirección | dirección                         | dirección                 |
| V         | «Ver pagos» y ver costos          | «Ver pagos» sin ver costos |
| Compras   | compras                           | —                         |
| W         | «Registrar pagos» sin ver costos  | —                         |

| Gasto                        | Obra     | Fecha  | Monto     | Lo captura |
|------------------------------|----------|--------|-----------|------------|
| Renta de la oficina de obra  | Arboleda | 5 oct  | $1,200.00 | C1         |
| Vigilancia nocturna          | Arboleda | 14 oct | $850.50   | C1         |
| Topografía                   | Cumbres  | 8 oct  | $500.00   | C1         |

`con_la_vigilancia` da los casos sin sus gastos, salvo «Vigilancia nocturna», que deja en Arboleda
$2,364.54 disponibles (spec #92, ticket #95).

Con `con_el_pedido`, Arboleda tiene además el pedido CA-1, de la empresa Robledo a Cemex, por
$1,160.00 (5 bultos de cemento a $200.00 más IVA de 16 %): se emitió el 2 oct, no tiene facturas y
tiene un pago de $1,000.00 del 6 oct.
"""

import datetime
from decimal import Decimal as D

from compras import empresas, pedidos, proveedores, requisiciones
from compras import pagos as de_compras
from compras.models import EstadoDePedido
from compras.tests.utiles import arboleda
from cuentas.acciones import Accion
from obras.models import Obra
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from pagos import gastos_indirectos
from tests.a_la_hora import a_las

HOY = datetime.date(2026, 10, 21)
RENTA = "Renta de la oficina de obra"
VIGILANCIA = "Vigilancia nocturna"
TOPOGRAFIA = "Topografía"


def dia(mes: int, dia: int) -> datetime.date:
    return datetime.date(2026, mes, dia)


def al(obra: Obra, porcentaje: str) -> Obra:
    """La obra con su % de indirectos en `porcentaje`, como lo deja la casa de la obra."""
    Obra.objects.filter(pk=obra.pk).update(porcentaje_de_indirectos=D(porcentaje))
    obra.refresh_from_db()
    return obra


class Gastos:
    """Las obras, los usuarios y los gastos de las tablas de arriba, con el reloj en `HOY` a las
    10:00. Sin `con_gastos`, sin los gastos; con `con_el_pedido`, con CA-1."""

    def __init__(self, time_machine, *, con_gastos: bool = True, con_el_pedido: bool = False):
        self.time_machine = time_machine
        a_las(time_machine, HOY)
        self.admin = crear_administrador()
        self.g = arboleda(obra="Arboleda")
        self.arboleda = al(self.g.obra, "6.03")
        self.cumbres = crear_obra("Cumbres")
        self._usuarios()
        if con_el_pedido:
            self._pedido()
        if con_gastos:
            self.renta = self.capturar(self.c1, self.arboleda, RENTA, dia(10, 5), "1200.00")
            self.vigilancia = self.capturar(
                self.c1, self.arboleda, VIGILANCIA, dia(10, 14), "850.50"
            )
            self.topografia = self.capturar(self.c1, self.cumbres, TOPOGRAFIA, dia(10, 8), "500.00")

    def _usuarios(self) -> None:
        self.c1 = crear_usuario("c1")
        self.c2 = crear_usuario("c2")
        self.direccion = self.g.direccion
        for obra in (self.arboleda, self.cumbres):
            asignar(self.c1, "contabilidad", obra)
        asignar(self.c2, "contabilidad", self.arboleda)
        asignar(self.c2, "control-de-obra", self.cumbres)
        asignar(self.direccion, "direccion", self.cumbres)
        self.v = con_rol(
            self.admin, crear_usuario("v"), self.arboleda, Accion.VER_PAGOS, Accion.VER_COSTOS
        )
        con_rol(self.admin, self.v, self.cumbres, Accion.VER_PAGOS)
        self.compras = self.g.compras
        self.w = con_rol(self.admin, crear_usuario("w"), self.arboleda, Accion.REGISTRAR_PAGOS)

    def _pedido(self) -> None:
        """CA-1, emitido el 2 oct, con su pago de $1,000.00 del 6 oct, registrado hoy."""
        a_las(self.time_machine, dia(10, 2))
        self.robledo = empresas.dar_de_alta(
            self.admin, "Constructora Robledo", clave="CA", rfc="CRO010101AB1"
        )
        self.cemex = proveedores.dar_de_alta(self.admin, "Cemex", rfc="CEM010101AB1")
        g = self.g
        requisicion = requisiciones.crear(g.residente, g.obra)
        requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D(5), motivo="Prueba")
        requisiciones.enviar(g.residente, requisicion)
        self.ca1 = pedidos.crear(
            g.compras,
            g.obra,
            self.cemex,
            self.robledo,
            [pedidos.Renglon(requisicion.renglones.get(), D(5), D("200"))],
        )
        assert (self.ca1.estado, self.ca1.folio) == (EstadoDePedido.EMITIDO, "CA-1")
        a_las(self.time_machine, HOY)
        de_compras.registrar(
            self.c1, self.ca1, fecha=dia(10, 6), monto=D("1000.00"), referencia="SPEI"
        )

    def capturar(self, quien, obra: Obra, concepto: str, fecha: datetime.date, monto: str):
        return gastos_indirectos.capturar(quien, obra, concepto, fecha, D(monto))


def con_la_vigilancia(time_machine) -> Gastos:
    """Los casos sin sus gastos, salvo «Vigilancia nocturna» del 14 oct por $850.50, capturada
    por C1 en Arboleda."""
    casos = Gastos(time_machine, con_gastos=False)
    casos.vigilancia = casos.capturar(casos.c1, casos.arboleda, VIGILANCIA, dia(10, 14), "850.50")
    return casos

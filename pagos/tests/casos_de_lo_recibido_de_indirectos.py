"""Los datos de los casos de lo recibido de indirectos y del aviso de rebase (spec #36, #55).

Arboleda está al 6.03 %, con el total de su bolsa de indirectos en $3,215.04 (el sintético con
lotes, como en `pagos.tests.test_total_de_la_bolsa_de_indirectos`). Tiene la renta ($1,200.00, del
5 oct) y la vigilancia ($850.50, del 14 oct), capturadas por C1: lo cargado empieza en $2,050.50 y
lo disponible en $1,164.54. Cumbres tiene el sintético como vivienda y está al 0 %.

Los pedidos a Cemex, de Constructora Robledo (folios CA-n), emitidos el 15 oct:

| Pedido | Lleva                                                         | Subtotal  | Con IVA   |
|--------|---------------------------------------------------------------|-----------|-----------|
| CA-1   | B-1, guantes, 12 par a $10.00, de la bolsa de la obra;        | $3,320.00 | $3,851.20 |
|        | B-2, garrafones, 20 pza a $35.00, y B-3, tóner, 2 pza a        |           |           |
|        | $1,250.00, de la bolsa de indirectos                          |           |           |
| CA-2   | 10 bultos de cemento de una requisición, a $200.00            | $2,000.00 | $2,320.00 |

| Usuario  | Arboleda                                  | Cumbres      |
|----------|-------------------------------------------|--------------|
| D        | dirección                                 | dirección    |
| C1, C2   | contabilidad                              | contabilidad |
| Compras  | compras                                   | —            |
| A        | almacenista                               | —            |
| U        | «Ver pedidos» y «Autorizar pedidos», sin «Ver reportes» | —  |
| D2       | —                                         | dirección    |

Arboleda trae además, de `compras.tests.utiles.arboleda`, un residente (pide los artículos) y
control de obra. Sin `con_lo_del_20_oct`, el reloj queda en el 15 oct; con él, A recibe el 20 oct
10 garrafones y los 12 guantes de CA-1, y el reloj queda en `HOY`, el 21 oct a las 10:00.
"""

from decimal import Decimal as D

import archivos
from compras import bolsa, cotizaciones, empresas, pedidos, proveedores, recepciones, requisiciones
from compras.cotizaciones import Precio
from compras.models import ArticuloDeLaBolsa, BolsaDelArticulo, EstadoDePedido, Pedido, Recepcion
from compras.tests.utiles import arboleda
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from pagos import gastos_indirectos
from pagos.tests.casos_de_los_gastos_indirectos import HOY, RENTA, VIGILANCIA, al, dia
from presupuesto.tests.utiles import publicar_sintetico
from tests.a_la_hora import a_las

FOTO = b"\xff\xd8\xff remision de cemex"


class Recibidos:
    """Las obras, los usuarios, los gastos y los pedidos de las tablas de arriba.
    `archivos_en_memoria` es la fixture del bucket: cada recepción sube su foto."""

    def __init__(self, time_machine, archivos_en_memoria, *, con_lo_del_20_oct: bool = True):
        self.time_machine = time_machine
        self.bucket = archivos_en_memoria
        a_las(time_machine, dia(10, 15))
        self.admin = crear_administrador()
        self.g = arboleda(obra="Arboleda")
        self.arboleda = al(self.g.obra, "6.03")
        self.cumbres = crear_obra("Cumbres")
        publicar_sintetico(self.cumbres, nivel_de_lotificacion=2)
        self._usuarios()
        self.renta = self.capturar(self.c1, self.arboleda, RENTA, dia(10, 5), "1200.00")
        self.vigilancia = self.capturar(self.c1, self.arboleda, VIGILANCIA, dia(10, 14), "850.50")
        self._pedidos()
        if con_lo_del_20_oct:
            a_las(time_machine, dia(10, 20))
            self.recibir(self.ca1, {self.b2: "10", self.b1: "12"})
            a_las(time_machine, HOY)

    def _usuarios(self) -> None:
        self.d = self.g.direccion
        self.c1 = crear_usuario("c1")
        self.c2 = crear_usuario("c2")
        self.compras = self.g.compras
        self.a = crear_usuario("a")
        self.d2 = crear_usuario("d2")
        for obra in (self.arboleda, self.cumbres):
            asignar(self.c1, "contabilidad", obra)
            asignar(self.c2, "contabilidad", obra)
        asignar(self.d, "direccion", self.cumbres)
        asignar(self.a, "almacenista", self.arboleda)
        asignar(self.d2, "direccion", self.cumbres)
        self.u = con_rol(
            self.admin,
            crear_usuario("u"),
            self.arboleda,
            Accion.VER_PEDIDOS,
            Accion.AUTORIZAR_PEDIDOS,
        )

    def _pedidos(self) -> None:
        g = self.g
        self.robledo = empresas.dar_de_alta(
            self.admin, "Constructora Robledo", clave="CA", rfc="CRO010101AB1"
        )
        self.cemex = proveedores.dar_de_alta(self.admin, "Cemex", rfc="CEM010101AB1")
        self.b1 = self._pedir("Guantes de carnaza", "par", "12", BolsaDelArticulo.OBRA)
        self.b2 = self._pedir("Garrafones de agua", "pza", "20", BolsaDelArticulo.INDIRECTOS)
        self.b3 = self._pedir("Tóner para impresora", "pza", "2", BolsaDelArticulo.INDIRECTOS)
        requisicion = requisiciones.crear(g.residente, g.obra)
        requisiciones.agregar(
            requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D(10), motivo="Prueba"
        )
        requisiciones.enviar(g.residente, requisicion)
        cotizaciones.capturar(
            g.compras,
            g.obra,
            self.cemex,
            [
                Precio(g.insumo("MAT-CEM"), D("200")),
                Precio(self.b1, D("10")),
                Precio(self.b2, D("35")),
                Precio(self.b3, D("1250")),
            ],
        )
        articulos = (self.b1, self.b2, self.b3)
        propuesta = pedidos.propuesta(g.obra, self.cemex)
        self.ca1 = self._pedido([r for r in propuesta if r.fila in articulos])
        self.ca2 = self._pedido(pedidos.propuesta(g.obra, self.cemex))
        assert [(p.folio, p.estado) for p in (self.ca1, self.ca2)] == [
            ("CA-1", EstadoDePedido.EMITIDO),
            ("CA-2", EstadoDePedido.EMITIDO),
        ]

    def _pedir(self, descripcion: str, unidad: str, cantidad: str, de: str) -> ArticuloDeLaBolsa:
        return bolsa.pedir(
            self.g.residente, self.g.obra, descripcion, unidad, D(cantidad), bolsa=de
        )

    def _pedido(self, renglones) -> Pedido:
        return pedidos.crear(self.g.compras, self.g.obra, self.cemex, self.robledo, renglones)

    def recibir(self, pedido: Pedido, cantidades: dict | None = None) -> Recepcion:
        """A recibe de `pedido` lo de cada artículo de `cantidades` ({artículo: cantidad}); sin
        ellas, todo el pedido."""
        if cantidades is None:
            llegaron = {r: r.cantidad for r in pedido.renglones.all()}
        else:
            llegaron = {
                pedido.renglones.get(articulo=articulo): D(cantidad)
                for articulo, cantidad in cantidades.items()
            }
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
        self.bucket.subir(subida.url, FOTO, subida.cabeceras)
        return recepciones.recibir(self.a, pedido, llegaron, ficha_de_la_foto=subida.ficha)

    def capturar(self, quien, obra, concepto: str, fecha, monto: str):
        return gastos_indirectos.capturar(quien, obra, concepto, fecha, D(monto))

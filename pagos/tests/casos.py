"""Los datos de los casos de lo por pagar en Pagos (#41): dos obras y cinco empresas.

| Obra     | Pedido | Empresa | Lo que tiene                                                  |
|----------|--------|---------|---------------------------------------------------------------|
| Arboleda | CA-1   | Robledo | Pedido de $11,600.00; F1, del 5 oct, $4,640.00 que retiene    |
|          |        |         | ISR $50.00; F2, del 20 oct, $3,480.00 que retiene ISR $37.50; |
|          |        |         | un pago de $6,000.00: F1 pagada, F2 en $2,032.50, por         |
|          |        |         | facturar $3,480.00                                            |
| Arboleda | CA-5   | Robledo | Pedido de $2,320.00 pagado completo y cerrado con un faltante |
|          |        |         | de $1,160.00: $1,160.00 a favor                               |
| Arboleda | CI-2   | CIMA    | Pedido de $1,740.00 con su factura G1, del 15 oct, por        |
|          |        |         | $1,740.00, sin pagos; nada por facturar                       |
| Arboleda | CS-1   | Sierra  | Pedido de $580.00 con su factura S1 por $580.00, pagada       |
|          |        |         | completa                                                      |
| Arboleda | CA-7   | Robledo | Cancelado, con un pago de $500.00                             |
| Arboleda | CA-8   | Robledo | Por autorizar ($58,000.00, sobre el umbral), sin folio        |
| Cumbres  | CI-1   | CIMA    | Pedido de $2,320.00, sin facturas ni pagos                    |
| Cumbres  | CN-1   | Norte   | Pedido de $580.00, sin facturas ni pagos                      |

La empresa Valle no tiene nada en ninguna obra. CA-2, CA-3, CA-4 y CA-6 se crean y se cancelan
sin pagos, para que cada pedido lleve el folio de los casos: no deben nada ni tienen nada a favor.

Todos los pedidos son a Materiales del Bosque (el emisor de los XML de `compras.tests.cfdis`), de
un solo renglón de cemento con IVA de 16 %, y se emiten al crearse (bajo el umbral de la obra).
Cada factura va a nombre de la empresa de su pedido (su RFC receptor) y se liga a él.

Quién ve qué: contabilidad y dirección, con su rol de serie en las dos obras; «repartido», con
«Ver pagos» en las dos y ver costos solo en Arboleda; «registra», con solo «Registrar pagos» y ver
costos en Arboleda; y «ve-pedidos», con «Ver pedidos» y ver costos en las dos, sin «Ver pagos» ni
«Registrar pagos».
"""

import datetime
from decimal import Decimal as D

import archivos
from compras import empresas, facturas, pagos, pedidos, proveedores, recepciones, requisiciones
from compras.models import Comprobante, EstadoDePedido, Pedido, SituacionDeLaFactura
from compras.tests.cfdis import EMISOR, RECEPTOR, factura_por
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, arboleda
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario
from tests.proveedores_validados import proveedor_validado

# El día de la consulta: después de las facturas y de los pagos.
HOY = datetime.date(2026, 11, 4)
# El día de los pagos: ya pasó, y es después de las facturas.
DIA_DE_PAGO = datetime.date(2026, 10, 30)
_CON_IVA = D("1.16")
_FOTO = b"\xff\xd8\xff remision"


class Casos:
    """Las obras Arboleda y Cumbres con los pedidos, las facturas y los pagos de la tabla de
    arriba, y los usuarios de los casos. Los XML y las fotos van al bucket en memoria
    (`archivos_en_memoria`)."""

    def __init__(self, archivos_en_memoria):
        self.archivos = archivos_en_memoria
        self.admin = crear_administrador()
        self.g = arboleda(obra="Arboleda")
        self.gc = arboleda(obra="Cumbres", sufijo="-cumbres")
        self.arboleda, self.cumbres = self.g.obra, self.gc.obra
        self.robledo = empresas.dar_de_alta(
            self.admin, "Constructora Robledo", clave="CA", rfc=RECEPTOR
        )
        self.cima = empresas.dar_de_alta(self.admin, "Grupo CIMA", clave="CI", rfc="GCI010101AB1")
        self.sierra = empresas.dar_de_alta(
            self.admin, "Constructora Sierra", clave="CS", rfc="CSI010101AB1"
        )
        self.norte = empresas.dar_de_alta(
            self.admin, "Desarrollos Norte", clave="CN", rfc="DNO010101AB1"
        )
        self.valle = empresas.dar_de_alta(
            self.admin, "Inmobiliaria Valle", clave="VA", rfc="IVA010101AB1"
        )
        self.proveedor = proveedores.dar_de_alta(self.admin, "Materiales del Bosque", rfc=EMISOR)
        self._usuarios()
        self._pedidos()

    def _usuarios(self) -> None:
        self.contabilidad = crear_usuario("contabilidad")
        self.direccion = crear_usuario("direccion-de-las-dos")
        for obra in (self.arboleda, self.cumbres):
            asignar(self.contabilidad, "contabilidad", obra)
            asignar(self.direccion, "direccion", obra)
        self.repartido = con_rol(self.admin, crear_usuario("repartido"), None, Accion.VER_PAGOS)
        con_rol(self.admin, self.repartido, self.arboleda, Accion.VER_COSTOS)
        self.registra = con_rol(
            self.admin,
            crear_usuario("registra"),
            self.arboleda,
            Accion.REGISTRAR_PAGOS,
            Accion.VER_COSTOS,
        )
        self.ve_pedidos = con_rol(
            self.admin, crear_usuario("ve-pedidos"), None, Accion.VER_PEDIDOS, Accion.VER_COSTOS
        )
        self.almacenista = crear_usuario("almacenista")
        asignar(self.almacenista, "almacenista", self.arboleda)

    def _pedidos(self) -> None:
        g, gc = self.g, self.gc
        # Cumbres, primero: CI-1 antes que CI-2.
        self.ci1 = self._pedido(gc, self.cima, 1, "2320.00")
        self.cn1 = self._pedido(gc, self.norte, 1, "580.00")

        self.ca1 = self._pedido(g, self.robledo, 1, "11600.00")
        self.f1 = self._factura(
            self.ca1, "F", 1, 1, "4640.00", retenido="50.00", fecha="2026-10-05T12:00:00"
        )
        self.f2 = self._factura(
            self.ca1, "F", 2, 2, "3480.00", retenido="37.50", fecha="2026-10-20T12:00:00"
        )
        self._pagar(self.ca1, "6000.00")

        self.ca5 = self._pedido(g, self.robledo, 5, "2320.00", bultos=2)
        self._pagar(self.ca5, "2320.00")
        self._cerrar_con_faltante(self.ca5, bultos=1)

        self.ca7 = self._pedido(g, self.robledo, 7, "1160.00")
        self._pagar(self.ca7, "500.00")
        pedidos.cancelar(g.compras, self.ca7, "Ya no se necesita")
        self.ca7.refresh_from_db()

        self.ci2 = self._pedido(g, self.cima, 2, "1740.00")
        self.g1 = self._factura(self.ci2, "G", 1, 3, "1740.00", fecha="2026-10-15T12:00:00")

        self.cs1 = self._pedido(g, self.sierra, 1, "580.00")
        self.s1 = self._factura(self.cs1, "S", 1, 4, "580.00", fecha="2026-10-10T12:00:00")
        self._pagar(self.cs1, "580.00")

        # Al final: un pedido al mismo proveedor en la misma obra se mide junto con los de los
        # últimos 7 días (ADR 0036), y los de arriba se emiten al crearse.
        self.ca8 = self._por_autorizar(g, self.robledo, "58000.00")

    def _pedido(self, g, empresa, folio: int, con_iva: str, *, bultos: int = 1) -> Pedido:
        """El pedido `<clave>-<folio>` de `con_iva` en la obra de `g`, emitido: antes crea y
        cancela los de en medio."""
        while (ultimo := _ultimo_folio(empresa)) < folio - 1:
            de_en_medio = self._crear(g, empresa, "1.16", 1)
            pedidos.cancelar(g.compras, de_en_medio, "Folio de en medio")
            assert de_en_medio.numero == ultimo + 1
        pedido = self._crear(g, empresa, con_iva, bultos)
        assert (pedido.estado, pedido.folio) == (
            EstadoDePedido.EMITIDO,
            f"{empresa.clave}-{folio}",
        )
        return pedido

    def _por_autorizar(self, g, empresa, con_iva: str) -> Pedido:
        pedido = self._crear(g, empresa, con_iva, 1, motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION)
        assert (pedido.estado, pedido.numero) == (EstadoDePedido.POR_AUTORIZAR, None)
        return pedido

    def _crear(self, g, empresa, con_iva: str, bultos: int, **opciones) -> Pedido:
        """`bultos` de cemento que suman `con_iva` con IVA de 16 %."""
        requisicion = requisiciones.crear(g.residente, g.obra)
        cemento = g.insumo("MAT-CEM")
        requisiciones.agregar(requisicion, [g.muros(1)], cemento, D(bultos), motivo="Prueba")
        requisiciones.enviar(g.residente, requisicion)
        precio = D(con_iva) / _CON_IVA / bultos
        return pedidos.crear(
            g.compras,
            g.obra,
            self.proveedor,
            empresa,
            [pedidos.Renglon(requisicion.renglones.get(), D(bultos), precio)],
            **opciones,
        )

    def _factura(
        self,
        pedido: Pedido,
        serie: str,
        folio: int,
        numero: int,
        con_iva: str,
        *,
        retenido: str = "0.00",
        fecha: str,
    ) -> Comprobante:
        """Sube la factura `<serie><folio>` de `con_iva` (su importe con IVA de 16 %), con lo
        retenido, a nombre de la empresa del pedido, y la liga a él. `numero` le da un UUID
        propio (`compras.tests.cfdis.factura_por`)."""
        subtotal = D(con_iva) / _CON_IVA
        xml = factura_por(
            numero,
            f"{subtotal:.2f}",
            f"{D(con_iva) - subtotal:.2f}",
            retenido=retenido,
            fecha=fecha,
        )
        for antes, despues in (
            (f'Folio="{numero}"', f'Folio="{folio}"'),
            ('Serie="A"', f'Serie="{serie}"'),
            (f'Rfc="{RECEPTOR}"', f'Rfc="{pedido.empresa.rfc}"'),
        ):
            assert antes.encode() in xml, antes
            xml = xml.replace(antes.encode(), despues.encode())
        # Materiales del Bosque, validado; con `pedido`, su empresa ya le emitió uno.
        proveedor_validado(pedido.empresa, EMISOR, quien=self.admin)
        (subida,) = facturas.subir(self.admin, [(f"{serie}{folio}.xml", xml)])
        assert subida.que_paso == facturas.QuePaso.NUEVA, subida
        factura = subida.comprobante
        factura.refresh_from_db()
        if factura.situacion != SituacionDeLaFactura.LIGADA:
            compras = self.g.compras if pedido.obra == self.arboleda else self.gc.compras
            facturas.ligar(compras, factura, pedido)
            factura.refresh_from_db()
        assert (factura.pedido, factura.folio_mostrado) == (pedido, f"{serie}{folio}")
        return factura

    def _pagar(self, pedido: Pedido, monto: str) -> None:
        pagos.registrar(
            self.contabilidad, pedido, fecha=DIA_DE_PAGO, monto=D(monto), referencia="SPEI"
        )

    def _cerrar_con_faltante(self, pedido: Pedido, *, bultos: int) -> None:
        """Recibe todo menos `bultos` y cierra el pedido con ese faltante."""
        (renglon,) = pedido.renglones.all()
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(_FOTO))
        self.archivos.subir(subida.url, _FOTO, subida.cabeceras)
        recepciones.recibir(
            self.almacenista,
            pedido,
            {renglon: renglon.cantidad - bultos},
            ficha_de_la_foto=subida.ficha,
        )
        recepciones.cerrar_con_faltante(self.g.compras, pedido, "El proveedor ya no tiene")
        pedido.refresh_from_db()


def _ultimo_folio(empresa) -> int:
    return max(
        Pedido.objects.filter(empresa=empresa, numero__isnull=False).values_list(
            "numero", flat=True
        ),
        default=0,
    )

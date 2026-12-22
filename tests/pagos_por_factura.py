"""Los datos comunes de los casos de la spec #172 («El pago nombra sus facturas»), y una
transferencia armada directo en la base. Vive en la raíz de las pruebas porque los usan las
pruebas de varias apps (compras, pagos, reportes), y ninguna importa los ayudantes de pruebas de
otra.

    DatosComunes(archivos_en_memoria)   # los de abajo; c["PE-10"], c["F-101"]
    transferencia(quien, *renglones, fecha, referencia="SPEI", folio_de_factura="")
        -> Transferencia   # cada renglón (documento, monto): un pedido o una factura
    en_el_sat(factura)    # el SAT la reporta cancelada

Y lo que las pruebas de esta spec leen de la lectura de lo por pagar y de «Registrar pago»:

    saldos_de(pedido)     # {"F-101": 6000, "por facturar": 9940, "a favor": 0}
    saldos_en(lectura)    # los mismos, de una lectura ya hecha
    deben(c)              # qué pedidos de Encinal deben, en la lectura y en la base
    documentos_en_registrar_pago(html)  # {clave: (marcado, monto con que llega)}
    marcados_en_registrar_pago(html)    # {clave: monto con que llega}, solo los marcados

Y para los casos que piden algo más que los datos comunes (de Encinal a Materiales del Bajío):

    c.otra_factura(folio, con_iva, dia=, ligada_a=None, moneda="MXN", sustituye=None)
        -> Comprobante     # F-<folio>: por ligar, o ligada a ese pedido; o la que sustituye a otra
                           # (el folio puede llevar letras: «201B»)
    c.egreso(folio, total, *acredita, dia=) -> Comprobante   # el que acredita esas facturas
    c.por_autorizar(g)  -> Pedido   # uno sobre el umbral de la obra de `g`, sin folio

Los datos (los nombres son inventados):

| Empresa                | Clave | Proveedores validados                    |
|------------------------|-------|------------------------------------------|
| Constructora Encinal   | PE    | Materiales del Bajío, Aceros del Norte   |
| Inmobiliaria Roble     | IR    | Materiales del Bajío                     |

| Pedido | Obra       | De → a          | Total      | Crédito | Facturas      | Por facturar |
|--------|------------|-----------------|------------|---------|---------------|--------------|
| PE-10  | Torre Arce | Encinal → Bajío | $20,000.00 | 30 días | F-101, F-102  | $9,940.00    |
| PE-11  | Bosque Sur | Encinal → Bajío | $8,000.00  | contado | F-201         | $5,000.00    |
| PE-12  | Bosque Sur | Encinal → Bajío | $2,500.00  | contado | ninguna       | $2,500.00    |
| PE-15  | Torre Arce | Encinal → Bajío | $3,000.00  | contado | F-501         | nada         |
| IR-5   | Torre Arce | Roble → Bajío   | $1,000.00  | contado | F-301         | nada         |
| PE-13  | Torre Arce | Encinal → Acero | $700.00    | contado | F-401         | nada         |

| Factura | Fecha       | Importe con IVA | Retención | Total     | Vence       |
|---------|-------------|-----------------|-----------|-----------|-------------|
| F-101   | 1 Dic 2026  | $6,000.00       | —         | $6,000.00 | 31 Dic 2026 |
| F-102   | 5 Dic 2026  | $4,060.00       | $60.00    | $4,000.00 | 4 Ene 2027  |
| F-201   | 3 Dic 2026  | $3,000.00       | —         | $3,000.00 | 3 Dic 2026  |
| F-501   | 2 Dic 2026  | $3,000.00       | —         | $3,000.00 | 2 Dic 2026  |
| F-301   | 1 Dic 2026  | $1,000.00       | —         | $1,000.00 | 1 Dic 2026  |
| F-401   | 1 Dic 2026  | $700.00         | —         | $700.00   | 1 Dic 2026  |

Los pedidos van emitidos y sin pagos, de un bulto de cemento cada uno al precio que da su total
con IVA de 16 % (`pedidos.crear`, bajo el umbral de la obra). Su folio se le pone directo en la
base después de emitirlo, sin crear los de en medio, y los 30 días de crédito de PE-10 también
(los demás quedan de contado, cero). Las facturas se suben con su XML (`compras.tests.cfdis`) a
nombre de la empresa de su pedido, de su proveedor, y Tomás las liga.

Quién es quién:

- Rosa registra pagos y ve costos en las dos obras (contabilidad de serie en cada una).
- Lupe registra pagos y ve costos solo en Torre Arce (contabilidad de serie ahí).
- Beto registra pagos en Torre Arce sin ver costos (un rol con «Ver pagos» y «Registrar pagos»).
- Tomás liga facturas en las dos obras y no registra pagos (compras de serie en cada una).
"""

import datetime
import re
from decimal import Decimal as D
from html import unescape

from django.utils import timezone

from cfdi.estatus import CANCELADO
from compras import empresas, facturas, pedidos, por_pagar, proveedores, requisiciones
from compras.models import (
    Comprobante,
    EstadoDePedido,
    Pedido,
    Proveedor,
    RenglonDeTransferencia,
    SituacionDeLaFactura,
    Transferencia,
)
from compras.tests.cfdis import EMISOR, OTRO_EMISOR, RECEPTOR, egreso_por, factura_por
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, arboleda
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario
from tests.elementos import elementos
from tests.proveedores_validados import proveedor_validado

ROBLE_RFC = "IRO010101AB1"
_CON_IVA = D("1.16")
_CENTAVO = D("0.01")


def transferencia(
    quien, *renglones, fecha: datetime.date, referencia: str = "SPEI", folio_de_factura: str = ""
) -> Transferencia:
    """Una transferencia guardada directo en la base, sin pasar por `compras.pagos` (sin tope ni
    permisos: lo que la base deja guardar), con un renglón por cada `(documento, monto)`: un
    `Pedido` es un pago sin factura de ese pedido; un `Comprobante`, el que nombra esa factura.
    Su monto es la suma de los renglones; su empresa y su proveedor, los del primer documento (los
    de la factura: su receptor y su emisor). `folio_de_factura` va en los renglones sin factura,
    como el texto de los pagos de antes."""
    primero = renglones[0][0]
    if isinstance(primero, Pedido):
        empresa, proveedor = primero.empresa, primero.proveedor
    else:
        empresa, proveedor = primero.empresa, Proveedor.objects.get(rfc=primero.rfc_emisor)
    hecha = Transferencia.objects.create(
        empresa=empresa,
        proveedor=proveedor,
        fecha=fecha,
        monto=sum((D(monto) for _, monto in renglones), D(0)),
        referencia=referencia,
        registrado_por=quien,
    )
    for documento, monto in renglones:
        de_pedido = isinstance(documento, Pedido)
        RenglonDeTransferencia.objects.create(
            transferencia=hecha,
            pedido=documento if de_pedido else None,
            factura=None if de_pedido else documento,
            monto=D(monto),
            folio_de_factura=folio_de_factura if de_pedido else "",
        )
    return hecha


def en_el_sat(factura: Comprobante, estado: str = CANCELADO) -> None:
    """El SAT reporta así a `factura`, ya consultada: cancelada, si no se dice otra cosa."""
    Comprobante.objects.filter(pk=factura.pk).update(estado=estado, consultado_en=timezone.now())


def saldos_de(pedido: Pedido) -> dict[str, D]:
    """El saldo de cada documento del pedido, por el folio de su factura («por facturar» el de lo
    por facturar), y lo a favor, en la lectura de lo por pagar (`por_pagar.de`)."""
    return saldos_en(por_pagar.de(pedido))


def saldos_en(lectura: por_pagar.PorPagar) -> dict[str, D]:
    """`saldos_de`, de una lectura ya hecha."""
    suyos = {
        d.factura.folio_mostrado if d.factura else "por facturar": d.saldo
        for d in lectura.documentos
    }
    return {**suyos, "a favor": lectura.a_favor}


def deben(c: "DatosComunes") -> tuple[dict[str, D], set[str], dict[str, D]]:
    """De los pedidos de Encinal, por su folio: lo por pagar de cada uno en su lectura, los que la
    base cuenta como deudores (`por_pagar.con_saldo`) y lo por pagar de los que deben
    (`por_pagar.de_los_que_deben`)."""
    suyos = Pedido.objects.filter(empresa=c.encinal)
    lecturas = {p.folio: por_pagar.de(p).por_pagar for p in suyos}
    con_saldo = {p.folio for p in por_pagar.con_saldo(suyos)}
    de_los_que_deben = {
        lectura.pedido.folio: lectura.por_pagar
        for lectura in por_pagar.de_los_que_deben(suyos).values()
    }
    return lecturas, con_saldo, de_los_que_deben


def documentos_en_registrar_pago(html: str) -> dict[str, tuple[bool, str]]:
    """Cada documento de la lista de «Registrar pago» que hoy se puede pagar, por su clave
    (`pagos.registrar_pago.clave`) y en su orden: si llega marcado y con qué monto (vacío si
    ninguno). El que espera autorización sale en la lista sin casilla ni campo: aquí no va."""
    hallados = {}
    for renglon in elementos(html, "[data-documento]"):
        clave = re.search(r'data-documento="([^"]*)"', renglon)[1]
        if not (casillas := re.findall(r'<input[^>]*name="documento"[^>]*>', renglon)):
            continue
        (casilla,) = casillas
        campo = re.search(r'<input[^>]*name="monto-[^"]*"[^>]*>', renglon)[0]
        monto = re.search(r'value="([^"]*)"', campo)
        hallados[clave] = (" checked" in casilla, unescape(monto[1]) if monto else "")
    return hallados


def marcados_en_registrar_pago(html: str) -> dict[str, str]:
    """Los documentos que «Registrar pago» trae marcados, por su clave, con el monto con que
    llega cada uno (vacío si ninguno)."""
    documentos = documentos_en_registrar_pago(html)
    return {clave: monto for clave, (marcado, monto) in documentos.items() if marcado}


class DatosComunes:
    """Los datos de arriba. Los pedidos y las facturas, por su folio: `c["PE-10"]`,
    `c["F-101"]` (también en `c.pedidos` y `c.facturas`). Los XML van al bucket en memoria
    (`archivos_en_memoria`)."""

    def __init__(self, archivos_en_memoria):
        self.archivos = archivos_en_memoria
        self.admin = crear_administrador()
        self.g_torre = arboleda(obra="Torre Arce")
        self.g_bosque = arboleda(obra="Bosque Sur", sufijo="-bosque")
        self.torre_arce, self.bosque_sur = self.g_torre.obra, self.g_bosque.obra
        self.encinal = empresas.dar_de_alta(
            self.admin, "Constructora Encinal", clave="PE", rfc=RECEPTOR
        )
        self.roble = empresas.dar_de_alta(
            self.admin, "Inmobiliaria Roble", clave="IR", rfc=ROBLE_RFC
        )
        self.bajio = proveedores.dar_de_alta(self.admin, "Materiales del Bajío", rfc=EMISOR)
        self.aceros = proveedores.dar_de_alta(self.admin, "Aceros del Norte", rfc=OTRO_EMISOR)
        self._usuarios()
        self.pedidos: dict[str, Pedido] = {}
        self.facturas: dict[str, Comprobante] = {}
        self._pedidos()
        self._facturas()

    def __getitem__(self, folio: str):
        return self.pedidos.get(folio) or self.facturas[folio]

    def _usuarios(self) -> None:
        self.rosa = crear_usuario("rosa")
        self.lupe = crear_usuario("lupe")
        self.tomas = crear_usuario("tomas")
        for obra in (self.torre_arce, self.bosque_sur):
            asignar(self.rosa, "contabilidad", obra)
            asignar(self.tomas, "compras", obra)
        asignar(self.lupe, "contabilidad", self.torre_arce)
        self.beto = con_rol(
            self.admin,
            crear_usuario("beto"),
            self.torre_arce,
            Accion.VER_PAGOS,
            Accion.REGISTRAR_PAGOS,
        )

    def _pedidos(self) -> None:
        torre, bosque = self.g_torre, self.g_bosque
        self._pedido(torre, self.encinal, self.bajio, 10, "20000.00", dias_de_credito=30)
        self._pedido(bosque, self.encinal, self.bajio, 11, "8000.00")
        self._pedido(bosque, self.encinal, self.bajio, 12, "2500.00")
        self._pedido(torre, self.encinal, self.aceros, 13, "700.00")
        self._pedido(torre, self.encinal, self.bajio, 15, "3000.00")
        self._pedido(torre, self.roble, self.bajio, 5, "1000.00")

    def _facturas(self) -> None:
        self._factura("PE-10", "101", "6000.00", dia=1)
        self._factura("PE-10", "102", "4060.00", retenido="60.00", dia=5)
        self._factura("PE-11", "201", "3000.00", dia=3)
        self._factura("PE-15", "501", "3000.00", dia=2)
        self._factura("IR-5", "301", "1000.00", dia=1)
        self._factura("PE-13", "401", "700.00", dia=1)

    def _pedido(
        self, g, empresa, proveedor, numero: int, total: str, *, dias_de_credito: int = 0
    ) -> Pedido:
        """Un bulto de cemento al precio que da `total` con IVA, emitido, con el folio
        `<clave>-<numero>` y esos días de crédito puestos en la base."""
        requisicion = requisiciones.crear(g.residente, g.obra)
        cemento = g.insumo("MAT-CEM")
        requisiciones.agregar(requisicion, [g.muros(1)], cemento, D(1), motivo="Prueba")
        requisiciones.enviar(g.residente, requisicion)
        precio = (D(total) / _CON_IVA).quantize(_CENTAVO)
        pedido = pedidos.crear(
            g.compras,
            g.obra,
            proveedor,
            empresa,
            [pedidos.Renglon(requisicion.renglones.get(), D(1), precio)],
        )
        assert pedido.estado == EstadoDePedido.EMITIDO
        assert (
            not Pedido.objects.filter(empresa=empresa, numero=numero).exclude(pk=pedido.pk).exists()
        )
        Pedido.objects.filter(pk=pedido.pk).update(numero=numero, dias_de_credito=dias_de_credito)
        pedido.refresh_from_db()
        assert (pedido.folio, pedido.total) == (f"{empresa.clave}-{numero}", D(total))
        self.pedidos[pedido.folio] = pedido
        return pedido

    def _factura(
        self, folio_del_pedido: str, folio: str, con_iva: str, *, dia: int, retenido="0.00"
    ) -> Comprobante:
        """Sube la factura F-`folio` del `dia` de diciembre de 2026, de `con_iva` (su importe
        con IVA de 16 %) con lo retenido, de la empresa y el proveedor del pedido, y Tomás la liga
        a él."""
        pedido = self.pedidos[folio_del_pedido]
        factura = self._subir(
            pedido.empresa, pedido.proveedor, folio, con_iva, dia=dia, retenido=retenido
        )
        if factura.situacion != SituacionDeLaFactura.LIGADA:
            facturas.ligar(self.tomas, factura, pedido)
            factura.refresh_from_db()
        assert (factura.pedido, factura.folio_mostrado) == (pedido, f"F-{folio}")
        self.facturas[factura.folio_mostrado] = factura
        return factura

    def otra_factura(
        self,
        folio: str,
        con_iva: str,
        *,
        dia: int,
        ligada_a: str | None = None,
        moneda: str = "MXN",
        sustituye: Comprobante | None = None,
    ) -> Comprobante:
        """Una factura más de Encinal a Materiales del Bajío: F-`folio` del `dia` de diciembre
        de 2026, de `con_iva` (su importe con IVA de 16 %), en `moneda`. Queda por ligar, o
        Tomás la liga al pedido `ligada_a` (su folio); la que `sustituye` a otra ligada se liga
        sola al pedido de esa."""
        relaciona = (("04", sustituye.uuid),) if sustituye is not None else ()
        factura = self._subir(
            self.encinal, self.bajio, folio, con_iva, dia=dia, moneda=moneda, relaciona=relaciona
        )
        if ligada_a is not None and factura.situacion != SituacionDeLaFactura.LIGADA:
            facturas.ligar(self.tomas, factura, self.pedidos[ligada_a])
            factura.refresh_from_db()
        self.facturas[factura.folio_mostrado] = factura
        return factura

    def egreso(self, folio: int, total: str, *acredita: Comprobante, dia: int) -> Comprobante:
        """Sube el egreso `folio` de Materiales del Bajío a Encinal del `dia` de diciembre de
        2026, de `total` (sin IVA ni retención), que acredita (01) esas facturas."""
        xml = egreso_por(
            folio,
            total,
            "0.00",
            tuple(("01", f.uuid) for f in acredita),
            fecha=f"2026-12-{dia:02d}T12:00:00",
        )
        return self._guardar(self.encinal, self.bajio, f"E-{folio}.xml", xml)

    def por_autorizar(self, g) -> Pedido:
        """Un pedido de Encinal a Materiales del Bajío en la obra de `g`, de $58,000.00 con IVA:
        rebasa el umbral de la obra, así que queda por autorizar y sin folio."""
        requisicion = requisiciones.crear(g.residente, g.obra)
        requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D(1), motivo="Prueba")
        requisiciones.enviar(g.residente, requisicion)
        pedido = pedidos.crear(
            g.compras,
            g.obra,
            self.bajio,
            self.encinal,
            [pedidos.Renglon(requisicion.renglones.get(), D(1), D("50000.00"))],
            motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
        )
        assert (pedido.estado, pedido.numero) == (EstadoDePedido.POR_AUTORIZAR, None)
        return pedido

    def _subir(
        self,
        empresa,
        proveedor: Proveedor,
        folio: str,
        con_iva: str,
        *,
        dia: int,
        retenido: str = "0.00",
        moneda: str = "MXN",
        relaciona: tuple[tuple[str, str], ...] = (),
    ) -> Comprobante:
        """Sube con su XML la factura F-`folio` de `proveedor` a `empresa` (validado para
        ella), y la da como quedó: por ligar, o ligada sola si sustituye a una ligada. Un folio con
        letras («201B») lleva el UUID de su número con cada letra por su código (20166)."""
        subtotal = (D(con_iva) / _CON_IVA).quantize(_CENTAVO)
        numero = int("".join(ch if ch.isdigit() else str(ord(ch)) for ch in folio))
        xml = factura_por(
            numero,
            f"{subtotal}",
            f"{D(con_iva) - subtotal}",
            retenido=retenido,
            fecha=f"2026-12-{dia:02d}T12:00:00",
            moneda=moneda,
            relaciona=relaciona,
        )
        cambios = [('Serie="A"', 'Serie="F-"'), (f'Folio="{numero}"', f'Folio="{folio}"')]
        return self._guardar(empresa, proveedor, f"F-{folio}.xml", xml, cambios)

    def _guardar(
        self, empresa, proveedor: Proveedor, nombre: str, xml: bytes, cambios=()
    ) -> Comprobante:
        """Sube el XML de `proveedor` a `empresa` (validado para ella), con cada texto de
        `cambios` por el suyo, y lo da como quedó."""
        for antes, despues in (
            *cambios,
            (f'Rfc="{RECEPTOR}"', f'Rfc="{empresa.rfc}"'),
            (f'Rfc="{EMISOR}" Nombre="MARIA ROSALES GOMEZ"', _emisor(proveedor)),
        ):
            assert antes.encode() in xml, antes
            xml = xml.replace(antes.encode(), despues.encode())
        proveedor_validado(empresa, proveedor.rfc, quien=self.admin)
        (subida,) = facturas.subir(self.admin, [(nombre, xml)])
        assert subida.que_paso == facturas.QuePaso.NUEVA, subida
        comprobante = subida.comprobante
        comprobante.refresh_from_db()
        return comprobante


def _emisor(proveedor: Proveedor) -> str:
    return f'Rfc="{proveedor.rfc}" Nombre="{proveedor.nombre.upper()}"'

"""Los datos comunes de la spec #150 (ligar facturas desde General › Facturas), para las pruebas de
la pestaña «Pedidos por facturar» con el pedido elegido y de lo que construyen sobre ella (tickets
#152 a #161).

    encinal() -> Encinal    # empresas, obras, proveedores, pedidos, facturas y usuarios
    encinal(de_opus=True)   # lo mismo, con las líneas 1 a 5 del PE-412 de Opus (ticket #159)
    e.devolver_lo_recibido("PE-433")  # su recepción, devuelta entera al proveedor
    e.pe433_devuelto(*mas) -> Pedido  # PE-433: la válvula recibida y devuelta, y las de mas
    pestana_del_pedido(pedido, [("marcada", pk)])  # la dirección de la pestaña con él elegido
    pestana_de_la_empresa(empresa)   # la de la pestaña, sin pedido elegido (PESTANA, su clave)
    abrir_la_pestana(client, quien, e, *marcadas, folio="PE-412", **mas) -> str   # su HTML; 200
    abrir_con_la_seleccion(client, quien, e, folio="PE-412", **seleccion) -> str  # ídem, por folios
    pedir_las_marcadas(client, quien, e, *marcadas, folio="PE-412", codigo=200, **mas)  # la parcial
    pedir_las_casillas(client, quien, pedido, [pk], codigo=200, **mas)  # ídem, de cualquier pedido
    consultas_de(hacer) -> int   # cuántas consultas hace hacer()
    consultas_al_abrir(client, quien, e, **parametros) -> (int, str)  # las de abrir la pestaña
    href_en(html, selector) -> str   # el href del elemento de selector, sin escapar
    pares_de_la_barra(html) -> str   # lo que trae la barra desplegada
    linea_de_la_barra(pares, numero), par_de_la_barra(pares, numero, folio) -> str
    veredicto_del_par(par) -> (color, texto); casilla_del_par(par, dato) -> str
    lo_que_dice_la_que_no_viene(client, quien, e, numero, folio=…, marcada=…) -> str
    lo_que_queda_por_linea(client, quien, e, folio) -> [str]   # en «Lo que tiene el pedido»

Constructora Encinal (PE) e Inmobiliaria Roble (IR); las obras Torre Arce y Bosque Sur; los
proveedores validados Materiales del Bajío y Aceros del Norte.

- Tomás liga en Torre Arce (edita pedidos y ve costos). Inés es administradora, sin rol en ninguna
  obra. Beto liga en Bosque Sur, y en Torre Arce abre los pedidos y ve costos, sin ligar. Rosa es
  de contabilidad en Torre Arce (registra pagos y ve costos): no abre la bandeja de facturas.
- De Encinal a Materiales del Bajío en Torre Arce, emitidos y con IVA de 16 %:
  - PE-98: «Block 15×20×40» 500 pza × $9.80 y «Mortero» 10 bulto × $10.00: $5,800.00, sin ligadas.
  - PE-412, con 10 líneas (`LINEAS_DEL_PE_412`), cada una con lo recibido: total $104,673.76, se
    emitió por $104,896.48 (de la Yee se emitieron 12 y se cancelaron 2), recibido $69,003.76.
    Ligadas BV-1990 ($684.40) y BV-1991 ($719.20): falta por facturar $103,270.16; contra lo
    recibido, falta $67,600.16.
  - PE-1003: «Sellador acrílico» (4 cubeta × $560.00) e «Impermeabilizante 19 L» (IMP-19, 10 cubeta
    × $976.00): $13,920.00, con BV-1980 ($1,160.00) ligada: falta $12,760.00.
  - PE-415: $2,320.00, con BV-1970 ($2,319.20) ligada: falta $0.80, no está por facturar.
  - PE-417: por autorizar, sin folio ni fecha de emisión.
- PE-500, de Encinal a Aceros del Norte en Torre Arce: falta $7,000.00, con su candidata AN-55.
  PE-600, de Encinal a Materiales del Bajío en Bosque Sur: falta $3,480.00. IR-7, de Roble a
  Materiales del Bajío en Torre Arce.
- Las por ligar de Materiales del Bajío a Encinal, BV-2001 a BV-2014 (`POR_LIGAR`), del 2 al 13 de
  diciembre, y el egreso NC-21 (-$1,160.00), que acredita a BV-2001 y a BV-2002.

Cada línea de pedido es un artículo de la bolsa de su obra, con su descripción, su unidad (texto
libre), su precio y su SKU, y las líneas van por su folio de la bolsa, en el orden en que se
listan (`compras.insumo_del_pedido`). Lo recibido y lo cancelado se guardan directo en la base,
como los guardan recibir y cancelar. Las facturas se guardan directo en la base, sin XML, cada
concepto con su traslado de IVA (16 % salvo que diga otra cosa); se buscan por su folio
(`Encinal.facturas`) y los pedidos por el suyo (`Encinal.pedidos`; el por autorizar, como
«PE-417»).

Con `de_opus` (ticket #159, «Tomar … como SKU»), las líneas 1 a 5 del PE-412 son insumos de Opus
de Torre Arce (`CLAVES_DE_OPUS`, de una requisición de sus muros, sobre el sintético con lotes),
y no artículos de la bolsa: así el SKU que se toma para el pegamento (la línea 5) se recuerda para
Materiales del Bajío en todas las obras, como pide el caso. Sus claves van en el orden de las
líneas, y la lista pone los de Opus antes que los de la bolsa: cada línea conserva su número.
Bosque Sur tiene su propio insumo del pegamento, con la misma clave y unidad
(`Encinal.insumos["Bosque Sur"]`), para ver lo que propone un pedido nuevo ahí. El «Sellador
acrílico» del PE-1003 sigue siendo de la bolsa.
"""

import datetime
import itertools
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from html import unescape
from urllib.parse import urlencode

from django.db import connection
from django.db.models import Max
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from cfdi import estatus
from compras import empresas, proveedores
from compras.models import (
    ArticuloDeLaBolsa,
    CfdiRelacionado,
    Comprobante,
    ConceptoDelComprobante,
    DevolucionAProveedor,
    EstadoDePedido,
    ImpuestoDelConcepto,
    Pedido,
    Proveedor,
    Recepcion,
    RenglonDeDevolucion,
    RenglonDePedido,
    RenglonDeRecepcion,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from compras.tests.utiles import con_el_sintetico, requisitar
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto.models import Insumo, TipoRecurso
from tests.elementos import elemento, elementos, etiqueta, texto

ENCINAL = "CEN150101AB1"
ROBLE = "IRB160202CD2"
BAJIO = "MBA170303EF3"
NORTE = "ANO180404GH4"

LIGADA = SituacionDeLaFactura.LIGADA
EXENTO = "exento"

# La clave de producto y la unidad del anticipo del proveedor en el CFDI.
ANTICIPO = "84111506"

# Con `de_opus`, las claves de Opus de las líneas 1 a 5 del PE-412, en su orden.
CLAVES_DE_OPUS = ("PVC-01", "PVC-02", "PVC-03", "PVC-04", "PVC-05")

# La clave de la pestaña «Pedidos por facturar» en la dirección de la bandeja (`?pestana=`).
PESTANA = "pedidos_por_facturar"

_CENTAVO = D("0.01")
_UUIDS = itertools.count(1)


@dataclass(frozen=True)
class Linea:
    """Una línea del pedido: `cantidad` de `unidad` a `precio` sin IVA. `emitida`, lo que se emitió
    si se canceló algo después (lo que dejó de contar es la diferencia); `recibido`, lo que llegó
    (None, sin recepción)."""

    descripcion: str
    cantidad: str
    unidad: str
    precio: str
    sku: str = ""
    recibido: str | None = None
    emitida: str | None = None


@dataclass(frozen=True)
class Concepto:
    """Un concepto de la factura: `cantidad` de `unidad` a `precio` (el valor unitario, sin IVA),
    con su número de identificación (`numero`, "" si no trae), su clave de producto y de unidad
    del SAT y su tasa de IVA («16», «8», «0» o `EXENTO`)."""

    numero: str
    descripcion: str
    cantidad: str
    unidad: str
    precio: str
    iva: str = "16"
    clave: str = "40171500"
    clave_unidad: str = "H87"

    @property
    def importe(self) -> D:
        return (D(self.cantidad) * D(self.precio)).quantize(_CENTAVO, ROUND_HALF_UP)

    @property
    def iva_trasladado(self) -> D:
        if self.iva == EXENTO:
            return D(0)
        return (self.importe * D(self.iva) / 100).quantize(_CENTAVO, ROUND_HALF_UP)


LINEAS_DEL_PE_98 = (
    Linea("Block 15×20×40", "500", "pza", "9.80"),
    Linea("Mortero", "10", "bulto", "10.00"),
)

LINEAS_DEL_PE_412 = (
    Linea('Tubo PVC 4" sanitario', "60", "tramo", "385.00", "TUB-PVC-4", recibido="60"),
    Linea('Tubo PVC 2" sanitario', "60", "tramo", "142.00", "TUB-PVC-2", recibido="60"),
    Linea('Codo PVC 2" 90°', "40", "pza", "18.90", "CODO-2-90", recibido="40"),
    Linea('Yee PVC 4"', "10", "pza", "96.00", "YEE-4", recibido="10", emitida="12"),
    Linea("Pegamento PVC 1 L", "12", "pza", "210.00", recibido="12"),
    Linea('Varilla corrugada 3/8"', "2", "ton", "21500.00", "VAR-38", recibido="1"),
    Linea("Malla electrosoldada 6-6/10-10", "5", "rollo", "1850.00", "MALLA-66", recibido="0"),
    Linea('Abrazadera 4"', "20", "pza", "35.00", recibido="20"),
    Linea('Abrazadera 2"', "20", "pza", "28.00", recibido="20"),
    Linea("Coladera de piso", "6", "pza", "145.00", recibido="6"),
)

# La del PE-433 (`Encinal.pe433_devuelto`): recibida entera, y devuelta entera después.
VALVULA_DEVUELTA = Linea("Válvula check 2 pulg", "10", "pza", "500.00", recibido="10")

LINEAS_DEL_PE_1003 = (
    Linea("Sellador acrílico", "4", "cubeta", "560.00"),
    Linea("Impermeabilizante 19 L", "10", "cubeta", "976.00", "IMP-19"),
)

# Las por ligar de Materiales del Bajío a Encinal: (folio, día de diciembre, conceptos).
POR_LIGAR: tuple[tuple[str, int, tuple[Concepto, ...]], ...] = (
    (
        "BV-2001",
        2,
        (
            Concepto("TUB-PVC-4", "TUBO PVC 4 SANITARIO", "60", "tramo", "385.00"),
            Concepto("Y-PVC-04", "YEE PVC 4", "10", "pza", "96.00"),
        ),
    ),
    (
        "BV-2002",
        3,
        (
            Concepto("TUB-PVC-2", "TUBO PVC 2 SANITARIO", "50", "tramo", "142.00"),
            Concepto("CODO-2-90", "CODO PVC 2 X 90", "40", "pza", "19.40"),
        ),
    ),
    ("BV-2003", 4, (Concepto("TUB-PVC-4", "TUBO PVC 4 SANITARIO", "40", "tramo", "392.00"),)),
    (
        "BV-2004",
        5,
        (
            Concepto("PEG-1L", "PEGAMENTO P/PVC 1LT", "12", "pza", "210.00"),
            Concepto("VAR-38", "VARILLA CORRUGADA 3/8", "2000", "kg", "21.50", clave_unidad="KGM"),
            Concepto("MALLA-66", "MALLA ELECTROSOLDADA 6-6/10-10", "100", "m2", "92.50"),
        ),
    ),
    (
        "BV-2005",
        6,
        (
            Concepto("", "FLETE", "1", "servicio", "850.00", clave_unidad="E48"),
            Concepto("", 'Codo PVC 2" 90 grados', "40", "pza", "18.90", iva="8"),
        ),
    ),
    ("BV-2006", 7, (Concepto("ABR-4", "ABRAZADERA 4 PULG", "20", "pza", "35.00"),)),
    (
        "BV-2007",
        8,
        (
            Concepto(
                "",
                "ANTICIPO DEL PEDIDO",
                "1",
                "ACT",
                "5000.00",
                clave=ANTICIPO,
                clave_unidad="ACT",
            ),
        ),
    ),
    (
        "BV-2008",
        9,
        tuple(Concepto("TUB-PVC-2", "TUBO PVC 2", "15", "tramo", "142.00") for _ in range(4)),
    ),
    ("BV-2012", 11, (Concepto("TOR-1", "TORNILLERÍA", "1", "lote", "1234.00"),)),
    ("BV-2013", 12, (Concepto("", "MATERIAL PE-98", "1", "lote", "5000.00"),)),
    ("BV-2014", 13, (Concepto("SEL-19", "SELLADOR ACRILICO", "4", "cubeta", "560.00"),)),
)


def pestana_del_pedido(pedido: Pedido, pares=(), *, ancla: str | None = None) -> str:
    """La dirección de «Pedidos por facturar» de la empresa de `pedido`, con él elegido y la
    selección de `pares` (`("marcada", pk)`, `("desplegada", pk)`…), y con `ancla` si se da:
    la de la pestaña a la que se vuelve tras ligar, revisar o desligar, `#detalle`. Desde el
    ticket #161, ahí se liga: las pruebas de las acciones de ligar (las de `ligar_varias` y
    `ligar_al_pedido` también) la abren con ella."""
    return _la_pestana(pedido.empresa_id, [("pedido", pedido.pk), *pares], ancla)


def pestana_de_la_empresa(empresa) -> str:
    """La dirección de «Pedidos por facturar» de `empresa`, sin pedido elegido: elige el primero
    de la lista."""
    return _la_pestana(empresa.pk, [])


def _la_pestana(empresa: int, pares: list, ancla: str | None = None) -> str:
    consulta = urlencode([("empresa", empresa), ("pestana", PESTANA), *pares])
    return f"{reverse('compras:facturas')}?{consulta}" + (f"#{ancla}" if ancla else "")


def abrir_la_pestana(
    client, quien, e: "Encinal", *marcadas: str, folio: str = "PE-412", **mas
) -> str:
    """El HTML de la pestaña de Encinal que abre `quien`, con el pedido de `folio` elegido, las
    facturas de `marcadas` (sus folios) marcadas y lo demás de `mas` en la dirección
    (`barra="desplegada"`, `proveedor=pk`…). Espera un 200."""
    client.force_login(quien)
    respuesta = client.get(
        reverse("compras:facturas"),
        {
            "empresa": e.encinal.pk,
            "pestana": PESTANA,
            "pedido": e[folio].pk,
            "marcada": [e[f].pk for f in marcadas],
            **mas,
        },
    )
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def abrir_con_la_seleccion(
    client, quien, e: "Encinal", folio: str = "PE-412", **seleccion: list[str]
) -> str:
    """Como `abrir_la_pestana`, con la selección de `seleccion`: cada clave (`marcada`,
    `desplegada`, `resaltada`), una lista de folios de factura."""
    parametros = {clave: [e[f].pk for f in folios] for clave, folios in seleccion.items()}
    return abrir_la_pestana(client, quien, e, folio=folio, **parametros)


def pedir_las_marcadas(
    client, quien, e: "Encinal", *marcadas: str, folio: str = "PE-412", codigo=200, **mas
):
    """`pedir_las_casillas` del pedido de `folio` de Encinal, con las facturas de `marcadas` (sus
    folios) marcadas."""
    return pedir_las_casillas(
        client, quien, e[folio], [e[f].pk for f in marcadas], codigo=codigo, **mas
    )


def pedir_las_casillas(client, quien, pedido: Pedido, marcadas: list[int], *, codigo=200, **mas):
    """La respuesta parcial de las casillas (`marcadas_al_ligar`) de `pedido` que pide `quien`,
    como la pide con htmx el formulario de las casillas al marcar o desmarcar: con las facturas de
    `marcadas` (sus pks) y lo demás de `mas` (`barra="desplegada"`, `desplegada=[pk]`…), sin
    `volver`, que el formulario no manda. Espera el código `codigo` (None: no lo mira)."""
    client.force_login(quien)
    respuesta = client.get(
        reverse("compras:marcadas_al_ligar", args=[pedido.pk]),
        {"marcada": marcadas, **mas},
        headers={"HX-Request": "true"},
    )
    if codigo is not None:
        assert respuesta.status_code == codigo
    return respuesta


def consultas_de(hacer: Callable[[], object]) -> int:
    """Cuántas consultas hace `hacer()`."""
    with CaptureQueriesContext(connection) as consultas:
        hacer()
    return len(consultas)


def href_en(html: str, selector: str) -> str:
    """El `href` del elemento de `selector` (`tests.elementos`), sin escapar."""
    return unescape(re.search(r'href="([^"]*)"', etiqueta(html, selector))[1])


def consultas_al_abrir(client, quien, e: "Encinal", **parametros) -> tuple[int, str]:
    """Cuántas consultas hace abrir la pestaña de Encinal que abre `quien`, con lo de `parametros`
    en la dirección (`pedido=pk`, `marcada=[pk]`…; sin pedido, elige el primero), y su HTML."""
    client.force_login(quien)
    with CaptureQueriesContext(connection) as consultas:
        respuesta = client.get(
            reverse("compras:facturas"),
            {"empresa": e.encinal.pk, "pestana": PESTANA, **parametros},
        )
    return len(consultas), respuesta.content.decode()


def pares_de_la_barra(html: str) -> str:
    """Lo que trae la barra desplegada (los pares y lo de después), de la pestaña o de la
    respuesta parcial de las casillas."""
    return elemento(elemento(html, "[data-barra]"), "[data-pares]")


def linea_de_la_barra(pares: str, numero: int) -> str:
    """La línea `numero` (desde 1) entre las que tocan las marcadas, con sus pares, en lo que trae
    la barra desplegada (`pares_de_la_barra`)."""
    return elemento(
        elemento(pares, "[data-lineas-que-tocan]"), f"[data-linea-de-la-barra={numero}]"
    )


def par_de_la_barra(pares: str, numero: int, folio: str) -> str:
    """El par del concepto de `folio` en la línea `numero` de lo que trae la barra desplegada."""
    return elemento(linea_de_la_barra(pares, numero), f"[data-par={folio}]")


def veredicto_del_par(par: str) -> tuple[str, str]:
    """Su color (`data-veredicto`) y su texto."""
    color = re.search(r'data-veredicto="([^"]*)"', etiqueta(par, "[data-veredicto]"))[1]
    return color, texto(elemento(par, "[data-veredicto]"))


def casilla_del_par(par: str, dato: str) -> str:
    """Lo que dice su casilla de `dato` («sku», «cantidad» o «precio»), sin su ícono."""
    return texto(elemento(elemento(par, f"[data-casilla-del-par={dato}]"), "[data-dice]"))


def lo_que_dice_la_que_no_viene(
    client, quien, e: "Encinal", numero: int, *, folio: str, marcada: str
) -> str:
    """Lo que dice la línea `numero` del pedido de `folio`, a la que `marcada` (un folio) no toca,
    en la barra desplegada: su renglón en «Ver las líneas que no vienen en estas facturas»."""
    respuesta = pedir_las_marcadas(client, quien, e, marcada, folio=folio, barra="desplegada")
    no_vienen = elemento(pares_de_la_barra(respuesta.content.decode()), "[data-no-vienen]")
    linea = elemento(no_vienen, f"[data-linea-de-la-barra={numero}]")
    return texto(elemento(linea, "[data-como-queda]"))


def lo_que_queda_por_linea(client, quien, e: "Encinal", folio: str) -> list[str]:
    """Lo que queda de cada línea del pedido de `folio` en «Lo que tiene el pedido»."""
    html = elemento(abrir_la_pestana(client, quien, e, folio=folio), "[data-lo-que-tiene]")
    return [texto(queda) for queda in elementos(html, "[data-de-linea=queda]")]


def en_diciembre(dia: int, hora: int = 10) -> datetime.datetime:
    """El `dia` de diciembre de 2026 a esa hora, en la zona de la app."""
    return timezone.make_aware(datetime.datetime(2026, 12, dia, hora))


@dataclass
class Encinal:
    admin: object
    encinal: object  # Constructora Encinal (PE)
    roble: object  # Inmobiliaria Roble (IR)
    torre_arce: object
    bosque_sur: object
    bajio: Proveedor  # Materiales del Bajío
    norte: Proveedor  # Aceros del Norte
    pedidos: dict[str, Pedido] = field(default_factory=dict)  # por folio
    facturas: dict[str, Comprobante] = field(default_factory=dict)  # por folio, egresos incluidos
    lineas: dict[str, list[RenglonDePedido]] = field(default_factory=dict)  # por folio del pedido
    tomas: object = None  # liga en Torre Arce
    ines: object = None  # administradora, sin rol en ninguna obra
    beto: object = None  # liga en Bosque Sur; en Torre Arce abre los pedidos y ve costos
    rosa: object = None  # contabilidad en Torre Arce: no abre la bandeja
    # Con `de_opus`: los insumos de Opus de las líneas 1 a 5 del PE-412, por su número («5»), y el
    # del pegamento en Bosque Sur («Bosque Sur»).
    insumos: dict[str, Insumo] = field(default_factory=dict)

    def __getitem__(self, folio: str):
        """El pedido o la factura de ese folio."""
        return self.pedidos[folio] if folio in self.pedidos else self.facturas[folio]

    def pedido(
        self,
        folio: str,
        obra,
        lineas: tuple[Linea, ...],
        *,
        proveedor: Proveedor | None = None,
        empresa=None,
        estado: str = EstadoDePedido.EMITIDO,
    ) -> Pedido:
        """Un pedido de `empresa` (Encinal, si no se dice) a `proveedor` (Materiales del Bajío) con
        esas líneas, cada una un artículo de la bolsa de `obra`, con IVA de 16 %, y lo recibido de
        cada una en una sola recepción. Emitido o cerrado, lleva el número de `folio` y su fecha de
        emisión; por autorizar, ni folio ni fecha (`folio` solo lo nombra aquí)."""
        emitido = estado in (EstadoDePedido.EMITIDO, EstadoDePedido.CERRADO)
        pedido = Pedido.objects.create(
            obra=obra,
            proveedor=proveedor or self.bajio,
            empresa=empresa or self.encinal,
            numero=int(folio.rpartition("-")[2]) if emitido else None,
            estado=estado,
            emitido_en=timezone.now() if emitido else None,
            creado_por=self.admin,
        )
        renglones = [self._linea(pedido, linea) for linea in lineas]
        recibidas = {
            renglon: linea.recibido
            for renglon, linea in zip(renglones, lineas, strict=True)
            if linea.recibido is not None and D(linea.recibido)
        }
        if recibidas:
            recepcion = Recepcion.objects.create(
                pedido=pedido, foto="remisiones/prueba.jpg", recibida_por=self.admin
            )
            RenglonDeRecepcion.objects.bulk_create(
                RenglonDeRecepcion(recepcion=recepcion, renglon=renglon, cantidad=D(cantidad))
                for renglon, cantidad in recibidas.items()
            )
        self.pedidos[folio] = pedido
        self.lineas[folio] = renglones
        return pedido

    def _linea(self, pedido: Pedido, linea: Linea) -> RenglonDePedido:
        """La línea, con su artículo de la bolsa: el número que sigue al mayor de la obra, que con
        `de_opus` tiene huecos."""
        emitida = D(linea.emitida or linea.cantidad)
        mayor = ArticuloDeLaBolsa.objects.filter(obra=pedido.obra).aggregate(Max("numero"))
        articulo = ArticuloDeLaBolsa.objects.create(
            obra=pedido.obra,
            numero=(mayor["numero__max"] or 0) + 1,
            pedido_por=self.admin,
            descripcion=linea.descripcion,
            unidad=linea.unidad,
            cantidad=emitida,
        )
        return RenglonDePedido.objects.create(
            pedido=pedido,
            articulo=articulo,
            descripcion=linea.descripcion,
            unidad=linea.unidad,
            cantidad=emitida,
            regresada=emitida - D(linea.cantidad),
            precio=D(linea.precio),
            sku=linea.sku,
        )

    def devolver_lo_recibido(self, folio: str) -> None:
        """Devuelve al proveedor todo lo recibido del pedido de `folio`: su recepción sigue ahí,
        con lo recibido neto en cero, y lo devuelto deja de contar en el pedido
        (`RenglonDePedido.regresada`), como lo guarda devolver."""
        for recepcion in Recepcion.objects.filter(pedido=self.pedidos[folio]):
            devolucion = DevolucionAProveedor.objects.create(
                recepcion=recepcion, motivo="Llegó dañado", devuelta_por=self.admin
            )
            for recibido in recepcion.renglones.select_related("renglon"):
                RenglonDeDevolucion.objects.create(
                    devolucion=devolucion, renglon=recibido, cantidad=recibido.cantidad
                )
                renglon = recibido.renglon
                RenglonDePedido.objects.filter(pk=renglon.pk).update(
                    regresada=renglon.regresada + recibido.cantidad
                )

    def pe433_devuelto(self, *mas: Linea) -> Pedido:
        """PE-433, de Encinal a Materiales del Bajío en Torre Arce: «Válvula check 2 pulg», 10 pza
        a $500.00, recibidas y devueltas las 10 (`devolver_lo_recibido`: lo recibido neto vale
        $0.00, como en un pedido sin recepciones, y la válvula ya no sigue pedida), y después las
        líneas de `mas`. Lo que `mas` traiga recibido también se devuelve."""
        pedido = self.pedido("PE-433", self.torre_arce, (VALVULA_DEVUELTA, *mas))
        self.devolver_lo_recibido("PE-433")
        return pedido

    def factura(
        self,
        folio: str,
        emitida: datetime.datetime,
        *conceptos: Concepto,
        empresa=None,
        emisor: str = BAJIO,
        moneda: str = "MXN",
        pedido: Pedido | None = None,
        tipo: str = TipoDeComprobante.FACTURA,
        acredita: tuple[str, ...] = (),
    ) -> Comprobante:
        """Una factura de `emisor` (Materiales del Bajío) a `empresa` (Encinal), vigente en el SAT,
        con esos conceptos: su subtotal, su IVA y su importe con IVA son la suma de los suyos. Con
        `pedido`, ligada a él; sin él, por ligar. Con `tipo`, un egreso que `acredita` esas
        facturas (relación 01). El folio se parte en serie («BV-») y folio («2001»)."""
        subtotal = sum((c.importe for c in conceptos), D(0))
        trasladados = sum((c.iva_trasladado for c in conceptos), D(0))
        serie, _, numero = folio.rpartition("-")
        factura = Comprobante.objects.create(
            uuid=f"5E2B9C4A-7D1F-4E3A-9B6C-{next(_UUIDS):012d}",
            tipo=tipo,
            empresa=empresa or self.encinal,
            rfc_emisor=emisor,
            nombre_emisor=Proveedor.objects.get(rfc=emisor).nombre.upper(),
            serie=f"{serie}-",
            folio=numero,
            fecha_emision=emitida,
            fecha_timbrado=emitida,
            moneda=moneda,
            tipo_cambio=None if moneda == "MXN" else D("17.50"),
            subtotal=subtotal,
            descuento=D(0),
            trasladados=trasladados,
            retenidos=D(0),
            total=subtotal + trasladados,
            sello="ABCD1234",
            xml=f"facturas/{folio}.xml",
            subido_por=self.admin,
            situacion=(
                (LIGADA if pedido else SituacionDeLaFactura.POR_LIGAR)
                if tipo == TipoDeComprobante.FACTURA
                else ""
            ),
            pedido=pedido,
            decidida_por=self.admin if pedido else None,
            decidida_en=timezone.now() if pedido else None,
            estado=estatus.VIGENTE,
            codigo_estatus="S - Comprobante obtenido",
            validacion_efos="200",
            consultado_en=timezone.now(),
        )
        for concepto in conceptos:
            self._concepto(factura, concepto)
        CfdiRelacionado.objects.bulk_create(
            CfdiRelacionado(comprobante=factura, tipo_relacion="01", uuid=self.facturas[f].uuid)
            for f in acredita
        )
        factura.refresh_from_db()
        self.facturas[folio] = factura
        return factura

    @staticmethod
    def _concepto(factura: Comprobante, concepto: Concepto) -> None:
        guardado = ConceptoDelComprobante.objects.create(
            comprobante=factura,
            clave_prod_serv=concepto.clave,
            no_identificacion=concepto.numero,
            cantidad=D(concepto.cantidad),
            clave_unidad=concepto.clave_unidad,
            unidad=concepto.unidad,
            descripcion=concepto.descripcion,
            valor_unitario=D(concepto.precio),
            importe=concepto.importe,
            descuento=D(0),
            objeto_imp="02",
        )
        exento = concepto.iva == EXENTO
        ImpuestoDelConcepto.objects.create(
            concepto=guardado,
            es_retencion=False,
            base=concepto.importe,
            impuesto="002",
            tipo_factor="Exento" if exento else "Tasa",
            tasa_o_cuota=None if exento else D(concepto.iva) / 100,
            importe=None if exento else concepto.iva_trasladado,
        )


def _validado(admin, nombre: str, rfc: str) -> Proveedor:
    proveedor = proveedores.dar_de_alta(admin, nombre, rfc=rfc)
    Proveedor.objects.filter(pk=proveedor.pk).update(validado_en=timezone.now(), validado_por=admin)
    proveedor.refresh_from_db()
    return proveedor


def encinal(*, de_opus: bool = False) -> Encinal:
    """Los datos comunes; con `de_opus`, las líneas 1 a 5 del PE-412 son insumos de Opus."""
    admin = crear_administrador("admin-de-la-spec-150")
    e = Encinal(
        admin,
        empresas.dar_de_alta(admin, "Constructora Encinal", clave="PE", rfc=ENCINAL),
        empresas.dar_de_alta(admin, "Inmobiliaria Roble", clave="IR", rfc=ROBLE),
        crear_obra("Torre Arce"),
        crear_obra("Bosque Sur"),
        _validado(admin, "Materiales del Bajío", BAJIO),
        _validado(admin, "Aceros del Norte", NORTE),
    )
    arce = e.torre_arce

    e.pedido("PE-98", arce, LINEAS_DEL_PE_98)
    pe412 = e.pedido("PE-412", arce, LINEAS_DEL_PE_412)
    pe1003 = e.pedido("PE-1003", arce, LINEAS_DEL_PE_1003)
    pe415 = e.pedido("PE-415", arce, (Linea("Tinaco 1100 L", "1", "pza", "2000.00"),))
    e.pedido(
        "PE-417",
        arce,
        (Linea("Bomba sumergible 1 HP", "1", "pza", "8500.00"),),
        estado=EstadoDePedido.POR_AUTORIZAR,
    )
    e.pedido(
        "PE-500",
        arce,
        (Linea("Viga IPR 8 pulg", "1", "pza", "6034.48"),),
        proveedor=e.norte,
    )
    e.pedido("PE-600", e.bosque_sur, (Linea("Arena de río", "10", "m3", "300.00"),))
    e.pedido("IR-7", arce, (Linea("Grava 3/4", "4", "m3", "250.00"),), empresa=e.roble)

    # Las ligadas.
    e.factura(
        "BV-1970",
        en_diciembre(1),
        Concepto("", "TINACO 1100 L", "1", "pza", "1999.31"),
        pedido=pe415,
    )
    e.factura(
        "BV-1980",
        en_diciembre(1),
        Concepto("", "MATERIAL PE-1003", "1", "lote", "1000.00"),
        pedido=pe1003,
    )
    e.factura(
        "BV-1990",
        en_diciembre(1),
        Concepto("", "COLADERA PISO", "2", "pza", "145.00"),
        Concepto("", "MANIOBRA", "1", "servicio", "300.00", clave_unidad="E48"),
        pedido=pe412,
    )
    e.factura(
        "BV-1991",
        en_diciembre(1, 11),
        Concepto("", "ABRAZADERA", "20", "pza", "31.00"),
        pedido=pe412,
    )

    # Las por ligar de Materiales del Bajío, el egreso y la de Aceros del Norte.
    for folio, dia, conceptos in POR_LIGAR:
        e.factura(folio, en_diciembre(dia), *conceptos)
    e.factura(
        "BV-2009",
        en_diciembre(10),
        Concepto("", "MATERIAL IMPORTADO", "1", "lote", "500.00", iva="0"),
        moneda="USD",
    )
    e.factura(
        "NC-21",
        en_diciembre(14),
        Concepto("", "DESCUENTO", "1", "ACT", "1000.00", clave=ANTICIPO, clave_unidad="ACT"),
        tipo=TipoDeComprobante.EGRESO,
        acredita=("BV-2001", "BV-2002"),
    )
    e.factura(
        "AN-55",
        en_diciembre(5),
        Concepto("", "VIGA IPR 8 PULG", "1", "pza", "6034.48"),
        emisor=NORTE,
    )

    e.tomas = con_rol(admin, crear_usuario("tomas"), arce, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)
    e.ines = crear_administrador("ines")
    e.beto = con_rol(
        admin, crear_usuario("beto"), e.bosque_sur, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS
    )
    con_rol(admin, e.beto, arce, Accion.VER_PEDIDOS, Accion.VER_COSTOS)
    e.rosa = con_rol(admin, crear_usuario("rosa"), arce, Accion.REGISTRAR_PAGOS, Accion.VER_COSTOS)
    if de_opus:
        _de_opus(e)
    return e


def _de_opus(e: Encinal) -> None:
    """Las líneas 1 a 5 del PE-412 pasan de la bolsa a insumos de Opus de Torre Arce, requisitados
    para sus muros, con lo mismo que traían (descripción, unidad, cantidad, precio, SKU y lo
    recibido). Un renglón de pedido es de una requisición o de la bolsa, nunca de los dos."""
    arce = e.torre_arce
    g = con_el_sintetico(arce, sufijo="-arce")
    cinco = list(zip(CLAVES_DE_OPUS, e.lineas["PE-412"], strict=False))
    for n, (clave, renglon) in enumerate(cinco, start=1):
        e.insumos[str(n)] = _insumo(arce, clave, renglon.descripcion, renglon.unidad)
    requisicion = requisitar(
        g, *((g.muros(1), clave, renglon.cantidad) for clave, renglon in cinco)
    )
    for clave, renglon in cinco:
        articulo = renglon.articulo
        RenglonDePedido.objects.filter(pk=renglon.pk).update(
            articulo=None,
            renglon_de_requisicion=requisicion.renglones.get(insumo__clave=clave),
            factor=D(1),
        )
        articulo.delete()
        renglon.refresh_from_db()
    pegamento = e.insumos["5"]
    e.insumos["Bosque Sur"] = _insumo(
        e.bosque_sur, pegamento.clave, pegamento.descripcion, pegamento.unidad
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

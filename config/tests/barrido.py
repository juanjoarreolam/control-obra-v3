"""El barrido de permisos (ADR 0002): cada ruta de la app, pedida por quien no debe abrirla.

Quien tiene el rol «Todo» en Arboleda y en Real de Minas (el de `config.tests.mundo`) recorre la
app desde el inicio y desde la casa de Arboleda, con el cobro al cliente encendido, siguiendo
cada dirección interna de lo que recibe: `href`, `action`, `hx-get`, `hx-post` y los `data-*`,
hasta `TOPE` direcciones. El administrador recorre lo que solo él abre (Administración). Las
direcciones con `pk` salen de ese recorrido, nunca de probar números. Las pantallas que solo se
abren con una consulta que ninguna liga lleva entera (la bandeja de facturas y el lote elegido de
una requisición ligan con `?…`) se arman con lo que el barrido siembra para alcanzarlas, y las
abren los dos al final.

Luego cada archivo `test_barrido_*.py` pide, por cada nombre de ruta, sus direcciones con GET y
con POST vacío, como uno de cuatro actores (sin sesión, sin rol, de otra obra y sin costos). Cada
petición va dentro de un punto de guardado que se deshace: lo que una vista escriba no llega a la
siguiente. Los candados (ADR 0010) los toma la misma conexión y se sueltan al deshacer.

Las listas escritas, cada renglón con su razón, son las excepciones de cada actor y las rutas que
el recorrido no alcanza (`NO_ALCANZADAS`). Una ruta nueva queda vigilada sola: el recorrido la
alcanza o la prueba de cobertura sale roja con su nombre.

Lo que recibe cada actor se lee entero (`texto_de`): la pantalla, cada celda de un Excel y el
texto de un PDF. Ahí se buscan los nombres de Arboleda (`nombres_en`) y los importes
(`importes_en`), con el control de quien sí los ve en las mismas direcciones.
"""

import copy
import datetime
import functools
import io
import re
from collections import defaultdict, deque
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from html import unescape
from urllib.parse import urlencode, urlsplit

import openpyxl
import pypdf
from django.db import connection, transaction
from django.test import Client
from django.urls import Resolver404, URLResolver, get_resolver, resolve, reverse
from django.utils import timezone

import archivos
from almacen import almacenes
from cobro import contratos as contratos_con_el_cliente
from cobro.models import Contrato as ContratoConElCliente
from compras import (
    comprometido,
    empresas,
    facturas,
    firmas_de_autorizacion,
    por_insumo,
    requisiciones,
    token_del_script,
)
from compras.models import (
    ArticuloDeLaBolsa,
    Comprobante,
    EstadoDePedido,
    Pedido,
    RenglonDePedido,
    RenglonDeRequisicion,
    Requisicion,
)
from compras.tests import cfdis
from config.tests.mundo import armar
from cuentas.acciones import ACCIONES_DE_ROL, Accion
from cuentas.models import Cambio, Rol
from obras import maistros
from obras.asignaciones import asignar_rol
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from pagos import gastos_indirectos
from presupuesto.models import Insumo, Lote
from subcontratos.models import ContratoConContratista
from tests.imagenes import png
from tests.proveedores_validados import proveedor_validado

# Las listas escritas, cada renglón con su razón.

# Las que contestan sin sesión.
ABIERTAS_A_PROPOSITO = {
    "cuentas:entrar": "la entrada misma: ahí se llega sin sesión",
    "salud": "el health check de Render (render.yaml): solo dice «ok» si alcanza la base",
    "compras:entrada_del_script": (
        "la entrada del script del SAT: no lleva sesión, su defensa es el token (ADR 0025)"
    ),
}
# Las que contestan a cualquier persona con sesión, tenga o no rol.
DE_CUALQUIERA = {
    **ABIERTAS_A_PROPOSITO,
    "inicio": "la casa de cada quien: lista las obras que ve, aunque no vea ninguna",
    "cuentas:cambiar_contrasena": "cada quien cambia su propia contraseña",
    "cuentas:salir": "cada quien sale de su sesión",
    "obras:lista": "«Todas mis obras»: lista las que cada quien ve, aunque no vea ninguna",
    "obras:avisos": "la bandeja de avisos de cada quien",
    "obras:avisos_leidos": "cada quien marca como leídos sus propios avisos",
}
# Las que no son de una obra: quien tiene rol en otra obra las abre con él. En ellas solo se
# revisa que no nombren a Arboleda.
_PAGOS = "Pagos, de General: cada quien ve lo de las obras donde tiene el permiso"
GENERALES = {
    "almacen:catalogo": "el catálogo de nombres de unidades es uno para todas las obras",
    "compras:facturas": "la bandeja de facturas, de General: cada quien ve las de sus obras",
    "compras:proveedores": "el catálogo de proveedores es uno para todas las obras",
    "compras:proveedor": "el catálogo de proveedores es uno para todas las obras",
    "nomina:maistros": (
        "los maistros mayores son un catálogo de todas las obras: de cada uno solo nombra las "
        "obras donde quien lo abre los mantiene"
    ),
    "nomina:maistro_nuevo": "los maistros mayores son un catálogo de todas las obras",
    "pagos:lo_por_pagar": _PAGOS,
    "pagos:lo_retenido": _PAGOS,
    "pagos:registrar_pago": _PAGOS,
    "pagos:reporte": _PAGOS,
    "pagos:reporte_excel": _PAGOS,
    "pagos:gastos_indirectos": _PAGOS,
    "reportes:por_pagar": "lo por pagar a contratistas, de General: lo de las obras de cada quien",
}
# Las que muestran montos a quien no ve costos, por regla del negocio. Hoy ninguna: las
# pantallas de las estimaciones al cliente, que sí los muestran, piden su propio permiso.
MONTOS_A_PROPOSITO: dict[str, str] = {}
# Las que el recorrido no alcanza: lo que el mundo no arma, lo que solo se envía desde un paso que
# se llega con un POST y lo que ninguna pantalla liga. Una ruta sale de aquí en cuanto el mundo
# (o lo que siembra el barrido: `_para_alcanzar` y `_en_la_bandeja`) trae el dato que la ofrece.
_SIN_LIGA = "ninguna pantalla liga a ella: la vigilan sus casos sin sesión"
_SOLO_TRAS_UN_POST = "solo se llega redirigido tras un POST que crea el registro"
_CATALOGO_CERRADO = "se ofrece con el catálogo original abierto; el del mundo ya se cerró"
NO_ALCANZADAS = {
    "salud": _SIN_LIGA,
    "cuentas:entrar": "la entrada misma: el recorrido ya tiene sesión; la vigilan sus casos",
    "compras:entrada_del_script": _SIN_LIGA,
    "almacen:agregar_al_conteo": _SOLO_TRAS_UN_POST,
    "presupuesto:revisar": _SOLO_TRAS_UN_POST,
    "almacen:descartar_conteo": "se ofrece en un conteo abierto; el del mundo ya se envió",
    "almacen:nuevo_conteo": "no se ofrece mientras haya un conteo por autorizar, como en el mundo",
    "almacen:subida_de_foto": "va en la captura de una salida con su insumo ya elegido",
    "avance:abrir_saldo": "el saldo inicial del mundo ya se abrió y se cerró",
    "avance:cerrar_saldo": "el saldo inicial del mundo ya se abrió y se cerró",
    "cobro:cerrar_catalogo": _CATALOGO_CERRADO,
    "cobro:quitar_concepto": _CATALOGO_CERRADO,
    "cobro:crear_borrador": "el contrato con el cliente del mundo ya tiene su borrador",
    "cobro:desligar": "se ofrece por una partida que salió de los lotes; las del mundo siguen",
    "cobro:quitar_foto": "el borrador del mundo no tiene fotos subidas aparte",
    "cobro:quitar_renglon": "la carátula del borrador del mundo no tiene notas",
    "compras:nueva": "quien recorre ya tiene su borrador de requisición: se le ofrece seguirlo",
    "compras:plantilla_de_previas": "se ofrece mientras la obra no sube sus compras previas",
    "compras:proponer_factor": "las unidades de compra del mundo ya tienen su factor",
    "programa:generar_propuesta": "se ofrece cuando la semana pide algo; la del mundo no",
}
# Lo que contesta quien no puede abrir una ruta. Un 405 (la ruta no acepta ese método) solo vale si
# con el otro método, el que sí acepta, contesta uno de estos (`no_abre`).
NO_ABRE = {403, 404}

TOPE = 900  # direcciones que se piden al recorrer, entre los dos recorridos
POR_RUTA = 8  # direcciones de cada ruta que guarda el recorrido; con consulta, a lo más 3
_CON_CONSULTA = 3
PROBADAS_POR_RUTA = 2  # de esas, las que se piden como cada actor
_LIGA = re.compile(r'\s(href|action|formaction|hx-[a-z]+|data-[a-z0-9-]+)="(/[^"]*)"')
_DE_ENVIO = {"action", "formaction", "hx-post", "hx-put", "hx-patch", "hx-delete"}
# El botón que lo declara envía con GET: su dirección se abre, como una liga (`_ligas`).
_BOTON_DE_CONSULTA = re.compile(r'\sformaction="(/[^"]*)" formmethod="get"')
# El admin de Django (ADR 0004): solo para emergencias técnicas, con su propia entrada de
# personal; no es parte de la app que se barre.
_FUERA = ("admin:",)
NO_PROBADAS = {"cuentas:salir"}  # el recorrido no sale de su sesión

# Lo que no ve quien no tiene costos: las cifras del pedido de Arboleda y de su factura, como se
# pintan en pantalla y como número en un Excel o un PDF, y cualquier importe con su signo de pesos
# (`importes_en`).
CIFRAS = ("1,800.00", "288.00", "2,088.00")
_CIFRAS_COMO_NUMERO = frozenset({D("1800"), D("288"), D("2088")})
_IMPORTE = re.compile(r"\$\s?-?\d{1,3}(?:,\d{3})*\.\d{2}")
# Los permisos que no tiene quien no ve costos. Los de las estimaciones al cliente también: con el
# cobro encendido, sus pantallas enseñan los montos del cliente, que abre «Ver estimaciones al
# cliente» (ADR 0002, enmienda del 2026-12-21: sin «Ver precio de venta»).
SIN_COSTOS = {
    Accion.VER_COSTOS,
    Accion.VER_BOLSA,
    Accion.VER_NOMINA,
    Accion.CAPTURAR_NOMINA,
    Accion.VER_ESTIMACIONES_AL_CLIENTE,
    Accion.PREPARAR_ESTIMACIONES_AL_CLIENTE,
}
PROVEEDOR_DEL_PEDIDO = "María Rosales Gómez"


def rutas(patrones=None, espacio: str = "") -> list[str]:
    """El nombre de cada ruta de la app (`compras:pedido`), sin las del admin de Django."""
    patrones = get_resolver().url_patterns if patrones is None else patrones
    nombres = set()
    for patron in patrones:
        if isinstance(patron, URLResolver):
            de_adentro = f"{espacio}{patron.namespace}:" if patron.namespace else espacio
            nombres |= set(rutas(patron.url_patterns, de_adentro))
        elif patron.name:
            nombres.add(f"{espacio}{patron.name}")
    return sorted(n for n in nombres if not n.startswith(_FUERA))


def ruta_de(url: str) -> str | None:
    try:
        return resolve(urlsplit(url).path).view_name
    except Resolver404:
        return None


@dataclass
class Respuesta:
    estado: int
    location: str
    tipo: str
    cuerpo: bytes
    autenticar: str  # la cabecera WWW-Authenticate
    escribio: dict[str, int]  # lo que escribió en cada tabla antes de deshacerse (`escrituras`)
    cambios: int  # los renglones que sumó al historial de cambios

    @property
    def es_html(self) -> bool:
        return self.tipo.startswith("text/html")

    @property
    def texto(self) -> str:
        return self.cuerpo.decode("utf-8", errors="replace")


def pedir(cliente: Client, metodo: str, url: str, *, contar: bool = False) -> Respuesta:
    """La respuesta a `metodo` (GET o POST vacío) en `url`, dentro de un punto de guardado que
    se deshace; con `contar`, con lo que escribió, contado antes de deshacerlo.
    Las galletas del cliente vuelven a como estaban: una petición que cierra o cambia la sesión
    no se lleva la siguiente."""
    galletas = copy.deepcopy(cliente.cookies)
    punto = transaction.savepoint_create()
    try:
        antes, cambios = (escrituras(), Cambio.objects.count()) if contar else ({}, 0)
        respuesta = cliente.get(url) if metodo == "GET" else cliente.post(url)
        despues = escrituras() if contar else {}
        return Respuesta(
            respuesta.status_code,
            respuesta.get("Location", ""),
            respuesta.get("Content-Type", ""),
            b"".join(respuesta) if respuesta.streaming else respuesta.content,
            respuesta.get("WWW-Authenticate", ""),
            {t: n - antes.get(t, 0) for t, n in despues.items() if n != antes.get(t, 0)},
            Cambio.objects.count() - cambios if contar else 0,
        )
    finally:
        transaction.savepoint_rollback(punto)
        cliente.cookies = galletas


def escrituras() -> dict[str, int]:
    """Cuántos renglones insertó, cambió o borró cada tabla en esta transacción, sin la de las
    sesiones (que guarda la obra en que está cada quien)."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT relname, n_tup_ins + n_tup_upd + n_tup_del FROM pg_stat_xact_user_tables"
            " WHERE relname <> 'django_session'"
        )
        return {tabla: cuantos for tabla, cuantos in cursor.fetchall() if cuantos}


def texto_de(respuesta: Respuesta) -> str:
    """Todo lo que dice una respuesta: una pantalla o un JSON tal cual, cada celda de un Excel (va
    comprimido: su cuerpo no dice nada) y el texto de un PDF."""
    if "spreadsheet" in respuesta.tipo:
        return "\n".join(str(valor) for valor in _celdas(respuesta) if valor is not None)
    if respuesta.tipo.startswith("application/pdf"):
        lector = pypdf.PdfReader(io.BytesIO(respuesta.cuerpo))
        return " ".join(pagina.extract_text() for pagina in lector.pages)
    return respuesta.texto


def _celdas(respuesta: Respuesta):
    libro = openpyxl.load_workbook(io.BytesIO(respuesta.cuerpo), read_only=True)
    for hoja in libro.worksheets:
        for fila in hoja.iter_rows(values_only=True):
            yield from fila


def importes_en(respuesta: Respuesta, del_mundo: frozenset[D] = frozenset()) -> list[str]:
    """Los importes que trae una respuesta. En una pantalla, un JSON o un PDF: cada cifra con su
    signo de pesos y, con él o sin él, con la coma de miles o sin ella, las del pedido de Arboleda
    (`CIFRAS`) y las de `del_mundo` (las que el recorrido vio con su signo, `Barrido.del_mundo`):
    el valor de un campo, un atributo o un JSON no lleva el signo. En un Excel, donde las cifras
    van sin signo, cada número que, al centavo, sea del pedido o de `del_mundo`."""
    vistas = del_mundo | _CIFRAS_COMO_NUMERO
    if "spreadsheet" in respuesta.tipo:
        numeros = {
            _al_centavo(valor)
            for valor in _celdas(respuesta)
            if isinstance(valor, (int, float, D)) and not isinstance(valor, bool)
        }
        return sorted(f"{n:.2f}" for n in numeros & vistas)
    texto = texto_de(respuesta)
    con_signo = set(_IMPORTE.findall(texto))
    sin_signo = {cifra.replace(",", "") for cifra in _sin_signo(vistas).findall(texto)}
    return sorted(con_signo | sin_signo)


def _al_centavo(valor) -> D:
    """El número de una celda, redondeado al centavo: una cuenta sin redondear es su cifra."""
    return D(str(valor)).quantize(D("0.01"), rounding=ROUND_HALF_UP)


@functools.lru_cache(maxsize=4)
def _sin_signo(cifras: frozenset[D]) -> re.Pattern:
    """Cada una de `cifras`, entera, con la coma de miles o sin ella («1,904.55» o «1904.55»):
    no dentro de otra («11,904.55», «1904.555»)."""
    escritas = {f"{c:,.2f}" for c in cifras} | {f"{c:.2f}" for c in cifras}
    opciones = "|".join(re.escape(e) for e in sorted(escritas, key=len, reverse=True))
    return re.compile(rf"(?<![\d.,])(?:{opciones})(?!\d)")


def nombres_en(respuesta: Respuesta, nombres: list[str]) -> list[str]:
    """Los de `nombres` que aparecen enteros en todo lo que dice la respuesta (`texto_de`)."""
    texto = texto_de(respuesta)
    return [n for n in nombres if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", texto)]


def no_abre(cliente: Client, metodo: str, url: str, respuesta: Respuesta) -> bool:
    """¿Contestó como quien no puede abrir la ruta? 403 o 404. Un 405 solo si con el otro método,
    el que la ruta sí acepta, también contesta 403 o 404: así consta que la vista pregunta el
    permiso, no solo el método."""
    if respuesta.estado in NO_ABRE:
        return True
    if respuesta.estado != 405:
        return False
    return pedir(cliente, "POST" if metodo == "GET" else "GET", url).estado in NO_ABRE


@dataclass
class Barrido:
    b: object  # Arboleda
    a: object  # Real de Minas
    pedido: Pedido  # el de 1,800.00 más 288.00 de IVA, en Arboleda, con su factura ligada
    con_todo: object
    admin: object
    intruso: object  # «Todo» solo en Real de Minas
    sin_rol: object
    sin_costos: object  # «Todo» en Arboleda, sin `SIN_COSTOS`
    paginas: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    envios: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    de_quien_todo: dict[str, Respuesta] = field(default_factory=dict)  # lo que recibió con todo
    pedidas: int = 0  # las direcciones que se pidieron al recorrer
    # Lo que nombra a Arboleda (`_nombres_de`) y las cifras que el recorrido vio con su signo
    # (`_del_mundo`): se leen una vez, al terminar el recorrido.
    nombres_de_arboleda: list[str] = field(default_factory=list)
    del_mundo: frozenset[D] = frozenset()
    _clientes: dict[int, Client] = field(default_factory=dict)

    def cliente(self, usuario=None) -> Client:
        """El cliente con la sesión de `usuario` (sin él, sin sesión), uno por usuario."""
        clave = usuario.pk if usuario else 0
        if clave not in self._clientes:
            self._clientes[clave] = Client(raise_request_exception=False)
            if usuario:
                self._clientes[clave].force_login(usuario)
        return self._clientes[clave]

    @property
    def alcanzadas(self) -> set[str]:
        return set(self.paginas) | set(self.envios)

    def peticiones(self, ruta: str) -> list[tuple[str, str]]:
        """Lo que se pide de `ruta`: GET y POST vacío a cada dirección que el recorrido abrió, y
        POST vacío a cada una a la que un formulario envía."""
        abiertas = self.paginas.get(ruta, [])[:PROBADAS_POR_RUTA]
        solo_de_envio = [u for u in self.envios.get(ruta, []) if u not in abiertas]
        return [(m, u) for u in abiertas for m in ("GET", "POST")] + [
            ("POST", u) for u in solo_de_envio[:PROBADAS_POR_RUTA]
        ]


def armar_y_recorrer(memoria) -> Barrido:
    con_todo, b, a = armar(memoria)
    admin = crear_administrador("admin-del-barrido")
    todo = Rol.objects.get(nombre="Todo")
    intruso = crear_usuario("intruso")
    asignar_rol(admin, intruso, todo, a)
    sin_costos = crear_usuario("sin-costos")
    sin_ver_costos = Rol.objects.create(
        nombre="Todo sin costos",
        permisos=[str(p) for p in ACCIONES_DE_ROL if p not in SIN_COSTOS],
    )
    asignar_rol(admin, sin_costos, sin_ver_costos, b)
    a_la_vista = _para_alcanzar(admin, con_todo, b, memoria)
    pedido = _pedido_con_factura(admin, con_todo, b)
    a_la_vista += _en_la_bandeja(admin, con_todo, pedido, memoria)
    hecho = Barrido(b, a, pedido, con_todo, admin, intruso, crear_usuario("sin-rol"), sin_costos)
    # Las sesiones se abren aquí, en la transacción del archivo: las de cada prueba se deshacen.
    for usuario in (None, con_todo, admin, intruso, hecho.sin_rol, sin_costos):
        hecho.cliente(usuario)
    _recorrer(hecho, hecho.con_todo, ["/", reverse("obras:obra", args=[b.pk])], fuera=a)
    # El administrador vuelve a abrir una dirección de cada ruta que abrió quien tiene todo: ahí
    # ve lo que solo él puede.
    de_cada_ruta = [urls[0] for urls in hecho.paginas.values()]
    _recorrer(hecho, hecho.admin, ["/", *de_cada_ruta], fuera=a)
    # Las pantallas que solo se abren con una consulta que ninguna liga lleva entera (las de la
    # bandeja y las del lote de una requisición son relativas, `?…`): las abren los dos, aunque
    # su ruta ya tenga sus direcciones con consulta.
    for usuario in (hecho.con_todo, hecho.admin):
        _recorrer(hecho, usuario, a_la_vista, fuera=a, de_entrada=True)
    hecho.nombres_de_arboleda = _nombres_de(b)
    hecho.del_mundo = _del_mundo(hecho)
    return hecho


def _nombres_de(obra) -> list[str]:
    """Lo que nombra a `obra`: su nombre, los folios de sus pedidos, requisiciones, artículos de
    la bolsa y contratos con contratista (los de sus estimaciones llevan el del contrato), y sus
    lotes."""
    pedidos = Pedido.objects.filter(obra=obra, numero__isnull=False).select_related("empresa")
    folios = {p.folio for p in pedidos}
    folios |= {r.folio for r in Requisicion.objects.filter(obra=obra, numero__isnull=False)}
    folios |= {a.folio for a in ArticuloDeLaBolsa.objects.filter(obra=obra)}
    folios |= {c.folio for c in ContratoConContratista.objects.filter(obra=obra)}
    lotes = {lote.nombre for lote in Lote.objects.filter(renglon__presupuesto__obra=obra)}
    return [obra.nombre, *sorted(folios | lotes)]


def _del_mundo(hecho: Barrido) -> frozenset[D]:
    """Las cifras que el recorrido vio con su signo de pesos en las pantallas de quien tiene todo
    y del administrador, como número, sin el cero: las que `importes_en` busca también sin su
    signo, en toda respuesta (en un Excel, como número)."""
    vistas = {
        D(importe.replace("$", "").replace(",", "").strip())
        for respuesta in hecho.de_quien_todo.values()
        if respuesta.es_html
        for importe in _IMPORTE.findall(respuesta.texto)
    }
    return frozenset(vistas - {D(0)})


def _pedido_con_factura(admin, con_todo, obra) -> Pedido:
    """El pedido 7 de la Constructora Obra Demo a María Rosales, en Arboleda: 7 bultos por
    1,800.00 (a 257.1429 cada uno, al centavo) más 288.00 de IVA, con su factura por lo mismo
    ligada. Otra factura suya, de 100.00 más 16.00, queda por ligar: la bandeja ofrece marcarla y
    ligarla."""
    demo = empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=cfdis.RECEPTOR)
    rosales = proveedor_validado(demo, cfdis.EMISOR, PROVEEDOR_DEL_PEDIDO, quien=admin, obra=obra)
    articulo = ArticuloDeLaBolsa.objects.create(
        obra=obra,
        numero=ArticuloDeLaBolsa.objects.filter(obra=obra).count() + 1,
        pedido_por=con_todo,
        descripcion="Cemento gris",
        unidad="bulto",
        cantidad=D(7),
    )
    pedido = Pedido.objects.create(
        obra=obra,
        proveedor=rosales,
        empresa=demo,
        numero=7,
        estado=EstadoDePedido.EMITIDO,
        emitido_en=timezone.now(),
        creado_por=con_todo,
    )
    RenglonDePedido.objects.create(
        pedido=pedido,
        articulo=articulo,
        descripcion=articulo.descripcion,
        unidad=articulo.unidad,
        cantidad=D(7),
        precio=D("257.1429"),
    )
    del_pedido, por_ligar = (
        ("A1.xml", cfdis.factura_por(1, "1800.00", "288.00", fecha="2026-10-20T10:00:00")),
        ("A2.xml", cfdis.factura_por(2, "100.00", "16.00", fecha="2026-10-20T10:00:00")),
    )
    subida, _ = facturas.subir(admin, [del_pedido, por_ligar])
    facturas.ligar(con_todo, subida.comprobante, pedido)
    return pedido


def _para_alcanzar(admin, con_todo, obra, memoria) -> list[str]:
    """Lo que el mundo no trae y abre acciones al recorrido: una requisición enviada de quien
    recorre, con su renglón por pedir (cancelarla, cancelar lo por pedir del insumo o del renglón,
    rechazarlo), y su borrador siguiente con un insumo (quitarlo); un gasto indirecto (corregirlo,
    quitarlo), el token del script vigente (revocarlo), un maistro mayor en la obra (su ficha), un
    anticipo del contrato con el cliente (quitarlo, sobrescribir su amortización en el borrador),
    la firma de autorización de la obra (quitarla) y otras dos obras, sin movimientos, con un mismo
    almacén (separarlas). Da el lote elegido de la requisición enviada,
    donde se cancela y se rechaza su renglón: se abre con su consulta."""
    borrador = requisiciones.borrador_de(con_todo, obra)
    partida = RenglonDeRequisicion.objects.filter(requisicion__obra=obra).first().partida
    cemento = Insumo.objects.get(obra=obra, clave="MAT-CEM")
    requisiciones.agregar(borrador, [partida], cemento, D("4"), motivo="Para el colado")
    requisiciones.enviar(con_todo, borrador)
    siguiente = requisiciones.crear(con_todo, obra)
    requisiciones.agregar(siguiente, [partida], cemento, D("2"), motivo="Para el colado")
    gastos_indirectos.capturar(
        con_todo, obra, "Renta de la bodega", datetime.date(2026, 10, 19), D("1250.00")
    )
    token_del_script.generar(admin)
    maistros.dar_de_alta(admin, "Chuy Ibarra", categoria="Albañil", obras=[obra])
    contratos_con_el_cliente.agregar_anticipo(
        ContratoConElCliente.objects.get(obra=obra),
        numero="AN-1",
        fecha=datetime.date(2026, 10, 5),
        monto=D("5000.00"),
    )
    ficha = _subida(memoria, firmas_de_autorizacion.prefijo(obra), archivos.FIRMAS)
    firmas_de_autorizacion.guardar(admin, obra, cargo="Director de obra", ficha=ficha)
    etapa_1, etapa_2 = crear_obra("Alameda Etapa 1"), crear_obra("Alameda Etapa 2")
    almacenes.conectar(admin, etapa_2, almacenes.de(etapa_1))
    renglon = borrador.renglones.get(insumo=cemento)
    lote = urlencode({"insumo": cemento.pk, "lote": por_insumo.clave_del_lote(renglon)})
    return [f"{reverse('compras:requisicion', args=[borrador.pk])}?{lote}"]


def _en_la_bandeja(admin, con_todo, pedido: Pedido, memoria) -> list[str]:
    """Lo que abre al recorrido las acciones de las facturas, junto al pedido de Arboleda: el
    pedido 8 de la Constructora Obra Demo, de 50 varillas por 10,000.00 más 1,600.00 de IVA, que
    creó el administrador y al que compras ligó una factura de 50,000.00 más 8,000.00 (lo facturado
    de más espera a quien autoriza pedidos en la obra: quien recorre lo autoriza), una factura de
    300.00 más 48.00 que quien recorre marcó como «no es de pedido» (regresarla) y el logo de la
    empresa (quitarlo). Da las pantallas de la bandeja que solo se abren con su consulta: la
    pestaña «Por ligar», con el detalle de la otra factura de 100.00 (marcarla, revisar su estatus
    y, al administrador, sacarla de la app), la de «No son de pedido», con el de la marcada, y el
    pedido de Arboleda en «Pedidos por facturar» con esa factura marcada, la barra desplegada y su
    «Tomar … como SKU» por confirmar (ligarla, revisar el estatus de las marcadas, tomar el SKU)."""
    demo = pedido.empresa
    articulo = ArticuloDeLaBolsa.objects.create(
        obra=pedido.obra,
        numero=ArticuloDeLaBolsa.objects.filter(obra=pedido.obra).count() + 1,
        pedido_por=admin,
        descripcion="Varilla corrugada",
        unidad="pieza",
        cantidad=D(50),
    )
    con_de_mas = Pedido.objects.create(
        obra=pedido.obra,
        proveedor=pedido.proveedor,
        empresa=demo,
        numero=8,
        estado=EstadoDePedido.EMITIDO,
        emitido_en=timezone.now(),
        creado_por=admin,
    )
    RenglonDePedido.objects.create(
        pedido=con_de_mas,
        articulo=articulo,
        descripcion=articulo.descripcion,
        unidad=articulo.unidad,
        cantidad=D(50),
        precio=D("200"),
    )
    subidas = facturas.subir(
        admin,
        [
            ("A3.xml", cfdis.factura_por(3, "50000.00", "8000.00", fecha="2026-10-20T10:00:00")),
            ("A4.xml", cfdis.factura_por(4, "300.00", "48.00", fecha="2026-10-20T10:00:00")),
        ],
    )
    de_mas, no_es_de_pedido = (r.comprobante for r in subidas)
    compras = crear_usuario("compras-del-barrido")
    asignar(compras, "compras", pedido.obra)
    facturas.ligar(compras, de_mas, con_de_mas)
    facturas.marcar(con_todo, no_es_de_pedido)
    ficha = _subida(memoria, empresas.prefijo_del_logo(demo), empresas.LOGOS)
    empresas.poner_logo(admin, demo, ficha)
    por_ligar = Comprobante.objects.get(uuid=cfdis.uuid_de_la_factura(2))
    bandeja = reverse("compras:facturas")
    barra = {
        "empresa": demo.pk,
        "pestana": "pedidos_por_facturar",
        "pedido": pedido.pk,
        "marcada": por_ligar.pk,
        "barra": "desplegada",
        # «Tomar CEM-50 como SKU» de la línea del cemento, que no lo tiene, pulsado: su
        # confirmación (la liga que lo pide sale tras «Comparar las marcadas», un POST).
        "tomar": por_ligar.conceptos.get(no_identificacion="CEM-50").pk,
        "en": comprometido.origen_del_pedido(pedido.renglones.get().articulo).clave,
    }
    return [
        f"{bandeja}?{urlencode({'empresa': demo.pk, 'pestana': 'por_ligar'})}",
        f"{bandeja}?{urlencode({'empresa': demo.pk, 'pestana': 'no_son_de_pedido'})}",
        f"{bandeja}?{urlencode(barra)}",
    ]


def _subida(memoria, prefijo: str, formato) -> str:
    """La ficha de un PNG subido al bucket en memoria, como lo sube el navegador."""
    datos = png(120, 60)
    subida = archivos.subida(prefijo, "image/png", len(datos), formato=formato)
    memoria.subir(subida.url, datos, subida.cabeceras)
    return subida.ficha


def _de_otra_obra(url: str, obra) -> bool:
    """La dirección es de `obra` por su ruta: la casa de la obra o una pantalla de su `obra_pk`."""
    coincide = resolve(urlsplit(url).path)
    if coincide.view_name.startswith("obras:") and coincide.kwargs.get("pk") == obra.pk:
        return True
    return coincide.kwargs.get("obra_pk") == obra.pk


def _recorrer(hecho: Barrido, usuario, inicios: list[str], *, fuera, de_entrada=False) -> None:
    """Sigue las direcciones internas desde `inicios` como `usuario`, sin las de la obra
    `fuera` (donde el intruso sí tiene rol) y a lo más `POR_RUTA` por ruta. Lo que otro
    recorrido ya abrió se vuelve a abrir para seguir sus ligas, sin guardarlo dos veces. Primero
    va lo de las rutas que aún no abre, para que el tope no deje fuera una ruta. Con
    `de_entrada`, los `inicios` se guardan aunque su ruta ya no tenga lugar y, de lo ya guardado,
    solo se vuelven a abrir ellos: lo demás ya se recorrió."""
    cliente = hecho.cliente(usuario)
    nuevas, resto, vistas = deque(inicios), deque(), set()
    sin_tope = set(inicios) if de_entrada else set()
    while (nuevas or resto) and hecho.pedidas < TOPE:
        url = (nuevas or resto).popleft().split("#")[0]
        ruta = ruta_de(url)
        if url in vistas or ruta is None or ruta.startswith(_FUERA) or ruta in NO_PROBADAS:
            continue
        ya_guardada = url in hecho.de_quien_todo
        cabe = url in sin_tope or _cabe(hecho.paginas[ruta], url)
        if _de_otra_obra(url, fuera) or not (ya_guardada or cabe):
            continue
        if de_entrada and ya_guardada and url not in sin_tope:
            continue
        vistas.add(url)
        hecho.pedidas += 1
        respuesta = pedir(cliente, "GET", url)
        siguientes = []
        if respuesta.estado == 302 and respuesta.location.startswith("/"):
            siguientes.append(respuesta.location)
        if respuesta.estado == 405:  # solo se envía
            _guardar(hecho.envios, url)
        if respuesta.estado == 200 and not ya_guardada:
            hecho.paginas[ruta].append(url)
            hecho.de_quien_todo[url] = respuesta
        for atributo, destino in _ligas(respuesta):
            if atributo in _DE_ENVIO or atributo.startswith("data-"):
                _guardar(hecho.envios, destino)
            if atributo not in _DE_ENVIO:
                siguientes.append(destino)
        for siguiente in siguientes:
            ya = siguiente in vistas or ruta_de(siguiente) in hecho.paginas
            (resto if ya else nuevas).append(siguiente)
    hecho.paginas = defaultdict(list, {r: u for r, u in hecho.paginas.items() if u})
    hecho.envios = defaultdict(list, {r: u for r, u in hecho.envios.items() if u})


def _ligas(respuesta: Respuesta) -> list[tuple[str, str]]:
    """Cada dirección interna de una pantalla de 200, con el atributo que la lleva y sin su
    `#fragmento`. La del botón que envía con GET sale como `href`."""
    if respuesta.estado != 200 or not respuesta.es_html:
        return []
    de_consulta = set(_BOTON_DE_CONSULTA.findall(respuesta.texto))
    return [
        ("href" if destino in de_consulta else atributo, unescape(destino).split("#")[0])
        for atributo, destino in _LIGA.findall(respuesta.texto)
        if not destino.startswith(("/static/", "/media/", "//"))
    ]


def _guardar(envios: dict[str, list[str]], url: str) -> None:
    if (ruta := ruta_de(url)) and _cabe(envios[ruta], url):
        envios[ruta].append(url)


def _cabe(ya: list[str], url: str) -> bool:
    """Aún cabe `url` entre las de su ruta: no está, hay menos de `POR_RUTA` y, si lleva
    consulta, menos de `_CON_CONSULTA` con consulta."""
    if url in ya or len(ya) >= POR_RUTA:
        return False
    return "?" not in url or sum("?" in u for u in ya) < _CON_CONSULTA


def faltan_en_la_cobertura(todas, alcanzadas, no_alcanzadas) -> list[str]:
    """Las rutas que el recorrido no alcanzó y que no están en `no_alcanzadas`, con su nombre."""
    return [
        f"{ruta}: el recorrido no la alcanza y no está en NO_ALCANZADAS"
        for ruta in todas
        if ruta not in alcanzadas and ruta not in no_alcanzadas
    ]

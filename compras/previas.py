"""Compras previas: lo que se compró para una obra en curso antes de su fecha de corte.

Compras las sube una sola vez con la plantilla de Excel que descarga de la app y después las
corrige en pantalla. No crean pedidos ni pagos. Descuentan del saldo por requisitar
(`compras.saldo`): con partida de control, de esa partida (y su lote); sin ella, del saldo de la
obra por insumo. Cuentan en el costo real sin lo que de ellas seguía en el almacén al hacer el
inventario inicial (el sobrante, que cuenta cuando sale: `importes`).

La captura nueva en pantalla se guarda una sola vez: su formulario lleva el token del registro
común de formularios ya enviados (`cuentas.doble_envio`, ADR 0032) y es «la compra previa nueva
de esa obra» (`formulario_de_la_nueva`). La carga por plantilla ya se hace una sola vez por obra,
y corregir escribe sobre la misma compra: ninguna de las dos lleva token.

    plantilla(obra) -> bytes                        # .xlsx con las hojas Insumos y Partidas llenas
    cargar(quien, obra, archivo) -> [CompraPrevia]  # ArchivoConErrores: nada se carga
    insumo_por_clave(catalogo, clave) -> Insumo      # el de la captura en pantalla
    guardar(quien, obra, datos, compra=None, *, token=None)  # capturar o corregir una en
                                                    # pantalla; token: el de la captura nueva
    formulario_de_la_nueva(obra) -> Formulario      # el de la captura nueva en el registro común
    quitar(quien, compra)
    de(obra) -> QuerySet[CompraPrevia]
    importes(obra, al) -> Importes                  # sin IVA, con fecha a más tardar `al`, sin
                                                    # el sobrante del inventario inicial
    precio_por_insumo(obra) -> {pk del insumo: Decimal}   # por unidad de Opus (#44, #49)

Una fila (del archivo o de la pantalla) es un dict con las llaves de
`libro_de_previas.COLUMNAS`: clave, cantidad, unidad, factor, precio, fecha, proveedor,
referencia y, opcionales, presupuesto, lote y partida (los nombres de la hoja Partidas; en
pantalla, `partida` puede ser la `PartidaDeControl`). La unidad es la de Opus, una unidad de compra
que aplica al insumo o una nueva, que pide factor y se da de alta para la clave al cargar. Los
nombres se comparan como en el catálogo de unidades (`almacen.unidades`): uno que no está y se
parece a otro (del catálogo o de una fila anterior) se rechaza, y uno nuevo entra al catálogo. Una
unidad que la clave ya tiene no admite otro factor: el mensaje manda a proponer la corrección en
la página de unidades. En pantalla, el insumo se elige antes que lo demás (`insumo_por_clave`) y la
unidad, en el selector: la de Opus o una que le aplica, por su nombre y sin factor (la nueva se da
de alta antes, con «Otra unidad…»). Al corregir, también la que la compra ya tenía, por su pk en
`unidad_de_compra`, aunque haya dejado de aplicar: conserva el nombre y el factor guardados.
"""

import datetime
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import cached_property

from django.db import transaction
from django.db.models import F, QuerySet, Sum
from django.urls import reverse

from almacen import conteos, unidades
from almacen.cifras import exacta
from almacen.models import TipoDeDocumento, UnidadDeCompra
from compras import libro_de_previas, proveedores
from compras.models import CompraPrevia, es_requisitable
from cuentas import doble_envio
from obras.models import Obra
from presupuesto import vigente
from presupuesto.models import Insumo, PartidaDeControl

# La regla de la cantidad y del precio, la misma en la carga del archivo y en la pantalla: se
# redondean, la mitad hacia arriba, a los decimales con que se guardan, y después piden al menos
# el mínimo. El cero y lo negativo se rechazan antes, con su propio mensaje.
DECIMALES_DE_LA_CANTIDAD = CompraPrevia._meta.get_field("cantidad").decimal_places
DECIMALES_DEL_PRECIO = CompraPrevia._meta.get_field("precio").decimal_places
MINIMO = Decimal("0.0001")
# {llave de la fila, que en pantalla es también su campo: (cómo la nombran los mensajes, decimales)}
_SU_NOMBRE_Y_SUS_DECIMALES = {
    "cantidad": ("la cantidad", DECIMALES_DE_LA_CANTIDAD),
    "precio": ("el precio", DECIMALES_DEL_PRECIO),
}

SEPARADOR = f" {chr(0x203A)} "  # entre los agrupadores de la ruta de una partida
# Una compra previa sin partida: en su selector y en el grupo de la lista.
A_NIVEL_OBRA = "A nivel obra (sin partida)"

# La clase de la captura nueva en el registro común de formularios ya enviados.
_COMPRA_PREVIA_NUEVA = "compra previa nueva"


@dataclass(frozen=True)
class PartidaConNombre:
    """Una partida de control vigente con los nombres con que se escribe en la plantilla."""

    presupuesto: str
    lote: str  # vacío sin lotes
    # Los agrupadores debajo del lote (o del catálogo) hasta la partida; la de varios conceptos,
    # hasta su agrupador, y su nombre corto.
    ruta: str
    partida: PartidaDeControl

    @property
    def nombres(self) -> tuple[str, str, str]:
        return (self.presupuesto, self.lote, self.ruta)


@dataclass
class Catalogo:
    """Lo que una fila puede nombrar en una obra: insumos, sus unidades de compra y partidas."""

    insumos: list[Insumo]  # requisitables de los presupuestos vigentes, por clave
    otras_claves: set[str]  # de los vigentes, pero no se compran (mano de obra, `(%)mo`)
    unidades: dict[int, list[UnidadDeCompra]]  # por pk del insumo
    partidas: list[PartidaConNombre]  # en el orden de los presupuestos y del árbol
    _por_clave: dict[str, Insumo] = field(init=False, repr=False)
    _por_nombres: dict[tuple[str, str, str], PartidaConNombre] = field(init=False, repr=False)

    def __post_init__(self):
        self._por_clave = {_llave(i.clave): i for i in self.insumos}
        self._por_nombres = {tuple(map(_llave, p.nombres)): p for p in self.partidas}

    @classmethod
    def de(cls, obra) -> "Catalogo":
        insumos: dict[int, Insumo] = {}
        otras: set[str] = set()
        partidas: list[PartidaConNombre] = []
        for presupuesto in vigente.lista_de_presupuestos(obra).en_orden:
            for explotado in vigente.explosion_del_presupuesto(presupuesto):
                if explotado.cantidad is not None and es_requisitable(explotado.insumo):
                    insumos[explotado.insumo.pk] = explotado.insumo
                else:
                    otras.add(_llave(explotado.insumo.clave))
            partidas.extend(_con_nombre(presupuesto))
        de_compra = unidades.por_insumo(insumos.values())
        return cls(sorted(insumos.values(), key=lambda i: i.clave), otras, de_compra, partidas)

    def insumo(self, clave: str) -> Insumo | None:
        return self._por_clave.get(_llave(clave))

    def unidad(self, insumo: Insumo, nombre: str) -> UnidadDeCompra | None:
        """La unidad de compra que aplica a `insumo` y se llama `nombre` (como en el catálogo)."""
        suyas = self.unidades.get(insumo.pk, [])
        return next((u for u in suyas if unidades.mismo_nombre(u.nombre, nombre)), None)

    @cached_property
    def nombres_de_unidad(self) -> list[str]:
        """El catálogo de unidades (`unidades.catalogo`), una vez por carga."""
        return unidades.catalogo()

    def partida(self, presupuesto: str, lote: str, ruta: str) -> PartidaConNombre | None:
        return self._por_nombres.get((_llave(presupuesto), _llave(lote), _llave(ruta)))

    def con_nombre(self, partida: PartidaDeControl) -> PartidaConNombre | None:
        return next((p for p in self.partidas if p.partida.pk == partida.pk), None)


def plantilla(obra) -> bytes:
    """La plantilla para subir las compras previas de la obra, con sus insumos y partidas."""
    catalogo = Catalogo.de(obra)
    insumos = [
        (
            i.clave,
            i.descripcion,
            i.unidad,
            "; ".join(str(u) for u in catalogo.unidades.get(i.pk, [])),
        )
        for i in catalogo.insumos
    ]
    partidas = [p.nombres for p in catalogo.partidas]
    return libro_de_previas.escribir(obra.nombre, obra.fecha_de_corte, insumos, partidas)


def _con_nombre(presupuesto) -> list[PartidaConNombre]:
    """Las partidas vigentes del presupuesto con su ruta; la de varios conceptos, la de su
    agrupador seguida de su nombre corto, que la distingue de otra del mismo agrupador. Si dos se
    llaman igual en el mismo lote, la segunda lleva « (2)» y así."""
    vistas: dict[tuple[str, str], int] = {}
    con_nombre = []
    for partida, nodos in vigente.rutas_en_el_lote(presupuesto).items():
        partes = [" ".join(p for p in (n.clave, n.descripcion) if p) for n in nodos]
        if partida.es_de_varios_conceptos:
            partes.append(partida.nombre_corto)
        ruta = SEPARADOR.join(partes)
        lote = partida.lote.nombre if partida.lote else ""
        vistas[(lote, ruta)] = vistas.get((lote, ruta), 0) + 1
        if vistas[(lote, ruta)] > 1:
            ruta = f"{ruta} ({vistas[(lote, ruta)]})"
        con_nombre.append(PartidaConNombre(presupuesto.nombre, lote, ruta, partida))
    return con_nombre


# Carga del archivo y captura en pantalla.


@dataclass(frozen=True)
class ErrorDeFila:
    fila: int | None  # None: del archivo completo
    mensaje: str
    liga: str = ""  # la página donde se resuelve, si es otra: la de unidades de la clave
    campo: str = ""  # en pantalla, el campo bajo el que se pinta (vacío: con los generales)

    def __str__(self) -> str:
        return self.mensaje if self.fila is None else f"Fila {self.fila}: {self.mensaje}"


class _Errores:
    """Lo que tiene mal una fila (`numero`; None si se captura en pantalla), cada cosa con la
    página donde se resuelve, si es otra (`liga`), y el campo de la pantalla al que toca, si es
    uno (`campo`)."""

    def __init__(self, numero: int | None):
        self.numero = numero
        self.de_la_fila: list[ErrorDeFila] = []

    def anotar(self, mensaje: str, *, liga: str = "", campo: str = "") -> None:
        self.de_la_fila.append(ErrorDeFila(self.numero, mensaje, liga, campo))

    def __bool__(self) -> bool:
        return bool(self.de_la_fila)


class ArchivoConErrores(Exception):
    """El archivo no se cargó: `errores` dice qué corregir y en qué fila."""

    def __init__(self, errores: list[ErrorDeFila]):
        super().__init__("; ".join(str(e) for e in errores))
        self.errores = errores


class CompraRechazada(Exception):
    """La compra capturada en pantalla no se guardó: `errores` dice qué corregir y, si toca a uno,
    bajo qué campo se pinta (`ErrorDeFila.campo`)."""

    def __init__(self, errores: list[ErrorDeFila]):
        super().__init__(" ".join(e.mensaje for e in errores))
        self.errores = errores


@dataclass
class _Revisada:
    insumo: Insumo
    cantidad: Decimal
    unidad: str
    factor: Decimal
    unidad_de_compra: UnidadDeCompra | None
    precio: Decimal
    fecha: datetime.date
    proveedor: str
    referencia: str
    partida: PartidaDeControl | None


@dataclass
class _Nuevas:
    """Lo nuevo que trajeron las filas anteriores del archivo: las unidades que la clave aún no
    tiene, {(pk del insumo, nombre normalizado): (factor, fila)}, y los nombres que aún no están
    en el catálogo de unidades, {nombre como lo escribió la primera: fila}."""

    unidades: dict[tuple[int, str], tuple[Decimal, int]] = field(default_factory=dict)
    nombres: dict[str, int | None] = field(default_factory=dict)


def ya_se_cargaron(obra) -> bool:
    return CompraPrevia.objects.filter(obra=obra).exists()


@transaction.atomic
def cargar(quien, obra, archivo) -> list[CompraPrevia]:
    """Carga las compras previas del archivo, todas o ninguna. Se hace una vez por obra: después
    se corrigen en pantalla. `ArchivoConErrores` si algo está mal (o si ya se cargaron)."""
    Obra.objects.select_for_update(of=("self",)).get(pk=obra.pk)
    if ya_se_cargaron(obra):
        mensaje = "Las compras previas de la obra ya se cargaron: corrígelas en pantalla."
        raise ArchivoConErrores([ErrorDeFila(None, mensaje)])
    try:
        filas = libro_de_previas.leer(archivo)
    except libro_de_previas.LibroIlegible as error:
        raise ArchivoConErrores([ErrorDeFila(None, str(error))]) from None
    if not filas:
        raise ArchivoConErrores([ErrorDeFila(None, "El archivo no trae compras previas.")])
    catalogo = Catalogo.de(obra)
    nuevas = _Nuevas()
    revisadas, errores = [], []
    for numero, fila in filas:
        revisada, de_la_fila = _revisar(obra, catalogo, fila, nuevas, numero)
        errores += de_la_fila.de_la_fila
        revisadas.append((numero, revisada))
    if errores:
        raise ArchivoConErrores(errores)
    alta = _Alta(quien)
    return [_guardar(alta, obra, r, CompraPrevia(fila=numero)) for numero, r in revisadas]


@transaction.atomic
def guardar(
    quien,
    obra,
    datos: dict,
    compra: CompraPrevia | None = None,
    *,
    catalogo: Catalogo | None = None,
    token=None,
) -> CompraPrevia:
    """Captura una compra previa en pantalla o corrige `compra`, con las reglas del archivo.
    Al corregirla puede conservar su partida de control aunque se haya retirado; cambiarla solo
    admite partidas vigentes. También su unidad de compra, que se pide por su pk
    (`datos["unidad_de_compra"]`): la conserva aunque haya dejado de aplicar, con el nombre y el
    factor guardados en ella (ADR 0019); cambiarla solo admite las que aplican. `CompraRechazada`
    si algo está mal.

    `catalogo` es el de la obra que la pantalla ya armó en la misma petición, para no recorrer
    otra vez la explosión de cada presupuesto vigente; sin él, se arma aquí. Pasarlo de mano en
    mano, lo que #599 quitó de avance y programa, aquí vale: lo leído no sale de esta petición ni
    de este module.

    `token`: el de la captura nueva (`formulario_de_la_nueva`), que se aparta en el registro
    común como lo primero, porque no hay documento que bloquear. Si ese formulario ya lo apartó,
    lanza `doble_envio.YaSeEnvio` sin guardar nada, y si lo apartó otro, `doble_envio.Caduco`.
    Un rechazo deshace lo apartado. No anota nada: el segundo envío lleva a la lista de la obra.
    Sin token no aparta nada. Corregir escribe sobre la misma compra y no lleva token."""
    if token is not None and compra is not None:
        raise ValueError("Corregir una compra previa no lleva token: es el de la captura nueva.")
    doble_envio.apartar(token, formulario_de_la_nueva(obra), quien)
    conservable = compra.partida if compra else None
    pedida = datos.get("unidad_de_compra")
    con_su_unidad = compra if compra and pedida and pedida == compra.unidad_de_compra_id else None
    revisada, errores = _revisar(
        obra, catalogo or Catalogo.de(obra), datos, _Nuevas(), None, conservable, con_su_unidad
    )
    if errores:
        raise CompraRechazada(errores.de_la_fila)
    return _guardar(_Alta(quien), obra, revisada, compra or CompraPrevia())


def formulario_de_la_nueva(obra) -> doble_envio.Formulario:
    """El formulario de la captura nueva de compras previas de `obra`, en el registro común."""
    return doble_envio.Formulario(_COMPRA_PREVIA_NUEVA, obra.pk)


def insumo_por_clave(catalogo: Catalogo, clave: str) -> Insumo:
    """El insumo que nombra `clave` al capturar en pantalla, antes que lo demás: de él salen las
    unidades que se ofrecen. `CompraRechazada` con el mensaje de una fila si falta, no se compra o
    no está en los presupuestos vigentes de la obra."""
    errores = _Errores(None)
    insumo = _insumo(catalogo, clave, errores)
    if errores:
        raise CompraRechazada(errores.de_la_fila)
    return insumo


def quitar(quien, compra: CompraPrevia) -> None:
    compra.delete()


def con_sin_partida(obra, insumos) -> set[int]:
    """De los `insumos`, los pk de los que tienen compras previas a nivel obra (la requisición
    muestra su saldo de la obra), en una sola consulta para todos."""
    return set(
        CompraPrevia.objects.filter(obra=obra, insumo__in=insumos, partida=None)
        .values_list("insumo", flat=True)
        .distinct()
    )


def de(obra) -> QuerySet[CompraPrevia]:
    return CompraPrevia.objects.filter(obra=obra).select_related(
        "insumo", "proveedor", *vigente.para_nombrar(partida="partida", lote="lote")
    )


@dataclass(frozen=True)
class Importes:
    """Lo comprado antes de la app a una fecha, sin IVA, sin lo que de ello seguía en el almacén
    al hacer el inventario inicial: con partida de control, por (pk de la partida, pk de su
    lote), el de la compra; sin ella, junto. Aparte, `comprado` (las compras enteras) y
    `descontado` (el sobrante): las dos partes suman `comprado - descontado`, exacto."""

    por_partida: dict[tuple[int, int | None], Decimal]
    sin_partida: Decimal
    comprado: Decimal
    descontado: Decimal

    @property
    def con_partida(self) -> Decimal:
        return sum(self.por_partida.values(), Decimal(0))


# Lo que se descuenta a cada compra, menos a la última del insumo, que se lleva lo que falta: a la
# precisión de su importe (los decimales de la cantidad más los del precio), para que lo que le
# queda no gane decimales y las partes sumen exacto lo descontado.
_PRECISION_DEL_IMPORTE = Decimal(1).scaleb(-(DECIMALES_DE_LA_CANTIDAD + DECIMALES_DEL_PRECIO))


def importes(obra, al: datetime.date) -> Importes:
    """Cantidad × precio de las compras previas de la obra con fecha a más tardar `al`, menos su
    sobrante del inventario inicial registrado a más tardar `al`
    (`conteos.sobrante_del_inventario_inicial`): material de ellas que aún no se consumía y que
    cuenta cuando sale. Por insumo se descuenta el importe con que entró el sobrante, hasta lo
    comprado del insumo, repartido entre sus compras por su importe (no por su cantidad: las de un
    insumo pueden ir en unidades distintas). Un insumo sin sobrante (sin inventario inicial, sin
    diferencia o con faltante) no descuenta nada; si sus compras previas se capturaron después del
    cierre, se descuenta lo que valió su sobrante, que entró a su costo de Opus. Hasta tres
    consultas; una sin compras previas."""
    compras = CompraPrevia.objects.filter(obra=obra, fecha__lte=al).order_by("insumo", "pk")
    de_cada_insumo: dict[int, list[tuple[tuple[int, int | None] | None, Decimal]]] = {}
    for insumo, partida, lote, cantidad, precio in compras.values_list(
        "insumo", "partida", "lote", "cantidad", "precio"
    ):
        imputacion = None if partida is None else (partida, lote)
        de_cada_insumo.setdefault(insumo, []).append((imputacion, cantidad * precio))
    sobrantes = conteos.sobrante_del_inventario_inicial(obra) if de_cada_insumo else {}
    por_partida: dict[tuple[int, int | None], Decimal] = {}
    sin_partida = comprado = descontado = Decimal(0)
    for insumo, suyas in de_cada_insumo.items():
        del_insumo = sum((importe for _, importe in suyas), Decimal(0))
        sobrante = sobrantes.get(insumo)
        descuento = Decimal(0)
        if sobrante is not None and sobrante.registrado <= al:
            descuento = min(sobrante.importe, del_insumo)
        comprado += del_insumo
        descontado += descuento
        partes = _repartido(descuento, [importe for _, importe in suyas], del_insumo)
        for (imputacion, importe), parte in zip(suyas, partes, strict=True):
            if imputacion is None:
                sin_partida += importe - parte
            else:
                por_partida[imputacion] = por_partida.get(imputacion, Decimal(0)) + importe - parte
    return Importes(por_partida, sin_partida, comprado, descontado)


def _repartido(monto: Decimal, importes: list[Decimal], total: Decimal) -> list[Decimal]:
    """`monto` repartido en proporción a `importes` (que suman `total`): sus partes suman
    `monto` exacto, porque la última se lleva lo que falta."""
    if not monto:
        return [Decimal(0)] * len(importes)
    partes = [
        (monto * importe / total).quantize(_PRECISION_DEL_IMPORTE, ROUND_HALF_UP)
        for importe in importes[:-1]
    ]
    return [*partes, monto - sum(partes, Decimal(0))]


def precio_por_insumo(obra) -> dict[int, Decimal]:
    """El precio de las compras previas de cada insumo de la obra, por unidad de Opus y sin IVA:
    promedio ponderado (importe entre cantidad en unidad de Opus). Solo los que tienen."""
    sumas = (
        CompraPrevia.objects.filter(obra=obra)
        .values("insumo")
        .annotate(importe=Sum(F("cantidad") * F("precio")), cantidad=Sum("cantidad_en_opus"))
    )
    return {s["insumo"]: s["importe"] / s["cantidad"] for s in sumas}


class _Alta:
    """Da de alta (una sola vez por nombre) los proveedores y las unidades nuevas al guardar."""

    def __init__(self, quien):
        self.quien = quien
        self._unidades: dict[tuple[int, str], UnidadDeCompra] = {}

    def proveedor(self, nombre: str):
        return proveedores.obtener_o_dar_de_alta(self.quien, nombre) if nombre else None

    def unidad(self, insumo: Insumo, nombre: str, factor: Decimal) -> UnidadDeCompra:
        llave = (insumo.pk, unidades.normalizado(nombre))
        if llave not in self._unidades:
            self._unidades[llave] = unidades.definir(self.quien, insumo, nombre, factor)
        return self._unidades[llave]


def _guardar(alta: _Alta, obra, r: _Revisada, compra: CompraPrevia) -> CompraPrevia:
    de_compra = r.unidad_de_compra
    if de_compra is None and not unidades.mismo_nombre(r.unidad, r.insumo.unidad):
        de_compra = alta.unidad(r.insumo, r.unidad, r.factor)
    compra.obra = obra
    compra.insumo = r.insumo
    # Ya pasó por `_revisar`: es una que aplica o la que ya tenía.
    en = unidades.al_reabrir(de_compra, r.insumo, compra)
    compra.unidad = en.nombre_en(r.insumo)
    compra.factor = en.factor
    compra.unidad_de_compra = de_compra
    compra.cantidad = r.cantidad
    compra.precio = r.precio
    compra.fecha = r.fecha
    compra.proveedor = alta.proveedor(r.proveedor)
    compra.referencia = r.referencia
    if compra.pk is None or compra.partida_id != (r.partida.pk if r.partida else None):
        # Al capturarla o al cambiarla de partida, el lote de hoy de la partida; corregir lo
        # demás (el precio, la cantidad) le deja el suyo aunque la partida cambie de lote.
        compra.lote = r.partida.lote if r.partida else None
    compra.partida = r.partida
    if compra.pk is None:
        compra.capturada_por = alta.quien
    compra.save()
    unidades.anotar(r.insumo, TipoDeDocumento.COMPRA_PREVIA, de_compra)
    return compra


def _revisar(
    obra,
    catalogo: Catalogo,
    fila: dict,
    nuevas: _Nuevas,
    numero: int | None,
    conservable: PartidaDeControl | None = None,
    con_su_unidad: CompraPrevia | None = None,
):
    """La fila revisada y lo que tiene mal (`_Errores`, vacío si está limpia).

    `nuevas` lleva las unidades y los nombres nuevos que ya trajeron filas anteriores.
    `conservable`: la partida que ya tiene la compra que se corrige, que se admite aunque esté
    retirada. `con_su_unidad`: la compra que se corrige sin cambiarle la unidad de compra, que se
    admite (si sigue en su insumo) aunque haya dejado de aplicar."""
    errores = _Errores(numero)
    insumo = _insumo(catalogo, fila.get("clave"), errores)
    cantidad = _cantidad_o_precio(fila, "cantidad", errores)
    if con_su_unidad is not None and insumo is not None and insumo.pk == con_su_unidad.insumo_id:
        en = con_su_unidad.su_unidad
        unidad, factor, de_compra = en.nombre, en.factor, con_su_unidad.unidad_de_compra
    else:
        unidad, factor, de_compra = _unidad(catalogo, insumo, fila, nuevas, numero, errores)
    precio = _cantidad_o_precio(fila, "precio", errores)
    fecha = _fecha(obra, fila.get("fecha"), errores)
    proveedor = _texto(fila.get("proveedor"))
    if len(proveedor) > 200:
        errores.anotar("El nombre del proveedor es muy largo (más de 200 letras).")
    referencia = _texto(fila.get("referencia"))
    if len(referencia) > 100:
        errores.anotar("La referencia es muy larga (más de 100 letras).")
    partida = _partida(catalogo, fila, errores, conservable)
    if errores:
        return None, errores
    revisada = _Revisada(
        insumo, cantidad, unidad, factor, de_compra, precio, fecha, proveedor, referencia, partida
    )
    return revisada, errores


def _insumo(catalogo: Catalogo, valor, errores: _Errores) -> Insumo | None:
    clave = _texto(valor)
    if not clave:
        errores.anotar("Falta la clave del insumo.")
        return None
    insumo = catalogo.insumo(clave)
    if insumo is None and _llave(clave) in catalogo.otras_claves:
        errores.anotar(f"«{clave}» no es un insumo que se compre (mano de obra o en porcentaje).")
    elif insumo is None:
        errores.anotar(f"La clave «{clave}» no existe en los presupuestos vigentes de la obra.")
    return insumo


def _unidad(catalogo: Catalogo, insumo, fila: dict, nuevas: _Nuevas, numero, errores: _Errores):
    """(nombre, factor, unidad de compra que ya existe o None). Los nombres se comparan como en
    el catálogo de unidades; uno que no está y se parece a otro se rechaza. Una unidad nueva
    para la clave queda anotada en `nuevas` con su factor y su fila."""
    nombre = _texto(fila.get("unidad"))
    factor = None
    if _tiene_algo(fila.get("factor")):
        factor = _numero(fila.get("factor"), "el factor", errores, decimales=10)
        if factor is None:
            return nombre, None, None
    if not nombre:
        errores.anotar("Falta la unidad.")
        return nombre, None, None
    if insumo is None:
        return nombre, None, None
    if unidades.mismo_nombre(nombre, insumo.unidad):
        if factor is not None and factor != 1:
            errores.anotar(
                f"«{insumo.unidad}» es la unidad de Opus de {insumo.clave}: su factor es 1."
            )
        return insumo.unidad, Decimal(1), None
    existente = catalogo.unidad(insumo, nombre)
    if existente is not None:
        if factor is not None and factor != existente.factor:
            mensaje = (
                f"La unidad «{existente.nombre}» de {insumo.clave} ya existe con factor "
                f"{exacta(existente.factor)}: deja vacío el factor o, si está mal, propón la "
                f"corrección en la página de unidades de {insumo.clave}."
            )
            errores.anotar(mensaje, liga=_unidades_de(insumo))
        return existente.nombre, existente.factor, existente
    llave = (insumo.pk, unidades.normalizado(nombre))
    anterior = nuevas.unidades.get(llave)
    if anterior is None:
        conocidos = [*catalogo.nombres_de_unidad, *nuevas.nombres]
        if parecidos := unidades.parecidos(nombre, entre=conocidos):
            mensaje = _se_parece(nombre, parecidos, nuevas.nombres, insumo)
            errores.anotar(mensaje, liga=_unidades_de(insumo))
            return nombre, None, None
        if not any(unidades.mismo_nombre(n, nombre) for n in conocidos):
            nuevas.nombres[nombre] = numero
        if factor is None:
            errores.anotar(
                f"«{nombre}» es una unidad nueva para {insumo.clave}: falta su factor a "
                f"{insumo.unidad}."
            )
            return nombre, None, None
        nuevas.unidades[llave] = (factor, numero)
    elif factor is None:
        factor = anterior[0]
    elif factor != anterior[0]:
        errores.anotar(
            f"La unidad «{nombre}» de {insumo.clave} viene con factor {exacta(anterior[0])} en la "
            f"fila {anterior[1]}."
        )
    return nombre, factor, None


def _se_parece(nombre: str, parecidos: list[str], del_archivo: dict, insumo) -> str:
    """El rechazo de un nombre que se parece a otros; los de filas anteriores, con su fila."""
    cuales = " y ".join(
        f"«{n}»" + (f" (fila {del_archivo[n]})" if n in del_archivo else "") for n in parecidos
    )
    usa = "ese nombre" if len(parecidos) == 1 else "uno de esos nombres"
    mensaje = (
        f"«{nombre}» se parece a {cuales}: usa {usa} o, si es otra unidad, dala de alta antes en "
        f"la página de unidades de {insumo.clave}."
    )
    return mensaje


def _unidades_de(insumo: Insumo) -> str:
    return reverse("compras:unidades", args=[insumo.pk])


def _partida(
    catalogo: Catalogo, fila: dict, errores: _Errores, conservable: PartidaDeControl | None
) -> PartidaDeControl | None:
    valor = fila.get("partida")
    if isinstance(valor, PartidaDeControl):
        if conservable is not None and valor.pk == conservable.pk:
            return conservable  # conservarla no la cambia, aunque se haya retirado
        if catalogo.con_nombre(valor) is None:
            errores.anotar(f"La partida de control «{valor}» ya no está en el presupuesto vigente.")
            return None
        return valor
    presupuesto, lote, ruta = (_texto(fila.get(k)) for k in ("presupuesto", "lote", "partida"))
    if not (presupuesto or lote or ruta):
        return None
    if not ruta:
        errores.anotar("Falta la partida de control (o deja vacíos el presupuesto y el lote).")
        return None
    encontrada = catalogo.partida(presupuesto, lote, ruta)
    if encontrada is None:
        donde = f"«{presupuesto}»" + (f", lote «{lote}»" if lote else "")
        errores.anotar(f"No hay partida de control «{ruta}» en {donde} (ver la hoja Partidas).")
        return None
    return encontrada.partida


def _fecha(obra, valor, errores: _Errores) -> datetime.date | None:
    if not _tiene_algo(valor):
        errores.anotar("Falta la fecha.")
        return None
    fecha = _como_fecha(valor)
    if fecha is None:
        errores.anotar(f"La fecha «{_texto(valor)}» no es válida (usa año-mes-día).")
    elif fecha >= obra.fecha_de_corte:
        errores.anotar(
            f"La fecha {fecha:%Y-%m-%d} no es anterior a la fecha de corte de la obra "
            f"({obra.fecha_de_corte:%Y-%m-%d})."
        )
        return None
    return fecha


def _como_fecha(valor) -> datetime.date | None:
    if isinstance(valor, datetime.datetime):
        return valor.date()
    if isinstance(valor, datetime.date):
        return valor
    if isinstance(valor, int | float):  # número de serie de Excel en una celda sin formato
        try:
            return (datetime.datetime(1899, 12, 30) + datetime.timedelta(days=valor)).date()
        except OverflowError:
            return None
    texto = _texto(valor)
    for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.datetime.strptime(texto, formato).date()
        except ValueError:
            pass
    return None


def _cantidad_o_precio(fila: dict, campo: str, errores: _Errores) -> Decimal | None:
    """La cantidad o el precio de la fila (`campo`: su llave y, en pantalla, su campo), con su
    regla: sus decimales y el mínimo."""
    nombre, decimales = _SU_NOMBRE_Y_SUS_DECIMALES[campo]
    return _numero(
        fila.get(campo), nombre, errores, decimales=decimales, minimo=MINIMO, campo=campo
    )


def _numero(
    valor,
    nombre: str,
    errores: _Errores,
    *,
    decimales: int,
    minimo: Decimal | None = None,
    campo: str = "",
) -> Decimal | None:
    """`valor` redondeado a `decimales`, la mitad hacia arriba; None si falta, no es un número,
    no es mayor que cero, es demasiado grande o, ya redondeado, queda debajo de `minimo`. Lo que
    tiene mal va a `errores`, todo para el `campo` de la pantalla."""

    def rechazar(mensaje: str) -> None:
        errores.anotar(mensaje, campo=campo)

    con_mayuscula = f"{nombre[0].upper()}{nombre[1:]}"
    if not _tiene_algo(valor):
        rechazar(f"Falta {nombre}.")
        return None
    try:
        if isinstance(valor, float):
            numero = Decimal(repr(valor))
        elif isinstance(valor, int | Decimal):
            numero = Decimal(valor)
        else:
            numero = Decimal(_texto(valor).replace("$", "").replace(",", "").replace(" ", ""))
        if not numero.is_finite():
            raise InvalidOperation
    except InvalidOperation:
        rechazar(f"{con_mayuscula} «{_texto(valor)}» no es un número.")
        return None
    if numero <= 0:
        rechazar(f"{con_mayuscula} debe ser mayor que cero.")
        return None
    if numero.adjusted() >= 13:
        rechazar(f"{con_mayuscula} es demasiado grande.")
        return None
    redondeado = numero.quantize(Decimal(1).scaleb(-decimales), rounding=ROUND_HALF_UP)
    if minimo is not None and redondeado < minimo:
        rechazar(f"{con_mayuscula} debe ser al menos {exacta(minimo)}.")
        return None
    return redondeado


def _texto(valor) -> str:
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    return " ".join(str(valor).split())


def _tiene_algo(valor) -> bool:
    return bool(_texto(valor))


def _llave(texto) -> str:
    return _texto(texto).lower()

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
                                                    # pantalla; token: el de la captura nueva;
                                                    # corregir deja renglón en el historial
    formulario_de_la_nueva(obra) -> Formulario      # el de la captura nueva en el registro común
    quitar(quien, compra)                           # deja renglón en el historial
    de(obra) -> QuerySet[CompraPrevia]
    importes(obra, al) -> Importes                  # sin IVA, con fecha a más tardar `al`, sin
                                                    # el sobrante del inventario inicial
    importes_de(obras, al) -> {obra_pk: Importes}   # los de varias, en las mismas consultas
    precio_por_insumo(obra) -> {pk del insumo: Decimal}   # por unidad de Opus (#44, #49)
    por_obra_y_clave(obras) -> {(obra_pk, clave): ComprasPrevias}   # .cantidad, en unidad de Opus,
                                                    # e .importe: las reparte el inventario inicial

Una fila (del archivo o de la pantalla) es un dict con las llaves de
`libro_de_previas.COLUMNAS`: clave, cantidad, unidad, factor, precio, fecha, proveedor,
referencia y, opcionales, presupuesto, lote y partida (los nombres de la hoja Partidas; en
pantalla, `partida` puede ser la `PartidaDeControl`). La unidad es la de Opus, una unidad de compra
que aplica al insumo o una nueva, que pide factor y se da de alta para la clave al cargar. Los
nombres se comparan como en el catálogo de unidades (`almacen.unidades`): uno que no está y se
parece a otro (del catálogo o de una fila anterior) se rechaza, y uno nuevo entra al catálogo. El
nombre, ya comparado, lleva a lo más las letras de su columna (`LARGO_DE_LA_UNIDAD`), y el nuevo,
también como se escribió, porque así entra al catálogo; lo escrito se compara hasta
`LARGO_DE_LA_UNIDAD_ESCRITA`, y sin nombre que comparar (puros puntos) falta la unidad. Un
archivo trae a lo más `UNIDADES_NUEVAS_POR_ARCHIVO` nombres que no están en el catálogo (con más,
el rechazo manda a agregarlos antes en el catálogo de unidades), y el rechazo de uno que se
parece a otros cita a lo más `PARECIDOS_QUE_SE_CITAN`. Cada nombre se normaliza una vez por fila:
los del catálogo y los de las filas anteriores se guardan ya normalizados. La cantidad, en unidad
de Opus (por su factor), cabe en lo que guarda la compra (`_TOPE_EN_OPUS`). Una
unidad que la clave ya tiene no admite otro factor: el mensaje manda a proponer la corrección en
la página de unidades. En pantalla, el insumo se elige antes que lo demás (`insumo_por_clave`) y la
unidad, en el selector: la de Opus o una que le aplica, por su nombre y sin factor (la nueva se da
de alta antes, con «Otra unidad…»). Al corregir, también la que la compra ya tenía, por su pk en
`unidad_de_compra`, aunque haya dejado de aplicar: conserva el nombre y el factor guardados.

Corregir una compra previa y quitarla quedan en el historial de cambios: quién, la obra, el insumo y
lo que decía antes y después, con el precio solo en el detalle (es un monto), marcado en sus
«montos»: sus cifras las ve en el historial quien ve costos en la obra (al quitarla, el precio que
tenía). Guardarla sin cambiar
nada no deja renglón. La compra sigue a nombre de quien la capturó (`capturada_por`). Las dos toman
antes la compra (ADR 0010), para que el renglón diga lo que de verdad había.

La carga revisa cada fila sin preguntarle nada a la base y guarda juntas las compras del archivo
(`_guardar_juntas`), con sus proveedores y sus unidades de compra nuevas dados de alta también
juntos (`proveedores.obtener_o_dar_de_alta_varios`, `unidades.definir_varias`). La obra está
tomada mientras tanto, y a la base se le pide lo mismo traiga el archivo las filas, los
proveedores distintos y las claves con unidad nueva que traiga, salvo una tanda más por cada mil
que se guardan.

Capturar una nueva toma la obra (ADR 0010), como la carga, y la revisa con la fecha de corte que
tiene ya tomada: cambiarla (`obras.parametros`) también la toma, así que ninguna compra previa queda
con fecha del día de corte o posterior. Corregir no la necesita: la obra que tiene una compra previa
ya no cambia su fecha de corte.
"""

import datetime
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from functools import cached_property
from itertools import islice

from django.db import transaction
from django.db.models import F, QuerySet, Sum
from django.urls import reverse

from almacen import conteos, libro, unidades
from almacen.cifras import exacta, sin_coma_de_miles
from almacen.models import TipoDeDocumento, UnidadDeCompra
from archivos import turno
from compras import libro_de_previas, proveedores
from compras.models import CompraPrevia, es_requisitable
from cuentas import doble_envio, historial
from cuentas.fechas import fecha as escrita
from cuentas.historial import Dato
from obras.models import Obra
from presupuesto import vigente
from presupuesto.models import Insumo, PartidaDeControl

# La regla de la cantidad y del precio, la misma en la carga del archivo y en la pantalla: se
# redondean, la mitad hacia arriba, a los decimales con que se guardan, y después piden al menos
# el mínimo. El cero y lo negativo se rechazan antes, con su propio mensaje.
DECIMALES_DE_LA_CANTIDAD = CompraPrevia._meta.get_field("cantidad").decimal_places
DECIMALES_DEL_PRECIO = CompraPrevia._meta.get_field("precio").decimal_places
MINIMO = Decimal("0.0001")
# Lo menos que vale el factor de una unidad (`almacen.models.UnidadDeCompra`): un residuo menor se
# guardaría en cero.
MINIMO_DEL_FACTOR = Decimal("0.0000000001")
# Las letras que caben en la columna de la unidad, que son las del nombre en el catálogo de
# unidades. Comparado como en el catálogo (sin espacios ni puntos), uno más largo no es ninguno
# de los que hay; y uno nuevo entra al catálogo como se escribió, así que escrito tampoco pasa.
LARGO_DE_LA_UNIDAD = CompraPrevia._meta.get_field("unidad").max_length
# Lo más largo que se escribe una unidad para compararla: los espacios y los puntos no cuentan en
# su nombre, pero una celda trae hasta 32,767 caracteres.
LARGO_DE_LA_UNIDAD_ESCRITA = 200
# Lo que guarda la compra en unidad de Opus (cantidad × factor, a sus decimales) queda debajo.
_EN_OPUS = CompraPrevia._meta.get_field("cantidad_en_opus")
_TOPE_EN_OPUS = Decimal(10) ** (_EN_OPUS.max_digits - _EN_OPUS.decimal_places)
# Los nombres de unidad que no están en el catálogo que puede traer un archivo. Cada uno se
# compara con todos los del catálogo y con los nuevos de las filas anteriores, con la obra tomada:
# con más, la columna «Unidad» trae otra cosa.
UNIDADES_NUEVAS_POR_ARCHIVO = 200
# Los parecidos que cita el rechazo de un nombre; de los demás dice cuántos son.
PARECIDOS_QUE_SE_CITAN = 5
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
    # Los nombres de unidad de cada insumo ya normalizados (`unidades.normalizado`), por su pk: el
    # de su unidad de Opus y los de sus unidades de compra. Se normalizan la primera vez que una
    # fila nombra al insumo.
    _de_opus: dict[int, str] = field(init=False, repr=False, default_factory=dict)
    _de_compra: dict[int, dict[str, UnidadDeCompra]] = field(
        init=False, repr=False, default_factory=dict
    )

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

    def es_la_de_opus(self, insumo: Insumo, normalizado: str) -> bool:
        """¿Es `normalizado` (el nombre de una unidad, ya normalizado) el de la de Opus del
        insumo?"""
        if insumo.pk not in self._de_opus:
            self._de_opus[insumo.pk] = unidades.normalizado(insumo.unidad)
        return self._de_opus[insumo.pk] == normalizado

    def unidad(self, insumo: Insumo, normalizado: str) -> UnidadDeCompra | None:
        """La unidad de compra que aplica a `insumo` y se llama así: `normalizado` es su nombre ya
        normalizado, como lo compara el catálogo."""
        if insumo.pk not in self._de_compra:
            suyas = self.unidades.get(insumo.pk, [])
            # La primera de cada nombre, como al buscarla en su lista.
            self._de_compra[insumo.pk] = {
                unidades.normalizado(u.nombre): u for u in reversed(suyas)
            }
        return self._de_compra[insumo.pk].get(normalizado)

    @cached_property
    def nombres_de_unidad(self) -> dict[str, str]:
        """El catálogo de unidades, cada nombre por su normalizado (`unidades.por_normalizado`),
        una vez por carga."""
        return unidades.por_normalizado()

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


# Lo que dice la liga de un error que se resuelve en la página de unidades de su clave.
_A_LAS_UNIDADES = "Abrir la página de unidades"


@dataclass(frozen=True)
class ErrorDeFila:
    fila: int | None  # None: del archivo completo
    mensaje: str
    # La página donde se resuelve, si es otra: la de unidades de la clave o el catálogo de unidades.
    liga: str = ""
    campo: str = ""  # en pantalla, el campo bajo el que se pinta (vacío: con los generales)
    liga_dice: str = _A_LAS_UNIDADES  # el texto de la liga

    def __str__(self) -> str:
        return self.mensaje if self.fila is None else f"Fila {self.fila}: {self.mensaje}"


class _Errores:
    """Lo que tiene mal una fila (`numero`; None si se captura en pantalla), cada cosa con la
    página donde se resuelve, si es otra (`liga`, con su texto si no es la de unidades:
    `liga_dice`), y el campo de la pantalla al que toca, si es uno (`campo`)."""

    def __init__(self, numero: int | None):
        self.numero = numero
        self.de_la_fila: list[ErrorDeFila] = []

    def anotar(
        self, mensaje: str, *, liga: str = "", campo: str = "", liga_dice: str = _A_LAS_UNIDADES
    ) -> None:
        self.de_la_fila.append(ErrorDeFila(self.numero, mensaje, liga, campo, liga_dice))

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
    en el catálogo de unidades y entrarán a él, {nombre normalizado: como lo escribió la primera},
    cada uno con su fila (`filas`, por el nombre escrito).

    `desconocidos`: cada nombre normalizado que no está en el catálogo, entre o no (el que se
    parece a otro se rechaza), con los nombres que se le parecen (`_Parecidos`). Son a lo más
    `UNIDADES_NUEVAS_POR_ARCHIVO`; `de_mas` dice si ya se avisó que el archivo trae más."""

    unidades: dict[tuple[int, str], tuple[Decimal, int]] = field(default_factory=dict)
    nombres: dict[str, str] = field(default_factory=dict)
    filas: dict[str, int | None] = field(default_factory=dict)
    desconocidos: dict[str, "_Parecidos"] = field(default_factory=dict)
    de_mas: bool = False


@dataclass
class _Parecidos:
    """Los nombres que se parecen a uno que no está en el catálogo: los del catálogo y, de los
    nuevos del archivo, los que ya se compararon con él, que son los primeros `comparados`. Cada
    nombre se compara con otro una sola vez, salga en las filas que salga."""

    nombres: list[str]
    comparados: int = 0


def ya_se_cargaron(obra) -> bool:
    return CompraPrevia.objects.filter(obra=obra).exists()


def cargar(quien, obra, archivo) -> list[CompraPrevia]:
    """Carga las compras previas del archivo, todas o ninguna. Se hace una vez por obra: después
    se corrigen en pantalla. `ArchivoConErrores` si algo está mal (o si ya se cargaron).

    El archivo se lee antes de bloquear la obra, para que lo demás que la bloquea no espere a que
    termine de leerse, y en su turno (`archivos.turno`: `Ocupado` si no le toca). Con la obra
    bloqueada se vuelve a preguntar si ya se cargaron: otra carga pudo terminar mientras tanto."""
    _exigir_que_no_se_hayan_cargado(obra)
    try:
        with turno.de_uno_en_uno():
            filas = libro_de_previas.leer(archivo)
    except libro_de_previas.LibroIlegible as error:
        raise ArchivoConErrores([ErrorDeFila(None, str(error))]) from None
    if not filas:
        raise ArchivoConErrores([ErrorDeFila(None, "El archivo no trae compras previas.")])
    with transaction.atomic():
        # Como está ahora: su fecha de corte pudo cambiar mientras se leía el archivo.
        obra = Obra.objects.select_for_update(of=("self",)).get(pk=obra.pk)
        _exigir_que_no_se_hayan_cargado(obra)
        catalogo = Catalogo.de(obra)
        nuevas = _Nuevas()
        revisadas, errores = [], []
        for numero, fila in filas:
            revisada, de_la_fila = _revisar(obra, catalogo, fila, nuevas, numero)
            errores += de_la_fila.de_la_fila
            revisadas.append((numero, revisada))
        if errores:
            raise ArchivoConErrores(errores)
        return _guardar_juntas(quien, obra, revisadas)


def _exigir_que_no_se_hayan_cargado(obra) -> None:
    if ya_se_cargaron(obra):
        mensaje = "Las compras previas de la obra ya se cargaron: corrígelas en pantalla."
        raise ArchivoConErrores([ErrorDeFila(None, mensaje)])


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
    común como lo primero, antes de tomar la obra, porque no hay documento que bloquear. Si ese
    formulario ya lo apartó, lanza `doble_envio.YaSeEnvio` sin guardar nada, y si lo apartó
    otro, `doble_envio.Caduco`.
    Un rechazo deshace lo apartado. No anota nada: el segundo envío lleva a la lista de la obra.
    Sin token no aparta nada. Corregir escribe sobre la misma compra y no lleva token: queda en el
    historial de cambios con lo que decía antes, y si alguien ya la quitó, `CompraRechazada`."""
    if token is not None and compra is not None:
        raise ValueError("Corregir una compra previa no lleva token: es el de la captura nueva.")
    doble_envio.apartar(token, formulario_de_la_nueva(obra), quien)
    tomada = _tomar(compra) if compra else None
    if compra and tomada is None:
        mensaje = "La compra previa ya no existe: alguien la quitó."
        raise CompraRechazada([ErrorDeFila(None, mensaje)])
    if compra is None:
        # Como está ahora: su fecha de corte pudo cambiar desde que se abrió la pantalla. Antes que
        # los proveedores y las unidades que dé de alta, como la carga.
        obra = Obra.objects.select_for_update(no_key=True, of=("self",)).get(pk=obra.pk)
    antes = _datos(tomada) if tomada else {}
    conservable = compra.partida if compra else None
    pedida = datos.get("unidad_de_compra")
    con_su_unidad = compra if compra and pedida and pedida == compra.unidad_de_compra_id else None
    revisada, errores = _revisar(
        obra, catalogo or Catalogo.de(obra), datos, _Nuevas(), None, conservable, con_su_unidad
    )
    if errores:
        raise CompraRechazada(errores.de_la_fila)
    guardada = _guardar(_Alta(quien), obra, revisada, compra or CompraPrevia())
    if tomada:
        historial.registrar_cambio(
            quien,
            f"Corrigió {_nombrada(tomada)}",
            antes,
            _datos(guardada),
            detalle=_de_cual(tomada),
        )
    return guardada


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


@transaction.atomic
def quitar(quien, compra: CompraPrevia) -> None:
    """Borra la compra previa, con su renglón en el historial de cambios. Si alguien ya la quitó,
    no hace nada."""
    tomada = _tomar(compra)
    if tomada is None:
        return
    datos = _datos(tomada)
    historial.registrar(
        quien,
        f"Quitó {_nombrada(tomada)}: {exacta(tomada.cantidad)} {tomada.unidad} del "
        f"{escrita(tomada.fecha)}.",
        detalle={
            **_de_cual(tomada),
            "antes": historial.en_el_detalle(datos),
            "montos": historial.montos(datos),
        },
    )
    tomada.delete()


def _tomar(compra: CompraPrevia) -> CompraPrevia | None:
    """La compra como está ahora, con solo su fila tomada (ADR 0010); None si ya no existe."""
    consulta = CompraPrevia.objects.select_for_update(no_key=True, of=("self",))
    return consulta.filter(pk=compra.pk).first()


def _nombrada(compra: CompraPrevia) -> str:
    return f"la compra previa de {_insumo_con_su_clave(compra.insumo)} en {compra.obra}"


def _de_cual(compra: CompraPrevia) -> dict:
    """De qué compra es el renglón del historial, en su detalle."""
    return {"compra_previa": compra.pk, "obra": compra.obra_id, "insumo": compra.insumo.clave}


def _insumo_con_su_clave(insumo: Insumo) -> str:
    return f"{insumo.descripcion} ({insumo.clave})"


def _datos(compra: CompraPrevia) -> dict[str, Dato]:
    """Lo que dice la compra, para su renglón del historial."""
    partida = compra.partida
    donde = f"{partida.presupuesto} · {partida.en(compra.lote)}" if partida else A_NIVEL_OBRA
    return {
        "insumo": Dato("insumo", _insumo_con_su_clave(compra.insumo)),
        "cantidad": Dato("cantidad", compra.cantidad),
        "unidad": Dato("unidad", compra.unidad),
        "factor": Dato("factor", compra.factor),
        "precio": Dato("precio", compra.precio, es_monto=True),
        "fecha": Dato("fecha", compra.fecha),
        "proveedor": Dato("proveedor", compra.proveedor.nombre if compra.proveedor else ""),
        "referencia": Dato("referencia", compra.referencia),
        "partida": Dato("partida", donde, pk=compra.partida_id),
    }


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
# Con los que cuenta el libro: lo que cada obra descuenta de un sobrante repartido no se redondea.
_DIGITOS_DEL_IMPORTE = libro.IMPORTE.max_digits


def importes(obra, al: datetime.date) -> Importes:
    """Los de una obra (`importes_de`)."""
    return importes_de([obra], al)[obra.pk]


def importes_de(obras, al: datetime.date) -> dict[int, Importes]:
    """De cada una de `obras`, por su pk: cantidad × precio de sus compras previas con fecha a más
    tardar `al`, menos su parte del sobrante del inventario inicial registrado a más tardar `al`
    (`conteos.sobrantes_del_inventario_inicial`): material de ellas que aún no se consumía y que
    cuenta cuando sale. Por insumo se descuenta el importe con que entró esa parte, hasta lo
    comprado del insumo (más lo que rebase en otra obra con la que se repartió, `_descuentos`),
    repartido entre sus compras por su importe (no por su cantidad: las de un insumo pueden ir en
    unidades distintas). Un insumo sin sobrante (sin inventario inicial, sin
    diferencia o con faltante) no descuenta nada. Las capturadas después del cierre descuentan lo
    que valió el sobrante (que entró al costo de Opus) solo si a la obra le tocó parte de él: la
    única de su almacén siempre la tiene; en uno común no la tiene quien no había capturado las
    suyas, y ese material cuenta aquí y otra vez cuando sale. Hasta tres consultas, sean las obras
    que sean; una sin compras previas."""
    compras = CompraPrevia.objects.filter(obra__in=obras, fecha__lte=al).order_by("insumo", "pk")
    por_clave: dict[tuple[int, str], list[tuple[tuple[int, int | None] | None, Decimal]]] = {}
    for de, clave, partida, lote, cantidad, precio in compras.values_list(
        "obra", "insumo__clave", "partida", "lote", "cantidad", "precio"
    ):
        imputacion = None if partida is None else (partida, lote)
        por_clave.setdefault((de, clave), []).append((imputacion, cantidad * precio))
    compraron = {
        par: sum((importe for _, importe in suyas), Decimal(0)) for par, suyas in por_clave.items()
    }
    sobrantes = {
        par: sobrante
        for par, sobrante in (
            conteos.sobrantes_del_inventario_inicial(obras) if por_clave else {}
        ).items()
        if sobrante.registrado <= al
    }
    de_todas = _comprado_por_otras(obras, sobrantes, al) | compraron
    descuentos = {
        (de, clave): _descuentos(
            sobrante.partes,
            {otra: de_todas.get((otra, clave), Decimal(0)) for otra in sobrante.partes},
        )[de]
        for (de, clave), sobrante in sobrantes.items()
        if (de, clave) in por_clave
    }
    return {
        obra.pk: _sin_lo_descontado(
            [
                (suyas, compraron[de, clave], descuentos.get((de, clave), Decimal(0)))
                for (de, clave), suyas in por_clave.items()
                if de == obra.pk
            ]
        )
        for obra in obras
    }


def _sin_lo_descontado(de_cada_clave) -> Importes:
    """Los importes de una obra: `de_cada_clave` trae sus compras (su imputación y su importe), lo
    que suman y lo que se les descuenta."""
    por_partida: dict[tuple[int, int | None], Decimal] = {}
    sin_partida = comprado = descontado = Decimal(0)
    for suyas, del_insumo, descuento in de_cada_clave:
        comprado += del_insumo
        descontado += descuento
        partes = _repartido(descuento, [importe for _, importe in suyas], del_insumo)
        for (imputacion, importe), parte in zip(suyas, partes, strict=True):
            if imputacion is None:
                sin_partida += importe - parte
            else:
                por_partida[imputacion] = por_partida.get(imputacion, Decimal(0)) + importe - parte
    return Importes(por_partida, sin_partida, comprado, descontado)


def _comprado_por_otras(
    obras, sobrantes: dict[tuple[int, str], conteos.Sobrante], al: datetime.date
) -> dict[tuple[int, str], Decimal]:
    """El importe de lo que compraron antes, hasta `al`, las obras que no son de `obras` y con las
    que se repartieron `sobrantes`, por (obra pk, clave). Una consulta; ninguna si no se repartió
    con otra."""
    otras = {pk for s in sobrantes.values() for pk in s.partes} - {obra.pk for obra in obras}
    if not otras:
        return {}
    compras = CompraPrevia.objects.filter(
        obra__in=otras, insumo__clave__in={clave for _, clave in sobrantes}, fecha__lte=al
    )
    sumas = compras.values("obra", "insumo__clave").annotate(
        importe=Sum(F("cantidad") * F("precio"))
    )
    return {(s["obra"], s["insumo__clave"]): s["importe"] for s in sumas}


def _descuentos(
    partes: dict[int, conteos.Parte], compraron: dict[int, Decimal]
) -> dict[int, Decimal]:
    """Cuánto de un sobrante se descuenta a las compras previas de cada obra: el importe de su
    parte, hasta lo que compró. Lo que rebasa en unas se descuenta a las que aún no llegan a lo
    suyo, en proporción a la cantidad de su parte, y se repite hasta agotarlo o hasta que ninguna dé
    más. Cada obra lo calcula al leer lo suyo y a todas les sale lo mismo: así cierra el cuadre."""
    # La de mayor parte al final: es la que se lleva lo que falta por redondear.
    en_orden = sorted(partes, key=lambda obra: (partes[obra].cantidad, obra))
    with localcontext(prec=_DIGITOS_DEL_IMPORTE):  # sin redondear: que las de todas sumen exacto
        descuentos = {obra: min(partes[obra].importe, compraron[obra]) for obra in en_orden}
        rebasa = sum(partes[obra].importe - descuentos[obra] for obra in en_orden)
        while rebasa and (con_lugar := [o for o in en_orden if descuentos[o] < compraron[o]]):
            cantidades = [partes[obra].cantidad for obra in con_lugar]
            tocan = _repartido(rebasa, cantidades, sum(cantidades))
            for obra, toca in zip(con_lugar, tocan, strict=True):
                mas = max(min(toca, compraron[obra] - descuentos[obra], rebasa), Decimal(0))
                descuentos[obra] += mas
                rebasa -= mas
    return descuentos


def _repartido(monto: Decimal, importes: list[Decimal], total: Decimal) -> list[Decimal]:
    """`monto` repartido en proporción a `importes` (o a unas cantidades), que suman `total`: sus
    partes suman `monto` exacto, porque la última se lleva lo que falta."""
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


def por_obra_y_clave(obras) -> dict[tuple[int, str], conteos.ComprasPrevias]:
    """Lo que cada una de `obras` compró de cada clave antes de la app: cuánto, en unidad de Opus, y
    su importe sin IVA. Solo los pares con compras previas. Una consulta."""
    sumas = (
        CompraPrevia.objects.filter(obra__in=obras)
        .values("obra", "insumo__clave")
        .annotate(importe=Sum(F("cantidad") * F("precio")), en_opus=Sum("cantidad_en_opus"))
    )
    return {
        (s["obra"], s["insumo__clave"]): conteos.ComprasPrevias(s["en_opus"], s["importe"])
        for s in sumas
    }


class _Alta:
    """Da de alta (una sola vez por nombre) los proveedores y las unidades nuevas al guardar: los
    de una compra, cuando le toca; los de un archivo, todos de una vez antes de la primera
    (`de_una_vez`)."""

    def __init__(self, quien):
        self.quien = quien
        self._unidades: dict[tuple[int, str], UnidadDeCompra] = {}
        self._proveedores: dict[str, object] = {}

    def de_una_vez(self, revisadas: list[_Revisada]) -> None:
        """Da de alta juntos los proveedores y las unidades nuevas de las filas de un archivo,
        en su orden (`proveedores.obtener_o_dar_de_alta_varios`, `unidades.definir_varias`):
        queda lo que dejaría darlos de alta fila por fila, y después `proveedor` y `unidad` ya
        no le piden nada a la base."""
        nombres = [r.proveedor for r in revisadas if r.proveedor]
        self._proveedores = proveedores.obtener_o_dar_de_alta_varios(self.quien, nombres)
        nuevas = {}
        for r in revisadas:
            if _es_nueva_para_su_clave(r):
                llave = (r.insumo.pk, unidades.normalizado(r.unidad))
                nuevas.setdefault(llave, (r.insumo, r.unidad, r.factor))
        dadas = unidades.definir_varias(self.quien, nuevas.values())
        self._unidades = dict(zip(nuevas, dadas, strict=True))

    def proveedor(self, nombre: str):
        if not nombre:
            return None
        if nombre not in self._proveedores:
            self._proveedores[nombre] = proveedores.obtener_o_dar_de_alta(self.quien, nombre)
        return self._proveedores[nombre]

    def unidad(self, insumo: Insumo, nombre: str, factor: Decimal) -> UnidadDeCompra:
        llave = (insumo.pk, unidades.normalizado(nombre))
        if llave not in self._unidades:
            self._unidades[llave] = unidades.definir(self.quien, insumo, nombre, factor)
        return self._unidades[llave]


def _guardar(alta: _Alta, obra, r: _Revisada, compra: CompraPrevia) -> CompraPrevia:
    _poner(alta, obra, r, compra)
    compra.save()
    unidades.anotar(r.insumo, TipoDeDocumento.COMPRA_PREVIA, compra.unidad_de_compra)
    return compra


def _guardar_juntas(quien, obra, revisadas: list[tuple[int, _Revisada]]) -> list[CompraPrevia]:
    """Guarda las compras de un archivo ya revisado, cada una con su fila, y da de alta sus
    proveedores y sus unidades nuevas. A la base le pide lo mismo sean las compras, los
    proveedores y las unidades que sean, salvo una tanda más por cada mil que se guardan
    (`_POR_TANDA` y las de `proveedores` y `unidades`): la obra está tomada mientras tanto.
    Queda lo que dejaría `_guardar` con cada una, en su orden."""
    alta = _Alta(quien)
    alta.de_una_vez([revisada for _, revisada in revisadas])
    compras = []
    for numero, revisada in revisadas:
        compra = CompraPrevia(fila=numero)
        _poner(alta, obra, revisada, compra)
        compra.poner_en_opus()
        compras.append(compra)
    CompraPrevia.objects.bulk_create(compras, batch_size=_POR_TANDA)
    unidades.anotar_varias(
        TipoDeDocumento.COMPRA_PREVIA, [(c.insumo, c.unidad_de_compra) for c in compras]
    )
    return compras


# Las compras que van en cada consulta al guardarlas juntas.
_POR_TANDA = 1000


def _poner(alta: _Alta, obra, r: _Revisada, compra: CompraPrevia) -> None:
    """Le pone a `compra` lo que dice la fila revisada, sin guardarla; da de alta el proveedor y
    la unidad nuevos."""
    de_compra = r.unidad_de_compra
    if _es_nueva_para_su_clave(r):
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


def _es_nueva_para_su_clave(r: _Revisada) -> bool:
    """¿Va la fila revisada en una unidad que su clave aún no tiene? Ni la de Opus ni una de
    compra que ya le aplica: se da de alta al guardar."""
    return r.unidad_de_compra is None and not unidades.mismo_nombre(r.unidad, r.insumo.unidad)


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
    if cantidad is not None and factor is not None:
        en_opus = unidades.Cantidad(cantidad, unidades.Unidad(unidad, factor)).en_opus
        if en_opus >= _TOPE_EN_OPUS:  # cada una cabe, pero no lo que son en unidad de Opus
            errores.anotar("La cantidad es demasiado grande.", campo="cantidad")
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
        errores.anotar(
            f"«{_citado(clave)}» no es un insumo que se compre (mano de obra o en porcentaje)."
        )
    elif insumo is None:
        errores.anotar(
            f"La clave «{_citado(clave)}» no existe en los presupuestos vigentes de la obra."
        )
    return insumo


def _unidad(catalogo: Catalogo, insumo, fila: dict, nuevas: _Nuevas, numero, errores: _Errores):
    """(nombre, factor, unidad de compra que ya existe o None). Los nombres se comparan como en
    el catálogo de unidades; uno que no está y se parece a otro se rechaza. Una unidad nueva
    para la clave queda anotada en `nuevas` con su factor y su fila."""
    nombre = _texto(fila.get("unidad"))
    factor = None
    if _tiene_algo(fila.get("factor")):
        factor = _numero(
            fila.get("factor"), "el factor", errores, decimales=10, minimo=MINIMO_DEL_FACTOR
        )
        if factor is None:
            return nombre, None, None
    if not nombre:
        errores.anotar("Falta la unidad.")
        return nombre, None, None
    # Antes de compararla, y el nombre se normaliza una sola vez por fila: los conocidos ya lo
    # están (`Catalogo`, `_Nuevas`).
    se_compara = len(nombre) <= LARGO_DE_LA_UNIDAD_ESCRITA
    normalizado = unidades.normalizado(nombre) if se_compara else None
    if normalizado is None or len(normalizado) > LARGO_DE_LA_UNIDAD:
        errores.anotar(_muy_larga(nombre))
        return nombre, None, None
    de_opus = insumo is not None and catalogo.es_la_de_opus(insumo, normalizado)
    if not normalizado and not de_opus:  # de puros puntos: no queda nombre que comparar
        errores.anotar("Falta la unidad.")
        return nombre, None, None
    if insumo is None:
        return nombre, None, None
    if de_opus:
        if factor is not None and factor != 1:
            errores.anotar(
                f"«{insumo.unidad}» es la unidad de Opus de {insumo.clave}: su factor es 1."
            )
        return insumo.unidad, Decimal(1), None
    existente = catalogo.unidad(insumo, normalizado)
    if existente is not None:
        if factor is not None and factor != existente.factor:
            mensaje = (
                f"La unidad «{existente.nombre}» de {insumo.clave} ya existe con factor "
                f"{exacta(existente.factor)}: deja vacío el factor o, si está mal, propón la "
                f"corrección en la página de unidades de {insumo.clave}."
            )
            errores.anotar(mensaje, liga=_unidades_de(insumo))
        return existente.nombre, existente.factor, existente
    llave = (insumo.pk, normalizado)
    anterior = nuevas.unidades.get(llave)
    if anterior is None:
        if normalizado not in catalogo.nombres_de_unidad and normalizado not in nuevas.nombres:
            if len(nombre) > LARGO_DE_LA_UNIDAD:  # entraría al catálogo como se escribió
                errores.anotar(_muy_larga(nombre))
                return nombre, None, None
            parecidos = _parecidos(catalogo, nuevas, normalizado, errores)
            if parecidos is None:  # ya no cabe en el archivo: no se comparó
                return nombre, None, None
            if parecidos:
                mensaje = _se_parece(nombre, parecidos, nuevas.filas, insumo)
                errores.anotar(mensaje, liga=_unidades_de(insumo))
                return nombre, None, None
            nuevas.nombres[normalizado] = nombre
            nuevas.filas[nombre] = numero
        if factor is None:
            errores.anotar(
                f"«{_citado(nombre)}» es una unidad nueva para {insumo.clave}: falta su factor "
                f"a {insumo.unidad}."
            )
            return nombre, None, None
        nuevas.unidades[llave] = (factor, numero)
    elif factor is None:
        factor = anterior[0]
    elif factor != anterior[0]:
        errores.anotar(
            f"La unidad «{_citado(nombre)}» de {insumo.clave} viene con factor "
            f"{exacta(anterior[0])} en la fila {anterior[1]}."
        )
    return nombre, factor, None


def _muy_larga(nombre: str) -> str:
    return f"La unidad «{_citado(nombre)}» es muy larga (más de {LARGO_DE_LA_UNIDAD} letras)."


def _parecidos(catalogo: Catalogo, nuevas: _Nuevas, normalizado: str, errores) -> list[str] | None:
    """Los nombres que se parecen a este, que no está en el catálogo ni entre los nuevos del
    archivo: los del catálogo y luego los nuevos, en su orden. None si es uno más de los
    `UNIDADES_NUEVAS_POR_ARCHIVO` que caben en el archivo: al primero que no cabe se le dice, con
    la liga al catálogo de unidades, donde se agregan antes si de verdad son nuevas (la carga se
    hace una sola vez: el archivo no se parte en dos); a los siguientes ya no, y ninguno se
    compara."""
    suyos = nuevas.desconocidos.get(normalizado)
    if suyos is None:
        if len(nuevas.desconocidos) >= UNIDADES_NUEVAS_POR_ARCHIVO:
            if not nuevas.de_mas:
                nuevas.de_mas = True
                errores.anotar(
                    f"El archivo trae más de {UNIDADES_NUEVAS_POR_ARCHIVO} unidades que no están "
                    "en el catálogo de unidades: revisa la columna «Unidad» o, si son unidades "
                    "nuevas, agrégalas antes en el catálogo de unidades. De aquí en adelante no "
                    "se revisaron las unidades nuevas.",
                    liga=reverse("almacen:catalogo"),
                    liga_dice="Abrir el catálogo de unidades",
                )
            return None
        del_catalogo = unidades.parecidos_entre(normalizado, catalogo.nombres_de_unidad)
        suyos = nuevas.desconocidos[normalizado] = _Parecidos(del_catalogo)
    sin_comparar = dict(islice(nuevas.nombres.items(), suyos.comparados, None))
    suyos.nombres += unidades.parecidos_entre(normalizado, sin_comparar)
    suyos.comparados = len(nuevas.nombres)
    return suyos.nombres


def _se_parece(nombre: str, parecidos: list[str], del_archivo: dict, insumo) -> str:
    """El rechazo de un nombre que se parece a otros; los de filas anteriores, con su fila. Cita
    los primeros `PARECIDOS_QUE_SE_CITAN` y dice cuántos más son."""
    citados = [
        f"«{_citado(n)}»" + (f" (fila {del_archivo[n]})" if n in del_archivo else "")
        for n in parecidos[:PARECIDOS_QUE_SE_CITAN]
    ]
    if len(parecidos) > PARECIDOS_QUE_SE_CITAN:
        citados.append(f"{len(parecidos) - PARECIDOS_QUE_SE_CITAN} más")
    cuales = " y ".join(citados)
    usa = "ese nombre" if len(parecidos) == 1 else "uno de esos nombres"
    mensaje = (
        f"«{_citado(nombre)}» se parece a {cuales}: usa {usa} o, si es otra unidad, dala de alta "
        f"antes en la página de unidades de {insumo.clave}."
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
        donde = f"«{_citado(presupuesto)}»" + (f", lote «{_citado(lote)}»" if lote else "")
        errores.anotar(
            f"No hay partida de control «{_citado(ruta)}» en {donde} (ver la hoja Partidas)."
        )
        return None
    return encontrada.partida


def _fecha(obra, valor, errores: _Errores) -> datetime.date | None:
    if not _tiene_algo(valor):
        errores.anotar("Falta la fecha.")
        return None
    fecha = _como_fecha(valor)
    if fecha is None:
        errores.anotar(f"La fecha «{_citado(_texto(valor))}» no es válida (usa año-mes-día).")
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
    """`valor` redondeado a `decimales`, la mitad hacia arriba; de un texto se quitan el «$» y la
    coma de miles (`almacen.cifras.sin_coma_de_miles`: «1,5» no es un número). None si falta, no
    es un número, no es mayor que cero, es demasiado grande o, ya redondeado, queda debajo de
    `minimo`. Lo que tiene mal va a `errores`, todo para el `campo` de la pantalla."""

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
            escrito = _texto(valor).replace("$", "").replace(" ", "")
            numero = Decimal(sin_coma_de_miles(escrito))
        if not numero.is_finite():
            raise InvalidOperation
    except InvalidOperation:
        rechazar(f"{con_mayuscula} «{_citado(_texto(valor))}» no es un número.")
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


def _citado(texto: str) -> str:
    """`texto` como se cita en un error: su principio, hasta `_LARGO_DE_LA_CITA`, y «…» si se
    recortó. Una celda trae hasta 32,767 caracteres y el mismo texto puede venir en miles de
    filas, cada una con su error."""
    if len(texto) <= _LARGO_DE_LA_CITA:
        return texto
    return f"{texto[:_LARGO_DE_LA_CITA]}…"


_LARGO_DE_LA_CITA = 100


def _tiene_algo(valor) -> bool:
    return bool(_texto(valor))


def _llave(texto) -> str:
    return _texto(texto).lower()

"""Conteos de un almacén: la captura de lo que de verdad hay, de algunos o de todos los insumos, en
una de dos clases (`Conteo.inicial`). Las dos vuelven cada diferencia contra la existencia un ajuste
de inventario y se autorizan completas, una sola vez: el **conteo físico** corrige las existencias;
el **inventario inicial** las fija para las obras en curso (abajo).

    crear(quien, obra, *, todos=False) -> Conteo     # todos: los que tienen existencia
    crear_inventario_inicial(quien, obra) -> Conteo  # todos los que tienen existencia
    inventario_inicial(obra) -> Conteo | None        # el último de su almacén: en captura, por
                                                     # autorizar o hecho; nunca uno rechazado
    por_las_que_se_hace_otro(obra) -> [Obra]         # las que entrarían; vacía: no se hace
    entrantes(conteo) -> [Obra]                      # las que entran en un inventario inicial
    es_el_primero(conteo) -> bool                    # el de su almacén; en otro, solo se reparte lo
                                                     # que compraron las que entran
    reparto(conteo) -> {pk del ajuste: {obra_pk: cantidad}}   # lo que toca, o tocaría, a cada una
    del_almacen_de(obra) -> QuerySet[Conteo]         # los de su almacén, los haya abierto cual sea
    abierto(obra) -> Conteo | None                   # de ellos, el que se captura o espera
                                                     # autorización
    agregar(quien, conteo, insumo) -> RenglonDeConteo
    quitar(quien, renglon, *, mostrado=NO_SE_SABE) -> Juicio
    contar(quien, renglon, cantidad, *, unidad=None, mostrado=NO_SE_SABE) -> Juicio  # None vacía
                                                     # el renglón
    capturar(quien, conteo, {renglon: (cantidad, unidad)}, mostrado=None) -> Captura  # solo lo que
                                                     # cambió: .errores, .juicios, .ya_no_estan
    lo_que_dice(cantidad, unidad) -> (cantidad, unidad) | None  # con lo que se compara un renglón
    terminar(quien, conteo) -> Conteo                # por autorizar o, sin diferencias, cerrado
    autorizar(quien, conteo) / rechazar(quien, conteo, motivo)
    le_toca_autorizar(usuario, conteo) -> bool       # sin mirar el estado: ninguno de sus autores,
                                                     # salvo dirección
    no_autoriza_por_autor(usuario, conteo) -> bool   # por autorizar, con el permiso y autor: la
                                                     # pantalla le dice por qué
    autores(conteo) -> {pk}                          # quien lo abrió, quien lo envió y quienes lo
                                                     # contaron
    donde_es_autor(usuario) -> Q                     # lo mismo en la base, para filtrar conteos
    importes(conteo) -> Importes                     # por ajuste y neto, sin IVA
    sobrante_del_inventario_inicial(obra) -> {clave: Sobrante}   # .importe, .registrado, .partes
    sobrantes_del_inventario_inicial(obras) -> {(obra_pk, clave): Sobrante}   # los de varias
    descartar(conteo)
    enlace(conteo, desde=None) -> str                # su pantalla, vista desde esa obra
    registrar_precios_previos(fuente)                # `compras` da el precio de las compras previas
    registrar_compras_previas(fuente)                # y cuánto compró antes cada obra

**Es del almacén** (ADR 0038): el mismo desde cualquiera de las obras que surte, y hay a lo más uno
abierto. `obra` es desde la que se abre; el conteo la recuerda, y desde ella trae todo lo que hay en
el almacén, con el insumo que representa a cada clave ante ella (`almacenes.representante`). Una
clave va una sola vez aunque se agregue desde otra obra, con el insumo de otra obra. Abrirlo toma el
almacén (`almacenes.fijar`; un inventario inicial, `almacenes.apartar`): mientras tanto, y mientras
siga abierto, ninguna obra entra ni sale.

La diferencia de cada insumo es contra la existencia en el momento de capturar lo contado
(`RenglonDeConteo.registrado`), y el ajuste lleva solo esa diferencia: lo que se mueva mientras se
autoriza no se borra. La diferencia va en unidad de Opus y al libro va exacta, así que aplicar el
ajuste deja la existencia en lo contado; una de 0.00005 o menos (en la de Opus, no en la contada) se
lee 0 en pantalla, casi siempre es el resto de convertir, y no da ajuste: la existencia queda en lo
registrado. Se decide al terminar: lo ya enviado se resuelve como está. No se envía ni se cierra con
renglones vacíos (0 si no hay), y no se cuenta un insumo con un ajuste por autorizar (lo contado ya
lo refleja); mientras el conteo está abierto, sus insumos no reciben ajustes sueltos. Se agrega solo
el insumo que se almacena o ya tiene existencia (`ajustes.pasa_por_el_almacen`); el que ya está en
el conteo se queda. Contar, agregar, quitar, descartar y terminar bloquean el conteo y lo vuelven a
leer antes de revisar su estado: lo que llega mientras otro lo termina o lo descarta se rechaza.

**Lo que mostraba la pantalla** (`mostrado`, spec #186): dos personas capturan el mismo conteo, cada
una con su pantalla abierta desde antes. Contar relee el renglón con el conteo ya bloqueado y lo
juzga (`cuentas.lo_mostrado.juzgar`) en cantidad y unidad juntas: lo que llega como se mostraba, o
como ya está, no se escribe, no anota autor ni mueve lo registrado; si la persona lo cambió y otra
también, no se guarda ese renglón y los demás sí. Un renglón sin contar no dice nada, tampoco su
unidad: la pantalla lo abre en la última usada, no en la que guarda. Quitar relee y juzga igual: el
que otra persona cambió se queda, sin anotar autor. El renglón que otra ya quitó no se vuelve a
meter ni se quita dos veces (`YaNoEsta`). Sin `mostrado` se guarda, o se quita, como llega.

**Cambiar solo la unidad** de un renglón contado no es volver a contarlo: si la cifra que llega es
la que ya decía, convertida (`unidades.sale_de`, también tras varios cambios de unidad seguidos),
cambian la cifra y la unidad y se conservan lo contado en la de Opus, lo registrado y cuándo se
contó, sin anotar autor. Si el factor de su unidad se corrigió después de contarlo, se convierte con
el que guarda el renglón: 10 BULTO contados a 50 KG son 500 KG aunque hoy sean de 40. Se pregunta
después de compararlo con lo mostrado. Sin JavaScript la cifra no se convierte, y una unidad que
dejó de aplicar tampoco: eso sí es volver a contar.

**Terminar** hace lo mismo con las dos clases y devuelve el conteo; su estado dice qué pasó: con
diferencias, arma un ajuste por cada una sin aplicarlo y queda por autorizar, con aviso a quienes
autorizan ajustes; sin diferencias, queda cerrado sin ajustes (no cambia existencias ni costos).

**Unidad de trabajo** (`libro.unidad_de_trabajo`): después del conteo, contar la abre con el insumo
del renglón (la regla del ajuste pendiente y lo registrado se leen ya bloqueados); terminar y
autorizar, con todos los insumos que tienen diferencia (los de sus ajustes), de una vez y por pk, y
los ajustes se aplican dentro sin volver a bloquearlos. El precio de las compras previas se lee
antes de abrirla. Lo que el libro rechaza al aplicarlos llega tal cual
(`libro.MovimientoRechazado`). Quién captura lo dice su familia en `almacen.acceso` (`del_conteo`);
autorizar y rechazar se revisan aquí (`le_toca_autorizar`: `AUTORIZAR_AJUSTES` en alguna de las
obras del almacén): nadie que lo haya abierto, contado o enviado lo autoriza ni lo rechaza, salvo
con dirección en alguna de ellas (ADR 0002, enmienda del 2026-12-28). Contar es agregar, quitar,
contar o vaciar un renglón: se anota en `intervinieron` con el conteo ya bloqueado y solo si algo
cambió (guardar sin cambios, o cambiar solo la unidad, no cuenta); descartar el conteo se lleva su
rastro.

**Inventario inicial** (#49): el conteo con el que las obras en curso de un almacén fijan sus
existencias en una fecha; las obras nuevas arrancan en cero y no lo necesitan. Se captura y se envía
como un conteo físico y, como él, se autoriza completo: cambia existencias y costos de todas ellas
de una vez, así que lleva la segunda firma. El faltante contra lo registrado al capturar
cada insumo (`libro.existencia`: recepciones al almacén menos salidas, traspasos enviados y
devoluciones a proveedor; sin lo que llegó directo al frente ni lo que va en tránsito) sale al
autorizarse como consumo previo al conteo, sin partida y al costo promedio; lo que
salió entre la captura y la autorización se descuenta aparte; el sobrante entra al precio de las
compras previas del insumo o, si no las tiene, a su costo de Opus, y a ese precio lo ve quien lo
autoriza (`importes`). Su `resuelto_en` es la fecha del inventario inicial: la de la
autorización o, sin diferencias, la del cierre. Hecho (`INVENTARIO_INICIAL_HECHO`: autorizado,
o cerrado, también los que antes se cerraban sin autorización con sus ajustes «aplicado»), toda
salida se registra: un faltante posterior ya no es consumo previo sino un ajuste que se autoriza
(conteo físico o ajuste suelto). Uno rechazado no cuenta: se puede abrir otro. El sobrante de un
insumo con compras previas es material de ellas: el reporte de costo se lo descuenta
(`sobrante_del_inventario_inicial`, el importe con que entró y la fecha en que se registró).

**Entre qué obras se reparte.** En él entran todas las obras que surte el almacén y no han entrado
en otro ya hecho; se guardan al abrirlo (`models.ObraDelInventarioInicial`). Al autorizarlo, cada
diferencia se reparte entre ellas y sus partes quedan fijas (`models.ParteDeAjuste`): las compras
previas que se capturen después no las mueven, ni otra obra que se conecte.

- En un almacén de una sola obra, su parte es toda la diferencia, haya comprado antes o no.
- El sobrante se reparte por la cantidad que cada una compró antes, y entra al precio promedio
  ponderado de esas compras. El de un insumo que ninguna compró entra al costo de Opus y no tiene
  partes: no hay a quién descontárselo.
- El faltante se reparte por lo que cada una había recibido en el almacén cuando se contó
  (`libro.recibido_neto`); si ninguna recibió, en partes iguales.

El almacén que ya hizo el suyo hace otro solo por una obra con compras previas que se conectó
después y no ha entrado en ninguno. En ese, el sobrante es de las que entran y al precio de sus
compras; un faltante, o el sobrante de lo que ellas no compraron, no tiene partes: es un ajuste del
almacén como cualquiera, al costo promedio. Si se puede hacer se decide con el almacén apartado
(`almacenes.apartar`): dos a la vez, desde dos obras, se forman en fila.

El precio y las cantidades de las compras previas viven en `compras`, arriba de `almacen`, que
registra en su `AppConfig.ready` las dos fuentes: `fuente(obra) -> {pk del insumo: precio por unidad
de Opus}` y `fuente(obras) -> {(obra_pk, clave): ComprasPrevias}`. Sin ellas, todo sobrante entra al
costo de Opus.
"""

import datetime
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import NamedTuple

from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError, transaction
from django.db.models import OuterRef, Q, QuerySet, Subquery
from django.db.models.functions import TruncDate
from django.urls import reverse
from django.utils import timezone

from almacen import acceso, ajustes, almacenes, avisos_del_almacen, libro, unidades
from almacen.ajustes import AjusteRechazado
from almacen.models import (
    CONTEOS_ABIERTOS,
    INVENTARIO_INICIAL_HECHO,
    Ajuste,
    Conteo,
    EstadoDeAjuste,
    EstadoDeConteo,
    MotivoDeAjuste,
    Movimiento,
    ObraDelInventarioInicial,
    ParteDeAjuste,
    RenglonDeConteo,
    TipoDeDocumento,
    UnidadDeCompra,
)
from cuentas import historial
from cuentas.acciones import Accion
from cuentas.fechas import fecha
from cuentas.lo_mostrado import NO_SE_SABE, Juicio, juzgar, los_que_otro_cambio
from obras.models import Obra
from presupuesto.models import Insumo

# Lo que dice un renglón: lo contado y el pk de su unidad de compra (None: la de Opus); None si está
# sin contar.
LoQueDice = tuple[Decimal, int | None] | None

# Una diferencia de esto o menos, en la unidad de Opus, no es diferencia: la pantalla, con cuatro
# decimales, no la alcanza a decir. Solo la del conteo: la existencia se juzga con
# `unidades.es_residuo`.
_SE_LEE_CERO = unidades.TOPE_DEL_RESTO


class ComprasPrevias(NamedTuple):
    """Lo que una obra compró de una clave antes de la app."""

    cantidad: Decimal  # en unidad de Opus
    importe: Decimal  # sin IVA


FuenteDePrecios = Callable[[object], dict[int, Decimal]]
FuenteDeComprasPrevias = Callable[[list[int]], dict[tuple[int, str], ComprasPrevias]]

_precios_previos: FuenteDePrecios | None = None
_compras_previas: FuenteDeComprasPrevias | None = None


class ConteoRechazado(AjusteRechazado):
    """El conteo no se puede crear, capturar o resolver; el mensaje es para quien lo intentó."""


class YaNoEsta(ConteoRechazado):
    """Otra persona ya quitó del conteo el renglón de ese insumo. No dice quién: con un doble clic
    en «Quitar» fue la misma."""

    def __init__(self, insumo: Insumo):
        super().__init__(f"{insumo.descripcion} ya no está en el conteo.")


class Captura(NamedTuple):
    """Cómo quedó lo capturado."""

    errores: list[str]  # lo que no se pudo guardar, con el nombre del insumo al frente
    juicios: dict[int, Juicio]  # pk del renglón -> su juicio; sin los de `errores` y `ya_no_estan`
    ya_no_estan: list[str]  # el aviso (`YaNoEsta`) de cada renglón que otra persona ya quitó

    @property
    def cambiaron(self) -> list[int]:
        """Los renglones que no se guardaron porque otra persona los cambió."""
        return los_que_otro_cambio(self.juicios)

    @property
    def guardo(self) -> bool:
        return Juicio.SE_GUARDA in self.juicios.values()


class Importes(NamedTuple):
    por_ajuste: dict[int, Decimal]  # pk del ajuste -> importe, sin signo
    neto: Decimal  # el sobrante suma y el faltante resta


class Parte(NamedTuple):
    """Lo que toca a una obra de una diferencia del inventario inicial."""

    cantidad: Decimal  # en unidad de Opus
    importe: Decimal  # cantidad × costo del movimiento, sin redondear y sin IVA


@dataclass(frozen=True)
class Sobrante:
    """Lo que de un insumo sobró en un inventario inicial y le tocó a una obra (`importe`), con la
    parte de cada una de las que se lo repartieron, también ella."""

    importe: Decimal
    registrado: datetime.date  # la fecha local de su movimiento, con la que el cuadre lo corta
    partes: dict[int, Parte]  # por pk de la obra


def registrar_precios_previos(fuente: FuenteDePrecios | None) -> FuenteDePrecios | None:
    """Declara de dónde sale el precio de las compras previas; devuelve la fuente anterior."""
    global _precios_previos
    anterior, _precios_previos = _precios_previos, fuente
    return anterior


def registrar_compras_previas(
    fuente: FuenteDeComprasPrevias | None,
) -> FuenteDeComprasPrevias | None:
    """Declara de dónde sale lo que cada obra compró antes; devuelve la fuente anterior."""
    global _compras_previas
    anterior, _compras_previas = _compras_previas, fuente
    return anterior


def crear(quien, obra, *, todos: bool = False) -> Conteo:
    """Abre un conteo físico del almacén, desde la obra; con `todos`, un renglón por cada clave con
    existencia."""
    return _crear(quien, obra, todos=todos, inicial=False)


@transaction.atomic
def crear_inventario_inicial(quien, obra) -> Conteo:
    """Abre el inventario inicial con todos los insumos que tienen existencia registrada, para las
    obras del almacén que no han entrado en otro. Si ya hay uno hecho, solo por una con compras
    previas que se conectó después (`por_las_que_se_hace_otro`)."""
    almacenes.apartar(obra)
    # Una sola lectura: el que otro abrió y el que ya cerró se ven los dos, o ninguno.
    ultimo = inventario_inicial(obra)
    if ultimo and ultimo.estado in CONTEOS_ABIERTOS:
        raise _ya_hay(ultimo, obra)
    entran = [o.pk for o in _por_entrar(obra)]
    if ultimo and not _compraron_antes(entran):
        de_quien = "El almacén" if almacenes.comun(obra) else "La obra"
        raise ConteoRechazado(
            f"{de_quien} ya tiene su inventario inicial, del {fecha(ultimo.resuelto_en)}: "
            "las diferencias de ahora se corrigen con un conteo físico."
        )
    conteo = _crear(quien, obra, todos=True, inicial=True)
    ObraDelInventarioInicial.objects.bulk_create(
        ObraDelInventarioInicial(conteo=conteo, obra_id=pk) for pk in entran
    )
    return conteo


def inventario_inicial(obra) -> Conteo | None:
    """El último del almacén de la obra: el que se captura, el que espera autorización o el hecho.
    Uno rechazado no cuenta: tras él queda el anterior, si lo hay, y se puede abrir otro."""
    return (
        del_almacen_de(obra).filter(inicial=True).exclude(estado=EstadoDeConteo.RECHAZADO).first()
    )


def por_las_que_se_hace_otro(obra) -> list[Obra]:
    """Las obras que entrarían en otro inventario inicial del almacén de la obra, que ya hizo el
    suyo; ninguna si no se puede hacer. Hace falta que una compró antes de la app: la que no,
    arranca en cero. Lo que ofrece la pantalla; `crear_inventario_inicial` vuelve a revisar."""
    entrarian = _por_entrar(obra)
    return entrarian if _compraron_antes([o.pk for o in entrarian]) else []


def entrantes(conteo: Conteo) -> list[Obra]:
    """Las obras que entran en el inventario inicial, por nombre."""
    return list(Obra.objects.filter(pk__in=_pks_de_entrantes(conteo)).order_by("nombre"))


def es_el_primero(conteo: Conteo) -> bool:
    """¿Al abrirlo, su almacén no tenía hecho ningún inventario inicial?"""
    anteriores = Conteo.objects.filter(
        almacen=conteo.almacen_id,
        inicial=True,
        estado__in=INVENTARIO_INICIAL_HECHO,
        pk__lt=conteo.pk,
    )
    return not anteriores.exists()


def _pks_de_entrantes(conteo: Conteo) -> list[int]:
    return list(conteo.entrantes.order_by("obra").values_list("obra", flat=True))


def _por_entrar(obra) -> list[Obra]:
    """Las obras del almacén de la obra que no han entrado en un inventario inicial hecho."""
    ya = ObraDelInventarioInicial.objects.filter(conteo__estado__in=INVENTARIO_INICIAL_HECHO)
    del_almacen = almacenes.obras_del_de(obra)
    return list(del_almacen.exclude(pk__in=ya.order_by().values("obra")).order_by("nombre"))


def _compraron_antes(obras: list[int]) -> bool:
    """¿Alguna de `obras` (pks) tiene compras previas?"""
    return bool(obras and _compras_previas and _compras_previas(obras))


def _crear(quien, obra, *, todos: bool, inicial: bool) -> Conteo:
    try:
        with transaction.atomic():
            # Ninguna obra entra ni sale del almacén mientras se abre; ya abierto, tampoco.
            almacen = almacenes.fijar([obra.pk])[obra.pk]
            conteo = Conteo.objects.create(
                almacen_id=almacen, obra=obra, creado_por=quien, inicial=inicial
            )
            if todos:
                # Aquí mismo: nadie más ve el conteo, así que nadie agrega antes la misma clave.
                RenglonDeConteo.objects.bulk_create(
                    RenglonDeConteo(conteo=conteo, insumo=insumo, unidad=insumo.unidad)
                    for insumo in Insumo.objects.filter(pk__in=libro.existencias(obra))
                )
            return conteo
    except IntegrityError as error:
        raise _ya_hay(abierto(obra), obra) from error


def _ya_hay(ya: Conteo | None, obra) -> ConteoRechazado:
    """El rechazo de abrir otro conteo en el almacén de la obra, que tiene abierto `ya`."""
    donde = "el almacén" if almacenes.comun(obra) else "la obra"
    nombre = "inventario inicial" if ya and ya.inicial else "conteo físico"
    if ya and ya.estado == EstadoDeConteo.POR_AUTORIZAR:
        # Enviado ya no se descarta: solo queda que se autorice o se rechace.
        return ConteoRechazado(
            f"Ya hay un {nombre} por autorizar en {donde}: espera a que se autorice o se rechace."
        )
    return ConteoRechazado(f"Ya hay un {nombre} abierto en {donde}: termínalo o descártalo antes.")


def del_almacen_de(obra) -> QuerySet[Conteo]:
    return Conteo.objects.filter(almacen__in=almacenes.los_que_surten([getattr(obra, "pk", obra)]))


def abierto(obra) -> Conteo | None:
    return del_almacen_de(obra).filter(estado__in=CONTEOS_ABIERTOS).first()


@transaction.atomic
def agregar(quien, conteo: Conteo, insumo) -> RenglonDeConteo:
    """Agrega al conteo un insumo de una obra de su almacén que pasa por él
    (`ajustes.pasa_por_el_almacen`), con `quien` entre sus autores. Si su clave ya estaba, también
    con el insumo de otra obra, devuelve su renglón, aunque el insumo haya dejado de pasar, y no
    anota a nadie."""
    _bloquear_capturando(conteo)
    if insumo.obra_id != conteo.obra_id and not _es_de_su_almacen(insumo, conteo):
        raise ConteoRechazado("El insumo no es de una obra del almacén del conteo.")
    ya_estaba = conteo.renglones.filter(insumo__clave=insumo.clave).first()
    if ya_estaba is not None:
        return ya_estaba
    ajustes.exigir_que_pase_por_el_almacen(insumo, ConteoRechazado)
    renglon = RenglonDeConteo.objects.create(conteo=conteo, insumo=insumo, unidad=insumo.unidad)
    conteo.intervinieron.add(quien)
    return renglon


def _es_de_su_almacen(insumo, conteo: Conteo) -> bool:
    return almacenes.ligas([insumo.obra_id]).get(insumo.obra_id) == conteo.almacen_id


@transaction.atomic
def quitar(quien, renglon: RenglonDeConteo, *, mostrado=NO_SE_SABE) -> Juicio:
    """Quita el renglón del conteo, con `quien` entre sus autores. Con el conteo bloqueado, lo relee
    y lo juzga como `contar`: si ya no dice lo que decía la pantalla de `quien` (`mostrado`), lo
    deja como está y devuelve `OTRO_LO_CAMBIO`."""
    _bloquear_capturando(renglon.conteo)
    _releer(renglon)
    ahora = lo_que_dice(renglon.contado, renglon.unidad_de_compra_id)
    juicio = juzgar(mostrado, _SIN_RENGLON, ahora)
    if juicio == Juicio.SE_GUARDA:
        renglon.delete()
        renglon.conteo.intervinieron.add(quien)
    return juicio


# Lo que manda «Quitar»: no es igual a nada que diga un renglón, tampoco a uno sin contar.
_SIN_RENGLON = object()


def lo_que_dice(cantidad: Decimal | None, unidad: int | None) -> LoQueDice:
    """Un renglón como se compara: lo contado en su `unidad` (el pk de la de compra; None, la de
    Opus), o None si está sin contar, tenga la unidad que tenga."""
    return None if cantidad is None else (cantidad, unidad)


@transaction.atomic
def contar(
    quien, renglon: RenglonDeConteo, cantidad: Decimal | None, *, unidad=None, mostrado=NO_SE_SABE
) -> Juicio:
    """Captura lo contado (en `unidad`, o en la de Opus) y fija como registrado la existencia de
    ese momento. `None` vacía el renglón. `unidad` es una de las que le aplican al insumo o, por
    su pk, aquella en que el renglón ya está contado, aunque haya dejado de aplicar: esa conserva
    el nombre y el factor guardados en él (ADR 0019).

    Con el conteo bloqueado, relee el renglón y lo juzga contra `mostrado`, lo que decía la
    pantalla de `quien` (`lo_que_dice`; sin ella, `NO_SE_SABE`): solo si el juicio que devuelve es
    `SE_GUARDA` escribe. Si solo cambia la unidad (`_es_solo_la_unidad`), conserva lo contado en la
    de Opus y lo registrado; si no, deja a `quien` entre los autores del conteo."""
    _bloquear_capturando(renglon.conteo)
    if cantidad is not None and cantidad < 0:
        raise ConteoRechazado("Lo contado no puede ser negativo (0 si no hay).")
    _releer(renglon)
    juicio = juzgar(
        mostrado,
        lo_que_dice(cantidad, unidad.pk if unidad else None),
        lo_que_dice(renglon.contado, renglon.unidad_de_compra_id),
    )
    if juicio != Juicio.SE_GUARDA:
        return juicio
    try:
        en_su_unidad = unidades.al_reabrir(
            unidad, renglon.insumo, renglon if renglon.contado is not None else None
        )
    except unidades.NoLeAplica as error:
        raise ConteoRechazado(
            f"«{unidad.nombre}» no es una unidad de {renglon.insumo.descripcion}."
        ) from error
    solo_la_unidad = _es_solo_la_unidad(renglon, cantidad, en_su_unidad)
    renglon.unidad_de_compra = unidad
    renglon.unidad = en_su_unidad.nombre_en(renglon.insumo)
    renglon.factor = en_su_unidad.factor
    renglon.contado = cantidad
    if solo_la_unidad:
        renglon.save()
        unidades.anotar(renglon.insumo, TipoDeDocumento.CONTEO, unidad)
        return juicio
    renglon.conteo.intervinieron.add(quien)
    if cantidad is None:
        renglon.contado_en_opus = renglon.registrado = renglon.contado_en = None
        renglon.save()
        return juicio
    with libro.unidad_de_trabajo([renglon.insumo]) as trabajo:
        # Lo contado ya refleja un ajuste pendiente: autorizarlo después lo contaría dos veces.
        ajustes.exigir_sin_pendientes(trabajo, [renglon.insumo])
        renglon.contado_en_opus = unidades.Cantidad(cantidad, en_su_unidad).en_opus
        renglon.registrado = trabajo.existencia(renglon.insumo)
        renglon.contado_en = timezone.now()
        renglon.save()
        unidades.anotar(renglon.insumo, TipoDeDocumento.CONTEO, unidad)
    return juicio


def _es_solo_la_unidad(
    renglon: RenglonDeConteo, cantidad: Decimal | None, unidad: unidades.Unidad
) -> bool:
    """¿`cantidad` en `unidad` es lo que ya dice el renglón, solo convertido (`unidades.sale_de`)?
    Lo que ya dice es lo contado en su unidad, que vale igual en otra del mismo factor, y también en
    la de Opus: contado en tarimas, 500 KG son 0.3333333333, que de regreso ya no los dan. Su unidad
    va con el factor guardado en él, aunque se haya corregido después (`unidades.al_reabrir`): con
    ese convierte la pantalla. Una que dejó de aplicar no se convierte: dejarla es volver a contar
    (ADR 0019)."""
    if renglon.contado is None or cantidad is None:
        return False
    suya = renglon.unidad_de_compra
    if suya is not None and not unidades.aplica(suya, renglon.insumo):
        return False
    return unidades.sale_de(
        unidades.Cantidad(cantidad, unidad),
        [
            unidades.Cantidad(renglon.contado, renglon.su_unidad),
            unidades.Cantidad(renglon.contado_en_opus),
        ],
        pasando_por=[
            unidades.al_reabrir(u, renglon.insumo, renglon) for u in unidades.de(renglon.insumo)
        ],
    )


def _releer(renglon: RenglonDeConteo) -> None:
    """Relee lo contado del renglón, ya bloqueado su conteo. Si otra persona lo quitó, lanza
    `YaNoEsta`: guardarlo lo volvería a meter."""
    try:
        renglon.refresh_from_db(fields=_LO_CONTADO)
    except RenglonDeConteo.DoesNotExist as error:
        raise YaNoEsta(renglon.insumo) from error


_LO_CONTADO = [
    "unidad_de_compra",
    "unidad",
    "factor",
    "contado",
    "contado_en_opus",
    "registrado",
    "contado_en",
]


def capturar(
    quien,
    conteo: Conteo,
    capturado: dict[RenglonDeConteo, tuple[Decimal | None, UnidadDeCompra | None]],
    mostrado: dict[RenglonDeConteo, LoQueDice] | None = None,
) -> Captura:
    """Captura varios renglones del conteo: `{renglon: (cantidad, unidad)}`, con la cantidad ya
    en `Decimal` (`None` vacía el renglón) y la unidad de compra (`None`, la de Opus). `mostrado`:
    lo que decía cada uno en la pantalla de `quien` (`lo_que_dice`), sin los que no se sabe. Cada
    renglón se juzga y se guarda por su cuenta (`contar`), en su propia transacción: así los insumos
    no se toman uno tras otro en el orden del conteo. Lo rechazado no detiene a los demás: vuelve
    como mensaje, con el nombre del insumo al frente, y el que otra persona ya quitó, aparte
    (`ya_no_estan`). Si un renglón no es del conteo, no se guarda ninguno."""
    for renglon in capturado:
        if renglon.conteo_id != conteo.pk:
            raise ConteoRechazado(f"{renglon.insumo.descripcion} no es de este conteo.")
    mostrado = mostrado or {}
    errores, juicios, ya_no_estan = [], {}, []
    # Las existencias que falten, de una vez: así contar un insumo que nunca se ha movido (casi
    # todos los de un inventario inicial) cuesta lo que cualquier otro.
    libro.preparar_existencias(
        [
            renglon.insumo
            for renglon, (cantidad, unidad) in capturado.items()
            if cantidad is not None
            and mostrado.get(renglon, NO_SE_SABE)
            != lo_que_dice(cantidad, unidad.pk if unidad else None)
        ]
    )
    for renglon, (cantidad, unidad) in capturado.items():
        mostraba = mostrado.get(renglon, NO_SE_SABE)
        if mostraba == lo_que_dice(cantidad, unidad.pk if unidad else None):
            # Sin tocar, diga lo que diga ahora: no hace falta bloquear el conteo para saberlo.
            juicios[renglon.pk] = Juicio.SIN_TOCAR
            continue
        try:
            juicios[renglon.pk] = contar(quien, renglon, cantidad, unidad=unidad, mostrado=mostraba)
        except YaNoEsta as error:
            ya_no_estan.append(str(error))
        except AjusteRechazado as error:
            mensaje = str(error)
            if renglon.insumo.descripcion not in mensaje:
                mensaje = f"{renglon.insumo.descripcion}: {mensaje}"
            errores.append(mensaje)
    return Captura(errores, juicios, ya_no_estan)


@transaction.atomic
def terminar(quien, conteo: Conteo) -> Conteo:
    """Igual en las dos clases: arma un ajuste de inventario por cada diferencia, sin aplicarlo,
    y deja el conteo por autorizar (con aviso a quienes autorizan ajustes). Sin diferencias, se
    cierra sin autorización: no cambia existencias ni costos."""
    _bloquear(conteo)
    renglones = _con_diferencia(conteo)
    with libro.unidad_de_trabajo([r.insumo for r in renglones]) as trabajo:
        diferencias = _armar_ajustes(trabajo, quien, conteo, renglones)
    if not diferencias:
        _cerrar(quien, conteo)
        return conteo
    conteo.estado = EstadoDeConteo.POR_AUTORIZAR
    conteo.enviado_por = quien
    conteo.enviado_en = timezone.now()
    conteo.save(update_fields=["estado", "enviado_por", "enviado_en"])
    _avisar(
        quien,
        conteo,
        f"{quien} envió un {conteo} con {_n_diferencias(len(diferencias))} por autorizar.",
        a_quienes_puedan=[Accion.AUTORIZAR_AJUSTES],
    )
    return conteo


@transaction.atomic
def autorizar(quien, conteo: Conteo) -> None:
    """Aplica todos los ajustes del conteo juntos: si uno no se puede (la existencia bajó y ya
    no alcanza), no se aplica ninguno. En el inventario inicial, el sobrante entra al precio de las
    compras previas o al costo de Opus, y cada diferencia queda repartida entre las obras que
    entraron. Queda en el historial y avisa a quien lo envió."""
    _exigir_por_autorizar(quien, conteo)
    lista = list(_ajustes(conteo))
    # Las compras previas se leen antes de tomar los insumos.
    valuacion = _valuacion(conteo, lista)
    # Todos los insumos de entrada y por pk: aplicarlos uno por uno en el orden de los ajustes
    # podría cruzarse con quien los toma por pk.
    with libro.unidad_de_trabajo([ajuste.insumo for ajuste in lista]):
        partes = []
        for ajuste in lista:
            movimiento = ajustes.aplicar(quien, ajuste, costo_de_sobrante=valuacion.costo)
            ajustes.resolver(quien, ajuste, EstadoDeAjuste.AUTORIZADO)
            partes += _partes(ajuste, movimiento, valuacion.proporciones(ajuste))
        ParteDeAjuste.objects.bulk_create(partes)
    _resolver(quien, conteo, EstadoDeConteo.AUTORIZADO)
    _registrar_con_importe(quien, conteo, f"Autorizó el {conteo} {_de_quien(conteo)}")
    _avisar(quien, conteo, f"{quien} autorizó el {conteo}.", a=[conteo.enviado_por])


@transaction.atomic
def rechazar(quien, conteo: Conteo, motivo: str) -> None:
    """Rechaza el conteo completo, con motivo: sus ajustes no mueven existencias."""
    motivo = (motivo or "").strip()
    if not motivo:
        raise ConteoRechazado("Escribe el motivo.")
    _exigir_por_autorizar(quien, conteo)
    for ajuste in _ajustes(conteo):
        ajustes.resolver(quien, ajuste, EstadoDeAjuste.RECHAZADO, motivo)
    _resolver(quien, conteo, EstadoDeConteo.RECHAZADO, motivo)
    historial.registrar(
        quien,
        f"Rechazó el {conteo} {_de_quien(conteo)}: {motivo}",
        detalle={"conteo": conteo.pk, "obra": conteo.obra_id},
    )
    _avisar(quien, conteo, f"{quien} rechazó el {conteo}: {motivo}", a=[conteo.enviado_por])


def sobrante_del_inventario_inicial(obra) -> dict[str, Sobrante]:
    """El de una obra, por clave (`sobrantes_del_inventario_inicial`)."""
    return {clave: s for (_, clave), s in sobrantes_del_inventario_inicial([obra]).items()}


def sobrantes_del_inventario_inicial(obras) -> dict[tuple[int, str], Sobrante]:
    """Por (obra pk, clave), lo que tocó a cada una de `obras` de los sobrantes del inventario
    inicial en que entró (cada obra entra en uno solo): el importe con que entró al almacén su
    parte, sin redondear (el que suman `libro.cuadre` y `libro.consumo`, no el de `importes`, que va
    a centavos), la fecha local de su registro y las partes de todas las obras entre las que se
    repartió. El faltante no está: es consumo previo. Sin inventario inicial hecho, vacío. Una
    consulta."""
    suyos = ParteDeAjuste.objects.filter(obra__in=obras, ajuste__en_mas=True).order_by()
    movimiento = Movimiento.objects.filter(
        origen_tipo=ContentType.objects.get_for_model(Ajuste), origen_id=OuterRef("ajuste")
    ).order_by()
    filas = (
        ParteDeAjuste.objects.filter(ajuste__in=suyos.values("ajuste"))
        .annotate(registrado=TruncDate(Subquery(movimiento.values("registrado_en")[:1])))
        .order_by("obra")
        .values_list("ajuste", "ajuste__insumo__clave", "registrado", "obra", "cantidad", "importe")
    )
    de_cada_ajuste: dict[tuple, dict[int, Parte]] = {}
    for *ajuste, de, cantidad, importe in filas:
        de_cada_ajuste.setdefault(tuple(ajuste), {})[de] = Parte(cantidad, importe)
    pedidas = {getattr(obra, "pk", obra) for obra in obras}
    return {
        (obra, clave): Sobrante(partes[obra].importe, registrado, partes)
        for (_, clave, registrado), partes in de_cada_ajuste.items()
        for obra in pedidas & partes.keys()
    }


def reparto(conteo: Conteo) -> dict[int, dict[int, Decimal]]:
    """De cada ajuste del inventario inicial, qué cantidad toca a cada obra, en unidad de Opus: la
    que se fijó al autorizarlo o, si espera autorización o se rechazó, la que tocaría hoy. Vacío el
    que no se reparte."""
    lista = list(_ajustes(conteo))
    if conteo.estado in INVENTARIO_INICIAL_HECHO:
        repartido: dict[int, dict[int, Decimal]] = {ajuste.pk: {} for ajuste in lista}
        for parte in ParteDeAjuste.objects.filter(ajuste__in=lista):
            repartido[parte.ajuste_id][parte.obra_id] = parte.cantidad
        return repartido
    proporciones = _valuacion(conteo, lista).proporciones
    return {a.pk: unidades.repartir(a.cantidad_en_opus, proporciones(a)) for a in lista}


def importes(conteo: Conteo) -> Importes:
    """El importe de cada ajuste del conteo (`ajustes.importes`: el de su movimiento si ya se
    aplicó; si no, a costo promedio, y el sobrante del inventario inicial al precio al que
    entraría al autorizarse) y el neto, sin IVA: el sobrante suma y el faltante resta."""
    lista = list(_ajustes(conteo))
    por_ajuste = ajustes.importes(lista, costo_de_sobrante=_valuacion(conteo, lista).costo)
    neto = sum((por_ajuste[a.pk] if a.en_mas else -por_ajuste[a.pk] for a in lista), Decimal(0))
    return Importes(por_ajuste, neto)


@transaction.atomic
def descartar(conteo: Conteo) -> None:
    """Borra un conteo que aún se captura. Uno enviado o cerrado ya no se captura:
    `ConteoRechazado` con mensaje, y se queda."""
    _bloquear_capturando(conteo)
    conteo.delete()


def enlace(conteo: Conteo, desde=None) -> str:
    """La pantalla del conteo, vista desde la obra `desde`, una de su almacén; sin ella, desde la
    que se abrió."""
    mira = "" if desde is None else acceso.desde(conteo.obra_id, desde)
    return f"{reverse('almacen:conteo', args=[conteo.pk])}{mira}"


def _avisar(quien, conteo: Conteo, texto: str, **a_quienes) -> None:
    """Un aviso de `quien` sobre el conteo, uno por persona, con la liga a su pantalla."""
    avisos_del_almacen.avisar(
        conteo.obra,
        texto,
        de=quien,
        enlace=lambda obra: enlace(conteo, obra),
        abre=acceso.del_conteo(conteo).abre,
        **a_quienes,
    )


def _de_quien(conteo: Conteo) -> str:
    """«de» su obra, o «del almacén» si surte a varias, para el historial."""
    comun = almacenes.comun(conteo.obra)
    return f"del almacén {comun}" if comun else f"de {conteo.obra}"


class _Valuacion(NamedTuple):
    """A qué costo entran los sobrantes de un conteo y entre qué obras se reparte cada ajuste."""

    costo: Callable[[Insumo], Decimal | None]  # None: al de cualquier ajuste, el promedio
    proporciones: Callable[[Ajuste], dict[int, Decimal]]  # {obra_pk: peso}; vacío: no se reparte


def _valuacion(conteo: Conteo, lista: list[Ajuste]) -> _Valuacion:
    """La de los ajustes de un conteo (`lista`), como están hoy las compras previas (las reglas, en
    el docstring del módulo). La del conteo físico: el costo promedio y sin partes. Las consultas no
    crecen con los insumos ni con las obras."""
    if not conteo.inicial:
        return _Valuacion(lambda insumo: None, lambda ajuste: {})
    entran = _pks_de_entrantes(conteo)
    primero = es_el_primero(conteo)
    if primero and len(entran) == 1:
        return _Valuacion(_precio_de_sobrante(conteo.obra), lambda ajuste: {entran[0]: Decimal(1)})
    compras = _compras_previas(entran) if _compras_previas else {}
    faltan = [ajuste.insumo.clave for ajuste in lista if not ajuste.en_mas]
    recibido = _recibido_al_contar(conteo, faltan) if primero and faltan else {}

    def compraron(clave: str) -> dict[int, ComprasPrevias]:
        return {obra: compras[obra, clave] for obra in entran if (obra, clave) in compras}

    def costo(insumo: Insumo) -> Decimal | None:
        suyas = compraron(insumo.clave).values()
        if suyas:
            return sum(c.importe for c in suyas) / sum(c.cantidad for c in suyas)
        return insumo.costo if primero else None

    def proporciones(ajuste: Ajuste) -> dict[int, Decimal]:
        clave = ajuste.insumo.clave
        if ajuste.en_mas:
            return {obra: suyas.cantidad for obra, suyas in compraron(clave).items()}
        if not primero:
            return {}
        recibieron = {obra: recibido.get((clave, obra), Decimal(0)) for obra in entran}
        if any(cantidad > 0 for cantidad in recibieron.values()):
            return recibieron
        return dict.fromkeys(entran, Decimal(1))

    return _Valuacion(costo, proporciones)


def _recibido_al_contar(conteo: Conteo, claves: list[str]) -> dict[tuple[str, int], Decimal]:
    """Lo recibido por cada obra (`libro.recibido_neto`) de cada una de `claves` cuando se contó: lo
    que llega después no es de lo que faltaba. Una consulta."""
    su_renglon = conteo.renglones.filter(insumo__clave=OuterRef("existencia__clave")).order_by()
    return libro.recibido_neto(
        conteo.obra_id, claves=claves, hasta=Subquery(su_renglon.values("contado_en")[:1])
    )


def _partes(ajuste: Ajuste, movimiento: Movimiento, proporciones: dict[int, Decimal]) -> list:
    """Las partes de un ajuste ya aplicado, sin guardar: suman exacto su movimiento."""
    with localcontext(prec=ParteDeAjuste._meta.get_field("importe").max_digits):
        return [
            ParteDeAjuste(
                ajuste=ajuste,
                obra_id=obra,
                cantidad=cantidad,
                importe=cantidad * movimiento.costo_unitario,
            )
            for obra, cantidad in unidades.repartir(movimiento.cantidad, proporciones).items()
        ]


def _precio_de_sobrante(obra) -> Callable[[Insumo], Decimal]:
    """Al que entra el sobrante en un almacén de una sola obra: el precio de sus compras previas o
    el costo de Opus."""
    previos = _precios_previos(obra) if _precios_previos else {}
    return lambda insumo: previos.get(insumo.pk, insumo.costo)


def _con_diferencia(conteo: Conteo) -> list[RenglonDeConteo]:
    """Revisa que se pueda terminar y da los renglones con diferencia (lo contado y lo
    registrado no cambian: el conteo ya está bloqueado)."""
    _exigir_capturando(conteo)
    renglones = list(conteo.renglones.select_related("insumo"))
    if not renglones:
        raise ConteoRechazado("El conteo no tiene insumos.")
    vacios = [r.insumo.descripcion for r in renglones if r.contado is None]
    if vacios:
        raise ConteoRechazado(f"Falta contar: {', '.join(vacios)} (0 si no hay).")
    return [r for r in renglones if abs(r.diferencia) > _SE_LEE_CERO]


def _armar_ajustes(
    trabajo: libro.UnidadDeTrabajo, quien, conteo: Conteo, con_diferencia: list[RenglonDeConteo]
) -> list[Ajuste]:
    """Un ajuste por cada renglón con diferencia, dentro de la unidad que tiene sus insumos."""
    ajustes.exigir_sin_pendientes(trabajo, [r.insumo for r in con_diferencia])
    return [
        Ajuste.objects.create(
            insumo=r.insumo,
            en_mas=r.diferencia > 0,
            **_en_su_unidad(r),
            cantidad_en_opus=abs(r.diferencia),
            motivo=MotivoDeAjuste.CONTEO_FISICO,
            solicitado_por=quien,
            conteo=conteo,
        )
        for r in con_diferencia
    ]


def _en_su_unidad(renglon: RenglonDeConteo) -> dict:
    """La diferencia del renglón, sin signo, de regreso en la unidad en que se contó (al libro
    va la diferencia exacta, en unidad de Opus). Si ahí redondea a 0 (un vagón de 10 000 000 kg y
    0.0001 kg de diferencia), va en la de Opus: no hay ajustes de cantidad cero."""
    diferencia = abs(renglon.diferencia)
    de_compra, unidad = renglon.unidad_de_compra, renglon.su_unidad
    if not unidad.desde_opus(diferencia):
        de_compra, unidad = None, unidades.OPUS
    return {
        "unidad_de_compra": de_compra,
        "unidad": unidad.nombre_en(renglon.insumo),
        "factor": unidad.factor,
        "cantidad": unidad.desde_opus(diferencia),
    }


def _cerrar(quien, conteo: Conteo) -> None:
    ahora = timezone.now()
    conteo.estado = EstadoDeConteo.CERRADO
    conteo.enviado_por = conteo.resuelto_por = quien
    conteo.enviado_en = conteo.resuelto_en = ahora
    conteo.save()


def _resolver(quien, conteo: Conteo, estado, motivo: str = "") -> None:
    conteo.estado = estado
    conteo.resuelto_por = quien
    conteo.resuelto_en = timezone.now()
    conteo.motivo_de_rechazo = motivo
    conteo.save(update_fields=["estado", "resuelto_por", "resuelto_en", "motivo_de_rechazo"])


def _ajustes(conteo: Conteo):
    return conteo.ajustes.select_related("insumo").order_by("pk")


def _bloquear(conteo: Conteo) -> None:
    """Bloquea el conteo hasta el fin de la transacción y lo vuelve a leer: quien lo captura,
    lo envía, lo cierra o lo descarta a la vez se forma en fila y ya ve lo que hizo el otro."""
    if not Conteo.objects.select_for_update(of=("self",)).filter(pk=conteo.pk).exists():
        raise ConteoRechazado("El conteo ya se descartó.")
    conteo.refresh_from_db()


def _bloquear_capturando(conteo: Conteo) -> None:
    _bloquear(conteo)
    _exigir_capturando(conteo)


def _exigir_capturando(conteo: Conteo) -> None:
    if conteo.estado != EstadoDeConteo.CAPTURANDO:
        estado = conteo.get_estado_display().lower()
        raise ConteoRechazado(f"El {conteo} ya no se captura: está {estado}.")


def _exigir_por_autorizar(quien, conteo: Conteo) -> None:
    _bloquear(conteo)
    if conteo.estado != EstadoDeConteo.POR_AUTORIZAR:
        raise ConteoRechazado(f"El {conteo} no está por autorizar.")
    if not le_toca_autorizar(quien, conteo):
        raise ConteoRechazado(
            "No puedes autorizar este conteo: nadie autoriza lo que creó, llenó o envió, salvo "
            "dirección."
        )


def le_toca_autorizar(usuario, conteo: Conteo) -> bool:
    """¿Le toca a `usuario` autorizar (o rechazar) el conteo? Sin mirar su estado: con el permiso en
    alguna obra de su almacén, y ninguno de sus autores (`autores`), salvo con dirección en alguna.
    La pregunta del dominio y de la pantalla."""
    return acceso.autoriza_en_su_almacen(
        usuario, Accion.AUTORIZAR_AJUSTES, conteo.obra_id, autor=autores(conteo)
    )


def no_autoriza_por_autor(usuario, conteo: Conteo) -> bool:
    """¿Está por autorizar y `usuario`, que tiene el permiso de autorizarlo en alguna obra de su
    almacén, no lo autoriza por ser uno de sus autores? A él la pantalla le dice por qué; a quien no
    tiene el permiso, no."""
    return (
        conteo.estado == EstadoDeConteo.POR_AUTORIZAR
        and acceso.en_su_almacen(acceso.AUTORIZAN_AJUSTES, usuario, conteo.obra_id)
        and not le_toca_autorizar(usuario, conteo)
    )


def autores(conteo: Conteo) -> set[int]:
    """Los pks de quien lo abrió, quien lo envió y quienes lo contaron (`intervinieron`). En la
    base lo dice `donde_es_autor`: un autor nuevo entra en las dos."""
    suyos = {conteo.creado_por_id, conteo.enviado_por_id}
    suyos.update(u.pk for u in conteo.intervinieron.all())
    return suyos - {None}


def donde_es_autor(usuario) -> Q:
    """Para filtrar conteos: aquellos de los que `usuario` es autor (`autores`, en la base).
    Quienes lo contaron van en una subconsulta y no en un join, que repetiría cada conteo por
    cada persona que lo contó e inflaría lo que se cuente después."""
    lo_conto = Conteo.objects.filter(intervinieron=usuario.pk).values("pk")
    return Q(creado_por=usuario.pk) | Q(enviado_por=usuario.pk) | Q(pk__in=lo_conto)


def _registrar_con_importe(quien, conteo: Conteo, que: str) -> None:
    """Deja en el historial lo que se hizo con el conteo, cuántas diferencias tuvo y su importe
    neto, sin IVA."""
    historial.registrar(
        quien,
        f"{que} ({_n_diferencias(conteo.ajustes.count())}).",
        detalle={
            "conteo": conteo.pk,
            "obra": conteo.obra_id,
            "importe": str(importes(conteo).neto),
        },
    )


def _n_diferencias(n: int) -> str:
    return "1 diferencia" if n == 1 else f"{n} diferencias"

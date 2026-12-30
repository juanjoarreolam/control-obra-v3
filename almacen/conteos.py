"""Conteos de un almacén: la captura de lo que de verdad hay, de algunos o de todos los insumos, en
una de dos clases (`Conteo.inicial`). Las dos vuelven cada diferencia contra la existencia un ajuste
de inventario y se autorizan completas, una sola vez: el **conteo físico** corrige las existencias;
el **inventario inicial** las fija en una obra en curso (abajo).

    crear(quien, obra, *, todos=False) -> Conteo     # el del almacén de la obra; todos: los que
                                                     # tienen existencia
    crear_inventario_inicial(quien, obra) -> Conteo  # todos los que tienen existencia; uno por
                                                     # almacén
    inventario_inicial(obra) -> Conteo | None        # el de su almacén: en captura, por autorizar o
                                                     # hecho; nunca uno rechazado
    abierto(obra) -> Conteo | None                   # el de su almacén que se captura o espera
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
    sobrante_del_inventario_inicial(obra) -> {pk del insumo: Sobrante}  # .importe, .registrado
    descartar(conteo)
    enlace(conteo, obra=None) -> str                 # la pantalla del conteo, entrando por esa obra
    registrar_precios_previos(fuente)                # `compras` da el precio de las compras previas

**Es del almacén, no de la obra** (ADR 0039): hay a lo más un conteo abierto por almacén, el mismo
desde cualquiera de las obras que surte, y trae todo lo que hay, lo haya comprado quien sea.
`Conteo.obra` es la obra desde la que se abrió: cada renglón lleva la ficha que representa a su
clave ante ella (`almacenes.representa`), con su descripción y su costo de Opus, y ninguna clave
está dos veces aunque dos obras tengan ficha de ella. Sus ajustes conservan la ficha de su renglón.
Basta el permiso en una de esas obras para capturarlo, enviarlo o autorizarlo.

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

**Abrirlo** toma primero, compartidas, las ligas de las obras de su almacén
(`almacenes.fijar_obras`), hasta que queda guardado: ninguna obra entra ni sale de un almacén con un
conteo abierto (`almacen.conexiones`), y así la que se está conectando lo ve o él la ve ya
conectada.

**Unidad de trabajo** (`libro.unidad_de_trabajo`): después del conteo, contar la abre con el
insumo del renglón (la regla del ajuste pendiente y lo registrado se leen ya bloqueados);
terminar y autorizar, con todos los insumos que tienen diferencia (los de sus ajustes), de
una vez y por pk, y los ajustes se aplican dentro sin volver a bloquearlos. El precio de las
compras previas se lee antes de abrirla. Lo que el libro
rechaza al aplicarlos llega tal cual (`libro.MovimientoRechazado`).
Quién captura lo dice su familia en `almacen.acceso` (`del_conteo`); autorizar y rechazar se
revisan aquí (`AUTORIZAR_AJUSTES` en alguna de las obras del almacén, `le_toca_autorizar`): nadie
que lo haya abierto, contado o enviado lo autoriza ni lo rechaza, tampoco con el permiso de otra de
esas obras, salvo dirección en alguna de ellas (ADR 0002). Contar es agregar,
quitar, contar o vaciar un renglón: se anota en `intervinieron` con el conteo ya bloqueado y solo
si algo cambió (guardar sin cambios, o cambiar solo la unidad, no cuenta); descartar el conteo se
lleva su rastro.

**Inventario inicial** (#49): el conteo con el que una obra en curso fija sus existencias en una
fecha, una sola vez; las obras nuevas arrancan en cero y no lo necesitan. Se captura y se envía
como un conteo físico y, como él, se autoriza completo: cambia existencias y costos de toda la
obra de una vez, así que lleva la segunda firma. El faltante contra lo registrado al capturar
cada insumo (`libro.existencia`: recepciones al almacén menos salidas, traspasos enviados y
devoluciones a proveedor; sin lo que llegó directo al frente ni lo que va en tránsito) sale al
autorizarse como consumo previo al conteo, cargado a la obra sin partida y al costo promedio; lo
que salió entre la captura y la autorización se descuenta aparte; el sobrante entra al precio de
las compras previas del insumo o, si no las tiene, a su costo de Opus, y a ese precio lo ve quien
lo autoriza (`importes`). Su `resuelto_en` es la fecha del inventario inicial: la de la
autorización o, sin diferencias, la del cierre. Hecho (`INVENTARIO_INICIAL_HECHO`: autorizado,
o cerrado, también los que antes se cerraban sin autorización con sus ajustes «aplicado»), toda
salida se registra: no hay otro inventario inicial, así que un faltante posterior ya no es
consumo previo sino un ajuste que se autoriza (conteo físico o ajuste suelto). Uno rechazado no
cuenta como el de la obra: se puede abrir otro. El sobrante de un insumo con compras previas es
material de ellas: el reporte de costo se lo descuenta (`sobrante_del_inventario_inicial`, el
importe con que entró y la fecha en que se registró).

El precio de las compras previas vive en `compras`, arriba de `almacen`: `compras` registra en
su `AppConfig.ready` una fuente `fuente(obra) -> {pk del insumo: precio por unidad de Opus}`.
Sin fuente, todo sobrante entra al costo de Opus.
"""

import datetime
from collections.abc import Callable
from decimal import Decimal
from functools import partial
from typing import NamedTuple

from django.db import IntegrityError, transaction
from django.db.models import F, Max, Q, Sum
from django.db.models.functions import TruncDate
from django.urls import reverse
from django.utils import timezone

from almacen import acceso, ajustes, almacenes, libro, unidades
from almacen.ajustes import AjusteRechazado
from almacen.models import (
    CONTEOS_ABIERTOS,
    INVENTARIO_INICIAL_HECHO,
    Ajuste,
    Conteo,
    EstadoDeAjuste,
    EstadoDeConteo,
    MotivoDeAjuste,
    RenglonDeConteo,
    TipoDeDocumento,
    UnidadDeCompra,
)
from cuentas import historial
from cuentas.acciones import Accion
from cuentas.fechas import fecha
from cuentas.lo_mostrado import NO_SE_SABE, Juicio, juzgar, los_que_otro_cambio
from cuentas.permisos import puede, tiene
from obras import avisos
from presupuesto.models import Insumo

# Lo que dice un renglón: lo contado y el pk de su unidad de compra (None: la de Opus); None si está
# sin contar.
LoQueDice = tuple[Decimal, int | None] | None

# Una diferencia de esto o menos, en la unidad de Opus, no es diferencia: la pantalla, con cuatro
# decimales, no la alcanza a decir. Solo la del conteo: la existencia se juzga con
# `unidades.es_residuo`.
_SE_LEE_CERO = unidades.TOPE_DEL_RESTO

FuenteDePrecios = Callable[[object], dict[int, Decimal]]

_precios_previos: FuenteDePrecios | None = None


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


class Sobrante(NamedTuple):
    """Lo que de un insumo sobró en el inventario inicial cerrado de su obra."""

    importe: Decimal  # cantidad × costo de su movimiento, sin redondear y sin IVA
    registrado: datetime.date  # la fecha local de su movimiento, con la que el cuadre lo corta


def registrar_precios_previos(fuente: FuenteDePrecios | None) -> FuenteDePrecios | None:
    """Declara de dónde sale el precio de las compras previas; devuelve la fuente anterior."""
    global _precios_previos
    anterior, _precios_previos = _precios_previos, fuente
    return anterior


@transaction.atomic
def crear(quien, obra, *, todos: bool = False) -> Conteo:
    """Abre un conteo físico del almacén de la obra, desde ella; con `todos`, un renglón por cada
    insumo con existencia."""
    almacen = almacenes.fijar_obras([obra])[obra.pk]
    return _crear(quien, obra, almacen, todos=todos, inicial=False)


@transaction.atomic
def crear_inventario_inicial(quien, obra) -> Conteo:
    """Abre el inventario inicial con todos los insumos que tienen existencia registrada."""
    almacen = almacenes.fijar_obras([obra])[obra.pk]
    hecho = Conteo.objects.filter(
        almacen=almacen, inicial=True, estado__in=INVENTARIO_INICIAL_HECHO
    ).first()
    if hecho:
        raise ConteoRechazado(
            f"La obra ya tiene su inventario inicial, del {fecha(hecho.resuelto_en)}: "
            "las diferencias de ahora se corrigen con un conteo físico."
        )
    return _crear(quien, obra, almacen, todos=True, inicial=True)


def inventario_inicial(obra) -> Conteo | None:
    """El del almacén de la obra: el que se captura, el que espera autorización o el hecho. Uno
    rechazado no cuenta: tras él, el almacén no tiene inventario inicial y se puede abrir otro."""
    return (
        Conteo.objects.filter(almacen__surte__obra=obra, inicial=True)
        .exclude(estado=EstadoDeConteo.RECHAZADO)
        .first()
    )


def _crear(quien, obra, almacen: int, *, todos: bool, inicial: bool) -> Conteo:
    """`almacen`: el pk del que surte a la obra, con sus ligas ya tomadas."""
    try:
        with transaction.atomic():
            conteo = Conteo.objects.create(
                almacen_id=almacen, obra=obra, creado_por=quien, inicial=inicial
            )
    except IntegrityError as error:
        ya = abierto(obra)
        nombre = "inventario inicial" if ya and ya.inicial else "conteo físico"
        donde = f"el almacén {almacenes.de(obra)}" if almacenes.comparte(obra) else "la obra"
        if ya and ya.estado == EstadoDeConteo.POR_AUTORIZAR:
            # Enviado ya no se descarta: solo queda que se autorice o se rechace.
            raise ConteoRechazado(
                f"Ya hay un {nombre} por autorizar en {donde}: espera a que se autorice o se "
                "rechace."
            ) from error
        raise ConteoRechazado(
            f"Ya hay un {nombre} abierto en {donde}: termínalo o descártalo antes."
        ) from error
    if todos:
        insumos = Insumo.objects.filter(pk__in=libro.existencias(obra))
        RenglonDeConteo.objects.bulk_create(
            RenglonDeConteo(conteo=conteo, insumo=insumo, unidad=insumo.unidad)
            for insumo in insumos
        )
    return conteo


def abierto(obra) -> Conteo | None:
    return Conteo.objects.filter(almacen__surte__obra=obra, estado__in=CONTEOS_ABIERTOS).first()


@transaction.atomic
def agregar(quien, conteo: Conteo, insumo) -> RenglonDeConteo:
    """Agrega un insumo que pasa por el almacén (`ajustes.pasa_por_el_almacen`) al conteo, con
    `quien` entre sus autores. `insumo` es una ficha de cualquiera de las obras del almacén; el
    renglón lleva la que representa a su clave ante la obra del conteo. Si la clave ya estaba,
    devuelve su renglón, aunque haya dejado de pasar, y no anota a nadie."""
    _bloquear_capturando(conteo)
    if not conteo.almacen.surte.filter(obra=insumo.obra_id).exists():
        raise ConteoRechazado("El insumo no es del almacén del conteo.")
    ya_estaba = RenglonDeConteo.objects.filter(conteo=conteo, insumo__clave=insumo.clave).first()
    if ya_estaba is not None:
        return ya_estaba
    insumo = almacenes.representa(conteo.obra, insumo)
    ajustes.exigir_que_pase_por_el_almacen(insumo, ConteoRechazado)
    renglon = RenglonDeConteo.objects.create(conteo=conteo, insumo=insumo, unidad=insumo.unidad)
    conteo.intervinieron.add(quien)
    return renglon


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
    avisos.avisar_en(
        almacenes.las_de_su_almacen(conteo.obra),
        f"{quien} envió un {conteo} con {_n_diferencias(len(diferencias))} por autorizar.",
        a_quienes_puedan=[Accion.AUTORIZAR_AJUSTES],
        de=quien,
        enlace=partial(enlace, conteo),
        abre=acceso.del_conteo(conteo).abre,
    )
    return conteo


@transaction.atomic
def autorizar(quien, conteo: Conteo) -> None:
    """Aplica todos los ajustes del conteo juntos: si uno no se puede (la existencia bajó y ya
    no alcanza), no se aplica ninguno. El sobrante del inventario inicial entra al precio de las
    compras previas o al costo de Opus. Queda en el historial y avisa a quien lo envió."""
    _exigir_por_autorizar(quien, conteo)
    lista = list(_ajustes(conteo))
    # El precio de las compras previas se lee antes de tomar los insumos.
    costo_de_sobrante = _precio_de_sobrante(conteo.obra) if conteo.inicial else None
    # Todos los insumos de entrada y por pk: aplicarlos uno por uno en el orden de los ajustes
    # podría cruzarse con quien los toma por pk.
    with libro.unidad_de_trabajo([ajuste.insumo for ajuste in lista]):
        for ajuste in lista:
            ajustes.aplicar(quien, ajuste, costo_de_sobrante=costo_de_sobrante)
            ajustes.resolver(quien, ajuste, EstadoDeAjuste.AUTORIZADO)
    _resolver(quien, conteo, EstadoDeConteo.AUTORIZADO)
    _registrar_con_importe(quien, conteo, f"Autorizó el {conteo} de {conteo.obra}")
    avisos.avisar_en(
        almacenes.las_de_su_almacen(conteo.obra),
        f"{quien} autorizó el {conteo}.",
        a=[conteo.enviado_por],
        de=quien,
        enlace=partial(enlace, conteo),
        abre=acceso.del_conteo(conteo).abre,
    )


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
        f"Rechazó el {conteo} de {conteo.obra}: {motivo}",
        detalle={"conteo": conteo.pk, "obra": conteo.obra_id},
    )
    avisos.avisar_en(
        almacenes.las_de_su_almacen(conteo.obra),
        f"{quien} rechazó el {conteo}: {motivo}",
        a=[conteo.enviado_por],
        de=quien,
        enlace=partial(enlace, conteo),
        abre=acceso.del_conteo(conteo).abre,
    )


def sobrante_del_inventario_inicial(obra) -> dict[int, Sobrante]:
    """Por pk del insumo, el sobrante del inventario inicial hecho de la obra (autorizado o
    cerrado, `INVENTARIO_INICIAL_HECHO`; sus ajustes en más): el importe con que entró al almacén,
    cantidad × costo de su movimiento sin redondear (el que suman `libro.cuadre` y
    `libro.consumo`, no el de `importes`, que va a centavos), y la fecha local de su registro. El
    faltante no está: es consumo previo. Sin inventario inicial hecho, vacío. Una consulta; dos si
    hay sobrante."""
    en_mas = list(
        Ajuste.objects.filter(
            conteo__obra=obra,
            conteo__inicial=True,
            conteo__estado__in=INVENTARIO_INICIAL_HECHO,
            en_mas=True,
        ).only("pk")
    )
    filas = (
        libro.de_los_origenes(en_mas)
        .order_by()
        .values("insumo")
        .annotate(
            importe=Sum(F("cantidad") * F("costo_unitario"), output_field=libro.IMPORTE),
            registrado=Max(TruncDate("registrado_en")),
        )
    )
    return {fila["insumo"]: Sobrante(fila["importe"], fila["registrado"]) for fila in filas}


def importes(conteo: Conteo) -> Importes:
    """El importe de cada ajuste del conteo (`ajustes.importes`: el de su movimiento si ya se
    aplicó; si no, a costo promedio, y el sobrante del inventario inicial al precio al que
    entraría al autorizarse) y el neto, sin IVA: el sobrante suma y el faltante resta."""
    lista = list(_ajustes(conteo))
    costo_de_sobrante = _precio_de_sobrante(conteo.obra) if conteo.inicial else None
    por_ajuste = ajustes.importes(lista, costo_de_sobrante=costo_de_sobrante)
    neto = sum((por_ajuste[a.pk] if a.en_mas else -por_ajuste[a.pk] for a in lista), Decimal(0))
    return Importes(por_ajuste, neto)


@transaction.atomic
def descartar(conteo: Conteo) -> None:
    """Borra un conteo que aún se captura. Uno enviado o cerrado ya no se captura:
    `ConteoRechazado` con mensaje, y se queda."""
    _bloquear_capturando(conteo)
    conteo.delete()


def enlace(conteo: Conteo, obra=None) -> str:
    """La pantalla del conteo, entrando por `obra`, una de las que surte su almacén: es la de su
    menú y a la que regresa. La dirección solo la dice si no es la del conteo; sin ella, la pantalla
    va por la primera que abra quien la pide (`acceso.su_obra`)."""
    liga = reverse("almacen:conteo", args=[conteo.pk])
    return liga if obra is None or obra.pk == conteo.obra_id else f"{liga}?obra={obra.pk}"


def _precio_de_sobrante(obra) -> Callable[[Insumo], Decimal]:
    """Al que entra el sobrante: el precio de las compras previas o el costo de Opus."""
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
    """¿Le toca a `usuario` autorizar (o rechazar) el conteo? Sin mirar su estado: ninguno de sus
    autores (`autores`) lo autoriza, salvo dirección. Basta el permiso, o dirección, en una de las
    obras que surte su almacén. La pregunta del dominio y de la pantalla."""
    suyos = autores(conteo)
    return any(
        puede(usuario, Accion.AUTORIZAR_AJUSTES, obra, autor=suyos)
        for obra in almacenes.obras(conteo.almacen)
    )


def no_autoriza_por_autor(usuario, conteo: Conteo) -> bool:
    """¿Está por autorizar y `usuario`, que tiene el permiso en una obra de su almacén, no lo
    autoriza por ser uno de sus autores? A él la pantalla le dice por qué; a quien no tiene el
    permiso, no."""
    return (
        conteo.estado == EstadoDeConteo.POR_AUTORIZAR
        and any(
            tiene(usuario, Accion.AUTORIZAR_AJUSTES, obra)
            for obra in almacenes.obras(conteo.almacen)
        )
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

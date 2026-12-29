"""Los almacenes y las obras que surten (ADR 0038): el único lugar que los crea, los renombra, les
conecta o les separa una obra, y dice cuál es el de cada una.

    de(obra) -> Almacen                       # el que la surte: cada obra tiene uno y solo uno
    ligas(obras) -> {obra_pk: almacen_pk}     # el de cada una, para la unidad de trabajo
    solo_de(obra) -> QuerySet[Almacen]        # el suyo si no surte a otra obra; si no, vacío
    comun(obra) -> Almacen | None             # el suyo si surte también a otra; si no, None
    obras(almacen) -> list[Obra]              # las que surte, por nombre
    obras_del_de(obra) -> QuerySet[Obra]      # las que surte el suyo, también ella
    los_que_surten(obras) -> subconsulta      # los almacenes (pk) de varias obras, para filtrar
    obras_de_los_que_surten(obras) -> subconsulta  # y las obras (pk) de esos almacenes
    surtidos(almacenes) -> {almacen_pk: Surtido}   # cada uno (pks) con las obras que surte y cómo
                                              # lo nombra una pantalla que no se ve desde él
    otros(obra) -> [Surtido]                  # los demás almacenes: a dónde le envía la obra
    como_se_llama(obra) -> str                # «Almacén Cumbres: surte a …», si es común; o, si
                                              # surte solo a ella, «Almacén de Torre Norte»
    representante(obra, clave, ultimo)        # la expresión del insumo con que ve una clave
    insumos(obra) -> QuerySet[Insumo]         # uno por clave de las obras del almacén, con el que
                                              # la representa ante la obra
    representantes(almacen, claves) -> {clave: Insumo}  # el de cada clave ante el almacén, sin
                                              # preguntar por una obra; sin las que nadie tiene
    donde_dar_de_alta(almacen) -> Obra        # la que recibe una clave que ninguna de sus obras
                                              # tiene, si no la pide una
    vistos_desde(obras, claves) -> {(obra_pk, clave): Insumo}   # con qué insumo ve cada una de unas
                                              # obras del almacén cada clave que ya se movió
    el_de(obra, insumo) -> Insumo | None      # el que representa a la clave de `insumo`, que es de
                                              # una obra del mismo almacén; si no lo es, None
    nace_con(obra) -> Almacen                 # el suyo, al darla de alta (lo llama `almacen.apps`)
    asegurar(obras) -> {obra_pk: almacen_pk}  # `compartir`, y le da el suyo a la que no tenga
    renombrar_con_la_obra(obra_pk, antes)     # tras renombrar la obra (también `almacen.apps`)

    catalogo() -> [(Almacen, [Obra])]         # todos, por nombre, con las obras que surte cada uno
    renombrar(quien, almacen, nombre, *, mostrado=None)
    conectar(quien, obra, almacen, *, confirmado="") -> bool    # False: ya la surtía
    separar(quien, obra, almacen) -> Almacen | None             # el nuevo; None: ya no la surtía
    por_conectar(almacen) / por_separar(almacen) -> [Movible]   # cada obra y qué se lo impide
    detenido_por_un_conteo(almacen) -> str                      # por qué hoy no entra ni sale nadie
    descripciones_distintas(obra, almacen) -> [Diferencia]      # lo que se confirma al conectar
    huella(diferencias) -> str                                  # `confirmado`: las que se vieron
    con_historia(obras) -> {obra_pk}                            # las que ya no cambian de almacén
    con_traspaso_en_camino(obras) -> {obra_pk: Traspaso}        # ni estas, hasta que se reciba
    AlmacenRechazado(.motivos) / PorConfirmar(.diferencias)

    choques(obra, insumos) -> [ChoqueEntreObras]    # contra las demás obras, antes de publicarlos
    bloquear_para_publicar(obra) -> None            # `libro.bloquear_para_publicar`, que lo llama

    compartir(obras) -> {obra_pk: almacen_pk}  # `ligas`, sin que cambien hasta el fin de la
    fijar(obras) -> {obra_pk: almacen_pk}      # transacción; `fijar`, también sus almacenes
    apartar(obra) -> int                       # el suyo (pk), para uno a la vez
    pedir(almacenes) -> None                   # para crearles existencias (`libro`)

Un almacén puede surtir a varias obras; la **liga** (`ObraDelAlmacen`) dice cuál es el de cada una.
Los insumos son por obra, así que la misma clave es un insumo distinto en cada obra del almacén, y
todos comparten una sola existencia (`almacen.libro`).

**El insumo que representa a una clave ante una obra** es el suyo, si lo tiene; si no, el del
último movimiento de esa existencia y, si la clave no se ha movido, el de pk menor. Así un renglón
de existencias es uno por clave y, en un almacén de una sola obra, siempre el insumo de esa obra.
Lo que entra al almacén sin ser de ninguna obra (un traspaso) lleva el de su último movimiento o el
de pk menor (`representantes`); si ninguna la tiene, se da de alta en una obra que ya tenga historia
(`donde_dar_de_alta`): la que se acaba de conectar no queda amarrada por algo que no movió.

**Nacer.** Dar de alta una obra crea su almacén, con su nombre, y la liga, en la transacción de
quien la da de alta (receptor de `Obra`; `bulk_create` no manda señales, y quien lo usa llama a
`nace_con`). Si el nombre ya lo lleva otro almacén, aunque cambie en mayúsculas, el siguiente libre:
«Torre Norte (2)». La que se haya dado de alta sin él (la versión anterior de la app, mientras se
despliega la que trajo los almacenes) lo recibe la primera vez que mueve material (`asegurar`).

**Renombrar.** Quien no comparte almacén no nota que existe: al renombrar la obra, el almacén que
surte solo a ella y todavía se llama como ella se renombra también. Con otro nombre, o compartido,
no se toca. Corre al confirmarse el cambio de la obra, en su propia transacción, con la liga de la
obra compartida y luego la fila del almacén: nadie toma un almacén con una obra ya tomada
(ADR 0010). El administrador le pone otro nombre desde el catálogo (`renombrar`): único sin
distinguir mayúsculas ni espacios de más, como el de una empresa.

**Conectar y separar.** Quien administra obras conecta una al almacén de otra, o la separa y le
vuelve a tocar el suyo. Se mueve solo la obra sin historia (`con_historia`), así que ningún
movimiento cambia de almacén; el que la recibe sí puede tenerlos. Con un conteo abierto en el que
deja o en el que la recibe, nadie entra ni sale: contaría unas obras y se autorizaría con otras.
Tampoco sale la obra de quien pidió un ajuste que sigue por autorizar y solo tiene rol en ella: el
aviso de cómo se resolvió no tendría dónde llegarle. Por lo mismo tampoco sale la que envió un
traspaso que sigue en tránsito, aunque llevara solo insumos de otra (`con_traspaso_en_camino`): en
ella dejarían de verlo y de enterarse de lo que no llegó. La misma clave tiene que estar en la misma
unidad de Opus en todas las obras del almacén (`presupuesto.unidad_de_opus`); si trae otra
descripción, el administrador la ve y confirma. Las dos cosas, solo de lo que se almacena: una clave
que se compra en alguna de las dos partes, o que ya se movió (`_que_se_almacenan`). El almacén que
se queda sin obras se borra.

**Publicar** un presupuesto en una obra que comparte almacén compara sus claves con las de las demás
obras con la misma regla (`choques`, que `almacen.apps` registra en `presupuesto.publicacion`): otra
unidad es un conflicto que solo se resuelve conservando la del almacén (la de lo que ya se movió,
aunque ninguna otra obra tenga la clave); otra descripción se avisa.

Todo se revisa **con los candados tomados** (ADR 0010, enmienda del 2026-12-28): la liga de la obra
que se mueve y luego los almacenes que participan, por pk, `FOR UPDATE`. Quien mueve material, pide
un ajuste o envía un traspaso tiene su liga compartida hasta confirmar (`libro.unidad_de_trabajo`),
y quien abre un conteo o publica, además, su almacén (`fijar`, `bloquear_para_publicar`; `apartar`
si es un inventario inicial): o termina antes y aquí ya se ve lo que dejó, o espera y sigue en el
almacén nuevo. Conectar y separar no se protegen contra el doble envío (ADR 0032): el segundo
encuentra que ya está hecho y no cambia nada. Cada cambio queda en el historial; un rechazo, no.
"""

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from itertools import chain, count

from django.db import IntegrityError, connection, transaction
from django.db.models import BigIntegerField, Exists, F, OuterRef, Q, QuerySet, Subquery
from django.db.models.functions import Coalesce

from almacen.models import (
    CONTEOS_ABIERTOS,
    INVENTARIO_INICIAL_HECHO,
    Ajuste,
    Almacen,
    Conteo,
    EstadoDeAjuste,
    EstadoDeConteo,
    Existencia,
    Movimiento,
    ObraDelAlmacen,
    ObraDelInventarioInicial,
    RenglonDeConteo,
    RenglonDeTraspaso,
    Traspaso,
)
from cuentas import historial, permisos
from cuentas.acciones import Accion
from cuentas.listas import en_lista
from cuentas.lo_mostrado import lo_que_queda
from obras.models import Obra
from presupuesto import unidad_de_opus
from presupuesto.models import Insumo, que_se_compran, se_compra
from presupuesto.publicacion import ChoqueEntreObras

# Django no trae FOR SHARE. Por pk, como todo candado de estas filas (ADR 0010).
_LIGAS_COMPARTIDAS = f"""
SELECT obra_id, almacen_id FROM "{ObraDelAlmacen._meta.db_table}"
WHERE obra_id = ANY(%s) ORDER BY obra_id FOR SHARE
"""
_ALMACENES_COMPARTIDOS = f"""
SELECT id FROM "{Almacen._meta.db_table}" WHERE id = ANY(%s) ORDER BY id FOR SHARE
"""
_ALMACENES_PEDIDOS = f"""
SELECT id FROM "{Almacen._meta.db_table}" WHERE id = ANY(%s) ORDER BY id FOR KEY SHARE
"""


class AlmacenRechazado(Exception):
    """No se puede conectar, separar o renombrar; los `motivos` son para el administrador."""

    def __init__(self, *motivos: str):
        super().__init__(" ".join(motivos))
        self.motivos = motivos


class PorConfirmar(Exception):
    """La obra se puede conectar, pero trae claves con otra descripción que el administrador no ha
    confirmado: `diferencias`."""

    def __init__(self, diferencias: "list[Diferencia]"):
        super().__init__("Hay claves con otra descripción.")
        self.diferencias = diferencias


@dataclass(frozen=True)
class Surtido:
    """Un almacén con las obras que surte, por nombre. Como texto, el nombre con que se lo conoce
    desde fuera: el suyo si surte a varias; si surte a una, el de ella, que no sabe que lo tiene."""

    almacen: Almacen
    obras: tuple[Obra, ...]

    @property
    def comun(self) -> bool:
        return len(self.obras) > 1

    @property
    def con_sus_obras(self) -> str:
        if not self.comun:
            return str(self)
        return f"{self.almacen}: surte a {en_lista([o.nombre for o in self.obras])}"

    def __str__(self) -> str:
        return str(self.obras[0] if len(self.obras) == 1 else self.almacen)


@dataclass(frozen=True)
class Movible:
    """Una obra que se conectaría o se separaría, y qué se lo impide hoy (vacío: se puede)."""

    obra: Obra
    impedimentos: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Diferencia:
    """Una clave que se almacena y no dice lo mismo en la obra que se mueve o que publica (`aqui`)
    que en una de las del almacén (`alla`): los dos insumos."""

    clave: str
    alla: Insumo
    aqui: Insumo


def de(obra) -> Almacen:
    return Almacen.objects.get(ligas__obra=obra)


def ligas(obras) -> dict[int, int]:
    """El almacén (pk) que surte a cada una de `obras` (pks), en una consulta y por pk de obra."""
    return dict(
        ObraDelAlmacen.objects.filter(obra__in=obras)
        .order_by("obra_id")
        .values_list("obra_id", "almacen_id")
    )


def compartir(obras) -> dict[int, int]:
    """`ligas(obras)` tomadas `FOR SHARE`: hasta el fin de la transacción ninguna de esas obras
    cambia de almacén, y no estorba a quien también las comparte. Si alguien la está cambiando,
    espera y da la nueva."""
    with connection.cursor() as cursor:
        cursor.execute(_LIGAS_COMPARTIDAS, [sorted(obras)])
        return dict(cursor.fetchall())


def fijar(obras) -> dict[int, int]:
    """`asegurar(obras)` y, después, sus almacenes `FOR SHARE`: hasta el fin de la transacción
    ninguna obra entra ni sale de ellos. Lo pide quien abre un conteo."""
    suyas = asegurar(obras)
    with connection.cursor() as cursor:
        cursor.execute(_ALMACENES_COMPARTIDOS, [sorted(set(suyas.values()))])
    return suyas


def apartar(obra) -> int:
    """El almacén (pk) de la obra, `FOR NO KEY UPDATE`: hasta el fin de la transacción ninguna obra
    entra ni sale de él y nadie más lo aparta. Lo pide quien abre un inventario inicial, para que
    dos a la vez, desde dos obras, no encuentren los dos que se puede. Quien ya lo apartó puede
    `fijar`; al revés no: dos que lo comparten y luego lo quieren para sí se traban."""
    suyo = asegurar([obra.pk])[obra.pk]
    _tomar([suyo], no_key=True)
    return suyo


def pedir(almacenes, *, para_dar_de_alta: bool = False) -> None:
    """Las filas de `almacenes` (pks) con el candado que pide una llave foránea que apunta a ellas,
    `FOR KEY SHARE`: quien les crea una existencia las pide aquí, antes que las existencias y los
    insumos, y no al confirmar, cuando ya tiene insumos que quien publica espera con el almacén
    tomado. No estorba a quien publica; espera a quien conecta o separa.

    `para_dar_de_alta`: si después las va a compartir (`altas_en`), de una vez `FOR SHARE`; subir de
    un candado al otro se cruzaría con quien espera la fila en medio."""
    with connection.cursor() as cursor:
        cursor.execute(
            _ALMACENES_COMPARTIDOS if para_dar_de_alta else _ALMACENES_PEDIDOS,
            [sorted(set(almacenes))],
        )


def asegurar(obras) -> dict[int, int]:
    """`compartir(obras)`, dándole antes su almacén a la que no lo tenga."""
    suyas = compartir(obras)
    if sin := set(obras) - suyas.keys():
        _darles_el_suyo(sin)
        suyas = compartir(obras)
    return suyas


def _darles_el_suyo(obras: Iterable[int]) -> None:
    """Su almacén a cada una de `obras` (pks), que no tienen. Si otro se lo da a la vez, se queda
    con el del otro."""
    for obra in Obra.objects.filter(pk__in=obras).order_by("pk"):
        try:
            with transaction.atomic():
                nace_con(obra)
        except IntegrityError:
            if not ligas([obra.pk]):
                raise


def solo_de(obra) -> QuerySet[Almacen]:
    """El almacén de la obra si surte solo a ella; ninguno si lo comparte."""
    otras = ObraDelAlmacen.objects.filter(almacen=OuterRef("pk")).exclude(obra=obra)
    return Almacen.objects.filter(~Exists(otras), ligas__obra=obra)


def comun(obra) -> Almacen | None:
    """El almacén de la obra si surte también a otra; None si surte solo a ella. Es la única
    pregunta de «¿comparte almacén?»: lo que cambia en las pantallas de quien comparte sale de aquí.
    Una consulta."""
    otras = ObraDelAlmacen.objects.filter(almacen=OuterRef("pk")).exclude(obra=obra)
    return Almacen.objects.filter(Exists(otras), ligas__obra=obra).first()


def obras(almacen) -> list[Obra]:
    """Las obras que surte el almacén, por nombre. Una consulta."""
    return list(Obra.objects.filter(pk__in=almacen.ligas.values("obra")).order_by("nombre"))


def obras_del_de(obra) -> QuerySet[Obra]:
    """Las obras que surte el almacén de la obra, también ella: para preguntar por todas en una
    consulta (`almacen.acceso.en_su_almacen`)."""
    suyo = ObraDelAlmacen.objects.filter(obra=obra).order_by().values("almacen")
    ligadas = ObraDelAlmacen.objects.filter(almacen__in=suyo).order_by()
    return Obra.objects.filter(pk__in=ligadas.values("obra"))


def los_que_surten(obras) -> QuerySet:
    """Los almacenes (pk) que surten a alguna de `obras`, como subconsulta. Para filtrar lo que es
    del almacén con `almacen__in`: un join a sus obras repetiría cada fila por cada una."""
    return ObraDelAlmacen.objects.filter(obra__in=obras).order_by().values("almacen")


def obras_de_los_que_surten(obras) -> QuerySet:
    """Las obras (pk) que surten los almacenes de `obras`, también ellas, como subconsulta."""
    suyas = ObraDelAlmacen.objects.filter(almacen__in=los_que_surten(obras))
    return suyas.order_by().values("obra")


def surtidos(almacenes: Iterable[int]) -> dict[int, Surtido]:
    """Cada uno de `almacenes` (pks) que surte a alguna obra, con ellas. Una consulta."""
    return _surtidos(ObraDelAlmacen.objects.filter(almacen__in=almacenes))


def otros(obra) -> list[Surtido]:
    """Los almacenes que surten a otras obras y no a esta, por el nombre de su primera obra."""
    suya = getattr(obra, "pk", obra)
    ajenos = ObraDelAlmacen.objects.exclude(almacen__in=los_que_surten([suya]))
    return list(_surtidos(ajenos).values())


def _surtidos(ligas: QuerySet[ObraDelAlmacen]) -> dict[int, Surtido]:
    suyas: dict[Almacen, list[Obra]] = {}
    for liga in ligas.select_related("almacen", "obra").order_by("obra__nombre"):
        suyas.setdefault(liga.almacen, []).append(liga.obra)
    return {almacen.pk: Surtido(almacen, tuple(obras)) for almacen, obras in suyas.items()}


def como_se_llama(obra: Obra) -> str:
    """Cómo dice una pantalla de qué almacén es, vista desde `obra`."""
    suyo = comun(obra)
    if suyo is None:
        return f"Almacén de {obra}"
    return con_las_que_surte(suyo, obras(suyo))


def con_las_que_surte(almacen: Almacen, surtidas: list[Obra]) -> str:
    """El nombre de un almacén común con las obras que surte, ya leídas."""
    return f"Almacén {almacen}: surte a {en_lista([o.nombre for o in surtidas])}"


def representante(obra, clave: str, ultimo: str) -> Coalesce:
    """El insumo (pk) que representa a una clave ante la obra, como expresión de una consulta:
    `clave` y `ultimo` son los campos de esa consulta con la clave y con el insumo de su último
    movimiento."""
    suyo = Insumo.objects.filter(obra=obra, clave=OuterRef(clave)).order_by().values("pk")
    return Coalesce(Subquery(suyo[:1]), F(ultimo), output_field=BigIntegerField())


def insumos(obra) -> QuerySet[Insumo]:
    """Los insumos que se ven desde la obra: los suyos, aunque todavía no tenga almacén, y, de cada
    clave que ella no tiene y otra obra de su almacén sí, el que la representa (arriba). En un
    almacén de una sola obra, los de ella."""
    suya = getattr(obra, "pk", obra)
    del_almacen = Insumo.objects.filter(obra__in=obras_de_los_que_surten([suya]))
    la_tiene = Insumo.objects.filter(obra=suya, clave=OuterRef("clave"))
    la_representa = _la_representa(los_que_surten([suya]), del_almacen)
    de_otra = Q(obra__in=obras_de_los_que_surten([suya])) & ~Exists(la_tiene)
    return Insumo.objects.filter(Q(obra=suya) | (de_otra & Q(pk=la_representa)))


def _la_representa(almacenes, del_almacen: QuerySet[Insumo]) -> Coalesce:
    """El insumo (pk) de la clave del renglón (`clave`) en `almacenes`, un solo almacén, sin
    preguntar por una obra: el de su último movimiento o, si no se ha movido, el de pk menor de
    `del_almacen`, los de sus obras."""
    ultimo = Movimiento.objects.filter(
        existencia__clave=OuterRef("clave"), existencia__almacen__in=almacenes
    ).order_by("-pk")
    primero = del_almacen.filter(clave=OuterRef("clave")).order_by("pk")
    return Coalesce(Subquery(ultimo.values("insumo")[:1]), Subquery(primero.values("pk")[:1]))


def representantes(almacen: Almacen, claves: Iterable[str]) -> dict[str, Insumo]:
    """Una consulta."""
    del_almacen = Insumo.objects.filter(obra__in=almacen.ligas.order_by().values("obra"))
    suyos = del_almacen.filter(
        clave__in=list(claves), pk=_la_representa([almacen.pk], del_almacen)
    ).select_related("obra")
    return {insumo.clave: insumo for insumo in suyos}


def donde_dar_de_alta(almacen: Almacen) -> Obra:
    """La primera, por pk, de las que ya tienen historia y, si ninguna, la primera."""
    suyas = sorted(obras(almacen), key=lambda obra: obra.pk)
    con = con_historia([obra.pk for obra in suyas]) if len(suyas) > 1 else set()
    return next((obra for obra in suyas if obra.pk in con), suyas[0])


def vistos_desde(obras, claves) -> dict[tuple[int, str], Insumo]:
    """El insumo que representa a cada una de `claves` ante cada una de `obras` (pks), todas del
    mismo almacén, donde esas claves ya se movieron: el suyo o, si no la tiene, el del último
    movimiento. Por descripción; los que no son de la obra, después. A lo más dos consultas."""
    vistos = {
        (insumo.obra_id, insumo.clave): insumo
        for insumo in Insumo.objects.filter(obra__in=obras, clave__in=claves).order_by(
            "descripcion", "clave", "obra"
        )
    }
    pares = [(obra, clave) for obra in obras for clave in claves]
    if faltan := {clave for obra, clave in pares if (obra, clave) not in vistos}:
        ultimos = (
            Movimiento.objects.filter(
                existencia__almacen__in=los_que_surten(obras), existencia__clave__in=faltan
            )
            .order_by("existencia_id", "-pk")
            .distinct("existencia_id")
            .select_related("insumo", "existencia")
        )
        representan = {m.existencia.clave: m.insumo for m in ultimos}
        vistos |= {
            (obra, clave): representan[clave]
            for obra, clave in pares
            if (obra, clave) not in vistos and clave in representan
        }
    return vistos


def el_de(obra, insumo: Insumo) -> Insumo | None:
    if insumo.obra_id == getattr(obra, "pk", obra):
        return insumo
    if not obras_del_de(obra).filter(pk=insumo.obra_id).exists():
        return None
    return insumos(obra).select_related("obra").get(clave=insumo.clave)


@transaction.atomic
def nace_con(obra) -> Almacen:
    almacen = _nuevo_para(obra)
    ObraDelAlmacen.objects.create(obra=obra, almacen=almacen)
    return almacen


def _nuevo_para(obra) -> Almacen:
    """Un almacén nuevo, todavía sin obras, con el nombre de la obra o el siguiente libre."""
    return _con_el_nombre_de(obra.nombre, Almacen())


def _con_el_nombre_de(la_obra: str, almacen: Almacen) -> Almacen:
    """`almacen`, guardado con el nombre de la obra (`la_obra`) o el siguiente libre."""
    for nombre in _libres_para(la_obra, almacen.pk):
        almacen.nombre = nombre
        try:
            with transaction.atomic():
                almacen.save()
            return almacen
        except IntegrityError:  # otro lo tomó a la vez: el que sigue
            continue


@transaction.atomic
def renombrar_con_la_obra(obra_pk: int, antes: str) -> None:
    """Le pone el nombre de hoy de la obra a su almacén, si surte solo a ella y se llama como se
    llamaba ella (`antes`, también con su « (n)»). Lee el nombre de la base y no el del cambio que
    lo avisó: con dos cambios seguidos, el que llegue al último deja el bueno. Si la están
    conectando o separando, espera: el suyo es el que estrena."""
    suyo = next(iter(_tomar(compartir([obra_pk]).values()).values()), None)
    if suyo is None or not solo_de(obra_pk).exists():
        return
    if not re.fullmatch(re.escape(antes) + r"( \(\d+\))?", suyo.nombre):
        return
    _con_el_nombre_de(Obra.objects.values_list("nombre", flat=True).get(pk=obra_pk), suyo)


def _libres_para(nombre: str, suyo: int | None = None) -> Iterator[str]:
    """El nombre de la obra, « (2)», « (3)»…, sin los que ya lleva otro almacén que `suyo` (pk)."""
    for candidato in chain([nombre], (f"{nombre} ({n})" for n in count(2))):
        if not _lo_lleva_otro(candidato, suyo):
            yield candidato


def _lo_lleva_otro(nombre: str, suyo: int | None) -> bool:
    """¿Otro almacén que `suyo` (pk) ya se llama así, sin distinguir mayúsculas?"""
    return Almacen.objects.filter(nombre__iexact=nombre).exclude(pk=suyo).exists()


# ───── El catálogo ─────


def catalogo() -> list[tuple[Almacen, list[Obra]]]:
    """Todos los almacenes, por nombre, cada uno con las obras que surte, por nombre."""
    surte: dict[int, list[Obra]] = {}
    for liga in ObraDelAlmacen.objects.select_related("obra").order_by("obra__nombre"):
        surte.setdefault(liga.almacen_id, []).append(liga.obra)
    return [(almacen, surte.get(almacen.pk, [])) for almacen in Almacen.objects.all()]


@transaction.atomic
def renombrar(quien, almacen: Almacen, nombre: str, *, mostrado: dict | None = None) -> None:
    """Le pone otro nombre. `mostrado`: el `nombre` que decía la pantalla; si otra persona ya lo
    cambió, `lo_mostrado.Cambiaron`. Sin cambio no deja renglón en el historial."""
    tomado = _tomar([almacen.pk]).get(almacen.pk)
    if tomado is None:
        raise _ya_no_existe(almacen)
    antes = tomado.nombre
    limpio = " ".join((nombre or "").split())
    ahora = lo_que_queda(mostrado, {"nombre": limpio}, {"nombre": antes})["nombre"]
    if not ahora:
        raise AlmacenRechazado("Escribe el nombre del almacén.")
    ya_existe = AlmacenRechazado(f"Ya existe un almacén que se llama «{ahora}».")
    if _lo_lleva_otro(ahora, tomado.pk):
        raise ya_existe
    tomado.nombre = ahora
    try:
        with transaction.atomic():
            tomado.save(update_fields=["nombre"])
    except IntegrityError as error:  # otro lo tomó a la vez
        raise ya_existe from error
    almacen.nombre = ahora
    historial.registrar_cambio(
        quien,
        f"Cambió el almacén «{antes}», que surte a {en_lista([str(o) for o in obras(tomado)])}",
        {"nombre": historial.Dato("nombre", antes)},
        {"nombre": historial.Dato("nombre", ahora)},
        detalle={"almacen": tomado.pk},
    )


@transaction.atomic
def conectar(quien, obra: Obra, almacen: Almacen, *, confirmado: str = "") -> bool:
    """`almacen` pasa a surtir a la obra, y el que ella deja desaparece si se queda sin obras.
    False, sin cambiar nada, si ya la surtía. Lanza `AlmacenRechazado` con todos los motivos o, si
    trae claves con otra descripción, `PorConfirmar`: se conecta al volver a llamarla con
    `confirmado`, la `huella` de las que se vieron (si mientras tanto cambiaron, las vuelve a
    enseñar)."""
    liga = _tomar_la_liga(obra)
    tomados = _tomar([liga.almacen_id, almacen.pk])
    destino, anterior = tomados.get(almacen.pk), tomados.get(liga.almacen_id)
    if destino is None:
        raise _ya_no_existe(almacen)
    if destino == anterior:
        return False
    if motivos := _impedimentos([obra], destino)[obra.pk]:
        raise AlmacenRechazado(*motivos)
    distintas = descripciones_distintas(obra, destino)
    if distintas and confirmado != huella(distintas):
        raise PorConfirmar(distintas)
    liga.almacen = destino
    liga.save(update_fields=["almacen"])
    historial.registrar(
        quien,
        f"Conectó la obra «{obra}» al almacén «{destino}»; antes la surtía «{anterior}».",
        detalle={"obra": obra.pk, "almacen": destino.pk, "anterior": anterior.pk},
    )
    _borrar_si_quedo_vacio(anterior)  # después: al borrarlo pierde su pk
    return True


@transaction.atomic
def separar(quien, obra: Obra, almacen: Almacen) -> Almacen | None:
    """La obra deja `almacen`, que surte a otras, y vuelve a tener el suyo, vacío, que devuelve.
    None, sin cambiar nada, si `almacen` ya no la surte."""
    liga = _tomar_la_liga(obra)
    anterior = _tomar([liga.almacen_id])[liga.almacen_id]
    if anterior.pk != almacen.pk:
        return None
    if motivos := _impedimentos([obra])[obra.pk]:
        raise AlmacenRechazado(*motivos)
    if len(obras(anterior)) == 1:
        raise AlmacenRechazado(f"«{anterior}» surte solo a {obra}: no hay de qué separarla.")
    liga.almacen = suyo = _nuevo_para(obra)
    liga.save(update_fields=["almacen"])
    historial.registrar(
        quien,
        f"Separó la obra «{obra}» del almacén «{anterior}»: ahora la surte «{suyo}».",
        detalle={"obra": obra.pk, "almacen": suyo.pk, "anterior": anterior.pk},
    )
    return suyo


def por_conectar(almacen: Almacen) -> list[Movible]:
    """Las obras que `almacen` no surte, por nombre, con lo que impide conectarle cada una. Sin
    candados: `conectar` vuelve a revisar."""
    otras = list(Obra.objects.exclude(pk__in=almacen.ligas.values("obra")).order_by("nombre"))
    impedimentos = _impedimentos(otras, almacen)
    return [Movible(obra, impedimentos[obra.pk]) for obra in otras]


def por_separar(almacen: Almacen) -> list[Movible]:
    """Las obras que surte, por nombre, con lo que impide separar cada una; ninguna si surte a una
    sola. Sin candados: `separar` vuelve a revisar."""
    suyas = obras(almacen)
    if len(suyas) < 2:
        return []
    impedimentos = _impedimentos(suyas)
    return [Movible(obra, impedimentos[obra.pk]) for obra in suyas]


def con_historia(obras) -> set[int]:
    """De `obras`, las que ya tienen historia en su almacén: no se conectan a otro ni se separan
    del suyo. Es la única función que lo decide. Tiene historia la obra con

    - un movimiento suyo (`Movimiento.obra`) o hecho con un insumo suyo, aunque después se haya
      devuelto todo; si su almacén surte solo a ella, cualquiera de ese almacén;
    - un traspaso, en tránsito o recibido, con un insumo suyo en el origen o en el destino. Uno que
      lleva el insumo de otra obra del almacén no es historia suya: si lo envió ella, la detiene
      mientras va en tránsito (`con_traspaso_en_camino`);
    - un conteo del almacén, en cualquier estado, también rechazado, que se abrió desde ella o que
      tiene un insumo suyo; si su almacén surte solo a ella, cualquiera de ese almacén;
    - un inventario inicial hecho en el que entró, también si otra lo abrió: puede llevar una parte
      de su diferencia (`models.ParteDeAjuste`) y ya no entra en otro;
    - un ajuste de un insumo suyo, en cualquier estado. Uno pedido desde ella de una clave que no
      tiene es del insumo de otra obra: no es historia suya, y mientras espera la detiene solo si
      quien lo pidió no tiene rol en otra (`_que_esperan_su_ajuste`)."""
    suya, del_insumo = OuterRef("pk"), {"insumo__obra": OuterRef("pk")}
    suyas = ObraDelAlmacen.objects.filter(obra=OuterRef(OuterRef("pk"))).values("almacen")
    del_almacen = Exists(Movimiento.objects.filter(existencia__almacen__in=suyas)) | Exists(
        Conteo.objects.filter(almacen__in=suyas)
    )
    otras = ObraDelAlmacen.objects.filter(almacen__in=suyas).exclude(obra=OuterRef("pk"))
    con = (
        Exists(Movimiento.objects.filter(obra=suya))
        | Exists(Movimiento.objects.filter(**del_insumo))
        | Exists(
            RenglonDeTraspaso.objects.filter(
                Q(**del_insumo) | Q(insumo_destino__obra=OuterRef("pk"))
            )
        )
        | Exists(Conteo.objects.filter(obra=suya))
        | Exists(RenglonDeConteo.objects.filter(**del_insumo))
        | Exists(
            ObraDelInventarioInicial.objects.filter(
                obra=suya, conteo__estado__in=INVENTARIO_INICIAL_HECHO
            )
        )
        | Exists(Ajuste.objects.filter(**del_insumo))
        | (del_almacen & ~Exists(otras))
    )
    return set(Obra.objects.filter(con, pk__in=obras).order_by().values_list("pk", flat=True))


def con_traspaso_en_camino(obras) -> dict[int, Traspaso]:
    """De `obras` (pks), las que enviaron un traspaso que sigue en tránsito, con el más viejo de
    cada una. Una consulta. Quien envía a la vez tiene compartida la liga de su obra."""
    en_camino = Traspaso.objects.filter(enviado_desde__in=obras, recibido_en__isnull=True)
    return {traspaso.enviado_desde_id: traspaso for traspaso in en_camino.order_by("-pk")}


def detenido_por_un_conteo(almacen: Almacen) -> str:
    """Por qué hoy ninguna obra entra ni sale de `almacen`: tiene un conteo abierto. Vacío si no."""
    conteo = _conteos_abiertos([almacen.pk]).get(almacen.pk)
    return _por_el_conteo(almacen.nombre, conteo) if conteo else ""


def descripciones_distintas(obra: Obra, almacen: Almacen) -> list[Diferencia]:
    """Las claves que se almacenan y en `obra` traen otra descripción que en las obras de `almacen`,
    por clave: una por cada descripción distinta. Mayúsculas y espacios de más no la hacen otra."""
    return _diferencias([obra], almacen, "descripcion", _descripcion)


def bloquear_para_publicar(obra) -> None:
    """La liga de la obra, compartida, y su almacén, `FOR NO KEY UPDATE`: hasta el fin de la
    transacción nadie más publica en una de sus obras, le conecta o separa una, ni da de alta una
    clave en él (`fijar`, `libro.unidad_de_trabajo(altas_en=…)`). No estorba a quien solo mueve
    material. Lo toma quien publica, con su presupuesto ya tomado (ADR 0010)."""
    suyos = asegurar([obra.pk]).values()
    filas = Almacen.objects.select_for_update(no_key=True, of=("self",)).filter(pk__in=suyos)
    list(filas.order_by("pk"))


def choques(obra: Obra, insumos: list[Insumo]) -> list[ChoqueEntreObras]:
    """Las claves de `insumos` (sin guardar, como quedarían en la obra al publicar) que se almacenan
    y no dicen lo que en el almacén que comparte, con la regla de conectar; cada una con todas las
    demás obras donde es distinta, por nombre. Ninguna si no comparte almacén. No bloquea.

    Una clave se almacena si se compra en esta obra o en alguna de las demás, o si ya se movió: con
    que una la reciba, nadie la podría sacar si otra la tiene en otra unidad (`claves`), aunque ahí
    vaya en porcentaje o sea mano de obra.

    La unidad del almacén es la de lo que ya se movió (la del insumo del último movimiento, aunque
    sea de esta obra y ninguna otra tenga la clave: cambiarla cambiaría cómo se lee la existencia
    común) o, si la clave no se ha movido, la de las demás obras: primero, las que la compran."""
    if (almacen := comun(obra)) is None:
        return []
    claves = {insumo.clave for insumo in insumos}
    unidades_movidas = _unidades_del_ultimo_movimiento(almacen, claves)
    de_otras_obras = list(
        Insumo.objects.filter(
            obra__in=almacen.ligas.exclude(obra=obra).values("obra"), clave__in=claves
        )
        .select_related("obra")
        .order_by("obra__nombre")
    )
    se_almacenan = unidades_movidas.keys() | {
        i.clave for i in (*insumos, *de_otras_obras) if se_compra(i)
    }
    de_aqui = [i for i in insumos if i.clave in se_almacenan]
    de_alla = [i for i in de_otras_obras if i.clave in se_almacenan]
    # Al revés: la primera que se escribe aquí es la última que cuenta.
    primero_las_que_la_compran = sorted(de_alla, key=lambda i: not se_compra(i))
    unidades = {i.clave: i.unidad for i in reversed(primero_las_que_la_compran)}
    unidades |= unidades_movidas
    chocan = {
        i.clave
        for i in de_aqui
        if i.clave in unidades and not unidad_de_opus.misma(i.unidad, unidades[i.clave])
    }
    otra_unidad = _por_clave(_distintas(de_aqui, de_alla, "unidad", unidad_de_opus.normalizada))
    otra_descripcion = _por_clave(_distintas(de_aqui, de_alla, "descripcion", _descripcion))
    return [
        ChoqueEntreObras(
            clave,
            unidad=unidades[clave] if clave in chocan else None,
            en_otra_unidad=otra_unidad.get(clave, []) if clave in chocan else [],
            con_otra_descripcion=otra_descripcion.get(clave, []),
        )
        for clave in sorted(chocan | otra_descripcion.keys())
    ]


def _por_clave(diferencias: list[Diferencia]) -> dict[str, list[Insumo]]:
    """Los insumos de las otras obras de `diferencias`, por clave y sin repetir."""
    por_clave: dict[str, dict[int, Insumo]] = {}
    for d in diferencias:
        por_clave.setdefault(d.clave, {})[d.alla.pk] = d.alla
    return {clave: list(insumos.values()) for clave, insumos in por_clave.items()}


def _unidades_del_ultimo_movimiento(almacen: Almacen, claves: Iterable[str]) -> dict[str, str]:
    """{clave: unidad de Opus del insumo de su último movimiento en el almacén}, de las `claves` que
    ya se movieron."""
    ultimo = Movimiento.objects.filter(existencia=OuterRef("pk")).order_by("-pk")
    return dict(
        Existencia.objects.filter(almacen=almacen, clave__in=claves)
        .annotate(unidad=Subquery(ultimo.values("insumo__unidad")[:1]))
        .exclude(unidad=None)
        .values_list("clave", "unidad")
    )


def huella(diferencias: list[Diferencia]) -> str:
    """Lo que se confirma: qué claves y con qué descripciones. Cambia si cambia cualquiera."""
    vistas = [
        [d.clave, d.alla.obra_id, d.alla.descripcion, d.aqui.obra_id, d.aqui.descripcion]
        for d in diferencias
    ]
    return hashlib.sha256(json.dumps(vistas).encode()).hexdigest()


def _impedimentos(obras: list[Obra], destino: Almacen | None = None) -> dict[int, list[str]]:
    """Qué impide mover cada una de `obras`: a `destino` o, sin él, a uno propio. {obra_pk: textos},
    vacío si se puede. La usan la pantalla y, con los candados tomados, conectar y separar."""
    pks = [obra.pk for obra in obras]
    suyos, historia = ligas(pks), con_historia(pks)
    esperan, en_camino = _que_esperan_su_ajuste(set(suyos.values())), con_traspaso_en_camino(pks)
    conteos = _conteos_abiertos({*suyos.values(), *([destino.pk] if destino else [])})
    nombres = dict(Almacen.objects.filter(pk__in=conteos).values_list("pk", "nombre"))
    de_unidad: dict[int, dict[str, str]] = {}
    if destino:
        for d in _diferencias(obras, destino, "unidad", unidad_de_opus.normalizada):
            # Las del almacén ya están en la misma: basta nombrar una por clave.
            de_unidad.setdefault(d.aqui.obra_id, {}).setdefault(
                d.clave,
                f"{d.clave} está {_en(d.alla.unidad)} en {d.alla.obra} y {_en(d.aqui.unidad)} en "
                f"{d.aqui.obra}.",
            )
    impedimentos = {}
    for obra in obras:
        participan = [suyos.get(obra.pk), destino.pk if destino else None]
        if obra.pk in historia:
            motivos = [f"{obra} ya tiene movimientos de almacén: no puede cambiar de almacén."]
        elif detenidos := [pk for pk in participan if pk in conteos]:
            motivos = [_por_el_conteo(nombres[pk], conteos[pk]) for pk in detenidos]
        elif obra.pk in en_camino:
            motivos = [
                f"{obra} envió el {en_camino[obra.pk]}, que sigue en tránsito: no cambia de "
                "almacén hasta que se reciba."
            ]
        elif obra.pk in esperan:
            motivos = [esperan[obra.pk]]
        else:
            motivos = list(de_unidad.get(obra.pk, {}).values())
        impedimentos[obra.pk] = motivos
    return impedimentos


def _en(unidad: str) -> str:
    """«en bulto»; un insumo puede venir sin unidad de Opus."""
    return f"en {unidad}" if unidad else "sin unidad"


def _conteos_abiertos(almacenes: Iterable[int]) -> dict[int, Conteo]:
    """El conteo abierto de cada uno de `almacenes` (pks) que lo tiene."""
    abiertos = Conteo.objects.filter(estado__in=CONTEOS_ABIERTOS, almacen__in=almacenes)
    return {conteo.almacen_id: conteo for conteo in abiertos}


def _que_esperan_su_ajuste(almacenes: Iterable[int]) -> dict[int, str]:
    """Las obras (pk) de esos almacenes (pks), si surten a varias, donde está el único rol en su
    almacén de quien pidió un ajuste suelto que sigue por autorizar, con lo que se le dice al
    administrador. El ajuste es del almacén: si esa obra saliera, el aviso de la resolución
    quedaría en una obra donde esa persona no tiene rol, y no lo vería. El que se pide a la vez con
    el insumo de otra obra no se espera: comparte la liga de esa, no la de la que sale."""
    de_cada_una = ObraDelAlmacen.objects.filter(almacen__in=almacenes).select_related("almacen")
    surte: dict[int, list[int]] = {}
    nombres, su_almacen = {}, {}
    for liga in de_cada_una:
        surte.setdefault(liga.almacen_id, []).append(liga.obra_id)
        nombres[liga.almacen_id], su_almacen[liga.obra_id] = liga.almacen.nombre, liga.almacen_id
    de_comunes = [pk for suyas in surte.values() if len(suyas) > 1 for pk in suyas]
    if not de_comunes:
        return {}
    por_autorizar = Ajuste.objects.filter(
        estado=EstadoDeAjuste.POR_AUTORIZAR, conteo=None, insumo__obra__in=de_comunes
    ).select_related("solicitado_por", "insumo")
    piden = {(su_almacen[a.insumo.obra_id], a.solicitado_por) for a in por_autorizar}
    esperan = {}
    for almacen, quien in sorted(piden, key=lambda par: (par[0], par[1].pk)):
        del_almacen = Obra.objects.filter(pk__in=surte[almacen])
        con_rol = list(permisos.filtrar(quien, Accion.VER_OBRA, del_almacen, "pk"))
        if len(con_rol) == 1:
            esperan[con_rol[0].pk] = (
                f"«{nombres[almacen]}» tiene por autorizar un ajuste que pidió {quien}, que solo "
                f"tiene rol en {con_rol[0]}: esa obra no cambia de almacén hasta que se autorice o "
                "se rechace."
            )
    return esperan


def _por_el_conteo(almacen: str, conteo: Conteo) -> str:
    cual = "inventario inicial" if conteo.inicial else "conteo físico"
    if conteo.estado == EstadoDeConteo.POR_AUTORIZAR:
        return (
            f"«{almacen}» tiene un {cual} por autorizar: ninguna obra entra ni sale de ese almacén "
            "hasta que se autorice o se rechace."
        )
    return (
        f"«{almacen}» tiene un {cual} en captura: ninguna obra entra ni sale de ese almacén hasta "
        "que se termine o se descarte; si tiene diferencias, hasta que se autorice o se rechace."
    )


def _diferencias(
    obras: list[Obra], almacen: Almacen, campo: str, como_se_compara: Callable[[str], str]
) -> list[Diferencia]:
    """Las claves que se almacenan y cuyo `campo`, visto con `como_se_compara`, no es el mismo en
    `obras` que en las de `almacen`, por clave y sin repetir lo que ya se dijo. Dos consultas: la
    primera deja solo las escritas distinto, que son pocas."""
    de_alla = Insumo.objects.filter(obra__in=almacen.ligas.values("obra"))
    la_misma_clave = de_alla.filter(clave=OuterRef("clave"))
    escritas_distinto = Insumo.objects.filter(
        Exists(la_misma_clave.filter(~Q(**{campo: OuterRef(campo)}))), obra__in=obras
    )
    de_aqui = list(
        _que_se_almacenan(escritas_distinto, la_misma_clave, _movidas(almacen))
        .select_related("obra")
        .order_by("clave", "obra__nombre")
    )
    las_mismas_claves = (
        de_alla.filter(clave__in={i.clave for i in de_aqui})
        .select_related("obra")
        .order_by("obra__nombre")
    )
    halladas = {}
    for d in _distintas(de_aqui, las_mismas_claves, campo, como_se_compara):
        halladas.setdefault((d.aqui.pk, como_se_compara(getattr(d.alla, campo))), d)
    return list(halladas.values())


def _distintas(
    de_aqui: Iterable[Insumo],
    de_alla: Iterable[Insumo],
    campo: str,
    como_se_compara: Callable[[str], str],
) -> list[Diferencia]:
    """Cada pareja de la misma clave cuyo `campo`, visto con `como_se_compara`, no es el mismo, en
    el orden de `de_aqui` y luego de `de_alla`: la comparación de conectar y de publicar."""
    por_clave: dict[str, list[Insumo]] = {}
    for insumo in de_alla:
        por_clave.setdefault(insumo.clave, []).append(insumo)
    return [
        Diferencia(aqui.clave, alla, aqui)
        for aqui in de_aqui
        for alla in por_clave.get(aqui.clave, [])
        if como_se_compara(getattr(aqui, campo)) != como_se_compara(getattr(alla, campo))
    ]


def _movidas(almacen: Almacen) -> QuerySet:
    """Las claves que ya se movieron en el almacén."""
    con_movimientos = Exists(Movimiento.objects.filter(existencia=OuterRef("pk")))
    return Existencia.objects.filter(con_movimientos, almacen=almacen).values_list(
        "clave", flat=True
    )


def _que_se_almacenan(
    insumos: QuerySet[Insumo], la_misma_clave: QuerySet[Insumo], movidas: QuerySet
) -> QuerySet[Insumo]:
    """De `insumos`, los de una clave que se almacena: se compra (`presupuesto.models.se_compra`; un
    oficial en JOR y en HR no cuenta) en su obra o en una del almacén (`la_misma_clave`, la
    subconsulta de esa clave en ellas), o ya se movió en él (`movidas`), aunque una versión nueva le
    haya cambiado el tipo."""
    return (
        que_se_compran(insumos)
        | insumos.filter(Exists(que_se_compran(la_misma_clave)))
        | insumos.filter(clave__in=movidas)
    )


def _descripcion(texto: str) -> str:
    return " ".join(texto.split()).casefold()


def _ya_no_existe(almacen: Almacen) -> AlmacenRechazado:
    return AlmacenRechazado(f"El almacén «{almacen}» ya no existe: se quedó sin obras.")


def _tomar_la_liga(obra: Obra) -> ObraDelAlmacen:
    """La liga de la obra, `FOR UPDATE`: lo primero que toma quien la cambia. Espera a quien la
    comparte (mueve material de la obra) y lo hace esperar."""
    la_suya = ObraDelAlmacen.objects.select_for_update(of=("self",)).filter(obra=obra)
    if (liga := la_suya.first()) is None:
        _darles_el_suyo([obra.pk])
        liga = la_suya.get()
    return liga


def _tomar(pks, *, no_key: bool = False) -> dict[int, Almacen]:
    """Los almacenes `pks` que todavía existen, por pk y `FOR UPDATE`; con `no_key`, `FOR NO KEY
    UPDATE`, que no frena a quien da de alta algo con llave a ellos."""
    tomados = Almacen.objects.select_for_update(no_key=no_key, of=("self",))
    return {almacen.pk: almacen for almacen in tomados.filter(pk__in=list(pks)).order_by("pk")}


def _borrar_si_quedo_vacio(almacen: Almacen) -> None:
    """Borra el almacén que ya no surte a nadie ni tiene movimientos, con sus existencias (las que
    quedaron sin mover)."""
    con_movimientos = Movimiento.objects.filter(existencia__almacen=almacen)
    if not almacen.ligas.exists() and not con_movimientos.exists():
        almacen.delete()

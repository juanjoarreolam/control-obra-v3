"""Quién abre y quién edita las pantallas del almacén, por familia (`obras.familias`).

ALMACEN             # recepciones, existencias, salidas y traspasos: lo abre quien ve o edita
                    # el almacén; lo edita quien lo edita. También lo usan las recepciones de
                    # `compras`.
AJUSTES             # ajustes de inventario y conteos físicos: los abre quien los ve, los
                    # solicita o los autoriza (autorizar abre lo que se autoriza); los edita
                    # quien los solicita
INVENTARIO_INICIAL  # el inventario inicial: lo ve quien abre el almacén o los ajustes (también
                    # quien solo los autoriza); lo abre desde Existencias, lo captura y lo envía
                    # a autorizar quien edita el almacén
DAN_DE_ALTA_UNIDADES  # la regla única para dar de alta una unidad de compra (o un nombre del
                      # catálogo), desde cualquier pantalla: quien edita requisiciones, pedidos
                      # o almacén en alguna obra del almacén de la del insumo
AUTORIZAN_AJUSTES   # autorizar ajustes y conteos: la regla que filtra; resolver uno se pregunta
                    # con su autor (`autoriza_en_su_almacen`)
VEN_COSTOS          # ver los importes
CONVIERTEN_UNIDADES   # convertir lo escrito al cambiar de unidad en el selector: quien abre
                      # una captura con él en alguna obra del almacén de la del insumo (las de
                      # requisiciones, pedidos y almacén, que capturan quienes dan de alta
                      # unidades, y el ajuste y el conteo físico, que captura quien solicita
                      # ajustes)
ADMINISTRAN_UNIDADES  # la facultad del administrador (fuera de los roles): autorizar, rechazar
                      # y corregir directo un factor, revisar unidades y nombres nuevos y
                      # renombrar o borrar nombres del catálogo
CATALOGO_DE_UNIDADES  # su página (General): la abre quien da de alta unidades en alguna obra y
                      # el administrador; agrega un nombre quien da de alta unidades

ve_almacen(usuario, obra) -> bool          # ALMACEN.abre
en_su_almacen(regla, usuario, obra) -> bool  # ¿la cumple en alguna obra del almacén de `obra`?
autoriza_en_su_almacen(usuario, accion, obra, *, autor) -> bool  # `permisos.puede` con su autor,
                                              # en alguna obra del almacén de `obra`
desde_donde(regla, usuario, obra, pedida="") -> Obra | None  # desde qué obra del almacén mira algo
                                              # que es de él (abajo)
exigir_desde_donde(regla, usuario, obra, pedida="") -> Obra  # 403 si desde ninguna
en_el_almacen(regla, usuario, almacen) -> bool  # ¿la cumple en alguna de las obras que surte?
desde_cual(regla, usuario, almacenes, pedida="") -> Obra | None  # `desde_donde`, para lo que es de
                                              # varios almacenes: un traspaso (abajo)
exigir_desde_cual(regla, usuario, almacenes, pedida="") -> Obra  # 403 si desde ninguna
desde(obra, mira) -> str                   # el `?obra=` de una liga a algo que se abrió en `obra`
da_de_alta_unidades(usuario, obra) -> bool # DAN_DE_ALTA_UNIDADES en el almacén de la del insumo
donde_da_de_alta_unidades(usuario, obra) -> Obra | None  # desde qué obra: la del insumo si puede
                                              # ahí; si no, la primera, por nombre, de su almacén
donde_agrega_nombres(usuario) -> Obra | None  # desde qué obra agrega un nombre al catálogo: la
                                              # primera, por nombre, donde da de alta unidades
convierte_unidades(usuario, obra) -> bool  # CONVIERTEN_UNIDADES en el almacén de la del insumo
exigir_ver_almacen(usuario, obra) -> bool  # ALMACEN.exigir: 403 si no lo ve; ¿lo edita?
del_conteo(conteo) -> Familia              # la de su clase: INVENTARIO_INICIAL o AJUSTES
conteos_que_captura(usuario, en=None) -> Q  # los `Conteo` de cada clase en los almacenes de las
                                           # obras (o solo de `en`) donde el usuario edita su
                                           # familia (Pendientes)

**Las unidades de un insumo de otra obra.** En un almacén que surte a varias, una obra puede ver
una clave que no tiene con el insumo de otra (`almacenes.representante`). Por eso convertir y dar
de alta unidades se pide en alguna de las obras de ese almacén, no solo en la del insumo. En uno
de una sola obra es lo mismo.

**Lo que es del almacén y no de una obra**: el conteo y los ajustes. Se ven, se capturan y se
resuelven con el permiso en alguna de las obras que surte el almacén (`en_su_almacen`); abrir un
conteo, la bandeja y pedir un ajuste, en la obra desde la que se entra. La pantalla se pinta desde
una obra, que manda en el menú, las migas, los regresos y las ligas (`desde_donde`): la que trae la
liga en `?obra=`, si es del almacén y ahí la persona puede; si no, la obra en que se abrió; si
tampoco puede ahí, la primera, por nombre, donde pueda. Nunca es una donde no puede. `desde` la
escribe, y solo si no es la que saldría sola: quien no comparte almacén no ve ese `?obra=`.

**Un traspaso** es de dos almacenes: se ve con el permiso en alguna obra de cualquiera de los dos y
se recibe con el permiso en alguna del destino; la lista y el envío, en la obra desde la que se
entra. Se pinta desde la obra de `?obra=`, si es de uno de los dos y ahí la persona puede; si no,
desde la primera, por nombre, del destino y luego del origen, donde pueda (`desde_cual`). La obra
desde la que se envió, que el traspaso guarda (`Traspaso.enviado_desde`), no decide nada de esto.

La pantalla del conteo la ve quien abre su familia, la captura quien la edita y regresa a la
pantalla de su familia (del inventario inicial, a Ajustes para quien no abre el almacén). Aquí,
y solo aquí, se pregunta la clase del conteo para decidir quién entra. Autorizar y rechazar no
son de la familia: `conteos`, con `puede(..., autor=...)`.
"""

from collections.abc import Iterable
from functools import reduce
from operator import or_

from django.core.exceptions import PermissionDenied
from django.db.models import Q, QuerySet

from almacen import almacenes
from almacen.models import Almacen
from cuentas import enviados
from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras.familias import Con, Facultad, Familia, Regla
from obras.models import Obra

ALMACEN = Familia(
    "Almacén",
    abre=Con(Accion.VER_ALMACEN, Accion.EDITAR_ALMACEN),
    edita=Con(Accion.EDITAR_ALMACEN),
)

AJUSTES = Familia(
    "Ajustes de inventario y conteos físicos",
    abre=Con(Accion.VER_AJUSTES, Accion.SOLICITAR_AJUSTES, Accion.AUTORIZAR_AJUSTES),
    edita=Con(Accion.SOLICITAR_AJUSTES),
)

INVENTARIO_INICIAL = Familia(
    "Inventario inicial",
    abre=ALMACEN.quien_abre | AJUSTES.quien_abre,
    edita=ALMACEN.quien_edita,
)

DAN_DE_ALTA_UNIDADES = Con(
    Accion.EDITAR_REQUISICIONES, Accion.EDITAR_PEDIDOS, Accion.EDITAR_ALMACEN
)

# El inventario inicial lo captura quien edita el almacén, que ya da de alta unidades.
CONVIERTEN_UNIDADES = DAN_DE_ALTA_UNIDADES | AJUSTES.quien_edita

AUTORIZAN_AJUSTES = Con(Accion.AUTORIZAR_AJUSTES)

VEN_COSTOS = Con(Accion.VER_COSTOS)

ADMINISTRAN_UNIDADES = Facultad(Accion.ADMINISTRAR_UNIDADES)

CATALOGO_DE_UNIDADES = Familia(
    "Catálogo de unidades",
    abre=DAN_DE_ALTA_UNIDADES | ADMINISTRAN_UNIDADES,
    edita=DAN_DE_ALTA_UNIDADES,
)

# La familia de cada clase de conteo (`Conteo.inicial`), escrita una sola vez.
_DE_LA_CLASE = {True: INVENTARIO_INICIAL, False: AJUSTES}


def ve_almacen(usuario, obra) -> bool:
    return ALMACEN.abre(usuario, obra)


def en_su_almacen(regla: Regla, usuario, obra) -> bool:
    """¿`usuario` cumple `regla` en `obra` o en otra de las que surte su mismo almacén? Las demás se
    leen, en una consulta, solo si en `obra` no la cumple."""
    return regla.en(usuario, obra) or _en_las_de_su_almacen(regla, usuario, obra).exists()


def autoriza_en_su_almacen(usuario, accion: Accion, obra, *, autor) -> bool:
    """¿`usuario` autoriza en `obra`, o en otra de las que surte su mismo almacén, algo que hizo
    `autor`? Se pregunta entera en cada obra (`permisos.puede`): a su autor no le basta el permiso
    en otra, necesita Dirección en alguna. Las demás se leen solo si en `obra` no puede."""
    if puede(usuario, accion, obra, autor=autor):
        return True
    suya = getattr(obra, "pk", obra)
    otras = almacenes.obras_del_de(obra).exclude(pk=suya).order_by().values_list("pk", flat=True)
    return any(puede(usuario, accion, otra, autor=autor) for otra in otras)


def desde_donde(regla: Regla, usuario, obra: Obra, pedida: str | None = "") -> Obra | None:
    """La obra desde la que `usuario` mira algo del almacén de `obra`, que es en la que se abrió:
    la `pedida` (el pk que trae la liga en `?obra=`), si es del mismo almacén y ahí cumple `regla`;
    si no, `obra`; si ahí no la cumple, la primera, por nombre, donde sí. None si en ninguna."""
    pk = enviados.entero(pedida)
    if pk is not None and pk != obra.pk:
        elegida = _en_las_de_su_almacen(regla, usuario, obra).filter(pk=pk).first()
        if elegida is not None:
            return elegida
    if regla.en(usuario, obra):
        return obra
    return _en_las_de_su_almacen(regla, usuario, obra).order_by("nombre").first()


def exigir_desde_donde(regla: Regla, usuario, obra: Obra, pedida: str | None = "") -> Obra:
    """`desde_donde`; 403 si no la cumple en ninguna."""
    if (mira := desde_donde(regla, usuario, obra, pedida)) is None:
        raise PermissionDenied
    return mira


def en_el_almacen(regla: Regla, usuario, almacen: Almacen) -> bool:
    return _en_las_del(regla, usuario, almacen).exists()


def desde_cual(
    regla: Regla, usuario, almacenes: Iterable[Almacen], pedida: str | None = ""
) -> Obra | None:
    """La obra desde la que `usuario` mira algo que es de todos `almacenes`: la `pedida` (el pk de
    `?obra=`), si la surte alguno y ahí cumple `regla`; si no, la primera, por nombre, donde la
    cumple, del primero de `almacenes` que tenga una. None si en ninguna."""
    suyas = [_en_las_del(regla, usuario, almacen) for almacen in almacenes]
    if (pk := enviados.entero(pedida)) is not None:
        for obras in suyas:
            if elegida := obras.filter(pk=pk).first():
                return elegida
    return next((obra for obras in suyas if (obra := obras.order_by("nombre").first())), None)


def exigir_desde_cual(
    regla: Regla, usuario, almacenes: Iterable[Almacen], pedida: str | None = ""
) -> Obra:
    """`desde_cual`; 403 si no la cumple en ninguna."""
    if (mira := desde_cual(regla, usuario, almacenes, pedida)) is None:
        raise PermissionDenied
    return mira


def desde(obra, mira) -> str:
    """Lo que lleva la liga, puesta en una pantalla que se mira desde la obra `mira`, a algo que se
    abrió en `obra` (instancias o pks): `?obra=<mira>`, o nada si es la misma."""
    pk = getattr(mira, "pk", mira)
    return "" if getattr(obra, "pk", obra) == pk else f"?obra={pk}"


def _en_las_de_su_almacen(regla: Regla, usuario, obra) -> QuerySet[Obra]:
    return regla.obras(usuario).filter(pk__in=almacenes.obras_del_de(obra).values("pk"))


def _en_las_del(regla: Regla, usuario, almacen: Almacen) -> QuerySet[Obra]:
    return regla.obras(usuario).filter(pk__in=almacen.ligas.order_by().values("obra"))


def da_de_alta_unidades(usuario, obra) -> bool:
    """¿Da de alta unidades de compra para los insumos de `obra`? Una unidad compartida pesa en
    todas las obras con su clave, pero dar de alta sigue abierto a quien captura (ADR 0019)."""
    return en_su_almacen(DAN_DE_ALTA_UNIDADES, usuario, obra)


def donde_da_de_alta_unidades(usuario, obra: Obra) -> Obra | None:
    """La obra desde la que `usuario` da de alta una unidad para un insumo de `obra`, que es la que
    queda en el historial: `obra` si puede ahí; si no, la primera, por nombre, de las de su almacén
    donde pueda. None si en ninguna."""
    return desde_donde(DAN_DE_ALTA_UNIDADES, usuario, obra)


def donde_agrega_nombres(usuario) -> Obra | None:
    """La obra desde la que `usuario` agrega un nombre al catálogo de unidades (que es de todas):
    la primera, por nombre, donde da de alta unidades. None si en ninguna."""
    return DAN_DE_ALTA_UNIDADES.obras(usuario).order_by("nombre").first()


def convierte_unidades(usuario, obra) -> bool:
    """¿Le pide al almacén la conversión de lo escrito al cambiar de unidad en una captura de
    `obra`? Convertir no da de alta nada: también quien no da de alta unidades."""
    return en_su_almacen(CONVIERTEN_UNIDADES, usuario, obra)


def exigir_ver_almacen(usuario, obra) -> bool:
    """403 si no ve el almacén; devuelve si además lo edita."""
    return ALMACEN.exigir(usuario, obra)


def del_conteo(conteo) -> Familia:
    """La familia de la clase del conteo: `INVENTARIO_INICIAL` o `AJUSTES`."""
    return _DE_LA_CLASE[conteo.inicial]


def conteos_que_captura(usuario, en=None) -> Q:
    """Filtro de `Conteo`: cada clase, en los almacenes de las obras donde `usuario` edita su
    familia; con `en`, solo si la edita en esa obra."""

    def almacenes_donde_edita(familia: Familia) -> QuerySet:
        obras = familia.quien_edita.obras(usuario)
        if en is not None:
            obras = obras.filter(pk=getattr(en, "pk", en))
        return almacenes.los_que_surten(obras)

    return reduce(
        or_,
        (
            Q(inicial=inicial, almacen__in=almacenes_donde_edita(familia))
            for inicial, familia in _DE_LA_CLASE.items()
        ),
    )

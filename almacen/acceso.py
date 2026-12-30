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
AUTORIZAN_AJUSTES   # la regla de quien autoriza ajustes y conteos, sin mirar de quién son: para
                    # saber por cuál obra le llegan; autorizar lo decide `le_toca_autorizar` de
                    # `ajustes` y de `conteos`
DAN_DE_ALTA_UNIDADES  # la regla única para dar de alta una unidad de compra (o un nombre del
                      # catálogo), desde cualquier pantalla: quien edita requisiciones, pedidos
                      # o almacén en la obra del insumo
CONVIERTEN_UNIDADES   # convertir lo escrito al cambiar de unidad en el selector: quien abre
                      # una captura con él en la obra del insumo (las de requisiciones, pedidos
                      # y almacén, que capturan quienes dan de alta unidades, y el ajuste y el
                      # conteo físico, que captura quien solicita ajustes)
ADMINISTRAN_UNIDADES  # la facultad del administrador (fuera de los roles): autorizar, rechazar
                      # y corregir directo un factor, revisar unidades y nombres nuevos y
                      # renombrar o borrar nombres del catálogo
CATALOGO_DE_UNIDADES  # su página (General): la abre quien da de alta unidades en alguna obra y
                      # el administrador; agrega un nombre quien da de alta unidades

da_de_alta_unidades(usuario, obra) -> bool # DAN_DE_ALTA_UNIDADES en la obra del insumo
donde_agrega_nombres(usuario) -> Obra | None  # desde qué obra agrega un nombre al catálogo: la
                                              # primera, por nombre, donde da de alta unidades
convierte_unidades(usuario, obra) -> bool  # CONVIERTEN_UNIDADES en la obra del insumo
exigir_ver_almacen(usuario, obra) -> bool  # ALMACEN.exigir: 403 si no lo ve; ¿lo edita?
del_conteo(conteo) -> Familia              # la de su clase: INVENTARIO_INICIAL o AJUSTES
almacenes_que_surten(obras, *, en=None) -> QuerySet  # los pk de los almacenes de esas obras; con
                                           # `en`, solo el de esa, si es una de ellas
conteos_que_captura(almacenes) -> Q        # los `Conteo` de cada clase en los almacenes donde se
                                           # edita su familia: `almacenes(regla)` (Pendientes)
por_la_obra(obra, la_que_guarda) -> str    # el `?obra=` de una liga a eso, para llegar por ella
puede_en_alguna(usuario, accion, obras, *, autor=None) -> bool  # `cuentas.permisos.puede` en una
                                           # de ellas: lo que es de todo el almacén
su_obra(usuario, regla, obras, *, pedida=None) -> Obra | None  # por cuál de las obras de un
                                           # almacén llega el usuario a lo que es de todas
la_preferida(valen, pedida) -> Obra | None # la elección de `su_obra`, ya sabiendo en cuáles vale

**Lo que es de todo el almacén** (un conteo, un ajuste) no es de una obra: basta el permiso en una
de las que surte (`almacenes.las_de_su_almacen`; `Familia.exigir_en_una`, `puede_en_alguna`).
Pero cada pantalla, aviso y pendiente va por una, con su menú y su regreso, y tiene que ser una que
esa persona abra: esa la da `su_obra`.

La pantalla del conteo la ve quien abre su familia, la captura quien la edita y regresa a la
pantalla de su familia (del inventario inicial, a Ajustes para quien no abre el almacén). Aquí,
y solo aquí, se pregunta la clase del conteo para decidir quién entra. Autorizar y rechazar no
son de la familia: `conteos`, con `puede(..., autor=...)`.
"""

from collections.abc import Callable
from functools import reduce
from operator import or_

from django.db.models import Q, QuerySet

from almacen.models import ObraDelAlmacen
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

ADMINISTRAN_UNIDADES = Facultad(Accion.ADMINISTRAR_UNIDADES)

CATALOGO_DE_UNIDADES = Familia(
    "Catálogo de unidades",
    abre=DAN_DE_ALTA_UNIDADES | ADMINISTRAN_UNIDADES,
    edita=DAN_DE_ALTA_UNIDADES,
)

AUTORIZAN_AJUSTES = Con(Accion.AUTORIZAR_AJUSTES)

# La familia de cada clase de conteo (`Conteo.inicial`), escrita una sola vez.
_DE_LA_CLASE = {True: INVENTARIO_INICIAL, False: AJUSTES}


def da_de_alta_unidades(usuario, obra) -> bool:
    """¿Da de alta unidades de compra para los insumos de `obra`? Una unidad compartida pesa en
    todas las obras con su clave, pero dar de alta sigue abierto a quien captura (ADR 0019)."""
    return DAN_DE_ALTA_UNIDADES.en(usuario, obra)


def donde_agrega_nombres(usuario) -> Obra | None:
    """La obra desde la que `usuario` agrega un nombre al catálogo de unidades (que es de todas):
    la primera, por nombre, donde da de alta unidades. None si en ninguna."""
    return DAN_DE_ALTA_UNIDADES.obras(usuario).order_by("nombre").first()


def convierte_unidades(usuario, obra) -> bool:
    """¿Le pide al almacén la conversión de lo escrito al cambiar de unidad en una captura de
    `obra`? Convertir no da de alta nada: también quien no da de alta unidades."""
    return CONVIERTEN_UNIDADES.en(usuario, obra)


def exigir_ver_almacen(usuario, obra) -> bool:
    """403 si no ve el almacén; devuelve si además lo edita."""
    return ALMACEN.exigir(usuario, obra)


def del_conteo(conteo) -> Familia:
    """La familia de la clase del conteo: `INVENTARIO_INICIAL` o `AJUSTES`."""
    return _DE_LA_CLASE[conteo.inicial]


def conteos_que_captura(almacenes: Callable[[Regla], QuerySet]) -> Q:
    """Filtro de `Conteo`: cada clase, en los almacenes donde se edita su familia. `almacenes` da,
    de una regla, los pk de los que surten a una obra donde vale (`almacenes_que_surten`): el
    usuario, y si es en una sola obra, los pone quien pregunta."""
    return reduce(
        or_,
        (
            Q(inicial=inicial, almacen__in=almacenes(familia.quien_edita))
            for inicial, familia in _DE_LA_CLASE.items()
        ),
    )


def almacenes_que_surten(obras: QuerySet[Obra], *, en=None) -> QuerySet:
    """Los pk de los almacenes que surten a alguna de `obras` (las de una regla:
    `Regla.obras(usuario)`); con `en`, solo el de esa obra, si es una de ellas. Para filtrar en la
    base, como subconsulta."""
    ligas = ObraDelAlmacen.objects.filter(obra__in=obras)
    if en is not None:
        ligas = ligas.filter(obra=en)
    return ligas.values("almacen")


def puede_en_alguna(usuario, accion: Accion, obras, *, autor=None) -> bool:
    """¿Puede `usuario` hacer `accion` en alguna de `obras`? Lo que es de todas ellas (el conteo o
    el ajuste de un almacén, los costos de un traspaso) no es de una: basta el permiso en una.
    `autor`, para las autorizaciones, como en `cuentas.permisos.puede`."""
    return any(puede(usuario, accion, obra, autor=autor) for obra in obras)


def su_obra(usuario, regla: Regla, obras, *, pedida: int | None = None) -> Obra | None:
    """Por cuál de `obras` llega `usuario` a algo que es de todas ellas (el conteo o el ajuste de un
    almacén, un traspaso): la primera donde vale `regla`; None si en ninguna. `obras` va en el
    orden de preferencia: la del documento y luego por nombre (`almacenes.las_de_su_almacen`).
    `pedida` (un pk, el `?obra=` de la dirección): esa, si está entre ellas y ahí vale."""
    return la_preferida([obra for obra in obras if regla.en(usuario, obra)], pedida)


def la_preferida(valen: list[Obra], pedida: int | None) -> Obra | None:
    """De las obras donde vale una regla, por cuál se llega: la `pedida` (su pk), si es una de
    ellas, o la primera; None si no hay ninguna."""
    return next((obra for obra in valen if obra.pk == pedida), valen[0] if valen else None)


def por_la_obra(obra, la_que_guarda: int) -> str:
    """Lo que se le agrega a la dirección de algo que es de todo el almacén para llegar por `obra`:
    `?obra=5`, la `pedida` de `su_obra`. Vacío si es `la_que_guarda`, el pk de la obra que dice el
    documento: por ella se llega sin decirla."""
    return "" if obra.pk == la_que_guarda else f"?obra={obra.pk}"

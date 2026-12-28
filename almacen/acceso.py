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

ve_almacen(usuario, obra) -> bool          # ALMACEN.abre
da_de_alta_unidades(usuario, obra) -> bool # DAN_DE_ALTA_UNIDADES en la obra del insumo
donde_agrega_nombres(usuario) -> Obra | None  # desde qué obra agrega un nombre al catálogo: la
                                              # primera, por nombre, donde da de alta unidades
convierte_unidades(usuario, obra) -> bool  # CONVIERTEN_UNIDADES en la obra del insumo
exigir_ver_almacen(usuario, obra) -> bool  # ALMACEN.exigir: 403 si no lo ve; ¿lo edita?
del_conteo(conteo) -> Familia              # la de su clase: INVENTARIO_INICIAL o AJUSTES
conteos_que_captura(usuario) -> Q          # los `Conteo` de cada clase en las obras donde el
                                           # usuario edita su familia (Pendientes)

La pantalla del conteo la ve quien abre su familia, la captura quien la edita y regresa a la
pantalla de su familia (del inventario inicial, a Ajustes para quien no abre el almacén). Aquí,
y solo aquí, se pregunta la clase del conteo para decidir quién entra. Autorizar y rechazar no
son de la familia: `conteos`, con `puede(..., autor=...)`.
"""

from functools import reduce
from operator import or_

from django.db.models import Q

from cuentas.acciones import Accion
from obras.familias import Con, Facultad, Familia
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

# La familia de cada clase de conteo (`Conteo.inicial`), escrita una sola vez.
_DE_LA_CLASE = {True: INVENTARIO_INICIAL, False: AJUSTES}


def ve_almacen(usuario, obra) -> bool:
    return ALMACEN.abre(usuario, obra)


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


def conteos_que_captura(usuario) -> Q:
    """Filtro de `Conteo`: cada clase, en las obras donde `usuario` edita su familia."""
    return reduce(
        or_,
        (
            Q(inicial=inicial, obra__in=familia.quien_edita.obras(usuario))
            for inicial, familia in _DE_LA_CLASE.items()
        ),
    )

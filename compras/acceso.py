"""Quién abre y quién edita las pantallas de compras, por familia (`obras.familias`).

    REQUISICIONES    # la abre quien ve o edita requisiciones; la edita quien las edita
    BOLSA            # la bolsa de la obra: además, quien ve la bolsa
    PEDIDOS          # la lista de cotizaciones, comparativo, solicitud de cotización y pedidos:
                     # la abre quien ve, edita o autoriza pedidos
    COMPRAS_PREVIAS  # la abre quien abre los pedidos; la edita quien edita pedidos y ve costos
    COTIZACIONES     # la ficha de una cotización: la abre quien abre los pedidos, que la
                     # consulta; la captura y la corrige quien edita las compras previas
    PAGOS            # la abre quien ve o registra pagos; la edita quien los registra
    VEN_EL_CUADRE    # el cuadre de un pedido y «revisar estatus» desde él: quien abre los
                     # pedidos o sus pagos y ve costos, en la obra del pedido
    CUADRE           # «Cuadre de los pedidos» de la obra: la abre quien ve el cuadre
                     # (`VEN_EL_CUADRE`); nadie la edita
    FACTURAS         # la bandeja de facturas (General): la abre quien liga facturas en alguna
                     # obra y quien sube facturas; la edita quien liga. Qué comprobantes ve
                     # cada quien ahí lo dice `compras.bandeja.visibles`
    LIGAN_FACTURAS   # ligar una factura a un pedido: quien edita las compras previas (edita
                     # pedidos y ve costos) en la obra del pedido; son las obras de los pedidos
                     # que se le proponen
    LIGAR_AL_PEDIDO  # el pedido elegido en «Pedidos por facturar» (antes «Ligar facturas al
                     # pedido», el nombre de la familia), en la obra del pedido: la edita quien liga
                     # (`LIGAN_FACTURAS`); la abren en solo lectura quien ve el cuadre
                     # (`VEN_EL_CUADRE`) y el administrador (`SUBEN_FACTURAS`), aunque no
                     # tenga rol en la obra. El 404 a quien no tiene rol ahí es de la vista
    SUBEN_FACTURAS   # subir facturas y validar proveedores: la facultad del administrador
                     # (fuera de los roles)
    VEN_COSTOS       # los montos de un pedido: quien ve costos en su obra (la falta por
                     # facturar de la pestaña «Pedidos por facturar», para todos sus pedidos)
    PROVEEDORES      # la lista y la edición de proveedores (en alguna obra): la abre quien abre
                     # los pedidos y la edita quien los edita; las dos, quien sube facturas. El
                     # RFC de un proveedor validado solo lo cambia quien sube facturas: la vista
                     # se lo dice a `proveedores.cambiar` (`puede_cambiar_el_rfc`)
    UNIDADES         # la página de unidades de una clave: la abre quien ve o edita
                     # requisiciones, pedidos o almacén, o da de alta unidades, en alguna obra
                     # que la comparte o del almacén de la del insumo, y el administrador; da de
                     # alta quien da de alta unidades en alguna obra de ese almacén
                     # (`almacen.acceso.da_de_alta_unidades`)
    PROPONEN_CORRECCIONES  # proponer otro factor: quien edita pedidos en alguna obra que
                           # comparte la unidad (tiene la clave), no en todo el almacén
                           # como el alta. Lo autoriza, lo rechaza o lo corrige directo
                           # el administrador (`almacen.acceso.ADMINISTRAN_UNIDADES`)

    exigir_unidades(usuario, insumo, *, envia=False) -> bool  # la página de la clave de
                                                    # `insumo`: 403 si no la abre en ninguna
                                                    # obra que la comparte ni del almacén de la
                                                    # del insumo, o si da de alta sin poder en
                                                    # ese almacén; ¿da de alta?
    donde_propone(usuario, insumo) -> Obra | None   # desde qué obra propone: la del insumo si
                                                    # edita pedidos ahí; si no, otra que la
                                                    # comparte (por nombre)
    ve_todas_las_requisiciones(usuario, obra) -> bool   # las de toda la obra, no solo las suyas
    abre_la_requisicion(usuario, requisicion) -> bool   # su pantalla: la propuesta, quien edita
                                                        # requisiciones; el borrador, su autor
                                                        # si aún las edita; la enviada, quien ve
                                                        # las de la obra o su autor si aún las
                                                        # edita. Sin HTTP: el 404 al borrador
                                                        # ajeno es de la vista
    exigir_proveedores(usuario, *, envia=False) -> bool # en alguna obra: 403 si no los abre, o
                                                        # si envía sin editarlos; ¿los edita?
    exigir_que_suba_facturas(usuario)               # subir, el token del script y validar
                                                    # proveedores: 403 sin `SUBEN_FACTURAS`

Autorizar abre lo que se autoriza: quien autoriza pedidos abre su familia. Capturar una compra
previa o una cotización es capturar su precio, y ver ese precio pide «ver costos». Rechazar
renglones de una requisición no abre las requisiciones: es un control (`RECHAZAR_REQUISICIONES`)
de quien ya las abre.
"""

from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet

from almacen import unidades
from almacen.acceso import (
    ADMINISTRAN_UNIDADES,
    ALMACEN,
    DAN_DE_ALTA_UNIDADES,
    da_de_alta_unidades,
    en_su_almacen,
)
from cuentas.acciones import Accion
from obras.familias import Con, Facultad, Familia, Regla
from obras.models import Obra

REQUISICIONES = Familia(
    "Requisiciones",
    abre=Con(Accion.VER_REQUISICIONES, Accion.EDITAR_REQUISICIONES),
    edita=Con(Accion.EDITAR_REQUISICIONES),
)

BOLSA = Familia(
    "Bolsa de la obra",
    abre=Con(Accion.VER_REQUISICIONES, Accion.EDITAR_REQUISICIONES, Accion.VER_BOLSA),
    edita=Con(Accion.EDITAR_REQUISICIONES),
)

PEDIDOS = Familia(
    "Pedidos",
    abre=Con(Accion.VER_PEDIDOS, Accion.EDITAR_PEDIDOS, Accion.AUTORIZAR_PEDIDOS),
    edita=Con(Accion.EDITAR_PEDIDOS),
)

COMPRAS_PREVIAS = Familia(
    "Compras previas",
    abre=PEDIDOS.quien_abre,
    edita=Con(Accion.EDITAR_PEDIDOS) & Con(Accion.VER_COSTOS),
)

COTIZACIONES = Familia(
    "Cotizaciones",
    abre=PEDIDOS.quien_abre,
    edita=COMPRAS_PREVIAS.quien_edita,
)

PAGOS = Familia(
    "Pagos",
    abre=Con(Accion.VER_PAGOS, Accion.REGISTRAR_PAGOS),
    edita=Con(Accion.REGISTRAR_PAGOS),
)

VEN_EL_CUADRE = (PEDIDOS.quien_abre | PAGOS.quien_abre) & Con(Accion.VER_COSTOS)

CUADRE = Familia("Cuadre de los pedidos", abre=VEN_EL_CUADRE)

SUBEN_FACTURAS = Facultad(Accion.SUBIR_FACTURAS)

VEN_COSTOS = Con(Accion.VER_COSTOS)

LIGAN_FACTURAS = COMPRAS_PREVIAS.quien_edita

FACTURAS = Familia(
    "Bandeja de facturas",
    abre=LIGAN_FACTURAS | SUBEN_FACTURAS,
    edita=LIGAN_FACTURAS,
)

LIGAR_AL_PEDIDO = Familia(
    "Ligar facturas al pedido",
    abre=LIGAN_FACTURAS | VEN_EL_CUADRE | SUBEN_FACTURAS,
    edita=LIGAN_FACTURAS,
)

PROVEEDORES = Familia(
    "Proveedores",
    abre=PEDIDOS.quien_abre | SUBEN_FACTURAS,
    edita=PEDIDOS.quien_edita | SUBEN_FACTURAS,
)

UNIDADES = Familia(
    "Unidades de compra",
    abre=Con(
        Accion.VER_REQUISICIONES,
        Accion.EDITAR_REQUISICIONES,
        Accion.VER_PEDIDOS,
        Accion.EDITAR_PEDIDOS,
    )
    | ALMACEN.quien_abre
    | DAN_DE_ALTA_UNIDADES
    | ADMINISTRAN_UNIDADES,
    edita=DAN_DE_ALTA_UNIDADES,
)

PROPONEN_CORRECCIONES = Con(Accion.EDITAR_PEDIDOS)


_TODAS_LAS_REQUISICIONES = Con(Accion.VER_REQUISICIONES)


def ve_todas_las_requisiciones(usuario, obra) -> bool:
    """Las requisiciones y la bolsa de toda la obra: quien solo las edita ve las que pidió él."""
    return _TODAS_LAS_REQUISICIONES.en(usuario, obra)


def abre_la_requisicion(usuario, requisicion) -> bool:
    """¿`usuario` abre la pantalla de `requisicion`, con un rol vigente en su obra? La propuesta
    la abre quien edita las requisiciones de la obra; el borrador, su autor si aún las edita; la
    enviada, quien ve las de la obra o su autor si aún las edita. Ser el autor no basta (#58).

    Pregunta con los ids de la obra y del autor: no suma consultas aunque no vengan precargados.
    El 404 al borrador ajeno es de la vista."""
    obra = requisicion.obra_id
    if requisicion.es_propuesta:
        return REQUISICIONES.edita(usuario, obra)
    edita_la_suya = requisicion.pedida_por_id == usuario.pk and REQUISICIONES.edita(usuario, obra)
    if requisicion.es_borrador:
        return edita_la_suya
    return edita_la_suya or ve_todas_las_requisiciones(usuario, obra)


def exigir_proveedores(usuario, *, envia: bool = False) -> bool:
    """Los proveedores son de todas las obras: los abre quien abre los pedidos en alguna obra y
    los edita quien los edita en alguna; el administrador (la facultad «Subir facturas») los abre
    y los edita desde el flujo de facturas. 403 si no los abre, o si envía sin editarlos; si los
    abre, devuelve si los edita."""
    return PROVEEDORES.exigir_en_alguna(usuario, envia=envia)


def exigir_que_suba_facturas(usuario) -> None:
    """«Subir facturas», el token del script y validar proveedores son de la facultad del
    administrador (`SUBEN_FACTURAS`), que no se reparte entre roles: 403 sin ella."""
    if not SUBEN_FACTURAS.en_alguna(usuario):
        raise PermissionDenied


def exigir_unidades(usuario, insumo, *, envia: bool = False) -> bool:
    """La página de unidades es de la clave de `insumo` (y su unidad de Opus): 403 si no la abre
    en ninguna obra que la comparte ni en ninguna del almacén de la del insumo (la que no tiene la
    clave la ve con ese insumo), o si envía un alta sin dar de alta unidades en ese almacén; si la
    abre, devuelve si da de alta."""
    abre = UNIDADES.quien_abre
    if not (
        _en_las_que_comparten(abre, usuario, insumo).exists()
        or en_su_almacen(abre, usuario, insumo.obra)
    ):
        raise PermissionDenied
    da_de_alta = da_de_alta_unidades(usuario, insumo.obra)
    if envia and not da_de_alta:
        raise PermissionDenied
    return da_de_alta


def donde_propone(usuario, insumo) -> Obra | None:
    """La obra desde la que `usuario` propone corregir una unidad de la clave de `insumo`: la del
    insumo si edita pedidos ahí; si no, la primera, por nombre, de las que la comparten donde
    los edite. None si en ninguna: la que solo ve la clave con el insumo de otra obra de su almacén
    da de alta unidades, pero la corrección la propone quien la tiene (ADR 0019)."""
    if PROPONEN_CORRECCIONES.en(usuario, insumo.obra):
        return insumo.obra
    return _en_las_que_comparten(PROPONEN_CORRECCIONES, usuario, insumo).order_by("nombre").first()


def _en_las_que_comparten(regla: Regla, usuario, insumo) -> QuerySet[Obra]:
    return regla.obras(usuario).filter(pk__in=unidades.obras_que_comparten(insumo))

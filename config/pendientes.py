"""Bandeja de pendientes: lo que espera la acción del usuario, en sus obras y fuera de ellas.

    de(usuario) -> [Pendiente]                # primero los que no son de ninguna obra; luego por
                                              # obra (en orden de nombre); en cada parte, el que
                                              # lleva más tiempo esperando primero
    contar(usuario) -> int                    # cuántos hay, sin armarlos (para la barra)
    de_la_obra(usuario, obra) -> [Pendiente]  # los de una obra, en el mismo orden

Qué espera a quién (la acción que lo pide; casi todos son de la obra de su registro, y el único
que no es de ninguna obra lo dice):

- Pedido por autorizar: `AUTORIZAR_PEDIDOS`, salvo el que creó (dirección sí).
- Facturado de más por autorizar, uno por pedido (`compras.facturado_de_mas`): `AUTORIZAR_PEDIDOS`,
  salvo el pedido que creó o al que ligó cualquiera de sus facturas ligadas, cuente o no
  (dirección sí).
- Pedido por recibir (emitido): `EDITAR_ALMACEN`.
- Traspaso por recibir (en tránsito): `EDITAR_ALMACEN` en alguna de las obras que surte el almacén
  de destino. Sale una sola vez, por una obra donde puede, como el ajuste y el conteo (abajo).
- Ajuste suelto, conteo físico o inventario inicial por autorizar: `AUTORIZAR_AJUSTES`, salvo el
  ajuste que solicitó o el conteo que abrió, contó o envió (dirección sí). Los ajustes de un
  conteo se autorizan con él: no van sueltos.
- Lo por pedir de la obra (renglones de requisiciones enviadas y artículos de la bolsa), uno por
  obra: `EDITAR_PEDIDOS`.
- Su requisición en borrador: `EDITAR_REQUISICIONES`.
- El conteo físico (o inventario inicial) que abrió y sigue en captura, si aún edita la familia
  de su clase (`almacen.acceso.conteos_que_captura`).

  El ajuste y el conteo son del almacén, no de una obra (ADR 0039): le tocan a quien puede en
  cualquiera de las obras que surte (y dirección, para lo suyo, también en cualquiera), y le salen
  una sola vez, por una obra donde puede: la del registro si es de esas o, si no, la primera por
  nombre (`_Quien.por_su_obra`). `de_la_obra` los da en cada una donde puede, por ella.
- Lo por pagar de la obra, uno por obra: `REGISTRAR_PAGOS` y además `VER_COSTOS`, como Pagos
  (spec #35). Los pedidos emitidos o cerrados con algo que se puede pagar ya (`compras.por_pagar`:
  lo que cobran sus facturas más lo por facturar, menos lo pagado y menos lo facturado de más que
  espera autorización; lo que otro tiene a favor no lo baja),
  las estimaciones de subcontrato autorizadas con saldo y los anticipos con saldo de los contratos
  con contratistas autorizados (`subcontratos.pagos`). Liga a Pagos con la obra elegida
  (`pagos.acceso.de_la_obra`).
- Contrato con contratista por autorizar: `AUTORIZAR_SUBCONTRATOS`, salvo el que creó, llenó o
  envió (dirección sí).
- Cambio al contrato por autorizar: `AUTORIZAR_SUBCONTRATOS`, salvo el que propuso (dirección sí).
- Estimación de subcontrato por autorizar: `AUTORIZAR_SUBCONTRATOS`, en las obras donde se abren
  las estimaciones (`subcontratos.pantallas.ESTIMACIONES`: son toda montos y piden además «ver
  costos»), salvo la que llenó o envió (dirección sí).
- Unidad nueva por revisar (sin revisar todavía, y si su nombre también es nuevo en el catálogo)
  y corrección de factor por autorizar: al administrador (`almacen.acceso.ADMINISTRAN_UNIDADES`,
  fuera de los roles), en la obra desde la que se dio de alta o se propuso. Ligan a la página de
  unidades del insumo de su clave en esa obra o, si ahí ya no le aplica (tomó otra unidad de
  Opus), en la primera obra donde le aplica: ahí se revisa o se autoriza.
- Nombre nuevo por revisar: uno que se agregó a mano al catálogo de unidades, sin revisar y sin
  ninguna unidad de compra (si ya tiene una, lo dice «Unidad nueva por revisar»). Al
  administrador, en la obra desde la que se agregó; liga a su renglón en la página del catálogo.
- Proveedor por validar: al administrador, sin obra; liga a la ficha del proveedor, donde se
  valida (`compras.acceso.SUBEN_FACTURAS`). Uno por cada proveedor con RFC y algún pedido emitido
  que aún no está validado (`compras.proveedores.por_validar`, ADR 0033); espera desde su primer
  pedido emitido. Su `obra` es None: `de_la_obra` nunca lo incluye y el inicio lo muestra en su
  propia sección, antes de las obras.

Cada pendiente liga a una pantalla que su destinatario abre (lo vigila la prueba genérica,
`config/tests/test_la_navegacion_ofrece_lo_que_abre.py`).

Cada fuente es una consulta con una fila por pendiente: `contar` las cuenta y `de` las arma, así
que `contar(u) == len(de(u))`. Los permisos se preguntan a `cuentas.permisos` y, donde el
pendiente pide abrir o editar una familia de pantallas, a su module de acceso
(`subcontratos.pantallas.ESTIMACIONES`, `almacen.acceso`). Un importe solo va en `cifra` si
el usuario puede `VER_COSTOS` en la obra; si no, va cuántos. Las firmas son las ya hechas, en
orden, y al final la que falta (de quien ve el pendiente: «Tú»).
"""

import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from functools import cached_property

from django.db.models import (
    Count,
    Exists,
    Min,
    OuterRef,
    Prefetch,
    Q,
    QuerySet,
    Subquery,
)
from django.urls import reverse

from almacen import ajustes, conteos, traspasos, unidades
from almacen.acceso import (
    ADMINISTRAN_UNIDADES,
    ALMACEN,
    AUTORIZAN_AJUSTES,
    almacenes_que_surten,
    conteos_que_captura,
    del_conteo,
    la_preferida,
)
from almacen.cifras import cifra, exacta
from almacen.models import (
    Ajuste,
    CambioDeUnidadDeCompra,
    Conteo,
    CorreccionDeFactor,
    EstadoDeAjuste,
    EstadoDeConteo,
    EstadoDeCorreccion,
    NombreDeUnidad,
    ObraDelAlmacen,
    RenglonDeTraspaso,
    Traspaso,
    UnidadDeCompra,
)
from compras import facturado_de_mas, por_pagar, proveedores, recepciones
from compras.acceso import SUBEN_FACTURAS
from compras.insumo_del_pedido import CARGADO_PARA_CONTAR, insumos_para_contar
from compras.models import (
    SIN_ENVIAR,
    ArticuloDeLaBolsa,
    EstadoDePedido,
    EstadoDeRenglon,
    EstadoDeRequisicion,
    Pedido,
    Proveedor,
    RenglonDePedido,
    RenglonDeRequisicion,
    Requisicion,
)
from cuentas import fechas
from cuentas.acciones import Accion
from cuentas.permisos import filtrar, puede
from cuentas.pesos import pesos
from obras.familias import Familia, Regla
from obras.models import Obra
from pagos import acceso as de_pagos
from presupuesto.models import Insumo
from subcontratos import contratos as contratos_con_contratista
from subcontratos import estimaciones as estimaciones_de_subcontrato
from subcontratos import pagos as pagos_de_contratos
from subcontratos import pantallas as de_subcontratos
from subcontratos.models import (
    CambioAlContrato,
    ContratoConContratista,
    EstadoDeCambio,
    EstadoDeContrato,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
)

TU = "Tú"
CERO = Decimal(0)


@dataclass(frozen=True)
class Firma:
    papel: str  # "Emitió", "Autorizó", "Recibe", "Envió", "Solicitó", "Capturó"…
    quien: str  # nombre de quien firmó, o «Tú» en la que falta
    cuando: datetime | date | None
    falta: bool  # la firma que espera este pendiente


@dataclass(frozen=True)
class Pendiente:
    obra: Obra | None  # None: no es de ninguna obra (el proveedor por validar)
    folio: str  # el del registro (vacío si no tiene; no se inventa), o «Por pedir» / «Por pagar»
    que: str
    titulo: str
    detalle: str
    cifra: str | None  # ya formateada; un importe solo para quien puede VER_COSTOS
    unidad: str
    url: str
    accion: str
    firmas: tuple[Firma, ...]
    hecho: Decimal | None  # para un medidor de avance (None si no aplica)
    total: Decimal | None
    desde: datetime
    medida: str = ""  # el medidor en palabras: cuánto va, de cuánto y cuánto falta


def de(usuario) -> list[Pendiente]:
    return _pendientes(usuario, None)


def de_la_obra(usuario, obra) -> list[Pendiente]:
    return _pendientes(usuario, obra)


def contar(usuario) -> int:
    """Una sola consulta con las filas de todas las fuentes, más una pregunta de permisos por
    acción (y, en las autorizaciones, una por obra con algo suyo pendiente)."""
    quien = _Quien(usuario)
    filas = [f.consulta(quien).order_by().values_list("pk") for f in _FUENTES]
    return filas[0].union(*filas[1:], all=True).count()


class _Quien:
    """El usuario y sus obras por acción: una sola pregunta a `cuentas.permisos` por acción.
    `obra`: la de la que se piden los pendientes; None, de todas."""

    def __init__(self, usuario, obra=None):
        self.usuario = usuario
        self.obra = obra
        self._por_almacen = {}
        self._obras = {}
        self._abre = {}
        self._vale = {}
        # Lo facturado de más que le toca autorizar, por pk del pedido: su fuente lo lee para
        # filtrar (`_facturado_de_mas_por_autorizar`) y su armado toma de aquí la lectura de cada
        # pedido que recibe, sin leerlo otra vez. Un `_Quien` sirve a una sola carga: lo que hay
        # aquí es lo de esa carga.
        self.de_mas_que_le_toca: dict[int, por_pagar.PorPagar] = {}

    def obras(self, accion: Accion) -> QuerySet[Obra]:
        """Las obras donde puede `accion`, sin evaluar: van como subconsulta."""
        if accion not in self._obras:
            self._obras[accion] = filtrar(self.usuario, accion, Obra.objects.all(), "pk")
        return self._obras[accion]

    def donde_puede(self, accion: Accion, consulta: QuerySet, campo: str = "obra") -> QuerySet:
        """Como `filtrar(usuario, accion, consulta, campo)`, con la pregunta ya hecha."""
        return consulta.filter(**{f"{campo}__in": self.obras(accion)})

    def donde_abre(self, familia: Familia, consulta: QuerySet, campo: str = "obra") -> QuerySet:
        """`consulta` en las obras donde el usuario abre las pantallas de `familia`
        (`obras_donde_abre`), con la pregunta hecha una sola vez."""
        if familia not in self._abre:
            self._abre[familia] = familia.obras_donde_abre(self.usuario)
        return consulta.filter(**{f"{campo}__in": self._abre[familia]})

    def donde_vale(self, regla: Regla, consulta: QuerySet, campo: str = "obra") -> QuerySet:
        """`consulta` en las obras donde vale `regla` para el usuario (`donde`)."""
        return consulta.filter(**{f"{campo}__in": self.donde(regla)})

    def donde(self, regla: Regla) -> QuerySet[Obra]:
        """Las obras donde vale `regla` para el usuario (una facultad del administrador vale en
        todas o en ninguna), sin evaluar, con la pregunta hecha una sola vez."""
        if regla not in self._vale:
            self._vale[regla] = regla.obras(self.usuario)
        return self._vale[regla]

    def almacenes(self, regla: Regla) -> QuerySet:
        """Los pk de los almacenes que surten a una obra donde vale `regla` (a la que se está
        viendo, si es una), como subconsulta."""
        return almacenes_que_surten(self.donde(regla), en=self.obra)

    def por_su_obra(self, regla: Regla, de_la: Obra) -> Obra:
        """Por cuál obra le sale algo de todo el almacén de `de_la` (la de su registro), donde vale
        `regla` en alguna: la que se está viendo; si no, `de_la` o la primera por nombre
        (`almacen.acceso.la_preferida`). Una consulta por regla para todos los pendientes."""
        if self.obra is not None:
            return self.obra
        if regla not in self._por_almacen:
            ligas = self.donde_vale(regla, ObraDelAlmacen.objects.all())
            suyas = self._por_almacen[regla] = defaultdict(list)
            for liga in ligas.select_related("obra").order_by("obra__nombre"):
                suyas[liga.almacen_id].append(liga.obra)
        return la_preferida(self._por_almacen[regla][de_la.en_su_almacen.almacen_id], de_la.pk)

    @cached_property
    def _con_costos(self) -> set[int]:
        return set(self.obras(Accion.VER_COSTOS).values_list("pk", flat=True))

    def ve_costos(self, obra_id: int) -> bool:
        return obra_id in self._con_costos


@dataclass(frozen=True)
class _Fuente:
    consulta: Callable[[_Quien], QuerySet]  # una fila por pendiente
    armar: Callable[[QuerySet, _Quien], list[Pendiente]]


def _pendientes(usuario, obra) -> list[Pendiente]:
    quien = _Quien(usuario, obra)
    todos = [p for f in _FUENTES for p in f.armar(f.consulta(quien), quien)]
    return sorted(todos, key=_orden)


def _orden(p: Pendiente) -> tuple:
    """Los que no son de ninguna obra primero; luego por obra, por nombre; en cada parte, por
    antigüedad. Con la misma antigüedad y el mismo folio queda el orden de su fuente."""
    if p.obra is None:
        return (False, "", 0, p.desde, p.folio)
    return (True, p.obra.nombre.lower(), p.obra.pk, p.desde, p.folio)


# Pedidos por autorizar.


def _pedidos_por_autorizar(quien: _Quien) -> QuerySet[Pedido]:
    accion = Accion.AUTORIZAR_PEDIDOS
    por_autorizar = Pedido.objects.filter(estado=EstadoDePedido.POR_AUTORIZAR)
    consulta = _en(quien.donde_puede(accion, por_autorizar), quien.obra)
    return _sin_lo_propio(quien, accion, consulta, Q(creado_por=quien.usuario.pk))


def _armar_pedidos_por_autorizar(consulta, quien: _Quien) -> list[Pendiente]:
    pendientes = []
    for pedido in consulta.select_related("obra", "proveedor", "creado_por").prefetch_related(
        _renglones_para_contar()
    ):
        insumos = insumos_para_contar(pedido.renglones.all())
        ve_costos = quien.ve_costos(pedido.obra_id)
        pendientes.append(
            Pendiente(
                obra=pedido.obra,
                folio=_folio_del_pedido(pedido),
                que="Pedido por autorizar",
                titulo=pedido.proveedor.nombre,
                detalle=_resumen(i.descripcion for i in insumos),
                cifra=pesos(pedido.total) if ve_costos else str(len(insumos)),
                unidad="" if ve_costos else _de(len(insumos), "insumo", "insumos"),
                url=reverse("compras:pedido", args=[pedido.pk]),
                accion="Autorizar",
                firmas=(
                    Firma("Capturó", _nombre(pedido.creado_por), pedido.creado_en, False),
                    _falta("Autoriza"),
                ),
                hecho=None,
                total=None,
                desde=pedido.creado_en,
            )
        )
    return pendientes


# Lo facturado de más por autorizar.


def _facturado_de_mas_por_autorizar(quien: _Quien) -> QuerySet[Pedido]:
    """Los pedidos con facturado de más que espera autorización (`compras.facturado_de_mas`), en
    las obras donde `quien` autoriza pedidos, sin los que creó o a los que ligó cualquiera de sus
    facturas ligadas, cuente o no (dirección sí): la base marca a los candidatos y la lectura decide
    (`compras.por_pagar.de_los_que_esperan`). La lectura de cada uno queda en
    `quien.de_mas_que_le_toca`, para armarlo sin leerla otra vez."""
    consulta = _en(quien.donde_puede(Accion.AUTORIZAR_PEDIDOS, Pedido.objects.all()), quien.obra)
    lecturas = por_pagar.de_los_que_esperan(consulta.select_related("obra", "proveedor", "empresa"))
    suyos = {
        pk: lectura
        for pk, lectura in lecturas.items()
        if facturado_de_mas.puede_autorizar(quien.usuario, lectura.pedido, lectura)
    }
    quien.de_mas_que_le_toca = suyos
    return Pedido.objects.filter(pk__in=list(suyos))


def _armar_facturado_de_mas(consulta, quien: _Quien) -> list[Pendiente]:
    """Uno por pedido de `consulta`: las facturas que esperan y, a quien ve costos, cuánto espera.
    Cada uno se arma con la lectura que su fuente guardó para `quien`
    (`_facturado_de_mas_por_autorizar`), sin hacerla otra vez; de `consulta` solo se leen los pk.
    Un pedido que esa fuente no leyó para `quien` es un error de programación (`KeyError`)."""
    pendientes = []
    for pk in consulta.values_list("pk", flat=True):
        lectura = quien.de_mas_que_le_toca[pk]
        pedido, esperan = lectura.pedido, lectura.esperan
        ve_costos = quien.ve_costos(pedido.obra_id)
        ultima = max(esperan, key=lambda d: d.factura.decidida_en or pedido.creado_en).factura
        pendientes.append(
            Pendiente(
                obra=pedido.obra,
                folio=_folio_del_pedido(pedido),
                que="Facturado de más por autorizar",
                titulo=pedido.proveedor.nombre,
                detalle=_lista([f"Factura {d.factura.folio_mostrado}" for d in esperan]),
                cifra=pesos(lectura.en_espera) if ve_costos else str(len(esperan)),
                unidad="" if ve_costos else _de(len(esperan), "factura", "facturas"),
                url=reverse("compras:pedido", args=[pedido.pk]),
                accion="Autorizar",
                firmas=(
                    Firma("Ligó", _nombre(ultima.decidida_por), ultima.decidida_en, False),
                    _falta("Autoriza"),
                ),
                hecho=None,
                total=None,
                desde=min(d.factura.decidida_en or pedido.creado_en for d in esperan),
            )
        )
    return pendientes


# Pedidos por recibir.


def _pedidos_por_recibir(quien: _Quien) -> QuerySet[Pedido]:
    emitidos = Pedido.objects.filter(estado=EstadoDePedido.EMITIDO)
    return _en(quien.donde_vale(ALMACEN.quien_edita, emitidos), quien.obra)


def _armar_pedidos_por_recibir(consulta, quien: _Quien) -> list[Pendiente]:
    pedidos = list(
        consulta.select_related(
            "obra", "proveedor", "empresa", "creado_por", "autorizado_por"
        ).prefetch_related(_renglones_para_contar())
    )
    llegado = recepciones.recibido_de_varios([p.pk for p in pedidos])
    pendientes = []
    for pedido in pedidos:
        renglones = list(pedido.renglones.all())
        falta = recepciones.por_recibir(renglones, llegado)
        insumos = insumos_para_contar(renglones)
        cuanto, unidad, hecho, total, medida = _medidor(insumos, falta)
        if pedido.autorizado_por_id:
            firmas = (
                Firma("Capturó", _nombre(pedido.creado_por), pedido.creado_en, False),
                Firma("Autorizó", _nombre(pedido.autorizado_por), pedido.autorizado_en, False),
            )
        else:
            firmas = (Firma("Emitió", _nombre(pedido.creado_por), pedido.emitido_en, False),)
        pendientes.append(
            Pendiente(
                obra=pedido.obra,
                folio=_folio_del_pedido(pedido),
                que="Pedido por recibir",
                titulo=pedido.proveedor.nombre,
                detalle=_resumen(i.descripcion for i in _con_algo_por_recibir(insumos, falta)),
                cifra=cuanto,
                unidad=unidad,
                url=reverse("compras:recibir", args=[pedido.pk]),
                accion="Recibir entrega",
                firmas=(*firmas, _falta("Recibe")),
                hecho=hecho,
                total=total,
                desde=pedido.emitido_en or pedido.creado_en,
                medida=medida,
            )
        )
    return pendientes


def _renglones_para_contar() -> Prefetch:
    """Los renglones de cada pedido, con lo que `insumos_para_contar` lee de ellos: una consulta
    para todos los pedidos, sin leer el árbol."""
    return Prefetch(
        "renglones", queryset=RenglonDePedido.objects.select_related(*CARGADO_PARA_CONTAR)
    )


def _con_algo_por_recibir(insumos, falta) -> list:
    """Los insumos del pedido a los que les falta algo por recibir: la suma de lo que falta de sus
    renglones (`falta`, por pk), como en Recibir."""
    return [i for i in insumos if sum((falta[r.pk] for r in i.renglones), CERO) > 0]


def _medidor(insumos, falta):
    """Cifra, unidad, medidor y su texto de lo que falta recibir de los insumos del pedido
    (`falta`: lo de cada renglón, por pk). Si todos sus renglones van en la misma unidad, en
    cantidades (lo recibido, hasta lo pedido, contra lo pedido); si no, en insumos del pedido,
    como los campos de Recibir (los que ya no tienen nada por recibir contra todos)."""
    renglones = [r for insumo in insumos for r in insumo.renglones]
    unidades = {r.unidad for r in renglones}
    if len(unidades) == 1:
        unidad = unidades.pop()
        total = sum((r.comprometida for r in renglones), CERO)
        por_recibir = sum((falta[r.pk] for r in renglones), CERO)
        texto = (
            f"Recibido {cifra(total - por_recibir)} de {cifra(total)} {unidad}"
            f" · falta {cifra(por_recibir)}"
        )
        return cifra(por_recibir), f"{unidad} por recibir", total - por_recibir, total, texto
    if not insumos:
        return "0", "insumos por recibir", None, None, ""
    faltan = len(_con_algo_por_recibir(insumos, falta))
    completos, todos = len(insumos) - faltan, len(insumos)
    texto = (
        f"{_de(completos, 'Recibido', 'Recibidos')} {completos} de {todos}"
        f" {_de(todos, 'insumo', 'insumos')} · {_de(faltan, 'falta', 'faltan')} {faltan}"
    )
    return (
        str(faltan),
        f"{_de(faltan, 'insumo', 'insumos')} por recibir",
        Decimal(completos),
        Decimal(todos),
        texto,
    )


# Traspasos por recibir.


def _traspasos_por_recibir(quien: _Quien) -> QuerySet[Traspaso]:
    return Traspaso.objects.filter(
        recibido_en__isnull=True,
        destino__en_su_almacen__almacen__in=quien.almacenes(ALMACEN.quien_edita),
    )


def _armar_traspasos_por_recibir(consulta, quien: _Quien) -> list[Pendiente]:
    pendientes = []
    for traspaso in consulta.select_related(
        "origen__en_su_almacen__almacen", "destino__en_su_almacen", "enviado_por"
    ).prefetch_related(
        Prefetch("renglones", queryset=RenglonDeTraspaso.objects.select_related("insumo"))
    ):
        obra = quien.por_su_obra(ALMACEN.quien_edita, traspaso.destino)
        renglones = list(traspaso.renglones.all())
        if len(renglones) == 1:
            cuanto, unidad = cifra(renglones[0].enviada), renglones[0].nombre_de_unidad
        else:
            cuanto, unidad = str(len(renglones)), _de(len(renglones), "insumo", "insumos")
        pendientes.append(
            Pendiente(
                obra=obra,
                folio="",
                que="Traspaso por recibir",
                titulo=f"De {traspaso.almacen_de_origen}",
                detalle=_resumen(r.insumo.descripcion for r in renglones),
                cifra=cuanto,
                unidad=unidad,
                url=traspasos.enlace_para_recibirlo(traspaso, obra),
                accion="Recibir traspaso",
                firmas=(
                    Firma("Envió", _nombre(traspaso.enviado_por), traspaso.enviado_en, False),
                    _falta("Recibe"),
                ),
                hecho=None,
                total=None,
                desde=traspaso.enviado_en,
            )
        )
    return pendientes


# Ajustes y conteos físicos por autorizar.


def _ajustes_por_autorizar(quien: _Quien) -> QuerySet[Ajuste]:
    sueltos = Ajuste.objects.filter(estado=EstadoDeAjuste.POR_AUTORIZAR, conteo=None)
    suyo = Q(solicitado_por=quien.usuario.pk)
    return _por_autorizar_en_el_almacen(
        quien, sueltos, suyo, almacen="insumo__obra__en_su_almacen__almacen"
    )


def _armar_ajustes_por_autorizar(consulta, quien: _Quien) -> list[Pendiente]:
    por_autorizar = consulta.select_related("insumo__obra__en_su_almacen", "solicitado_por")
    return [
        Pendiente(
            obra=obra,
            folio="",
            que="Ajuste por autorizar",
            titulo=ajuste.insumo.descripcion,
            detalle=f"{'En más' if ajuste.en_mas else 'En menos'} · {ajuste.get_motivo_display()}",
            cifra=cifra(ajuste.cantidad),
            unidad=ajuste.unidad,
            url=ajustes.enlace(ajuste, obra),
            accion="Revisar ajuste",
            firmas=(
                Firma("Solicitó", _nombre(ajuste.solicitado_por), ajuste.solicitado_en, False),
                _falta("Autoriza"),
            ),
            hecho=None,
            total=None,
            desde=ajuste.solicitado_en,
        )
        for ajuste in por_autorizar
        for obra in [quien.por_su_obra(AUTORIZAN_AJUSTES, ajuste.insumo.obra)]
    ]


def _conteos_por_autorizar(quien: _Quien) -> QuerySet[Conteo]:
    enviados = Conteo.objects.filter(estado=EstadoDeConteo.POR_AUTORIZAR)
    suyo = conteos.donde_es_autor(quien.usuario)
    return _por_autorizar_en_el_almacen(quien, enviados, suyo, almacen="almacen")


def _por_autorizar_en_el_almacen(quien: _Quien, consulta: QuerySet, suyo: Q, *, almacen: str):
    """Los ajustes o conteos de `consulta` que le toca autorizar: los de los almacenes que surten a
    una obra donde puede (a la que se está viendo, si es una), menos los suyos si no es dirección en
    ninguna de las obras del almacén, como `le_toca_autorizar` de `almacen.ajustes` y de
    `almacen.conteos`. `almacen`: el camino a él desde el registro."""
    accion, usuario = Accion.AUTORIZAR_AJUSTES, quien.usuario
    consulta = consulta.filter(**{f"{almacen}__in": quien.almacenes(AUTORIZAN_AJUSTES)})
    propios = consulta.filter(suyo).order_by()
    obras = defaultdict(set)
    for pk, surtida in propios.values_list(almacen, f"{almacen}__surte__obra").distinct():
        obras[pk].add(surtida)
    vetados = [
        pk
        for pk, surtidas in obras.items()
        if not any(puede(usuario, accion, o, autor=usuario) for o in surtidas)
    ]
    return consulta.exclude(suyo & Q(**{f"{almacen}__in": vetados})) if vetados else consulta


def _armar_conteos_por_autorizar(consulta, quien: _Quien) -> list[Pendiente]:
    pendientes = []
    for conteo in consulta.select_related("obra__en_su_almacen", "enviado_por").annotate(
        diferencias=Count("ajustes", distinct=True), insumos=Count("renglones", distinct=True)
    ):
        obra = quien.por_su_obra(AUTORIZAN_AJUSTES, conteo.obra)
        pendientes.append(
            Pendiente(
                obra=obra,
                folio="",
                que="Inventario inicial por autorizar"
                if conteo.inicial
                else "Conteo por autorizar",
                titulo=_mayuscula(str(conteo)),
                detalle=f"{conteo.insumos} {_de(conteo.insumos, 'insumo', 'insumos')} contados",
                cifra=str(conteo.diferencias),
                unidad=_de(conteo.diferencias, "diferencia", "diferencias"),
                url=conteos.enlace(conteo, obra),
                accion="Revisar conteo",
                firmas=(
                    Firma("Envió", _nombre(conteo.enviado_por), conteo.enviado_en, False),
                    _falta("Autoriza"),
                ),
                hecho=None,
                total=None,
                desde=conteo.enviado_en or conteo.creado_en,
            )
        )
    return pendientes


# Lo por pedir, uno por obra.


def _renglones_por_pedir() -> QuerySet[RenglonDeRequisicion]:
    """Como `comparativo.por_cotizar`: los renglones con algo por pedir de requisiciones ya
    enviadas."""
    return RenglonDeRequisicion.objects.filter(estado=EstadoDeRenglon.POR_PEDIR).exclude(
        requisicion__estado__in=SIN_ENVIAR
    )


def _articulos_por_pedir() -> QuerySet[ArticuloDeLaBolsa]:
    return ArticuloDeLaBolsa.objects.filter(estado=EstadoDeRenglon.POR_PEDIR)


def _obras_con_por_pedir(quien: _Quien) -> QuerySet[Obra]:
    con_algo = Obra.objects.filter(
        Exists(_renglones_por_pedir().filter(requisicion__obra=OuterRef("pk")))
        | Exists(_articulos_por_pedir().filter(obra=OuterRef("pk")))
    )
    return _en(quien.donde_puede(Accion.EDITAR_PEDIDOS, con_algo, "pk"), quien.obra, "pk")


def _armar_por_pedir(consulta, quien: _Quien) -> list[Pendiente]:
    obras = list(consulta)
    requisiciones = defaultdict(list)
    for requisicion in (
        Requisicion.objects.filter(obra__in=obras)
        .exclude(estado__in=SIN_ENVIAR)
        .annotate(
            por_pedir=Count("renglones", filter=Q(renglones__estado=EstadoDeRenglon.POR_PEDIR))
        )
        .filter(por_pedir__gt=0)
        .select_related("pedida_por")
        .order_by("numero")
    ):
        requisiciones[requisicion.obra_id].append(requisicion)
    articulos = defaultdict(list)
    for articulo in _articulos_por_pedir().filter(obra__in=obras).select_related("pedido_por"):
        articulos[articulo.obra_id].append(articulo)

    pendientes = []
    for obra in obras:
        de_requisiciones, de_las_bolsas = requisiciones[obra.pk], articulos[obra.pk]
        # Los de indirectos (spec #36) van aparte de los de la bolsa de la obra.
        de_indirectos = [a for a in de_las_bolsas if a.de_indirectos]
        de_la_bolsa = [a for a in de_las_bolsas if not a.de_indirectos]
        renglones = sum(r.por_pedir for r in de_requisiciones)
        n = renglones + len(de_las_bolsas)
        partes = []
        if renglones:
            partes.append(f"{renglones} de requisición")
        if de_la_bolsa:
            partes.append(f"{len(de_la_bolsa)} de la bolsa de la obra")
        if de_indirectos:
            partes.append(f"{len(de_indirectos)} de la bolsa de indirectos")
        desde = min(
            [r.enviada_en or r.creada_en for r in de_requisiciones]
            + [a.creado_en for a in de_las_bolsas]
        )
        solicitantes = {r.pedida_por for r in de_requisiciones} | {
            a.pedido_por for a in de_las_bolsas
        }
        pendientes.append(
            Pendiente(
                obra=obra,
                folio="Por pedir",
                que="Renglones por pedir",
                titulo=_lista(
                    [r.folio for r in de_requisiciones]
                    + (["Bolsa"] if de_la_bolsa else [])
                    + (["Indirectos"] if de_indirectos else [])
                ),
                detalle=" · ".join(partes),
                cifra=str(n),
                unidad=_de(n, "renglón", "renglones"),
                url=reverse("compras:cotizaciones", args=[obra.pk]),
                accion="Cotizar y pedir",
                firmas=(
                    Firma(
                        "Solicitó",
                        _nombre(solicitantes.pop()) if len(solicitantes) == 1 else "Varios",
                        desde,
                        False,
                    ),
                    _falta("Pide"),
                ),
                hecho=None,
                total=None,
                desde=desde,
            )
        )
    return pendientes


# Su requisición en borrador.


def _borradores(quien: _Quien) -> QuerySet[Requisicion]:
    propios = Requisicion.objects.filter(
        estado=EstadoDeRequisicion.BORRADOR, pedida_por=quien.usuario.pk
    )
    return _en(quien.donde_puede(Accion.EDITAR_REQUISICIONES, propios), quien.obra)


def _armar_borradores(consulta, quien: _Quien) -> list[Pendiente]:
    pendientes = []
    for requisicion in consulta.select_related("obra").annotate(capturados=Count("renglones")):
        n = requisicion.capturados
        pendientes.append(
            Pendiente(
                obra=requisicion.obra,
                folio=requisicion.folio,
                que="Borrador sin enviar",
                titulo="Requisición",
                detalle=f"{n} {_de(n, 'renglón capturado', 'renglones capturados')}"
                if n
                else "Sin renglones todavía",
                cifra=str(n),
                unidad=_de(n, "renglón", "renglones"),
                url=reverse("compras:requisicion", args=[requisicion.pk]),
                accion="Seguir capturando",
                firmas=(_falta("Solicita"),),
                hecho=None,
                total=None,
                desde=requisicion.creada_en,
            )
        )
    return pendientes


# El conteo que abrió y sigue en captura.


def _conteos_en_captura(quien: _Quien) -> QuerySet[Conteo]:
    """Los que abrió y aún puede capturar: los de cada clase, en los almacenes que surten a una obra
    donde edita su familia (`almacen.acceso.conteos_que_captura`)."""
    propios = Conteo.objects.filter(estado=EstadoDeConteo.CAPTURANDO, creado_por=quien.usuario.pk)
    return propios.filter(conteos_que_captura(quien.almacenes))


def _armar_conteos_en_captura(consulta, quien: _Quien) -> list[Pendiente]:
    pendientes = []
    for conteo in consulta.select_related("obra__en_su_almacen").annotate(
        insumos=Count("renglones"),
        contados=Count("renglones", filter=Q(renglones__contado__isnull=False)),
    ):
        por_contar = conteo.insumos - conteo.contados
        obra = quien.por_su_obra(del_conteo(conteo).quien_edita, conteo.obra)
        pendientes.append(
            Pendiente(
                obra=obra,
                folio="",
                que="Inventario inicial en captura" if conteo.inicial else "Conteo en captura",
                titulo=_mayuscula(str(conteo)),
                detalle=f"{conteo.contados} de {conteo.insumos} insumos contados",
                cifra=str(por_contar),
                unidad="por contar",
                url=conteos.enlace(conteo, obra),
                accion="Seguir capturando",
                firmas=(_falta("Captura"),),
                hecho=Decimal(conteo.contados) if conteo.insumos else None,
                total=Decimal(conteo.insumos) if conteo.insumos else None,
                medida=(
                    f"Contados {conteo.contados} de {conteo.insumos} insumos · faltan {por_contar}"
                ),
                desde=conteo.creado_en,
            )
        )
    return pendientes


# Lo por pagar, uno por obra.


def _obras_con_saldo(quien: _Quien) -> QuerySet[Obra]:
    """Las obras donde `quien` registra pagos y ve costos con algún documento con saldo: un pedido
    con algo que se puede pagar ya (`compras.por_pagar.con_algo_pagable`: con saldo, que lo decide
    en la base salvo al pedido cuyo saldo depende de sus egresos, y a ese lo lee, y sin el que
    espera completo la autorización de lo facturado de más), una estimación o un anticipo con
    saldo."""
    en_la_obra = OuterRef("pk")
    sus_pedidos = _en(quien.donde_puede(Accion.REGISTRAR_PAGOS, Pedido.objects.all()), quien.obra)
    con_saldo = Obra.objects.filter(
        Exists(por_pagar.con_algo_pagable(sus_pedidos).filter(obra=en_la_obra))
        | Exists(pagos_de_contratos.estimaciones_por_pagar().filter(contrato__obra=en_la_obra))
        | Exists(pagos_de_contratos.anticipos_por_pagar().filter(obra=en_la_obra))
    )
    donde_registra = quien.donde_puede(Accion.REGISTRAR_PAGOS, con_saldo, "pk")
    return _en(quien.donde_puede(Accion.VER_COSTOS, donde_registra, "pk"), quien.obra, "pk")


@dataclass(frozen=True)
class _PorPagar:
    """Un documento con saldo por pagar: un pedido, una estimación de subcontrato o el anticipo
    de un contrato con contratista."""

    de_quien: str
    saldo: Decimal
    desde: datetime


def _armar_por_pagar(consulta, quien: _Quien) -> list[Pendiente]:
    """Uno por obra, con un número fijo de consultas: la lectura de los pedidos con algo por
    pagar, leídos una sola vez (`compras.por_pagar.de_los_que_deben`), y las estimaciones y los
    anticipos con saldo."""
    obras = list(consulta)
    pedidos, estimaciones, anticipos = defaultdict(list), defaultdict(list), defaultdict(list)
    de_las_obras = (
        Pedido.objects.filter(obra__in=obras).select_related("proveedor").order_by("emitido_en")
    )
    for lectura in por_pagar.de_los_que_deben(de_las_obras).values():
        pedido = lectura.pedido
        # Solo lo que se puede pagar ya: lo facturado de más que espera autorización no cuenta.
        if lectura.pagable <= 0:
            continue
        pedidos[pedido.obra_id].append(
            _PorPagar(
                pedido.proveedor.nombre,
                lectura.pagable,
                pedido.emitido_en or pedido.creado_en,
            )
        )
    for estimacion in (
        pagos_de_contratos.estimaciones_por_pagar()
        .filter(contrato__obra__in=obras)
        .select_related("contrato__contratista")
        .order_by("autorizada_en")
    ):
        estimaciones[estimacion.contrato.obra_id].append(
            _PorPagar(
                estimacion.contrato.contratista.nombre,
                estimacion.liquido - estimacion.pagado,
                estimacion.autorizada_en,
            )
        )
    for contrato in (
        pagos_de_contratos.anticipos_por_pagar()
        .filter(obra__in=obras)
        .select_related("contratista")
        .order_by("autorizado_en")
    ):
        anticipos[contrato.obra_id].append(
            _PorPagar(
                contrato.contratista.nombre,
                contrato.anticipo - contrato.pagado,
                contrato.autorizado_en,
            )
        )
    pendientes = []
    for obra in obras:
        cuantos = {
            ("pedido", "pedidos"): pedidos[obra.pk],
            ("estimación", "estimaciones"): estimaciones[obra.pk],
            ("anticipo", "anticipos"): anticipos[obra.pk],
        }
        documentos = [d for de_un_tipo in cuantos.values() for d in de_un_tipo]
        saldo = sum((d.saldo for d in documentos), CERO)
        detalle = _lista([f"{len(de)} {_de(len(de), *tipo)}" for tipo, de in cuantos.items() if de])
        pendientes.append(
            Pendiente(
                obra=obra,
                folio="Por pagar",
                que="Lo por pagar",
                titulo=_lista(list(dict.fromkeys(d.de_quien for d in documentos))),
                detalle=f"{detalle} con saldo por pagar",
                # Solo le sale a quien ve costos en la obra (`_obras_con_saldo`).
                cifra=pesos(saldo),
                unidad="",
                url=de_pagos.de_la_obra(obra),
                accion="Registrar pagos",
                firmas=(_falta("Paga"),),
                hecho=None,
                total=None,
                desde=min(d.desde for d in documentos),
            )
        )
    return pendientes


# Contratos con contratistas y cambios al contrato por autorizar.


def _contratos_por_autorizar(quien: _Quien) -> QuerySet[ContratoConContratista]:
    accion = Accion.AUTORIZAR_SUBCONTRATOS
    por_autorizar = ContratoConContratista.objects.filter(estado=EstadoDeContrato.POR_AUTORIZAR)
    consulta = _en(quien.donde_puede(accion, por_autorizar), quien.obra)
    suyo = contratos_con_contratista.donde_es_autor(quien.usuario)
    return _sin_lo_propio(quien, accion, consulta, suyo)


_EN_EL_ALCANCE = Q(renglones__partidas__isnull=False, renglones__partidas__quitada_el__isnull=True)


def _armar_contratos_por_autorizar(consulta, quien: _Quien) -> list[Pendiente]:
    por_autorizar = list(
        consulta.select_related("obra", "contratista", "creado_por", "enviado_por").annotate(
            partidas=Count("renglones__partidas", filter=_EN_EL_ALCANCE),
        )
    )
    montos = contratos_con_contratista.montos(por_autorizar)
    pendientes = []
    for contrato in por_autorizar:
        ve_costos = quien.ve_costos(contrato.obra_id)
        firmas = [Firma("Capturó", _nombre(contrato.creado_por), contrato.creado_en, False)]
        if contrato.enviado_por_id and contrato.enviado_por_id != contrato.creado_por_id:
            firmas.append(Firma("Envió", _nombre(contrato.enviado_por), contrato.enviado_en, False))
        pendientes.append(
            Pendiente(
                obra=contrato.obra,
                folio=contrato.folio,
                que="Contrato por autorizar",
                titulo=contrato.contratista.nombre,
                detalle=contrato.get_tipo_display(),
                cifra=pesos(montos[contrato.pk]) if ve_costos else str(contrato.partidas),
                unidad=""
                if ve_costos
                else _de(contrato.partidas, "partida × lote", "partidas × lote"),
                url=reverse("subcontratos:contrato", args=[contrato.pk]),
                accion="Autorizar",
                firmas=(*firmas, _falta("Autoriza")),
                hecho=None,
                total=None,
                desde=contrato.enviado_en or contrato.creado_en,
            )
        )
    return pendientes


def _cambios_por_autorizar(quien: _Quien) -> QuerySet[CambioAlContrato]:
    accion = Accion.AUTORIZAR_SUBCONTRATOS
    por_autorizar = CambioAlContrato.objects.filter(estado=EstadoDeCambio.POR_AUTORIZAR)
    consulta = _en(
        quien.donde_puede(accion, por_autorizar, "contrato__obra"), quien.obra, "contrato__obra"
    )
    suyo = Q(propuesto_por=quien.usuario.pk)
    return _sin_lo_propio(quien, accion, consulta, suyo, obra="contrato__obra")


def _armar_cambios_por_autorizar(consulta, quien: _Quien) -> list[Pendiente]:
    return [
        Pendiente(
            obra=cambio.contrato.obra,
            folio=cambio.contrato.folio,
            que="Cambio al contrato por autorizar",
            titulo=cambio.contrato.contratista.nombre,
            detalle=f"Cambio {cambio.numero}: {cambio.descripcion}",
            cifra=str(cambio.cuantas),
            unidad=_de(cambio.cuantas, "modificación", "modificaciones"),
            url=f"{reverse('subcontratos:contrato', args=[cambio.contrato_id])}#cambio-{cambio.pk}",
            accion="Revisar cambio",
            firmas=(
                Firma("Propuso", _nombre(cambio.propuesto_por), cambio.propuesto_en, False),
                _falta("Autoriza"),
            ),
            hecho=None,
            total=None,
            desde=cambio.propuesto_en,
        )
        for cambio in consulta.select_related(
            "contrato__obra", "contrato__contratista", "propuesto_por"
        ).annotate(cuantas=Count("modificaciones"))
    ]


# Estimaciones de subcontrato por autorizar.


def _estimaciones_por_autorizar(quien: _Quien) -> QuerySet[EstimacionDeSubcontrato]:
    accion = Accion.AUTORIZAR_SUBCONTRATOS
    por_autorizar = EstimacionDeSubcontrato.objects.filter(estado=EstadoDeEstimacion.POR_AUTORIZAR)
    # Solo donde se abre: la estimación es toda montos y pide además «ver costos».
    que_abre = quien.donde_abre(de_subcontratos.ESTIMACIONES, por_autorizar, "contrato__obra")
    consulta = _en(
        quien.donde_puede(accion, que_abre, "contrato__obra"), quien.obra, "contrato__obra"
    )
    suyo = estimaciones_de_subcontrato.donde_es_autor(quien.usuario)
    return _sin_lo_propio(quien, accion, consulta, suyo, obra="contrato__obra")


def _armar_estimaciones_por_autorizar(consulta, quien: _Quien) -> list[Pendiente]:
    pendientes = []
    for estimacion in consulta.select_related(
        "contrato__obra", "contrato__contratista", "enviada_por"
    ):
        contrato = estimacion.contrato
        pendientes.append(
            Pendiente(
                obra=contrato.obra,
                folio=estimacion.folio,
                que="Estimación de subcontrato por autorizar",
                titulo=contrato.contratista.nombre,
                detalle=f"{contrato.get_tipo_display()} · del {fechas.fecha(estimacion.inicio)} "
                f"al {fechas.fecha(estimacion.fin)}",
                cifra=pesos(estimacion.liquido),
                unidad="líquido",
                url=reverse("subcontratos:estimacion", args=[estimacion.pk]),
                accion="Autorizar",
                firmas=(
                    Firma("Envió", _nombre(estimacion.enviada_por), estimacion.enviada_en, False),
                    _falta("Autoriza"),
                ),
                hecho=None,
                total=None,
                desde=estimacion.enviada_en,
            )
        )
    return pendientes


# Unidades y nombres nuevos por revisar y correcciones de factor por autorizar: del
# administrador.


def _unidades_por_revisar(quien: _Quien) -> QuerySet[UnidadDeCompra]:
    por_revisar = UnidadDeCompra.objects.filter(revisada=False)
    return _en(quien.donde_vale(ADMINISTRAN_UNIDADES, por_revisar), quien.obra)


def _armar_unidades_por_revisar(consulta, quien: _Quien) -> list[Pendiente]:
    alta = CambioDeUnidadDeCompra.objects.filter(unidad=OuterRef("pk")).order_by("cuando", "pk")
    por_revisar = list(
        consulta.select_related("del_catalogo", "obra", "dada_de_alta_por").annotate(
            dada_en=Subquery(alta.values("cuando")[:1])
        )
    )
    suyos = _donde_aplican([(unidad, unidad.obra_id) for unidad in por_revisar])
    pendientes = []
    for unidad in por_revisar:
        insumo = suyos[unidad.pk, unidad.obra_id]
        pendientes.append(
            Pendiente(
                obra=unidad.obra,
                folio="",
                que="Unidad nueva por revisar",
                titulo=str(unidad),
                detalle=f"{unidad.clave} {insumo.descripcion}"
                + ("" if unidad.del_catalogo.revisado else " · Nombre nuevo en el catálogo"),
                cifra=None,
                unidad="",
                url=_pagina_de_unidades(insumo.pk, unidad),
                accion="Revisar",
                firmas=(
                    Firma("Dio de alta", _nombre(unidad.dada_de_alta_por), unidad.dada_en, False),
                    _falta("Revisa"),
                ),
                hecho=None,
                total=None,
                desde=unidad.dada_en,
            )
        )
    return pendientes


def _correcciones_por_autorizar(quien: _Quien) -> QuerySet[CorreccionDeFactor]:
    por_autorizar = CorreccionDeFactor.objects.filter(estado=EstadoDeCorreccion.PENDIENTE)
    return _en(quien.donde_vale(ADMINISTRAN_UNIDADES, por_autorizar), quien.obra)


def _armar_correcciones_por_autorizar(consulta, quien: _Quien) -> list[Pendiente]:
    por_autorizar = list(consulta.select_related("unidad__del_catalogo", "obra", "propuesta_por"))
    suyos = _donde_aplican([(c.unidad, c.obra_id) for c in por_autorizar])
    pendientes = []
    for correccion in por_autorizar:
        unidad = correccion.unidad
        insumo = suyos[unidad.pk, correccion.obra_id]
        pendientes.append(
            Pendiente(
                obra=correccion.obra,
                folio="",
                que="Corrección de factor por autorizar",
                titulo=f"1 {unidad.nombre} de {exacta(unidad.factor)} a "
                f"{exacta(correccion.factor)} {unidad.unidad_de_opus}",
                detalle=f"{unidad.clave} {insumo.descripcion} · {correccion.motivo}",
                cifra=None,
                unidad="",
                url=_pagina_de_unidades(insumo.pk, unidad),
                accion="Autorizar",
                firmas=(
                    Firma(
                        "Propuso", _nombre(correccion.propuesta_por), correccion.propuesta_en, False
                    ),
                    _falta("Autoriza"),
                ),
                hecho=None,
                total=None,
                desde=correccion.propuesta_en,
            )
        )
    return pendientes


def _nombres_por_revisar(quien: _Quien) -> QuerySet[NombreDeUnidad]:
    con_unidad = UnidadDeCompra.objects.filter(del_catalogo=OuterRef("pk"))
    por_revisar = NombreDeUnidad.objects.filter(revisado=False).exclude(Exists(con_unidad))
    desde = "agregado_desde"
    return _en(quien.donde_vale(ADMINISTRAN_UNIDADES, por_revisar, desde), quien.obra, desde)


def _armar_nombres_por_revisar(consulta, quien: _Quien) -> list[Pendiente]:
    catalogo = reverse("almacen:catalogo")
    return [
        Pendiente(
            obra=nombre.agregado_desde,
            folio="",
            que="Nombre nuevo por revisar",
            titulo=nombre.nombre,
            detalle="En el catálogo de unidades, sin unidades de compra",
            cifra=None,
            unidad="",
            url=f"{catalogo}#nombre-{nombre.pk}",
            accion="Revisar",
            firmas=(
                Firma("Agregó", _nombre(nombre.agregado_por), nombre.agregado_en, False),
                _falta("Revisa"),
            ),
            hecho=None,
            total=None,
            desde=nombre.agregado_en,
        )
        for nombre in consulta.select_related("agregado_desde", "agregado_por")
    ]


# Proveedores por validar: los únicos pendientes que no son de ninguna obra.


def _proveedores_por_validar(quien: _Quien) -> QuerySet[Proveedor]:
    if quien.obra is not None or not SUBEN_FACTURAS.en_alguna(quien.usuario):
        return Proveedor.objects.none()
    return proveedores.por_validar()


def _armar_proveedores_por_validar(consulta, quien: _Quien) -> list[Pendiente]:
    """Esperan desde su primer pedido emitido; con la misma espera, por nombre."""
    por_validar = consulta.annotate(primera_emision=Min("pedidos__emitido_en")).order_by(
        "nombre", "pk"
    )
    return [
        Pendiente(
            obra=None,
            folio="",
            que="Proveedor por validar",
            titulo=proveedor.nombre,
            detalle=f"RFC {proveedor.rfc}",
            cifra=None,
            unidad="",
            url=reverse("compras:proveedor", args=[proveedor.pk]),
            accion="Validar",
            firmas=(_falta("Valida"),),
            hecho=None,
            total=None,
            desde=proveedor.primera_emision,
        )
        for proveedor in por_validar
    ]


def _donde_aplican(pares: list[tuple[UnidadDeCompra, int]]) -> dict[tuple[int, int], Insumo]:
    """Por cada (unidad, obra del pendiente): el insumo de su clave cuya página de unidades la
    lista, al que liga el pendiente. El de esa obra si ahí le aplica; si ya no (la obra tomó otra
    unidad de Opus), el de la primera obra, por nombre, donde le aplica; si en ninguna, el de la
    obra. Una sola consulta."""
    claves = {unidad.clave for unidad, _ in pares}
    por_clave: dict[str, list[Insumo]] = defaultdict(list)
    for insumo in (
        Insumo.objects.filter(clave__in=claves)
        .only("pk", "obra_id", "clave", "unidad", "descripcion")
        .order_by("obra__nombre", "obra_id")
    ):
        por_clave[insumo.clave].append(insumo)
    suyos = {}
    for unidad, obra_id in pares:
        de_la_clave = por_clave[unidad.clave]
        aplican = [i for i in de_la_clave if unidades.aplica(unidad, i)]
        en_la_obra = [i for i in de_la_clave if i.obra_id == obra_id]
        suyos[unidad.pk, obra_id] = next(
            (i for i in aplican if i.obra_id == obra_id), (aplican or en_la_obra)[0]
        )
    return suyos


def _pagina_de_unidades(insumo_pk: int, unidad: UnidadDeCompra) -> str:
    return f"{reverse('compras:unidades', args=[insumo_pk])}#unidad-{unidad.pk}"


_FUENTES = (
    _Fuente(_pedidos_por_autorizar, _armar_pedidos_por_autorizar),
    _Fuente(_facturado_de_mas_por_autorizar, _armar_facturado_de_mas),
    _Fuente(_pedidos_por_recibir, _armar_pedidos_por_recibir),
    _Fuente(_traspasos_por_recibir, _armar_traspasos_por_recibir),
    _Fuente(_ajustes_por_autorizar, _armar_ajustes_por_autorizar),
    _Fuente(_conteos_por_autorizar, _armar_conteos_por_autorizar),
    _Fuente(_obras_con_por_pedir, _armar_por_pedir),
    _Fuente(_borradores, _armar_borradores),
    _Fuente(_conteos_en_captura, _armar_conteos_en_captura),
    _Fuente(_obras_con_saldo, _armar_por_pagar),
    _Fuente(_contratos_por_autorizar, _armar_contratos_por_autorizar),
    _Fuente(_cambios_por_autorizar, _armar_cambios_por_autorizar),
    _Fuente(_estimaciones_por_autorizar, _armar_estimaciones_por_autorizar),
    _Fuente(_unidades_por_revisar, _armar_unidades_por_revisar),
    _Fuente(_correcciones_por_autorizar, _armar_correcciones_por_autorizar),
    _Fuente(_nombres_por_revisar, _armar_nombres_por_revisar),
    _Fuente(_proveedores_por_validar, _armar_proveedores_por_validar),
)


# Ayudantes.


def _en(consulta: QuerySet, obra, campo: str = "obra") -> QuerySet:
    return consulta if obra is None else consulta.filter(**{campo: getattr(obra, "pk", obra)})


def _sin_lo_propio(quien: _Quien, accion, consulta: QuerySet, suyo: Q, *, obra: str = "obra"):
    """Nadie autoriza lo que creó, salvo dirección: quita lo del usuario en las obras donde
    `puede(..., autor=usuario)` se lo niega (una pregunta por obra con algo suyo pendiente).
    `suyo` dice de qué filas de `consulta` es autor: el campo de quien lo creó, lo solicitó o lo
    propuso o, donde también lo es quien lo llenó o lo envió (contratos y estimaciones),
    lo que diga su dominio (`donde_es_autor`), el mismo que lo exige al autorizar."""
    usuario = quien.usuario
    propias = set(consulta.filter(suyo).values_list(obra, flat=True))
    vetadas = [o for o in propias if not puede(usuario, accion, o, autor=usuario)]
    if not vetadas:
        return consulta
    return consulta.exclude(suyo & Q(**{f"{obra}__in": vetadas}))


def _falta(papel: str) -> Firma:
    return Firma(papel, TU, None, True)


def _folio_del_pedido(pedido: Pedido) -> str:
    return pedido.folio if pedido.numero else ""


def _nombre(usuario) -> str:
    return usuario.get_full_name() or usuario.get_username()


def _de(n: int, uno: str, varios: str) -> str:
    return uno if n == 1 else varios


def _mayuscula(texto: str) -> str:
    return texto[:1].upper() + texto[1:]


def _resumen(textos: Iterable[str]) -> str:
    """El primero y cuántos más: «Cemento gris y 2 más»."""
    textos = list(textos)
    if len(textos) <= 1:
        return "".join(textos)
    return f"{textos[0]} y {len(textos) - 1} más"


def _lista(textos: list[str], hasta: int = 3) -> str:
    """«R-12, R-14 y Bolsa», o «Bolsa e Indirectos»; con más de `hasta`, «R-12, R-14, R-15 y 2
    más»."""
    if len(textos) <= 1:
        return "".join(textos)
    if len(textos) <= hasta:
        return f"{', '.join(textos[:-1])} {_y(textos[-1])} {textos[-1]}"
    return f"{', '.join(textos[:hasta])} y {len(textos) - hasta} más"


_SONIDO_DE_I = re.compile(r"h?[ií](?![aeiouáéíóú])", re.IGNORECASE)


def _y(siguiente: str) -> str:
    """«e» antes de lo que empieza con el sonido de la «i» («Indirectos», «Hilos», no «Hierro»)."""
    return "e" if _SONIDO_DE_I.match(siguiente) else "y"

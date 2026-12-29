"""Navegación de `base.html`: en qué obra está el usuario y qué puede abrir en ella.

La arma la etiqueta `{% navegacion %}` (`config.templatetags.navegacion`) al pintar la plantilla
base, con el contexto de la vista. La obra del menú, en este orden:

1. la `obra` que la vista puso en su contexto, si el usuario la ve;
2. la de la ruta: `obra_pk`, o el registro de su `pk` (`_REGISTROS`, respaldo de las vistas que
   aún no ponen su obra);
3. la última que el usuario abrió en esta sesión;
4. si solo ve una, esa.

La que sale de la vista o de la ruta queda en la sesión, para las pantallas que no son de una obra.

El menú es una tabla (`MENU_DE_LA_OBRA` y `MENU_GENERAL`): cada liga le pregunta a la familia de
su pantalla, en el module de acceso de su app (`obras.familias`), lo mismo que le pregunta la
pantalla; aquí no se componen reglas de entrada. Las de General salen si el usuario abre su
familia en alguna obra. «Todas mis obras» y Administración preguntan su permiso directo. Los
atajos de la navegación inferior apuntan a la liga por su ruta y eligen, por un permiso de rol
(`ATAJOS`, con `tiene`), entre las ligas que el menú ya filtró; los de respaldo se saltan los
grupos de `SIN_ATAJO_DE_RESPALDO`. Las pantallas que apaga el interruptor «Cobro al cliente»
(`config.interruptores`) no tienen liga.

Una fila puede dar una liga por registro de la obra (`Fila.de_cada`): «Ver presupuesto» va
directo al visor si la obra trae un solo presupuesto vigente y, con varios, es un submenú
(`Ir.sub`) con uno por presupuesto, el único tercer nivel del menú (#542).

La liga actual es la que lista la ruta de la pantalla en su `tambien`: las pantallas de sus
registros, la que nombran sus migas, directo o por el registro del que cuelgan (spec #819). Gana
aunque la URL de otra liga contenga a la pantalla («Generar de nuevo» marca «Suministros», no
«Programa semanal»). Si ninguna la lista, la de la URL más larga que la contiene. El conteo,
«Agregar al conteo» y el lote del presupuesto no van en ninguna: su liga depende del registro.
La guarda es `config/tests/test_el_menu_sigue_las_ligas.py`.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal

from django.urls import reverse

from almacen import acceso as del_almacen
from almacen.models import Conteo, Salida, Traspaso
from avance import acceso as del_avance
from cobro import pantallas as de_cobro
from cobro.models import ConceptoDelContrato, Contrato, EstimacionAlCliente
from compras import acceso as de_compras
from compras import bandeja as bandeja_de_facturas
from compras.models import CompraPrevia, Cotizacion, Pedido, Recepcion, Requisicion
from config import interruptores, pendientes
from cuentas.acciones import Accion
from cuentas.permisos import filtrar, puede, tiene
from nomina import acceso as de_nomina
from obras import avisos
from obras.models import Obra
from pagos import acceso as de_pagos
from pagos import bolsa_de_indirectos
from presupuesto import acceso as del_presupuesto
from presupuesto import tipo_de_presupuesto, vigente
from presupuesto.models import Lote, PartidaDeControl, Presupuesto
from programa import pantallas as del_programa
from reportes import acceso as de_reportes
from subcontratos import pantallas as de_subcontratos
from subcontratos.models import (
    CambioAlContrato,
    ContratoConContratista,
    DeduccionDeLaEstimacion,
    DevolucionDeRetencion,
    EstimacionDeSubcontrato,
)

_EN_SESION = "obra_actual"

# Pantallas sin `obra_pk` en la ruta: el registro de su `pk` dice de qué obra son. Un traspaso
# es de dos almacenes: su pantalla pone en `obra` la de la lista de donde se viene (`?obra=`), que
# gana a este respaldo; sin ella, va primero el destino y después el origen, la primera obra que el
# usuario puede ver.
_REGISTROS = {
    **dict.fromkeys(
        ["compras:requisicion", "compras:agregar", "compras:enviar"], (Requisicion, ["obra"])
    ),
    "compras:cotizacion": (Cotizacion, ["obra"]),
    "compras:compra_previa": (CompraPrevia, ["obra"]),
    **dict.fromkeys(
        ["compras:pedido", "compras:pagos_del_pedido", "compras:recibir"], (Pedido, ["obra"])
    ),
    "compras:recepcion": (Recepcion, ["pedido__obra"]),
    "almacen:salida": (Salida, ["insumo__obra"]),
    "almacen:traspaso": (Traspaso, ["destino__ligas__obra", "origen__ligas__obra"]),
    "almacen:recibir_traspaso": (Traspaso, ["destino__ligas__obra"]),
    "almacen:conteo": (Conteo, ["obra", "almacen__ligas__obra"]),
    **dict.fromkeys(
        [
            "presupuesto:presupuesto",
            "presupuesto:lotificacion",
            "presupuesto:partidas",
            "presupuesto:viviendas",
            "presupuesto:renglon",
            "presupuesto:explosion",
            "avance:presupuesto",
            "avance:lote",
            "avance:posiciones",
            "avance:saldo_del_presupuesto",
            "avance:saldo_del_lote",
            "programa:presupuesto",
            "programa:lote",
            "programa:en_masa",
            "programa:cumplimiento_del_presupuesto",
            "programa:cumplimiento_del_lote",
            "programa:sugerencia",
            "programa:sugerencia_del_lote",
        ],
        (Presupuesto, ["obra"]),
    ),
    "presupuesto:lote": (Lote, ["renglon__presupuesto__obra"]),
    **dict.fromkeys(
        ["avance:partida", "avance:posicion"], (PartidaDeControl, ["presupuesto__obra"])
    ),
    **dict.fromkeys(["obras:obra", "obras:editar", "obras:ficha"], (Obra, ["pk"])),
    **dict.fromkeys(
        [
            "cobro:contrato",
            "cobro:editar",
            "cobro:lotes",
            "cobro:convenio",
            "cobro:firmantes",
            "cobro:catalogo",
            "cobro:unidades",
            "cobro:estimaciones",
        ],
        (Contrato, ["obra"]),
    ),
    "cobro:concepto": (ConceptoDelContrato, ["contrato__obra"]),
    **dict.fromkeys(
        ["programa:entregas", "programa:entrega_del_lote", "programa:leyenda"],
        (Contrato, ["obra"]),
    ),
    **dict.fromkeys(
        [
            "subcontratos:contrato",
            "subcontratos:datos",
            "subcontratos:empresa",
            "subcontratos:alcance",
            "subcontratos:renglon",
            "subcontratos:anticipos",
            "subcontratos:quitar_anticipo",
            "subcontratos:enviar",
            "subcontratos:autorizar",
            "subcontratos:rechazar",
            "subcontratos:estimaciones",
            "subcontratos:borrador",
            "subcontratos:periodo_del_borrador",
            "subcontratos:amortizacion_del_borrador",
            "subcontratos:retencion_del_borrador",
            "subcontratos:deducciones_del_borrador",
            "subcontratos:devoluciones_del_borrador",
            "subcontratos:enviar_estimacion",
            "subcontratos:pagos",
        ],
        (ContratoConContratista, ["obra"]),
    ),
    **dict.fromkeys(
        ["subcontratos:autorizar_cambio", "subcontratos:rechazar_cambio"],
        (CambioAlContrato, ["contrato__obra"]),
    ),
    **dict.fromkeys(
        [
            "subcontratos:estimacion",
            "subcontratos:autorizar_estimacion",
            "subcontratos:rechazar_estimacion",
        ],
        (EstimacionDeSubcontrato, ["contrato__obra"]),
    ),
    "subcontratos:quitar_deduccion": (DeduccionDeLaEstimacion, ["estimacion__contrato__obra"]),
    "subcontratos:quitar_devolucion": (DevolucionDeRetencion, ["estimacion__contrato__obra"]),
    **dict.fromkeys(
        [
            "cobro:estimacion",
            "cobro:borrador",
            "cobro:a_mano",
            "cobro:fotos",
            "cobro:caratula",
            "cobro:cancelar",
        ],
        (EstimacionAlCliente, ["contrato__obra"]),
    ),
}


@dataclass
class Ir:
    texto: str
    url: str
    actual: bool = False
    cuenta: int = 0
    cuenta_de: str = ""  # qué cuenta, para los lectores de pantalla: «sin leer», «por atender»
    icono: str = ""  # el de la navegación inferior (templates/_icono.html)
    corto: str = ""  # el texto en la navegación inferior, si el completo no cabe
    exacta: bool = False  # solo es la actual en su propia ruta, no en las de debajo
    ruta: str = ""  # el nombre de su ruta («compras:pedidos»): por él la eligen los atajos
    # Su submenú: con él no lleva `url` y el menú la pinta plegable, con estas ligas dentro.
    sub: list["Ir"] = field(default_factory=list)
    # Rutas de pantallas que también son suyas aunque su URL no cuelgue de la de la liga: en ellas
    # es la actual, aunque la URL de otra liga las contenga.
    tambien: tuple[str, ...] = ()

    @property
    def abierta(self) -> bool:
        """Su submenú lleva la pantalla actual: el menú lo muestra desplegado."""
        return any(ir.actual for ir in self.sub)


@dataclass
class Grupo:
    titulo: str
    ligas: list[Ir] = field(default_factory=list)
    encabeza_la_obra: bool = False  # lleva arriba el nombre de la obra actual
    icono: str = ""  # el del grupo en el menú (templates/_icono.html)

    @property
    def destinos(self) -> list[Ir]:
        """Sus ligas que llevan a una pantalla, en su orden: de la que tiene submenú, las de él."""
        return [destino for ir in self.ligas for destino in (ir.sub or [ir])]

    @property
    def actual(self) -> bool:
        """Lleva la pantalla actual: el menú lo muestra desplegado."""
        return any(ir.actual for ir in self.destinos)


@dataclass(frozen=True)
class Fila:
    """Una liga del menú de la obra: su grupo, cómo se ve, su ruta y la pregunta `abre` de su
    familia (la misma que le hace la pantalla).

    Con `de_cada`, la ruta no es de la obra sino de un registro suyo, y `de_cada(obra)` da el
    nombre y el pk de cada uno, en el orden en que se muestran: con uno solo la liga va directo a
    él; con varios, la liga es un submenú con una por registro; sin ninguno, no sale."""

    grupo: str
    texto: str
    icono: str
    ruta: str
    abre: Callable[[object, Obra], bool]
    corto: str = field(default="", kw_only=True)  # el texto en la navegación inferior
    de_cada: Callable[[Obra], list[tuple[str, int]]] | None = field(default=None, kw_only=True)
    # Rutas de las pantallas de sus registros y de las que siguen a la de la liga sin colgar de su
    # URL (el segundo paso de publicar, «Antes de enviar»): en ellas la liga sale como la actual.
    # Una pantalla de un registro va en la fila cuya liga nombran sus migas; una ruta, en una sola,
    # y nunca la de otra liga: `tambien` gana a la dirección y le quitaría la marca a esa lista.
    tambien: tuple[str, ...] = field(default=(), kw_only=True)

    def liga(self, obra) -> Ir | None:
        """Su liga en la obra; None si es de una por registro y la obra no tiene ninguno."""
        de_la_fila = {
            "icono": self.icono,
            "corto": self.corto,
            "ruta": self.ruta,
            "tambien": self.tambien,
        }
        if self.de_cada is None:
            return Ir(self.texto, reverse(self.ruta, args=[obra.pk]), **de_la_fila)
        ligas = [Ir(nombre, reverse(self.ruta, args=[pk])) for nombre, pk in self.de_cada(obra)]
        if not ligas:
            return None
        if len(ligas) == 1:
            return Ir(self.texto, ligas[0].url, **de_la_fila)
        return Ir(self.texto, "", sub=ligas, **de_la_fila)


@dataclass(frozen=True)
class LigaGeneral:
    """Una liga de «General»: sale si el usuario abre su familia en alguna obra, con la cuenta de
    lo que le espera ahí si la lleva (`cuenta(usuario)`: la de lo que él ve)."""

    texto: str
    ruta: str
    abre_en_alguna: Callable[[object], bool]
    cuenta: Callable[[object], int] | None = field(default=None, kw_only=True)
    cuenta_de: str = field(default="", kw_only=True)  # qué cuenta, para los lectores de pantalla
    # Como en `Fila`: las pantallas de registros cuyas migas la nombran (los pagos de un pedido,
    # que vuelven a Pagos).
    tambien: tuple[str, ...] = field(default=(), kw_only=True)


def _presupuestos_vigentes(obra) -> list[tuple[str, int]]:
    """El nombre y el pk de cada presupuesto vigente de la obra, la vivienda primero."""
    return [(p.nombre, p.pk) for p in vigente.lista_de_presupuestos(obra).en_orden]


# Los grupos del menú de la obra, en su orden, con su ícono (templates/_icono.html).
GRUPOS_DE_LA_OBRA = {
    "Presupuesto": "presupuesto",
    "Compras": "bolsa",
    "Almacén": "almacen",
    "Lotificación": "lotes",
    "Avance": "avance",
    "Programa": "programa",
    "Cobro al cliente": "cobro",
    "Contratos": "contrato",
    "Mano de obra": "personas",
    "Reportes": "reporte",
}

# Los grupos que los atajos de respaldo de la navegación inferior se saltan: lo que se consulta
# de vez en cuando, no a diario (#542).
SIN_ATAJO_DE_RESPALDO = {"Presupuesto"}

# El menú de la obra, en su orden. Una pantalla nueva con liga: su familia en el module de acceso
# de su app y una fila aquí. La prueba genérica (`config/tests/test_la_navegacion_ofrece_lo_que_
# abre.py`) vigila que cada fila pregunte lo mismo que su pantalla.
MENU_DE_LA_OBRA = (
    Fila(
        "Presupuesto",
        "Ver presupuesto",
        "presupuesto",
        "presupuesto:presupuesto",
        del_presupuesto.PRESUPUESTOS.abre,
        de_cada=_presupuestos_vigentes,
    ),
    Fila(
        "Presupuesto",
        "Explosión de insumos",
        "suministros",
        "presupuesto:explosion_de_la_obra",
        del_presupuesto.PARTIDAS.abre,
        corto="Insumos",
    ),
    Fila(
        "Presupuesto",
        "Publicar versión",
        "presupuesto",
        "presupuesto:subir",
        del_presupuesto.PUBLICACION.abre,
        tambien=("presupuesto:revisar",),
    ),
    Fila(
        "Compras",
        "Requisiciones",
        "requisicion",
        "compras:requisiciones",
        de_compras.REQUISICIONES.abre,
        corto="Requis.",
        tambien=(
            "compras:requisicion",
            "compras:agregar",
            "compras:agregar_por_insumo",
            "compras:enviar",  # «Antes de enviar», tras el POST que pide motivo
        ),
    ),
    Fila(
        "Compras",
        "Bolsa de la obra",
        "bolsa",
        "compras:bolsa",
        de_compras.BOLSA.abre,
        corto="Bolsa",
    ),
    Fila(
        "Compras",
        "Cotizaciones",
        "cotizar",
        "compras:cotizaciones",
        de_compras.PEDIDOS.abre,
        corto="Cotiz.",
        tambien=(
            "compras:cotizacion",
            "compras:comparativo_de_insumo",
            "compras:comparativo_de_articulo",
        ),
    ),
    Fila(
        "Compras",
        "Pedidos",
        "pedido",
        "compras:pedidos",
        de_compras.PEDIDOS.abre,
        tambien=("compras:pedido",),
    ),
    Fila(
        "Compras",
        "Compras previas",
        "pedido",
        "compras:previas",
        de_compras.COMPRAS_PREVIAS.abre,
        corto="Previas",
        tambien=("compras:compra_previa",),
    ),
    Fila(
        "Compras",
        "Cuadre de los pedidos",
        "pago",
        "compras:cuadre",
        de_compras.CUADRE.abre,
        corto="Cuadre",
    ),
    Fila(
        "Almacén",
        "Recepciones",
        "recibir",
        "compras:recepciones",
        del_almacen.ALMACEN.abre,
        corto="Recibir",
        tambien=(
            "compras:recibir",
            "compras:recepcion",
            "compras:devolver",
            "compras:entregas_directas",
        ),
    ),
    Fila("Almacén", "Existencias", "almacen", "almacen:existencias", del_almacen.ALMACEN.abre),
    Fila(
        "Almacén",
        "Salidas",
        "salida",
        "almacen:salidas",
        del_almacen.ALMACEN.abre,
        tambien=("almacen:salida",),
    ),
    Fila(
        "Almacén",
        "Traspasos",
        "traspaso",
        "almacen:traspasos",
        del_almacen.ALMACEN.abre,
        tambien=("almacen:traspaso", "almacen:recibir_traspaso"),
    ),
    Fila(
        "Almacén",
        "Ajustes y conteos",
        "ajuste",
        "almacen:ajustes",
        del_almacen.AJUSTES.abre,
        corto="Ajustes",
        tambien=("almacen:solicitar_ajuste",),
    ),
    Fila("Lotificación", "Lotes", "lotes", "presupuesto:lotes", del_presupuesto.LOTES.abre),
    Fila(
        "Avance",
        "Avance",
        "avance",
        "avance:obra",
        del_avance.AVANCE.abre,
        tambien=(
            "avance:presupuesto",
            "avance:lote",
            "avance:partida",
            "avance:posicion",
            "avance:posiciones",
            "avance:saldo_del_presupuesto",
            "avance:saldo_del_lote",
        ),
    ),
    Fila(
        "Programa",
        "Programa semanal",
        "programa",
        "programa:obra",
        del_programa.PROGRAMA.abre,
        corto="Programa",
        tambien=("programa:presupuesto", "programa:lote", "programa:en_masa"),
    ),
    Fila(
        "Programa",
        "Cumplimiento semanal",
        "avance",
        "programa:cumplimiento",
        del_programa.PROGRAMA.abre,
        corto="Cumplimiento",
        tambien=("programa:cumplimiento_del_presupuesto", "programa:cumplimiento_del_lote"),
    ),
    Fila(
        "Programa",
        "Suministros",
        "suministros",
        "programa:suministros",
        del_programa.PROGRAMA.abre,
        # «Generar de nuevo»: su dirección cuelga de la de «Programa semanal».
        tambien=("programa:generar_propuesta",),
    ),
    Fila(
        "Programa",
        "Programa de entregas",
        "contrato",
        "programa:entregas_de_la_obra",
        del_programa.ENTREGAS.abre,
        corto="Entregas",
        tambien=("programa:entregas", "programa:entrega_del_lote", "programa:leyenda"),
    ),
    Fila(
        "Cobro al cliente",
        "Contratos",
        "contrato",
        "cobro:contratos",
        de_cobro.CONTRATOS.abre,
        tambien=(
            "cobro:contrato",
            "cobro:editar",
            "cobro:lotes",
            "cobro:convenio",
            "cobro:catalogo",
            "cobro:unidades",
            "cobro:concepto",
            "cobro:estimaciones",
            "cobro:estimacion",
            "cobro:cancelar",
            "cobro:borrador",
            "cobro:a_mano",
            "cobro:fotos",
            "cobro:caratula",
        ),
    ),
    Fila(
        # «Contratistas» es el catálogo, en Administración.
        "Contratos",
        "Contratos",
        "contrato",
        "subcontratos:contratos",
        de_subcontratos.CONTRATOS.abre,
        tambien=(
            "subcontratos:contrato",
            "subcontratos:datos",
            "subcontratos:empresa",
            "subcontratos:alcance",
            "subcontratos:renglon",
            "subcontratos:estimaciones",
            "subcontratos:borrador",
            "subcontratos:estimacion",
            "subcontratos:pagos",
        ),
    ),
    Fila(
        "Mano de obra",
        "Nómina semanal",
        "pago",
        "nomina:semanal",
        de_nomina.NOMINA.abre,
        corto="Nómina",
        tambien=("nomina:previa",),
    ),
    Fila(
        "Mano de obra",
        "Cuotas de mano de obra",
        "pago",
        "nomina:cuotas",
        de_nomina.NOMINA.abre,
        corto="Cuotas",
    ),
    Fila(
        "Mano de obra",
        "Pagado contra ganado",
        "avance",
        "nomina:comparacion",
        de_nomina.COMPARACION.abre,
        corto="Ganado",
    ),
    Fila(
        "Reportes",
        "Reporte de costo",
        "reporte",
        "reportes:obra",
        de_reportes.REPORTE_DE_COSTO.abre,
        corto="Costo",
    ),
    Fila(
        "Reportes",
        "Reporte de la bolsa",
        "reporte",
        "reportes:bolsa",
        de_reportes.REPORTE_DE_LA_BOLSA.abre,
        corto="Rep. bolsa",
    ),
    Fila(
        "Reportes",
        "Bolsa de indirectos",
        "reporte",
        "reportes:indirectos",
        de_reportes.REPORTE_DE_COSTO.abre,
        corto="Indirectos",
    ),
    Fila(
        "Reportes",
        "Ahorro de compra",
        "reporte",
        "reportes:ahorro",
        de_reportes.AHORRO_DE_COMPRA.abre,
        corto="Ahorro",
    ),
)

# Los firmantes de un contrato: sus migas llevan a «Firmantes» de Administración, no a «Contratos».
TAMBIEN_DE_FIRMANTES = ("cobro:firmantes",)
# La firma de autorización de una obra: sus migas llevan a «Firmas de autorización».
TAMBIEN_DE_FIRMAS_DE_AUTORIZACION = ("compras:firma_de_autorizacion",)

MENU_GENERAL = (
    LigaGeneral("Proveedores", "compras:proveedores", de_compras.PROVEEDORES.abre_en_alguna),
    LigaGeneral(
        "Facturas",
        "compras:facturas",
        de_compras.FACTURAS.abre_en_alguna,
        cuenta=bandeja_de_facturas.por_ligar,
        cuenta_de="por ligar",
        # El envío de ligar de la barra de «Pedidos por facturar»: su rechazo pinta la pestaña sin
        # redirigir, en la dirección de la acción, que cuelga del pedido y no de la bandeja.
        tambien=("compras:ligar_facturas",),
    ),
    LigaGeneral(
        "Catálogo de unidades",
        "almacen:catalogo",
        del_almacen.CATALOGO_DE_UNIDADES.abre_en_alguna,
    ),
    LigaGeneral("Maistros mayores", "nomina:maistros", de_nomina.MAISTROS.abre_en_alguna),
    LigaGeneral(
        "Pagos",
        "pagos:lo_por_pagar",
        de_pagos.PAGOS.abre_en_alguna,
        tambien=("compras:pagos_del_pedido", "pagos:registrar_pago"),
    ),
    LigaGeneral(
        "Por pagar a contratistas",
        "reportes:por_pagar",
        de_reportes.POR_PAGAR_A_CONTRATISTAS.abre_en_alguna,
    ),
)

# Los atajos de la navegación inferior dentro de una obra: lo que cada rol hace a diario, por la
# ruta de su liga y en el orden en que se pregunta; sin coincidencias, los primeros módulos que
# puede abrir. Solo se elige entre las ligas que el menú ya filtró.
ATAJOS = (
    (Accion.EDITAR_ALMACEN, ("compras:recepciones", "almacen:salidas")),
    (Accion.EDITAR_REQUISICIONES, ("compras:requisiciones", "compras:bolsa")),
    (Accion.EDITAR_PEDIDOS, ("compras:cotizaciones", "compras:pedidos")),
    (Accion.AUTORIZAR_PEDIDOS, ("compras:pedidos",)),
    (Accion.AUTORIZAR_AJUSTES, ("almacen:ajustes",)),
    (Accion.CAPTURAR_AVANCE, ("avance:obra",)),
    (Accion.CAPTURAR_NOMINA, ("nomina:semanal",)),
)


def contexto(request, obra_de_la_vista=None) -> dict:
    """Las variables `nav_*` de la pantalla; `obra_de_la_vista` es la `obra` de su contexto, si la
    hay."""
    usuario = getattr(request, "user", None)
    if usuario is None or not usuario.is_authenticated:
        return {}
    ruta = request.path
    obra = _obra_actual(request, usuario, obra_de_la_vista)
    por_atender = pendientes.contar(usuario)

    # Pendientes y Avisos van arriba, fuera de los grupos: son de todas las obras.
    general = Grupo(
        "",
        [
            Ir(
                "Pendientes",
                reverse("inicio"),
                cuenta=por_atender,
                cuenta_de="por atender",
                icono="pendientes",
            ),
            Ir(
                "Avisos",
                reverse("obras:avisos"),
                cuenta=avisos.sin_leer(usuario),
                cuenta_de="sin leer",
                icono="avisos",
            ),
        ],
    )
    grupos = [general]
    de_la_obra = _modulos(usuario, obra) if obra else []
    if obra:
        grupos += de_la_obra or [Grupo("")]
        grupos[1].encabeza_la_obra = True

    otros = Grupo("General", icono="general")
    varias_obras = filtrar(usuario, Accion.VER_OBRA, Obra.objects.all(), "pk").count() > 1
    if varias_obras:
        otros.ligas.append(Ir("Todas mis obras", reverse("obras:lista"), exacta=True))
    for liga in MENU_GENERAL:
        if liga.abre_en_alguna(usuario):
            otros.ligas.append(
                Ir(
                    liga.texto,
                    reverse(liga.ruta),
                    ruta=liga.ruta,
                    cuenta=liga.cuenta(usuario) if liga.cuenta else 0,
                    cuenta_de=liga.cuenta_de,
                    tambien=liga.tambien,
                )
            )
    if otros.ligas:
        grupos.append(otros)

    administracion = Grupo("Administración", icono="ajuste")
    if puede(usuario, Accion.ADMINISTRAR_OBRAS):
        administracion.ligas += [
            Ir("Obras", reverse("obras:lista"), exacta=True),
            Ir("Almacenes", reverse("almacen:almacenes")),
        ]
    if puede(usuario, Accion.ADMINISTRAR_EMPRESAS):
        administracion.ligas.append(Ir("Empresas", reverse("compras:empresas")))
    if puede(usuario, Accion.ADMINISTRAR_OBRAS):
        administracion.ligas.append(
            Ir(
                "Firmas de autorización",
                reverse("compras:firmas_de_autorizacion"),
                tambien=TAMBIEN_DE_FIRMAS_DE_AUTORIZACION,
            )
        )
    if puede(usuario, Accion.ADMINISTRAR_FIRMANTES) and not interruptores.apagada(
        "cobro:todos_los_firmantes"
    ):
        administracion.ligas.append(
            Ir("Firmantes", reverse("cobro:todos_los_firmantes"), tambien=TAMBIEN_DE_FIRMANTES)
        )
    if puede(usuario, Accion.ADMINISTRAR_USUARIOS):
        administracion.ligas += [
            Ir("Usuarios", reverse("cuentas:usuarios")),
            Ir("Roles por usuario", reverse("obras:roles")),
            Ir("Roles y permisos", reverse("cuentas:roles")),
            Ir("Contratistas", reverse("cuentas:contratistas")),
            Ir("Historial de cambios", reverse("cuentas:historial")),
        ]
    if administracion.ligas:
        grupos.append(administracion)

    # La liga actual es la que tiene esta ruta entre las suyas (`tambien`), aunque la URL de otra
    # la contenga; si ninguna, la de la URL más larga que contiene a esta pantalla.
    ligas = [ir for grupo in grupos for ir in grupo.destinos]
    resuelta = getattr(request, "resolver_match", None)
    vista = resuelta.view_name if resuelta is not None else None
    candidatas = [
        ir
        for ir in ligas
        if ir.url == ruta or (not ir.exacta and ir.url != "/" and ruta.startswith(ir.url))
    ]
    if propia := next((ir for ir in ligas if vista in ir.tambien), None):
        propia.actual = True
    elif candidatas:
        max(candidatas, key=lambda ir: len(ir.url)).actual = True
    en_obra = obra is not None and ruta == reverse("obras:obra", args=[obra.pk])
    lista = vigente.lista_de_presupuestos(obra) if en_obra else None
    return {
        "nav_obra": obra,
        # Quien ve más de una cambia de obra desde su nombre en la barra del celular.
        "nav_varias_obras": varias_obras,
        "nav_modulos": de_la_obra,
        "nav_atajos": _atajos(usuario, obra, de_la_obra) if obra else [],
        # La casa de la obra muestra sus pendientes y sus presupuestos; `obras` no conoce los
        # módulos de arriba.
        "nav_pendientes_obra": pendientes.de_la_obra(usuario, obra) if en_obra else [],
        "nav_presupuestos_obra": _presupuestos(usuario, obra, lista) if en_obra else [],
        "nav_comparten_obra": (
            tipo_de_presupuesto.COMPARTEN if en_obra and lista.con_los_dos_tipos else ""
        ),
        "nav_indirectos_obra": _indirectos(usuario, obra) if en_obra else None,
        "nav_grupos": grupos,
        "nav_por_atender": por_atender,
        "nav_en_inicio": ruta == reverse("inicio"),
        "nav_en_obra": en_obra,
        "nav_en_avisos": ruta.startswith(reverse("obras:avisos")),
    }


def _modulos(usuario, obra) -> list[Grupo]:
    """Las ligas de la obra que el usuario abre, por grupo. Cada familia se pregunta una vez."""
    abre = {}
    grupos = {titulo: Grupo(titulo, icono=icono) for titulo, icono in GRUPOS_DE_LA_OBRA.items()}
    for fila in MENU_DE_LA_OBRA:
        if interruptores.apagada(fila.ruta):
            continue
        if fila.abre not in abre:
            abre[fila.abre] = fila.abre(usuario, obra)
        if abre[fila.abre] and (ir := fila.liga(obra)) is not None:
            grupos[fila.grupo].ligas.append(ir)
    return [grupo for grupo in grupos.values() if grupo.ligas]


def _presupuestos(usuario, obra, lista: vigente.ListaDePresupuestos) -> list[Grupo]:
    """Los presupuestos vigentes de la obra, un grupo del menú por tipo (`lista.agrupados`; el
    `Grupo` de aquí es el de las ligas, no el de `presupuesto.agrupar`): cada uno
    con la liga a su visor si el usuario lo abre; si no, solo su nombre (`url` vacía)."""
    abre = del_presupuesto.PRESUPUESTOS.abre(usuario, obra)
    return [
        Grupo(
            grupo.etiqueta,
            [
                Ir(p.nombre, reverse("presupuesto:presupuesto", args=[p.pk]) if abre else "")
                for p in grupo.filas
            ],
        )
        for grupo in lista.agrupados
    ]


@dataclass(frozen=True)
class Indirectos:
    """Lo que la casa de la obra dice de su bolsa de indirectos: el % y el total."""

    porcentaje: Decimal
    total: Decimal


def _indirectos(usuario, obra) -> Indirectos | None:
    """El % de indirectos de la obra y el total de su bolsa (`pagos.bolsa_de_indirectos`), para la
    casa de la obra: a quien ve costos en ella, como el umbral de autorización; a los demás, None.
    `obras` no conoce el presupuesto: se los da la navegación, como sus presupuestos."""
    if not puede(usuario, Accion.VER_COSTOS, obra):
        return None
    return Indirectos(obra.porcentaje_de_indirectos, bolsa_de_indirectos.total(obra))


def _atajos(usuario, obra, modulos: list[Grupo]) -> list[Ir]:
    # Una liga con submenú no lleva a ninguna pantalla: no es atajo.
    con_pantalla = [(grupo, ir) for grupo in modulos for ir in grupo.ligas if ir.url]
    por_ruta = {ir.ruta: ir for _, ir in con_pantalla}
    elegidos: list[Ir] = []
    for accion, rutas in ATAJOS:
        if tiene(usuario, accion, obra):
            elegidos += [por_ruta[r] for r in rutas if r in por_ruta]
    elegidos += [ir for grupo, ir in con_pantalla if grupo.titulo not in SIN_ATAJO_DE_RESPALDO]
    unicos = list(dict.fromkeys(id(ir) for ir in elegidos))
    por_id = {id(ir): ir for ir in elegidos}
    return [por_id[i] for i in unicos[:2]]


def _obra_actual(request, usuario, obra_de_la_vista) -> Obra | None:
    visibles = filtrar(usuario, Accion.VER_OBRA, Obra.objects.all(), "pk")
    obra = None
    if isinstance(obra_de_la_vista, Obra):
        obra = visibles.filter(pk=obra_de_la_vista.pk).first()
    if obra is None:
        obra = _obra_de_la_ruta(request, visibles)
    if obra is not None:
        if request.session.get(_EN_SESION) != obra.pk:
            request.session[_EN_SESION] = obra.pk
        return obra
    recordada = request.session.get(_EN_SESION)
    if recordada and (obra := visibles.filter(pk=recordada).first()):
        return obra
    unicas = list(visibles[:2])
    return unicas[0] if len(unicas) == 1 else None


def _obra_de_la_ruta(request, visibles) -> Obra | None:
    resuelta = getattr(request, "resolver_match", None)
    if resuelta is None:
        return None
    if obra_pk := resuelta.kwargs.get("obra_pk"):
        return visibles.filter(pk=obra_pk).first()
    registro = _REGISTROS.get(resuelta.view_name)
    pk = resuelta.kwargs.get("pk")
    if registro is None or pk is None:
        return None
    modelo, rutas = registro
    for ruta in rutas:
        # Una ruta puede dar varias obras (las del almacén): la primera que ve.
        suyas = modelo.objects.filter(pk=pk).order_by().values(ruta)
        if obra := visibles.filter(pk__in=suyas).first():
            return obra
    return None

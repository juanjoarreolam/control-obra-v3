"""Catálogo de acciones: lo único que se le pregunta a `cuentas.permisos.puede`.

Hay tres clases de acción (ADR 0002):

- **Del administrador**: facultades sobre la app. Las da `Usuario.es_administrador`, no un rol, y
  no dependen de la obra.
- **Implícitas**: `VER_OBRA` la tiene quien tenga cualquier rol en la obra.
- **De rol**: las que el administrador reparte entre los roles (`ACCIONES_DE_ROL`). Siempre se
  preguntan sobre una obra.

Para declarar una acción nueva: agrégala aquí con su etiqueta (lo que verá el administrador en el
editor de roles), y si va en la matriz por defecto, una migración de datos que la agregue a los
roles de serie (ver `cuentas/migrations/0003_roles_de_serie.py`). Si es de rol, dale su grupo en
`GRUPOS_DE_PERMISOS` (la app no arranca si queda sin grupo). Si es una autorización,
agrégala también a `AUTORIZACIONES`.
"""

import dataclasses
from dataclasses import dataclass

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import models


class Accion(models.TextChoices):
    # Del administrador.
    ADMINISTRAR_USUARIOS = (
        "usuarios.administrar",
        "Dar de alta usuarios, contratistas y roles, asignar roles y restablecer contraseñas",
    )
    ADMINISTRAR_OBRAS = "obras.administrar", "Dar de alta y editar obras"
    ADMINISTRAR_EMPRESAS = "empresas.administrar", "Dar de alta y editar empresas"
    PUBLICAR_PRESUPUESTOS = (
        "presupuestos.publicar",
        "Publicar versiones de presupuesto y elegir su nivel de lotificación",
    )
    ADMINISTRAR_FIRMANTES = (
        "firmantes.administrar",
        "Dar de alta y cambiar los firmantes de los contratos y sus imágenes de firma",
    )
    ADMINISTRAR_UNIDADES = (
        "unidades.administrar",
        "Autorizar, rechazar y corregir directo el factor de las unidades de compra, revisar las "
        "unidades y los nombres nuevos y renombrar o borrar nombres del catálogo de unidades",
    )
    SUBIR_FACTURAS = (
        "facturas.subir",
        "Subir facturas, validar proveedores y manejar el token del script",
    )

    # Implícita: cualquier rol en la obra.
    VER_OBRA = "obra.ver", "Ver la obra"

    # De rol: ficha de la obra.
    EDITAR_FICHA = "ficha.editar", "Editar la ficha de la obra"

    # De rol: el % de indirectos de la obra (spec #36), en la casa de la obra.
    FIJAR_INDIRECTOS = "indirectos.fijar", "Fijar el % de indirectos"

    # De rol: montos.
    VER_COSTOS = "costos.ver", "Ver costos e importes"
    VER_PRECIO_DE_VENTA = "precio_de_venta.ver", "Ver precio de venta"

    # De rol: presupuestos, lotificación y partidas de control.
    VER_PRESUPUESTOS = (
        "presupuestos.ver",
        "Ver presupuestos, lotes, partidas de control y su avance",
    )
    EDITAR_PRESUPUESTOS = "presupuestos.editar", "Elegir partidas de control"
    EDITAR_LOTES = (
        "lotes.editar",
        "Completar la ficha de los lotes, dar de alta manzanas y etapas y capturar el saldo "
        "inicial de avance",
    )

    # De rol: avance.
    CAPTURAR_AVANCE = "avance.capturar", "Capturar avance"

    # De rol: contratos con el cliente y estimaciones al cliente.
    VER_ESTIMACIONES_AL_CLIENTE = (
        "estimaciones.ver",
        "Ver los contratos con el cliente, sus montos y las estimaciones al cliente",
    )
    PREPARAR_ESTIMACIONES_AL_CLIENTE = (
        "estimaciones.preparar",
        "Capturar contratos, catálogos, convenios y planos, y preparar y emitir estimaciones "
        "al cliente",
    )

    # De rol: programa semanal.
    VER_PROGRAMA = (
        "programa.ver",
        "Ver el programa semanal, su cumplimiento y el programa de suministros",
    )
    CAPTURAR_PROGRAMA = "programa.capturar", "Capturar el programa semanal"

    # De rol: programa de entregas.
    EDITAR_ENTREGAS = (
        "entregas.editar",
        "Capturar las fechas comprometidas de entrega de los lotes del contrato y registrar sus "
        "entregas",
    )

    # De rol: contratos con contratistas (subcontratos y destajos).
    VER_SUBCONTRATOS = (
        "subcontratos.ver",
        "Ver los contratos con contratistas (subcontratos y destajos), su alcance y sus cambios",
    )
    EDITAR_SUBCONTRATOS = (
        "subcontratos.editar",
        "Dar de alta contratos con contratistas, editarlos en borrador y proponer cambios",
    )
    AUTORIZAR_SUBCONTRATOS = (
        "subcontratos.autorizar",
        "Autorizar o rechazar contratos con contratistas y sus cambios",
    )

    # De rol: requisiciones, bolsa de la obra y artículos de indirectos (spec #36).
    VER_REQUISICIONES = "requisiciones.ver", "Ver requisiciones"
    EDITAR_REQUISICIONES = (
        "requisiciones.editar",
        "Crear, enviar y cancelar requisiciones y pedir artículos de la bolsa de la obra y de la "
        "bolsa de indirectos",
    )
    RECHAZAR_REQUISICIONES = "requisiciones.rechazar", "Rechazar renglones de requisiciones"
    VER_BOLSA = "bolsa.ver", "Ver los montos de la bolsa de la obra"

    # De rol: proveedores, cotizaciones, comparativo, pedidos y compras previas.
    VER_PEDIDOS = "pedidos.ver", "Ver proveedores, cotizaciones, comparativos y pedidos"
    EDITAR_PEDIDOS = (
        "pedidos.editar",
        "Dar de alta proveedores, capturar cotizaciones y compras previas, y emitir, cerrar o "
        "cancelar pedidos",
    )
    AUTORIZAR_PEDIDOS = "pedidos.autorizar", "Autorizar pedidos sobre el umbral de la obra"

    # De rol: almacén.
    VER_ALMACEN = "almacen.ver", "Ver recepciones, existencias, salidas y traspasos"
    EDITAR_ALMACEN = (
        "almacen.editar",
        "Registrar recepciones, salidas, devoluciones, traspasos e inventario inicial",
    )
    VER_AJUSTES = "ajustes.ver", "Ver ajustes de inventario y conteos físicos"
    SOLICITAR_AJUSTES = (
        "ajustes.solicitar",
        "Solicitar ajustes de inventario y capturar conteos físicos",
    )
    AUTORIZAR_AJUSTES = "ajustes.autorizar", "Autorizar ajustes de inventario y conteos físicos"

    # De rol: pagos.
    VER_PAGOS = "pagos.ver", "Ver pagos"
    REGISTRAR_PAGOS = "pagos.registrar", "Registrar pagos"

    # De rol: mano de obra propia (ADR 0015). Quien captura la nómina ve lo pagado sin «ver
    # costos»; el valor ganado sí lo exige.
    VER_NOMINA = (
        "nomina.ver",
        "Ver la nómina semanal y la nómina previa contra el valor ganado, y las cuotas de mano de "
        "obra",
    )
    CAPTURAR_NOMINA = (
        "nomina.capturar",
        "Capturar la nómina semanal, la nómina previa y las cuotas de mano de obra",
    )
    MANTENER_MAISTROS = (
        "nomina.maistros",
        "Dar de alta y de baja maistros mayores y decir en qué obras están",
    )

    # De rol: reportes (ADR 0016). El reporte de costo exige además «ver costos»; con los dos se
    # abre también el de ahorro de compra (spec #2).
    VER_REPORTES = "reportes.ver", "Ver el reporte de costo de la obra"


DEL_ADMINISTRADOR = frozenset(
    {
        Accion.ADMINISTRAR_USUARIOS,
        Accion.ADMINISTRAR_OBRAS,
        Accion.ADMINISTRAR_EMPRESAS,
        Accion.PUBLICAR_PRESUPUESTOS,
        Accion.ADMINISTRAR_FIRMANTES,
        Accion.ADMINISTRAR_UNIDADES,
        Accion.SUBIR_FACTURAS,
    }
)
IMPLICITAS = frozenset({Accion.VER_OBRA})
ACCIONES_DE_ROL = tuple(a for a in Accion if a not in DEL_ADMINISTRADOR | IMPLICITAS)

# Nadie autoriza lo que creó, llenó o envió, salvo dirección: `puede` exige `autor=` para estas.
AUTORIZACIONES = frozenset(
    {Accion.AUTORIZAR_PEDIDOS, Accion.AUTORIZAR_AJUSTES, Accion.AUTORIZAR_SUBCONTRATOS}
)

# Clave del único rol que `puede` conoce por nombre (ADR 0002): dirección autoriza lo suyo.
DIRECCION = "direccion"


# Los grupos del editor de roles (#332), en su orden y cada uno con sus permisos ver → editar o
# capturar → autorizar. El grupo es un dato propio: no sale del menú de la obra, de los
# comentarios de arriba ni del prefijo de la clave, que no coinciden. Cada permiso va por su
# valor, no por el miembro de `Accion`. `dependencia` nombra (`_el`) cada permiso que solo no abre
# nada y dice con cuál va; uno así que su nota no nombre pone roja
# `tests/test_el_permiso_suelto_dice_con_cual_va.py`.
@dataclass(frozen=True)
class GrupoDePermisos:
    nombre: str
    clave: str
    permisos: tuple[Accion, ...]
    dependencia: str = ""
    # Su encabezado con el cobro al cliente apagado, si cambia sin `DEL_COBRO_AL_CLIENTE`.
    nombre_sin_cobro: str = ""
    # Su `dependencia` con el cobro al cliente apagado, si nombra un permiso que el editor
    # entonces no ofrece (`SIN_EL_COBRO_NO_SE_OFRECEN`).
    dependencia_sin_cobro: str = ""

    def __post_init__(self):
        object.__setattr__(self, "permisos", tuple(Accion(p) for p in self.permisos))

    @property
    def nota(self) -> str:
        """Lo que el administrador debe saber antes de repartir los permisos del grupo."""
        partes = [self.dependencia] if self.dependencia else []
        if any(p in AUTORIZACIONES for p in self.permisos):
            partes.append("Nadie autoriza lo que creó, llenó o envió, salvo dirección.")
        return " ".join(partes)


def _el(permiso: str) -> str:
    """La etiqueta del permiso, «entre comillas», leída por su valor como `permisos`: si cambia,
    la nota cambia con ella. Por valor y no por miembro, porque los de ver solo se nombran en su
    módulo de acceso (`tests/test_un_solo_formateador.py`)."""
    return f"«{Accion(permiso).label}»"


# La primera oración de la nota de «Obra y montos», con el cobro al cliente encendido o apagado.
_EL_REPORTE_EXIGE_COSTOS = (
    f"{_el('reportes.ver')} exige además {_el('costos.ver')}, y con él abre también el reporte "
    "de ahorro de compra."
)
# «Por pagar a contratistas» (`reportes.acceso`) lo abre quien abre los pagos de la obra o los
# contratos con contratistas, y además ve costos: lo dicen las notas de esos dos grupos.
_POR_PAGAR_EXIGE_COSTOS = (
    f"«Por pagar a contratistas», en General, exige además {_el('costos.ver')}."
)

# La última oración de la nota de «Obra y montos»: el permiso solo no abre ninguna liga del menú.
_EL_PORCENTAJE_SE_FIJA_EN_LA_CASA = (
    f"{_el('indirectos.fijar')} se fija en la casa de la obra: no abre ninguna liga del menú."
)

GRUPOS_DE_PERMISOS = (
    GrupoDePermisos(
        "Obra y montos",
        "obra-y-montos",
        ("costos.ver", "precio_de_venta.ver", "reportes.ver", "ficha.editar", "indirectos.fijar"),
        f"{_EL_REPORTE_EXIGE_COSTOS} {_el('costos.ver')} y {_el('precio_de_venta.ver')} no abren "
        "nada solos: muestran los montos de lo que abren los demás permisos. "
        f"{_EL_PORCENTAJE_SE_FIJA_EN_LA_CASA}",
        dependencia_sin_cobro=f"{_EL_REPORTE_EXIGE_COSTOS} {_el('costos.ver')} no abre nada solo: "
        "muestra los montos de lo que abren los demás permisos. "
        f"{_EL_PORCENTAJE_SE_FIJA_EN_LA_CASA}",
    ),
    GrupoDePermisos(
        "Presupuesto, lotes y avance",
        "presupuesto",
        ("presupuestos.ver", "presupuestos.editar", "lotes.editar", "avance.capturar"),
        f"{_el('presupuestos.editar')} exige además {_el('presupuestos.ver')}.",
    ),
    GrupoDePermisos(
        "Requisiciones y bolsa",
        "requisiciones",
        ("requisiciones.ver", "bolsa.ver", "requisiciones.editar", "requisiciones.rechazar"),
        f"{_el('requisiciones.rechazar')} exige además {_el('requisiciones.ver')} o "
        f"{_el('requisiciones.editar')}. {_el('bolsa.ver')} abre también el reporte de la bolsa y, "
        f"con {_el('costos.ver')}, el de ahorro de compra.",
    ),
    GrupoDePermisos(
        "Pedidos, proveedores y cotizaciones",
        "pedidos",
        ("pedidos.ver", "pedidos.editar", "pedidos.autorizar"),
        # Ligar facturas no tiene casilla propia (`compras.acceso.LIGAN_FACTURAS`): lo dice la
        # nota, no la etiqueta del permiso, que cambiarla altera el catálogo de `Accion`.
        "Capturar compras previas y cotizaciones, ligar facturas a los pedidos y ver el cuadre de "
        f"facturas de un pedido exigen además {_el('costos.ver')}.",
    ),
    GrupoDePermisos(
        "Pagos",
        "pagos",
        ("pagos.ver", "pagos.registrar"),
        # Pagos (`pagos.acceso.PAGOS`), de General desde la spec #35, exige además ver costos en
        # la obra (y el cuadre de los pedidos, también): «Ver pagos» solo ya no abre nada del menú,
        # y la nota lo nombra (`tests/test_el_permiso_suelto_dice_con_cual_va.py`). Con «Registrar
        # pagos» se mueven las fechas de lo por pagar y se capturan los gastos indirectos (#36).
        f"Pagos, en General, exige además {_el('costos.ver')} en la obra: {_el('pagos.ver')} va "
        "con él. "
        f"{_el('pagos.registrar')} también mueve las fechas de vencimiento y programada, y "
        "captura los gastos indirectos. "
        f"{_POR_PAGAR_EXIGE_COSTOS}",
    ),
    GrupoDePermisos("Almacén", "almacen", ("almacen.ver", "almacen.editar")),
    GrupoDePermisos(
        "Ajustes de inventario",
        "ajustes",
        ("ajustes.ver", "ajustes.solicitar", "ajustes.autorizar"),
    ),
    GrupoDePermisos(
        "Programa y entregas",
        "programa",
        ("programa.ver", "programa.capturar", "entregas.editar"),
        f"{_el('programa.capturar')} exige además {_el('programa.ver')}.",
        nombre_sin_cobro="Programa",
    ),
    GrupoDePermisos(
        "Cobro al cliente",
        "cobro",
        ("estimaciones.ver", "estimaciones.preparar"),
        f"{_el('estimaciones.preparar')} exige además {_el('estimaciones.ver')}.",
    ),
    GrupoDePermisos(
        "Contratistas",
        "contratistas",
        ("subcontratos.ver", "subcontratos.editar", "subcontratos.autorizar"),
        f"{_el('subcontratos.editar')} exige además {_el('costos.ver')} y, para abrirlos, "
        f"{_el('subcontratos.ver')} o {_el('subcontratos.autorizar')}. "
        # Las estimaciones de subcontrato no tienen casilla propia (`subcontratos/pantallas.py`,
        # `subcontratos/estimaciones.py`): lo dice la nota, no la etiqueta, que cambiarla pide
        # una migración de `Rol.permisos`.
        f"{_el('subcontratos.autorizar')} autoriza también las estimaciones de subcontrato. "
        "Ver las estimaciones de subcontrato, y autorizarlas, exige además "
        f"{_el('costos.ver')}. {_POR_PAGAR_EXIGE_COSTOS}",
    ),
    GrupoDePermisos(
        "Mano de obra propia",
        "nomina",
        ("nomina.ver", "nomina.capturar", "nomina.maistros"),
        f"Quien captura la nómina ve lo pagado sin {_el('costos.ver')}; el valor ganado sí lo "
        "exige.",
    ),
)


def verificar_grupos(grupos, acciones) -> None:
    """Falla si un permiso de `acciones` no está en ningún grupo, está en dos, o si un grupo trae
    algo que no es de `acciones`."""
    declarados = [p for g in grupos for p in g.permisos]
    repetidos = sorted({str(p) for p in declarados if declarados.count(p) > 1})
    sin_grupo = sorted(str(p) for p in set(acciones) - set(declarados))
    ajenos = sorted(str(p) for p in set(declarados) - set(acciones))
    problemas = [
        f"{que}: {', '.join(cuales)}"
        for que, cuales in [
            ("sin grupo", sin_grupo),
            ("en dos grupos", repetidos),
            ("no son de rol", ajenos),
        ]
        if cuales
    ]
    if problemas:
        raise ImproperlyConfigured(
            "Grupos del editor de roles: " + "; ".join(problemas) + ". Ver GRUPOS_DE_PERMISOS."
        )


verificar_grupos(GRUPOS_DE_PERMISOS, ACCIONES_DE_ROL)


# Los permisos que, con el interruptor «Cobro al cliente» apagado (#487), no abren nada: los del
# cobro al cliente y el del programa de entregas. Apagado, el editor de roles no los ofrece, la
# lista de roles y el historial no los muestran, y los roles conservan los que ya tenían (#488).
DEL_COBRO_AL_CLIENTE = frozenset(
    Accion(p) for p in ("estimaciones.ver", "estimaciones.preparar", "entregas.editar")
)

# Lo que el editor de roles no ofrece con el cobro al cliente apagado: los de
# `DEL_COBRO_AL_CLIENTE` y «Ver precio de venta», que ninguna pantalla pregunta mientras el cobro
# esté apagado (#490, #720). No va en `DEL_COBRO_AL_CLIENTE`: no cambia ninguna liga, y de ese
# conjunto salen los casos de la navegación que corren con el cobro encendido.
SIN_EL_COBRO_NO_SE_OFRECEN = DEL_COBRO_AL_CLIENTE | {Accion("precio_de_venta.ver")}


def grupos_del_editor() -> tuple[GrupoDePermisos, ...]:
    """Los grupos que el editor de roles ofrece hoy, y con ellos la lista de roles y el historial:
    todos con el cobro al cliente encendido; apagado, sin `SIN_EL_COBRO_NO_SE_OFRECEN`, sin los
    grupos que quedan vacíos y con su `nombre_sin_cobro` y su `dependencia_sin_cobro`.

    Es lo único de `cuentas` que lee el interruptor (`settings.COBRO_AL_CLIENTE`): lo demás le
    pregunta a esta función o a las de abajo."""
    if settings.COBRO_AL_CLIENTE:
        return GRUPOS_DE_PERMISOS
    grupos = []
    for grupo in GRUPOS_DE_PERMISOS:
        permisos = tuple(p for p in grupo.permisos if p not in SIN_EL_COBRO_NO_SE_OFRECEN)
        if permisos:
            grupos.append(
                dataclasses.replace(
                    grupo,
                    nombre=grupo.nombre_sin_cobro or grupo.nombre,
                    permisos=permisos,
                    dependencia=grupo.dependencia_sin_cobro or grupo.dependencia,
                )
            )
    return tuple(grupos)


def permisos_del_editor() -> list[Accion]:
    """Los permisos de rol que el editor ofrece hoy, grupo por grupo."""
    return [p for grupo in grupos_del_editor() for p in grupo.permisos]


def los_que_no_ofrece_el_editor(permisos) -> list[str]:
    """Los de `permisos` (valores o `Accion`) que el editor no ofrece hoy, como valores: los que
    un rol conserva al guardarse desde el editor (#488)."""
    del_editor = set(permisos_del_editor())
    return [str(p) for p in permisos if str(p) not in del_editor]


def agrupar_permisos(permisos) -> list[tuple[GrupoDePermisos, list[Accion]]]:
    """Los `permisos` (valores o `Accion`) en los grupos que el editor de roles ofrece hoy
    (`grupos_del_editor`), en su orden.

    Devuelve `[(grupo, [acciones del grupo que están en permisos]), ...]`, sin los grupos
    vacíos; `grupo.nombre` es el encabezado y `grupo.nota` su nota. Lo que no es de rol, ya no
    está en el catálogo o el editor no ofrece hoy se ignora.
    """
    elegidos = {str(p) for p in permisos}
    agrupados = [(g, [p for p in g.permisos if p in elegidos]) for g in grupos_del_editor()]
    return [(g, ps) for g, ps in agrupados if ps]


NIVELES = ("ver", "editar", "autorizar")


def nivel(accion) -> str:
    """El nivel de un permiso de rol para el resumen de la lista de roles: «autorizar» si es una
    autorización, «ver» si solo deja ver y «editar» lo demás (capturar, registrar, rechazar)."""
    accion = Accion(accion)
    if accion in AUTORIZACIONES:
        return "autorizar"
    return "ver" if accion.value.endswith(".ver") else "editar"


def resumir_permisos(agrupados) -> list[tuple[GrupoDePermisos, list[str]]]:
    """Los grupos de `agrupados` (lo que devuelve `agrupar_permisos`), cada uno con los niveles
    de sus permisos en el orden ver → editar → autorizar."""
    return [
        (grupo, [n for n in NIVELES if n in {nivel(a) for a in acciones}])
        for grupo, acciones in agrupados
    ]

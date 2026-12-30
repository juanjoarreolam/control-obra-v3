"""Las notas y los rótulos del reporte de costo, del de la bolsa y del de ahorro de compra: una sola
fuente para la pantalla y el Excel, que los escriben con las mismas palabras. Los de un renglón (su
nombre y su nota) van en el renglón: los pone `reportes.costo`, de aquí salvo el nombre de cada
tipo de insumo, que es la etiqueta de su `costo.TipoDeInsumo`. Los de cada vista, en lo que
devuelven estas funciones, que la pantalla recibe como `notas` y el Excel escribe en su tabla o al
pie.

    de_la_obra(reporte: costo.DeLaObra) -> DeLaObra
    por_partida(reporte: costo.PorPartida) -> PorPartida
    por_semana(reporte: costo.PorSemana) -> PorSemana
    de_la_bolsa(reporte: de_la_bolsa.DeLaBolsa) -> DeLaBolsa
    de_ahorro_de_compra(reporte: ahorro_de_compra.AhorroDeCompra) -> DeAhorroDeCompra

    de_la_obra.cuadre / .bolsa -> Bloque   # .titulo y .cifras: [Cifra], en su orden; `.bolsa` es
                                           # None a quien no la ve
    de_la_obra.pagado -> Cifra             # con su nota: no se resta. Los dos, None a quien no ve
                                           # costos en todas las obras del almacén
    de_la_obra.entre_obras -> EntreObras | None  # None si no comparte almacén
    cifra.rotulo / .monto / .nota

    pesos(monto) -> str              # el de `cuentas.pesos` («$1,234.57»), con la raya sin
                                     # monto: en una nota y en la pantalla
    desviacion(porcentaje) -> str    # «+33.0 %», con signo
    por_ciento(porcentaje) -> str    # «14.5 %»
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import NamedTuple

from avance.porcentajes import QUE_NO_ENTRA
from compras import bolsa
from cuentas.fechas import fecha
from cuentas.listas import en_lista
from cuentas.pesos import pesos as en_pesos
from presupuesto import partidas as de_partidas
from presupuesto.hoja_de_excel import al_decimo

_MENOS = "\N{MINUS SIGN}"
_RAYA = "\N{EM DASH}"

# Los nombres de los renglones de la vista de la obra que no son un tipo de insumo (y del total
# de la vista por partida); el de la bolsa titula también su bloque.
BOLSA_DE_LA_OBRA = "Bolsa de la obra"
INDIRECTOS = "Indirectos"
SIN_PARTIDA_DE_CONTROL = de_partidas.SIN_PARTIDA_DE_CONTROL
TOTAL = "Total"

# La de la consulta de la bolsa de indirectos: de quién es la bolsa.
BOLSA_DE_INDIRECTOS_DE_TODA_LA_OBRA = (
    "La bolsa de indirectos es de toda la obra: su total es el % de indirectos sobre el importe de "
    "Opus de los presupuestos vigentes de vivienda y de urbanización juntos, sin la bolsa de la "
    "obra."
)

# La del reporte de la bolsa, si sus subtotales por presupuesto, cada uno al centavo, no suman su
# total (#168). La pantalla de la bolsa de compras no pinta subtotales: trae la suya, por importe.
REDONDEO_DE_LOS_SUBTOTALES = (
    "Cada subtotal se redondea al centavo por separado y el total se redondea una sola vez, por "
    "eso pueden diferir por unos centavos."
)

# El nombre de la fila de la vista por semana con lo de antes de la app y de su bloque.
ANTES_DE_LA_APP = "Antes de la app"

# Las notas de los renglones de la vista de la obra.
MANO_DE_OBRA = (
    "El importe de Opus trae factor de salario real; el real es la nómina más las cuotas de mano "
    "de obra, sin las prestaciones."
)
BOLSA = (
    "Su presupuesto es la herramienta menor y el equipo de seguridad en (%)mo; su real, lo "
    "recibido de ella."
)
DE_INDIRECTOS = (
    "Su presupuesto es el % de indirectos sobre el importe de Opus sin la bolsa de la obra; su "
    "real, lo recibido de artículos de indirectos y los gastos indirectos, sin IVA."
)
# La misma, a quien no ve la bolsa de la obra: no la nombra, y el importe de Opus que ve (en el
# visor y en Avance) ya va sin ella.
DE_INDIRECTOS_SIN_LA_BOLSA = (
    "Su presupuesto es el % de indirectos sobre el importe de Opus; su real, lo recibido de "
    "artículos de indirectos y los gastos indirectos, sin IVA."
)
SIN_PARTIDA = (
    "Lo que Opus no pone en ninguna partida de control, frente al consumo sin partida: el "
    "faltante del inventario inicial y las compras previas que no la llevan, sin lo que de ellas "
    "seguía en el almacén al hacer el inventario inicial. No se comparan."
)

# De las filas de la vista por partida que ya no son de la versión vigente.
RETIRADA = "Retirada: ya no está en la versión vigente"


def lote_anterior(lote_vigente) -> str:
    """La nota de lo cargado a una vigente en otro lote; `lote_vigente`, None si una versión la
    dejó arriba del nivel de lotificación."""
    if lote_vigente is None:
        return (
            f"{de_partidas.FUERA_DE_LOS_LOTES}: en la versión vigente la partida no va en ningún "
            "lote"
        )
    return f"Lote anterior: en la versión vigente la partida va en {lote_vigente.nombre}"


class Cifra(NamedTuple):
    rotulo: str
    monto: Decimal
    nota: str | None = None


@dataclass(frozen=True)
class Bloque:
    """Cifras bajo un título: en la pantalla, al lado de la tabla; en el Excel, una tabla con su
    importe."""

    titulo: str
    cifras: list[Cifra]


@dataclass(frozen=True)
class DeLaObra:
    # Los dos, None: quien pregunta no ve costos en todas las obras que surte el almacén.
    cuadre: Bloque | None  # el del almacén: la última cifra es lo consumido
    pagado: Cifra | None  # lo pagado de pedidos, al lado del cuadre
    entre_obras: "EntreObras | None"  # None: el almacén surte solo a esta obra
    bolsa: Bloque | None  # None: quien pregunta no la ve
    redondeo_de_opus: str | None  # si el de Opus difiere de su explosión con la bolsa al centavo
    devengados: str  # bajo la tabla de los contratistas o, sin contratos, en su lugar


@dataclass(frozen=True)
class EntreObras:
    """Los textos de «Material entre obras»."""

    titulo: str
    del_almacen: str | None  # qué obras surte; None a quien no ve costos en todas
    sin_el_cuadre: str | None  # a quien no los ve en todas: por qué no está el cuadre
    vacio: str | None  # si no hay ningún renglón: de las obras que ve quien pregunta, por nombre
    nota: str


def _entre_obras(reporte) -> EntreObras | None:
    material = reporte.material_entre_obras
    if material is None:
        return None
    de_cuales = en_lista([obra.nombre for obra in material.obras])
    return EntreObras(
        titulo="Material entre obras",
        del_almacen=material.a_quien_surte and f"{material.a_quien_surte}.",
        sin_el_cuadre=None
        if reporte.cuadre
        else (
            "El almacén surte también a otras obras. Su cuadre es de todas juntas: lo ve quien ve "
            "costos en todas."
        ),
        vacio=None
        if material.renglones
        else (
            f"Al {fecha(reporte.al)}, de los pedidos de {de_cuales} no hay nada recibido en el "
            "almacén, y en sus partidas no hay nada usado de él."
        ),
        nota=(
            "Entró: lo recibido de sus pedidos en el almacén, menos lo devuelto a proveedor, más "
            "su parte del sobrante del inventario inicial. Usó: sus salidas menos sus devoluciones "
            "al almacén, más su parte del faltante. Tomó: lo que usó de más sobre lo que entró, al "
            "costo promedio de lo que usó, sin IVA. Lo que llega directo al frente no pasa por la "
            "bodega y no cuenta."
        ),
    )


def _cuadre(cuadre) -> Bloque:
    return Bloque(
        "Cuadre del almacén",
        [
            Cifra("Comprado, sin IVA", cuadre.comprado),
            Cifra("Más compras previas", cuadre.compras_previas),
            Cifra("Más traspasos netos (recibidos menos enviados)", cuadre.traspasos),
            Cifra("Más ajustes netos", cuadre.ajustes),
            Cifra("Menos lo que queda en almacén", cuadre.en_almacen),
            Cifra("Consumido", cuadre.consumido),
        ],
    )


def _pagado(cuadre, *, de_varias: bool) -> Cifra:
    return Cifra(
        "Pagado de pedidos, con IVA",
        cuadre.pagado,
        "Es de los pedidos de todas las obras del almacén. Es información: no se resta del costo."
        if de_varias
        else "Es información: no se resta del costo.",
    )


def de_la_obra(reporte) -> DeLaObra:
    cuadre = reporte.cuadre
    comparte = reporte.material_entre_obras is not None
    return DeLaObra(
        cuadre=_cuadre(cuadre) if cuadre else None,
        pagado=_pagado(cuadre, de_varias=comparte) if cuadre else None,
        entre_obras=_entre_obras(reporte),
        bolsa=(
            Bloque(
                reporte.bolsa.nombre,
                [
                    Cifra("Total de la bolsa", reporte.bolsa.presupuesto),
                    Cifra("Recibido de ella, sin IVA", reporte.bolsa.real),
                ],
            )
            if reporte.bolsa
            else None
        ),
        redondeo_de_opus=(
            f"El total de Opus de los presupuestos vigentes es {pesos(reporte.importe_de_opus)}: "
            "Opus redondea cada concepto, y el reporte suma su explosión con la bolsa de la obra "
            "al centavo."
            + (
                " El total del reporte lleva además los indirectos, que no son de Opus."
                if reporte.indirectos
                else ""
            )
            if reporte.redondeo_de_opus
            else None
        ),
        devengados=(
            "Lo devengado y lo estimado incluyen lo que cada contrato ya traía estimado a su "
            "fecha de alta; el devengado es el costo real del subcontrato."
            if reporte.devengados
            else "La obra no tiene contratos autorizados con contratistas: su devengado aparece "
            "aquí al autorizarlos."
        ),
    )


@dataclass(frozen=True)
class PorPartida:
    sin_partidas: str | None  # si la vista no tiene ninguna
    pendientes: str | None  # si hay renglones de la vigente sin partida de control
    real: str
    mano_de_obra: str


def por_partida(reporte) -> PorPartida:
    """A quien no ve la bolsa (`reporte.con_bolsa`), su nota del real no la nombra."""
    n = reporte.pendientes
    de_la_obra = (
        "La nómina, las cuotas de mano de obra, el consumo sin partida, la bolsa, los indirectos y "
        "lo que los contratos ya traían estimado"
        if reporte.con_bolsa
        else "La nómina, las cuotas de mano de obra, el consumo sin partida, los indirectos y lo "
        "que los contratos ya traían estimado"
    )
    return PorPartida(
        sin_partidas=None
        if reporte.partidas
        else (
            f"No hay partidas de control vigentes{' en este lote' if reporte.lote else ''}: "
            "aparecen aquí cuando control de obra las elige en el presupuesto."
        ),
        pendientes=(
            f"{'1 renglón' if n == 1 else f'{n} renglones'} del presupuesto vigente sin partida "
            "de control: su importe no está en esta vista. Control de obra los asigna en las "
            "partidas de control."
            if n
            else None
        ),
        real=(
            "El real de cada partida es lo que consumió del almacén (salidas menos devoluciones, "
            "más las compras previas con esa partida y lote, sin lo que de ellas seguía en el "
            "almacén al hacer el inventario inicial) y lo devengado por su contratista; "
            "se comparan totales, sin repartir el precio del contratista por tipo de insumo. "
            f"{de_la_obra} son de la obra: están en su vista."
        ),
        mano_de_obra=(
            "Mano de obra ganada: el presupuesto ganado de mano de obra de lo que no hizo un "
            "contratista, cambio de paso por cambio de paso, a salario real, como el importe de "
            "Opus. En Mano de obra › Pagado contra ganado se compara con la columna «A salario "
            "real», no con «Ganado a salario base»; su costo real está en la nómina y las cuotas "
            "de la obra. "
            "Sin filtros y con «Acumulado al» de hoy, el total coincide con el de allá salvo "
            "centavos: allá se redondea por semana y maistro. Es memo: no se suma al ganado ni al "
            "real."
        ),
    )


@dataclass(frozen=True)
class PorSemana:
    antes_de_la_app: str  # el nombre de su fila y de su bloque
    sin_semanas: str | None  # si solo está la fila de antes de la app
    no_entra: str | None  # si hay importe que no entra en el % físico
    semanas: str
    porcentajes: str


def por_semana(reporte) -> PorSemana:
    """A quien no ve la bolsa (`reporte.con_bolsa`), sus notas no la nombran; a quien la ve, la de
    los porcentajes dice que el presupuesto total lleva la bolsa al centavo. Nombra la bolsa de
    indirectos si la obra la lleva (`reporte.indirectos`)."""
    sin_la_bolsa = "sin la bolsa, " if reporte.con_bolsa else ""
    lo_de_la_bolsa = ", lo recibido de la bolsa" if reporte.con_bolsa else ""
    y_lo_demas = (
        ", la nómina de la semana, las cuotas de mano de obra del mes que termina en ella"
        f"{lo_de_la_bolsa}, lo recibido de indirectos (por fecha de recepción) y los gastos "
        "indirectos (por su fecha)"
    )
    con_la_bolsa = " con la bolsa de la obra al centavo" if reporte.con_bolsa else ""
    mas_los_indirectos = " más la bolsa de indirectos" if reporte.indirectos is not None else ""
    return PorSemana(
        antes_de_la_app=ANTES_DE_LA_APP,
        sin_semanas=None
        if len(reporte.filas) > 1
        else (
            "La obra no tiene semanas con costo ni avance al "
            f"{fecha(reporte.al)}: aparecen aquí al registrar salidas, nómina o avance."
        ),
        no_entra=(
            f"{pesos(reporte.no_entra)} del importe no entra en el % físico: {QUE_NO_ENTRA}."
            if reporte.no_entra
            else None
        ),
        semanas=(
            "El ganado de una semana es el avance capturado en ella; su real, lo que salió del "
            "almacén a una partida (por fecha de registro), lo devengado por los contratistas "
            f"(por fecha de captura){y_lo_demas}."
        ),
        porcentajes=(
            "El % físico de la obra es el ganado entre el importe de las partidas de control, "
            f"{sin_la_bolsa}{pesos(reporte.importe_de_las_partidas)}: la misma cuenta de Avance. "
            "El % de costo es el real entre el presupuesto total de la versión vigente"
            f"{con_la_bolsa}{mas_los_indirectos}, {pesos(reporte.presupuesto)}."
        ),
    )


@dataclass(frozen=True)
class DeLaBolsa:
    recibido_al: str  # el rótulo de lo recibido a la fecha
    sin_insumos: str | None  # si los presupuestos vigentes no aportan nada a la bolsa
    redondeo: str | None  # si los subtotales por presupuesto no suman el total
    sin_recibido: str | None  # si no hay ninguna semana con algo
    semanas: str | None  # si hay
    sin_articulos: str | None  # si nadie ha pedido nada
    articulos: str | None  # si alguien lo ha hecho


def de_la_bolsa(reporte) -> DeLaBolsa:
    al = fecha(reporte.al)
    return DeLaBolsa(
        recibido_al=f"Recibido al {al}, sin IVA",
        sin_insumos=None
        if reporte.por_presupuesto
        else "Los presupuestos vigentes de la obra no traen insumos en porcentaje.",
        redondeo=REDONDEO_DE_LOS_SUBTOTALES
        if bolsa.no_suman((g.subtotal for g in reporte.por_presupuesto), reporte.bolsa.total)
        else None,
        sin_recibido=None if reporte.semanas else f"No se ha recibido nada de la bolsa al {al}.",
        semanas=(
            "Cada semana lleva lo recibido en ella menos lo devuelto al proveedor en ella, al "
            "centavo como su pedido: una semana puede diferir un centavo de su cantidad por el "
            "precio."
            if reporte.semanas
            else None
        ),
        sin_articulos=None if reporte.articulos else "Aún no se ha pedido nada a la bolsa.",
        articulos=(
            "Lo pedido es de hoy: el subtotal sin IVA en pedidos vigentes, que no se sabe a otra "
            f"fecha. Lo recibido es al {al}, sin IVA y sin lo devuelto."
            if reporte.articulos
            else None
        ),
    )


@dataclass(frozen=True)
class DeAhorroDeCompra:
    contra: str  # con qué se compara: bajo el título de la pantalla y en los datos del Excel
    sin_pedidos: str | None  # si ningún pedido cuenta
    nota: str  # al pie


def de_ahorro_de_compra(reporte) -> DeAhorroDeCompra:
    """Nombra los pedidos que cuentan con las palabras de sus estados («Emitido», «Cerrado»)."""
    return DeAhorroDeCompra(
        contra="Contra el costo de Opus de cada pedido",
        sin_pedidos=None
        if reporte.pedidos
        else "Aún no hay pedidos emitidos o cerrados de insumos con costo de Opus.",
        nota=(
            "Cuentan los pedidos emitidos o cerrados, por lo que sigue pedido (de uno cerrado con "
            "faltante, lo que llegó) y sin IVA, contra el costo de Opus que tomó cada renglón al "
            "crearse su pedido: el de la versión vigente de su presupuesto. Negativo es "
            "sobrecosto. Los artículos de la bolsa no tienen costo de Opus: el importe de su "
            "pedido los lleva y su ahorro no, y un pedido solo de la bolsa no sale."
        ),
    )


def pesos(monto) -> str:
    """El formateador común (`cuentas.pesos`), que pide la raya: sin monto, el reporte escribe «—»
    (el ganado de la bolsa)."""
    return en_pesos(monto, _RAYA)


def desviacion(porcentaje) -> str:
    """32.96 es «+33.0 %» y -32.96, «33.0 %» con el signo menos; lo que redondea a cero, «0.0 %» sin
    signo; sin porcentaje, la raya."""
    if porcentaje is None:
        return _RAYA
    redondeado = al_decimo(porcentaje)
    return f"{redondeado:{'+' if redondeado else ''}.1f} %".replace("-", _MENOS)


def por_ciento(porcentaje) -> str:
    """14.4773 es «14.5 %»; sin porcentaje, la raya."""
    if porcentaje is None:
        return _RAYA
    return f"{al_decimo(porcentaje):.1f} %".replace("-", _MENOS)

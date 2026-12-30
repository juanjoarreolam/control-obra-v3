"""El reporte de costo de una obra (ADR 0016): el costo real contra el presupuesto ganado, con la
versión vigente, acumulado al día `al` inclusive («Acumulado al», la fecha que elige quien
consulta; la fecha de corte es otra: la de una obra en curso). Todo sin IVA salvo lo pagado, que
solo se muestra al lado. Se calcula al consultar; nada se guarda.

    de_la_obra(obra, al, *, con_bolsa, costos_en=()) -> DeLaObra
    por_partida(obra, al, lote=None, presupuesto=None, tipo=None, *, con_bolsa) -> PorPartida
    por_semana(obra, al, *, con_bolsa) -> PorSemana

    reporte.por_tipo -> [RenglonDelCosto]   # uno por TipoDeInsumo, en su orden
    reporte.sin_partida / .total -> RenglonDelCosto
    reporte.bolsa -> RenglonDelCosto | None  # None a quien no la ve
    reporte.indirectos -> RenglonDelCosto | None   # None con el % en cero y nada cargado
    reporte.renglones -> [RenglonDelCosto]  # los que suman el total, en su orden
    reporte.sin_partida_desglosada -> [SinPartidaDelPresupuesto]   # .lotes › agrupadores
                                        # › conceptos, cada uno con su importe sin `(%)mo`
    reporte.cuadre -> Cuadre | None     # el del almacén, con las compras previas; None a quien no
                                        # ve costos en todas las obras que surte
    reporte.material_entre_obras -> MaterialEntreObras | None   # None si no comparte almacén
    reporte.devengados -> [DevengadoDeContratista]   # uno por contrato autorizado
    reporte.nomina -> Nomina            # .previa, .semanales (hasta_la_semana), .cuotas, .total
    renglon.presupuesto / .ganado / .real / .diferencia / .desviacion / .nota
    reporte.total / .fisico             # en las tres vistas: el renglón bajo su título

    por_partida.partidas -> [DeLaPartida]   # un renglón con partida, lote, paso, mano_de_obra
                                            # (memo), retirada y lote_anterior
    por_partida.total -> SumaDePartidas / .mano_de_obra / .pendientes
    por_partida.grupos -> [Grupo]           # por presupuesto › lote (`subgrupos`), cada uno
                                            # con su `subtotal` (SumaDePartidas)
    por_partida.sin_partida -> [SinPartidaDelPresupuesto]   # los pendientes, por lote
    por_semana.filas -> [DeLaSemana]        # «Antes de la app» primero (semana None)
    por_semana.antes_de_la_app -> AntesDeLaApp / .presupuesto / .importe_de_las_partidas
                                            # (con .cuotas y .gastos_indirectos: los de antes
                                            # de la fecha de corte)
    por_semana.indirectos -> Decimal | None # el total de la bolsa de indirectos, en .presupuesto
    por_semana.no_entra -> Decimal          # lo que no entra en el % físico
    semana.ganado / .real / .diferencia / .ganado_acumulado / .real_acumulado / .fisico
          / .de_costo

**Tipo de insumo** (`TipoDeInsumo`, cuya etiqueta es el nombre de su renglón), por el tipo de
recurso de Opus de cada insumo de la explosión (`presupuesto.models.TipoRecurso`): mano de obra,
subcontrato (trabajos a precio alzado) y materiales y equipo (material, herramienta, equipo,
equipo con costo horario y flete; aquí también cualquier otro, para que los totales cuadren con
Opus). Los insumos en `(%)mo` no son de ninguna partida: son la bolsa.

**Presupuesto**, de las partidas de control vigentes: la suma de su explosión de cada tipo
(`presupuesto.vigente.explosion_por_partida`). La bolsa es su total, al centavo (`compras.bolsa`,
el de su pantalla), y lo que no cubre ninguna partida, el resto de la explosión de los
presupuestos vigentes sin `(%)mo`. El total es la explosión sin `(%)mo`, más el total de la
bolsa al centavo y los indirectos: el total de la bolsa de indirectos (`pagos.bolsa_de_indirectos`,
el % de la obra sobre su importe de Opus sin la bolsa de la obra). Difiere de la explosión entera
(la del visor del presupuesto) en lo que redondea la bolsa. El de Opus
(`vigente.importe_de_opus`, la suma de sus conceptos) puede diferir por centavos de la explosión
con la bolsa al centavo, porque Opus redondea cada concepto: `redondeo_de_opus` lo dice, sin los
indirectos, que no son de Opus.

**Presupuesto ganado** de cada tipo: el de cada partida vigente en su lote por su paso a esa
fecha (`avance.capturas.pasos(al=)`, por fecha de captura) / 100. La bolsa, los indirectos, lo
que no cubre ninguna partida y las partidas que una versión dejó fuera de los lotes no tienen
ganado.

**Costo real**: materiales y equipo, el consumo con partida de control: el del almacén por
imputación (`almacen.libro.consumo`, cualquier partida, retiradas incluidas) más las compras
previas con partida; mano de obra, la nómina previa y las semanales hasta la semana de `al`
y las cuotas de mano de obra de los meses cuyo último día no pasa de `al` (`nomina`; cubren
también a las cuadrillas de los destajos y no son todo el factor de salario real: faltan las
prestaciones); subcontrato, lo devengado por los contratistas desde el paso base más lo que ya
traían estimado a la fecha de alta (`subcontratos.devengado`); la bolsa, lo recibido de ella al
centavo, como lo pedido (`compras.recepciones.valuado`: por renglón del pedido, su cantidad neta
por su precio); los indirectos, lo cargado a su bolsa (lo recibido de los artículos de indirectos
por su recepción, al centavo como el de la bolsa, y los gastos indirectos por su fecha, sin IVA:
`bolsa_de_indirectos.cargado_al`), al centavo para todos, vean o no la bolsa; y, sin partida de
control, el consumo sin partida: el faltante del inventario inicial (la imputación vacía del
libro) y las compras previas que no la llevan. El renglón de los indirectos sale si el % es mayor
que cero o si hay algo cargado.
Las compras previas y la nómina previa cuentan si su fecha no pasa de `al`, y las compras previas
sin lo que de ellas seguía en el almacén al hacer el inventario inicial: el sobrante de cada
insumo, desde el día en que se registró, al importe con que entró y hasta lo comprado, repartido
entre sus compras por su importe (`compras.previas.importes`). Ese material cuenta cuando sale.

**Cuadre del almacén**: sus cifras (comprado, traspasos, ajustes, en almacén) son las del libro
(`almacen.libro.cuadre`) más las compras previas, lo comprado; sus ajustes, sin el sobrante que
se descuenta de ellas, como el libro ya deja fuera el faltante. Lo consumido es todo el consumo
del libro con las compras previas descontadas, calculado aparte: que cierre es una prueba, no una
resta. Si el almacén surte a varias obras, es el de todas: las compras previas, lo consumido y lo
pagado se suman obra por obra. El costo de cada una sigue siendo solo lo que usó.

**Material entre obras**, si la obra comparte almacén: por insumo y obra, cuánto entró por ella,
cuánto usó y cuánto tomó de las demás (`almacen.libro.entre_obras`). No dice de cuál lo tomó.

**Compartir almacén no enseña los importes de otra obra.** `costos_en` son las obras donde quien
pregunta ve costos. El cuadre pide verlos en todas las que surte el almacén, y la tabla lleva solo
las obras donde los ve: lo demás ni se calcula ni se nombra. Sin decirlo, se toma que solo los ve en
la del reporte.

**Diferencia** = real - ganado (positiva: sobrecosto; su columna dice «Real menos ganado»), y la
**desviación** es su porcentaje sobre el ganado (None sin ganado). Quién ve el reporte lo decide la
pantalla.

**Por partida de control**: el real atribuible a una partida en su lote es su consumo y sus
compras previas más lo devengado en ella; la nómina, las cuotas, lo sin partida, la bolsa, los
indirectos y lo que un contrato ya traía estimado son de la obra y solo están en su vista. Se
comparan totales: el precio de un contratista no se reparte por tipo de insumo.

**Por semana**: el ganado y el real de la vista de la obra repartidos en las semanas de la obra
(`programa.semanas`), con lo de antes de la app (el saldo inicial de avance, las compras previas sin
lo que de ellas seguía en el almacén, la nómina previa, el faltante del inventario inicial y lo ya
estimado) en su propia fila. El consumo de cada semana sale de una sola lectura del libro, por día
local de registro (`libro.consumo_por_dia`): cada salida en la semana de su fecha de registro,
aunque sea anterior a la de la fecha de corte de la obra. El % físico lleva la cuenta de Avance
(`vigente.importes_del_fisico`): el ganado entre el importe de las partidas, sin la bolsa, y lo que
no entra se avisa. Es la única cifra que junta la vivienda y la urbanización, y se rotula como de la
obra (ADR 0024). El % de costo es el real entre el presupuesto total (el de la vista de la obra, con
la bolsa al centavo y los indirectos), porque el real sí los incluye. Las cuotas de mano de obra de
un mes caen en la semana de su último día, y las de un mes que terminó antes de la fecha de corte,
en lo de antes de la app; los gastos indirectos, en la semana de su fecha, y los de antes de la
fecha de corte, en lo de antes de la app; lo recibido de los artículos de indirectos, en la semana
de su recepción, como lo de la bolsa. Lo recibido de una semana, de la bolsa o de indirectos, es
el de la regla del reporte de la bolsa: su acumulado al centavo al fin de la semana menos el de la
semana anterior, así que las semanas suman lo de la vista de la obra y una puede diferir un
centavo de su cantidad por el precio.

**Quien no ve la bolsa** (`con_bolsa=False`: la pantalla lo pregunta a `reportes.acceso`) lee la
vista de la obra y la de por semana sin ella: sin su renglón, con el presupuesto total y el real
sin ella, así que su % de costo es el real sin la bolsa entre el total sin la bolsa, y sin el total
de Opus, que junto al suyo la deduciría. La vista por partida no la lleva para nadie; a quien no
la ve, su nota del real tampoco la nombra, ni la del renglón de los indirectos, que sí ve.
"""

import datetime
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from django.db import models
from django.db.models import Case, When

from almacen import almacenes, libro
from avance import capturas
from compras import bolsa, pagos, previas, recepciones
from nomina import cuotas, previa, semanal
from obras.models import Obra
from pagos import bolsa_de_indirectos
from presupuesto import partidas as de_partidas
from presupuesto import tipo_de_presupuesto, vigente
from presupuesto.agrupar import Grupo, agrupar, sin_clave_al_final
from presupuesto.models import Insumo, Lote, PartidaDeControl, Presupuesto, TipoRecurso
from presupuesto.por_partida import RETIRADO
from programa import semanas
from reportes import notas
from subcontratos import devengado
from subcontratos.models import ContratoConContratista

CERO = Decimal(0)


class TipoDeInsumo(models.TextChoices):
    """Los tipos de insumo del reporte, en su orden; la etiqueta es el nombre de su renglón."""

    MATERIALES_Y_EQUIPO = "materiales_y_equipo", "Materiales y equipo"
    MANO_DE_OBRA = "mano_de_obra", "Mano de obra"
    SUBCONTRATO = "subcontrato", "Subcontrato"


# Los tipos de recurso de Opus que no son materiales y equipo.
_DE_OPUS = {
    TipoRecurso.MANO_DE_OBRA: TipoDeInsumo.MANO_DE_OBRA,
    TipoRecurso.TRABAJOS: TipoDeInsumo.SUBCONTRATO,
}


@dataclass(frozen=True)
class RenglonDelCosto:
    """Un renglón de la comparación: su presupuesto, lo ganado y lo real, con la nota que lo
    explica en la pantalla y en el Excel (`reportes.notas`)."""

    nombre: str
    presupuesto: Decimal
    ganado: Decimal | None  # None: no se gana (la bolsa, lo que no cubre ninguna partida)
    real: Decimal
    nota: str | None = None

    @property
    def diferencia(self) -> Decimal | None:
        return None if self.ganado is None else self.real - self.ganado

    @property
    def desviacion(self) -> Decimal | None:
        """La diferencia en % del ganado; None sin ganado."""
        return self.diferencia * 100 / self.ganado if self.ganado else None


@dataclass(frozen=True)
class Cuadre(libro.Cuadre):
    """El del libro (comprado, traspasos, ajustes, en almacén) con las compras previas (lo
    comprado), y sus ajustes sin el sobrante que se descuenta de ellas: comprado + compras previas
    + traspasos + ajustes - en almacén = consumido, donde consumido es el consumo del libro y las
    compras previas descontadas, calculado aparte. `pagado` es lo pagado de los pedidos (con
    IVA), solo al lado. Es el del almacén: con todas las obras que surte."""

    compras_previas: Decimal
    consumido: Decimal
    pagado: Decimal


@dataclass(frozen=True)
class DelInsumoEnLaObra:
    """Lo de un insumo en una obra del almacén (`insumo`, su ficha en la del reporte o, si no la
    tiene, en otra de las que ve quien pregunta): en unidad de Opus, y el importe de lo que tomó,
    sin IVA."""

    insumo: Insumo
    obra: Obra
    entro: Decimal
    uso: Decimal
    tomo: Decimal
    importe: Decimal


@dataclass(frozen=True)
class MaterialEntreObras:
    """Lo que se mueve entre las obras de un almacén que surte a varias."""

    obras: list[Obra]  # aquellas donde quien pregunta ve costos, la del reporte primero
    renglones: list[DelInsumoEnLaObra]  # por insumo y, en cada uno, en el orden de `obras`
    a_quien_surte: str | None  # el almacén y sus obras; None a quien no ve costos en todas


@dataclass(frozen=True)
class DevengadoDeContratista:
    """El de un contrato con contratista autorizado, con lo estimado y lo pagado a su lado: lo
    devengado y lo estimado, los dos con lo que ya traía estimado a la fecha de alta; lo pagado,
    con IVA."""

    contrato: ContratoConContratista
    devengado: Decimal
    estimado: Decimal
    pagado: Decimal


@dataclass(frozen=True)
class Nomina:
    """El real de «Mano de obra»: la nómina previa, las semanales y, aparte, las cuotas de mano de
    obra de los meses que ya terminaron al día `al` (`nomina.cuotas`)."""

    previa: Decimal
    semanales: Decimal
    hasta_la_semana: semanas.Semana  # la de `al`: las semanales llegan hasta ella
    cuotas: Decimal

    @property
    def total(self) -> Decimal:
        return self.previa + self.semanales + self.cuotas


@dataclass(frozen=True)
class SinPartidaDelPresupuesto:
    """Lo que no cubre ninguna partida de control en un presupuesto vigente: sus conceptos por
    lote y agrupador (`vigente.sin_partida`, los de «Por revisar» en las partidas); en la vista
    de la obra, cada uno con su importe sin `(%)mo`, y los de todos los presupuestos suman el
    presupuesto del renglón «Sin partida de control»."""

    presupuesto: Presupuesto
    lotes: list  # [presupuesto.partidas.LoteSinPartida]

    @property
    def cuenta(self) -> int:
        return sum(lote.cuenta for lote in self.lotes)

    @property
    def importe(self) -> Decimal:
        return sum((lote.importe for lote in self.lotes), CERO)


def _sin_partida(
    presupuestos, lote: Lote | None = None, *, con_importe: bool = False
) -> list[SinPartidaDelPresupuesto]:
    """Lo que no cubre ninguna partida en cada presupuesto que tiene algo (de `lote`, si se da),
    en su orden; con el importe de cada concepto con `con_importe` (si no, en cero o el de
    Opus: no se usa)."""
    resultado = []
    for presupuesto in presupuestos:
        lotes = [
            del_lote
            for del_lote in vigente.sin_partida(presupuesto, con_importe=con_importe)
            if lote is None or (del_lote.lote is not None and del_lote.lote.pk == lote.pk)
        ]
        if lotes:
            resultado.append(SinPartidaDelPresupuesto(presupuesto, lotes))
    return resultado


@dataclass(frozen=True)
class DeLaObra:
    obra: Obra
    al: datetime.date
    por_tipo: list[RenglonDelCosto]
    bolsa: RenglonDelCosto | None  # None: quien pregunta no la ve
    # None si el % de indirectos es cero y no hay nada cargado a su bolsa.
    indirectos: RenglonDelCosto | None
    sin_partida: RenglonDelCosto
    importe_de_las_partidas: Decimal  # la base del % físico, como en `PorSemana`
    # El presupuesto de `sin_partida`, por presupuesto, lote y agrupador, con sus conceptos.
    sin_partida_desglosada: list[SinPartidaDelPresupuesto]
    # El total de sus conceptos, con el redondeo de Opus; trae la bolsa: None a quien no la ve.
    importe_de_opus: Decimal | None
    # None: el almacén surte a alguna obra donde quien pregunta no ve costos.
    cuadre: Cuadre | None
    material_entre_obras: MaterialEntreObras | None  # None: el almacén surte solo a esta obra
    devengados: list[DevengadoDeContratista]
    nomina: Nomina

    @property
    def redondeo_de_opus(self) -> Decimal | None:
        """Lo que el total de Opus difiere de la suma de los renglones sin los indirectos, que no
        son de Opus: su explosión con la bolsa al centavo. None sin ese total."""
        if self.importe_de_opus is None:
            return None
        de_los_indirectos = self.indirectos.presupuesto if self.indirectos else CERO
        return self.importe_de_opus - (self.total.presupuesto - de_los_indirectos)

    @property
    def renglones(self) -> list[RenglonDelCosto]:
        """Los que suman el total, en su orden."""
        de_las_bolsas = [r for r in (self.bolsa, self.indirectos) if r]
        return [*self.por_tipo, *de_las_bolsas, self.sin_partida]

    @property
    def total(self) -> RenglonDelCosto:
        renglones = self.renglones
        return RenglonDelCosto(
            notas.TOTAL,
            sum((r.presupuesto for r in renglones), CERO),
            sum((r.ganado for r in self.por_tipo), CERO),
            sum((r.real for r in renglones), CERO),
        )

    @property
    def fisico(self) -> Decimal | None:
        return _fisico(self.total.ganado, self.importe_de_las_partidas)


def de_la_obra(
    obra: Obra, al: datetime.date, *, con_bolsa: bool, costos_en: Iterable[Obra] = ()
) -> DeLaObra:
    """`con_bolsa=False`, a quien no la ve: sin su renglón, así que el total va sin ella, y sin el
    total de Opus, que la trae. `costos_en`: además de esta, las obras donde quien pregunta ve
    costos; de las que comparten el almacén, solo se calcula y se nombra lo de ellas."""
    presupuesto, ganado, del_fisico = _presupuesto_y_ganado(obra, al)
    explotado, _ = _explosion(obra)

    consumido = _consumido(obra, al)
    surte = almacenes.las_de_su_almacen(obra)
    las_que_ve = {obra, *costos_en}
    a_la_vista = [suya for suya in surte if suya in las_que_ve]
    ve_todas = len(a_la_vista) == len(surte)
    devengados = [
        DevengadoDeContratista(
            d.contrato, d.devengado + d.ya_estimado, d.estimado + d.ya_estimado, d.pagado
        )
        for d in devengado.de_la_obra(obra, al)
    ]
    nomina = _nomina(obra, al)
    recibido = recepciones.valuado(obra, al)
    real = {
        TipoDeInsumo.MATERIALES_Y_EQUIPO: consumido.con_partida,
        TipoDeInsumo.MANO_DE_OBRA: nomina.total,
        TipoDeInsumo.SUBCONTRATO: sum((d.devengado for d in devengados), CERO),
    }
    return DeLaObra(
        obra=obra,
        al=al,
        por_tipo=[
            RenglonDelCosto(
                t.label,
                presupuesto[t],
                ganado[t],
                real[t],
                notas.MANO_DE_OBRA if t is TipoDeInsumo.MANO_DE_OBRA else None,
            )
            for t in TipoDeInsumo
        ],
        bolsa=(
            RenglonDelCosto(
                notas.BOLSA_DE_LA_OBRA,
                bolsa.de(obra).total,
                None,
                recibido.de_la_bolsa,
                notas.BOLSA,
            )
            if con_bolsa
            else None
        ),
        indirectos=_indirectos(
            obra, bolsa_de_indirectos.cargado_al(obra, al, recibido=recibido), con_bolsa=con_bolsa
        ),
        sin_partida=RenglonDelCosto(
            notas.SIN_PARTIDA_DE_CONTROL,
            explotado - sum(presupuesto.values(), CERO),
            None,
            consumido.sin_partida,
            notas.SIN_PARTIDA,
        ),
        importe_de_las_partidas=del_fisico,
        sin_partida_desglosada=_sin_partida(
            vigente.lista_de_presupuestos(obra).en_orden, con_importe=True
        ),
        importe_de_opus=vigente.importe_de_opus(obra, con_bolsa=True) if con_bolsa else None,
        cuadre=(
            _cuadre(obra, al, {s: consumido if s == obra else _consumido(s, al) for s in surte})
            if ve_todas
            else None
        ),
        material_entre_obras=(
            MaterialEntreObras(
                a_la_vista,
                _entre_obras(obra, a_la_vista, al),
                almacenes.a_quien_surte(obra) if ve_todas else None,
            )
            if len(surte) > 1
            else None
        ),
        devengados=devengados,
        nomina=nomina,
    )


@dataclass(frozen=True)
class _Consumido:
    """Lo consumido de una obra: el consumo del libro y las compras previas descontadas."""

    con_partida: Decimal
    sin_partida: Decimal
    compras_previas: previas.Importes


def _consumido(obra, al) -> _Consumido:
    consumo, faltante_inicial = _consumo(obra, al=al)
    de_antes = previas.importes(obra, al)
    return _Consumido(
        con_partida=sum(consumo.values(), de_antes.con_partida),
        sin_partida=faltante_inicial + de_antes.sin_partida,
        compras_previas=de_antes,
    )


def _cuadre(obra, al, de_cada_una: dict[Obra, _Consumido]) -> Cuadre:
    """El del almacén de la obra, con lo consumido de cada una de las que surte."""
    del_libro = libro.cuadre(obra, al)
    de_antes = [c.compras_previas for c in de_cada_una.values()]
    return Cuadre(
        comprado=del_libro.comprado,
        traspasos=del_libro.traspasos,
        ajustes=del_libro.ajustes - sum(p.descontado for p in de_antes),
        en_almacen=del_libro.en_almacen,
        compras_previas=sum((p.comprado for p in de_antes), CERO),
        consumido=sum((c.con_partida + c.sin_partida for c in de_cada_una.values()), CERO),
        pagado=sum((pagos.pagado_en_la_obra(suya, al) for suya in de_cada_una), CERO),
    )


def _entre_obras(obra, a_la_vista: list[Obra], al) -> list[DelInsumoEnLaObra]:
    """Lo de cada insumo en cada una de `a_la_vista`, por el nombre del insumo y en el orden de
    ellas. Lo nombra la ficha de `obra` o, si no la tiene, la de otra de `a_la_vista`: cómo lo
    describe una obra que quien pregunta no ve solo sale si ninguna de las suyas tiene la clave (su
    parte, en partes iguales, del faltante de algo que nadie recibió)."""
    por_par = libro.entre_obras(a_la_vista, al)
    claves = {clave for _, clave in por_par}
    de_las_que_ve = Case(When(obra__in=a_la_vista, then=0), default=1)
    una_por_clave = (
        almacenes.todas_las_fichas(obra)
        .filter(clave__in=claves)
        .order_by("clave", de_las_que_ve, *almacenes.la_que_representa(obra))
        .distinct("clave")
    )
    fichas = Insumo.objects.filter(pk__in=una_por_clave.values("pk"))
    return [
        DelInsumoEnLaObra(
            ficha, suya, del_par.entro, del_par.uso, del_par.tomo, del_par.importe_de_lo_que_tomo
        )
        for ficha in fichas.order_by("descripcion", "clave")
        for suya in a_la_vista
        if (del_par := por_par.get((suya.pk, ficha.clave)))
    ]


def _indirectos(obra, cargado, *, con_bolsa: bool) -> RenglonDelCosto | None:
    """El renglón de la bolsa de indirectos: su total, sin ganado, contra lo `cargado` (a la fecha
    del reporte); None si el % es cero y no hay nada cargado. A quien no ve la bolsa de la obra
    (`con_bolsa`), su nota no la nombra."""
    if not (obra.porcentaje_de_indirectos or cargado.total):
        return None
    return RenglonDelCosto(
        notas.INDIRECTOS,
        bolsa_de_indirectos.total(obra),
        None,
        cargado.total,
        notas.DE_INDIRECTOS if con_bolsa else notas.DE_INDIRECTOS_SIN_LA_BOLSA,
    )


@dataclass(frozen=True, kw_only=True)
class DeLaPartida(RenglonDelCosto):
    """Una partida de control en su lote (sin lote en urbanización): su presupuesto, el paso
    validado al día `al`, lo ganado y su costo real atribuible (consumo y devengado). La memo
    `mano_de_obra` es lo ganado de mano de obra por los cambios de paso hasta ese día que no
    hizo un contratista: lo capturado sin la marca de un contratista y el saldo inicial si ese
    día no está en el alcance de un contrato con contratista. None si ese día lo está y no tiene
    nada de eso. Con `al` de hoy son los mismos cambios que suma el valor ganado de mano de obra
    (`nomina.valor_ganado`, donde está su costo real), que no tiene fecha y lee el alcance de
    hoy; a una fecha pasada, el saldo inicial de lo que después tomó un contratista cuenta aquí
    y no en nómina, por decisión (#792): cada pantalla con su fecha.
    Una pareja que ya no es de la vigente solo sale
    si tiene costo, con presupuesto y ganado en cero: `retirada` si la partida ya no está en la
    vigente, o `lote_anterior` si sigue en ella pero una versión la movió a otro lote o fuera de
    los lotes (lo ya cargado conserva el suyo)."""

    partida: PartidaDeControl
    lote: Lote | None
    paso: int
    mano_de_obra: Decimal | None
    retirada: bool
    lote_anterior: bool = False

    @property
    def fuera_de_la_vigente(self) -> bool:
        return self.retirada or self.lote_anterior


@dataclass(frozen=True)
class SumaDePartidas(RenglonDelCosto):
    """La suma de unas filas del reporte por partida (el total o el subtotal de un grupo), con su
    memo de mano de obra ganada."""

    mano_de_obra: Decimal = CERO


def _suma(nombre: str, filas) -> SumaDePartidas:
    return SumaDePartidas(
        nombre,
        sum((r.presupuesto for r in filas), CERO),
        sum((r.ganado for r in filas), CERO),
        sum((r.real for r in filas), CERO),
        mano_de_obra=sum((r.mano_de_obra or CERO for r in filas), CERO),
    )


@dataclass(frozen=True)
class PorPartida:
    obra: Obra
    al: datetime.date
    lote: Lote | None  # el filtro, si lo hay
    presupuesto: Presupuesto | None
    tipo: tipo_de_presupuesto.TipoDePresupuesto | None  # el filtro por tipo (`Presupuesto.tipo`)
    partidas: list[DeLaPartida]
    # Los renglones de la vigente sin partida de control (del filtro), por presupuesto y lote:
    # su importe no está aquí.
    sin_partida: list[SinPartidaDelPresupuesto]
    # Las mismas filas por presupuesto › lote (`_por_presupuesto_y_lote`).
    grupos: list[Grupo]
    # False: quien pregunta no ve la bolsa, y `notas.por_partida` no la nombra. Ninguna cifra la
    # lleva.
    con_bolsa: bool

    @property
    def filtrado(self) -> bool:
        """Si la vista es de un tipo, un presupuesto o un lote: ya no es de toda la obra, y ni la
        pantalla ni el Excel llevan ese rótulo."""
        return bool(self.lote or self.presupuesto or self.tipo)

    @property
    def pendientes(self) -> int:
        """Cuántos renglones de la vigente (del filtro) no tienen partida de control."""
        return sum(del_presupuesto.cuenta for del_presupuesto in self.sin_partida)

    @property
    def total(self) -> SumaDePartidas:
        return _suma(notas.TOTAL, self.partidas)

    @property
    def fisico(self) -> Decimal | None:
        """El de las partidas que se ven: las del filtro."""
        entran = (f.presupuesto for f in self.partidas if not f.partida.fuera_de_los_lotes)
        return _fisico(self.total.ganado, sum(entran, CERO))

    @property
    def mano_de_obra(self) -> Decimal:
        return self.total.mano_de_obra


def por_partida(
    obra: Obra,
    al: datetime.date,
    lote: Lote | None = None,
    presupuesto: Presupuesto | None = None,
    tipo: tipo_de_presupuesto.TipoDePresupuesto | None = None,
    *,
    con_bolsa: bool,
) -> PorPartida:
    """Por partida de control vigente de la obra (o del lote, el presupuesto o los presupuestos de
    un tipo, `Presupuesto.tipo`), en el orden del árbol, y luego las parejas con costo que ya no son
    de la vigente (retiradas o de un lote anterior). Los filtros se suman: quien los combina
    (`reportes.views`) decide cuál manda. El real atribuible es el consumo del almacén en la partida
    y el lote de la salida, más las compras previas con esa partida y su lote (sin lo que de ellas
    seguía en el almacén), más lo devengado por un contratista en ella; lo que la vista de la obra
    suma sin partida (el consumo sin partida, la nómina, lo que un contrato ya traía estimado, la
    bolsa) no está.

    El lote de cada fila trae su manzana y su etapa sin otra consulta: una por presupuesto, no
    una por partida."""

    def del_tipo(suyo) -> bool:
        return tipo is None or suyo.tipo == tipo

    elegidos = [
        p
        for p in (
            [presupuesto]
            if presupuesto is not None
            else vigente.lista_de_presupuestos(obra).en_orden
        )
        if del_tipo(p)
    ]

    def del_filtro(lote_pk, presupuesto_de_la_partida) -> bool:
        return (
            (lote is None or lote_pk == lote.pk)
            and (presupuesto is None or presupuesto_de_la_partida == presupuesto)
            and del_tipo(presupuesto_de_la_partida)
        )

    de_cada = _partidas_vigentes(obra)
    vigentes = [p for _, p in de_cada]
    filtradas = [p for pre, p in de_cada if del_filtro(p.lote_id, pre)]
    contratos = devengado.de_la_obra(obra, al)
    de_contratista = {par for del_contrato in contratos for par in del_contrato.alcance}
    propios = _pasos_propios(filtradas, al, de_contratista)
    real = _real_por_partida(obra, al, contratos)
    # Los lotes con su ficha, en el orden del árbol: nombran a las vigentes y ordenan los grupos.
    lotes = {suyo.pk: suyo for pre in elegidos for suyo in vigente.lotes(pre)}
    filas = []
    for partida, por_tipo, paso in _con_paso(filtradas, al):
        par = (partida.pk, partida.lote_id)
        importe = sum(por_tipo.values(), CERO)
        propio = propios.get(par)
        filas.append(
            DeLaPartida(
                nombre=str(partida),
                presupuesto=importe,
                ganado=_ganado(importe, paso),
                real=real.get(par, CERO),
                partida=partida,
                lote=lotes.get(partida.lote_id, partida.lote),
                paso=paso,
                mano_de_obra=(
                    None
                    if propio is None and par in de_contratista
                    else _ganado(por_tipo[TipoDeInsumo.MANO_DE_OBRA], propio or 0)
                ),
                retirada=False,
            )
        )
    en_la_vigente = {(p.pk, p.lote_id) for p in vigentes}
    filas += _fuera_de_la_vigente(
        obra,
        {par: r for par, r in real.items() if r and par not in en_la_vigente},
        {p.pk for p in vigentes},
        del_filtro,
    )
    return PorPartida(
        obra=obra,
        al=al,
        lote=lote,
        presupuesto=presupuesto,
        tipo=tipo,
        partidas=filas,
        sin_partida=_sin_partida(elegidos, lote),
        grupos=_por_presupuesto_y_lote(filas, elegidos, lotes),
        con_bolsa=con_bolsa,
    )


def _por_presupuesto_y_lote(filas, presupuestos, lotes: dict[int, Lote]) -> list[Grupo]:
    """Las filas por presupuesto, en el orden de `presupuestos`, y en cada uno por lote, en el
    orden del árbol (`lotes`, los vigentes): un lote que ya no lo es (lo que se le cargó) va
    después, rotulado «· retirado», y lo que no tiene lote en un presupuesto con lotes, al final,
    «Fuera de los lotes». Un presupuesto sin lotes no se parte. Lo de fuera de la vigente (al
    final de `filas`) se junta con su lote. Cada grupo y subgrupo lleva su suma; la etiqueta del
    de un presupuesto es su nombre con su tipo (`Presupuesto.nombre_con_tipo`)."""
    otros = {f.lote.pk: f.lote for f in filas if f.lote is not None}

    def del_lote(clave) -> str:
        if clave is None:
            return de_partidas.FUERA_DE_LOS_LOTES
        return lotes[clave].nombre if clave in lotes else f"{otros[clave].nombre}{RETIRADO}"

    grupos = []
    for grupo in agrupar(
        filas,
        lambda f: f.partida.presupuesto.pk,
        orden=[p.pk for p in presupuestos],
    ):
        presupuesto = grupo.filas[0].partida.presupuesto
        subgrupos = ()
        if presupuesto.nivel_de_lotificacion is not None:
            por_lote = agrupar(
                grupo.filas,
                lambda f: None if f.lote is None else f.lote.pk,
                etiqueta=del_lote,
                orden=list(lotes),
                subtotal=lambda suyas: _suma("", suyas),
            )
            subgrupos = tuple(sin_clave_al_final(por_lote))
        grupos.append(
            Grupo(
                grupo.clave,
                presupuesto.nombre_con_tipo,
                grupo.filas,
                subtotal=_suma("", grupo.filas),
                subgrupos=subgrupos,
            )
        )
    return grupos


@dataclass(frozen=True)
class AntesDeLaApp:
    """Lo de antes de la app: el ganado del saldo inicial de avance frente a las compras previas
    (lo comprado, menos lo que de ellas seguía en el almacén al hacer el inventario inicial), la
    nómina previa, las cuotas de mano de obra de los meses que terminaron antes de la fecha de
    corte, el consumo previo del inventario inicial (el faltante al contar), lo que los
    contratos ya traían estimado a su fecha de alta y los gastos indirectos con fecha anterior a
    la fecha de corte."""

    ganado: Decimal
    compras_previas: Decimal  # lo comprado
    descontado: Decimal  # lo que de ellas seguía en el almacén al hacer el inventario inicial
    nomina_previa: Decimal
    cuotas: Decimal
    inventario_inicial: Decimal
    ya_estimado: Decimal
    gastos_indirectos: Decimal

    @property
    def real(self) -> Decimal:
        return (
            self.compras_previas
            - self.descontado
            + self.nomina_previa
            + self.cuotas
            + self.inventario_inicial
            + self.ya_estimado
            + self.gastos_indirectos
        )


@dataclass(frozen=True)
class DeLaSemana:
    """Una fila de la vista por semana: lo ganado y lo real de la semana (o de antes de la app,
    con `semana` None), los acumulados hasta ella y sus porcentajes: `fisico`, el ganado entre el
    importe de las partidas (el de Avance; None sin importe), y `de_costo`, el real entre el
    presupuesto total (`PorSemana.presupuesto`)."""

    semana: semanas.Semana | None
    ganado: Decimal
    real: Decimal
    ganado_acumulado: Decimal
    real_acumulado: Decimal
    fisico: Decimal | None
    de_costo: Decimal

    @property
    def diferencia(self) -> Decimal:
        return self.real - self.ganado


@dataclass(frozen=True)
class PorSemana:
    obra: Obra
    al: datetime.date
    # El de la vista de la obra: la explosión de los presupuestos vigentes sin `(%)mo`, más el
    # total de la bolsa al centavo (a quien la ve) y la bolsa de indirectos.
    presupuesto: Decimal
    # El total de la bolsa de indirectos, ya en `presupuesto`; None si la vista de la obra no
    # lleva su renglón (el % en cero y nada cargado), y `notas.por_semana` no la nombra.
    indirectos: Decimal | None
    importe_de_las_partidas: Decimal  # la base del % físico (`vigente.importes_del_fisico`)
    no_entra: Decimal  # lo que no entra en esa base, sin la bolsa: `notas.por_semana` lo avisa
    antes_de_la_app: AntesDeLaApp
    filas: list[DeLaSemana]  # la de antes de la app primero; luego cada semana, en orden
    con_bolsa: bool  # False: quien pregunta no la ve, y `notas.por_semana` no la nombra

    @property
    def total(self) -> RenglonDelCosto:
        """El de la vista de la obra: lo que acumula la última fila."""
        ultima = self.filas[-1]
        return RenglonDelCosto(
            notas.TOTAL, self.presupuesto, ultima.ganado_acumulado, ultima.real_acumulado
        )

    @property
    def fisico(self) -> Decimal | None:
        return self.filas[-1].fisico


def por_semana(obra: Obra, al: datetime.date, *, con_bolsa: bool) -> PorSemana:
    """De la primera semana de la obra con dato (consumo, devengado, nómina, cuotas, bolsa recibida,
    indirectos o avance) a la que contiene `al`, sin saltar las que no tienen nada. El ganado de
    una semana es el de los cambios de paso capturados en ella (por fecha de captura), al importe de
    cada partida que entra en el % físico; el real, el consumo con partida por fecha de registro, lo
    devengado por fecha de captura, la nómina de la semana, las cuotas del mes que termina en ella
    (las de un mes que terminó antes de la fecha de corte van a lo de antes de la app), lo recibido
    de la bolsa y de los artículos de indirectos por fecha de recepción (aunque sea anterior a la
    fecha de corte) y los gastos indirectos por su fecha (los de antes de la fecha de corte van a lo
    de antes de la app). Lo de antes de la app entra a los acumulados y a ninguna semana; la última
    fila acumula lo mismo que la vista de la obra al mismo día. El % de costo divide entre el
    presupuesto total de la vista de la obra: la explosión sin `(%)mo`, más el total de la bolsa
    al centavo, leído de la misma explosión y sin lo comprometido (`bolsa.total_de`), y la bolsa
    de indirectos.

    `con_bolsa=False`, a quien no la ve: el real, sin lo recibido de ella, que tampoco abre
    semana, y el presupuesto total sin ella; los indirectos y el % físico no cambian."""
    del_fisico = [vigente.importes_del_fisico(p) for p in vigente.presupuestos(obra)]
    entran = {pk: suyo for cada in del_fisico for pk, suyo in cada.entran.items()}
    todas = [partida for partida in _partidas_de(obra) if partida.pk in entran]
    importe = {(partida.pk, partida.lote_id): entran[partida.pk] for partida in todas}
    del_saldo = CERO
    ganado: dict[semanas.Semana, Decimal] = {}
    for par, cambios in capturas.cambios_de_paso(todas, al=al).items():
        neto_del_dia: dict[datetime.date, int] = {}  # los puntos de paso que cuentan, por día
        for cambio in cambios:
            if cambio.origen is capturas.Origen.SALDO_INICIAL:
                del_saldo += _ganado(importe.get(par, CERO), cambio.incremento)
            elif cambio.origen.cuenta:
                neto_del_dia[cambio.fecha] = neto_del_dia.get(cambio.fecha, 0) + cambio.incremento
        for dia, puntos in neto_del_dia.items():
            if puntos:  # el día que deja la pareja en el mismo paso no abre semana
                monto = _ganado(importe.get(par, CERO), puntos)
                semana = semanas.de(obra, dia)
                ganado[semana] = ganado.get(semana, CERO) + monto

    real, faltante_inicial = _consumo_por_semana(obra, al)
    recibido = recepciones.valuado(obra, al)
    cargado = bolsa_de_indirectos.cargado_al(obra, al, recibido=recibido)
    por_dia = [devengado.por_dia(obra, al), cargado.recibido]
    if con_bolsa:
        por_dia.append(recibido.bolsa_por_dia)
    for dia, monto in (fila for de_la_fuente in por_dia for fila in de_la_fuente.items()):
        semana = semanas.de(obra, dia)
        real[semana] = real.get(semana, CERO) + monto
    ultima = semanas.de(obra, al)
    for semana, monto in semanal.por_semana(obra, ultima).items():
        real[semana] = real.get(semana, CERO) + monto
    cuotas_de_antes = _a_su_semana(obra, cuotas.por_ultimo_dia(obra, al), real)
    gastos_de_antes = _a_su_semana(obra, cargado.gastos, real)

    compras_previas = previas.importes(obra, al)
    antes = AntesDeLaApp(
        ganado=del_saldo,
        compras_previas=compras_previas.comprado,
        descontado=compras_previas.descontado,
        nomina_previa=previa.monto_al(obra, al),
        cuotas=cuotas_de_antes,
        inventario_inicial=faltante_inicial,
        ya_estimado=sum((d.ya_estimado for d in devengado.de_la_obra(obra, al)), CERO),
        gastos_indirectos=gastos_de_antes,
    )
    de_indirectos = _indirectos(obra, cargado, con_bolsa=con_bolsa)
    indirectos = de_indirectos.presupuesto if de_indirectos else None
    sin_la_bolsa, de_la_bolsa = _explosion(obra)
    total = sin_la_bolsa + (de_la_bolsa if con_bolsa else CERO) + (indirectos or CERO)
    de_las_partidas = sum(entran.values(), CERO)
    filas = []

    def fila(semana, de_la_semana: Decimal, real_de_la_semana: Decimal) -> None:
        anterior = filas[-1] if filas else None
        ganado_acumulado = de_la_semana + (anterior.ganado_acumulado if anterior else CERO)
        real_acumulado = real_de_la_semana + (anterior.real_acumulado if anterior else CERO)
        filas.append(
            DeLaSemana(
                semana=semana,
                ganado=de_la_semana,
                real=real_de_la_semana,
                ganado_acumulado=ganado_acumulado,
                real_acumulado=real_acumulado,
                fisico=_fisico(ganado_acumulado, de_las_partidas),
                de_costo=real_acumulado * 100 / total if total else CERO,
            )
        )

    fila(None, antes.ganado, antes.real)
    con_dato = [s for s in (*ganado, *real) if s <= ultima]
    if con_dato:
        semana = min(con_dato)
        while semana <= ultima:
            fila(semana, ganado.get(semana, CERO), real.get(semana, CERO))
            semana = semana.siguiente()
    return PorSemana(
        obra=obra,
        al=al,
        presupuesto=total,
        indirectos=indirectos,
        importe_de_las_partidas=de_las_partidas,
        no_entra=sum((cada.no_entra for cada in del_fisico), CERO),
        antes_de_la_app=antes,
        filas=filas,
        con_bolsa=con_bolsa,
    )


def _a_su_semana(
    obra, por_dia: dict[datetime.date, Decimal], real: dict[semanas.Semana, Decimal]
) -> Decimal:
    """Suma a `real` cada monto de `por_dia` en la semana de su día, salvo los de antes de la fecha
    de corte de la obra, que no van a ninguna semana: devuelve su suma, que es de antes de la
    app."""
    de_antes = CERO
    for dia, monto in por_dia.items():
        if dia < obra.fecha_de_corte:
            de_antes += monto
        else:
            semana = semanas.de(obra, dia)
            real[semana] = real.get(semana, CERO) + monto
    return de_antes


def _consumo(obra, *, al) -> tuple[dict[tuple[int, int | None], Decimal], Decimal]:
    """El consumo del almacén hasta `al` (`libro.consumo`): por imputación con partida,
    y aparte el faltante del inventario inicial, que el libro da con la imputación vacía y que
    es de la obra, sin partida de control."""
    por_imputacion = libro.consumo(obra, al=al)
    return por_imputacion, por_imputacion.pop((None, None), CERO)


def _consumo_por_semana(obra, al) -> tuple[dict[semanas.Semana, Decimal], Decimal]:
    """El consumo con partida de cada semana de la obra con movimientos hasta `al`, por fecha
    local de registro, aunque sumen cero (`libro.consumo_por_dia`: una consulta, con pocas
    semanas o con muchas); y aparte el faltante del inventario inicial, que es de antes de la
    app. Cada salida cae en su semana, también la registrada antes de la de la fecha de corte
    (la fecha de corte se movió después)."""
    del_libro = libro.consumo_por_dia(obra, al=al)
    por_semana: dict[semanas.Semana, Decimal] = {}
    for dia, monto in del_libro.con_partida.items():
        semana = semanas.de(obra, dia)
        por_semana[semana] = por_semana.get(semana, CERO) + monto
    return por_semana, del_libro.faltante_inicial


def _real_por_partida(obra, al, contratos) -> dict[tuple[int, int | None], Decimal]:
    """El costo real atribuible a cada (pk de la partida, pk del lote) al día `al`, con lo
    devengado en los `contratos` (`devengado.de_la_obra` a ese día); el faltante del inventario
    inicial no es de ninguna."""
    real, _ = _consumo(obra, al=al)
    atribuible = [
        *previas.importes(obra, al).por_partida.items(),
        *(par_e_importe for d in contratos for par_e_importe in d.por_partida.items()),
    ]
    for par, importe in atribuible:
        real[par] = real.get(par, CERO) + importe
    return real


def _fuera_de_la_vigente(obra, real, vigentes: set[int], del_filtro) -> list[DeLaPartida]:
    """Las parejas con costo que ya no están en la vigente, por nombre, si son del filtro: de una
    partida retirada o de una vigente (`vigentes`, sus pk) en el lote que tenía antes."""
    if not real:
        return []
    partidas = vigente.partidas_de_la_obra(obra).in_bulk({partida for partida, _ in real})
    lotes = Lote.objects.select_related(*vigente.para_nombrar(lote=""), "manzana", "etapa").in_bulk(
        {lote for _, lote in real if lote is not None}
    )
    filas = [
        DeLaPartida(
            nombre=partidas[partida].en(lotes.get(lote)),
            presupuesto=CERO,
            ganado=CERO,
            real=importe,
            partida=partidas[partida],
            lote=lotes.get(lote),
            paso=0,
            mano_de_obra=None,
            retirada=partida not in vigentes,
            lote_anterior=partida in vigentes,
            nota=(
                notas.lote_anterior(partidas[partida].lote)
                if partida in vigentes
                else notas.RETIRADA
            ),
        )
        for (partida, lote), importe in real.items()
        if del_filtro(lote, partidas[partida].presupuesto)
    ]
    return sorted(filas, key=lambda r: r.nombre)


def _partidas_vigentes(obra) -> list[tuple[Presupuesto, PartidaDeControl]]:
    """Las partidas de control vigentes de la obra con su presupuesto, en el orden en que se
    muestran los presupuestos (`vigente.lista_de_presupuestos`: el de los grupos y las filas de la
    vista por partida, en la pantalla y en el Excel, el mismo de su filtro) y, en cada uno, del
    árbol."""
    return [
        (presupuesto, partida)
        for presupuesto in vigente.lista_de_presupuestos(obra).en_orden
        for partida in vigente.partidas(presupuesto)
    ]


def _partidas_de(obra) -> list[PartidaDeControl]:
    return [p for _, p in _partidas_vigentes(obra)]


def _por_tipo_de_insumo(partidas) -> dict[PartidaDeControl, dict[TipoDeInsumo, Decimal]]:
    """El importe explotado de cada partida por tipo de insumo, sin lo que va en `(%)mo` (que es
    de la bolsa), en el orden en que vienen."""
    por_partida = {}
    for partida, explosion in vigente.explosion_por_partida(partidas).items():
        por_tipo = por_partida[partida] = dict.fromkeys(TipoDeInsumo, CERO)
        for explotado in explosion:
            if not explotado.insumo.es_porcentaje:
                tipo = _DE_OPUS.get(explotado.insumo.tipo, TipoDeInsumo.MATERIALES_Y_EQUIPO)
                por_tipo[tipo] += explotado.importe
    return por_partida


def _pasos_propios(partidas, al, de_contratista) -> dict[tuple[int, int | None], int]:
    """Por (pk de la partida, pk del lote), los puntos de paso hasta el día `al` de lo que no
    hizo un contratista: los cambios sin su marca, como quedaron al capturar, y el saldo inicial
    (que no la lleva) si ese día no está en el alcance de un contrato (`de_contratista`). Solo
    las parejas con alguno. Una consulta. La misma regla que `nomina.valor_ganado`, que pregunta
    el alcance de hoy: con `al` de hoy cuentan lo mismo; a una fecha pasada, el saldo de lo que
    después tomó un contratista cuenta aquí y no allá, por decisión (#792)."""
    propios = {}
    for par, cambios in capturas.cambios_de_paso(partidas, al=al).items():
        suyos = [
            cambio.incremento
            for cambio in cambios
            if not cambio.de_contratista
            and (cambio.origen is not capturas.Origen.SALDO_INICIAL or par not in de_contratista)
        ]
        if suyos:
            propios[par] = sum(suyos)
    return propios


def _con_paso(partidas, al):
    """Cada partida con su importe por tipo de insumo (`_por_tipo_de_insumo`) y su paso validado
    al día `al`, en el orden en que vienen. Una fuera de los lotes no gana: sin lote no se le
    captura, así que su paso es 0."""
    pasos = capturas.pasos(partidas, al=al)
    for partida, por_tipo in _por_tipo_de_insumo(partidas).items():
        paso = pasos.get((partida.pk, partida.lote_id), 0)
        yield partida, por_tipo, paso


def _ganado(importe: Decimal, paso: int) -> Decimal:
    """Lo que se gana de un importe a un paso (o con un incremento de paso)."""
    return importe * paso / 100


def _fisico(ganado: Decimal, importe: Decimal) -> Decimal | None:
    """El % físico (`CONTEXT.md`): lo ganado entre el importe de las partidas que cuentan en él, sin
    las que quedaron fuera de los lotes (`vigente.importes_del_fisico`); None sin importe."""
    return ganado * 100 / importe if importe else None


def _presupuesto_y_ganado(
    obra, al
) -> tuple[dict[TipoDeInsumo, Decimal], dict[TipoDeInsumo, Decimal], Decimal]:
    """Por tipo de insumo, el presupuesto de las partidas vigentes y su ganado al día `al`; y
    aparte, el importe de las que entran en el % físico (`_fisico`)."""
    presupuesto = dict.fromkeys(TipoDeInsumo, CERO)
    ganado = dict.fromkeys(TipoDeInsumo, CERO)
    del_fisico = CERO
    for partida, por_tipo, paso in _con_paso(_partidas_de(obra), al):
        for tipo, importe in por_tipo.items():
            presupuesto[tipo] += importe
            ganado[tipo] += _ganado(importe, paso)
        if not partida.fuera_de_los_lotes:
            del_fisico += sum(por_tipo.values(), CERO)
    return presupuesto, ganado, del_fisico


def _explosion(obra) -> tuple[Decimal, Decimal]:
    """De la explosión de los presupuestos vigentes enteros, leída una vez: su importe sin lo que
    va en `(%)mo` y el total de la bolsa al centavo (`bolsa.total_de`, sin leer lo comprometido
    ni explotar otra vez)."""
    explotados = [
        explotado
        for presupuesto in vigente.presupuestos(obra)
        for explotado in vigente.explosion_del_presupuesto(presupuesto)
    ]
    sin_la_bolsa = sum((e.importe for e in explotados if not e.insumo.es_porcentaje), CERO)
    return sin_la_bolsa, bolsa.total_de(explotados)


def _nomina(obra, al) -> Nomina:
    ultima = semanas.de(obra, al)
    pagado = semanal.por_semana(obra, ultima)
    return Nomina(
        previa=previa.monto_al(obra, al),
        semanales=sum(pagado.values(), CERO),
        hasta_la_semana=ultima,
        cuotas=sum(cuotas.por_ultimo_dia(obra, al).values(), CERO),
    )

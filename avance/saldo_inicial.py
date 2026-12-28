"""Saldo inicial de avance: el paso de cada partida de control en cada lote (en urbanización, en
el presupuesto) al empezar el día de corte de una obra en curso. Las obras nuevas arrancan en 0
y no lo necesitan. Como el inventario inicial: opcional y uno por obra.

    se_puede_abrir(obra) -> bool              # sin saldo y sin capturas de avance
    abrir(quien, obra) -> SaldoInicialDeAvance
    de(obra) -> SaldoInicialDeAvance | None   # el abierto o el cerrado
    abierto(obra) -> bool                     # ¿se está capturando? Nadie captura avance
    filas(presupuesto, lote=None) -> [PartidaEnElSaldo]  # el lote en el orden del presupuesto
    guardar(presupuesto, lote, {partida: valor}, mostrado=None, del_atajo=()) -> Guardado
                                              # un %, una cantidad o None; valida con sus `filas` y
                                              # rechaza solo la partida que otra persona cambió
    lo_que_dice(guardado) -> (paso, cantidad) # con lo que se compara una partida
    del_lote_anterior(presupuesto, lote) -> {partida: paso}  # lo guardado, casado por posición
    hay_guardado(presupuesto, lote) -> bool   # ¿tiene algo guardado el lote? Solo eso se copia
    vecinos(presupuesto, lote) -> (anterior, siguiente)       # en el orden del presupuesto
    panorama(obra) -> Panorama                # sus ubicaciones (cada lote, o el presupuesto sin
                                              # lotes, y si falta) y sus pendientes
    pendientes_de_la_obra(obra) -> [PendientesDelPresupuesto]  # las que no dejan cerrar
    por_que_aun_no_se_cierra(obra) -> str | None  # antes de la fecha de corte
    cerrar(quien, obra) -> Cierre             # las capturas creadas y cuántas se omitieron

Control de obra lo abre, a lo más uno por obra y solo si la obra no tiene capturas de avance;
mientras está abierto nadie captura avance en la obra (`avance.capturas` lo pregunta con la obra
bloqueada). Se captura lote por lote (sin lotes, el presupuesto), se guarda las veces que haga
falta y se retoma: cada partida arranca en 0. Cada partida se guarda en % o, si tiene medida del
avance en el lote (`vigente.medidas`), en la cantidad acumulada hecha, que las reglas convierten
al % (`reglas.porcentaje_de`, ADR 0031): el paso guarda ese % y la instantánea de la cantidad, el
total y la unidad. Lo que no se toca conserva lo guardado, también su instantánea aunque una
versión nueva haya cambiado el total. La pantalla manda lo que mostraba cada partida al abrirla:
la que la persona no tocó no se reescribe, y la que otra persona cambió mientras tanto se rechaza
sola (`cuentas.lo_mostrado`, spec #186). Las pendientes para control de obra no se
guardan, y mientras la obra tenga alguna no se cierra: su avance acabaría capturado con la fecha
de hoy, contando en un periodo. Por revisar, en las partidas de control, dice cómo se resuelve
cada una: algunas las resuelve control de obra ahí y otras, otra versión del presupuesto. Tampoco
se cierra antes de la fecha de corte de la obra: así el saldo siempre queda antes que
cualquier captura posterior al corte.

Al cerrarlo, una sola vez, cada partida × lote con paso mayor que 0 queda como una captura de
avance con la fecha de corte de la obra, la marca de saldo inicial y la instantánea que se guardó
en el saldo (no una recalculada con el total vigente), sin foto ni motivo;
lo que una versión nueva haya retirado o movido mientras tanto se omite y se dice
cuánto (`avance.reglas`); lo que dejó fuera de los lotes queda pendiente, y no deja cerrar.
Cerrado no se reabre: lo que falte se corrige con capturas, con la
fecha de hoy. El saldo inicial no cuenta en ningún periodo, y no marca nada como ya estimado al
cliente.

El candado es la obra, como único candado de la operación (ADR 0010), el mismo de
`capturas.capturar`: abrir y capturar no se cruzan. Quién lo abre, captura y cierra lo decide la
vista (`EDITAR_LOTES`).
"""

from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from avance import reglas
from avance.models import (
    CapturaDeAvance,
    PasoDelSaldoInicial,
    SaldoInicialDeAvance,
    campos_de_la_medida,
)
from cuentas import historial
from cuentas.fechas import fecha
from cuentas.lo_mostrado import NO_SE_SABE, Juicio, juzgar
from obras.models import Obra
from presupuesto import vigente
from presupuesto.models import Lote, PartidaDeControl, Presupuesto


class SaldoRechazado(Exception):
    """No se puede abrir, capturar o cerrar el saldo inicial; el mensaje es para quien lo
    intentó."""


def se_puede_abrir(obra) -> bool:
    """¿Lo puede abrir control de obra? Solo si la obra no tiene saldo ni capturas de avance."""
    return _por_que_no_se_abre(obra) is None


@transaction.atomic
def abrir(quien, obra) -> SaldoInicialDeAvance:
    _bloquear(obra)
    if motivo := _por_que_no_se_abre(obra):
        raise SaldoRechazado(motivo)
    saldo = SaldoInicialDeAvance.objects.create(obra=obra, abierto_por=quien)
    historial.registrar(
        quien, f"Abrió el saldo inicial de avance de {obra}.", detalle={"obra": obra.pk}
    )
    return saldo


def de(obra) -> SaldoInicialDeAvance | None:
    return SaldoInicialDeAvance.objects.filter(obra=obra).first()


def abierto(obra) -> bool:
    return SaldoInicialDeAvance.objects.filter(obra=obra, cerrado_en__isnull=True).exists()


@dataclass
class PartidaEnElSaldo:
    """Una partida del lote con lo guardado en el saldo, su medida del avance y si está
    pendiente."""

    partida: PartidaDeControl
    paso: int  # el guardado; 0 si aún no se guarda
    pendiente: bool = False  # pendiente para control de obra: no entra en el saldo
    # La de hoy en el lote (`vigente.medidas`), contra la que se captura en cantidad; None: en %.
    medida: vigente.Medida | None = None
    # Lo guardado, con la instantánea si se guardó en cantidad; None si aún no se guarda.
    guardado: PasoDelSaldoInicial | None = None

    @property
    def en_cantidad(self) -> bool:
        """¿Lo guardado se capturó en cantidad? Trae su instantánea."""
        return self.guardado is not None and self.guardado.medida_total is not None


def filas(presupuesto: Presupuesto, lote: Lote | None = None) -> list[PartidaEnElSaldo]:
    """Las partidas vigentes del lote (None sin lotes) en el orden del presupuesto, con lo
    guardado en el saldo inicial de la obra y su medida del avance en el lote."""
    lote_pk = lote.pk if lote else None
    del_lote = PartidaDeControl.objects.filter(presupuesto=presupuesto, lote=lote_pk)
    suyas = vigente.partidas(presupuesto, solo=del_lote.values_list("pk", flat=True))
    no_entran = vigente.pendientes(suyas)
    medidas = vigente.medidas((p, lote_pk) for p in suyas)
    guardados = {
        g.partida_id: g
        for g in PasoDelSaldoInicial.objects.filter(
            saldo__obra=presupuesto.obra_id, lote=lote_pk, partida__in=[p.pk for p in suyas]
        )
    }
    return [
        PartidaEnElSaldo(
            p,
            guardados[p.pk].paso if p.pk in guardados else 0,
            p.pk in no_entran,
            medidas.get((p.pk, lote_pk)),
            guardados.get(p.pk),
        )
        for p in suyas
    ]


def lo_que_dice(guardado: PasoDelSaldoInicial | None) -> tuple[int, Decimal | None]:
    """Lo que dice una partida: su % y su cantidad hecha, si se guardó en cantidad. La que nunca
    se guardó dice 0 %. El total no entra: una versión nueva no es un cambio de otra persona."""
    return (guardado.paso, guardado.medida_cantidad) if guardado else (0, None)


@dataclass(frozen=True)
class Guardado:
    """Lo que hizo `guardar`."""

    juicios: dict[int, Juicio]  # de cada partida que vino, por su pk
    guardo: bool  # ¿quedó algo de este envío?

    @property
    def cambiaron(self) -> list[int]:
        """Las que no se guardaron porque otra persona las cambió."""
        return [pk for pk, juicio in self.juicios.items() if juicio is Juicio.OTRO_LO_CAMBIO]


@transaction.atomic
def guardar(
    presupuesto: Presupuesto,
    lote: Lote | None,
    valores: dict,
    mostrado: Mapping[int, tuple[int, Decimal | None]] | None = None,
    del_atajo: Collection[int] = (),
) -> Guardado:
    """Guarda el valor de cada partida (o su pk) del lote; las que no vienen conservan el suyo.

    El valor es un % entero de 0 a 100, la cantidad acumulada hecha (`reglas.Cantidad`), que se
    convierte al % de la medida del avance de la partida en el lote (`reglas.porcentaje_de`) y
    queda con su instantánea, o None: conserva lo guardado (0 si aún no se guarda), con su
    instantánea aunque una versión nueva haya cambiado el total. Un % no lleva instantánea.

    Valida con las filas del lote (`filas`, con sus medidas), que arma antes de tomar el candado de
    la obra: bajo él no se lee el presupuesto. Lo guardado que se conserva se vuelve a leer bajo
    el candado: lo que otra persona guardó en el lote mientras tanto no se pisa con lo que se leyó
    antes.

    `mostrado`: lo que la pantalla decía de cada partida al abrirla (`lo_que_dice`, por su pk).
    También bajo el candado, cada una se juzga entera, en % y en cantidad
    (`cuentas.lo_mostrado.juzgar`): la que no se tocó conserva lo guardado, y la que otra persona
    cambió a otra cosa no se guarda y se devuelve como tal. La que no trae lo mostrado se guarda
    como llega. `del_atajo`: los pk de las que llenó un atajo de la pantalla; lo pidió la persona,
    así que la que otra cambió se rechaza aunque el atajo le ponga lo mismo que mostraba.

    Salvo esas, todo o nada: `SaldoRechazado` si una partida no es del lote o está pendiente, si un
    valor no es un % o si una cantidad es para una partida sin medida."""
    del_lote = filas(presupuesto, lote)
    obra = _bloquear(presupuesto.obra)
    saldo = _abierto(obra)
    lote_pk = lote.pk if lote else None
    por_pk = {fila.partida.pk: fila for fila in del_lote}
    guardados = {
        g.partida_id: g
        for g in PasoDelSaldoInicial.objects.filter(saldo=saldo, lote=lote_pk, partida__in=por_pk)
    }
    nombre = lote.nombre if lote else presupuesto.nombre
    juicios, por_escribir, guardo = {}, {}, False
    for partida, valor in valores.items():
        fila = por_pk.get(vigente.pk_de(partida))
        if fila is None:
            raise SaldoRechazado(f"«{partida}» no es de {nombre}.")
        if fila.pendiente:
            raise SaldoRechazado(
                f"«{fila.partida.nombre}» está pendiente para control de obra: no entra en el "
                "saldo inicial."
            )
        pk = fila.partida.pk
        guardado = guardados.get(pk)
        ahora = lo_que_dice(guardado)
        if valor is None:
            campos, llega, juicio = None, None, Juicio.SIN_TOCAR
        else:
            campos = _lo_que_se_guarda(fila, valor)
            llega = (campos["paso"], campos.get("medida_cantidad"))
            visto = (mostrado or {}).get(pk, NO_SE_SABE)
            juicio = juzgar(visto, llega, ahora, pedido=pk in del_atajo)
        juicios[pk] = juicio
        if juicio is Juicio.SE_GUARDA or llega == ahora:
            # La que llega igual a lo de ahora toma el total de hoy: es lo único que le cambia.
            por_escribir[pk] = campos
        elif juicio is Juicio.SIN_TOCAR and guardado is None:
            por_escribir[pk] = {"paso": 0}
        guardo |= juicio is Juicio.SE_GUARDA or (pk in por_escribir and guardado is None)
    PasoDelSaldoInicial.objects.filter(saldo=saldo, lote=lote_pk, partida__in=por_escribir).delete()
    PasoDelSaldoInicial.objects.bulk_create(
        PasoDelSaldoInicial(saldo=saldo, partida_id=partida, lote_id=lote_pk, **campos)
        for partida, campos in por_escribir.items()
    )
    return Guardado(juicios, guardo)


def _lo_que_se_guarda(fila: PartidaEnElSaldo, valor) -> dict:
    """El paso y la instantánea que guarda la fila con ese valor (ver `guardar`)."""
    if isinstance(valor, reglas.Cantidad):
        if fila.medida is None:
            raise SaldoRechazado(
                f"«{fila.partida.nombre}» no tiene medida del avance: su avance se captura en %, "
                "no en cantidad."
            )
        return {
            "paso": reglas.porcentaje_de(valor.hecha, fila.medida.total),
            **campos_de_la_medida(valor.hecha, fila.medida.total, fila.medida.unidad),
        }
    if not reglas.es_porcentaje(valor):
        raise SaldoRechazado(reglas.POR_PORCENTAJE)
    return {"paso": valor}


def _tal_cual(guardado: PasoDelSaldoInicial) -> dict:
    """Lo guardado (un paso del saldo) tal cual: su paso y su instantánea."""
    return {"paso": guardado.paso, **guardado.campos_de_su_medida}


def vecinos(presupuesto: Presupuesto, lote: Lote) -> tuple[Lote | None, Lote | None]:
    """El lote vigente anterior y el siguiente, en el orden del presupuesto."""
    lotes = list(vigente.lotes(presupuesto))
    i = next(i for i, otro in enumerate(lotes) if otro.pk == lote.pk)
    return (lotes[i - 1] if i else None), (lotes[i + 1] if i + 1 < len(lotes) else None)


def del_lote_anterior(presupuesto: Presupuesto, lote: Lote) -> dict[int, int]:
    """Los pasos guardados en el lote anterior, por pk de la partida de este lote que ocupa la
    misma posición (la réplica de la misma partida de la rama modelo); las que no casan y las que
    allá aún no se guardan no vienen: aquí se quedan como están. Un 0 guardado sí viene. Vacío en
    el primer lote."""
    anterior, _ = vecinos(presupuesto, lote)
    if anterior is None:
        return {}
    guardados = dict(
        PasoDelSaldoInicial.objects.filter(
            saldo__obra=presupuesto.obra_id, lote=anterior
        ).values_list("partida", "paso")
    )
    copiados = {}
    for posicion in vigente.posiciones(presupuesto):
        aqui = [p for p in posicion.partidas if p.lote_id == lote.pk]
        alla = [p for p in posicion.partidas if p.lote_id == anterior.pk]
        if len(aqui) == len(alla) == 1 and alla[0].pk in guardados:
            copiados[aqui[0].pk] = guardados[alla[0].pk]
    return copiados


def hay_guardado(presupuesto: Presupuesto, lote: Lote) -> bool:
    """¿El lote tiene algo guardado en el saldo inicial, aunque sea un 0?"""
    return PasoDelSaldoInicial.objects.filter(saldo__obra=presupuesto.obra_id, lote=lote).exists()


@dataclass
class Ubicacion:
    presupuesto: Presupuesto
    lote: Lote | None  # None: el presupuesto sin lotes
    partidas: int  # las que entran en el saldo
    guardada: bool  # cada una de las que entran ya se guardó al menos una vez
    pendientes: int = 0  # pendientes para control de obra: no entran y no dejan cerrar
    con_algo: bool = False  # alguna de las que entran ya se guardó

    @property
    def falta(self) -> bool:
        return bool(self.partidas) and not self.guardada

    @property
    def en_parte(self) -> bool:
        """¿Le falta solo una parte? Lo demás ya se guardó."""
        return self.falta and self.con_algo


@dataclass
class PendientesDelPresupuesto:
    """Las partidas pendientes para control de obra de un presupuesto, en su orden."""

    presupuesto: Presupuesto
    partidas: list[PartidaDeControl]


@dataclass
class Panorama:
    """Lo que la pantalla del saldo dice de la obra, de una sola lectura de sus partidas."""

    ubicaciones: list[Ubicacion]
    pendientes: list[PendientesDelPresupuesto]  # las que no dejan cerrar


@dataclass
class _Vigentes:
    presupuesto: Presupuesto
    partidas: list[PartidaDeControl]  # las vigentes, en el orden del árbol
    no_entran: set[int]  # los pk de las pendientes para control de obra


def _vigentes(obra) -> list[_Vigentes]:
    """Las partidas vigentes de cada presupuesto vigente de la obra y cuáles están pendientes
    (`vigente.pendientes`, que lee otra vez las vigentes de cada presupuesto, sin armar su árbol:
    una vez por pantalla)."""
    leidos = [(pr, vigente.partidas(pr)) for pr in vigente.lista_de_presupuestos(obra).en_orden]
    no_entran = vigente.pendientes([p for _, partidas in leidos for p in partidas])
    return [_Vigentes(pr, partidas, no_entran) for pr, partidas in leidos]


def panorama(obra) -> Panorama:
    """Las ubicaciones de la obra y sus pendientes (`pendientes_de_la_obra`), con la misma
    lectura: lo que un renglón cuenta como pendiente y lo que el aviso suma salen de una
    pregunta."""
    leidos = _vigentes(obra)
    return Panorama(_ubicaciones(obra, leidos), _pendientes(leidos))


def _ubicaciones(obra, leidos: list[_Vigentes]) -> list[Ubicacion]:
    """Cada lote vigente de cada presupuesto vigente de la obra (o el presupuesto, sin lotes),
    con cuántas partidas entran en el saldo, si ya se guardaron y cuántas están pendientes."""
    saldo = de(obra)
    resultado = []
    for leido in leidos:
        presupuesto, partidas = leido.presupuesto, leido.partidas
        entran: Counter[int | None] = Counter()
        no_entran: Counter[int | None] = Counter()
        for p in partidas:
            (no_entran if p.pk in leido.no_entran else entran)[p.lote_id] += 1
        faltan, con_algo = _guardados_por_lote(
            saldo, [p for p in partidas if p.pk not in leido.no_entran]
        )
        sin_lotes = presupuesto.nivel_de_lotificacion is None
        for lote in [None] if sin_lotes else vigente.lotes(presupuesto):
            pk = lote.pk if lote else None
            resultado.append(
                Ubicacion(
                    presupuesto, lote, entran[pk], pk not in faltan, no_entran[pk], pk in con_algo
                )
            )
    return resultado


def _guardados_por_lote(
    saldo: SaldoInicialDeAvance, partidas: list[PartidaDeControl]
) -> tuple[set[int | None], set[int | None]]:
    """El pk de los lotes (None sin lotes) donde alguna de las `partidas` no se ha guardado (la que
    se eligió, o la que una versión nueva movió ahí, después de guardar el lote) y el de los que ya
    tienen alguna guardada. Un 0 guardado cuenta. Lo que cambia con el saldo ya cerrado no le
    falta: cuentan las que había al cerrar, guardadas en el lote que fuera."""
    guardadas = set(
        PasoDelSaldoInicial.objects.filter(
            saldo=saldo, partida__in=[p.pk for p in partidas]
        ).values_list("partida", "lote")
    )
    if not saldo.abierto:
        partidas = [p for p in partidas if p.creada_en <= saldo.cerrado_en]
        con_paso = {partida for partida, _ in guardadas}
        guardadas = {(p.pk, p.lote_id) for p in partidas if p.pk in con_paso}
    return (
        {p.lote_id for p in partidas if (p.pk, p.lote_id) not in guardadas},
        {p.lote_id for p in partidas if (p.pk, p.lote_id) in guardadas},
    )


@dataclass(frozen=True)
class Cierre:
    capturas: list[CapturaDeAvance]  # una por partida × lote guardada con paso mayor que 0
    omitidas: int  # guardadas con paso mayor que 0 que una versión nueva retiró o movió de lote


@transaction.atomic
def cerrar(quien, obra) -> Cierre:
    """Vuelve el saldo en capturas con la fecha de corte de la obra y lo cierra. `SaldoRechazado`
    antes de la fecha de corte o mientras la obra tenga partidas pendientes para control de
    obra.

    Lo que revisa el presupuesto entero (las pendientes de la obra) se pregunta una vez, antes
    del candado de la obra; bajo él se leen el saldo, la fecha de corte, sus pasos y, de las
    partidas con paso guardado, si siguen admitiendo cargos en su lote (`reglas.por_que_no`, con
    las pendientes ya preguntadas: lee esas partidas, no todas las del presupuesto)."""
    leidos = _vigentes(obra)
    obra = _bloquear(obra)
    saldo = _abierto(obra)
    if motivo := por_que_aun_no_se_cierra(obra):
        raise SaldoRechazado(motivo)
    _exigir_sin_pendientes(leidos)
    guardados = list(
        saldo.pasos.filter(paso__gt=0).select_related(
            *vigente.para_nombrar(partida="partida", lote="lote")
        )
    )
    por_que_no = reglas.por_que_no(
        obra,
        [(g.partida, g.lote_id) for g in guardados],
        pendientes={pk for leido in leidos for pk in leido.no_entran},
    )
    entran = [g for g in guardados if por_que_no[(g.partida, g.lote_id)] is None]
    creadas = CapturaDeAvance.objects.bulk_create(
        CapturaDeAvance(
            obra=obra,
            partida=g.partida,
            lote_id=g.lote_id,
            **_tal_cual(g),
            fecha=obra.fecha_de_corte,
            capturada_por=quien,
            saldo_inicial=True,
        )
        for g in entran
    )
    omitidas = len(guardados) - len(entran)
    saldo.cerrado_por, saldo.cerrado_en = quien, timezone.now()
    saldo.save(update_fields=["cerrado_por", "cerrado_en"])
    historial.registrar(
        quien,
        f"Cerró el saldo inicial de avance de {obra} ({len(creadas)} capturas al "
        f"{fecha(obra.fecha_de_corte)}; {omitidas} omitidas por retiradas o movidas).",
        detalle={
            "obra": obra.pk,
            "capturas": len(creadas),
            "omitidas": omitidas,
        },
    )
    return Cierre(creadas, omitidas)


def por_que_aun_no_se_cierra(obra) -> str | None:
    """Por qué hoy (en la zona horaria de la app) el saldo aún no se cierra: es antes de la fecha
    de corte de la obra. None desde ese día."""
    if timezone.localdate() < obra.fecha_de_corte:
        return f"Se cierra a partir del {fecha(obra.fecha_de_corte)}, la fecha de corte de la obra."
    return None


def pendientes_de_la_obra(obra) -> list[PendientesDelPresupuesto]:
    """Las partidas pendientes para control de obra (`vigente.pendientes`) de cada presupuesto
    vigente de la obra que tiene alguna, en el orden del presupuesto: todas sus partidas
    vigentes, también la que una versión dejó fuera de los lotes, que no cae en ninguna
    ubicación. Mientras haya alguna, el saldo no se cierra; la pantalla las dice (`panorama`)."""
    return _pendientes(_vigentes(obra))


def _pendientes(leidos: list[_Vigentes]) -> list[PendientesDelPresupuesto]:
    return [
        PendientesDelPresupuesto(leido.presupuesto, suyas)
        for leido in leidos
        if (suyas := [p for p in leido.partidas if p.pk in leido.no_entran])
    ]


def _exigir_sin_pendientes(leidos: list[_Vigentes]) -> None:
    if de_la_obra := _pendientes(leidos):
        nombres = ", ".join(f"«{p}»" for suyas in de_la_obra for p in suyas.partidas)
        raise SaldoRechazado(
            f"{nombres}: pendiente para control de obra tras una versión nueva del presupuesto. "
            "El saldo inicial no se cierra mientras siga así: Por revisar, en las partidas de "
            "control, dice cómo se resuelve."
        )


def _por_que_no_se_abre(obra) -> str | None:
    if hecho := de(obra):
        cuando = "se está capturando" if hecho.abierto else f"se cerró el {fecha(hecho.cerrado_en)}"
        return (
            f"La obra ya tiene su saldo inicial de avance ({cuando}): lo que falte se corrige "
            "con capturas."
        )
    if CapturaDeAvance.objects.filter(obra=obra).exists():
        return (
            "La obra ya tiene capturas de avance: el saldo inicial solo se abre antes de la "
            "primera. Lo que falte se corrige con capturas."
        )
    return None


def _abierto(obra) -> SaldoInicialDeAvance:
    saldo = de(obra)
    if saldo is None:
        raise SaldoRechazado("La obra no tiene saldo inicial de avance abierto.")
    if not saldo.abierto:
        raise SaldoRechazado(
            f"El saldo inicial de avance de la obra ya se cerró el {fecha(saldo.cerrado_en)}: "
            "lo que falte se corrige con capturas."
        )
    return saldo


def _bloquear(obra) -> Obra:
    return Obra.objects.select_for_update(of=("self",)).get(pk=obra.pk)

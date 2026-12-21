"""Captura de avance: un % entero de 0 a 100 (ADR 0001, 0011 y 0031).

    capturar_valores(quien, obra, {cargo: valor}, motivo=, comentario=, fotos=, maistro=)
                                            -> [CapturaDeAvance]: cada cargo con su valor, un
                                               % o una cantidad (`reglas.Cantidad`);
                                               CapturaRechazada, o SinAlmacenamiento si es que
                                               el almacenamiento de fotos no respondió
    capturar(quien, obra, cargos, paso, motivo=, comentario=, fotos=, maistro=)
                                            -> lo mismo, con el mismo % para todos los cargos
    registrar(quien, obra, {cargo: valor}, vistos=, motivo=, comentario=, fotos=, maistro=)
                                            -> Registro: lo de `capturar_valores`, con el % que
                                               se vio de cada cargo al abrir la hoja (`vistos`):
                                               el que cambió mientras se capturaba no se
                                               registra, y lo demás sí; y cuántas subieron,
                                               bajaron y siguieron igual
    pasos(cargos, al=None)                  -> {(partida, lote): paso}: el de cada pareja (con
                                               `al`, el de esa fecha)
    ultimas(cargos)                         -> {(partida, lote): (paso, Instantanea | None)}: el
                                               paso de hoy y, si su última captura se hizo en
                                               cantidad, con qué medida
    cambios_de_paso(cargos, al=None)        -> {(partida, lote): [CambioDePaso]}: cada captura,
                                               con su incremento, quién la hizo (maistro o
                                               contratista) y origen (`Origen`), hasta `al`
    fotos(cargos, al=None)                  -> [FotoDeAvance] de sus capturas, sin repetir la
                                               misma foto
    fotos_por_grupo({grupo: cargos}, al=None) -> {grupo: [FotoDeAvance]}: lo mismo de cada grupo,
                                               con una sola consulta
    historial(partida, lote)                -> [CapturaDeAvance], la más reciente primero
    piden_maistro(pares)                    -> {(partida, lote)}: los pares (de pk) que llevan
                                               maistro al capturarlos; vacío si no lo pide
    ultimo_maistro(donde)                   -> Maistro | None: el de la última captura con
                                               maistro en el lote (o en el presupuesto sin lotes)
    prefijo_de_fotos(obra)                  -> dónde van las fotos de su avance en el bucket

El avance es de una partida de control en un lote (en urbanización, en el presupuesto): la misma
pareja a la que se cargan la requisición y la salida. Un cargo es una partida (va a su lote de
hoy) o un par `(partida, lote)` (lote o su pk; None sin lotes), como en
`vigente.admite_cargos`. Cada captura guarda su lote: si una versión nueva mueve la partida a
otro lote, lo ya capturado se queda en el suyo y lo nuevo va al de hoy, que arranca en 0.

Qué se captura y qué % lo dice `avance.reglas`. La captura no se edita ni se borra: se
corrige con otra, y capturar el paso que ya tiene no crea nada.

**En cantidad** (ADR 0031). Cada cargo lleva su valor: un % o la cantidad acumulada hecha
(`reglas.Cantidad`), que las reglas convierten al % de la medida del avance de la partida en el
lote (`vigente.medidas`): la pone el servidor, no el formulario, y se lee antes del candado. La
captura guarda ese % y la instantánea de la cantidad, el total y la unidad; la que pasa del total
y cambia el % guarda 100 con la cantidad real (`CapturaDeAvance.mas_de_lo_presupuestado`). Una
cantidad que deja el mismo % no crea nada, como el mismo %. Una cantidad para una partida sin
medida rechaza el envío entero. Bajar pide motivo; subir, de
una a cinco fotos, también en lo de un contratista (si unas suben y otras bajan, las dos
cosas). El saldo inicial no lleva fotos. Las fotos son de la obra y quedan en cada captura
que crea la llamada, también en la de varias partidas; una foto no se reusa en una captura
posterior. Toda captura es de la constructora y cuenta desde que se guarda (ADR 0017).

**Lo que se vio al abrir la hoja** (`registrar`). Cada renglón de la hoja manda el % que tenía
cuando se abrió. Si bajo el candado su % de hoy ya es otro (alguien capturó mientras), ese cargo
no se registra ni pide nada (motivo, fotos, maistro): cambió mientras se capturaba, y se dice. Los
demás se registran con las reglas de siempre.

**Maistro mayor** (#233, ADR 0015). Lo que se captura de una partida × lote que no es de un
contratista (según la fuente de alcance, `avance.alcance`) lleva el maistro que hizo el trabajo,
también al bajar: sin él se rechaza, igual que con uno dado de baja o que no está en la obra. Lo
de un contratista queda sin maistro aunque venga uno, también en una captura en masa que mezcla
los dos, y con la marca `de_contratista`: quién hizo cada cambio queda escrito al capturar, y
quien lo lee después no vuelve a preguntar a la fuente de alcance, que pudo cambiar. El saldo
inicial no lleva ni maistro ni marca.

**Fecha.** Una captura tiene una sola fecha, `fecha`: la de la obra el día en que se guarda.
Todo lo que lee el avance a una fecha corta por ella (`pasos(al=)`, `cambios_de_paso(al=)`,
`fotos(al=)`): lo capturado el día F a las 23:59 cuenta el F y no el anterior.

El candado es la obra, como único candado de la operación (ADR 0010): dos capturas a la vez del
mismo paso no crean dos, y el saldo inicial de avance se abre frente a las capturas con él. Si
una partida se captura (`reglas.por_que_no`) se pregunta antes de tomarlo: lee partidas del
presupuesto (las que deciden si las capturadas están pendientes), y las demás capturas de la
obra no tienen por qué esperarlo; no depende de las capturas, y publicar o
quitar una partida toman el candado del presupuesto, no este. Bajo él ya no se lee el árbol.
Quién captura lo decide la vista (`CAPTURAR_AVANCE`).

Las fotos también se confirman con el almacenamiento antes de tomarlo, una consulta por foto y
en orden: con la obra bloqueada no se llama a la red, porque un almacenamiento lento dejaría
esperando a todo lo que en la obra toma el candado (otra captura, el saldo inicial, el programa,
una requisición, un pedido). La confirmación para en la primera foto que no sirve, así que con
el almacenamiento caído se espera una sola consulta y no una por foto. Su rechazo sale ya bajo el
candado, en el lugar de siempre (después del saldo abierto, el motivo, el maistro y la foto que
falta), foto por foto con el de la foto que va dos veces o que ya se usó, que leen lo que otra
captura escribe: los textos y el orden de los rechazos no cambian, y la captura que no cambia
nada no se rechaza por sus fotos. Si el rechazo es que el almacenamiento no respondió, sale como
`SinAlmacenamiento`: la pantalla que vuelve a pintar el formulario no le pregunta otra vez por
las fotos (`avance.pantallas.fotos_subidas`), y la petición entera se queda en esa sola consulta.
"""

import datetime
import enum
from collections.abc import Mapping
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

import archivos
from avance import alcance, reglas, saldo_inicial
from avance.models import CapturaDeAvance, FotoDeAvance, campos_de_la_medida
from avance.reglas import NoSeCaptura
from obras.models import Maistro, Obra
from presupuesto import vigente
from presupuesto.models import Lote, PartidaDeControl, Presupuesto

FOTOS = 5  # cuántas lleva a lo más una captura


class CapturaRechazada(Exception):
    """No se puede capturar; el mensaje es para quien lo intentó."""


class SinAlmacenamiento(CapturaRechazada):
    """El almacenamiento de fotos no respondió al confirmar una foto: no es culpa de la captura
    y vale la pena intentar de nuevo. Quien lo atrapa no vuelve a preguntarle por las fotos."""


_NO_SE_CAPTURA = {
    NoSeCaptura.DE_OTRA_OBRA: "«{}» no es de esta obra.",
    NoSeCaptura.LOTE_RETIRADO: "«{}» es de un lote retirado: su avance se ve, pero ya no se "
    "captura.",
    NoSeCaptura.PARTIDA_RETIRADA: "«{}» ya no está en el presupuesto vigente: su avance se ve, "
    "pero ya no se captura.",
}


def capturar(
    quien,
    obra,
    cargos,
    paso: int,
    *,
    motivo: str = "",
    comentario: str = "",
    fotos=(),
    maistro: Maistro | None = None,
) -> list[CapturaDeAvance]:
    """Lleva cada cargo al `paso` con la fecha de hoy y devuelve las capturas creadas: el que ya
    está en ese paso no crea nada. El atajo de `capturar_valores` con el mismo % para todos los
    cargos, con sus mismos rechazos."""
    return capturar_valores(
        quien,
        obra,
        dict.fromkeys(cargos, paso),
        motivo=motivo,
        comentario=comentario,
        fotos=fotos,
        maistro=maistro,
    )


def capturar_valores(
    quien,
    obra,
    valores: Mapping,
    *,
    motivo: str = "",
    comentario: str = "",
    fotos=(),
    maistro: Maistro | None = None,
) -> list[CapturaDeAvance]:
    """Lleva cada cargo de `valores` (`{cargo: valor}`) a su valor con la fecha de hoy y
    devuelve las capturas creadas. El valor es un % entero de 0 a 100 o la cantidad acumulada
    hecha (`reglas.Cantidad`), que se convierte al % de la medida del avance de la partida en el
    lote (`reglas.porcentaje_de`) y queda en la captura como su instantánea. El que ya está en
    ese % no crea nada.

    Todo o nada: `CapturaRechazada` si alguno no se puede capturar, si un valor no es un % o si
    una cantidad es para una partida sin medida, si alguno baja y no hay motivo, si lo que no es de
    un contratista no trae un `maistro` activo de la obra, si alguno sube y no hay foto, o si una
    foto no sirve (`SinAlmacenamiento`, si lo que falló al confirmarla fue el almacenamiento).
    La transacción es la de `registrar`."""
    return registrar(
        quien,
        obra,
        valores,
        motivo=motivo,
        comentario=comentario,
        fotos=fotos,
        maistro=maistro,
    ).creadas


@dataclass(frozen=True)
class Registro:
    """Lo que hizo un envío (`registrar`): las capturas `creadas`, de ellas cuántas `subieron`
    y cuántas `bajaron`; cuántos cargos `siguieron_igual` (su valor dejaba el % que ya tenían,
    también una cantidad que da el mismo %) y los que `cambiaron` mientras se capturaba (su %
    de hoy no es el que se vio al abrir la hoja), que no se registraron: sus pares de pk."""

    creadas: list[CapturaDeAvance]
    subieron: int = 0
    bajaron: int = 0
    siguieron_igual: int = 0
    cambiaron: frozenset[tuple[int, int | None]] = frozenset()


@transaction.atomic
def registrar(
    quien,
    obra,
    valores: Mapping,
    *,
    vistos: Mapping | None = None,
    motivo: str = "",
    comentario: str = "",
    fotos=(),
    maistro: Maistro | None = None,
) -> Registro:
    """`capturar_valores` con lo que se vio al abrir la hoja: `vistos` (`{cargo: %}`, de
    algunos o de todos los cargos de `valores`) es el % que tenía cada renglón. Bajo el candado,
    el cargo cuyo % de hoy ya es otro no se registra ni cuenta para el motivo, las fotos o el
    maistro (`Registro.cambiaron`); los demás, con las reglas y los rechazos de
    `capturar_valores`, todo o nada."""
    if not valores:
        raise CapturaRechazada("Elige al menos una partida de control.")
    if not all(isinstance(v, reglas.Cantidad) or reglas.es_porcentaje(v) for v in valores.values()):
        raise CapturaRechazada(reglas.POR_PORCENTAJE)
    fotos = [ficha for ficha in fotos if ficha]
    if len(fotos) > FOTOS:
        raise CapturaRechazada(f"Una captura lleva a lo más {FOTOS} fotos.")
    con_su_valor = _pares(valores)
    pares = [(partida, lote) for partida, lote, _ in con_su_valor.values()]
    _exigir_capturables(obra, pares)
    nuevos = _nuevos(con_su_valor)
    confirmadas = _confirmar(obra, fotos)
    _bloquear(obra)

    actuales = pasos(pares)
    vistos = {vigente.par_de_pk(cargo): paso for cargo, paso in (vistos or {}).items()}
    cambiaron = frozenset(
        par for par in con_su_valor if par in vistos and vistos[par] != actuales[par]
    )
    pares = [(p, lote) for p, lote in pares if (p.pk, lote) not in cambiaron]
    cambian = [
        (p, lote) for p, lote in pares if actuales[(p.pk, lote)] != nuevos[(p.pk, lote)].paso
    ]
    bajan = {
        (p.pk, lote) for p, lote in cambian if actuales[(p.pk, lote)] > nuevos[(p.pk, lote)].paso
    }
    motivo = (motivo or "").strip()
    if bajan and not motivo:
        cuales = [
            f"«{p}» de {actuales[(p.pk, lote)]} a {nuevos[(p.pk, lote)].paso} %"
            for p, lote in cambian
            if (p.pk, lote) in bajan
        ]
        raise CapturaRechazada(f"Para bajar {', '.join(cuales)} escribe el motivo.")
    iguales = len(pares) - len(cambian)
    if not cambian:
        return Registro([], siguieron_igual=iguales, cambiaron=cambiaron)
    con_maistro = piden_maistro(cambian)
    if con_maistro:
        _exigir_maistro(obra, maistro)
    if not fotos and any(actuales[(p.pk, lote)] < nuevos[(p.pk, lote)].paso for p, lote in cambian):
        raise CapturaRechazada(
            f"Subir el avance pide al menos una foto (hasta {FOTOS}) de cómo quedó."
        )
    claves = _fotos(confirmadas)
    hoy = timezone.localdate()
    creadas = CapturaDeAvance.objects.bulk_create(
        CapturaDeAvance(
            obra=obra,
            partida=partida,
            lote_id=lote,
            paso=nuevos[(partida.pk, lote)].paso,
            **nuevos[(partida.pk, lote)].instantanea,
            fecha=hoy,
            capturada_por=quien,
            comentario=(comentario or "").strip(),
            motivo=motivo if (partida.pk, lote) in bajan else "",
            maistro=maistro if (partida.pk, lote) in con_maistro else None,
            de_contratista=(partida.pk, lote) not in con_maistro,
        )
        for partida, lote in cambian
    )
    FotoDeAvance.objects.bulk_create(
        FotoDeAvance(captura=captura, clave=c) for captura in creadas for c in claves
    )
    return Registro(creadas, len(cambian) - len(bajan), len(bajan), iguales, cambiaron)


def pasos(cargos, *, al: datetime.date | None = None) -> dict[tuple[int, int | None], int]:
    """El paso de hoy (el de la última captura; 0 sin ninguna) de cada cargo, por par de pk
    `(partida, lote)`. Una consulta.

    Con `al`, el paso a esa fecha: el de la última captura con fecha no posterior (una
    partida está terminada el día F si esa captura está en 100). Lo que cuenta las unidades
    de una estimación al cliente hasta el fin de su periodo, lo que se le paga a un
    contratista y el cumplimiento de una semana (`al` = su fin)."""
    pares = {vigente.par_de_pk(cargo) for cargo in cargos}
    consulta = CapturaDeAvance.objects.filter(partida__in={partida for partida, _ in pares})
    if al is not None:
        consulta = consulta.filter(fecha__lte=al)
    ultimas = (
        consulta.order_by("partida", "lote", "-id")
        .distinct("partida", "lote")
        .values_list("partida", "lote", "paso")
    )
    hechos = {(partida, lote): paso for partida, lote, paso in ultimas}
    return {par: hechos.get(par, 0) for par in pares}


def ultimas(cargos) -> dict[tuple[int, int | None], tuple[int, reglas.Instantanea | None]]:
    """El paso de hoy de cada cargo, como `pasos`, y, si su última captura se hizo en cantidad,
    su instantánea (`reglas.Instantanea`): con qué medida se capturó. (0, None) sin ninguna.
    Una consulta: la de `pasos`, con la instantánea."""
    pares = {vigente.par_de_pk(cargo) for cargo in cargos}
    ultimas = (
        CapturaDeAvance.objects.filter(partida__in={partida for partida, _ in pares})
        .order_by("partida", "lote", "-id")
        .distinct("partida", "lote")
        .values_list("partida", "lote", "paso", "medida_cantidad", "medida_total", "medida_unidad")
    )
    hechas = {
        (partida, lote): (
            paso,
            None if total is None else reglas.Instantanea(cantidad, total, unidad),
        )
        for partida, lote, paso, cantidad, total, unidad in ultimas
    }
    return {par: hechas.get(par, (0, None)) for par in pares}


class Origen(enum.Enum):
    """De dónde viene un cambio de paso. Cuentan en un periodo todos menos el saldo inicial (el
    traslado del ADR 0005 entraría como otro origen que no cuenta)."""

    CAPTURA = "captura"
    SALDO_INICIAL = "saldo inicial"

    @property
    def cuenta(self) -> bool:
        return self is not Origen.SALDO_INICIAL


@dataclass(frozen=True)
class CambioDePaso:
    """Una captura de una pareja: desde `fecha` (la de la captura) su paso es `paso`.
    `incremento` es contra el cambio anterior de la pareja (el primero, contra 0; negativo si
    baja; 0 si repite el paso). Quién lo hizo, como quedó al capturar: `maistro`, el maistro
    mayor, o `de_contratista`, si la pareja era de un contratista; sin ninguno de los dos, el
    saldo inicial y lo de antes del corte 7."""

    fecha: datetime.date
    paso: int
    incremento: int
    maistro: Maistro | None
    origen: Origen
    de_contratista: bool = False


def cambios_de_paso(
    cargos, *, al: datetime.date | None = None
) -> dict[tuple[int, int | None], list[CambioDePaso]]:
    """Por par de pk `(partida, lote)`, un cambio por cada captura de cada cargo con fecha
    hasta `al` (todas, sin `al`), ordenados por fecha y luego por id: el paso de un día es el
    del último cambio de ese día o antes (0 sin ninguno), el mismo que da `pasos(al=)`. Solo
    las parejas con alguno. Una consulta.

    La igualdad con `pasos(al=)`, que toma la de mayor id, se sostiene porque en cada pareja el
    orden por id es el de la fecha: el saldo inicial es la primera captura (se abre sin
    capturas, nadie captura mientras está abierto y se cierra el día de corte o después), y cada
    captura posterior lleva la fecha del día en que se guarda."""
    pares = {vigente.par_de_pk(cargo) for cargo in cargos}
    consulta = CapturaDeAvance.objects.filter(partida__in={partida for partida, _ in pares})
    if al is not None:
        consulta = consulta.filter(fecha__lte=al)
    filas = (
        consulta.select_related("maistro")
        .only(
            "partida",
            "lote",
            "paso",
            "fecha",
            "saldo_inicial",
            "maistro",
            "de_contratista",
        )
        .order_by("partida", "lote", "fecha", "id")
    )
    cambios: dict[tuple[int, int | None], list[CambioDePaso]] = {}
    for captura in filas:
        par = (captura.partida_id, captura.lote_id)
        if par not in pares:
            continue  # de un lote al que la partida ya no pertenece
        de_la_pareja = cambios.setdefault(par, [])
        anterior = de_la_pareja[-1].paso if de_la_pareja else 0
        de_la_pareja.append(
            CambioDePaso(
                captura.fecha,
                captura.paso,
                captura.paso - anterior,
                captura.maistro,
                _origen(captura),
                captura.de_contratista,
            )
        )
    return cambios


def fotos(cargos, *, al: datetime.date | None = None) -> list[FotoDeAvance]:
    """Las fotos de las capturas de los cargos (con `al`, las que cuentan ese día o antes), la
    captura más reciente primero, cada una con su captura. Una foto compartida por varias
    capturas de los cargos sale una vez, con la más reciente. Una consulta."""
    return fotos_por_grupo({None: cargos}, al=al)[None]


def fotos_por_grupo(grupos: dict, *, al: datetime.date | None = None) -> dict:
    """Lo de `fotos` para cada grupo de cargos (`{grupo: cargos}`), con una sola consulta para
    todos. Cada grupo es aparte: la foto compartida por capturas de dos grupos sale en los dos, cada
    uno con la captura suya más reciente."""
    pares = {
        grupo: {vigente.par_de_pk(cargo) for cargo in cargos} for grupo, cargos in grupos.items()
    }
    consulta = FotoDeAvance.objects.filter(
        captura__partida__in={partida for suyos in pares.values() for partida, _ in suyos}
    )
    if al is not None:
        consulta = consulta.filter(captura__fecha__lte=al)
    filas = list(consulta.select_related("captura").order_by("-captura__id", "pk"))
    return {grupo: _una_por_clave(filas, suyos) for grupo, suyos in pares.items()}


def _una_por_clave(filas: list[FotoDeAvance], pares: set) -> list[FotoDeAvance]:
    unicas: dict[str, FotoDeAvance] = {}
    for foto in filas:
        if (foto.captura.partida_id, foto.captura.lote_id) in pares:
            unicas.setdefault(foto.clave, foto)
    return list(unicas.values())


def historial(partida, lote) -> list[CapturaDeAvance]:
    """Las capturas de la partida en el lote (None sin lotes), la más reciente primero, con
    quien las hizo, su maistro y sus fotos."""
    return list(
        CapturaDeAvance.objects.filter(partida=partida, lote=lote)
        .select_related("capturada_por", "maistro")
        .prefetch_related("fotos")
        .order_by("-id")
    )


def piden_maistro(pares) -> set[tuple[int, int | None]]:
    """De los pares `(partida, lote)` (filas o pk; lote None sin lotes), como pares de pk, los
    que al capturarlos llevan maistro: los que no son de un contratista según la fuente de
    alcance. Si sale vacío, la captura no pide maistro."""
    del_contratista = alcance.contratistas(pares)
    return {par for par in map(vigente.par_de_pk, pares) if par not in del_contratista}


def ultimo_maistro(donde: Lote | Presupuesto) -> Maistro | None:
    """El maistro de la última captura con maistro `donde`, para proponerlo en la hoja: un
    lote o, en urbanización, el presupuesto sin lotes, de una de sus partidas vigentes. Puede ya
    estar dado de baja o fuera de la obra: eso lo decide quien lo propone."""
    if isinstance(donde, Presupuesto):
        # Sin leer sus partidas: las retiradas quedan fuera en una subconsulta.
        consulta = CapturaDeAvance.objects.filter(
            lote__isnull=True, partida__presupuesto=donde
        ).exclude(partida__in=vigente.partidas_retiradas(donde).order_by().values("pk"))
    else:
        consulta = CapturaDeAvance.objects.filter(lote=donde)
    ultima = (
        consulta.filter(maistro__isnull=False).select_related("maistro").order_by("-id").first()
    )
    return ultima.maistro if ultima else None


def prefijo_de_fotos(obra) -> str:
    """Dónde van en el bucket las fotos del avance de la obra: la ficha de una subida con este
    prefijo no sirve en otra obra. Las subidas viejas, por partida
    (`…/obra-<pk>/partida-<pk>/`), empiezan igual y se siguen confirmando."""
    return f"fotos/avance/obra-{obra.pk}/"


def _pares(valores: Mapping) -> dict[tuple[int, int | None], tuple]:
    """Cada cargo como (partida, pk del lote, su valor), por par de pk, con el lote de hoy (leído
    de la base) para las partidas sueltas. Sin repetir."""
    pks = {vigente.pk_de(cargo[0] if isinstance(cargo, tuple) else cargo) for cargo in valores}
    por_pk = {
        p.pk: p
        for p in PartidaDeControl.objects.filter(pk__in=pks).select_related(
            *vigente.para_nombrar(partida="")
        )
    }
    pares = {}
    for cargo, valor in valores.items():
        if isinstance(cargo, tuple):
            partida, lote = por_pk[vigente.pk_de(cargo[0])], vigente.pk_de(cargo[1])
        else:
            partida = por_pk[vigente.pk_de(cargo)]
            lote = partida.lote_id
        pares[(partida.pk, lote)] = (partida, lote, valor)
    return pares


@dataclass(frozen=True)
class _Nuevo:
    """El % al que va un par y, si se capturó en cantidad, los campos de la instantánea de su
    medida (`campos_de_la_medida`; vacío en %)."""

    paso: int
    instantanea: dict


def _nuevos(con_su_valor: dict) -> dict[tuple[int, int | None], _Nuevo]:
    """El % al que va cada par: el suyo, o el de su cantidad contra la medida del avance de la
    partida en el lote (`vigente.medidas`, que lee el presupuesto: va antes del candado), con su
    instantánea. Rechaza el envío si una cantidad es para una partida sin medida."""
    en_cantidad = [
        par for par, (*_, valor) in con_su_valor.items() if isinstance(valor, reglas.Cantidad)
    ]
    medidas = vigente.medidas(en_cantidad) if en_cantidad else {}
    if sin_medida := [con_su_valor[par][0] for par in en_cantidad if medidas[par] is None]:
        nombres = ", ".join(f"«{partida.nombre}»" for partida in sin_medida)
        tiene = "no tiene" if len(sin_medida) == 1 else "no tienen"
        raise CapturaRechazada(
            f"{nombres} {tiene} medida del avance: su avance se captura en %, no en cantidad."
        )
    nuevos = {}
    for par, (_, _, valor) in con_su_valor.items():
        if isinstance(valor, reglas.Cantidad):
            medida: vigente.Medida = medidas[par]
            nuevos[par] = _Nuevo(
                reglas.porcentaje_de(valor.hecha, medida.total),
                campos_de_la_medida(valor.hecha, medida.total, medida.unidad),
            )
        else:
            nuevos[par] = _Nuevo(valor, {})
    return nuevos


def _exigir_capturables(obra, pares) -> None:
    por_que_no = reglas.por_que_no(obra, pares)
    for (partida, _), motivo in por_que_no.items():
        if motivo in _NO_SE_CAPTURA:
            raise CapturaRechazada(_NO_SE_CAPTURA[motivo].format(partida.en(partida.lote)))
    for (partida, _), motivo in por_que_no.items():
        if motivo is NoSeCaptura.FUERA_DE_LOS_LOTES:
            raise CapturaRechazada(
                f"«{partida.nombre}» ahora está {motivo.value}: su avance se ve, pero no se "
                "captura."
            )
        if motivo is NoSeCaptura.EN_OTRO_LOTE:
            raise CapturaRechazada(
                f"«{partida.nombre}» ya es de otro lote: {partida.lote.nombre}. Captura ahí."
            )
    if pendientes := [
        p for (p, _), motivo in por_que_no.items() if motivo is NoSeCaptura.PENDIENTE
    ]:
        nombres = ", ".join(f"«{p}»" for p in pendientes)
        raise CapturaRechazada(
            f"{nombres}: pendiente para control de obra tras la versión nueva del presupuesto. "
            "Su avance se ve, pero no se captura hasta que control de obra la revise."
        )


@dataclass(frozen=True)
class _Confirmadas:
    """Lo que respondió el almacenamiento por las fotos de una captura, en orden: las claves de
    las que sirven y, si una no sirvió, su rechazo, que va después de ellas (ahí paró)."""

    claves: list[str]
    rechazo: archivos.ArchivoRechazado | None = None


def _confirmar(obra, fichas) -> _Confirmadas:
    """La clave de cada ficha, en orden, si es de una subida para esta obra que llegó al bucket:
    una consulta al almacenamiento por ficha, sin la obra bloqueada. Para en la primera que no
    sirve, con su rechazo, y las que siguen no se consultan."""
    claves = []
    for ficha in fichas:
        try:
            claves.append(archivos.confirmar(ficha, prefijo_de_fotos(obra)))
        except archivos.ArchivoRechazado as rechazo:
            return _Confirmadas(claves, rechazo)
    return _Confirmadas(claves)


def _fotos(confirmadas: _Confirmadas) -> list[str]:
    """Las claves de las fotos ya confirmadas (`_confirmar`), si ninguna se rechazó, ninguna va
    dos veces y ninguna captura anterior la ha usado. Foto por foto, en orden: el rechazo es el de
    la primera que no sirve, y el del almacenamiento va después de las que sí confirmó. Va con la
    obra bloqueada, porque lee lo que otra captura escribe."""
    claves = []
    for clave in confirmadas.claves:
        if clave in claves:
            raise CapturaRechazada("Esa foto va dos veces: quita una.")
        if FotoDeAvance.objects.filter(clave=clave).exists():
            raise CapturaRechazada("Esa foto ya se usó en otra captura: toma una nueva.")
        claves.append(clave)
    if isinstance(confirmadas.rechazo, archivos.AlmacenamientoNoDisponible):
        raise SinAlmacenamiento(str(confirmadas.rechazo))
    if confirmadas.rechazo is not None:
        raise CapturaRechazada(str(confirmadas.rechazo))
    return claves


def _bloquear(obra) -> None:
    """El candado de la obra (ADR 0010); nada se captura mientras el saldo inicial está
    abierto."""
    Obra.objects.select_for_update(of=("self",)).get(pk=obra.pk)
    if saldo_inicial.abierto(obra):
        raise CapturaRechazada(
            "Control de obra está capturando el saldo inicial de avance de la obra: nadie "
            "captura avance hasta que lo cierre."
        )


def _exigir_maistro(obra, maistro: Maistro | None) -> None:
    if maistro is None:
        raise CapturaRechazada("Elige el maistro mayor que hizo el trabajo.")
    # El de otra obra, también si está de baja, se rechaza sin decir cómo se llama.
    if not maistro.obras.filter(pk=obra.pk).exists():
        raise CapturaRechazada("Ese maistro no está en esta obra: elige otro.")
    if not maistro.activo:
        raise CapturaRechazada(f"«{maistro}» está dado de baja: elige otro maistro.")


def _origen(captura: CapturaDeAvance) -> Origen:
    if captura.saldo_inicial:
        return Origen.SALDO_INICIAL
    return Origen.CAPTURA

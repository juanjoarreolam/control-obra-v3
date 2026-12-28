"""Lo que contiene una estimación al cliente, concepto por concepto: sus unidades (el generador),
sus volúmenes y su importe. Lo usan las pantallas del borrador y del resumen, la carátula y el
PDF (#205).

    del_contrato(contrato) -> [EstimacionAlCliente]       # todas, por número
    emitidas(contrato) -> QuerySet                        # las emitidas del contrato
    anteriores(estimacion) -> [EstimacionAlCliente]       # las emitidas de número menor
    de(estimacion) -> Contenido
    unidades_propuestas(estimacion, concepto) -> [Unidad]  # de un borrador, también las excluidas
    fotos_propuestas(estimacion, concepto, contenido=None) -> [FotoDeAvance]
    volumenes(estimaciones) -> {pk de la estimación: {pk del concepto: volumen}}  # congelados

**Borrador**: propone, por concepto ligado, las unidades estimables (`cobro.unidades` al fin de su
periodo) que no están en ninguna estimación emitida (las canceladas no cuentan), menos las que
control de obra excluyó; los conceptos a mano llevan el volumen capturado. Una unidad ya estimada
no se vuelve a proponer aunque una partida haya bajado: el borrador lo avisa (`bajaron`), y si hoy
el concepto ya no la cuenta (se quitó la vivienda, el nivel se quedó sin partidas, se retiró el
lote) avisa sin decir una bajada que no hubo (`ya_estimadas_que_no_cuentan`). Tampoco
si después se renombró su nivel o cambió la orientación de la vivienda: se reconoce por su lote
y su nivel (la etiqueta o las partidas ligadas que la completaban) y se avisa
(`ya_estimadas_con_otro_nombre`). El borrador que deja cancelar una emitida (`reemplaza_a`)
trae las unidades que su concepto sigue contando aunque una partida haya bajado después
(`precargadas_sin_terminar`, aviso; o `precargadas_que_no_cuentan` si hoy no las cuenta), y
control de obra puede excluirlas como cualquier otra; las
que se contaron con otra unidad de conteo o con posiciones que ya no tiene no vuelven: propone las
de hoy; tampoco las de un lote que ya salió del contrato (ADR 0022). Un concepto cuenta por
unidades o a mano, no por las dos (ADR 0006): si tiene posiciones ligadas, el borrador no cuenta su
volumen a mano, y el de la cancelada no se trae (`a_mano_sin_traer`, aviso); si ya no las tiene, no
trae las unidades de la cancelada. Una foto de avance cuenta mientras se proponga
(`fotos_propuestas`): si deja de proponerse no sale, y vuelve si se vuelve a proponer. La unidad
que entra terminada al fin del periodo y que una captura posterior bajó sigue entrando, también si
viene de una cancelada: el borrador avisa a qué paso está hoy (`bajaron_despues`).
**Emitida o cancelada**: las unidades que se congelaron al emitirla (`UnidadEstimada`), su volumen
a mano aunque el concepto se haya ligado después y los conceptos que tenía el catálogo entonces,
con sus datos contractuales de entonces (`ConceptoDeLaEstimacion`): su importe por concepto cuadra
con el congelado.

El volumen anterior y el acumulado anterior de cada concepto son los de las estimaciones emitidas
de número menor. Rebasar la cantidad contractual con el acumulado avisa, no bloquea.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cached_property

from avance import capturas
from avance.models import FotoDeAvance, Paso
from cobro import catalogo, contratos, unidades
from cobro.models import (
    ConceptoDeLaEstimacion,
    ConceptoDelContrato,
    Contrato,
    EstadoDeEstimacion,
    EstimacionAlCliente,
    FotoDeLaEstimacion,
    LoteDelContrato,
    PosicionLigada,
    RenglonDelGenerador,
    UnidadEstimada,
    UnidadExcluida,
    VolumenAMano,
)
from cobro.unidades import Unidad
from presupuesto import vigente
from presupuesto.agrupar import Grupo
from presupuesto.models import PartidaDeControl

CERO = Decimal(0)
# Los datos contractuales de un concepto que una estimación congela al emitirse.
CONGELADOS = ("clave", "grupo", "descripcion", "unidad", "cantidad", "precio_alzado")


@dataclass
class EnLaEstimacion:
    """Un concepto del catálogo en la estimación (todos salen, aunque no lleven volumen)."""

    concepto: ConceptoDelContrato
    ligado: bool
    unidades: list[Unidad]  # las que entran (vacía si es a mano)
    excluidas: list[Unidad]  # las estimables que control de obra dejó fuera
    # Ya estimadas que el concepto sigue contando y alguna de sus partidas no está al 100 % (aviso).
    bajaron: list[UnidadEstimada]
    # Ya estimadas que hoy el concepto no cuenta: una vivienda quitada, un nivel sin partidas, un
    # lote retirado (aviso, sin causa: el código no la sabe).
    ya_estimadas_que_no_cuentan: list[UnidadEstimada]
    # Terminadas hoy que ya se estimaron con otro nivel u orientación: no entran (aviso).
    ya_estimadas_con_otro_nombre: list[tuple[Unidad, UnidadEstimada]]
    # De la cancelada que el borrador reemplaza, las que hoy no están terminadas: entran (aviso),
    # las que el concepto sigue contando con alguna partida que no está al 100 % y las que hoy no
    # cuenta.
    precargadas_sin_terminar: list[Unidad]
    precargadas_que_no_cuentan: list[Unidad]
    sin_etiqueta: list[str]  # posiciones ligadas que no forman nivel (aviso)
    a_mano: VolumenAMano | None
    generador_a_mano: list[RenglonDelGenerador]
    # El volumen a mano de la cancelada que el borrador reemplaza, si este concepto se ligó después:
    # ya no cuenta (aviso).
    a_mano_sin_traer: Decimal | None
    volumen_anterior: Decimal  # el de la estimación emitida anterior
    acumulado_anterior: Decimal  # el de todas las emitidas anteriores
    fotos: list[FotoDeLaEstimacion]
    # Las que entran, terminadas al fin del periodo, y una captura posterior bajó: cada una con el
    # paso de hoy de la más atrasada de sus partidas (aviso).
    bajaron_despues: list[tuple[Unidad, int]] = field(default_factory=list)

    @property
    def de_esta(self) -> Decimal:
        return len(self.unidades) + (self.a_mano.volumen if self.a_mano else CERO)

    @property
    def acumulado(self) -> Decimal:
        return self.acumulado_anterior + self.de_esta

    @property
    def importe(self) -> Decimal:
        return contratos.centavos(self.de_esta * self.concepto.precio_alzado)

    @property
    def importe_presupuestado(self) -> Decimal:
        return contratos.centavos(self.concepto.cantidad * self.concepto.precio_alzado)

    @property
    def rebasa(self) -> bool:
        return self.acumulado > self.concepto.cantidad

    @property
    def estimado(self) -> bool:
        return self.de_esta > 0

    @property
    def sin_foto(self) -> bool:
        """Lleva volumen y ninguna foto: no bloquea el borrador, sí el emitir."""
        return self.estimado and not self.fotos

    @property
    def sin_plano(self) -> bool:
        return self.estimado and not self.concepto.planos.all()


@dataclass
class Contenido:
    estimacion: EstimacionAlCliente
    conceptos: list[EnLaEstimacion]
    viviendas_propuestas: int

    @property
    def importe(self) -> Decimal:
        return sum((c.importe for c in self.conceptos), CERO)

    @property
    def viviendas(self) -> int:
        """Las viviendas a construir en el periodo: las capturadas o, si no, la propuesta."""
        if self.estimacion.viviendas is not None:
            return self.estimacion.viviendas
        return self.viviendas_propuestas

    @property
    def grupos(self) -> list[Grupo]:
        """Los conceptos por su grupo, en el orden de captura, con el subtotal de su importe:
        así los encabezan el borrador, la vista previa y el PDF."""
        return catalogo.por_grupo(self.conceptos)

    @property
    def estimados(self) -> list[EnLaEstimacion]:
        return [c for c in self.conceptos if c.estimado]

    @property
    def faltan(self) -> list[EnLaEstimacion]:
        """Los conceptos estimados sin foto o sin plano."""
        return [c for c in self.estimados if c.sin_foto or c.sin_plano]

    @cached_property
    def fotos_de_avance_por_concepto(self) -> dict[int, list[FotoDeAvance]]:
        """Por pk de cada concepto, las fotos de las capturas con fecha hasta el fin del periodo de
        las partidas de sus unidades, la más reciente primero. Una consulta, para todos, y solo
        la primera vez que se pregunta."""
        return capturas.fotos_por_grupo(
            {
                c.concepto.pk: {(p, p.lote_id) for u in c.unidades for p in u.partidas}
                for c in self.conceptos
            },
            al=self.estimacion.fin,
        )


def del_contrato(contrato: Contrato) -> list[EstimacionAlCliente]:
    return list(EstimacionAlCliente.objects.filter(contrato=contrato))


def emitidas(contrato: Contrato):
    """Las emitidas del contrato (las canceladas y el borrador no cuentan), como consulta."""
    return EstimacionAlCliente.objects.filter(contrato=contrato, estado=EstadoDeEstimacion.EMITIDA)


def anteriores(estimacion: EstimacionAlCliente) -> list[EstimacionAlCliente]:
    """Las emitidas del contrato de número menor, en orden."""
    return list(emitidas(estimacion.contrato_id).filter(numero__lt=estimacion.numero))


def de(estimacion: EstimacionAlCliente) -> Contenido:
    contrato = estimacion.contrato
    previas = anteriores(estimacion)
    por_estimacion = volumenes(previas)
    acumulados: dict[int, Decimal] = defaultdict(lambda: CERO)
    for suyos in por_estimacion.values():
        for concepto, volumen in suyos.items():
            acumulados[concepto] += volumen
    ultima = por_estimacion.get(previas[-1].pk, {}) if previas else {}

    a_mano = {
        v.concepto_id: v
        for v in VolumenAMano.objects.filter(estimacion=estimacion).prefetch_related("renglones")
    }
    fotos: dict[int, list[FotoDeLaEstimacion]] = defaultdict(list)
    for foto in FotoDeLaEstimacion.objects.filter(estimacion=estimacion):
        fotos[foto.concepto_id].append(foto)

    de_la_cancelada: dict[int, Decimal] = {}
    if estimacion.es_borrador:
        propuestas = _propuestas(estimacion, previas)
        if estimacion.reemplaza_a_id:
            de_la_cancelada = dict(
                VolumenAMano.objects.filter(estimacion=estimacion.reemplaza_a_id).values_list(
                    "concepto", "volumen"
                )
            )
    else:
        propuestas = _congeladas(estimacion)

    del_catalogo = catalogo.de(contrato)
    if not estimacion.es_borrador:
        del_catalogo = _como_al_emitir(estimacion, del_catalogo)
    conceptos = []
    for concepto in del_catalogo:
        propuesta = propuestas.get(concepto.pk) or _Propuesta()
        ligado = bool(concepto.ligadas)
        # En el borrador un concepto ligado cuenta solo unidades; una emitida conserva el volumen
        # con que se emitió aunque el concepto se haya ligado después.
        volumen = None if estimacion.es_borrador and ligado else a_mano.get(concepto.pk)
        conceptos.append(
            EnLaEstimacion(
                concepto=concepto,
                ligado=ligado,
                unidades=propuesta.unidades,
                excluidas=propuesta.excluidas,
                bajaron=propuesta.bajaron,
                ya_estimadas_que_no_cuentan=propuesta.ya_estimadas_que_no_cuentan,
                ya_estimadas_con_otro_nombre=propuesta.ya_estimadas_con_otro_nombre,
                precargadas_sin_terminar=propuesta.precargadas_sin_terminar,
                precargadas_que_no_cuentan=propuesta.precargadas_que_no_cuentan,
                sin_etiqueta=propuesta.sin_etiqueta,
                a_mano=volumen,
                generador_a_mano=list(volumen.renglones.all()) if volumen else [],
                a_mano_sin_traer=de_la_cancelada.get(concepto.pk) if ligado else None,
                volumen_anterior=ultima.get(concepto.pk, CERO),
                acumulado_anterior=acumulados[concepto.pk],
                fotos=fotos[concepto.pk],
            )
        )
    todas = [u for c in conceptos for u in c.unidades]
    contenido = Contenido(estimacion, conceptos, _viviendas(todas))
    if estimacion.es_borrador:
        _solo_fotos_de_avance_propuestas(contenido)
        _anotar_las_que_bajaron_despues(contenido)
    return contenido


def _anotar_las_que_bajaron_despues(contenido: Contenido) -> None:
    """El borrador cuenta por lo capturado hasta el fin de su periodo, y una corrección lleva la
    fecha del día en que se hace: lo que se bajó después entra igual, y aquí se anota para avisarlo
    antes de cobrarlo. Las de la cancelada que ya llevan su aviso no se repiten. Una consulta, y
    ninguna si no entra ninguna unidad."""
    cargos = {(p, p.lote_id) for c in contenido.conceptos for u in c.unidades for p in u.partidas}
    if not cargos:
        return
    de_hoy = capturas.pasos(cargos)
    for c in contenido.conceptos:
        avisadas = {u.clave for u in (*c.precargadas_sin_terminar, *c.precargadas_que_no_cuentan)}
        for unidad in c.unidades:
            paso = min((de_hoy[(p.pk, p.lote_id)] for p in unidad.partidas), default=Paso.COMPLETO)
            if paso < Paso.COMPLETO and unidad.clave not in avisadas:
                c.bajaron_despues.append((unidad, paso))


def _solo_fotos_de_avance_propuestas(contenido: Contenido) -> None:
    """Una foto de avance ya elegida, o copiada de la cancelada, puede dejar de proponerse (se
    desligó su posición, salió su lote, se excluyó su unidad, cambió la unidad de conteo, el
    periodo ya no llega a su captura): la pantalla de fotos no la mostraría ni dejaría quitarla, y
    saldría en el PDF. Aquí deja de contar, y vuelve si se vuelve a proponer: su fila solo se borra
    al emitir. Las subidas aparte se quedan. Por clave: la propuesta de una foto compartida puede
    ser otra fila que la elegida. Una sola consulta, y ninguna si nadie eligió fotos de avance."""
    for c in contenido.conceptos:
        if any(f.de_avance_id for f in c.fotos):
            claves = {f.clave for f in contenido.fotos_de_avance_por_concepto[c.concepto.pk]}
            c.fotos = [f for f in c.fotos if not f.de_avance_id or f.clave in claves]


def _como_al_emitir(
    estimacion: EstimacionAlCliente, del_catalogo: list[ConceptoDelContrato]
) -> list[ConceptoDelContrato]:
    """Los conceptos que tenía el catálogo al emitirla, con los datos contractuales de entonces
    (`ConceptoDeLaEstimacion`) puestos en memoria: así su importe cuadra con el congelado aunque
    un convenio haya cambiado después el P.A. o la cantidad. Esas instancias no se guardan."""
    congelados = {
        c.concepto_id: c for c in ConceptoDeLaEstimacion.objects.filter(estimacion=estimacion)
    }
    resultado = []
    for concepto in del_catalogo:
        congelado = congelados.get(concepto.pk)
        if congelado is None:
            continue  # llegó al catálogo después de emitirla
        for campo in CONGELADOS:
            setattr(concepto, campo, getattr(congelado, campo))
        resultado.append(concepto)
    return resultado


@dataclass
class _Propuesta:
    """Lo que el borrador propone de un concepto ligado (o, en una emitida, lo congelado), con los
    nombres de `EnLaEstimacion`."""

    unidades: list[Unidad] = field(default_factory=list)
    excluidas: list[Unidad] = field(default_factory=list)
    bajaron: list[UnidadEstimada] = field(default_factory=list)
    ya_estimadas_que_no_cuentan: list[UnidadEstimada] = field(default_factory=list)
    ya_estimadas_con_otro_nombre: list[tuple[Unidad, UnidadEstimada]] = field(default_factory=list)
    precargadas_sin_terminar: list[Unidad] = field(default_factory=list)
    precargadas_que_no_cuentan: list[Unidad] = field(default_factory=list)
    sin_etiqueta: list[str] = field(default_factory=list)


def unidades_propuestas(
    estimacion: EstimacionAlCliente, concepto: ConceptoDelContrato
) -> list[Unidad]:
    """Las unidades que el borrador propone del concepto, también las que control de obra dejó
    fuera: las casillas de su fila en la pantalla."""
    propuesta = _propuestas(estimacion, anteriores(estimacion)).get(concepto.pk) or _Propuesta()
    return [*propuesta.unidades, *propuesta.excluidas]


def _propuestas(estimacion: EstimacionAlCliente, previas) -> dict[int, _Propuesta]:
    estimadas = _por_concepto(
        UnidadEstimada.objects.filter(estimacion__in=previas).select_related("estimacion")
    )
    precargadas = _precargadas(estimacion)
    fuera: dict[int, set] = defaultdict(set)
    for excluida in UnidadExcluida.objects.filter(estimacion=estimacion):
        fuera[excluida.concepto_id].add((excluida.lote_id, excluida.etiqueta, excluida.orientacion))
    resultado = {}
    terminadas = {
        c.concepto.pk: c for c in unidades.terminadas(estimacion.contrato, al=estimacion.fin)
    }
    for concepto_pk in set(terminadas) | set(estimadas) | set(precargadas):
        del_concepto = terminadas.get(concepto_pk)
        suyas = list(del_concepto.unidades) if del_concepto else []
        sin_terminar_hoy = list(del_concepto.sin_terminar) if del_concepto else []
        nuevas, con_otro_nombre, no_terminadas = _emparejar(suyas, estimadas[concepto_pk])
        ya_estimadas_que_no_cuentan = _que_no_cuentan(sin_terminar_hoy, no_terminadas)
        de_la_cancelada = _sin_pareja(nuevas, precargadas[concepto_pk])
        traidas = _desde_lo_guardado(de_la_cancelada)
        nuevas += traidas
        no_cuentan_de_la_cancelada = _que_no_cuentan(sin_terminar_hoy, de_la_cancelada)
        precargadas_sin_terminar, precargadas_que_no_cuentan = [], []
        for traida, guardada in zip(traidas, de_la_cancelada, strict=True):
            if guardada in no_cuentan_de_la_cancelada:
                precargadas_que_no_cuentan.append(traida)
            else:
                precargadas_sin_terminar.append(traida)
        resultado[concepto_pk] = _Propuesta(
            unidades=[u for u in nuevas if u.clave not in fuera[concepto_pk]],
            excluidas=[u for u in nuevas if u.clave in fuera[concepto_pk]],
            bajaron=[u for u in no_terminadas if u not in ya_estimadas_que_no_cuentan],
            ya_estimadas_que_no_cuentan=ya_estimadas_que_no_cuentan,
            ya_estimadas_con_otro_nombre=con_otro_nombre,
            precargadas_sin_terminar=precargadas_sin_terminar,
            precargadas_que_no_cuentan=precargadas_que_no_cuentan,
            sin_etiqueta=del_concepto.sin_etiqueta if del_concepto else [],
        )
    return resultado


def _que_no_cuentan(sin_terminar_hoy: list[Unidad], guardadas: list[UnidadEstimada]):
    """De las unidades guardadas que hoy no están terminadas, las que el concepto ya no cuenta:
    una vivienda quitada del lote o del prototipo, un nivel que se quedó sin partidas, un lote
    retirado. Las otras se emparejan con una que cuenta hoy y alguna de sus partidas no está al
    100 %: esas sí bajaron."""
    return _sin_pareja(sin_terminar_hoy, guardadas)


def _sin_pareja(hoy: list[Unidad], guardadas: list[UnidadEstimada]) -> list[UnidadEstimada]:
    """Las guardadas que no se emparejan con ninguna de `hoy` (`_emparejar`)."""
    return _emparejar(hoy, guardadas)[2]


def _precargadas(estimacion: EstimacionAlCliente) -> dict[int, list[UnidadEstimada]]:
    """Las unidades de la cancelada que este borrador reemplaza y que entran aunque hoy no estén
    terminadas: las que su concepto sigue contando, de un lote que sigue en el contrato (ADR 0022).
    Las que se contaron con otra unidad de conteo o con posiciones que ya no tiene no vuelven: el
    borrador propone las de hoy, y el que se quedó sin posiciones cuenta a mano, no por las dos. Le
    queda una de sus posiciones si alguna de las partidas que la completaban es de una posición
    ligada hoy."""
    if not estimacion.reemplaza_a_id:
        return _por_concepto([])
    guardadas = unidades.cuentan_asi_hoy(
        UnidadEstimada.objects.filter(
            estimacion=estimacion.reemplaza_a_id,
            lote__in=LoteDelContrato.objects.filter(contrato=estimacion.contrato).values("lote"),
        ).select_related("concepto", "lote", "lote__manzana")
    )
    ligadas: dict[int, set[int]] = defaultdict(set)
    for concepto, posicion in PosicionLigada.objects.filter(
        contrato=estimacion.contrato
    ).values_list("concepto", "partida"):
        ligadas[concepto].add(posicion)
    partidas = PartidaDeControl.objects.in_bulk({pk for u in guardadas for pk in u.partidas})

    def le_queda_una_posicion(unidad: UnidadEstimada) -> bool:
        return any(
            vigente.clave_de_posicion(partidas[pk]) in ligadas[unidad.concepto_id]
            for pk in unidad.partidas
            if pk in partidas
        )

    return _por_concepto(u for u in guardadas if le_queda_una_posicion(u))


def _por_concepto(guardadas) -> dict[int, list[UnidadEstimada]]:
    resultado: dict[int, list[UnidadEstimada]] = defaultdict(list)
    for unidad in guardadas:
        resultado[unidad.concepto_id].append(unidad)
    return resultado


def _desde_lo_guardado(guardadas: list[UnidadEstimada]) -> list[Unidad]:
    """Las unidades guardadas como las propone el borrador, con sus partidas ligadas (para las
    fotos propuestas)."""
    partidas = PartidaDeControl.objects.in_bulk({pk for u in guardadas for pk in u.partidas})
    return [
        unidades.guardada(u, (partidas[pk] for pk in u.partidas if pk in partidas))
        for u in guardadas
    ]


def _emparejar(hoy: list[Unidad], estimadas: list[UnidadEstimada]):
    """Empareja una a una unidades del concepto de hoy con unidades ya guardadas (estimadas, o de
    la cancelada): primero por su identidad (lote, nivel y orientación) y, las que queden, por
    lote y nivel (la misma etiqueta o alguna partida ligada en común). Así renombrar un nivel o
    cambiar la orientación de una vivienda no vuelve a proponer lo ya estimado: en un lote y nivel
    se proponen a lo más las viviendas que faltan por estimar. Devuelve (las de hoy sin pareja;
    las emparejadas con otro nombre; las guardadas sin pareja). Con las terminadas de hoy, son
    las nuevas, las que se avisan con otro nombre y las que hoy no están terminadas, que bajaron
    o ya no se cuentan (`_que_no_cuentan` las separa)."""
    libres = list(estimadas)
    sin_pareja = []
    for unidad in hoy:
        igual = next((ya for ya in libres if _identidad(ya) == unidad.clave), None)
        if igual is None:
            sin_pareja.append(unidad)
        else:
            libres.remove(igual)
    nuevas, con_otro_nombre = [], []
    for unidad in sin_pareja:
        suyas = {p.pk for p in unidad.partidas}
        ya = next(
            (
                ya
                for ya in libres
                if ya.lote_id == unidad.lote.pk
                and (ya.etiqueta == unidad.etiqueta or suyas & set(ya.partidas))
            ),
            None,
        )
        if ya is None:
            nuevas.append(unidad)
        else:
            libres.remove(ya)
            con_otro_nombre.append((unidad, ya))
    return nuevas, con_otro_nombre, libres


def _identidad(unidad: UnidadEstimada) -> tuple[int, str, str]:
    return (unidad.lote_id, unidad.etiqueta, unidad.orientacion)


def _congeladas(estimacion: EstimacionAlCliente) -> dict[int, _Propuesta]:
    resultado: dict[int, _Propuesta] = defaultdict(_Propuesta)
    for unidad in UnidadEstimada.objects.filter(estimacion=estimacion).select_related(
        "lote", "lote__manzana"
    ):
        resultado[unidad.concepto_id].unidades.append(unidades.guardada(unidad))
    return dict(resultado)


def _viviendas(suyas: list[Unidad]) -> int:
    """Las viviendas con alguna unidad: la de una vivienda, las del nivel de una unidad por nivel
    y todas las del lote de un edificio."""
    if not suyas:
        return 0
    por_lote = vigente.viviendas({u.lote.pk for u in suyas})
    tocadas = set()
    for u in suyas:
        for v in por_lote.get(u.lote.pk, []):
            if (not u.etiqueta or v.etiqueta == u.etiqueta) and (
                not u.orientacion or v.orientacion == u.orientacion
            ):
                tocadas.add((u.lote.pk, v.etiqueta, v.orientacion))
    return len(tocadas)


def volumenes(estimaciones) -> dict[int, dict[int, Decimal]]:
    """El volumen de cada concepto en cada estimación emitida o cancelada: sus unidades
    congeladas más su volumen a mano. Dos consultas."""
    pks = [e.pk for e in estimaciones]
    resultado: dict[int, dict[int, Decimal]] = {pk: defaultdict(lambda: CERO) for pk in pks}
    for estimacion, concepto in UnidadEstimada.objects.filter(estimacion__in=pks).values_list(
        "estimacion", "concepto"
    ):
        resultado[estimacion][concepto] += 1
    for estimacion, concepto, volumen in VolumenAMano.objects.filter(
        estimacion__in=pks
    ).values_list("estimacion", "concepto", "volumen"):
        resultado[estimacion][concepto] += volumen
    return resultado


def fotos_propuestas(
    estimacion: EstimacionAlCliente, concepto: ConceptoDelContrato, contenido=None
) -> list[FotoDeAvance]:
    """Las fotos de las capturas con fecha hasta el fin del periodo de las partidas de las
    unidades del concepto en el borrador, la más reciente primero. Con `contenido`, sin volver a
    leer lo que ya leyó."""
    contenido = contenido or de(estimacion)
    return contenido.fotos_de_avance_por_concepto.get(concepto.pk, [])

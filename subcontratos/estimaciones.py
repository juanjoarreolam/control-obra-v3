"""La estimación de subcontrato (#227): lo que se le paga a un contratista, subcontrato o destajo,
por los incrementos de paso capturados de su alcance (ADR 0003 y 0012). Los permisos de ver y
editar los pregunta la pantalla; autorizar lo pregunta este módulo: nadie que la haya llenado o
enviado la autoriza, salvo dirección (`autores`).

    borrador(contrato, hoy=None) -> Contenido        # el borrador, armado al abrirlo
    de(estimacion) -> Contenido                      # cualquiera: el borrador calculado, las
                                                     # enviadas como se congelaron
    del_contrato(contrato) -> [EstimacionDeSubcontrato]   # las enviadas, la más nueva primero
    autorizadas(contrato) -> QuerySet                # por número
    periodo_propuesto(contrato, hoy=None) -> (inicio, fin) | None   # None: hoy no cabe ninguno
    paso_al(fila, validado, dia) -> int              # la regla de los renglones, la misma del
                                                     # devengado (`devengado`)
    registrar_semana_terminada(fuente) -> la anterior   # fuente(obra, hoy) -> (inicio, fin)

    cambiar_periodo(quien, contrato, *, inicio, fin)       # hasta hoy, después de la anterior
    sobrescribir_amortizacion(quien, contrato, *, monto, motivo)   # monto None: la calculada
    sobrescribir_retencion(quien, contrato, retencion, *, monto, motivo) -> RetencionDelContrato
                                                     # una de las del contrato, de cero o más
    agregar_deduccion(quien, contrato, *, texto, monto) -> DeduccionDeLaEstimacion
    quitar_deduccion(quien, deduccion)
    agregar_devolucion(quien, contrato, retencion, *, monto) -> DevolucionDeRetencion   # una de
                                                     # las del contrato, sin rebasar lo que
                                                     # tiene por devolver
    quitar_devolucion(quien, devolucion)

    enviar(quien, contrato) -> EstimacionDeSubcontrato     # borrador -> por autorizar
    autorizar(quien, estimacion, *, huella_vista=None) / rechazar(quien, estimacion, motivo)
    huella(contenido) -> str                         # de lo que muestra su página, con clave
    autorizable(usuario, estimacion) -> bool
    no_autoriza_por_autor(usuario, estimacion) -> bool   # por autorizar, con el permiso, y no le
                                                     # toca por ser su autor: la pantalla se lo dice
    autores(estimacion) -> {pk}                      # quien la envió y quienes la llenaron o la
                                                     # enviaron alguna vez
    donde_es_autor(usuario) -> Q                     # lo mismo en la base, para filtrar
                                                     # estimaciones

**Renglones.** Por cada partida × lote del alcance (vigente, o quitada por un cambio), del paso
ya estimado (el de su último renglón en una autorizada o, si nunca se estimó, su **paso base**)
al paso al fin del periodo (`avance.capturas.pasos(al=fin)`, por fecha de captura; para una
quitada, a lo más el paso con que salió): lo que vale la fila de su paso base al paso nuevo menos
lo que valía de su paso base al ya estimado, cada uno a centavos (enmienda del 2026-11-11 del
ADR 0021; puede diferir un centavo de precio × incremento / 100). Lo que bajó entra negativo.
No hay periodos cerrados: entra todo el avance capturado hasta el fin que no se ha estimado.

**Borrador.** Uno por contrato autorizado, cuando no hay otra estimación por autorizar. No guarda
lo calculado: se arma al abrirlo. Su fila nace con lo primero que se le captura (periodo,
deducciones, sobrescrituras) o al enviarlo. Su periodo, mientras no se capture, es el propuesto,
con las mismas reglas que el capturado (`cambiar_periodo`): en un destajo, la última semana de la
obra terminada (la da `programa`, que registra su fuente al arrancar: `subcontratos` no conoce el
programa), recortada para empezar después de la anterior; en un subcontrato, del día siguiente al
fin de la anterior (o la fecha de alta) a hoy. Si hoy no cabe ninguno (la anterior llega a hoy),
el borrador dice desde cuándo se estima la siguiente y no se envía.

**Enviar** congela renglones y carátula, con cada retención del contrato y sus devoluciones de
retención. No se envía con importe negativo (lo que bajó queda **por descontar** y se resta en la
siguiente con importe positivo), ni con importe cero salvo que devuelva algo (la que solo
devuelve, para regresar el fondo de garantía al terminar), ni con líquido negativo.
**Rechazar** (con motivo) la devuelve a borrador: se recalcula al abrirla, con el periodo
propuesto otra vez; deducciones, devoluciones y sobrescrituras se quedan. Quien la envió recibe
un aviso con el motivo y la liga al borrador. **Autorizar** la deja así para siempre y va al
historial de cambios.

**Autorizar vale para lo que se vio** (spec #186). El formulario lleva la `huella` de lo que muestra
la página: el periodo, los renglones y la carátula. Con el contrato ya bloqueado, y después de las
demás reglas, si la estimación ya es otra no se autoriza y se pide revisarla. Reenviada idéntica sí:
quién la envió y cuándo no cuentan, ni lo que la página no muestra. Rechazar no la lleva, porque no
aplica nada.

**Quién es su autor** (ADR 0002). Quien la llenó o la envió en cualquier momento: cada captura
del borrador que le cambia algo (periodo, amortización, retención, deducciones y devoluciones,
también quitarlas) y el envío lo anotan en `intervinieron`, que ni un rechazo ni un reenvío
borran. Guardar lo que ya tenía no anota, ni le crea la fila al borrador. Lo que se rechaza
tampoco: la transacción lo deshace. Capturar avance no es llenarla. Ninguno de sus autores la
autoriza ni la rechaza, salvo dirección en su obra.

Toda operación toma primero el candado del contrato (`contratos.bloquear`), el único (ADR 0010).
"""

import datetime
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Max, Q, QuerySet
from django.urls import reverse
from django.utils import timezone

from avance import capturas
from cobro.contratos import centavos
from cuentas import fechas, historial
from cuentas import huella as huellas
from cuentas.acciones import Accion
from cuentas.permisos import puede, tiene
from cuentas.pesos import pesos
from obras import avisos
from presupuesto import tipo_de_presupuesto, vigente
from subcontratos import caratula, contratos, pantallas
from subcontratos.models import (
    ContratoConContratista,
    DeduccionDeLaEstimacion,
    DevolucionDeRetencion,
    EstadoDeContrato,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
    PartidaDelAlcance,
    RenglonEstimado,
    RetencionDeLaEstimacion,
    RetencionDelContrato,
    TipoDeContrato,
)

CERO = Decimal("0.00")

_SAL_DE_LA_HUELLA = "subcontratos.estimaciones"

FuenteDeSemana = Callable[[object, datetime.date], tuple[datetime.date, datetime.date]]

_semana_terminada: FuenteDeSemana | None = None


class EstimacionRechazada(Exception):
    """Lo que se intentó no se puede hacer; el mensaje es para quien lo intentó."""


RETENCION_DE_CERO_O_MAS = (
    "La retención es de cero o más: para regresarle al contratista lo retenido, agrega una "
    "devolución de retención."
)


def registrar_semana_terminada(fuente: FuenteDeSemana | None) -> FuenteDeSemana | None:
    """`programa` declara al arrancar cuál es la última semana terminada de una obra
    (`fuente(obra, hoy) -> (inicio, fin)`); devuelve la fuente anterior. Sin fuente, el periodo
    de un destajo se propone como el de un subcontrato."""
    global _semana_terminada
    anterior, _semana_terminada = _semana_terminada, fuente
    return anterior


# Lo que muestran las pantallas.


@dataclass(frozen=True)
class Renglon:
    partida_del_alcance: PartidaDelAlcance
    anterior: int  # el paso ya estimado (o el paso base)
    paso: int  # el validado al fin del periodo
    precio: Decimal
    importe: Decimal

    @property
    def partida(self):
        return self.partida_del_alcance.partida

    @property
    def lote(self):
        return self.partida_del_alcance.lote

    @property
    def incremento(self) -> int:
        return self.paso - self.anterior


@dataclass(frozen=True)
class Contenido:
    estimacion: EstimacionDeSubcontrato  # el borrador puede no estar guardado aún
    inicio: datetime.date | None  # None si hoy no cabe ningún periodo (`sin_periodo`)
    fin: datetime.date | None
    propuesto: bool  # el periodo es el propuesto (el borrador no lo ha capturado)
    renglones: list[Renglon]
    caratula: caratula.Caratula
    sin_periodo: str = ""  # por qué hoy no cabe ningún periodo; vacío si cabe

    @property
    def importe(self) -> Decimal:
        return self.caratula.actual.importe

    @property
    def por_descontar(self) -> Decimal:
        return self.caratula.actual.por_descontar

    @property
    def deducciones(self) -> list[DeduccionDeLaEstimacion]:
        return self.caratula.actual.lista_de_deducciones

    @property
    def devoluciones(self) -> tuple[DevolucionDeRetencion, ...]:
        return self.caratula.actual.devoluciones

    @property
    def por_que_no_se_envia(self) -> str:
        """Vacío si se puede enviar."""
        if self.sin_periodo:
            return self.sin_periodo
        if self.importe < 0 or (self.importe == 0 and not self.devoluciones):
            if self.por_descontar:
                return (
                    f"El importe del periodo es de {pesos(self.importe)}: no tiene importe "
                    "positivo y no se envía. Lo que bajó queda por descontar en la siguiente "
                    "estimación con importe positivo."
                )
            return (
                "La estimación no tiene importe: no hay avance por estimar ni devoluciones de "
                "retención."
            )
        if self.caratula.actual.liquido < 0:
            # Pasa cuando un cambio sacó del contrato lo que respaldaba el anticipo.
            if (amortiza := self.caratula.actual.amortizacion.aplicada) > self.importe:
                return (
                    f"La amortización del anticipo ({pesos(amortiza)}) es mayor que el importe "
                    f"del periodo ({pesos(self.importe)}): el líquido sale negativo. Puedes "
                    "sobrescribir la amortización, con su motivo."
                )
            return "El líquido sale negativo: revisa las deducciones y las retenciones."
        return ""

    @property
    def enviable(self) -> bool:
        return not self.por_que_no_se_envia


def borrador(contrato: ContratoConContratista, hoy: datetime.date | None = None) -> Contenido:
    """El borrador del contrato, calculado ahora (no se guarda). `EstimacionRechazada` si el
    contrato no está autorizado o tiene una estimación por autorizar."""
    contrato = ContratoConContratista.objects.select_related("obra", "contratista").get(
        pk=contrato.pk
    )
    return _contenido(_borrador_de(contrato), hoy)


def de(estimacion: EstimacionDeSubcontrato) -> Contenido:
    estimacion = EstimacionDeSubcontrato.objects.select_related(
        "contrato__obra", "contrato__contratista"
    ).get(pk=estimacion.pk)
    return _contenido(estimacion)


def del_contrato(contrato: ContratoConContratista) -> list[EstimacionDeSubcontrato]:
    return list(
        EstimacionDeSubcontrato.objects.filter(contrato=contrato)
        .exclude(estado=EstadoDeEstimacion.BORRADOR)
        .select_related("contrato", "enviada_por", "autorizada_por")
        .order_by("-numero")
    )


def autorizadas(contrato: ContratoConContratista) -> QuerySet[EstimacionDeSubcontrato]:
    return EstimacionDeSubcontrato.objects.filter(
        contrato=contrato, estado=EstadoDeEstimacion.AUTORIZADA
    ).order_by("numero")


def periodo_propuesto(
    contrato: ContratoConContratista, hoy: datetime.date | None = None
) -> tuple[datetime.date, datetime.date] | None:
    """El periodo del borrador mientras no se captura, con las reglas de `cambiar_periodo`. None
    si hoy no cabe ninguno: la anterior autorizada llega a hoy o, en un destajo, después de la
    última semana terminada."""
    inicio, fin, _ = _propuesta(contrato, hoy or timezone.localdate())
    return (inicio, fin) if inicio <= fin else None


def _propuesta(
    contrato: ContratoConContratista, hoy: datetime.date
) -> tuple[datetime.date, datetime.date, EstimacionDeSubcontrato | None]:
    """El periodo propuesto, vacío (inicio después del fin) si no cabe, y la anterior autorizada.
    Un destajo propone la última semana terminada, recortada para empezar después de la
    anterior; un subcontrato, del día siguiente al fin de la anterior (o la fecha de alta, en el
    día de la obra) a hoy. Solo queda vacío con una anterior."""
    anterior = autorizadas(contrato).order_by("-numero").first()
    despues = anterior.fin + datetime.timedelta(days=1) if anterior is not None else None
    if contrato.tipo == TipoDeContrato.DESTAJO and _semana_terminada is not None:
        inicio, fin = _semana_terminada(contrato.obra, hoy)
        return max(inicio, despues or inicio), fin, anterior
    return despues or timezone.localdate(contrato.creado_en), hoy, anterior


# Capturar en el borrador.


@transaction.atomic
def cambiar_periodo(
    quien, contrato: ContratoConContratista, *, inicio: datetime.date, fin: datetime.date
) -> None:
    """El periodo del borrador: termina hoy o antes (lo capturado después aún no pasa) y empieza
    después del fin de la anterior autorizada, sin encimarse con ella."""
    if inicio is None or fin is None:
        raise EstimacionRechazada("Escribe el inicio y el fin del periodo.")
    if fin < inicio:
        raise EstimacionRechazada("El periodo termina antes de empezar: el fin antes del inicio.")
    if fin > timezone.localdate():
        raise EstimacionRechazada(
            "El periodo termina después de hoy: se estima el avance capturado hasta hoy o antes."
        )
    estimacion = _para_capturar(contrato)
    anterior = autorizadas(estimacion.contrato).order_by("-numero").first()
    if anterior is not None and inicio <= anterior.fin:
        raise EstimacionRechazada(
            f"La Estimación {anterior.numero} llega al {fechas.fecha(anterior.fin)}: el periodo "
            "empieza después."
        )
    if (estimacion.inicio, estimacion.fin) == (inicio, fin):
        return
    estimacion.inicio, estimacion.fin = inicio, fin
    _la_lleno(quien, estimacion, "inicio", "fin")


@transaction.atomic
def sobrescribir_amortizacion(
    quien, contrato: ContratoConContratista, *, monto: Decimal | None, motivo: str
) -> None:
    """La amortización del borrador pasa a ser `monto`, con su motivo; la calculada se conserva.
    `monto` None vuelve a la calculada."""
    if monto is not None:
        if monto < 0:
            raise EstimacionRechazada("La amortización es de cero o más.")
        monto, motivo = centavos(monto), _motivo(motivo, "sobrescribir la amortización")
    else:
        motivo = ""
    estimacion = _para_capturar(contrato)
    if (estimacion.amortizacion_sobrescrita, estimacion.motivo_de_la_amortizacion) == (
        monto,
        motivo,
    ):
        return
    estimacion.amortizacion_sobrescrita, estimacion.motivo_de_la_amortizacion = monto, motivo
    _la_lleno(quien, estimacion, "amortizacion_sobrescrita", "motivo_de_la_amortizacion")


@transaction.atomic
def sobrescribir_retencion(
    quien, contrato: ContratoConContratista, retencion, *, monto: Decimal | None, motivo: str
) -> RetencionDelContrato:
    """Una retención del contrato (`RetencionDelContrato` o su pk) pasa a retener `monto` en el
    borrador, de cero o más, con su motivo, que es su nota; la calculada se conserva. Lo retenido
    se le regresa al contratista con una devolución (`agregar_devolucion`), no con una retención
    negativa. `monto` None vuelve a la calculada. Devuelve la retención."""
    if monto is not None:
        if monto < 0:
            raise EstimacionRechazada(RETENCION_DE_CERO_O_MAS)
        monto, motivo = centavos(monto), _motivo(motivo, "sobrescribir la retención")
    estimacion = _para_capturar(contrato)
    suya = _retencion_del_contrato(estimacion.contrato, retencion)
    # En el borrador, la fila de la retención existe solo si se sobrescribió.
    sobrescrita = (
        RetencionDeLaEstimacion.objects.filter(estimacion=estimacion, retencion=suya).first()
        if estimacion.pk
        else None
    )
    if monto is None:
        if sobrescrita is not None:
            sobrescrita.delete()
            _la_lleno(quien, estimacion)
    elif sobrescrita is None or (sobrescrita.sobrescrita, sobrescrita.motivo) != (monto, motivo):
        _la_lleno(quien, estimacion)
        RetencionDeLaEstimacion.objects.update_or_create(
            estimacion=estimacion, retencion=suya, defaults={"sobrescrita": monto, "motivo": motivo}
        )
    return suya


@transaction.atomic
def agregar_deduccion(
    quien, contrato: ContratoConContratista, *, texto: str, monto: Decimal | None
) -> DeduccionDeLaEstimacion:
    texto = (texto or "").strip()
    if not texto:
        raise EstimacionRechazada("Escribe qué se deduce: lo verá el contratista.")
    if monto is None or monto <= 0:
        raise EstimacionRechazada("El monto de la deducción es mayor que cero.")
    estimacion = _para_capturar(contrato)
    _la_lleno(quien, estimacion)
    return DeduccionDeLaEstimacion.objects.create(
        estimacion=estimacion, texto=texto, monto=centavos(monto)
    )


@transaction.atomic
def quitar_deduccion(quien, deduccion: DeduccionDeLaEstimacion) -> None:
    estimacion = _solo_en_el_borrador(deduccion.estimacion)
    quitadas, _ = DeduccionDeLaEstimacion.objects.filter(pk=deduccion.pk).delete()
    if quitadas:
        _la_lleno(quien, estimacion)


@transaction.atomic
def agregar_devolucion(
    quien, contrato: ContratoConContratista, retencion, *, monto: Decimal | None
) -> DevolucionDeRetencion:
    """Una devolución de una retención del contrato (`RetencionDelContrato` o su pk) en el
    borrador, por `monto` sin IVA, sin rebasar lo que esa retención tiene por devolver
    (`caratula.Caratula.para_devolver`)."""
    if monto is None or monto <= 0:
        raise EstimacionRechazada("El monto de la devolución es mayor que cero.")
    monto = centavos(monto)
    estimacion = _para_capturar(contrato)
    _la_lleno(quien, estimacion)  # si se rechaza, la transacción lo deshace
    suya = _retencion_del_contrato(estimacion.contrato, retencion)
    (saldo,) = (s for s in caratula.de(estimacion).para_devolver if s.retencion.pk == suya.pk)
    if monto > saldo.por_devolver:
        raise EstimacionRechazada(
            f"{suya.nombre} tiene {pesos(saldo.por_devolver)} por devolver: la devolución no lo "
            "rebasa."
        )
    return DevolucionDeRetencion.objects.create(estimacion=estimacion, retencion=suya, monto=monto)


@transaction.atomic
def quitar_devolucion(quien, devolucion: DevolucionDeRetencion) -> None:
    estimacion = _solo_en_el_borrador(devolucion.estimacion)
    quitadas, _ = DevolucionDeRetencion.objects.filter(pk=devolucion.pk).delete()
    if quitadas:
        _la_lleno(quien, estimacion)


# Enviar, autorizar y rechazar.


@transaction.atomic
def enviar(quien, contrato: ContratoConContratista) -> EstimacionDeSubcontrato:
    """El borrador pasa a por autorizar con sus renglones y su carátula congelados."""
    contrato = contratos.bloquear(contrato)
    contenido = _contenido(_borrador_de(contrato))
    if motivo := contenido.por_que_no_se_envia:
        raise EstimacionRechazada(motivo)
    estimacion, fila = contenido.estimacion, contenido.caratula.actual
    estimacion.inicio, estimacion.fin = contenido.inicio, contenido.fin
    estimacion.importe = fila.importe
    estimacion.por_descontar = fila.por_descontar
    estimacion.amortizacion_calculada = fila.amortizacion.calculada
    estimacion.tasa_de_iva = fila.tasa_de_iva
    estimacion.iva = fila.iva
    estimacion.liquido = fila.liquido
    estimacion.monto_del_contrato = contenido.caratula.monto
    estimacion.por_amortizar_inicial = contenido.caratula.alta.por_amortizar
    estimacion.estado = EstadoDeEstimacion.POR_AUTORIZAR
    estimacion.enviada_por, estimacion.enviada_en = quien, timezone.now()
    try:
        with transaction.atomic():
            estimacion.save()
    except IntegrityError:
        raise EstimacionRechazada(
            f"El {contrato.folio} ya tiene una estimación abierta: vuelve a abrirla."
        ) from None
    estimacion.intervinieron.add(quien)  # un reenvío de otro no lo borra
    RenglonEstimado.objects.bulk_create(
        RenglonEstimado(
            estimacion=estimacion,
            partida_del_alcance=r.partida_del_alcance,
            paso_anterior=r.anterior,
            paso=r.paso,
            precio=r.precio,
            importe=r.importe,
        )
        for r in contenido.renglones
    )
    _congelar_las_retenciones(estimacion, fila.retenciones)
    return estimacion


@transaction.atomic
def autorizar(
    quien, estimacion: EstimacionDeSubcontrato, *, huella_vista: str | None = None
) -> None:
    """Dirección la autoriza: ya no cambia, y congela los días de crédito que su contrato tiene
    ahora (spec #35). Queda en el historial de cambios. `huella_vista` es la `huella` que traía la
    pantalla (vacía si no la traía): si no es la de ahora, no se autoriza. None es una llamada sin
    pantalla y no compara."""
    contrato = contratos.bloquear(estimacion.contrato)
    estimacion = _por_autorizar(quien, contrato, estimacion)
    if huella_vista is not None and huella_vista != huella(_contenido(estimacion)):
        raise EstimacionRechazada(
            f"La {estimacion} cambió desde que abriste la pantalla: revísala y vuelve a autorizar."
        )
    estimacion.estado = EstadoDeEstimacion.AUTORIZADA
    estimacion.autorizada_por, estimacion.autorizada_en = quien, timezone.now()
    estimacion.dias_de_credito = contrato.dias_de_credito
    estimacion.save(update_fields=["estado", "autorizada_por", "autorizada_en", "dias_de_credito"])
    historial.registrar(
        quien,
        f"Autorizó la estimación {estimacion.numero} del contrato {contrato} en {contrato.obra}.",
        detalle=_detalle(estimacion),
    )


@transaction.atomic
def rechazar(quien, estimacion: EstimacionDeSubcontrato, motivo: str) -> None:
    """Quien puede autorizarla la rechaza con motivo: vuelve a borrador, sin lo congelado y con
    el periodo propuesto; se recalcula al abrirla. Queda en el historial de cambios."""
    motivo = _motivo(motivo, "rechazarla")
    contrato = contratos.bloquear(estimacion.contrato)
    estimacion = _por_autorizar(quien, contrato, estimacion)
    enviada_por = estimacion.enviada_por  # se borra con lo congelado
    RenglonEstimado.objects.filter(estimacion=estimacion).delete()
    retenciones = RetencionDeLaEstimacion.objects.filter(estimacion=estimacion)
    retenciones.filter(sobrescrita__isnull=True).delete()
    retenciones.update(calculada=None)
    estimacion.estado = EstadoDeEstimacion.BORRADOR
    for campo in _CONGELADOS:
        setattr(estimacion, campo, None)
    estimacion.rechazada_por, estimacion.rechazada_en = quien, timezone.now()
    estimacion.motivo_del_rechazo = motivo
    estimacion.save()
    historial.registrar(
        quien,
        f"Rechazó la estimación {estimacion.numero} del contrato {contrato} en {contrato.obra}: "
        f"{motivo}",
        detalle=_detalle(estimacion),
    )
    avisos.avisar(
        contrato.obra,
        f"{quien} rechazó la Estimación {estimacion.numero} del {contrato.folio}: {motivo}",
        a=[enviada_por],
        de=quien,
        enlace=reverse("subcontratos:borrador", args=[contrato.pk]),
        abre=pantallas.abre_el_borrador,
    )


def huella(contenido: Contenido) -> str:
    """La huella con clave de lo que la página de una enviada muestra de ella: el periodo, los
    renglones y la carátula, con los saldos del contrato y las autorizadas hasta ella. Los renglones
    y las deducciones van por sus datos y no por su pk, que cambia al quitarlas y volverlas a
    agregar. No entra lo que la página no pinta (`Caratula.anticipos`, los días de crédito) ni quién
    la envió."""
    suya = contenido.caratula
    renglones = [
        (r.partida.pk, r.lote.pk if r.lote else 0, r.anterior, r.paso, r.precio, r.importe)
        for r in contenido.renglones
    ]
    saldos = [(s.retencion.nombre, s.retenido, s.devuelto) for s in suya.por_retencion]
    return huellas.de(
        _SAL_DE_LA_HUELLA,
        (
            contenido.estimacion.pk,
            sorted(renglones),
            [_lo_que_se_ve(fila) for fila in suya.filas],
            suya.monto,
            (suya.alta.ya_estimado, suya.alta.por_amortizar, suya.alta.retenido),
            sorted(saldos),
        ),
    )


def _lo_que_se_ve(fila: caratula.Fila) -> tuple:
    """Una fila de la carátula, como datos simples, para la `huella`."""
    una = fila.estimacion
    amortiza = fila.amortizacion
    retenciones = [
        (r.retencion.nombre, r.calculada, r.sobrescrita, r.motivo) for r in fila.retenciones
    ]
    return (
        (una.numero, una.inicio, una.fin),
        (fila.importe, fila.por_descontar),
        (amortiza.calculada, amortiza.sobrescrita, amortiza.motivo),
        (fila.tasa_de_iva, fila.iva),
        sorted(retenciones, key=lambda r: r[0]),
        sorted((d.retencion.nombre, d.monto) for d in fila.devoluciones),
        sorted((d.texto, d.monto) for d in fila.lista_de_deducciones),
    )


def autorizable(usuario, estimacion: EstimacionDeSubcontrato) -> bool:
    """¿Está por autorizar y le toca a `usuario` (ninguno de sus autores, salvo dirección)?"""
    return estimacion.estado == EstadoDeEstimacion.POR_AUTORIZAR and le_toca_autorizar(
        usuario, estimacion
    )


def le_toca_autorizar(usuario, estimacion: EstimacionDeSubcontrato) -> bool:
    """Sin mirar su estado: ninguno de sus autores (`autores`) la autoriza ni la rechaza, salvo
    dirección en su obra. Una sola pregunta."""
    return puede(
        usuario,
        Accion.AUTORIZAR_SUBCONTRATOS,
        estimacion.contrato.obra_id,
        autor=autores(estimacion),
    )


def no_autoriza_por_autor(usuario, estimacion: EstimacionDeSubcontrato) -> bool:
    """¿Está por autorizar y `usuario`, que tiene el permiso de autorizarla en su obra, no la
    autoriza por ser uno de sus autores? A él la pantalla le dice por qué; a quien no tiene el
    permiso, no."""
    return (
        estimacion.estado == EstadoDeEstimacion.POR_AUTORIZAR
        and tiene(usuario, Accion.AUTORIZAR_SUBCONTRATOS, estimacion.contrato.obra_id)
        and not le_toca_autorizar(usuario, estimacion)
    )


def autores(estimacion: EstimacionDeSubcontrato) -> set[int]:
    """Los pks de quienes no la autorizan, salvo dirección: quien la envió y quienes la llenaron
    o la enviaron alguna vez (`intervinieron`). Sin ninguno (un borrador sin capturas), vacío.
    `enviada_por` protege a la que se envió antes de que se anotara quién intervino (ADR 0002,
    enmienda del 2026-12-21). En la base lo dice `donde_es_autor`: un autor nuevo entra en las
    dos."""
    if estimacion.pk is None:
        return set()
    suyos = {estimacion.enviada_por_id, *(u.pk for u in estimacion.intervinieron.all())}
    return suyos - {None}


def donde_es_autor(usuario) -> Q:
    """Para filtrar estimaciones: aquellas de las que `usuario` es autor (`autores`, en la
    base). Quienes intervinieron van en una subconsulta y no en un join, que repetiría cada
    estimación por cada persona que intervino e inflaría lo que se cuente después."""
    la_lleno = EstimacionDeSubcontrato.objects.filter(intervinieron=usuario.pk).values("pk")
    return Q(enviada_por=usuario.pk) | Q(pk__in=la_lleno)


# Lo de dentro.

_CONGELADOS = (
    "inicio",
    "fin",
    "importe",
    "por_descontar",
    "amortizacion_calculada",
    "tasa_de_iva",
    "iva",
    "liquido",
    "monto_del_contrato",
    "por_amortizar_inicial",
    "enviada_por",
    "enviada_en",
)

# La ficha del lote (manzana y etapa), para su banda en la pantalla (`vista_de_la_estimacion`).
_PARA_NOMBRAR = (
    *vigente.para_nombrar(partida="partida", lote="lote"),
    "lote__manzana",
    "lote__etapa",
    "renglon",
)


def _borrador_de(contrato: ContratoConContratista) -> EstimacionDeSubcontrato:
    """La fila del borrador o, si aún no se le captura nada, una sin guardar con el número que
    le toca."""
    if contrato.estado != EstadoDeContrato.AUTORIZADO:
        raise EstimacionRechazada(
            f"El {contrato.folio} no está autorizado: sus estimaciones empiezan cuando dirección "
            "lo autorice."
        )
    abierta = (
        EstimacionDeSubcontrato.objects.filter(
            contrato=contrato,
            estado__in=[EstadoDeEstimacion.BORRADOR, EstadoDeEstimacion.POR_AUTORIZAR],
        )
        .select_related("contrato")
        .first()
    )
    if abierta is None:
        ultimo = EstimacionDeSubcontrato.objects.filter(contrato=contrato).aggregate(
            n=Max("numero")
        )["n"]
        return EstimacionDeSubcontrato(contrato=contrato, numero=(ultimo or 0) + 1)
    if not abierta.es_borrador:
        raise EstimacionRechazada(
            f"La estimación {abierta.numero} del {contrato.folio} está por autorizar: la "
            "siguiente se arma cuando dirección la autorice o la rechace."
        )
    abierta.contrato = contrato
    return abierta


def _para_capturar(contrato: ContratoConContratista) -> EstimacionDeSubcontrato:
    """Bloquea el contrato y devuelve su borrador (`_borrador_de`): su fila o, si aún no se le
    captura nada, una sin guardar, que nace con el primer cambio (`_la_lleno`)."""
    return _borrador_de(contratos.bloquear(contrato))


def _solo_en_el_borrador(estimacion: EstimacionDeSubcontrato) -> EstimacionDeSubcontrato:
    """Bloquea su contrato y la devuelve releída; si ya no es el borrador (se envió), se
    rechaza."""
    contratos.bloquear(estimacion.contrato)
    estimacion = EstimacionDeSubcontrato.objects.select_related("contrato").get(pk=estimacion.pk)
    if not estimacion.es_borrador:
        raise EstimacionRechazada(
            f"La {estimacion} ya está {estimacion.get_estado_display().lower()}: solo se cambia "
            "el borrador."
        )
    return estimacion


def _la_lleno(quien, estimacion: EstimacionDeSubcontrato, *campos: str) -> None:
    """`quien` le cambió algo al borrador: queda entre sus autores. Guarda `campos`, lo que le
    cambió a su fila, que nace aquí si aún no la tenía. Solo se llama con un cambio: guardar lo
    que ya tenía no es llenarla (ADR 0002). Lo que quien llama rechace después lo deshace su
    transacción."""
    if estimacion.pk is None:
        estimacion.save()
    elif campos:
        estimacion.save(update_fields=campos)
    estimacion.intervinieron.add(quien)


def _retencion_del_contrato(contrato: ContratoConContratista, retencion) -> RetencionDelContrato:
    """`contratos.retencion_del_contrato`; si es de otro contrato, se rechaza."""
    suya = contratos.retencion_del_contrato(contrato, retencion)
    if suya is None:
        raise EstimacionRechazada("Esa retención no es de este contrato.")
    return suya


def _congelar_las_retenciones(
    estimacion: EstimacionDeSubcontrato, retenciones: tuple[caratula.RetencionDeLaFila, ...]
) -> None:
    """Cada retención del contrato guarda en la estimación su calculada, junto a la sobrescrita
    que ya tuviera."""
    suyas = {
        r.retencion_id: r for r in RetencionDeLaEstimacion.objects.filter(estimacion=estimacion)
    }
    nuevas, sobrescritas = [], []
    for retenida in retenciones:
        suya = suyas.get(retenida.retencion.pk)
        if suya is None:
            nuevas.append(
                RetencionDeLaEstimacion(
                    estimacion=estimacion,
                    retencion=retenida.retencion,
                    calculada=retenida.calculada,
                )
            )
        else:
            suya.calculada = retenida.calculada
            sobrescritas.append(suya)
    RetencionDeLaEstimacion.objects.bulk_create(nuevas)
    RetencionDeLaEstimacion.objects.bulk_update(sobrescritas, ["calculada"])


def _por_autorizar(quien, contrato, estimacion) -> EstimacionDeSubcontrato:
    estimacion = EstimacionDeSubcontrato.objects.select_related("enviada_por").get(pk=estimacion.pk)
    estimacion.contrato = contrato
    if estimacion.estado != EstadoDeEstimacion.POR_AUTORIZAR:
        raise EstimacionRechazada(f"La estimación {estimacion.numero} no está por autorizar.")
    if not le_toca_autorizar(quien, estimacion):
        raise EstimacionRechazada(
            f"No puedes autorizar la estimación {estimacion.numero}: nadie autoriza lo que creó, "
            "llenó o envió, salvo dirección."
        )
    return estimacion


def _contenido(estimacion: EstimacionDeSubcontrato, hoy=None) -> Contenido:
    sin_periodo = ""
    if estimacion.es_borrador:
        propuesto = estimacion.inicio is None
        if propuesto:
            inicio, fin, anterior = _propuesta(estimacion.contrato, hoy or timezone.localdate())
            if inicio > fin:
                sin_periodo = (
                    f"La Estimación {anterior.numero} llega al {fechas.fecha(anterior.fin)}: la "
                    f"siguiente se estima a partir del {fechas.fecha(inicio)}."
                )
                inicio = fin = None
        else:
            inicio, fin = estimacion.inicio, estimacion.fin
        renglones = _calculados(estimacion.contrato, fin) if fin else []
    else:
        propuesto, inicio, fin = False, estimacion.inicio, estimacion.fin
        renglones = _congelados(estimacion)
    return Contenido(
        estimacion,
        inicio,
        fin,
        propuesto,
        renglones,
        caratula.de(estimacion, renglones),
        sin_periodo,
    )


def _calculados(contrato: ContratoConContratista, fin: datetime.date) -> list[Renglon]:
    filas = list(
        PartidaDelAlcance.objects.filter(
            renglon__contrato=contrato, paso_base__isnull=False, entro_el__lte=fin
        ).select_related(*_PARA_NOMBRAR)
    )
    if not filas:
        return []
    estimados = dict(
        RenglonEstimado.objects.filter(
            estimacion__contrato=contrato, estimacion__estado=EstadoDeEstimacion.AUTORIZADA
        )
        .order_by("partida_del_alcance", "-estimacion__numero")
        .distinct("partida_del_alcance")
        .values_list("partida_del_alcance", "paso")
    )
    validados = capturas.pasos([(f.partida_id, f.lote_id) for f in filas], al=fin)
    renglones = []
    for fila in filas:
        paso = paso_al(fila, validados[(fila.partida_id, fila.lote_id)], fin)
        anterior = estimados.get(fila.pk, fila.paso_base)
        if paso != anterior:
            precio = fila.renglon.precio
            renglones.append(Renglon(fila, anterior, paso, precio, _entre(fila, anterior, paso)))
    return _en_orden(renglones)


def _entre(fila: PartidaDelAlcance, anterior: int, paso: int) -> Decimal:
    """Lo que vale la fila de su paso base a `paso`, menos lo que valía de su paso base a
    `anterior`, cada uno a centavos y al precio de hoy (enmienda del 2026-11-11 del ADR 0021): lo
    estimado suma lo que la fila cuenta en el monto y en el devengado, aunque un renglón difiera
    un centavo del precio por el incremento."""
    precio, base = fila.renglon.precio, fila.paso_base
    return contratos.importe(precio, base, paso) - contratos.importe(precio, base, anterior)


def paso_al(fila, validado: int, dia: datetime.date) -> int:
    """El paso de una partida × lote del alcance (lo que tenga `quitada_el` y `paso_al_quitar`)
    el `dia`: el `validado` a esa fecha o, si se quitó a más tardar ese día, el paso con que
    salió."""
    if fila.quitada_el is not None and fila.quitada_el <= dia:
        return fila.paso_al_quitar
    return validado


def _congelados(estimacion: EstimacionDeSubcontrato) -> list[Renglon]:
    return _en_orden(
        [
            Renglon(r.partida_del_alcance, r.paso_anterior, r.paso, r.precio, r.importe)
            for r in RenglonEstimado.objects.filter(estimacion=estimacion).select_related(
                *(f"partida_del_alcance__{camino}" for camino in _PARA_NOMBRAR)
            )
        ]
    )


def _en_orden(renglones: list[Renglon]) -> list[Renglon]:
    """Por lote, presupuesto por presupuesto en el orden común y en cada uno en el del árbol de
    la versión vigente (`vigente.lugares_de_los_lotes`); los lotes retirados, después, también
    presupuesto por presupuesto en ese orden; sin lote al final, igual. El lugar de cada
    presupuesto lo da `presupuesto` (`tipo_de_presupuesto.lugares`): aquí no se calcula. En
    cada lote o presupuesto, en el orden del árbol (`vigente.partidas`); las partidas que ya no
    están en ella, después, en el orden en que se eligieron."""
    del_presupuesto: dict = {}
    for renglon in renglones:
        del_presupuesto.setdefault(renglon.partida.presupuesto, set()).add(renglon.partida.pk)
    en_el_arbol = {
        partida.pk: lugar
        for presupuesto, pks in del_presupuesto.items()
        for lugar, partida in enumerate(vigente.partidas(presupuesto, solo=pks))
    }
    lugar_del_presupuesto = tipo_de_presupuesto.lugares(del_presupuesto)
    lotes = vigente.lugares_de_los_lotes(r.lote for r in renglones if r.lote is not None)

    def del_lote(r: Renglon) -> tuple[int, int]:
        """El lugar de su lote vigente; el retirado, solo el de su presupuesto."""
        if r.lote is None:
            return 0, 0
        return lotes.get(r.lote.pk, (lugar_del_presupuesto[r.partida.presupuesto_id], 0))

    return sorted(
        renglones,
        key=lambda r: (
            r.lote is None,
            r.lote is not None and r.lote.pk not in lotes,
            del_lote(r),
            r.lote.pk if r.lote else 0,
            lugar_del_presupuesto[r.partida.presupuesto_id],
            r.partida.pk not in en_el_arbol,
            en_el_arbol.get(r.partida.pk, 0),
            r.partida.pk,
            r.partida_del_alcance.pk,
        ),
    )


def _motivo(motivo: str, para: str) -> str:
    motivo = (motivo or "").strip()
    if not motivo:
        raise EstimacionRechazada(f"Para {para} escribe el motivo.")
    return motivo


def _detalle(estimacion: EstimacionDeSubcontrato) -> dict:
    return {
        "estimacion_de_subcontrato": estimacion.pk,
        "contrato_con_contratista": estimacion.contrato_id,
    }

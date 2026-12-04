"""Emitir y cancelar la estimación al cliente (ADR 0007). Los permisos los pregunta la pantalla
(`Accion.PREPARAR_ESTIMACIONES_AL_CLIENTE` para emitir y cancelar,
`Accion.VER_ESTIMACIONES_AL_CLIENTE` para descargar), no este módulo.

    emitir(quien, estimacion) -> EstimacionAlCliente
    cancelar(quien, estimacion, motivo, *, borrar_borrador=False) -> EstimacionAlCliente  # el nuevo
    cancelable(estimacion) -> bool
    pdf_guardado(estimacion) -> bytes  # el que se guardó al emitirla; nunca se regenera
    prefijo_de_pdfs(contrato) -> str

**Emitir** lo hace quien prepara el borrador, sin autorización de dirección. Pide que cada
concepto estimado tenga al menos una foto y un plano de conjunto (el rechazo los nombra), el
periodo capturado, los dos firmantes del contrato (Infonavit solo recibe el PDF firmado) y que el
número no esté ya emitido. Congela lo que el borrador calculaba al vuelo (los datos
contractuales de cada concepto, las unidades como `UnidadEstimada`, el importe, la retención
calculada, el monto vigente, la amortización calculada y el monto de cada adelanto, y las
viviendas a construir en el periodo si no se capturaron: las propuestas); lo
sobrescrito, los conceptos a mano y las fotos ya estaban guardados y se quedan, menos las fotos de
avance que ya no se proponen (`estimaciones.de`), que se borran. Con eso genera el PDF
definitivo (`cobro.pdf`, con las imágenes de firma y sin marca de agua) una sola vez,
dentro de la petición, y lo guarda en el bucket: las descargas sirven ese archivo aunque
después cambien un plano, una firma o la plantilla.

**Cancelar**, con motivo, solo la última emitida del contrato. Si hay un borrador después, se
borra (la pantalla lo confirma: `borrar_borrador`). La cancelada conserva su PDF y sus unidades
vuelven a ser estimables, y en el acto queda el borrador con el mismo número, precargado con sus
unidades (aunque una partida haya bajado: se avisa y control de obra puede excluirlas), periodo,
viviendas, unidades excluidas, conceptos a mano, fotos, sobrescrituras, liberaciones,
deducciones y penalizaciones. El volumen a mano de un concepto que se ligó después no vuelve: ya
cuenta por unidades, y el borrador lo avisa en su fila.

Las dos bloquean primero la fila del contrato: es el documento de la operación (ADR 0010).
Guardar el PDF va antes de confirmar la transacción: si la transacción falla después, en el
bucket queda un PDF sin estimación, que no estorba (del bucket no se borra nada).
"""

from django.db import IntegrityError, transaction
from django.utils import timezone

import archivos
from cobro import caratula, contratos, estimaciones, firmantes, pdf, unidades
from cobro.borradores import EstimacionRechazada
from cobro.models import (
    AmortizacionDeLaEstimacion,
    ConceptoDeLaEstimacion,
    Contrato,
    EstadoDeEstimacion,
    EstimacionAlCliente,
    FotoDeLaEstimacion,
    PosicionLigada,
    RenglonDeLaCaratula,
    RenglonDelGenerador,
    UnidadEstimada,
    UnidadExcluida,
    VolumenAMano,
)
from cuentas import historial

__all__ = [
    "EstimacionRechazada",
    "cancelable",
    "cancelar",
    "emitir",
    "pdf_guardado",
    "prefijo_de_pdfs",
]


def prefijo_de_pdfs(contrato: Contrato) -> str:
    return f"estimaciones/obra-{contrato.obra_id}/contrato-{contrato.pk}/"


# Emitir.


@transaction.atomic
def emitir(quien, estimacion: EstimacionAlCliente) -> EstimacionAlCliente:
    contrato = contratos.bloquear(estimacion.contrato)
    estimacion = _leer(estimacion)
    if not estimacion.es_borrador:
        raise EstimacionRechazada(
            f"La {estimacion} ya está {estimacion.get_estado_display().lower()}: solo se emite "
            "un borrador."
        )
    if estimacion.inicio is None or estimacion.fin is None:
        raise EstimacionRechazada("Captura el periodo de la estimación antes de emitirla.")
    if estimaciones.emitidas(contrato).filter(numero=estimacion.numero).exists():
        raise EstimacionRechazada(
            f"El contrato {contrato.numero} ya tiene emitida la {estimacion}."
        )
    sin_firmante = [papel.label for papel, f in firmantes.de(contrato) if f is None]
    if sin_firmante:
        raise EstimacionRechazada(
            f"Falta el firmante «{'» y «'.join(sin_firmante)}» del contrato: el administrador lo "
            "da de alta con su imagen de firma."
        )
    contenido = estimaciones.de(estimacion)
    if contenido.faltan:
        raise EstimacionRechazada(
            "Para emitir, cada concepto estimado lleva al menos una foto y un plano de "
            "conjunto: "
            + "; ".join(f"«{c.concepto.clave}» no tiene {_que_falta(c)}" for c in contenido.faltan)
            + "."
        )

    _congelar(estimacion, contenido)
    # El PDF se arma con la estimación ya emitida (en memoria): imprime lo congelado.
    estimacion.estado = EstadoDeEstimacion.EMITIDA
    estimacion.emitida_por, estimacion.emitida_en = quien, timezone.now()
    try:
        datos = pdf.de_la_estimacion(
            estimacion, definitivo=True, fecha=timezone.localdate(estimacion.emitida_en)
        )
        estimacion.pdf = archivos.guardar(prefijo_de_pdfs(contrato), datos, "application/pdf")
    except (pdf.PdfRechazado, archivos.ArchivoRechazado) as rechazo:
        raise EstimacionRechazada(f"No se emitió: {rechazo}") from rechazo
    try:
        with transaction.atomic():
            estimacion.save(update_fields=["estado", "emitida_por", "emitida_en", "pdf"])
    except IntegrityError:
        raise EstimacionRechazada(
            f"El contrato {contrato.numero} ya tiene emitida la {estimacion}."
        ) from None
    historial.registrar(
        quien,
        f"Emitió la {estimacion} del contrato {contrato.numero} de {contrato.obra}.",
        detalle={"contrato": contrato.pk, "estimacion": estimacion.pk},
    )
    return estimacion


def _que_falta(c) -> str:
    return " y ".join(q for q, falta in (("foto", c.sin_foto), ("plano", c.sin_plano)) if falta)


def _congelar(estimacion: EstimacionAlCliente, contenido) -> None:
    """Guarda lo que el borrador calculaba al vuelo, para que lo emitido ya no cambie, y borra el
    volumen a mano y las fotos que el borrador no contó."""
    # El de un concepto ligado no contó en el borrador: tampoco en la emitida, en su PDF ni en el
    # acumulado de las siguientes (`estimaciones.volumenes`).
    VolumenAMano.objects.filter(
        estimacion=estimacion, concepto__in=[c.concepto.pk for c in contenido.conceptos if c.ligado]
    ).delete()
    # Las fotos de avance que el borrador ya no contó (`estimaciones.de`): lo emitido no las lleva.
    FotoDeLaEstimacion.objects.filter(estimacion=estimacion).exclude(
        pk__in=[f.pk for c in contenido.conceptos for f in c.fotos]
    ).delete()
    ConceptoDeLaEstimacion.objects.bulk_create(
        ConceptoDeLaEstimacion(
            estimacion=estimacion,
            concepto=c.concepto,
            **{campo: getattr(c.concepto, campo) for campo in estimaciones.CONGELADOS},
        )
        for c in contenido.conceptos
    )
    UnidadEstimada.objects.bulk_create(
        UnidadEstimada(
            estimacion=estimacion,
            concepto=c.concepto,
            partidas=[p.pk for p in u.partidas],
            **u.para_guardar(),
        )
        for c in contenido.conceptos
        for u in c.unidades
    )
    la_caratula = caratula.de(estimacion, contenido)
    actual = la_caratula.actual
    estimacion.importe = actual.importe
    estimacion.retencion_calculada = actual.retencion.calculada
    estimacion.monto_vigente = la_caratula.monto_vigente
    # Sin capturarlas, las que proponía: la propuesta se calcula con las viviendas de hoy.
    estimacion.viviendas = contenido.viviendas
    estimacion.save(update_fields=["importe", "retencion_calculada", "monto_vigente", "viviendas"])
    for amortizacion in actual.amortizaciones:
        AmortizacionDeLaEstimacion.objects.update_or_create(
            estimacion=estimacion,
            anticipo=amortizacion.adelanto.anticipo,
            defaults={
                "calculada": amortizacion.calculada,
                "monto_del_adelanto": amortizacion.adelanto.monto,
            },
        )


# Cancelar.


def cancelable(estimacion: EstimacionAlCliente) -> bool:
    """Es la última emitida del contrato (no hay otra emitida después)."""
    return (
        estimacion.es_emitida
        and not estimaciones.emitidas(estimacion.contrato)
        .filter(numero__gt=estimacion.numero)
        .exists()
    )


@transaction.atomic
def cancelar(
    quien, estimacion: EstimacionAlCliente, motivo: str, *, borrar_borrador: bool = False
) -> EstimacionAlCliente:
    """Cancela la estimación y devuelve el borrador nuevo con su mismo número, precargado."""
    contrato = contratos.bloquear(estimacion.contrato)
    estimacion = _leer(estimacion)
    if not estimacion.es_emitida:
        raise EstimacionRechazada(
            f"La {estimacion} está {estimacion.get_estado_display().lower()}: solo se cancela "
            "una emitida."
        )
    despues = (
        estimaciones.emitidas(contrato)
        .filter(numero__gt=estimacion.numero)
        .order_by("numero")
        .last()
    )
    if despues is not None:
        raise EstimacionRechazada(
            f"Ya está emitida la {despues}: solo se cancela la última emitida del contrato."
        )
    motivo = (motivo or "").strip()
    if not motivo:
        raise EstimacionRechazada("Escribe el motivo de la cancelación.")
    borrador = EstimacionAlCliente.objects.filter(
        contrato=contrato, estado=EstadoDeEstimacion.BORRADOR
    ).first()
    if borrador is not None:
        if not borrar_borrador:
            raise EstimacionRechazada(
                f"El contrato tiene el borrador de la {borrador}: confirma que se borre al "
                "cancelar."
            )
        borrador.delete()

    estimacion.estado = EstadoDeEstimacion.CANCELADA
    estimacion.cancelada_por, estimacion.cancelada_en = quien, timezone.now()
    estimacion.motivo_de_la_cancelacion = motivo
    estimacion.save(
        update_fields=["estado", "cancelada_por", "cancelada_en", "motivo_de_la_cancelacion"]
    )
    nuevo = _precargado(quien, estimacion)
    historial.registrar(
        quien,
        f"Canceló la {estimacion} del contrato {contrato.numero} de {contrato.obra}: {motivo}",
        detalle={"contrato": contrato.pk, "estimacion": estimacion.pk},
    )
    return nuevo


def _precargado(quien, cancelada: EstimacionAlCliente) -> EstimacionAlCliente:
    """El borrador con el número de la cancelada y lo que se le capturó. Sus unidades entran
    porque el borrador la reemplaza (`reemplaza_a`): `cobro.estimaciones` las propone aunque
    una partida haya bajado después, con su aviso, y control de obra puede excluirlas."""
    nuevo = EstimacionAlCliente.objects.create(
        contrato=cancelada.contrato,
        numero=cancelada.numero,
        reemplaza_a=cancelada,
        inicio=cancelada.inicio,
        fin=cancelada.fin,
        viviendas=cancelada.viviendas,
        creada_por=quien,
        retencion_sobrescrita=cancelada.retencion_sobrescrita,
        motivo_de_la_retencion=cancelada.motivo_de_la_retencion,
    )
    UnidadExcluida.objects.bulk_create(
        UnidadExcluida(
            estimacion=nuevo, concepto_id=u.concepto_id, **unidades.guardada(u).para_guardar()
        )
        for u in UnidadExcluida.objects.filter(estimacion=cancelada).select_related("lote")
    )
    # El de un concepto que se ligó después no vuelve: `cobro.estimaciones` avisa en su fila.
    ligados = PosicionLigada.objects.filter(contrato=cancelada.contrato).values("concepto")
    for volumen in (
        VolumenAMano.objects.filter(estimacion=cancelada)
        .exclude(concepto__in=ligados)
        .prefetch_related("renglones")
    ):
        copia = VolumenAMano.objects.create(
            estimacion=nuevo, concepto_id=volumen.concepto_id, volumen=volumen.volumen
        )
        RenglonDelGenerador.objects.bulk_create(
            RenglonDelGenerador(volumen=copia, texto=r.texto, cantidad=r.cantidad)
            for r in volumen.renglones.all()
        )
    FotoDeLaEstimacion.objects.bulk_create(
        FotoDeLaEstimacion(
            estimacion=nuevo,
            concepto_id=f.concepto_id,
            clave=f.clave,
            de_avance_id=f.de_avance_id,
        )
        for f in FotoDeLaEstimacion.objects.filter(estimacion=cancelada)
    )
    # De las amortizaciones solo las sobrescritas: la calculada se vuelve a calcular.
    AmortizacionDeLaEstimacion.objects.bulk_create(
        AmortizacionDeLaEstimacion(
            estimacion=nuevo, anticipo_id=a.anticipo_id, sobrescrita=a.sobrescrita, motivo=a.motivo
        )
        for a in AmortizacionDeLaEstimacion.objects.filter(
            estimacion=cancelada, sobrescrita__isnull=False
        )
    )
    RenglonDeLaCaratula.objects.bulk_create(
        RenglonDeLaCaratula(estimacion=nuevo, tipo=r.tipo, texto=r.texto, monto=r.monto)
        for r in RenglonDeLaCaratula.objects.filter(estimacion=cancelada)
    )
    return nuevo


# Descargar.


def pdf_guardado(estimacion: EstimacionAlCliente) -> bytes:
    """El PDF que se guardó al emitirla (también si después se canceló); lanza
    `archivos.ArchivoRechazado` si el bucket no responde."""
    if not estimacion.pdf:
        raise EstimacionRechazada(f"La {estimacion} no se ha emitido: no tiene PDF definitivo.")
    return archivos.leer(estimacion.pdf)


# Comunes.


def _leer(estimacion: EstimacionAlCliente) -> EstimacionAlCliente:
    return EstimacionAlCliente.objects.select_related("contrato__obra", "contrato__empresa").get(
        pk=estimacion.pk
    )

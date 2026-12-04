"""El borrador de estimación al cliente: lo que control de obra le captura antes de emitirlo. Los
permisos los pregunta la pantalla (`Accion.PREPARAR_ESTIMACIONES_AL_CLIENTE`), no este módulo; lo
que el borrador propone y cuánto suma lo calculan `cobro.estimaciones` y `cobro.caratula`.

    de(contrato) -> EstimacionAlCliente | None   # su borrador, si tiene
    crear(quien, contrato) -> EstimacionAlCliente
    periodo_propuesto(contrato, hoy=None) -> (inicio, fin)
    cambiar(estimacion, *, inicio, fin, viviendas)  # viviendas None: la propuesta

    elegir_unidades(estimacion, concepto, *, excluidas=(), incluidas=())  # (lote, nivel, orient.)
    a_mano(estimacion, concepto, *, volumen, renglones)  # renglones [(dónde, cantidad)]

    prefijo_de_fotos(estimacion) -> str          # para `archivos.subida`
    elegir_fotos(estimacion, concepto, fotos_de_avance)  # de las propuestas
    subir_fotos(estimacion, concepto, fichas) -> [FotoDeLaEstimacion]
    quitar_foto(foto)

    sobrescribir_amortizacion(estimacion, anticipo, *, monto, motivo)  # anticipo None: el apoyo
    sobrescribir_retencion(estimacion, *, monto, motivo)                # monto None: la calculada
    agregar_renglon(estimacion, tipo, *, texto, monto) / quitar_renglon(renglon)

**Crear**: a lo más un borrador por contrato (la base lo garantiza aunque dos lleguen a la vez),
cuando la anterior ya se emitió; su número sigue a la última emitida (el de una cancelada vuelve
a quedar libre) y su periodo propuesto es la quincena siguiente al fin de la anterior o, en la
primera, la quincena en curso. Crear el primer borrador cierra el catálogo original del contrato.

**Unidades**: el borrador propone las unidades estimables (`cobro.estimaciones`); control de
obra solo las excluye (pasan a la siguiente) o vuelve a incluirlas, nunca agrega. **A mano**:
el volumen de un concepto sin posiciones ligadas, con los renglones de su generador en texto,
que suman el volumen. **Fotos**: las elegidas de las propuestas y las subidas aparte; una elegida
que deja de proponerse deja de contar (`cobro.estimaciones`).
**Carátula**: sobrescribir una amortización o la retención exige motivo y conserva la calculada;
las liberaciones, deducciones y penalizaciones son texto con monto.

Todo cambio es del borrador (`EstimacionRechazada` si ya se emitió) y bloquea primero la fila del
contrato: es el documento de la operación (ADR 0010).
"""

import calendar
import datetime
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

import archivos
from avance.models import FotoDeAvance
from cobro import catalogo, contratos, estimaciones
from cobro.models import (
    AmortizacionDeLaEstimacion,
    Anticipo,
    ConceptoDelContrato,
    Contrato,
    EstadoDeEstimacion,
    EstimacionAlCliente,
    FotoDeLaEstimacion,
    PosicionLigada,
    RenglonDeLaCaratula,
    RenglonDelGenerador,
    TipoDeRenglon,
    UnidadExcluida,
    VolumenAMano,
)
from presupuesto import vigente

_CUATRO = Decimal("0.0001")


class EstimacionRechazada(Exception):
    """Algo del borrador de estimación que no se puede hacer; el texto es para el usuario."""


def de(contrato: Contrato) -> EstimacionAlCliente | None:
    return EstimacionAlCliente.objects.filter(
        contrato=contrato, estado=EstadoDeEstimacion.BORRADOR
    ).first()


# Crear.


@transaction.atomic
def crear(quien, contrato: Contrato) -> EstimacionAlCliente:
    contrato = contratos.bloquear(contrato)
    if de(contrato) is not None:
        raise EstimacionRechazada(
            f"El contrato {contrato.numero} ya tiene un borrador de estimación: termínalo y "
            "emítelo antes de armar otro."
        )
    try:
        catalogo.cerrar(quien, contrato)
    except catalogo.CatalogoRechazado:
        raise EstimacionRechazada(
            f"El contrato {contrato.numero} no tiene conceptos en su catálogo: captúralos antes "
            "de armar una estimación."
        ) from None
    inicio, fin = periodo_propuesto(contrato)
    try:
        with transaction.atomic():
            return EstimacionAlCliente.objects.create(
                contrato=contrato,
                numero=_siguiente(contrato),
                inicio=inicio,
                fin=fin,
                creada_por=quien,
            )
    except IntegrityError:
        raise EstimacionRechazada(
            f"El contrato {contrato.numero} ya tiene un borrador de estimación."
        ) from None


def periodo_propuesto(
    contrato: Contrato, hoy: datetime.date | None = None
) -> tuple[datetime.date, datetime.date]:
    """La quincena (1 al 15, 16 al fin de mes) siguiente al fin de la última emitida; sin
    emitidas, la quincena en curso."""
    anterior = estimaciones.emitidas(contrato).order_by("-numero").first()
    if anterior is None:
        dia = hoy or timezone.localdate()
        return (dia.replace(day=1 if dia.day <= 15 else 16), _fin_de_quincena(dia))
    inicio = anterior.fin + datetime.timedelta(days=1)
    return inicio, _fin_de_quincena(inicio)


def _fin_de_quincena(dia: datetime.date) -> datetime.date:
    if dia.day <= 15:
        return dia.replace(day=15)
    return dia.replace(day=calendar.monthrange(dia.year, dia.month)[1])


def _siguiente(contrato: Contrato) -> int:
    return (estimaciones.emitidas(contrato).aggregate(ultimo=Max("numero"))["ultimo"] or 0) + 1


@transaction.atomic
def cambiar(
    estimacion: EstimacionAlCliente,
    *,
    inicio: datetime.date | None,
    fin: datetime.date | None,
    viviendas: int | None,
) -> None:
    estimacion = _del_borrador(estimacion)
    if inicio is None or fin is None:
        raise EstimacionRechazada("Escribe el inicio y el fin del periodo.")
    if fin < inicio:
        raise EstimacionRechazada("El fin del periodo no puede ser antes de su inicio.")
    if viviendas is not None and viviendas < 0:
        raise EstimacionRechazada("Las viviendas a construir en el periodo son cero o más.")
    estimacion.inicio, estimacion.fin, estimacion.viviendas = inicio, fin, viviendas
    estimacion.save(update_fields=["inicio", "fin", "viviendas"])


# Unidades y conceptos a mano.


@transaction.atomic
def elegir_unidades(
    estimacion: EstimacionAlCliente, concepto: ConceptoDelContrato, *, excluidas=(), incluidas=()
) -> None:
    """Excluye del borrador las unidades `excluidas` del concepto y vuelve a incluir las
    `incluidas`; cada una es (lote, nivel, orientación). Una excluida pasa a la siguiente."""
    estimacion = _del_borrador(estimacion)
    _del_contrato(estimacion, concepto)
    excluidas, incluidas = list(excluidas), list(incluidas)
    por_pk = {fila.lote.pk: fila.lote for fila in contratos.lotes(estimacion.contrato)}
    if any(vigente.pk_de(lote) not in por_pk for lote, _, _ in excluidas):
        raise EstimacionRechazada("Esa unidad no es de un lote del contrato.")
    for lote, etiqueta, orientacion in incluidas:
        UnidadExcluida.objects.filter(
            estimacion=estimacion,
            concepto=concepto,
            lote=vigente.pk_de(lote),
            etiqueta=etiqueta,
            orientacion=orientacion,
        ).delete()
    for lote, etiqueta, orientacion in excluidas:
        elegido = por_pk[vigente.pk_de(lote)]
        UnidadExcluida.objects.get_or_create(
            estimacion=estimacion,
            concepto=concepto,
            lote=elegido,
            etiqueta=etiqueta,
            orientacion=orientacion,
            defaults={
                "nombre_del_lote": elegido.nombre,
                "manzana": str(elegido.manzana or ""),
            },
        )


@transaction.atomic
def a_mano(
    estimacion: EstimacionAlCliente,
    concepto: ConceptoDelContrato,
    *,
    volumen: Decimal | None,
    renglones,
) -> None:
    """El volumen del concepto a mano en esta estimación, con los renglones de su generador
    (dónde, en texto, y cantidad), que suman el volumen. Volumen cero o vacío: el concepto no
    entra."""
    estimacion = _del_borrador(estimacion)
    _del_contrato(estimacion, concepto)
    if PosicionLigada.objects.filter(concepto=concepto).exists():
        raise EstimacionRechazada(
            f"«{concepto.clave}» tiene posiciones ligadas: sus unidades salen del avance, no se "
            "estima a mano."
        )
    VolumenAMano.objects.filter(estimacion=estimacion, concepto=concepto).delete()
    if not volumen:
        return
    if volumen < 0:
        raise EstimacionRechazada("El volumen de la estimación es mayor que cero.")
    limpios = []
    for texto, cantidad in renglones:
        texto = " ".join((texto or "").split())
        if not texto and cantidad is None:
            continue
        if not texto or cantidad is None or cantidad <= 0:
            raise EstimacionRechazada(
                "Cada renglón del generador dice dónde y lleva una cantidad mayor que cero."
            )
        limpios.append((texto, Decimal(cantidad).quantize(_CUATRO)))
    volumen = Decimal(volumen).quantize(_CUATRO)
    suma = sum((cantidad for _, cantidad in limpios), Decimal(0))
    if suma != volumen:
        raise EstimacionRechazada(
            f"Los renglones del generador suman {_cantidad(suma)} y el volumen es "
            f"{_cantidad(volumen)}: tienen que sumar lo mismo."
        )
    nuevo = VolumenAMano.objects.create(estimacion=estimacion, concepto=concepto, volumen=volumen)
    RenglonDelGenerador.objects.bulk_create(
        RenglonDelGenerador(volumen=nuevo, texto=texto, cantidad=cantidad)
        for texto, cantidad in limpios
    )


def _cantidad(valor: Decimal) -> str:
    return f"{valor.normalize():f}"


# Fotos.


def prefijo_de_fotos(estimacion: EstimacionAlCliente) -> str:
    """La ficha de una subida solo sirve para las fotos de las estimaciones de este contrato."""
    contrato = estimacion.contrato
    return f"fotos/estimaciones/obra-{contrato.obra_id}/contrato-{contrato.pk}/"


@transaction.atomic
def elegir_fotos(estimacion: EstimacionAlCliente, concepto: ConceptoDelContrato, fotos) -> None:
    """Las fotos de avance que salen en el concepto pasan a ser esas (de las que propone
    `cobro.estimaciones.fotos_propuestas`); las subidas aparte se quedan."""
    estimacion = _del_borrador(estimacion)
    _del_contrato(estimacion, concepto)
    propuestas = {f.pk: f for f in estimaciones.fotos_propuestas(estimacion, concepto)}
    elegidas = {vigente.pk_de(f) for f in fotos}
    if elegidas - set(propuestas):
        raise EstimacionRechazada(
            "Esa foto no es del avance de las unidades del concepto en esta estimación."
        )
    suyas = FotoDeLaEstimacion.objects.filter(
        estimacion=estimacion, concepto=concepto, de_avance__isnull=False
    )
    suyas.exclude(de_avance__in=elegidas).delete()
    ya = set(suyas.values_list("de_avance", flat=True))
    FotoDeLaEstimacion.objects.bulk_create(
        FotoDeLaEstimacion(
            estimacion=estimacion, concepto=concepto, clave=propuestas[pk].clave, de_avance_id=pk
        )
        for pk in sorted(elegidas - ya)
    )


@transaction.atomic
def subir_fotos(
    estimacion: EstimacionAlCliente, concepto: ConceptoDelContrato, fichas
) -> list[FotoDeLaEstimacion]:
    """Las fotos subidas aparte salen en el concepto. Todo o nada: cada ficha es de una subida
    para las estimaciones de este contrato que llegó al bucket y que nadie ha usado."""
    estimacion = _del_borrador(estimacion)
    _del_contrato(estimacion, concepto)
    fichas = [ficha for ficha in fichas if ficha]
    if not fichas:
        raise EstimacionRechazada("Sube al menos una foto.")
    claves = []
    for ficha in fichas:
        try:
            clave = archivos.confirmar(ficha, prefijo_de_fotos(estimacion))
        except archivos.ArchivoRechazado as rechazo:
            raise EstimacionRechazada(str(rechazo)) from rechazo
        usada = (
            clave in claves
            or FotoDeLaEstimacion.objects.filter(clave=clave).exists()
            or FotoDeAvance.objects.filter(clave=clave).exists()
        )
        if usada:
            raise EstimacionRechazada("Esa foto ya se usó: vuelve a subirla.")
        claves.append(clave)
    return FotoDeLaEstimacion.objects.bulk_create(
        FotoDeLaEstimacion(estimacion=estimacion, concepto=concepto, clave=clave)
        for clave in claves
    )


@transaction.atomic
def quitar_foto(foto: FotoDeLaEstimacion) -> None:
    """La foto deja de salir en la estimación; el archivo se queda en el bucket."""
    _del_borrador(foto.estimacion)
    FotoDeLaEstimacion.objects.filter(pk=foto.pk).delete()


# Carátula.


@transaction.atomic
def sobrescribir_amortizacion(
    estimacion: EstimacionAlCliente,
    anticipo: Anticipo | None,
    *,
    monto: Decimal | None,
    motivo: str,
) -> None:
    """La amortización del anticipo (None: del apoyo complementario) en esta estimación pasa a
    ser `monto`, con su motivo; la calculada se conserva. `monto` None vuelve a la calculada."""
    estimacion = _del_borrador(estimacion)
    contrato = estimacion.contrato
    if anticipo is not None and anticipo.contrato_id != contrato.pk:
        raise EstimacionRechazada(f"El {anticipo} no es de este contrato.")
    if anticipo is None and contrato.apoyo_complementario is None:
        raise EstimacionRechazada("El contrato no tiene apoyo complementario.")
    if monto is None:
        AmortizacionDeLaEstimacion.objects.filter(estimacion=estimacion, anticipo=anticipo).delete()
        return
    monto, motivo = _sobrescritura(monto, motivo, "la amortización")
    AmortizacionDeLaEstimacion.objects.update_or_create(
        estimacion=estimacion,
        anticipo=anticipo,
        defaults={"sobrescrita": monto, "motivo": motivo},
    )


@transaction.atomic
def sobrescribir_retencion(
    estimacion: EstimacionAlCliente, *, monto: Decimal | None, motivo: str
) -> None:
    """La retención de esta estimación pasa a ser `monto`, con su motivo; la calculada se
    conserva. `monto` None vuelve a la calculada."""
    estimacion = _del_borrador(estimacion)
    if monto is None:
        estimacion.retencion_sobrescrita, estimacion.motivo_de_la_retencion = None, ""
    else:
        monto, motivo = _sobrescritura(monto, motivo, "la retención")
        estimacion.retencion_sobrescrita, estimacion.motivo_de_la_retencion = monto, motivo
    estimacion.save(update_fields=["retencion_sobrescrita", "motivo_de_la_retencion"])


def _sobrescritura(monto: Decimal, motivo: str, que: str) -> tuple[Decimal, str]:
    motivo = (motivo or "").strip()
    if not motivo:
        raise EstimacionRechazada(f"Para sobrescribir {que} escribe el motivo.")
    if monto < 0:
        raise EstimacionRechazada(f"El monto de {que} es cero o más.")
    return contratos.centavos(monto), motivo


@transaction.atomic
def agregar_renglon(
    estimacion: EstimacionAlCliente, tipo: str, *, texto: str, monto: Decimal | None
) -> RenglonDeLaCaratula:
    """Una liberación de retención, una deducción o una penalización, con su nota y monto."""
    estimacion = _del_borrador(estimacion)
    if tipo not in TipoDeRenglon.values:
        raise EstimacionRechazada("Elige si es liberación, deducción o penalización.")
    texto = (texto or "").strip()
    nombre = TipoDeRenglon(tipo).label.lower()
    if not texto:
        raise EstimacionRechazada(f"Escribe la nota de la {nombre}.")
    if monto is None or monto <= 0:
        raise EstimacionRechazada(f"El monto de la {nombre} es mayor que cero.")
    return RenglonDeLaCaratula.objects.create(
        estimacion=estimacion, tipo=tipo, texto=texto, monto=contratos.centavos(monto)
    )


@transaction.atomic
def quitar_renglon(renglon: RenglonDeLaCaratula) -> None:
    _del_borrador(renglon.estimacion)
    RenglonDeLaCaratula.objects.filter(pk=renglon.pk).delete()


# Comunes.


def _del_borrador(estimacion: EstimacionAlCliente) -> EstimacionAlCliente:
    """Bloquea el contrato y devuelve la estimación leída de nuevo, si sigue en borrador."""
    contratos.bloquear(estimacion.contrato)
    estimacion = EstimacionAlCliente.objects.select_related("contrato").get(pk=estimacion.pk)
    if not estimacion.es_borrador:
        raise EstimacionRechazada(
            f"La {estimacion} ya está {estimacion.get_estado_display().lower()}: solo se cambia "
            "un borrador."
        )
    return estimacion


def _del_contrato(estimacion: EstimacionAlCliente, concepto: ConceptoDelContrato) -> None:
    if concepto.contrato_id != estimacion.contrato_id:
        raise EstimacionRechazada(f"«{concepto.clave}» no es del catálogo de este contrato.")

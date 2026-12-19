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
    subir_fotos(estimacion, concepto, fichas) -> [FotoDeLaEstimacion]  # a lo más `FOTOS`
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
que suman el volumen, todo redondeado a cuatro decimales. **Fotos**: las elegidas de las
propuestas y las subidas aparte; una elegida que deja de proponerse deja de contar
(`cobro.estimaciones`). Las subidas se confirman con el almacenamiento antes del candado.
**Carátula**: sobrescribir una amortización o la retención exige motivo y conserva la calculada;
las liberaciones, deducciones y penalizaciones son texto con monto.

Todo cambio es del borrador (`EstimacionRechazada` si ya se emitió) y bloquea primero la fila del
contrato: es el documento de la operación (ADR 0010).
"""

import datetime
from decimal import ROUND_HALF_UP, Decimal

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
from cuentas import periodos
from presupuesto import vigente

FOTOS = 8  # cuántas se suben aparte, a lo más, en un envío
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
    """La quincena (`cuentas.periodos.quincena`) siguiente al fin de la última emitida; sin
    emitidas, la quincena en curso."""
    anterior = estimaciones.emitidas(contrato).order_by("-numero").first()
    if anterior is None:
        dia = hoy or timezone.localdate()
        en_curso = periodos.quincena(dia)
        return en_curso.inicio, en_curso.fin
    inicio = anterior.fin + datetime.timedelta(days=1)
    return inicio, periodos.quincena(inicio).fin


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
    `incluidas`; cada una es (lote, nivel, orientación). Una excluida pasa a la siguiente. Todas
    son de las que el borrador propone del concepto o de las que ya se le excluyeron; con otra no
    se guarda ninguna."""
    estimacion = _del_borrador(estimacion)
    _del_contrato(estimacion, concepto)
    excluidas, incluidas = _claves(excluidas), _claves(incluidas)
    propuestas = {u.clave: u for u in estimaciones.unidades_propuestas(estimacion, concepto)}
    guardadas = UnidadExcluida.objects.filter(estimacion=estimacion, concepto=concepto)
    ya = {(u.lote_id, u.etiqueta, u.orientacion): u.pk for u in guardadas}
    if (excluidas | incluidas) - propuestas.keys() - ya.keys():
        raise EstimacionRechazada(
            "Esa unidad no es de este concepto o ya no se propone en el borrador: revisa las "
            "unidades y vuelve a guardar."
        )
    guardadas.filter(pk__in=[ya[clave] for clave in incluidas & ya.keys()]).delete()
    UnidadExcluida.objects.bulk_create(
        UnidadExcluida(estimacion=estimacion, concepto=concepto, **unidad.para_guardar())
        for clave, unidad in propuestas.items()
        if clave in excluidas - ya.keys()
    )


def _claves(unidades) -> set[tuple[int, str, str]]:
    """Las unidades (lote o su pk, nivel, orientación) por su identidad (`Unidad.clave`)."""
    return {(vigente.pk_de(lote), nivel, orientacion) for lote, nivel, orientacion in unidades}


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
    entra. Todo se lee como se guarda, con cuatro decimales: lo que redondeado es cero, es cero."""
    estimacion = _del_borrador(estimacion)
    _del_contrato(estimacion, concepto)
    if PosicionLigada.objects.filter(concepto=concepto).exists():
        raise EstimacionRechazada(
            f"«{concepto.clave}» tiene posiciones ligadas: sus unidades salen del avance, no se "
            "estima a mano."
        )
    VolumenAMano.objects.filter(estimacion=estimacion, concepto=concepto).delete()
    volumen = _a_cuatro(volumen)
    if not volumen:
        return
    if volumen < 0:
        raise EstimacionRechazada("El volumen de la estimación es mayor que cero.")
    largo = RenglonDelGenerador._meta.get_field("texto").max_length
    limpios = []
    for texto, cantidad in renglones:
        texto, cantidad = " ".join((texto or "").split()), _a_cuatro(cantidad)
        if not texto and cantidad is None:
            continue
        if not texto or cantidad is None or cantidad <= 0:
            raise EstimacionRechazada(
                "Cada renglón del generador dice dónde y lleva una cantidad mayor que cero."
            )
        if len(texto) > largo:
            raise EstimacionRechazada(
                f"El dónde de un renglón del generador lleva a lo más {largo} caracteres."
            )
        limpios.append((texto, cantidad))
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


def _a_cuatro(cantidad: Decimal | None) -> Decimal | None:
    """La cantidad con los cuatro decimales de su columna, la mitad hacia arriba."""
    return None if cantidad is None else Decimal(cantidad).quantize(_CUATRO, ROUND_HALF_UP)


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
    """Las fotos subidas aparte salen en el concepto, a lo más `FOTOS` por envío. Todo o nada: cada
    ficha es de una subida para las estimaciones de este contrato que llegó al bucket y que nadie
    ha usado. Se confirman con el almacenamiento antes del candado del contrato; si alguien ya las
    usó se revisa después."""
    fichas = [ficha for ficha in fichas if ficha]
    if not fichas:
        raise EstimacionRechazada("Sube al menos una foto.")
    if len(fichas) > FOTOS:
        raise EstimacionRechazada(f"Sube a lo más {FOTOS} fotos a la vez.")
    prefijo = prefijo_de_fotos(estimacion)
    try:
        claves = [archivos.confirmar(ficha, prefijo) for ficha in fichas]
    except archivos.ArchivoRechazado as rechazo:
        raise EstimacionRechazada(str(rechazo)) from rechazo
    estimacion = _del_borrador(estimacion)
    _del_contrato(estimacion, concepto)
    usada = len(set(claves)) < len(claves) or any(
        modelo.objects.filter(clave__in=claves).exists()
        for modelo in (FotoDeLaEstimacion, FotoDeAvance)
    )
    if usada:
        raise EstimacionRechazada("Esa foto ya se usó: vuelve a subirla.")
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

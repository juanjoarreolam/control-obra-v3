"""El contrato con el cliente: sus datos, sus lotes, sus anticipos, sus convenios modificatorios y
sus planos de conjunto. Lo captura control de obra; los permisos los pregunta la pantalla
(`Accion.PREPARAR_ESTIMACIONES_AL_CLIENTE` para capturar, `VER_ESTIMACIONES_AL_CLIENTE` para
consultar), no este módulo. Los firmantes van aparte (`cobro.firmantes`): son del administrador.

    dar_de_alta(quien, obra, *, numero, empresa, inicio, fin, monto_original, viviendas,
                retencion, apoyo_complementario=None, fecha_del_apoyo=None) -> Contrato
    cambiar(contrato, **los mismos datos)
    de_la_obra(obra) -> [Contrato]

    lotes(contrato) -> [FilaDeLote]            # los que cubre, en el orden de los presupuestos
    lotes_por_agregar(contrato) -> [FilaDeLote] # vigentes de la obra que no están en ninguno
    de_su_obra(contrato, pks) -> [Lote]        # de los que llegan en un envío, los de su obra
    cubiertos(contrato) -> QuerySet[Lote]      # donde buscar el que se quita
    agregar_lotes(contrato, lotes) / quitar_lote(contrato, lote)
    registrar_usos_de_lotes(nombre, fuente)    # otra app declara qué lotes del contrato usa

    agregar_anticipo(contrato, *, numero, fecha, monto) -> Anticipo / quitar_anticipo(anticipo)
    agregar_convenio(quien, contrato, *, numero, fecha, inicio, fin, monto, tipos, descripcion)
    monto_vigente(contrato) -> Decimal         # el original más todos sus convenios
    resumen(contrato) -> Resumen               # lo que muestra la vista del contrato

    prefijo_de_planos(contrato) -> str          # para `archivos.subida(..., formato=PLANOS)`
    subir_plano(quien, contrato, *, nombre, ficha) -> PlanoDeConjunto
    reemplazar_plano(quien, plano, *, ficha)

    bloquear(contrato) -> Contrato             # el candado del contrato, para todo `cobro`
    centavos(monto) -> Decimal                 # el redondeo de los montos de `cobro`

Un lote es de una sola obra y está a lo más en un contrato de ella (la base lo garantiza aunque
dos lleguen a la vez). Un lote con algo cargado en el contrato por una app de arriba (la fecha
comprometida del programa de entregas) ya no se quita de él: esa app registra en su
`AppConfig.ready` una fuente de usos (`presupuesto.usos`) que recibe un QuerySet de `Lote` y
devuelve los pk de los que usa. `cobro` registra la suya: un lote con unidades en una estimación
emitida tampoco sale, porque lo cobrado se queda en el contrato que lo cobró (ADR 0022).

Un anticipo o el apoyo complementario con amortización registrada en una estimación al cliente
ya no se quita; agregar otro anticipo o cambiar el monto del apoyo no toca lo emitido, que usa lo
registrado al emitir (`cobro.caratula`).

Toda operación sobre un contrato bloquea primero su fila: es el documento de la operación (ADR
0010).
"""

import datetime
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.db.models import QuerySet, Sum
from django.utils import timezone

import archivos
from cobro.models import (
    AmortizacionDeLaEstimacion,
    Anticipo,
    Contrato,
    ConvenioModificatorio,
    LoteDelContrato,
    PlanoDeConjunto,
    TipoDeConvenio,
)
from compras.models import CENTAVO, Empresa
from obras.models import Obra
from presupuesto import vigente
from presupuesto.ficha_del_lote import FilaDeLote, lotes_de_la_obra
from presupuesto.models import Lote
from presupuesto.usos import FuentesDeUsos

CERO = Decimal("0.00")


class ContratoRechazado(Exception):
    """Algo del contrato que no se puede guardar; el texto es para el usuario."""


# Contrato.


@transaction.atomic
def dar_de_alta(quien, obra: Obra, *, numero: str, **datos) -> Contrato:
    numero = _numero(numero, "del contrato")
    validados = _validar(**datos)
    if Contrato.objects.filter(obra=obra, numero__iexact=numero).exists():
        raise ContratoRechazado(f"El contrato {numero} ya existe en {obra}.")
    try:
        with transaction.atomic():
            return Contrato.objects.create(obra=obra, numero=numero, creado_por=quien, **validados)
    except IntegrityError:
        raise ContratoRechazado(f"El contrato {numero} ya existe en {obra}.") from None


@transaction.atomic
def cambiar(contrato: Contrato, *, numero: str, **datos) -> None:
    contrato = bloquear(contrato)
    numero = _numero(numero, "del contrato")
    validados = _validar(**datos)
    otros = Contrato.objects.filter(obra=contrato.obra_id).exclude(pk=contrato.pk)
    if otros.filter(numero__iexact=numero).exists():
        raise ContratoRechazado(f"El contrato {numero} ya existe en {contrato.obra}.")
    amortizado = AmortizacionDeLaEstimacion.objects.filter(
        estimacion__contrato=contrato, anticipo__isnull=True
    ).exists()
    if validados["apoyo_complementario"] is None and amortizado:
        raise ContratoRechazado(
            "El apoyo complementario ya tiene su amortización en una estimación al cliente: no "
            "se quita."
        )
    contrato.numero = numero
    for campo, valor in validados.items():
        setattr(contrato, campo, valor)
    try:
        with transaction.atomic():
            contrato.save()
    except IntegrityError:
        raise ContratoRechazado(f"El contrato {numero} ya existe en {contrato.obra}.") from None


def de_la_obra(obra: Obra) -> list[Contrato]:
    return list(Contrato.objects.filter(obra=obra).select_related("empresa"))


def _validar(
    *,
    empresa: Empresa | None,
    inicio: datetime.date | None,
    fin: datetime.date | None,
    monto_original: Decimal | None,
    viviendas: int | None,
    retencion: Decimal | None,
    apoyo_complementario: Decimal | None = None,
    fecha_del_apoyo: datetime.date | None = None,
) -> dict:
    if empresa is None:
        raise ContratoRechazado("Elige la empresa que firma el contrato.")
    if inicio is None or fin is None:
        raise ContratoRechazado("Escribe el inicio y el fin del periodo del contrato.")
    if fin < inicio:
        raise ContratoRechazado("El fin del periodo no puede ser antes de su inicio.")
    if monto_original is None or monto_original <= 0:
        raise ContratoRechazado("El monto original del contrato debe ser mayor que cero.")
    if viviendas is None or viviendas < 0:
        raise ContratoRechazado("Escribe las viviendas contractuales (cero o más).")
    if retencion is None or not CERO <= retencion <= 100:
        raise ContratoRechazado("El % de retención va de 0 a 100.")
    if (apoyo_complementario is None) != (fecha_del_apoyo is None):
        raise ContratoRechazado(
            "El apoyo complementario lleva monto y fecha, o ninguno de los dos."
        )
    if apoyo_complementario is not None and apoyo_complementario <= 0:
        raise ContratoRechazado("El monto del apoyo complementario debe ser mayor que cero.")
    return {
        "empresa": empresa,
        "inicio": inicio,
        "fin": fin,
        "monto_original": centavos(monto_original),
        "viviendas": viviendas,
        "retencion": retencion,
        "apoyo_complementario": (
            None if apoyo_complementario is None else centavos(apoyo_complementario)
        ),
        "fecha_del_apoyo": fecha_del_apoyo,
    }


# Lotes.


def lotes(contrato: Contrato) -> list[FilaDeLote]:
    """Los lotes que cubre el contrato, vigentes o ya retirados, presupuesto por presupuesto."""
    suyos = set(LoteDelContrato.objects.filter(contrato=contrato).values_list("lote", flat=True))
    return [fila for fila in lotes_de_la_obra(contrato.obra) if fila.lote.pk in suyos]


def lotes_por_agregar(contrato: Contrato) -> list[FilaDeLote]:
    """Los lotes vigentes de la obra del contrato que no están en ningún contrato."""
    ocupados = set(
        LoteDelContrato.objects.filter(contrato__obra=contrato.obra_id).values_list(
            "lote", flat=True
        )
    )
    return [
        fila
        for fila in lotes_de_la_obra(contrato.obra)
        if not fila.retirado and fila.lote.pk not in ocupados
    ]


def cubiertos(contrato: Contrato) -> QuerySet[Lote]:
    """Los lotes que cubre el contrato: entre ellos se busca el que se quita."""
    return Lote.objects.filter(
        pk__in=LoteDelContrato.objects.filter(contrato=contrato).values("lote")
    )


def de_su_obra(contrato: Contrato, pks) -> list[Lote]:
    """De los lotes de la obra del contrato, vigentes o no, los de esos pk: los que se quieren
    agregar (si se puede lo dice `agregar_lotes`). El de otra obra falta como el que no existe."""
    return [fila.lote for fila in lotes_de_la_obra(contrato.obra) if fila.lote.pk in pks]


@transaction.atomic
def agregar_lotes(contrato: Contrato, elegidos: list[Lote]) -> None:
    contrato = bloquear(contrato)
    de_la_obra = {fila.lote.pk: fila for fila in lotes_de_la_obra(contrato.obra)}
    for lote in elegidos:
        fila = de_la_obra.get(lote.pk)
        if fila is None:
            raise ContratoRechazado(f"Ese lote no es de {contrato.obra}.")
        if fila.retirado:
            raise ContratoRechazado(f"El lote «{lote}» está retirado: ya no se le agrega a nada.")
    for lote in elegidos:
        _ocupado(lote, contrato)
    try:
        with transaction.atomic():
            LoteDelContrato.objects.bulk_create(
                LoteDelContrato(contrato=contrato, lote=lote) for lote in elegidos
            )
    except IntegrityError:
        # Otro contrato lo tomó entre la revisión y el alta.
        for lote in elegidos:
            _ocupado(lote, contrato)
        raise


_usos_de_lotes = FuentesDeUsos()

registrar_usos_de_lotes = _usos_de_lotes.registrar


@transaction.atomic
def quitar_lote(contrato: Contrato, lote: Lote) -> None:
    contrato = bloquear(contrato)
    if not cubiertos(contrato).filter(pk=lote.pk).exists():
        raise ContratoRechazado("Ese lote no está en el contrato.")
    usados = _usos_de_lotes.de(Lote.objects.filter(pk=lote.pk))
    if usados:
        cargos = " y ".join(next(iter(usados.values())))
        raise ContratoRechazado(f"El lote «{lote}» ya tiene {cargos}: no se quita del contrato.")
    LoteDelContrato.objects.filter(contrato=contrato, lote=lote).delete()


def _ocupado(lote: Lote, contrato: Contrato) -> None:
    ya = LoteDelContrato.objects.filter(lote=lote).select_related("contrato").first()
    if ya is None:
        return
    if ya.contrato_id == contrato.pk:
        raise ContratoRechazado(f"El lote «{lote}» ya está en este contrato.")
    raise ContratoRechazado(f"El lote «{lote}» ya está en el contrato {ya.contrato.numero}.")


# Anticipos y convenios.


@transaction.atomic
def agregar_anticipo(
    contrato: Contrato, *, numero: str, fecha: datetime.date | None, monto: Decimal | None
) -> Anticipo:
    contrato = bloquear(contrato)
    numero = _numero(numero, "del anticipo")
    if fecha is None:
        raise ContratoRechazado("Escribe la fecha del anticipo.")
    if monto is None or monto <= 0:
        raise ContratoRechazado("El monto del anticipo debe ser mayor que cero.")
    if contrato.anticipos.filter(numero__iexact=numero).exists():
        raise ContratoRechazado(f"El anticipo {numero} ya está en el contrato.")
    return Anticipo.objects.create(
        contrato=contrato, numero=numero, fecha=fecha, monto=centavos(monto)
    )


@transaction.atomic
def quitar_anticipo(anticipo: Anticipo) -> None:
    bloquear(anticipo.contrato)
    if AmortizacionDeLaEstimacion.objects.filter(anticipo=anticipo).exists():
        raise ContratoRechazado(
            f"El {anticipo} ya tiene su amortización en una estimación al cliente: no se quita."
        )
    anticipo.delete()


@transaction.atomic
def agregar_convenio(
    quien,
    contrato: Contrato,
    *,
    numero: str,
    fecha: datetime.date | None,
    inicio: datetime.date | None,
    fin: datetime.date | None,
    monto: Decimal | None,
    tipos: list[str],
    descripcion: str,
) -> ConvenioModificatorio:
    contrato = bloquear(contrato)
    numero = _numero(numero, "del convenio")
    tipos = [t for t in TipoDeConvenio.values if t in set(tipos)]
    descripcion = (descripcion or "").strip()
    monto = CERO if monto is None else centavos(monto)
    if fecha is None:
        raise ContratoRechazado("Escribe la fecha del convenio.")
    if inicio is None or fin is None:
        raise ContratoRechazado("Escribe el inicio y el fin del periodo del convenio.")
    if fin < inicio:
        raise ContratoRechazado("El fin del periodo del convenio no puede ser antes de su inicio.")
    if not tipos:
        raise ContratoRechazado("Elige de qué es el convenio: monto, plazo o catálogo.")
    if monto and TipoDeConvenio.MONTO not in tipos:
        raise ContratoRechazado("Un convenio que cambia el monto es de tipo «monto».")
    if not descripcion:
        raise ContratoRechazado("Describe el convenio.")
    if contrato.convenios.filter(numero__iexact=numero).exists():
        raise ContratoRechazado(f"El convenio {numero} ya está en el contrato.")
    return ConvenioModificatorio.objects.create(
        contrato=contrato,
        numero=numero,
        fecha=fecha,
        inicio=inicio,
        fin=fin,
        monto=monto,
        tipos=tipos,
        descripcion=descripcion,
        capturado_por=quien,
    )


def monto_vigente(contrato: Contrato) -> Decimal:
    convenios = ConvenioModificatorio.objects.filter(contrato=contrato).aggregate(
        total=Sum("monto")
    )["total"]
    return contrato.monto_original + (convenios or CERO)


@dataclass(frozen=True)
class Resumen:
    contrato: Contrato
    convenios: list[ConvenioModificatorio]
    monto_vigente: Decimal
    anticipos: list[Anticipo]
    total_de_anticipos: Decimal
    apoyo_complementario: Decimal | None
    viviendas_de_los_lotes: int

    @property
    def aviso_de_viviendas(self) -> str:
        """Permanente mientras las viviendas de los lotes no cuadren con las contractuales."""
        contractuales = self.contrato.viviendas
        if self.viviendas_de_los_lotes == contractuales:
            return ""
        return (
            f"Los lotes del contrato suman {self.viviendas_de_los_lotes} vivienda"
            f"{'' if self.viviendas_de_los_lotes == 1 else 's'} y el contrato dice "
            f"{contractuales}."
        )


def resumen(contrato: Contrato) -> Resumen:
    anticipos = list(Anticipo.objects.filter(contrato=contrato))
    return Resumen(
        contrato=contrato,
        convenios=list(ConvenioModificatorio.objects.filter(contrato=contrato)),
        monto_vigente=monto_vigente(contrato),
        anticipos=anticipos,
        total_de_anticipos=sum((a.monto for a in anticipos), CERO),
        apoyo_complementario=contrato.apoyo_complementario,
        viviendas_de_los_lotes=viviendas_de_los_lotes(contrato),
    )


def viviendas_de_los_lotes(contrato: Contrato) -> int:
    """Cuántas viviendas suman los lotes vigentes del contrato (un lote retirado no tiene)."""
    return vigente.cuantas_viviendas(
        LoteDelContrato.objects.filter(contrato=contrato).values_list("lote", flat=True)
    )


# Planos de conjunto.


def prefijo_de_planos(contrato: Contrato) -> str:
    """La ficha de la subida solo sirve para los planos de este contrato."""
    return f"planos/obra-{contrato.obra_id}/contrato-{contrato.pk}/"


@transaction.atomic
def subir_plano(quien, contrato: Contrato, *, nombre: str, ficha: str) -> PlanoDeConjunto:
    contrato = bloquear(contrato)
    nombre = " ".join((nombre or "").split())
    if not nombre:
        raise ContratoRechazado("Ponle nombre al plano.")
    largo = PlanoDeConjunto._meta.get_field("nombre").max_length
    if len(nombre) > largo:
        raise ContratoRechazado(f"El nombre del plano lleva a lo más {largo} caracteres.")
    if contrato.planos.filter(nombre__iexact=nombre).exists():
        raise ContratoRechazado(f"El plano «{nombre}» ya está en el contrato: reemplázalo.")
    clave = _confirmar_plano(contrato, ficha)
    return PlanoDeConjunto.objects.create(
        contrato=contrato, nombre=nombre, archivo=clave, subido_por=quien, subido_en=timezone.now()
    )


@transaction.atomic
def reemplazar_plano(quien, plano: PlanoDeConjunto, *, ficha: str) -> None:
    """El archivo nuevo toma su lugar; el anterior se queda en el bucket."""
    contrato = bloquear(plano.contrato)
    plano.archivo = _confirmar_plano(contrato, ficha)
    plano.subido_por, plano.subido_en = quien, timezone.now()
    plano.save(update_fields=["archivo", "subido_por", "subido_en"])


def _confirmar_plano(contrato: Contrato, ficha: str) -> str:
    if not ficha:
        raise ContratoRechazado("Sube el archivo del plano (PDF o PNG).")
    try:
        clave = archivos.confirmar(ficha, prefijo_de_planos(contrato), formato=archivos.PLANOS)
    except archivos.ArchivoRechazado as rechazo:
        raise ContratoRechazado(str(rechazo)) from rechazo
    if PlanoDeConjunto.objects.filter(archivo=clave).exists():
        raise ContratoRechazado("Ese archivo ya es el de un plano: vuelve a subirlo.")
    return clave


# Comunes.


def bloquear(contrato: Contrato) -> Contrato:
    """Bloquea la fila del contrato (solo la suya: `of=("self",)`) y lo devuelve releído, con
    su obra. Es el único candado del contrato (ADR 0010): lo llaman el catálogo, los borradores,
    la emisión y los firmantes, como primer candado de la operación."""
    return (
        Contrato.objects.select_for_update(of=("self",)).select_related("obra").get(pk=contrato.pk)
    )


def _numero(numero: str, de_que: str) -> str:
    numero = " ".join((numero or "").split())
    if not numero:
        raise ContratoRechazado(f"Escribe el número {de_que}.")
    return numero


def centavos(monto: Decimal) -> Decimal:
    """Un monto del cobro redondeado a centavos, la mitad hacia arriba."""
    return Decimal(monto).quantize(CENTAVO, rounding=ROUND_HALF_UP)

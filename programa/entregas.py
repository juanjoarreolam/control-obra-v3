"""Programa de entregas (#218): la fecha comprometida con el cliente para entregar cada lote del
contrato (el edificio en vertical, la vivienda en horizontal), su historial y su entrega, con el
acta. Lo captura control de obra (`Accion.EDITAR_ENTREGAS`); los permisos los pregunta la
pantalla, no este módulo. Nada aquí lleva importes.

    lotes(contrato, hoy=None) -> [Fila]        # los del contrato con fecha, entrega y estado
    comprometer(quien, contrato, lotes, fecha, motivo="") -> [Lote]   # los que cambiaron
    entregar(quien, contrato, lote, fecha_del_acta, hoy=None) -> Entrega
    historial(lote) -> [CambioDeFechaComprometida]   # el primero da la fecha original
    leyenda(filas) -> [Grupo]                  # los vigentes por fecha comprometida y sin fecha
    estado(fecha, entrega, hoy) -> Estado      # entregado, en fecha, vencido o sin fecha
    ProgramaDeEntregasRechazado                # el texto es para el usuario

Reglas:

- Una fecha comprometida por lote del contrato. Ponerla por primera vez no pide motivo;
  cambiarla, sí (uno para todos los lotes que se cambien juntos). Cada vez queda un registro con
  la anterior, la nueva, el motivo, quién y cuándo; la fecha original es la del primero. Poner la
  misma fecha que ya tenía no cambia nada.
- La entrega se registra, no se deduce del avance: una por lote, con la fecha del acta (hoy o
  antes). Un lote entregado ya no cambia su fecha comprometida.
- Solo los lotes vigentes del contrato: uno retirado del presupuesto conserva lo que tenía, se
  muestra y ya no se toca.
- Un lote con fecha comprometida o entrega ya no se quita del contrato (`cobro.contratos`) ni
  se rehace con otro nivel de lotificación: lo registra `ProgramaConfig.ready`.

Toda operación bloquea primero el contrato (`cobro.contratos.bloquear`, ADR 0010): así dos
cambios o dos entregas del mismo lote no se cruzan; además, la base no admite dos de un lote.
"""

import datetime
from dataclasses import dataclass

from django.db import IntegrityError, models, transaction
from django.db.models import Count, Q
from django.utils import timezone

from cobro import contratos
from cobro.models import Contrato
from cuentas.fechas import fecha as escrita
from presupuesto.agrupar import Grupo, agrupar
from presupuesto.models import Lote, Presupuesto
from programa.models import CambioDeFechaComprometida, Entrega, FechaComprometida


class ProgramaDeEntregasRechazado(Exception):
    """Algo del programa de entregas que no se puede guardar; el texto es para el usuario."""


class Estado(models.TextChoices):
    """El semáforo de un lote: entregado (aunque la fecha haya pasado), en fecha (sin entrega y
    la fecha comprometida es hoy o después), vencido (sin entrega y la fecha ya pasó) o sin
    fecha comprometida."""

    ENTREGADO = "entregado", "Entregado"
    EN_FECHA = "en_fecha", "En fecha"
    VENCIDO = "vencido", "Vencido"
    SIN_FECHA = "sin_fecha", "Sin fecha"


def estado(fecha: datetime.date | None, entrega: Entrega | None, hoy: datetime.date) -> Estado:
    if entrega is not None:
        return Estado.ENTREGADO
    if fecha is None:
        return Estado.SIN_FECHA
    return Estado.VENCIDO if fecha < hoy else Estado.EN_FECHA


@dataclass(frozen=True)
class Fila:
    """Un lote del contrato en el programa de entregas."""

    lote: Lote
    presupuesto: Presupuesto
    retirado: bool
    fecha: datetime.date | None  # la comprometida hoy
    original: datetime.date | None  # la del primer registro
    cambios: int  # cuántas veces cambió después de la original
    entrega: Entrega | None
    estado: Estado


def lotes(contrato: Contrato, hoy: datetime.date | None = None) -> list[Fila]:
    """Los lotes del contrato, vigentes y retirados, en el orden de los presupuestos."""
    hoy = hoy or timezone.localdate()
    del_contrato = contratos.lotes(contrato)
    pks = [f.lote.pk for f in del_contrato]
    comprometidas = {
        c.lote_id: c
        for c in FechaComprometida.objects.filter(lote__in=pks).annotate(
            n_cambios=Count("cambios", filter=Q(cambios__anterior__isnull=False))
        )
    }
    originales = dict(
        CambioDeFechaComprometida.objects.filter(
            comprometida__lote__in=pks, anterior__isnull=True
        ).values_list("comprometida__lote", "nueva")
    )
    entregas = {e.lote_id: e for e in Entrega.objects.filter(lote__in=pks)}
    filas = []
    for f in del_contrato:
        comprometida = comprometidas.get(f.lote.pk)
        fecha = comprometida.fecha if comprometida else None
        entrega = entregas.get(f.lote.pk)
        filas.append(
            Fila(
                lote=f.lote,
                presupuesto=f.presupuesto,
                retirado=f.retirado,
                fecha=fecha,
                original=originales.get(f.lote.pk),
                cambios=comprometida.n_cambios if comprometida else 0,
                entrega=entrega,
                estado=estado(fecha, entrega, hoy),
            )
        )
    return filas


@transaction.atomic
def comprometer(
    quien, contrato: Contrato, elegidos: list[Lote], fecha: datetime.date | None, motivo: str = ""
) -> list[Lote]:
    """Pone `fecha` como la comprometida de los lotes `elegidos`, todo o nada. Devuelve los que
    cambiaron (los que ya la tenían no cuentan)."""
    contrato = contratos.bloquear(contrato)
    if fecha is None:
        raise ProgramaDeEntregasRechazado("Escribe la fecha comprometida.")
    elegidos = list({lote.pk: lote for lote in elegidos}.values())
    if not elegidos:
        raise ProgramaDeEntregasRechazado("Marca al menos un lote.")
    elegidos = _de_los_vigentes(contrato, elegidos)
    pks = [lote.pk for lote in elegidos]
    por_pk = {lote.pk: lote for lote in elegidos}
    entregados = list(Entrega.objects.filter(lote__in=pks).order_by("lote"))
    if entregados:
        raise ProgramaDeEntregasRechazado(
            "; ".join(
                f"«{por_pk[e.lote_id].nombre}» ya se entregó (acta del "
                f"{escrita(e.fecha_del_acta)}): su fecha comprometida ya no cambia"
                for e in entregados
            )
            + "."
        )
    actuales = {c.lote_id: c for c in FechaComprometida.objects.filter(lote__in=pks)}
    por_cambiar = [pk for pk, c in actuales.items() if c.fecha != fecha]
    motivo = (motivo or "").strip()
    if por_cambiar and not motivo:
        n = len(por_cambiar)
        cuantos = "1 lote ya tenía" if n == 1 else f"{n} lotes ya tenían"
        raise ProgramaDeEntregasRechazado(
            f"Escribe el motivo del cambio: {cuantos} fecha comprometida."
        )
    cambiados = []
    for lote in elegidos:
        actual = actuales.get(lote.pk)
        if actual is None:
            actual = FechaComprometida.objects.create(contrato=contrato, lote=lote, fecha=fecha)
            anterior, porque = None, ""
        elif actual.fecha != fecha:
            anterior, porque = actual.fecha, motivo
            actual.fecha = fecha
            actual.save(update_fields=["fecha"])
        else:
            continue
        CambioDeFechaComprometida.objects.create(
            comprometida=actual, anterior=anterior, nueva=fecha, motivo=porque, registrado_por=quien
        )
        cambiados.append(lote)
    return cambiados


@transaction.atomic
def entregar(
    quien,
    contrato: Contrato,
    lote: Lote,
    fecha_del_acta: datetime.date | None,
    hoy: datetime.date | None = None,
) -> Entrega:
    """Registra que el cliente recibió `lote`, con la fecha de su acta."""
    contrato = contratos.bloquear(contrato)
    hoy = hoy or timezone.localdate()
    (lote,) = _de_los_vigentes(contrato, [lote])
    ya = Entrega.objects.filter(lote=lote).first()
    if ya is not None:
        raise _ya_entregado(lote, ya)
    if fecha_del_acta is None:
        raise ProgramaDeEntregasRechazado("Escribe la fecha del acta de entrega.")
    if fecha_del_acta > hoy:
        raise ProgramaDeEntregasRechazado("La fecha del acta no puede ser después de hoy.")
    try:
        with transaction.atomic():
            return Entrega.objects.create(
                contrato=contrato, lote=lote, fecha_del_acta=fecha_del_acta, registrada_por=quien
            )
    except IntegrityError:
        raise _ya_entregado(lote, Entrega.objects.get(lote=lote)) from None


def historial(lote: Lote) -> list[CambioDeFechaComprometida]:
    """Los registros de la fecha comprometida del lote, del primero (la original) al último."""
    return list(
        CambioDeFechaComprometida.objects.filter(comprometida__lote=lote).select_related(
            "registrado_por"
        )
    )


SIN_FECHA = "Sin fecha comprometida"


def leyenda(filas: list[Fila]) -> list[Grupo]:
    """Los lotes vigentes agrupados por fecha comprometida (`agrupar.Grupo`, con la fecha en
    `clave` y escrita en `etiqueta`), de la más próxima a la más lejana, y al final los sin fecha
    (`clave` None, `SIN_FECHA`): con ella se colorea, fuera de la app, el plano de conjunto."""
    vigentes = [fila for fila in filas if not fila.retirado]
    return agrupar(
        vigentes,
        lambda fila: fila.fecha,
        etiqueta=lambda fecha: SIN_FECHA if fecha is None else escrita(fecha),
        orden=sorted({f.fecha for f in vigentes if f.fecha is not None}),
    )


def _de_los_vigentes(contrato: Contrato, elegidos: list[Lote]) -> list[Lote]:
    """Los `elegidos` como los trae el contrato (listos para nombrarlos), o el rechazo si alguno
    no es suyo o ya está retirado."""
    filas = {f.lote.pk: f for f in contratos.lotes(contrato)}
    suyos = []
    for lote in elegidos:
        fila = filas.get(lote.pk)
        if fila is None:
            raise ProgramaDeEntregasRechazado(f"Ese lote no es del {contrato}.")
        if fila.retirado:
            raise ProgramaDeEntregasRechazado(
                f"«{fila.lote.nombre}» está retirado del presupuesto: su programa de entregas ya "
                "no cambia."
            )
        suyos.append(fila.lote)
    return suyos


def _ya_entregado(lote: Lote, entrega: Entrega) -> ProgramaDeEntregasRechazado:
    return ProgramaDeEntregasRechazado(
        f"«{lote.nombre}» ya tiene su entrega: el acta del {escrita(entrega.fecha_del_acta)}."
    )

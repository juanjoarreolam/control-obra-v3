"""Las fechas de lo por pagar (spec #35): cuándo vence cada documento y cuándo piensa pagarlo
contabilidad, que mueve las dos.

    vence(documento) -> date | None       # la fecha de vencimiento vigente
    programada(documento) -> date | None  # la fecha programada vigente
    de(documento) -> FechasDelDocumento   # las dos, el vencimiento calculado y quién puso cada una
    mover_vencimiento(quien, documento, fecha)
    mover_programada(quien, documento, fecha)
    obra(documento) -> Obra | None        # la del documento; ninguna en una factura sin ligar
    FechaRechazada                         # el rechazo, con su mensaje para quien lo intentó

Un documento es una factura (`Comprobante`) ligada a un pedido, una estimación de subcontrato, un
anticipo al contratista o un pedido, que aquí es su **lo por facturar**. Vence:

- una factura, en su fecha (el día, en la hora de la app) más los días de crédito de su pedido;
- una estimación, el día de su autorización, en la hora de la app, más los días de crédito que
  congeló al autorizarse;
- un anticipo, en su fecha;
- lo por facturar no vence.

Cada documento guarda las fechas que contabilidad le puso, con quién y cuándo
(`compras.models.ConFechasPuestas`; lo por facturar, en su pedido). Sin vencimiento puesto vale el
calculado; sin programada puesta, la programada es la fecha de vencimiento vigente (la puesta, si
la hay), así que la sigue mientras nadie la mueva. A lo por facturar solo se le pone la programada.
Las fechas son del documento: la factura que sustituye a otra arranca con las suyas, desligar una
factura (también al cancelar su pedido) las borra, y una sustituida que vuelve a contar conserva
las que tenía. Mover una fecha no cambia el saldo.

Mover una fecha vuelve a preguntar «Registrar pagos» en la obra del documento, aquí y no solo en
la pantalla, y toma primero el candado del pedido o del contrato del documento (ADR 0010): con él,
el documento ya no cambia de pedido ni deja el contrato mientras tanto.
"""

import datetime
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from compras import pagos as de_compras
from compras import pedidos
from compras.models import Comprobante, Pedido, SituacionDeLaFactura
from cuentas import historial
from cuentas.acciones import Accion
from cuentas.fechas import fecha as escrita
from cuentas.permisos import puede
from obras.models import Obra
from subcontratos import contratos
from subcontratos.models import (
    AnticipoDelContrato,
    EstadoDeContrato,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
)

Documento = Comprobante | EstimacionDeSubcontrato | AnticipoDelContrato | Pedido


class FechaRechazada(Exception):
    """La fecha no se mueve; el mensaje es para quien lo intentó."""


@dataclass(frozen=True)
class Puesta:
    """Una fecha que contabilidad le puso a un documento: cuál, quién y cuándo."""

    fecha: datetime.date
    por: object  # el usuario
    en: datetime.datetime


@dataclass(frozen=True)
class FechasDelDocumento:
    vence: datetime.date | None  # la vigente; ninguna en lo por facturar
    calculado: datetime.date | None  # el vencimiento de sus días de crédito
    programada: datetime.date | None  # la vigente
    vencimiento_puesto: Puesta | None
    programada_puesta: Puesta | None


def calculado(documento: Documento) -> datetime.date | None:
    """Su vencimiento por sus días de crédito, sin lo que contabilidad le puso; ninguno en lo por
    facturar ni en una factura sin ligar."""
    match documento:
        case Comprobante() if documento.pedido_id is None:
            return None
        case Comprobante():
            return timezone.localdate(documento.fecha_emision) + datetime.timedelta(
                days=documento.pedido.dias_de_credito
            )
        case EstimacionDeSubcontrato():
            return timezone.localdate(documento.autorizada_en) + datetime.timedelta(
                days=documento.dias_de_credito
            )
        case AnticipoDelContrato():
            return documento.fecha
    return None


def vence(documento: Documento) -> datetime.date | None:
    if isinstance(documento, Pedido):
        return None
    return documento.vencimiento_puesto or calculado(documento)


def programada(documento: Documento) -> datetime.date | None:
    if isinstance(documento, Pedido):
        return documento.por_facturar_programada
    return documento.programada_puesta or vence(documento)


def de(documento: Documento) -> FechasDelDocumento:
    if isinstance(documento, Pedido):
        vencimiento = None
        programada_puesta = _puesta(documento, "por_facturar_programada")
    else:
        vencimiento = _puesta(documento, "vencimiento_puesto")
        programada_puesta = _puesta(documento, "programada_puesta")
    return FechasDelDocumento(
        vence=vence(documento),
        calculado=calculado(documento),
        programada=programada(documento),
        vencimiento_puesto=vencimiento,
        programada_puesta=programada_puesta,
    )


def _puesta(documento: Documento, campo: str) -> Puesta | None:
    fecha = getattr(documento, campo)
    if fecha is None:
        return None
    return Puesta(fecha, getattr(documento, f"{campo}_por"), getattr(documento, f"{campo}_en"))


def obra(documento: Documento) -> Obra | None:
    match documento:
        case Comprobante():
            return documento.pedido.obra if documento.pedido_id else None
        case EstimacionDeSubcontrato() | AnticipoDelContrato():
            return documento.contrato.obra
    return documento.obra


@transaction.atomic
def mover_vencimiento(quien, documento: Documento, fecha: datetime.date) -> None:
    """Le pone a `documento` la fecha de vencimiento `fecha`, a nombre de `quien` y en el
    historial de cambios. `FechaRechazada`, sin cambiar nada, si es lo por facturar, si `quien`
    no tiene «Registrar pagos» en la obra del documento o si el documento no está por pagar."""
    if isinstance(documento, Pedido):
        raise FechaRechazada(
            "Lo por facturar no tiene fecha de vencimiento: solo se le pone la programada."
        )
    _mover(quien, documento, "vencimiento_puesto", fecha, "la fecha de vencimiento")


@transaction.atomic
def mover_programada(quien, documento: Documento, fecha: datetime.date) -> None:
    """Le pone a `documento` la fecha programada `fecha`, a nombre de `quien` y en el
    historial de cambios. `FechaRechazada`, sin cambiar nada, si `quien` no tiene «Registrar
    pagos» en la obra del documento o si el documento no está por pagar."""
    campo = "por_facturar_programada" if isinstance(documento, Pedido) else "programada_puesta"
    _mover(quien, documento, campo, fecha, "la fecha programada")


def _mover(quien, documento: Documento, campo: str, fecha: datetime.date, cual: str) -> None:
    puesta = {campo: fecha, f"{campo}_por": quien, f"{campo}_en": timezone.now()}
    match documento:
        case Comprobante():
            que = _en_la_factura(quien, documento, puesta)
        case EstimacionDeSubcontrato():
            que = _en_la_estimacion(quien, documento, puesta)
        case AnticipoDelContrato():
            que = _en_el_anticipo(quien, documento, puesta)
        case Pedido():
            que = _en_lo_por_facturar(quien, documento, puesta)
        case _:
            raise FechaRechazada(
                "Solo se mueven las fechas de una factura, lo por facturar, una estimación de "
                "subcontrato o un anticipo al contratista."
            )
    for nombre, valor in puesta.items():
        setattr(documento, nombre, valor)
    historial.registrar(
        quien,
        f"Movió {cual} de {que} al {escrita(fecha)}.",
        detalle={"documento": type(documento).__name__, "pk": documento.pk, campo: str(fecha)},
    )


def _en_la_factura(quien, factura: Comprobante, puesta: dict) -> str:
    pedido = Pedido.objects.filter(facturas=factura.pk).first()
    if pedido is None:
        raise FechaRechazada(
            f"La factura {factura.folio_mostrado} no está ligada a un pedido: no está por pagar."
        )
    pedidos.bloquear(pedido)
    _exigir_que_registre(quien, pedido.obra)
    movidas = Comprobante.objects.filter(
        pk=factura.pk, pedido=pedido, situacion=SituacionDeLaFactura.LIGADA
    ).update(**puesta)
    if not movidas:  # la desligaron mientras tanto
        raise FechaRechazada(
            f"La factura {factura.folio_mostrado} cambió de pedido mientras movías su fecha: "
            "vuelve a intentarlo."
        )
    return f"la factura {factura.folio_mostrado} del {pedido} de {pedido.obra}"


def _en_lo_por_facturar(quien, pedido: Pedido, puesta: dict) -> str:
    pedidos.bloquear(pedido)
    _exigir_que_registre(quien, pedido.obra)
    if not de_compras.admite_pagos(pedido):
        raise FechaRechazada(
            f"El {pedido} no está por pagar: está {pedido.get_estado_display().lower()}."
        )
    Pedido.objects.filter(pk=pedido.pk).update(**puesta)
    return f"lo por facturar del {pedido} de {pedido.obra}"


def _en_la_estimacion(quien, estimacion: EstimacionDeSubcontrato, puesta: dict) -> str:
    contrato = contratos.bloquear(estimacion.contrato)
    _exigir_que_registre(quien, contrato.obra)
    movidas = EstimacionDeSubcontrato.objects.filter(
        pk=estimacion.pk, estado=EstadoDeEstimacion.AUTORIZADA
    ).update(**puesta)
    if not movidas:
        raise FechaRechazada(
            f"La estimación {estimacion.numero} del contrato {contrato.folio} no está "
            "autorizada: no está por pagar."
        )
    return f"la estimación {estimacion.numero} del contrato {contrato.folio} de {contrato.obra}"


def _en_el_anticipo(quien, anticipo: AnticipoDelContrato, puesta: dict) -> str:
    contrato = contratos.bloquear(anticipo.contrato)
    _exigir_que_registre(quien, contrato.obra)
    if contrato.estado != EstadoDeContrato.AUTORIZADO:
        raise FechaRechazada(
            f"El contrato {contrato.folio} no está autorizado: su anticipo no está por pagar."
        )
    if not AnticipoDelContrato.objects.filter(pk=anticipo.pk, contrato=contrato).update(**puesta):
        raise FechaRechazada(f"El anticipo ya no está en el contrato {contrato.folio}.")
    del_contrato = f"del contrato {contrato.folio} de {contrato.obra}"
    return f"el anticipo del {escrita(anticipo.fecha)} {del_contrato}"


def _exigir_que_registre(quien, obra: Obra) -> None:
    if not puede(quien, Accion.REGISTRAR_PAGOS, obra):
        raise FechaRechazada(f"No puedes mover las fechas de lo por pagar en {obra}.")

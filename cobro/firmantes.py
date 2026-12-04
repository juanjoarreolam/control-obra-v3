"""Los firmantes del contrato: «Realizó» (de la empresa) y «Autorizó» (del cliente), con su
nombre, cargo e imagen de firma. Solo el administrador los da de alta o los cambia
(`Accion.ADMINISTRAR_FIRMANTES`, que pregunta la pantalla) y cada cambio queda en el historial.
Nadie más ve ni descarga la imagen: solo entra en una estimación al emitirla (ADR 0007), así que
ninguna pantalla que no sea la del administrador pide su URL.

    prefijo_de_firmas(contrato) -> str        # para `archivos.subida(..., formato=FIRMAS)`
    de(contrato) -> [(papel, Firmante | None)]  # «Realizó» y «Autorizó», en ese orden
    guardar(quien, contrato, papel, *, nombre, cargo, ficha="") -> Firmante
"""

from django.db import transaction

import archivos
from cobro import contratos
from cobro.models import Contrato, Firmante, Papel
from cuentas import historial


class FirmanteRechazado(Exception):
    """El mensaje es para el administrador."""


def prefijo_de_firmas(contrato: Contrato) -> str:
    """La ficha de la subida solo sirve para las firmas de este contrato."""
    return f"firmas/obra-{contrato.obra_id}/contrato-{contrato.pk}/"


def de(contrato: Contrato) -> list[tuple[Papel, Firmante | None]]:
    suyos = {f.papel: f for f in Firmante.objects.filter(contrato=contrato)}
    return [(papel, suyos.get(papel)) for papel in Papel]


@transaction.atomic
def guardar(
    quien, contrato: Contrato, papel: str, *, nombre: str, cargo: str, ficha: str = ""
) -> Firmante:
    """Da de alta el firmante de ese papel o lo cambia. Sin `ficha` conserva la firma que
    tenía; uno nuevo la necesita."""
    contrato = contratos.bloquear(contrato)
    papel = Papel(papel)
    nombre, cargo = " ".join((nombre or "").split()), " ".join((cargo or "").split())
    if not nombre or not cargo:
        raise FirmanteRechazado("Escribe el nombre y el cargo de quien firma.")
    firmante = Firmante.objects.filter(contrato=contrato, papel=papel).first()
    if firmante is None and not ficha:
        raise FirmanteRechazado("Sube la imagen de firma.")
    firma = _confirmar(contrato, ficha) if ficha else firmante.firma
    nuevo = firmante is None
    if nuevo:
        firmante = Firmante(contrato=contrato, papel=papel)
    firmante.nombre, firmante.cargo, firmante.firma = nombre, cargo, firma
    firmante.save()
    que = "Dio de alta" if nuevo else "Cambió"
    con_firma = ""
    if nuevo or ficha:
        con_firma = " con su imagen de firma" if nuevo else " con otra imagen de firma"
    historial.registrar(
        quien,
        f"{que} el firmante «{papel.label}» del contrato {contrato.numero} de {contrato.obra}: "
        f"{nombre}, {cargo}{con_firma}.",
        detalle={"contrato": contrato.pk, "papel": papel.value},
    )
    return firmante


def _confirmar(contrato: Contrato, ficha: str) -> str:
    try:
        clave = archivos.confirmar(ficha, prefijo_de_firmas(contrato), formato=archivos.FIRMAS)
    except archivos.ArchivoRechazado as rechazo:
        raise FirmanteRechazado(str(rechazo)) from rechazo
    if Firmante.objects.filter(firma=clave).exists():
        raise FirmanteRechazado("Esa imagen ya es la de un firmante: vuelve a subirla.")
    return clave

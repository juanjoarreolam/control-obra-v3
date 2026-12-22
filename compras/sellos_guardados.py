"""Los sellos de los comprobantes ya guardados (ADR 0037): antes de verificar el sello al subir,
entraron sin verificarlo. Solo lee: lo corre `manage.py verificar_sellos` una vez, después de
desplegar la verificación, y lo que liste se resuelve sacándolo de la app o desligándolo.

    revisar() -> Revision          # los que no pasan, con su motivo, y los que no tienen su XML
    renglones(revision) -> [str]   # lo que dice el comando

Lee el XML de cada uno del bucket (`archivos.leer`) y lo verifica como al subirlo
(`cfdi.sello.verificar`). Un comprobante alterado ya guardado deja fuera al legítimo con su mismo
UUID, que sale repetido al subirlo: listado aquí, se saca y el legítimo se sube a mano.
"""

from dataclasses import dataclass

import archivos
from cfdi import sello
from compras.models import Comprobante


@dataclass(frozen=True)
class Revision:
    revisados: int
    no_pasan: list[tuple[Comprobante, str]]  # cada uno con su motivo
    sin_xml: list[Comprobante]


def revisar() -> Revision:
    """Cada comprobante guardado, del más antiguo al más reciente: los que no pasan el sello y
    los que no tienen su XML en el bucket. `archivos.AlmacenamientoNoDisponible` si el bucket
    falla: se vuelve a correr."""
    revisados, no_pasan, sin_xml = 0, [], []
    guardados = Comprobante.objects.select_related("pedido__empresa", "pedido__obra").order_by(
        "fecha_emision", "pk"
    )
    for comprobante in guardados.iterator(chunk_size=200):
        revisados += 1
        try:
            contenido = archivos.leer(comprobante.xml)
        except archivos.ArchivoInexistente:
            sin_xml.append(comprobante)
            continue
        try:
            sello.verificar(contenido)
        except sello.SelloInvalido as rechazo:
            no_pasan.append((comprobante, rechazo.motivo))
    return Revision(revisados, no_pasan, sin_xml)


def renglones(revision: Revision) -> list[str]:
    """Lo que dice el comando de `revision`: de cada comprobante, su UUID, su tipo y folio, su
    emisor, su situación y su pedido; de los que no pasan, también el motivo."""
    n = revision.revisados
    dicho = [f"Se revisó {n} comprobante." if n == 1 else f"Se revisaron {n} comprobantes."]
    if not revision.no_pasan and not revision.sin_xml:
        return [*dicho, "Todos pasan el sello y tienen su XML."]
    if revision.no_pasan:
        dicho.append(f"No pasan el sello ({len(revision.no_pasan)}):")
        dicho += [f"- {_de(c)} · {motivo}" for c, motivo in revision.no_pasan]
    if revision.sin_xml:
        dicho.append(f"Sin su XML en el bucket ({len(revision.sin_xml)}):")
        dicho += [f"- {_de(c)}" for c in revision.sin_xml]
    return [*dicho, "Lo de arriba se resuelve sacándolo de la app o desligándolo."]


def _de(comprobante: Comprobante) -> str:
    pedido = comprobante.pedido
    return " · ".join(
        (
            comprobante.uuid,
            f"{comprobante.get_tipo_display().lower()} {comprobante.folio_mostrado}",
            comprobante.nombre_emisor,
            comprobante.get_situacion_display() or "sin situación",
            f"{pedido} de {pedido.obra}" if pedido else "sin pedido",
        )
    )
